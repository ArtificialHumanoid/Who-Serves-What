"""Offline checks for benchmark selection, scores, and provider identity."""

import json
import unittest
from dataclasses import replace
from fractions import Fraction
from importlib.util import find_spec
from itertools import combinations_with_replacement, product

from who_serves_what import rankings
from who_serves_what._benchmarks import PUBLISHED
from who_serves_what.rankings import Evaluation, Result

TERMINAL = Evaluation(
    task="terminal",
    benchmark="Terminal-Bench",
    version="4.1",
    credit="Every check must pass.",
    settings="Fixed test harness, three attempts",
    source_date="2026-04-01",
    source_url="https://example.org/terminal/results",
    results=(
        Result(
            "Lab/Alpha-1", 80, base_ids=(("Fireworks", "accounts/fireworks/models/a1"),)
        ),
        Result("Lab/Beta-2", 90),
        Result("Lab/Delta-1", None),
        Result("Lab/Gamma-1", 90),
        Result("Lab/Zero-1", 0),
    ),
)
PATCHES = replace(
    TERMINAL,
    task="patches",
    benchmark="FrontierCode-AA",
    version="2.0",
    credit="Mean patch grade",
    source_url="https://example.org/patches/results",
    results=(Result("Lab/Alpha-1", 60), Result("Lab/Beta-2", 50)),
)


def board(evaluation, **options):
    return rankings.leaderboard(
        evaluation.scope if evaluation.view == "index" else evaluation.task,
        evaluation.benchmark,
        evaluation.version,
        view=evaluation.view,
        evaluations=(evaluation,),
        **options,
    )


def report(host, *ids, deployment="serverless"):
    return {
        "offerings": [
            {
                "host": host,
                "deployment": deployment,
                "base_id": base,
                "base_name": "Alpha",
                "max_rank": 32,
            }
            for base in ids
        ],
        "review": [{"base_id": "Lab/Gamma-1", "reason": "unconfirmed"}],
    }


