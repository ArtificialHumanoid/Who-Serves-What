"""Offline comparisons of quotes and measurements for imported adapters."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from unittest.mock import patch

from who_serves_what import providers
from who_serves_what.providers import Measurement, Price, Workload

MODEL = "Lab/Alpha-1"
ADAPTER_VERSION = "Lab/Summary@v1"
SETTINGS = "US East, warm adapter, uncached input"
LOAD = Workload(900, 100, settings=SETTINGS)
SOURCE = {"source_date": "2026-10-04", "source_url": "https://example.org/prices"}
QUOTE = Price(
    adapter_version=ADAPTER_VERSION,
    rank=16,
    targets=("Attention",),
    input_rate="1.00",
    output_rate="5.00",
    per_tokens=1000,
    adapter_charge="0.10",
    currency="USD",
    settings=SETTINGS,
    **SOURCE,
)
TTFT = Measurement(
    adapter_version=ADAPTER_VERSION,
    rank=16,
    targets=("Attention",),
    value=80,
    workload=LOAD,
    statistic="p50",
    unit="ms",
    source_date="2026-10-05",
    source_url="https://example.org/timings",
)
SPEED = replace(TTFT, value=50, unit="tokens/s", statistic="mean")


def key(host, base_id=MODEL, deployment="serverless"):
    return host, base_id, deployment


def report(host, **changes):
    offering = {
        "host": host,
        "base_id": MODEL,
        "base_name": "Alpha",
        "deployment": "serverless",
        "adapter_support": "external",
        "min_rank": 4,
        "max_rank": 16,
        "targets": {"Attention": "supported"},
    }
    return {
        "offerings": [{**offering, **changes}],
        "review": [],
        "sources": {"guide": f"https://example.org/{host}/guide"},
        "checked_at": "2026-10-04T12:00:00+00:00",
    }


def compare(*hosts, **changes):
    options = {
        "model_version": MODEL,
        "adapter_version": ADAPTER_VERSION,
        "reports": {host: report(host) for host in hosts},
        "rank": 16,
        "targets": ["Attention"],
        "deployment": "serverless",
        "workload": LOAD,
    }
    return providers.compare(**{**options, **changes})


def order(board):
    return [(row["host"], row["position"]) for row in board["ranked"]]


def reasons(rows):
    return {row["host"]: row["reason"] for row in rows}


class ProviderTests(unittest.TestCase):
    def test_request_and_evidence_require_a_nonblank_adapter_version(self):
        for version in (None, "", "  ", 1):
            with (
                self.subTest(version=version),
                self.assertRaisesRegex(ValueError, "adapter version"),
            ):
                compare("A", adapter_version=version)
            for record in (QUOTE, TTFT):
                with (
                    self.subTest(version=version, record=type(record).__name__),
                    self.assertRaisesRegex(ValueError, "adapter version"),
                ):
                    replace(record, adapter_version=version)

    def test_target_order_and_repetition_do_not_change_the_adapter(self):
        targets = ["Experts", "Attention", "Experts"]
        quote = replace(QUOTE, targets=iter(targets))
        timing = replace(TTFT, targets=targets)
        targets.clear()
        result = compare(
            reports={
                "A": report(
                    "A", targets={"Attention": "supported", "Experts": "supported"}
                )
            },
            targets=["Attention", "Experts"],
            prices={key("A"): quote},
            latency={key("A"): timing},
        )
        for metric in ("cost", "latency"):
            self.assertEqual(order(result[metric]), [("A", 1)])
            self.assertEqual(
                result[metric]["ranked"][0]["evidence"]["targets"], result["targets"]
            )
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_evidence_requires_a_positive_rank_and_at_least_one_named_target(self):
        for record in (QUOTE, TTFT):
            for change in (
                {"rank": 0},
                {"rank": True},
                {"targets": []},
                {"targets": [" "]},
                {"targets": [None]},
            ):
                with (
                    self.subTest(record=type(record).__name__, change=change),
                    self.assertRaises(ValueError),
                ):
                    replace(record, **change)

    def test_empty_or_exhausted_targets_cannot_bypass_a_blocked_target(self):
        reports = {"A": report("A", targets={"Experts": "blocked"})}
        targets = iter(["Experts"])
        first = compare(reports=reports, targets=targets)
        self.assertEqual(reasons(first["excluded"]), {"A": "blocked_target"})
        for empty in (targets, [], (), "", ["  "]):
            with self.subTest(targets=empty), self.assertRaises(ValueError):
                compare(
                    reports=reports,
                    targets=empty,
                    workload=replace(LOAD, input_tokens=100),
                )

    def test_review_hosts_must_agree_with_the_report_before_filtering(self):
        entry = {
            "base_id": MODEL,
            "deployment": "serverless",
            "reason": "api_disagrees",
        }
        data = {"offerings": [], "review": [entry]}
        for item in (entry, dict(entry, host="A")):
            result = compare(reports={"A": dict(data, review=[item])})
            self.assertEqual(result["review"], [dict(entry, host="A")])
        self.assertNotIn("host", entry)
        for deployment in ("serverless", "dedicated"):
            data["review"] = [dict(entry, host="B", deployment=deployment)]
            with (
                self.subTest(deployment=deployment),
                self.assertRaisesRegex(ValueError, "host"),
            ):
                compare(reports={"A": data})

    def test_compatible_offers_cannot_reuse_evidence_for_another_adapter(self):
        supported = {"Attention": "supported", "Experts": "supported"}
        reports = {host: report(host, targets=supported) for host in ("A", "B")}
        for change in (
            {"adapter_version": "Lab/Summary@v2"},
            {"adapter_version": "Lab/summary@v1"},
            {"rank": 4},
            {"targets": ["Experts"]},
            {"targets": ["Attention", "Experts"]},
        ):
            with self.subTest(change=change):
                result = compare(
                    reports=reports,
                    prices={key("A"): QUOTE, key("B"): replace(QUOTE, **change)},
                    latency={key("A"): replace(TTFT, **change), key("B"): TTFT},
                    throughput={key("A"): SPEED, key("B"): replace(SPEED, **change)},
                    **change,
                )
                self.assertEqual(len(result["eligible"]), 2)
                version = change.get("adapter_version", ADAPTER_VERSION)
                self.assertEqual(result["adapter_version"], version)
                for metric, winner in (
                    ("cost", "B"),
                    ("latency", "A"),
                    ("throughput", "B"),
                ):
                    self.assertEqual(order(result[metric]), [(winner, 1)])
                    (ranked,) = result[metric]["ranked"]
                    self.assertEqual(ranked["evidence"]["adapter_version"], version)
                    (other,) = result[metric]["unranked"]
                    self.assertEqual(other["reason"], "different_adapter")
                    self.assertEqual(
                        other["evidence"]["adapter_version"], ADAPTER_VERSION
                    )
                    self.assertEqual(other["evidence"]["rank"], 16)
                    self.assertEqual(other["evidence"]["targets"], ["Attention"])
                    self.assertIsNone(other["score"])
                self.assertEqual(json.loads(json.dumps(result)), result)

    def test_snapshot_keeps_collector_and_metric_sources_separate(self):
        data = report("A")
        result = compare(reports={"A": data}, prices={key("A"): QUOTE})
        metadata = result["report_metadata"]["A"]
        self.assertEqual(metadata["checked_at"], data["checked_at"])
        self.assertEqual(metadata["sources"], data["sources"])
        self.assertEqual(
            result["cost"]["ranked"][0]["evidence"]["source_date"], QUOTE.source_date
        )
        saved = deepcopy(result)
        data["offerings"][0]["targets"].clear()
        data["sources"].clear()
        self.assertEqual(saved, result)

    def test_token_mix_reverses_the_cheapest_host_and_preserves_the_bill(self):
        prices = {
            key("A"): QUOTE,
            key("B"): replace(
                QUOTE, input_rate=3000, output_rate=1000, per_tokens=1_000_000
            ),
        }
        first = compare("B", "A", prices=prices)
        second = compare(
            "A", "B", prices=prices, workload=Workload(100, 900, settings=SETTINGS)
        )
        self.assertEqual(order(first["cost"]), [("A", 1), ("B", 2)])
        self.assertEqual(order(second["cost"]), [("B", 1), ("A", 2)])
        a, b = first["cost"]["ranked"]
        self.assertEqual((a["score"], b["score"]), (1.5, 2.9))
        self.assertEqual(first["cost"]["unit"], "USD")
        self.assertEqual(
            a["calculation"],
            {
                "input_cost": [9, 10],
                "output_cost": [1, 2],
                "adapter_charge": [1, 10],
            },
        )
        self.assertEqual(a["score_bounds"], [[3, 2], [3, 2]])
        self.assertEqual(a["evidence"]["input_rate"], "1.00")
        self.assertEqual(b["evidence"]["per_tokens"], 1_000_000)
        self.assertEqual(b["evidence"]["source_url"], SOURCE["source_url"])
        self.assertEqual(first["workload"]["input_tokens"], 900)
        self.assertEqual(json.loads(json.dumps(first, allow_nan=False)), first)

    def test_compatibility_precedes_three_independent_rankings(self):
        reports = {h: report(h) for h in ("A", "B", "Fast")}
        reports["Fast"] = report("Fast", max_rank=8)
        before = deepcopy(reports)
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
            result = compare(
                reports=reports,
                prices={key("Fast"): QUOTE, key("A"): QUOTE},
                latency={
                    key("Fast"): replace(TTFT, value=1),
                    key("A"): TTFT,
                    key("B"): replace(TTFT, value=90),
                },
                throughput={
                    key("Fast"): replace(SPEED, value=1000),
                    key("A"): SPEED,
                    key("B"): replace(SPEED, value=100),
                },
            )
        self.assertEqual(reports, before)
        self.assertEqual(reasons(result["excluded"]), {"Fast": "rank_out_of_range"})
        self.assertEqual(order(result["cost"]), [("A", 1)])
        self.assertEqual(order(result["latency"]), [("A", 1), ("B", 2)])
        self.assertEqual(order(result["throughput"]), [("B", 1), ("A", 2)])
        self.assertEqual(reasons(result["cost"]["unranked"]), {"B": "missing_price"})
        first = result["latency"]["ranked"][0]
        self.assertEqual(first["score"], 80)
        self.assertEqual(first["evidence"]["source_date"], TTFT.source_date)
        self.assertEqual(first["evidence"]["workload"], result["workload"])
        self.assertEqual(result["latency"]["unit"], "ms")
        self.assertTrue(result["throughput"]["higher_is_better"])

    def test_missing_rates_and_unknown_adapter_charges_never_mean_free(self):
        free = replace(QUOTE, input_rate=0, output_rate=0, adapter_charge=0)
        for field in ("input_rate", "output_rate", "adapter_charge"):
            prices = {key("A"): free, key("B"): replace(free, **{field: None})}
            with self.subTest(field=field):
                board = compare("A", "B", prices=prices)["cost"]
                self.assertEqual(order(board), [("A", 1)])
                self.assertEqual(board["ranked"][0]["score"], 0)
                (row,) = board["unranked"]
                self.assertIsNone(row["position"])
                self.assertIsNone(row["score"])
                self.assertEqual(row["reason"], "missing_price")

    def test_exact_charge_breaks_a_display_tie_and_equal_prices_share_a_position(self):
        zero = replace(QUOTE, adapter_charge=0)
        prices = {
            key("A"): replace(zero, adapter_charge=Fraction(1, 10**25)),
            key("B"): zero,
            key("C"): replace(zero, input_rate=1, output_rate=5),
        }
        board = compare("C", "A", "B", prices=prices)["cost"]
        self.assertEqual(order(board), [("B", 1), ("C", 1), ("A", 3)])
        first, _, third = board["ranked"]
        self.assertEqual(first["score"], third["score"])
        self.assertGreater(Fraction(*third["score_bounds"][0]), Fraction(7, 5))
        json.dumps(board, allow_nan=False)

    def test_incomparable_evidence_only_affects_its_own_metric(self):
        for measurement, reason in (
            (replace(TTFT, statistic="p95"), "different_statistic"),
            (replace(TTFT, unit="s"), "different_unit"),
            (
                replace(TTFT, workload=replace(LOAD, input_tokens=80)),
                "different_workload",
            ),
            (
                replace(TTFT, workload=replace(LOAD, output_tokens=80)),
                "different_workload",
            ),
            (
                replace(TTFT, workload=replace(LOAD, settings="cold")),
                "different_workload",
            ),
            (
                replace(TTFT, workload=replace(LOAD, concurrency=2)),
                "different_workload",
            ),
            (replace(TTFT, source_date=""), "missing_source"),
            (replace(TTFT, source_url=None), "missing_source"),
            (replace(TTFT, value=None), "missing_measurement"),
        ):
            with self.subTest(measurement=measurement):
                result = compare(
                    "A",
                    latency={key("A"): measurement},
                    prices={key("A"): QUOTE},
                    throughput={key("A"): SPEED},
                )
                self.assertEqual(order(result["latency"]), [])
                self.assertEqual(reasons(result["latency"]["unranked"]), {"A": reason})
                self.assertEqual(order(result["cost"]), [("A", 1)])
                self.assertEqual(order(result["throughput"]), [("A", 1)])

    def test_compatibility_review_never_counts_as_a_confirmed_offer(self):
        reports = {
            "High": report("High", max_rank=8),
            "Low": report("Low", min_rank=20, max_rank=32),
            "Unknown": report("Unknown", min_rank=None),
            "Unclear": report("Unclear", targets={"Attention": "unspecified"}),
            "Absent": report("Absent", targets=None),
            "Blocked": report(
                "Blocked", min_rank=None, targets={"Attention": "blocked"}
            ),
            "Ignored": report("Ignored", targets={"Attention": "ignored"}),
            "Ready": report("Ready"),
            "Review": {
                "offerings": [],
                "review": [
                    {
                        "base_id": MODEL,
                        "deployment": "serverless",
                        "reason": "api_disagrees",
                    }
                ],
            },
        }
        result = compare(reports=reports, prices={key(h): QUOTE for h in reports})
        self.assertEqual(order(result["cost"]), [("Ready", 1)])
        self.assertEqual(
            reasons(result["review"]),
            {
                "Unknown": "unknown_rank",
                "Unclear": "unknown_target",
                "Absent": "unknown_target",
                "Review": "api_disagrees",
            },
        )
        self.assertEqual(
            reasons(result["excluded"]),
            {
                "High": "rank_out_of_range",
                "Low": "rank_out_of_range",
                "Blocked": "blocked_target",
                "Ignored": "ignored_target",
            },
        )

    def test_price_terms_currency_sources_and_units_are_required(self):
        prices = {
            key("A"): replace(QUOTE, currency="EUR"),
            key("B"): replace(QUOTE, settings="batch"),
            key("C"): replace(QUOTE, source_date=None),
            key("D"): replace(QUOTE, per_tokens=None),
        }
        result = compare("A", "B", "C", "D", prices=prices, latency={key("B"): TTFT})
        self.assertEqual(
            reasons(result["cost"]["unranked"]),
            {
                "A": "different_currency",
                "B": "different_settings",
                "C": "missing_source",
                "D": "missing_price",
            },
        )
        self.assertEqual(order(result["latency"]), [("B", 1)])
        result = compare("A", currency="EUR", prices=prices)
        self.assertEqual(order(result["cost"]), [("A", 1)])

    def test_measurements_keep_precision_and_rank_by_the_selected_statistic(self):
        readings = {
            key("A"): replace(TTFT, value="1.0", statistic="p95"),
            key("B"): replace(TTFT, value=1, statistic="p95"),
            key("C"): replace(TTFT, value=2, statistic="p95"),
            key("D"): TTFT,
        }
        result = compare(
            "A",
            "B",
            "C",
            "D",
            latency=readings,
            latency_statistic="p95",
            throughput={key("C"): SPEED},
            throughput_statistic="p90",
        )
        board = result["latency"]
        self.assertEqual(order(board), [("C", 3)])
        self.assertEqual(
            reasons(board["unranked"]),
            {
                "A": "ambiguous_precision",
                "B": "ambiguous_precision",
                "D": "different_statistic",
            },
        )
        a = next(r for r in board["unranked"] if r["host"] == "A")
        self.assertEqual(a["evidence"]["value"], "1.0")
        self.assertEqual(a["score_bounds"], [[19, 20], [21, 20]])
        self.assertEqual(a["position_bounds"], [1, 2])
        self.assertEqual(order(result["throughput"]), [])

    def test_no_output_tokens_have_a_cost_but_no_generation_measurements(self):
        load = replace(LOAD, output_tokens=0)
        result = compare(
            "A",
            workload=load,
            prices={key("A"): QUOTE},
            latency={key("A"): replace(TTFT, workload=load)},
            throughput={key("A"): replace(SPEED, workload=load)},
        )
        self.assertEqual(result["cost"]["ranked"][0]["score"], 1)
        for metric in ("latency", "throughput"):
            self.assertEqual(
                reasons(result[metric]["unranked"]), {"A": "no_output_tokens"}
            )

    def test_dedicated_measurements_cannot_borrow_serverless_prices(self):
        host = "A"
        dedicated = report(host, deployment="dedicated")
        dedicated["offerings"].extend(report(host)["offerings"])
        result = compare(
            reports={host: dedicated},
            deployment="dedicated",
            prices={key(host): QUOTE},
            latency={key(host, deployment="dedicated"): replace(TTFT, value="0.0")},
        )
        self.assertEqual(reasons(result["cost"]["unranked"]), {host: "missing_price"})
        (row,) = result["latency"]["ranked"]
        self.assertEqual(row["score_bounds"], [[0, 1], [1, 20]])
        self.assertEqual(row["deployment"], "dedicated")

    def test_repeated_and_conflicting_reports_cannot_inflate_the_ranking(self):
        a = report("A")
        a["offerings"] *= 2
        b = report("B")
        b["offerings"].extend(report("B", max_rank=8)["offerings"])
        c = report("C")
        c["review"] = [
            {"deployment": "dedicated", "base_id": MODEL, "reason": "api_disagrees"},
            {
                "deployment": "serverless",
                "base_id": MODEL,
                "reason": "targets_unconfirmed",
            },
        ]
        reports = {
            "A": a,
            "B": b,
            "C": c,
            "D": report("D", min_rank=32),
            "E": report("E", adapter_support=None),
        }
        result = compare(reports=reports, prices={key(h): QUOTE for h in reports})
        self.assertEqual(order(result["cost"]), [("A", 1)])
        self.assertEqual(
            reasons(result["review"]),
            {
                "B": "conflicting_offers",
                "C": "targets_unconfirmed",
                "D": "incompatible_rank",
                "E": "import_unverified",
            },
        )

    def test_exceeding_a_loading_default_needs_the_deployment_shape(self):
        offers = {"A": report("A", deployment="dedicated", default_max_rank=8)}

        def result(rank):
            return compare(reports=offers, deployment="dedicated", rank=rank)

        self.assertEqual(len(result(8)["eligible"]), 1)
        self.assertEqual(
            reasons(result(16)["review"]), {"A": "deployment_shape_unconfirmed"}
        )
        self.assertEqual(reasons(result(17)["excluded"]), {"A": "rank_out_of_range"})

    def test_every_requested_target_must_apply_and_rank_limits_are_inclusive(self):
        reports = {
            "A": report(
                "A", targets={"Attention": "supported", "Experts": "supported"}
            ),
            "B": report("B", targets={"Experts": "blocked"}),
            "C": report("C"),
        }
        result = compare(reports=reports, rank=4, targets=["Attention", "Experts"])
        self.assertEqual(reasons(result["cost"]["unranked"]), {"A": "missing_price"})
        self.assertEqual(reasons(result["excluded"]), {"B": "blocked_target"})
        self.assertEqual(reasons(result["review"]), {"C": "unknown_target"})
        self.assertEqual(result["excluded"][0]["target"], "Experts")
        self.assertEqual(result["review"][0]["target"], "Experts")
        self.assertEqual(compare("D", targets="Attention")["targets"], ["Attention"])

    def test_invalid_query_or_numeric_evidence_fails_before_comparison(self):
        for options in (
            {"model_version": ""},
            {"deployment": "batch"},
            {"rank": True},
            {"rank": 0},
            {"targets": [""]},
            {"currency": " "},
            {"base_ids": {"A": ""}},
            {"reports": {"A": report("B")}},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                compare("A", **options)
        for options in (
            {"workload": None},
            {"prices": {key("A"): TTFT}},
            {"latency": {key("A"): QUOTE}},
        ):
            with self.subTest(options=options), self.assertRaises(TypeError):
                compare("A", **options)
        for options in (
            {"input_tokens": False},
            {"output_tokens": -1},
            {"settings": " "},
            {"concurrency": 0},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                replace(LOAD, **options)
        for amount in (True, -1, Fraction(-1, 10), float("inf"), 0.1, "NaN"):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                replace(QUOTE, output_rate=amount)
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                replace(SPEED, value=amount)
        with self.assertRaises(ValueError):
            replace(QUOTE, per_tokens=0)

    def test_only_exact_versions_and_deployments_supply_evidence(self):
        alias = "accounts/host/models/alpha-1"
        reports = {
            "A": report("A", base_id=alias),
            "B": report("B", base_id="Lab/Alpha-10"),
            "C": report("C", deployment="dedicated"),
            "D": report("D"),
        }
        result = compare(
            reports=reports,
            base_ids={"A": alias},
            prices={
                key("A", alias): QUOTE,
                key("B", "Lab/Alpha-10"): QUOTE,
                key("C", deployment="dedicated"): QUOTE,
                key("D", deployment="dedicated"): QUOTE,
                key("D", alias): QUOTE,
            },
        )
        self.assertEqual(order(result["cost"]), [("A", 1)])
        self.assertEqual(reasons(result["cost"]["unranked"]), {"D": "missing_price"})
        self.assertEqual(
            reasons(result["excluded"]),
            {
                "B": "different_version",
                "C": "different_deployment",
            },
        )
        self.assertEqual(result["cost"]["ranked"][0]["base_id"], alias)


if __name__ == "__main__":
    unittest.main()
