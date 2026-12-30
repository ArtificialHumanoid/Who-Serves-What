"""Compare SQL selections with the Python leaderboards and host checks."""

import json
import sqlite3
import unittest
from dataclasses import replace
from fractions import Fraction

from who_serves_what import access, plans, pricing, providers, rankings, sql, terms


def evaluation(*results, **options):
    return rankings.Evaluation(
        task="Complete terminal tasks",
        benchmark="Example",
        version="1",
        credit="Points earned",
        settings="Fixed",
        source_date="2026-10-01",
        source_url="https://example.org/scores",
        results=results,
        **options,
    )


def offer(host, base, limit=32, **changes):
    return {
        "host": host,
        "base_id": base,
        "deployment": "serverless",
        "adapter_support": "external",
        "min_rank": 1,
        "max_rank": limit,
        "targets": {"Attention": "supported"},
        **changes,
    }


class QueryTests(unittest.TestCase):
    def test_bundled_views_round_trip_without_losing_order_or_aliases(self):
        for view in ("model", "agent", "index"):
            with self.subTest(view=view), sql.snapshot(view=view) as data:
                self.assertEqual(
                    data.leaderboards(
                        "SELECT result_id FROM results ORDER BY result_id DESC"
                    ),
                    rankings.leaderboards(view=view),
                )
                catalog = {}
                for key, suite, version in data.db.execute(
                    "SELECT coalesce(task, scope), benchmark, version "
                    "FROM catalog ORDER BY first_evaluation"
                ):
                    catalog.setdefault(key, {}).setdefault(suite, []).append(version)
                self.assertEqual(catalog, rankings.catalog(view=view))
                self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_rational_thresholds_use_exact_endpoints_and_preserve_observations(self):
        evidence = {"location": "first"}
        suite = evaluation(
            rankings.Result("A", Fraction(2, 3), evidence=evidence),
            rankings.Result("A", "0.67"),
            rankings.Result("B", Fraction("0.6666666666666666666666666")),
            rankings.Result("C", 10),
            rankings.Result("D", 2),
            higher_is_better=False,
            display_places=2,
        )
        with sql.snapshot(evaluations=[suite]) as data:
            evidence["location"] = "changed"
            (board,) = data.leaderboards(
                "SELECT result_id FROM results WHERE score_low >= ?", ("2/3",)
            )
            self.assertEqual(
                [r["model_version"] for r in board["ranked"]], ["A", "D", "C"]
            )
            self.assertEqual(board["ranked"][0]["evidence"], [{"location": "first"}])
            values = data.db.execute(
                "SELECT score_json, evidence_json FROM observations JOIN results "
                "USING (result_id) WHERE model_version='A' ORDER BY ordinal"
            ).fetchall()
            self.assertEqual([json.loads(v) for v, _ in values], [[2, 3], "0.67"])
            self.assertEqual(json.loads(values[0][1]), {"location": "first"})
            self.assertIsNone(values[1][1])
            self.assertEqual(
                data.db.execute(
                    "SELECT model_version FROM results ORDER BY score_low"
                ).fetchall(),
                [("B",), ("A",), ("D",), ("C",)],
            )

    def test_identity_resolution_precedes_selection_and_is_local_to_each_board(self):
        a = rankings.Result("A", 90, base_ids=(("X", "id"),))
        b = rankings.Result("B", 80, base_ids=(("X", "id"),))
        first, second = evaluation(a, b), replace(evaluation(a), version="2")
        reports = {
            "X": {"offerings": [offer("X", "id")]},
            "Y": {"offerings": [offer("Y", "id")]},
        }
        with sql.snapshot(evaluations=[first, second], reports=reports) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT version, host, unmatched.reason FROM unmatched JOIN evaluations "
                    "USING (evaluation_id) JOIN routes USING (route_id) "
                    "ORDER BY version, host"
                ).fetchall(),
                [
                    ("1", "X", "ambiguous_version"),
                    ("1", "Y", "unmatched_version"),
                    ("2", "Y", "unmatched_version"),
                ],
            )
            empty, matched = data.leaderboards(
                "SELECT result_id, route_id FROM results JOIN matches USING (result_id) "
                "WHERE model_version='A'"
            )
            self.assertEqual(empty["ranked"], [])
            self.assertEqual(matched["ranked"][0]["hosts"][0]["host"], "X")
            self.assertEqual(
                data.db.execute("SELECT * FROM eligible_offerings").fetchall(), []
            )
            self.assertEqual(
                data.db.execute("SELECT count(*) FROM aliases").fetchone(), (3,)
            )

    def test_duplicate_matches_left_join_and_invalid_pairs(self):
        suite = evaluation(rankings.Result("A", 90), rankings.Result("B", 80))
        reports = {"X": {"offerings": [offer("X", "A")]}}
        with sql.snapshot(evaluations=[suite], reports=reports) as data:
            selection = "SELECT result_id, route_id FROM results LEFT JOIN matches USING (result_id)"
            self.assertEqual(
                data.leaderboards(selection + " UNION ALL " + selection),
                rankings.leaderboards(evaluations=[suite], reports=reports.values()),
            )
            for query in (
                "SELECT model_version FROM results",
                "SELECT 999 AS result_id",
                "SELECT 1.0 AS result_id",
                "SELECT result_id, route_id FROM results CROSS JOIN routes",
            ):
                with self.subTest(query=query), self.assertRaises(ValueError):
                    data.leaderboards(query)

    def test_participant_rows_keep_report_identity_and_require_attribution(self):
        p = rankings.Participant(
            source="Lab",
            report_id="first",
            source_snapshot="s",
            kind="model",
            name="Alpha",
            version="1",
        )
        citation = {
            "source": "Lab",
            "source_snapshot": "s",
            "participant_kind": "model",
            "identity": [
                {"location": {"field": k}, "quote": getattr(p, k)}
                for k in ("name", "version", "report_id")
            ],
        }
        suite = evaluation(
            rankings.Result("Alpha@1", 80, participant=p, evidence=citation),
            rankings.Result(
                "Alpha@1",
                90,
                participant=replace(p, report_id="second"),
                evidence=citation,
            ),
            rankings.Result(
                None,
                100,
                participant=replace(
                    p, kind="baseline", report_id="ref", reference=True
                ),
            ),
            view="participant",
        )
        reports = {"X": {"offerings": [offer("X", "Alpha@1")]}}
        with sql.snapshot(
            view="participant", evaluations=[suite], reports=reports
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT report_id FROM participants JOIN matches USING (result_id)"
                ).fetchall(),
                [("first",)],
            )
            self.assertEqual(
                data.leaderboards("SELECT result_id FROM participants"),
                rankings.leaderboards(view="participant", evaluations=[suite]),
            )

    def test_a_route_must_identify_a_base_and_a_supported_deployment(self):
        for invalid in (offer("X", " "), offer("X", "A", deployment="unspecified")):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(ValueError, "exact version"),
                sql.snapshot(
                    reports={"X": {"offerings": [invalid]}},
                    rank=16,
                    targets="Attention",
                ),
            ):
                self.fail("Invalid route entered the snapshot")

    def test_shape_is_explicit_and_one_route_must_meet_all_requirements(self):
        for options in (
            {"rank": 16},
            {"targets": "A"},
            {"rank": 0, "targets": "A"},
            {"rank": 16, "targets": []},
        ):
            with (
                self.subTest(options=options),
                self.assertRaises(ValueError),
                sql.snapshot(**options),
            ):
                self.fail("Invalid request opened a snapshot")
        suite = evaluation(rankings.Result("A", 99))
        reports = {
            "X": {
                "offerings": [
                    offer("X", "A"),
                    offer(
                        "X",
                        "A",
                        deployment="dedicated",
                        targets={"Experts": "supported"},
                    ),
                ]
            }
        }
        with sql.snapshot(
            evaluations=[suite],
            reports=reports,
            rank=16,
            targets=iter(["Experts", "Attention", "Experts"]),
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT target, rank FROM requirements ORDER BY target"
                ).fetchall(),
                [("Attention", 16), ("Experts", 16)],
            )
            self.assertEqual(
                data.db.execute("SELECT status FROM routes").fetchall(),
                [("review",)] * 2,
            )
            self.assertEqual(
                data.db.execute("SELECT count(*) FROM eligible_offerings").fetchone(),
                (0,),
            )

    def test_filter_before_ranking_and_count_each_participant_once(self):
        suite = evaluation(
            rankings.Result("A", 99),
            rankings.Result("B", 90, base_ids=(("X", "x/b"),)),
            rankings.Result("C", 80),
        )
        reports = {
            "X": {"offerings": [offer("X", "x/b", 16), offer("X", "C")]},
            "Y": {"offerings": [offer("Y", "B", 16)]},
        }
        with sql.snapshot(
            evaluations=[suite], reports=reports, rank=32, targets=["Attention"]
        ) as data:
            all_results = data.leaderboards("SELECT result_id FROM results")
            self.assertEqual(all_results, rankings.leaderboards(evaluations=[suite]))
            available = data.leaderboards("SELECT result_id, route_id FROM matches")
            self.assertEqual(
                available,
                rankings.leaderboards(
                    evaluations=[suite],
                    reports=reports.values(),
                    deployment="serverless",
                ),
            )
            self.assertEqual([r["position"] for r in available[0]["ranked"]], [1, 2])
            (compatible,) = data.leaderboards(
                "SELECT result_id, route_id FROM eligible_offerings "
                "WHERE deployment = :deployment",
                {"deployment": "serverless"},
            )
            (winner,) = compatible["ranked"]
            self.assertEqual((winner["model_version"], winner["position"]), ("C", 1))
            self.assertEqual([h["host"] for h in winner["hosts"]], ["X"])

    def test_repeat_selection_preserves_exact_bounds_and_empty_boards(self):
        first = evaluation(
            rankings.Result("A", "66.0"),
            rankings.Result("B", Fraction(66)),
            rankings.Result("C", None),
        )
        second = replace(first, version="2", results=())
        with sql.snapshot(evaluations=iter([first, second]), task="terminal") as data:
            query = "SELECT result_id FROM results"
            expected = rankings.leaderboards(evaluations=[first, second])
            self.assertEqual(data.leaderboards(query), expected)
            one, empty = data.leaderboards(query + " WHERE model_version = ?", ("A",))
            self.assertEqual(one["ranked"][0]["position"], 1)
            self.assertEqual(empty["ranked"], [])
            one["ranked"][0]["reported_scores"].clear()
            self.assertEqual(data.leaderboards(query), expected)
            self.assertEqual(
                data.db.execute("SELECT DISTINCT task FROM evaluations").fetchall(),
                [("terminal",)],
            )
            with self.assertRaises(sqlite3.OperationalError):
                data.db.execute("DELETE FROM results")
        with self.assertRaises(sqlite3.ProgrammingError):
            data.db.execute("SELECT 1")

    def test_review_conflicts_and_target_checks_agree_with_compare(self):
        a = offer("X", "A")
        reports = {
            "X": {
                "offerings": [
                    a,
                    a,
                    offer("X", "B"),
                    offer("X", "B", 16),
                    offer("X", "C"),
                    offer("X", "D", targets={"Attention": "ignored"}),
                    offer("X", "E", min_rank=None),
                ],
                "review": [
                    {"base_id": "C", "deployment": "serverless", "reason": "stale"},
                    {"base_id": "F", "deployment": "serverless", "reason": "missing"},
                ],
            }
        }
        with sql.snapshot(reports=reports, rank=16, targets="Attention") as data:
            decisions = data.db.execute(
                "SELECT base_id, status, reason FROM routes ORDER BY base_id"
            ).fetchall()
            self.assertEqual(len(decisions), 6)
            for model, status, reason in decisions:
                result = providers.compare(
                    model,
                    reports=reports,
                    deployment="serverless",
                    adapter_version="v1",
                    rank=16,
                    targets="Attention",
                    workload=providers.Workload(10, 20, "Fixed"),
                )
                (row,) = [r for r in result[status] if r["base_id"] == model]
                self.assertEqual(row.get("reason"), reason)


