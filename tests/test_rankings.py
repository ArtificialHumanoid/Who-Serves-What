"""Offline checks for benchmark selection, scores, and provider identity."""

import json
import unittest
from dataclasses import replace

from who_serves_what import rankings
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
        evaluation.task,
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

    def test_invalid_scores_and_conflicting_results(self):
        for value in (float("nan"), float("inf"), True, "42"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                board(replace(TERMINAL, results=(Result("A-1", value),)))
        conflict = replace(TERMINAL, results=(Result("A-1", 85), Result("A-1", 98)))
        self.assertFalse(board(conflict)["ranked"])
        self.assertEqual(board(conflict)["unranked"][0]["reason"], "ambiguous_score")

    def test_model_and_agent_scores_never_share_an_index(self):
        with self.assertRaises(ValueError):
            board(
                replace(
                    TERMINAL,
                    view="index",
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
            for task, choices in rankings.catalog(view=view).items():
                for benchmark, versions in choices.items():
                    for version in versions:
                        result = rankings.leaderboard(
                            task, benchmark, version, view=view
                        )
                        self.assertEqual(result["view"], view)
                        self.assertTrue(result["source_url"].startswith("https://"))
                        self.assertGreater(len(result["ranked"]), 1)


if __name__ == "__main__":
    unittest.main()