class RankingTests(unittest.TestCase):
    def test_full_names_select_the_same_published_results_as_shorthands(self):
        tasks = {
            "terminal": "Complete terminal tasks",
            "patches": "Produce a mergeable change",
            "migration": "Preserve behavior across languages",
            "codebase-qa": "Explain an existing codebase",
        }
        scopes = {
            "general": "Compare models across domains",
            "coding": "Compare coding agents across tasks",
        }
        self.assertEqual({item.task for item in PUBLISHED if item.task}, set(tasks))
        self.assertEqual({item.scope for item in PUBLISHED if item.scope}, set(scopes))
        for item in PUBLISHED:
            benchmark, version, view = item.benchmark, item.version, item.view
            if view == "index":
                field, key, name = "scope", item.scope, scopes[item.scope]
                self.assertIsNone(item.task)
            else:
                field, key, name = "task", item.task, tasks[item.task]
                self.assertIsNone(item.scope)
            with self.subTest(view=view, benchmark=benchmark, version=version):
                catalog = rankings.catalog(view=view)
                self.assertIn(name, catalog)
                self.assertEqual(catalog.get(name), catalog[key])
                self.assertIn(version, catalog[name][benchmark])
                short = rankings.leaderboard(key, benchmark, version, view=view)
                full = rankings.leaderboard(name, benchmark, version, view=view)
                self.assertEqual(full, short)
                self.assertEqual(full[field], key)
                self.assertNotIn("task" if field == "scope" else "scope", full)
                self.assertEqual(full["view"], view)
                self.assertTrue(full["source_url"].startswith("https://"))
                self.assertGreater(len(full["ranked"]), 1)

    def test_view_determines_whether_a_name_is_a_task_or_scope(self):
        scope = "Compare models across domains"
        task = "Complete terminal tasks"
        custom = replace(TERMINAL, task=scope)
        index = replace(TERMINAL, view="index", task=None, scope=task)
        self.assertEqual(board(custom)["task"], scope)
        self.assertEqual(board(index)["scope"], task)
        self.assertNotIn("general", rankings.catalog(evaluations=[custom]))
        scopes = rankings.catalog(view="index", evaluations=[index])
        self.assertNotIn("terminal", scopes)
        self.assertIn(task, scopes)
        self.assertNotIn(scope, rankings.catalog())
        self.assertNotIn(task, rankings.catalog(view="index"))
        with self.assertRaisesRegex(ValueError, "single source"):
            rankings.catalog(
                view="index",
                evaluations=[
                    replace(index, scope=scope),
                    replace(index, scope="general"),
                ],
            )

    def test_invalid_task_and_scope_combinations(self):
        for changes in (
            {"task": None},
            {"task": ""},
            {"task": 42},
            {"scope": "general"},
            {"view": "agent", "task": None, "scope": "coding"},
            {"view": "index"},
            {"view": "index", "task": None},
            {"view": "index", "task": None, "scope": " "},
            {"view": "index", "scope": "coding"},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, "scope|task"),
            ):
                replace(TERMINAL, **changes)

    def test_queries_validate_names_in_the_selected_view(self):
        for query in (rankings.catalog, rankings.leaderboards, rankings.leaderboard):
            with self.subTest(query=query.__name__):
                with self.assertRaisesRegex(ValueError, "only once"):
                    query("terminal", task="patches", version="2.0")
                with self.assertRaisesRegex(ValueError, "task"):
                    query(scope="coding", version="2.1")
                with self.assertRaisesRegex(ValueError, "scope"):
                    query(task="coding", view="index", version="2.1")
                with self.assertRaisesRegex(ValueError, "view"):
                    query(view="invalid", evaluations=[])

    def test_single_board_requires_exactly_one_match(self):
        expected = rankings.leaderboard("terminal", "Terminal-Bench", "4.1")
        self.assertEqual(
            rankings.leaderboard(task="Complete terminal tasks", version="4.1"),
            expected,
        )
        self.assertEqual(
            rankings.leaderboard("terminal", version="4.1", view="agent"),
            rankings.leaderboard("terminal", "Terminal-Bench", "4.1", view="agent"),
        )
        self.assertEqual(
            rankings.leaderboard(scope="coding", version="2.1", view="index"),
            rankings.leaderboard(
                "coding", "AA Coding Agent Index", "2.1", view="index"
            ),
        )
        self.assertEqual(
            rankings.leaderboard(benchmark="Terminal-Bench", version="4.1"), expected
        )
        self.assertEqual(
            rankings.leaderboard(version="4.1", evaluations=[TERMINAL, PATCHES]),
            board(TERMINAL),
        )
        self.assertEqual(rankings.leaderboard(evaluations=[TERMINAL]), board(TERMINAL))
        with self.assertRaisesRegex(ValueError, "version"):
            rankings.leaderboard("terminal")
        with self.assertRaisesRegex(ValueError, "leaderboards"):
            rankings.leaderboard()
        for task, version in (("unknown", "4.1"), ("terminal", "4.10")):
            with self.assertRaisesRegex(ValueError, "Unknown model evaluation"):
                rankings.leaderboard(task, version=version)

    def test_one_task_can_use_independent_benchmarks(self):
        other = replace(
            TERMINAL,
            task="Complete terminal tasks",
            benchmark="Local shell exercises",
            results=(Result("Lab/Alpha-1", 95), Result("Lab/Beta-2", 80)),
        )
        evaluations = (TERMINAL, other)
        self.assertEqual(
            rankings.catalog(evaluations=evaluations)["terminal"],
            {"Terminal-Bench": ["4.1"], "Local shell exercises": ["4.1"]},
        )
        for item, winner in ((TERMINAL, "Lab/Beta-2"), (other, "Lab/Alpha-1")):
            result = rankings.leaderboard(
                "terminal", item.benchmark, "4.1", evaluations=evaluations
            )
            self.assertEqual(result, board(item))
            self.assertEqual(result["ranked"][0]["model_version"], winner)
        with self.assertRaisesRegex(ValueError, "Terminal-Bench.*Local shell"):
            rankings.leaderboard("terminal", version="4.1", evaluations=evaluations)
        self.assertEqual(
            rankings.leaderboards(task="terminal", evaluations=evaluations),
            [board(TERMINAL), board(other)],
        )
        self.assertEqual(
            rankings.leaderboard(
                "terminal",
                version="4.1",
                evaluations=iter((TERMINAL, replace(other, version="1.0"))),
            ),
            board(TERMINAL),
        )
        agent = replace(
            other, view="agent", results=(Result("Lab/Beta-2", 70, agent="Tool A"),)
        )
        self.assertEqual(
            rankings.leaderboard(
                "terminal", version="4.1", evaluations=[TERMINAL, agent]
            ),
            board(TERMINAL),
        )

    def test_all_eight_filter_combinations_preserve_each_comparison(self):
        other_task = replace(TERMINAL, task="setup")
        older = replace(TERMINAL, version="2.1")
        other_suite = replace(TERMINAL, benchmark="Local shell exercises")
        evaluations = (TERMINAL, other_task, older, other_suite)
        task = {"task": "Complete terminal tasks"}
        benchmark = {"benchmark": "Terminal-Bench"}
        version = {"version": "4.1"}
        for filters, matches in (
            ({}, evaluations),
            (task, (TERMINAL, older, other_suite)),
            (benchmark, (TERMINAL, other_task, older)),
            (version, (TERMINAL, other_task, other_suite)),
            (task | benchmark, (TERMINAL, older)),
            (task | version, (TERMINAL, other_suite)),
            (benchmark | version, (TERMINAL, other_task)),
            (task | benchmark | version, (TERMINAL,)),
        ):
            with self.subTest(filters=filters):
                expected = {}
                for item in matches:
                    group = expected.setdefault(item.task, {})
                    group.setdefault(item.benchmark, []).append(item.version)
                catalog = rankings.catalog(evaluations=iter(evaluations), **filters)
                self.assertEqual(catalog, expected)
                self.assertEqual(
                    catalog["Complete terminal tasks"], expected["terminal"]
                )
                boards = rankings.leaderboards(evaluations=iter(evaluations), **filters)
                self.assertEqual(boards, [board(item) for item in matches])
                self.assertEqual(json.loads(json.dumps(boards)), boards)
        with self.assertRaisesRegex(ValueError, "task"):
            rankings.leaderboard(evaluations=evaluations, **benchmark, **version)

    def test_empty_and_case_sensitive_queries(self):
        for filters in (
            {"evaluations": []},
            {"task": "Terminal"},
            {"benchmark": "terminal-bench"},
            {"version": "4.10"},
            {"task": "patches", "benchmark": "Terminal-Bench"},
            {"view": "agent", "version": "2.1"},
        ):
            with self.subTest(filters=filters):
                self.assertEqual(rankings.catalog(**filters), {})
                self.assertEqual(rankings.leaderboards(**filters), [])
                with self.assertRaisesRegex(ValueError, "Unknown"):
                    rankings.leaderboard(**filters)

    def test_explicit_none_leaves_filters_open(self):
        for query in (rankings.catalog, rankings.leaderboards):
            self.assertEqual(query(task=None, benchmark=None, version=None), query())
            self.assertEqual(
                query(None, "Terminal-Bench"), query(benchmark="Terminal-Bench")
            )
            self.assertEqual(
                query("terminal", None, "4.1"), query(task="terminal", version="4.1")
            )

    def test_index_and_agent_views_use_the_same_filters(self):
        for view in ("model", "agent", "index"):
            expected = [board(item) for item in PUBLISHED if item.view == view]
            self.assertEqual(rankings.leaderboards(view=view), expected)
        filters = {"view": "index", "scope": "Compare coding agents across tasks"}
        self.assertEqual(
            rankings.catalog(**filters), {"coding": {"AA Coding Agent Index": ["2.1"]}}
        )
        self.assertEqual(
            rankings.leaderboards(**filters),
            rankings.leaderboards(view="index", version="2.1"),
        )
        self.assertEqual(
            rankings.leaderboards(benchmark="Terminal-Bench", view="agent"),
            [rankings.leaderboard(task="terminal", view="agent")],
        )

    def test_host_filters_apply_independently_to_every_board(self):
        reports = [report("Fireworks", "Lab/Alpha-1", "Lab/Beta-2")]
        comparisons = [TERMINAL, PATCHES]
        boards = rankings.leaderboards(
            evaluations=iter(comparisons),
            reports=iter(reports),
            hosts=iter(["Fireworks"]),
            deployment="serverless",
        )
        self.assertEqual(
            boards,
            [board(item, reports=reports, hosts="Fireworks") for item in comparisons],
        )
        self.assertEqual(
            [item["ranked"][0]["model_version"] for item in boards],
            ["Lab/Beta-2", "Lab/Alpha-1"],
        )
        empty = rankings.leaderboards(evaluations=comparisons, hosts=[])
        self.assertEqual([item["ranked"] for item in empty], [[], []])
        unused = iter(reports)
        self.assertEqual(rankings.leaderboards(task="unknown", reports=unused), [])
        self.assertEqual(list(unused), reports)
        with self.assertRaisesRegex(ValueError, "deployment"):
            rankings.leaderboards(evaluations=[], deployment="bad")

    def test_each_board_resolves_host_aliases_in_its_own_results(self):
        base_id = "accounts/fireworks/models/a1"
        offerings = [report("Fireworks", base_id)]
        terminal, patches = rankings.leaderboards(
            evaluations=[TERMINAL, PATCHES], reports=offerings, hosts="Fireworks"
        )
        self.assertEqual(terminal["ranked"][0]["model_version"], "Lab/Alpha-1")
        self.assertEqual(patches["ranked"], [])
        self.assertEqual(patches["unranked"][0]["reason"], "unmatched_version")

    def test_custom_evaluations_share_a_task_across_spellings(self):
        name = "Complete terminal tasks"
        older = replace(TERMINAL, task=name, version="4.0")
        evaluations = (older, TERMINAL)
        self.assertEqual(
            rankings.catalog(evaluations=evaluations),
            {"terminal": {"Terminal-Bench": ["4.0", "4.1"]}},
        )
        for task in (name, "terminal"):
            result = rankings.leaderboard(
                task, "Terminal-Bench", "4.0", evaluations=evaluations
            )
            self.assertEqual(result, board(replace(TERMINAL, version="4.0")))

        duplicate = (TERMINAL, replace(TERMINAL, task=name))
        with self.assertRaisesRegex(ValueError, "single source"):
            rankings.catalog(evaluations=duplicate)
        with self.assertRaisesRegex(ValueError, "single source"):
            rankings.leaderboards(task="terminal", evaluations=duplicate)
        with self.assertRaisesRegex(ValueError, "single source"):
            rankings.leaderboard(name, "Terminal-Bench", "4.1", evaluations=duplicate)

    def test_only_documented_task_names_are_aliases(self):
        custom = replace(TERMINAL, task="Grade my patch")
        self.assertEqual(board(custom)["task"], custom.task)
        self.assertEqual(list(rankings.catalog(evaluations=[custom])), [custom.task])
        missing = "Explain an existing codebase"
        models = rankings.catalog()
        self.assertNotIn(missing, models)
        self.assertIsNone(models.get(missing))
        with self.assertRaises(KeyError):
            models[missing]
        for task, benchmark, version in (
            ("complete terminal tasks", "Terminal-Bench", "4.1"),
            ("Terminal-Bench", "Terminal-Bench", "4.1"),
            ("Complete terminal tasks", "terminal-bench", "4.1"),
            ("Complete terminal tasks", "Terminal-Bench", "4.10"),
            (missing, "SWE-Atlas-QnA-AA", "2026-12-15"),
        ):
            with (
                self.subTest(task=task, benchmark=benchmark, version=version),
                self.assertRaisesRegex(ValueError, "Unknown model evaluation"),
            ):
                rankings.leaderboard(task, benchmark, version)

    def test_select_task_then_benchmark_version(self):
        old = replace(TERMINAL, version="4.0", results=(Result("Lab/Old-2", 100),))
        evaluations = (old, TERMINAL, PATCHES)
        catalog = rankings.catalog(evaluations=evaluations)
        self.assertEqual(catalog["terminal"]["Terminal-Bench"], ["4.0", "4.1"])
        self.assertEqual(catalog["patches"], {"FrontierCode-AA": ["2.0"]})
        for task, benchmark, version, winner in (
            ("terminal", "Terminal-Bench", "4.1", "Lab/Beta-2"),
            ("patches", "FrontierCode-AA", "2.0", "Lab/Alpha-1"),
        ):
            result = rankings.leaderboard(
                task, benchmark, version, evaluations=evaluations
            )
            self.assertEqual(result["ranked"][0]["model_version"], winner)
        with self.assertRaises(ValueError):
            rankings.leaderboard(
                "terminal", "FrontierCode-AA", "2.0", evaluations=evaluations
            )

    def test_shared_positions_zero_missing_and_metadata(self):
        result = board(TERMINAL)
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual([r["position"] for r in result["ranked"]], [1, 1, 3, 4])
        self.assertEqual([r["score"] for r in result["ranked"]], [90, 90, 80, 0])
        (missing,) = result["unranked"]
        self.assertEqual(missing["model_version"], "Lab/Delta-1")
        self.assertIsNone(missing["position"])
        self.assertEqual(missing["reason"], "missing_score")
        for field in (
            "task",
            "benchmark",
            "version",
            "unit",
            "credit",
            "settings",
            "source_date",
            "source_url",
            "higher_is_better",
            "view",
        ):
            self.assertEqual(result[field], getattr(TERMINAL, field))

    def test_lower_scores_can_win_and_ties_are_deterministic(self):
        lower = replace(TERMINAL, higher_is_better=False, unit="errors")
        self.assertEqual(board(lower)["ranked"][0]["score"], 0)
        reversed_input = replace(lower, results=tuple(reversed(lower.results)))
        self.assertEqual(board(lower), board(reversed_input))

    def test_host_filter_uses_exact_versions_and_merges_provider_ids(self):
        core = report("CoreWeave", "Lab/Alpha-1", "Lab/Alpha-10", "Lab/Beta-2")
        fire = report("Fireworks", "accounts/fireworks/models/a1", "Lab/Delta-1")
        reports = [core, fire, fire]
        result = board(TERMINAL, reports=reports, hosts=["Fireworks", "CoreWeave"])
        beta, alpha = result["ranked"]
        self.assertEqual((beta["model_version"], beta["position"]), ("Lab/Beta-2", 1))
        self.assertEqual((alpha["model_version"], alpha["score"]), ("Lab/Alpha-1", 80))
        self.assertEqual(
            alpha["hosts"],
            [
                {
                    "host": "CoreWeave",
                    "base_id": "Lab/Alpha-1",
                    "deployment": "serverless",
                },
                {
                    "host": "Fireworks",
                    "base_id": "accounts/fireworks/models/a1",
                    "deployment": "serverless",
                },
            ],
        )
        self.assertCountEqual(
            [r["reason"] for r in result["unranked"]],
            ["missing_score", "unmatched_version"],
        )
        (only,) = board(TERMINAL, reports=reports, hosts=["Fireworks"])["ranked"]
        self.assertEqual(only["position"], 1)
        self.assertEqual(only["hosts"], alpha["hosts"][1:])
        self.assertEqual(len(board(TERMINAL, reports=reports)["ranked"]), 4)
        self.assertEqual(board(TERMINAL, reports=reports, hosts=[])["ranked"], [])

    def test_dedicated_offering_never_counts_as_serverless(self):
        alpha = "accounts/fireworks/models/a1"
        reports = [
            report("Fireworks", alpha),
            report("Fireworks", alpha, "Lab/Beta-2", "Lab/New", deployment="dedicated"),
        ]

        def names(**options):
            result = board(TERMINAL, reports=reports, **options)
            return (
                [row["model_version"] for row in result["ranked"]],
                [
                    row["hosts"][0]["base_id"]
                    for row in result["unranked"]
                    if row["hosts"]
                ],
            )

        self.assertEqual(names(deployment="serverless"), (["Lab/Alpha-1"], []))
        dedicated = (["Lab/Beta-2", "Lab/Alpha-1"], ["Lab/New"])
        self.assertEqual(names(deployment="dedicated"), dedicated)
        self.assertEqual(names(hosts="Fireworks"), dedicated)
        self.assertEqual(names(hosts="CoreWeave", deployment="dedicated"), ([], []))
        everything = board(TERMINAL, reports=reports)["ranked"]
        self.assertEqual(len(everything), 4)
        (both,) = [
            r["hosts"] for r in everything if r["model_version"] == "Lab/Alpha-1"
        ]
        self.assertEqual([h["deployment"] for h in both], ["dedicated", "serverless"])
        for unknown in ("Serverless", "on-demand", ""):
            with self.subTest(deployment=unknown), self.assertRaises(ValueError):
                board(TERMINAL, reports=reports, deployment=unknown)

    def test_ambiguous_match_never_assigns_a_score_to_a_host(self):
        alias = (("Fireworks", "accounts/fireworks/models/alpha"),)
        data = replace(
            TERMINAL,
            results=(
                Result("A-1", 90, base_ids=alias),
                Result("A-2", 99, base_ids=alias),
            ),
        )
        result = board(data, reports=[report(*alias[0])], hosts=["Fireworks"])
        self.assertFalse(result["ranked"])
        (row,) = result["unranked"]
        self.assertEqual(row["reason"], "ambiguous_version")
        self.assertIsNone(row["score"])
        self.assertIsNone(row["model_version"])

    def test_different_harnesses_and_views_do_not_pool_scores(self):
        agent = replace(
            TERMINAL,
            view="agent",
            results=(
                Result("Lab/Alpha-1", 57, agent="Tool A"),
                Result("Lab/Alpha-1", 67, agent="Tool B"),
            ),
        )
        other = replace(TERMINAL, settings="Different harness")
        result = rankings.leaderboard(
            "terminal",
            "Terminal-Bench",
            "4.1",
            view="agent",
            evaluations=(TERMINAL, agent),
        )
        self.assertEqual(
            [row["agent"] for row in result["ranked"]], ["Tool B", "Tool A"]
        )
        with self.assertRaises(ValueError):
            rankings.leaderboard(
                "terminal", "Terminal-Bench", "4.1", evaluations=(TERMINAL, other)
            )

    def test_comparisons_need_named_participants_and_a_direction(self):
        with self.assertRaisesRegex(ValueError, "exact model version"):
            Result(" ", 90)
        with self.assertRaisesRegex(ValueError, "agent"):
            Result("A-1", 90, agent=" ")
        with self.assertRaisesRegex(ValueError, "direction"):
            replace(TERMINAL, higher_is_better=1)

    def test_invalid_scores_and_conflicting_results(self):
        for value in (float("nan"), float("inf"), True, "42%", "1/3", "1e1", "1."):
            with self.subTest(value=value), self.assertRaises(ValueError):
                board(replace(TERMINAL, results=(Result("A-1", value),)))
        conflict = replace(TERMINAL, results=(Result("A-1", 85), Result("A-1", 98)))
        self.assertFalse(board(conflict)["ranked"])
        self.assertEqual(board(conflict)["unranked"][0]["reason"], "ambiguous_score")
        self.assertIsNone(board(conflict)["unranked"][0]["score_bounds"])

    def test_distinct_exact_scores_survive_identical_displays_and_json(self):
        low = Fraction(1, 3)
        high = low + Fraction(1, 10**25)
        for view in ("model", "agent", "index"):
            agent = "Tool" if view == "agent" else None
            study = replace(
                TERMINAL,
                view=view,
                task=None if view == "index" else "terminal",
                scope="coding" if view == "index" else None,
                results=(Result("A", low, agent), Result("B", high, agent)),
            )
            with self.subTest(view=view):
                first, second = json.loads(json.dumps(board(study)))["ranked"]
                self.assertEqual(first["score"], second["score"])
                self.assertEqual([first["position"], second["position"]], [1, 2])
                for row, score in ((first, high), (second, low)):
                    self.assertEqual(
                        [Fraction(*end) for end in row["score_bounds"]], [score, score]
                    )
        conflict = replace(TERMINAL, results=(Result("A", low), Result("A", high)))
        self.assertEqual(board(conflict)["unranked"][0]["reason"], "ambiguous_score")

    @unittest.skipUnless(find_spec("numpy"), "requires NumPy")
    def test_fixed_width_fractions_rank_exactly_and_serialize(self):
        from numpy import int32

        # Comparing these scores requires a product larger than a signed int32.
        a = Result("A", Fraction(int32(49_999), int32(50_000)))
        b = Result("B", Fraction(int32(1), int32(50_001)))
        expected = {"A": [49_999, 50_000], "B": [1, 50_001]}
        for higher, order in ((True, ["A", "B"]), (False, ["B", "A"])):
            study = replace(TERMINAL, results=(a, b), higher_is_better=higher)
            rows = board(study)["ranked"]
            self.assertEqual([r["model_version"] for r in rows], order)
            self.assertEqual([r["position"] for r in rows], [1, 2])
            for row in json.loads(json.dumps(rows)):
                pair = expected[row["model_version"]]
                self.assertEqual(row["score_bounds"], [pair, pair])
                self.assertEqual(row["reported_scores"], [pair])

    def test_display_limits_do_not_discard_extreme_rational_scores(self):
        scores = (Fraction(10**400, 3), Fraction(1, 10**400), Fraction(0))
        study = replace(
            TERMINAL, results=tuple(Result(str(i), n) for i, n in enumerate(scores))
        )
        rows = json.loads(json.dumps(board(study), allow_nan=False))["ranked"]
        self.assertEqual([r["position"] for r in rows], [1, 2, 3])
        self.assertEqual([Fraction(*r["score_bounds"][0]) for r in rows], list(scores))
        self.assertEqual([r["score"] for r in rows], [round(scores[0]), 0, 0])

    def test_position_bounds_match_all_outcomes_on_small_intervals(self):
        intervals = list(combinations_with_replacement(range(4), 2))
        for bounds in combinations_with_replacement(intervals, 3):
            domains = [range(low, high + 1) for low, high in bounds]
            for higher in (True, False):
                possible = [set() for _ in bounds]
                for outcome in product(*domains):
                    order = sorted(outcome, reverse=higher)
                    for positions, value in zip(possible, outcome):
                        positions.add(order.index(value) + 1)
                rows = [{"bounds": b, "position": None} for b in bounds]
                ranked = rankings._rank_ranges(rows, "bounds", higher)
                with self.subTest(bounds=bounds, higher=higher):
                    expected = []
                    for row, positions in zip(rows, possible):
                        self.assertEqual(
                            row["position_bounds"], [min(positions), max(positions)]
                        )
                        if len(positions) == 1:
                            self.assertEqual(row["position"], min(positions))
                            expected.append(row)
                        else:
                            self.assertIsNone(row["position"])
                            self.assertEqual(row["reason"], "ambiguous_precision")
                    self.assertEqual(
                        ranked, sorted(expected, key=lambda r: r["position"])
                    )

    def test_partial_overlap_leaves_both_scores_uncertain(self):
        rows = (Result("A", "67"), Result("B", "67.5"))
        for higher in (True, False):
            result = board(replace(TERMINAL, results=rows, higher_is_better=higher))
            self.assertFalse(result["ranked"])
            self.assertEqual(len(result["unranked"]), 2)
            for row in result["unranked"]:
                self.assertEqual(row["position_bounds"], [1, 2])
                self.assertEqual(row["reason"], "ambiguous_precision")

    def test_repeated_missing_scores_stay_unranked_without_dislodging_a_rival(self):
        rows = (Result("A", None), Result("A", None), Result("B", 10))
        result = board(replace(TERMINAL, results=rows))
        (known,) = result["ranked"]
        (missing,) = result["unranked"]
        self.assertEqual(known["position_bounds"], [1, 1])
        self.assertEqual(missing["reason"], "missing_score")
        self.assertIsNone(missing["position_bounds"])
        self.assertEqual(missing["reported_scores"], [None, None])

    def test_missing_reports_leave_known_scores_and_conflicts_intact(self):
        for values in ([100, None], [None, 100], ["100", None, 100]):
            rows = tuple(Result("A", x) for x in values) + (Result("B", 99),)
            result = board(replace(TERMINAL, results=rows))
            self.assertFalse(result["unranked"])
            first, second = result["ranked"]
            self.assertEqual((first["model_version"], first["position"]), ("A", 1))
            self.assertEqual(first["score_bounds"], [[100, 1], [100, 1]])
            self.assertEqual(first["reported_scores"], values)
            self.assertEqual(second["position"], 2)

        values = [100, None, 99]
        rows = tuple(Result("A", x) for x in values)
        (conflict,) = board(replace(TERMINAL, results=rows))["unranked"]
        self.assertEqual(conflict["reason"], "ambiguous_score")
        self.assertEqual(conflict["reported_scores"], values)

    def test_singleton_score_intersection_drives_display_in_either_order(self):
        for reports in (["67", "68"], ["68", "67"]):
            rows = tuple(Result("A", x) for x in reports) + (
                Result("B", Fraction("67.4")),
            )
            study = replace(TERMINAL, results=rows, display_places=2)
            a, b = json.loads(json.dumps(board(study)))["ranked"]
            self.assertEqual([a["score"], b["score"]], [67.5, 67.4])
            self.assertEqual(a["score_bounds"], [[135, 2], [135, 2]])
            self.assertEqual(a["reported_scores"], reports)
            self.assertEqual(b["reported_scores"], [[337, 5]])
            self.assertEqual(a["position_bounds"], [1, 1])
            self.assertEqual(
                board(replace(study, display_places=0))["ranked"][0]["score"], 68
            )

    def test_rounded_scores_propagate_their_precision_without_a_tolerance(self):
        a = Result("A", Fraction("66.9"))
        b = Result("B", Fraction("67.1"))
        coarse = Result("C", "67")
        study = replace(TERMINAL, results=(a, b, coarse))
        for higher in (True, False):
            result = board(replace(study, higher_is_better=higher))
            self.assertFalse(result["ranked"])
            a_row, b_row, coarse_row = result["unranked"]
            first, second = (b_row, a_row) if higher else (a_row, b_row)
            self.assertEqual(first["position_bounds"], [1, 2])
            self.assertEqual(second["position_bounds"], [2, 3])
            self.assertEqual(coarse_row["position_bounds"], [1, 3])
            self.assertEqual(coarse_row["score_bounds"], [[133, 2], [135, 2]])
        refined = board(replace(study, results=(a, b, coarse, Result("C", "67.00"))))
        self.assertEqual([r["position"] for r in refined["ranked"]], [1, 2, 3])
        self.assertEqual(
            refined["ranked"][1]["score_bounds"], [[13399, 200], [13401, 200]]
        )
        filtered = board(study, reports=[report("Host", "A", "C")], hosts="Host")
        self.assertFalse(filtered["ranked"])
        self.assertEqual(
            [r["position_bounds"] for r in filtered["unranked"]], [[1, 2], [1, 2]]
        )
        self.assertEqual(filtered["unranked"][1]["score_bounds"], [[133, 2], [135, 2]])

    def test_rounded_and_exact_scores_for_one_participant_agree_at_the_endpoint(self):
        point = Result("A", Fraction("1.25"))
        rounded = Result("A", "1.2")
        for rows in ((point, rounded), (rounded, point)):
            (row,) = board(replace(TERMINAL, results=rows))["ranked"]
            self.assertEqual(row["score_bounds"], [[5, 4], [5, 4]])
            self.assertEqual(row["score"], 1.25)
        conflict = replace(TERMINAL, results=(point, Result("A", "1.20")))
        self.assertEqual(board(conflict)["unranked"][0]["reason"], "ambiguous_score")

    def test_rounding_for_presentation_does_not_change_the_score_or_position(self):
        rows = (Result("A", "-1.20"), Result("B", Fraction("-1.206")))
        study = replace(TERMINAL, results=rows, display_places=1)
        a, b = board(study)["ranked"]
        self.assertEqual([a["score"], b["score"]], [-1.2, -1.2])
        self.assertEqual([a["position"], b["position"]], [1, 2])
        self.assertEqual(a["score_bounds"], [[-241, 200], [-239, 200]])
        halfway = replace(
            study, results=(Result("A", Fraction("2.675")),), display_places=2
        )
        self.assertEqual(board(halfway)["ranked"][0]["score"], 2.68)
        for invalid in (-1, True, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replace(study, display_places=invalid)

    def test_a_binary_score_is_compared_at_its_supplied_value(self):
        rows = (Result("A", 0.1), Result("B", Fraction(1, 10)))
        a, b = board(replace(TERMINAL, results=rows))["ranked"]
        self.assertEqual(a["score"], b["score"])
        self.assertEqual([a["position"], b["position"]], [1, 2])
        self.assertEqual(Fraction(*a["score_bounds"][0]), Fraction.from_float(0.1))

    def test_bundled_scores_keep_the_published_digits_before_display(self):
        for item in PUBLISHED:
            for result in item.results:
                self.assertIsInstance(result.score, Fraction)
        terminal = rankings.leaderboard("terminal", version="4.1")
        self.assertEqual(terminal["ranked"][0]["score_bounds"], [[673, 10], [673, 10]])
        agents = rankings.leaderboard("terminal", view="agent")
        codex = agents["ranked"][0]
        self.assertEqual(codex["score"], 66.16)
        self.assertEqual(
            Fraction(*codex["score_bounds"][0]), Fraction("66.1616161616162")
        )
        self.assertIn("aa67710d", agents["source_url"])

    def test_all_mai_code_scores_identify_the_captured_cli_harness(self):
        agents = [
            row["agent"]
            for view in ("agent", "index")
            for result in rankings.leaderboards(view=view)
            for row in result["ranked"]
            if row["model_version"] == "MAI Code 2.1"
        ]
        self.assertEqual(agents, ["GitHub Copilot CLI (Max)"] * 4)

    def test_model_and_agent_scores_never_share_an_index(self):
        with self.assertRaises(ValueError):
            board(
                replace(
                    TERMINAL,
                    view="index",
                    task=None,
                    scope="coding",
                    results=(
                        Result("A-1", 90),
                        Result("A-1", 80, agent="Tool A"),
                    ),
                )
            )
        with self.assertRaises(ValueError):
            board(replace(TERMINAL, view="agent"))
        with self.assertRaises(ValueError):
            board(replace(TERMINAL, results=(Result("A-1", 90, agent="Tool A"),)))

    def test_reported_alias_is_scoped_to_one_host(self):
        alias = "accounts/fireworks/models/a1"
        reports = [report("Fireworks", alias), report("Other", alias)]
        result = board(TERMINAL, reports=reports, hosts="Other")
        self.assertFalse(result["ranked"])
        self.assertEqual(result["unranked"][0]["reason"], "unmatched_version")

    def test_model_card_matches_real_provider_id_formats(self):
        reports = [
            report("CoreWeave", "Qwen/Qwen3.8-27B", "Qwen/Qwen3.6-35B-A3B"),
            report("Fireworks", "accounts/fireworks/models/muse-glimmer-30b"),
            report(
                "Fireworks",
                "accounts/fireworks/models/qwen3p8-27b",
                "accounts/fireworks/models/qwen3p6-27b",
                deployment="dedicated",
            ),
        ]
        result = rankings.leaderboard(
            "terminal",
            "Terminal-Bench",
            "2.1",
            reports=reports,
            hosts=["CoreWeave", "Fireworks"],
        )
        self.assertEqual(
            [(r["model_version"], r["score"]) for r in result["ranked"]],
            [
                ("Qwen/Qwen3.8-27B", 73.0),
                ("Qwen/Qwen3.6-27B", 63.4),
                ("Muse Glimmer-30B", 51.7),
            ],
        )
        self.assertEqual(
            [(h["host"], h["deployment"]) for h in result["ranked"][0]["hosts"]],
            [("CoreWeave", "serverless"), ("Fireworks", "dedicated")],
        )
        (unmatched,) = result["unranked"]
        self.assertEqual(unmatched["hosts"][0]["base_id"], "Qwen/Qwen3.6-35B-A3B")
        self.assertEqual(unmatched["reason"], "unmatched_version")

    def test_published_settings_distinguish_launch_results_from_other_runs(self):
        terminal = rankings.leaderboard("terminal", version="4.1")
        self.assertNotIn("mini-swe-agent", terminal["settings"])
        self.assertIn("harness unspecified", terminal["settings"])
        migration = rankings.leaderboard("migration", version="1.1")
        self.assertIn("Vals Index 2.3", migration["settings"])
        self.assertIn("50", migration["settings"])
        self.assertIn("COBOL", migration["settings"])
        self.assertIn("75%", migration["credit"])
        self.assertIn("25%", migration["credit"])

    def test_published_comparisons_are_available_offline(self):
        models = rankings.catalog()
        self.assertIn("4.1", models["terminal"]["Terminal-Bench"])
        self.assertIn("2.0", models["patches"]["FrontierCode-AA"])
        self.assertIn("1.1", models["migration"]["Code Migration"])
        self.assertIn("SWE-Atlas-QnA-AA", rankings.catalog(view="agent")["codebase-qa"])
        self.assertIn(
            "AA Intelligence Index", rankings.catalog(view="index")["general"]
        )
        for view in ("model", "agent", "index"):
            catalog = rankings.catalog(view=view)
            names = {
                item.scope if view == "index" else item.task
                for item in PUBLISHED
                if item.view == view
            }
            self.assertEqual(set(catalog), names)
            self.assertEqual(json.loads(json.dumps(catalog)), catalog)


if __name__ == "__main__":
    unittest.main()