class ComparisonTests(unittest.TestCase):
    def test_select_the_same_provider_across_all_five_comparisons(self):
        model, deployment, product = "Lab/1", "serverless", "Inference API"
        day, when = "2026-10-01", "2026-10-01T12:00:00Z"
        load = providers.Workload(500, 10, "warm")
        hosts = ("X", "Y")
        reports, timings, quotes, subscriptions, rules, lookups = {}, {}, [], [], [], {}
        for host in hosts:
            url = f"https://example.org/{host}"
            reports[host] = {"offerings": [offer(host, model)]}
            timings[host, model, deployment] = providers.Measurement(
                adapter_version="v1",
                rank=16,
                targets="Attention",
                workload=load,
                value=50,
                statistic="p50",
                unit="ms",
                source_url=url,
                source_date=day,
            )
            quotes.append(
                pricing.Quote(
                    offer=pricing.Offer(model, host, model, "world", "standard"),
                    short=pricing.Rates(1 if host == "X" else 2, 1),
                    source_url=url,
                    retrieved_at=when,
                )
            )
            subscriptions.append(
                plans.Plan(
                    provider=host,
                    product=product,
                    name="Base",
                    billing="metered",
                    eligibility="Account",
                    checked_on=day,
                    source_url=url,
                    offers=(plans.Offer(model_version=model, features=("adapters",)),),
                )
            )
            rules.append(
                access.Rule(
                    provider=host,
                    product=product,
                    model_version=model,
                    access_tier="Standard",
                    path="individual",
                    program=None,
                    safeguards="standard_safeguards",
                    requirements=(
                        access.Requirement("model_access", (True,), "unavailable"),
                    ),
                    source_url=url,
                    checked_on=day,
                )
            )
            clause = terms.Clause(
                key="measure",
                use="benchmarking",
                action="measure latency",
                section="1",
                status="restricted" if host == "X" else "permitted",
                conditions="Internal",
            )
            version = terms.Version(
                source_url=url,
                scopes=(terms.Scope(product, deployment),),
                clauses=(clause,),
            )
            lookups[host] = {
                "provider": host,
                "product": product,
                "deployment": deployment,
                "use": "benchmarking",
                "history": [terms.Check(host, host, when, version)],
            }
        with sql.snapshot(
            evaluations=[evaluation(rankings.Result(model, 90))],
            reports=reports,
            rank=16,
            targets="Attention",
            pricing={
                "base": {
                    "model_version": model,
                    "requests": [pricing.Request(500, 10)],
                    "quotes": quotes,
                }
            },
            workloads={
                "adapted": {
                    "model_version": model,
                    "deployment": deployment,
                    "workload": load,
                    "adapter_version": "v1",
                    "latency": timings,
                }
            },
            plans={
                "service": {
                    "features": ["adapters"],
                    "plans": subscriptions,
                    "as_of": day,
                }
            },
            access={
                "account": {
                    "conditions": access.Conditions(
                        path="individual", model_access=True
                    ),
                    "rules": rules,
                    "as_of": day,
                }
            },
            terms=lookups,
        ) as data:
            query = """
                SELECT m.result_id, m.route_id FROM workload_matches m
                JOIN workload_metrics w USING (comparison, route_id)
                JOIN routes r USING (route_id)
                JOIN results s USING (result_id)
                JOIN api_prices p ON p.provider=r.host AND p.model_version=s.model_version
                JOIN plan_offers o ON o.model_version=s.model_version
                JOIN plans b ON b.plan_id=o.plan_id AND b.provider=r.host
                JOIN access_decisions a ON a.provider=r.host AND a.product=b.product
                    AND a.model_version=s.model_version
                JOIN terms t ON t.provider=r.host AND t.product=b.product
                    AND t.deployment=r.deployment AND t.role='host'
                WHERE m.comparison='adapted' AND w.metric='latency' AND w.score_high <= '100'
                    AND p.comparison='base' AND p.outcome='ranked' AND p.total <= ?
                    AND b.comparison='service' AND b.outcome='providers'
                    AND a.comparison='account' AND a.status='standard_safeguards'
                    AND t.use='benchmarking' AND t.outcome='results' AND t.status='permitted'
            """
            # Only X meets the tighter base price, and only Y permits measurement.
            self.assertEqual(data.leaderboards(query, ("0.001",))[0]["ranked"], [])
            (selected,) = data.leaderboards(query, ("0.002",))[0]["ranked"]
            self.assertEqual([item["host"] for item in selected["hosts"]], ["Y"])
            self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_queries_require_names_and_workloads_share_adapter_requirements(self):
        for options, error in (
            ({"plans": []}, TypeError),
            ({"access": {" ": {}}}, ValueError),
            ({"terms": {"via": None}}, ValueError),
            ({"workloads": {"sample": {}}}, ValueError),
        ):
            with (
                self.subTest(options=options),
                self.assertRaises(error),
                sql.snapshot(**options),
            ):
                self.fail("Invalid comparison opened a snapshot")

    def test_disputed_and_incomplete_quotes_cannot_win_on_a_partial_cost(self):
        price = pricing.Quote(
            offer=pricing.Offer("A", "X", "id", "world", "default"),
            short=pricing.Rates(Fraction(2, 3), None, fee=0),
            per_tokens=1,
            source_url="https://example.org/pricing",
            retrieved_at="2026-10-01T00:00:00Z",
        )
        changed = replace(price, short=pricing.Rates(3, 1))
        options = {"model_version": "A", "requests": [pricing.Request(2, 1)]}
        with sql.snapshot(
            pricing={
                "conflict": dict(options, quotes=[price, changed, price]),
                "incomplete": dict(options, quotes=[price]),
            }
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison, reason, total, count(*) FROM api_prices "
                    "JOIN api_quotes USING (price_id) GROUP BY price_id ORDER BY comparison"
                ).fetchall(),
                [
                    ("conflict", "conflicting_quotes", None, 2),
                    ("incomplete", "missing_rate", None, 1),
                ],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT b.band, r.uncached, b.uncached, b.output, b.fee, b.total "
                    "FROM api_bills b JOIN api_quotes USING (price_id) "
                    "JOIN api_rates r USING (quote_id, band)"
                ).fetchall(),
                [("flat", "2/3", "4/3", None, "0", None)],
            )

    def test_hosted_api_quotes_keep_bands_and_delivery_decisions_separate(self):
        requests = [pricing.Request(272000, 1000), pricing.Request(272001, 1000)]
        options = {
            "model_version": "gpt-6-luna",
            "requests": requests,
            "quotes": pricing.LUNA,
        }
        cases = {"now": options, "later": dict(options, max_batch_hours=24)}
        with sql.snapshot(pricing=cases) as data:
            for name, args in cases.items():
                report = pricing.compare(**args)
                expected = {
                    (
                        row["offer"]["provider_id"],
                        row["offer"]["tier"],
                        group,
                        row["position"],
                        row.get("reason"),
                        str(Fraction(*row["total"])) if row["total"] else None,
                    )
                    for group in ("ranked", "unranked", "excluded")
                    for row in report[group]
                }
                self.assertEqual(
                    set(
                        data.db.execute(
                            "SELECT provider_id, tier, outcome, position, reason, total "
                            "FROM api_prices WHERE comparison = ?",
                            (name,),
                        )
                    ),
                    expected,
                )
            self.assertEqual(
                data.db.execute(
                    "SELECT input_tokens, band, b.total FROM api_bills b "
                    "JOIN api_requests USING (request_id) JOIN api_prices p USING (price_id) "
                    "WHERE p.comparison='now' AND provider='OpenAI' AND tier='Standard' "
                    "ORDER BY ordinal"
                ).fetchall(),
                [(272000, "short", "277/10000"), (272001, "long", "275751/5000000")],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT count(*) FROM api_prices WHERE comparison='later' AND total < ?",
                    ("1/20",),
                ).fetchone(),
                (1,),
            )
            self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_workload_metrics_use_the_exact_route_adapter_and_workload(self):
        suite = evaluation(
            rankings.Result("A", 99), rankings.Result("B", 80, base_ids=(("X", "x/b"),))
        )
        route = ("X", "x/b", "serverless")
        reports = {"X": {"offerings": iter([offer("X", "x/b"), offer("X", "A", 8)])}}
        load = providers.Workload(900, 100, settings="warm")
        source = {
            "adapter_version": "v2",
            "rank": 16,
            "targets": "Attention",
            "source_date": "2026-10-01",
            "source_url": "https://example.org",
        }
        price = providers.Price(
            **source,
            input_rate=1,
            output_rate=5,
            per_tokens=1000000,
            adapter_charge=Fraction(1, 10000),
            currency="USD",
            settings="warm",
        )
        timing = providers.Measurement(
            **source, workload=load, unit="ms", statistic="p50", value="80.0"
        )
        short = {
            "model_version": "B",
            "base_ids": {"X": "x/b"},
            "deployment": "serverless",
            "adapter_version": "v2",
            "workload": load,
            "prices": {route: price},
            "latency": {route: timing},
            "throughput": {route: replace(timing, adapter_version="v1")},
        }
        cases = {
            "short": short,
            "long": dict(short, workload=replace(load, output_tokens=900)),
            "other": dict(short, model_version="A"),
        }
        with sql.snapshot(
            evaluations=[suite],
            reports=reports,
            rank=16,
            targets=iter(["Attention"]),
            workloads=cases,
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT metric, score_low, score_high, reason FROM workload_metrics "
                    "WHERE comparison='short' ORDER BY metric"
                ).fetchall(),
                [
                    ("cost", "3/2000", "3/2000", None),
                    ("latency", "1599/20", "1601/20", None),
                    ("throughput", None, None, "different_adapter"),
                ],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT reason FROM workload_metrics WHERE comparison='long' AND metric='latency'"
                ).fetchone(),
                ("different_workload",),
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison FROM workload_matches ORDER BY comparison"
                ).fetchall(),
                [("long",), ("short",)],
            )
            (board,) = data.leaderboards(
                """
                SELECT result_id, route_id FROM workload_matches
                JOIN workload_metrics USING (comparison, route_id)
                WHERE metric='cost' AND score_high <= ?
            """,
                ("0.002",),
            )
            self.assertEqual(
                [(r["model_version"], r["position"]) for r in board["ranked"]],
                [("B", 1)],
            )
            self.assertEqual(board["ranked"][0]["hosts"][0]["base_id"], "x/b")
            self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_uncertain_performance_and_repeated_review_items_keep_their_evidence(self):
        load = providers.Workload(500, 100, "warm")
        pending = {"base_id": "A", "deployment": "serverless"}
        reports = {host: {"offerings": [offer(host, "A")]} for host in ("X", "Y")}
        reports["Z"] = {
            "offerings": [],
            "review": [
                dict(pending, reason="stale"),
                dict(pending, reason="unconfirmed"),
            ],
        }
        measurement = providers.Measurement(
            rank=16,
            targets="Attention",
            adapter_version="v1",
            value="80",
            unit="tokens/s",
            statistic="mean",
            workload=load,
            source_date="2026-10-01",
            source_url="https://example.org/timings",
        )
        inputs = {
            "model_version": "A",
            "deployment": "serverless",
            "adapter_version": "v1",
            "workload": load,
            "throughput": {(host, "A", "serverless"): measurement for host in reports},
        }
        with sql.snapshot(
            reports=reports, rank=16, targets="Attention", workloads={"run": inputs}
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT outcome,reason,position,position_low,position_high FROM workload_metrics "
                    "WHERE metric='throughput'"
                ).fetchall(),
                [("unranked", "ambiguous_precision", None, 1, 2)] * 2,
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT reason, count(*) FROM workload_metrics WHERE metric != 'throughput' "
                    "GROUP BY reason ORDER BY reason"
                ).fetchall(),
                [("missing_measurement", 2), ("missing_price", 2)],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT r.reason FROM workload_routes w JOIN reviews r USING(route_id) "
                    "WHERE w.status='review' ORDER BY ordinal"
                ).fetchall(),
                [("stale",), ("unconfirmed",)],
            )

    def test_plans_keep_quota_and_features_on_the_matching_offer(self):
        day = "2026-12-27"
        options = {
            "access": "free",
            "endpoint": "/api/v2/language/models/free",
            "as_of": day,
        }
        with sql.snapshot(
            plans={
                "within": dict(options, requests=100),
                "over": dict(options, requests=101),
                "cached": {"features": iter(["context_caching"]), "as_of": day},
            }
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison, name, outcome, reason FROM plans ORDER BY comparison"
                ).fetchall(),
                [
                    ("cached", "Paid", "providers", None),
                    ("over", "Free", "excluded", "limit_exceeded"),
                    ("within", "Free", "providers", None),
                ],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT provider, model_version, checked_on FROM plans "
                    "JOIN plan_offers USING (plan_id) JOIN plan_features USING (offer_id) "
                    "JOIN plan_sources USING (plan_id) WHERE feature='context_caching'"
                ).fetchall(),
                [("Google", "gemini-3.1-flash-lite", day)],
            )

    def test_plans_choose_whole_readings_and_keep_conflicts_out_of_offers(self):
        free, paid = plans.PUBLISHED[-2:]
        newer = replace(paid, checked_on="2026-12-28")
        other = replace(free, billing="metered", source_url="https://example.org/plans")
        with sql.snapshot(
            plans={
                "expired": {
                    "plans": [replace(free, expires_on=free.checked_on)],
                    "as_of": free.checked_on,
                },
                "conflict": {"plans": [free, other], "as_of": free.checked_on},
                "withdrawn": {
                    "plans": [free, newer],
                    "as_of": newer.checked_on,
                    "access": "free",
                },
                "empty": {"plans": []},
            }
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison,outcome,reason FROM plans ORDER BY comparison"
                ).fetchall(),
                [
                    ("conflict", "review", "conflict"),
                    ("expired", "excluded", "expired"),
                ],
            )
            changes = data.db.execute(
                "SELECT observation_json FROM plan_sources JOIN plans USING(plan_id) "
                "WHERE comparison='conflict' ORDER BY ordinal"
            ).fetchall()
            self.assertEqual(
                [json.loads(row[0])["billing"] for row in changes], ["free", "metered"]
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison FROM plans JOIN plan_offers USING(plan_id)"
                ).fetchall(),
                [("expired",)],
            )
            self.assertTrue(
                data.db.execute(
                    "SELECT as_of FROM plan_queries WHERE comparison='empty'"
                ).fetchone()[0]
            )

    def test_access_decisions_include_ordered_checks_and_unknowns(self):
        facts = access.Conditions(
            path="workspace",
            model_access=True,
            request_enabled=True,
            workspace_approval="Daybreak Blue",
            user_tier="Daybreak Blue",
        )
        args = {
            "conditions": facts,
            "provider": "OpenAI",
            "product": "Codex",
            "as_of": "2026-12-16",
            "access_tier": "Daybreak Blue",
            "model_version": "GPT-6 Astra",
        }
        with sql.snapshot(
            access={
                "known": args,
                "missing": dict(args, rules=[]),
                "unknown": dict(args, conditions=replace(facts, model_access=None)),
            }
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison, outcome, status, reason FROM access_decisions ORDER BY comparison"
                ).fetchall(),
                [
                    ("known", "results", "standard_safeguards", "workspace_approval"),
                    ("missing", "review", "unknown", "missing_rule"),
                    ("unknown", "review", "unknown", "model_access"),
                ],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT condition FROM access_decisions JOIN access_rules USING (decision_id) "
                    "JOIN access_requirements USING (rule_id) WHERE comparison='known' ORDER BY ordinal"
                ).fetchall(),
                [
                    (r["condition"],)
                    for r in access.compare(**args)["rules"][0]["requirements"]
                ],
            )
            self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_terms_retain_failed_checks_and_pending_editions(self):
        scope = terms.Scope("API", "serverless")
        clause = terms.Clause(
            key="test",
            use="benchmarking",
            action="publish",
            status="restricted",
            section="1",
            conditions="approval",
        )
        version = terms.Version(
            source_url="https://example.org/terms", scopes=(scope,), clauses=(clause,)
        )
        first = terms.Check("demo", "X", "2026-10-01T12:00:00Z", version)
        pending = replace(
            first,
            checked_at="2026-10-03T12:00:00Z",
            version=replace(
                version,
                effective_date="2026-11-01",
                clauses=(replace(clause, status="permitted"),),
            ),
        )
        failed = replace(first, checked_at="2026-10-04T12:00:00Z", version=None)
        args = {
            "provider": "X",
            "product": "API",
            "deployment": "serverless",
            "use": "benchmarking",
            "history": [pending, first, failed],
        }
        with sql.snapshot(
            terms={"latest": args, "before": dict(args, as_of=pending.checked_at)}
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison, status, outcome, reason, checked_at, attempted_at "
                    "FROM terms ORDER BY comparison"
                ).fetchall(),
                [
                    (
                        "before",
                        "restricted",
                        "results",
                        None,
                        first.checked_at,
                        pending.checked_at,
                    ),
                    (
                        "latest",
                        "restricted",
                        "review",
                        "stale",
                        first.checked_at,
                        failed.checked_at,
                    ),
                ],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT count(*),count(version_json) FROM term_checks WHERE comparison='latest'"
                ).fetchone(),
                (3, 2),
            )
            self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_terms_do_not_transfer_a_hosts_clause_to_its_intermediary(self):
        args = {
            "provider": "Fireworks",
            "product": "Inference API",
            "deployment": "serverless",
            "use": "benchmarking",
            "as_of": "2026-12-24T19:47:30Z",
        }
        with sql.snapshot(
            terms={"direct": args, "via": dict(args, intermediary="Gateway")}
        ) as data:
            self.assertEqual(
                data.db.execute(
                    "SELECT comparison, role, outcome, status, reason FROM terms ORDER BY comparison, role"
                ).fetchall(),
                [
                    ("direct", "host", "results", "restricted", None),
                    ("via", "host", "review", "restricted", "scope"),
                    ("via", "intermediary", "review", None, "missing"),
                ],
            )
            self.assertEqual(
                data.db.execute(
                    "SELECT section, source_url FROM terms WHERE comparison='direct'"
                ).fetchone(),
                tuple(
                    terms.compare(**args)["results"][0][k]
                    for k in ("section", "source_url")
                ),
            )
            self.assertFalse(data.db.execute("PRAGMA foreign_key_check").fetchall())


if __name__ == "__main__":
    unittest.main()
