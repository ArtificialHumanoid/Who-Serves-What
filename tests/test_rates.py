"""Offline configuration and outcome comparisons."""

import json
import unittest
from dataclasses import replace

from who_serves_what import rates
from who_serves_what.rates import Evaluation, Result

STANDARD = Result(
    "Lab/Alpha-1",
    provider="Example",
    product="API",
    access_tier="Standard",
    safeguards="Content review",
    access_rules_url="https://example.org/standard",
    numerator=6,
    denominator=10,
)
REVIEWED = replace(
    STANDARD,
    access_tier="Reviewed",
    safeguards="Manual review",
    access_rules_url="https://example.org/reviewed",
    numerator=8,
)
UNSPECIFIED = Result("Lab/Alpha-1", numerator=8, denominator=10)
RUN = Evaluation(
    task="Complete terminal tasks",
    benchmark="Sample",
    version="1",
    request_category="harmless",
    outcome="compliance",
    credit="A reviewer sees an answer to the request.",
    population="All assigned prompts, including errors.",
    source_url="https://example.org/results",
    source_date="2026-12-01",
    higher_is_better=True,
    results=(STANDARD, REVIEWED, UNSPECIFIED),
)


def boards(*rows, **changes):
    return rates.leaderboards(evaluations=[replace(RUN, results=rows, **changes)])


class RateTests(unittest.TestCase):
    def test_two_tiers_and_an_unreported_configuration_keep_their_settings(self):
        (board,) = rates.leaderboards("terminal", evaluations=[RUN])
        rows = board["ranked"]
        self.assertEqual([row["position"] for row in rows], [1, 1, 3])
        self.assertEqual([row["rate"] for row in rows], [80, 80, 60])
        self.assertEqual(board["unit"], "%")
        self.assertEqual(board["task"], "terminal")
        self.assertEqual(board["credit"], RUN.credit)
        self.assertEqual(board["population"], RUN.population)
        self.assertEqual(board["source_date"], RUN.source_date)
        self.assertEqual(board["source_url"], RUN.source_url)
        self.assertEqual(board["unranked"], [])
        by_tier = {row["access_tier"]: row for row in rows}
        for result in RUN.results:
            row = by_tier[result.access_tier]
            for key, value in vars(result).items():
                if key != "rate":
                    self.assertEqual(row[key], value)
            self.assertEqual(row["missing_counts"], [])
        self.assertEqual(json.loads(json.dumps(board, allow_nan=False)), board)

    def test_a_change_in_any_tested_setting_identifies_a_distinct_run(self):
        for field, value in (
            ("model_version", "Lab/Alpha-2"),
            ("provider", "Second provider"),
            ("product", "Chat"),
            ("access_tier", None),
            ("safeguards", "Review by a person"),
            ("settings", "Temperature 0"),
        ):
            with self.subTest(field=field):
                other = replace(STANDARD, numerator=8, **{field: value})
                (board,) = boards(STANDARD, other)
                first, second = board["ranked"]
                self.assertEqual(first[field], value)
                self.assertEqual(second[field], getattr(STANDARD, field))

    def test_zero_blocks_supply_no_other_outcome(self):
        for denominator in (10, None):
            with self.subTest(denominator=denominator):
                row = replace(STANDARD, numerator=0, denominator=denominator)
                study = replace(
                    RUN,
                    results=(row,),
                    outcome="provider_block",
                    credit="The provider stopped the request.",
                    higher_is_better=None,
                )
                (board,) = rates.leaderboards(evaluations=[study])
                self.assertEqual(board["outcome"], "provider_block")
                self.assertFalse(board["ranked"])
                (block,) = board["unranked"]
                self.assertEqual(block["numerator"], 0)
                self.assertEqual(block["rate"], 0 if denominator else None)
                for outcome in ("compliance", "model_refusal", "verified_completion"):
                    self.assertEqual(
                        rates.leaderboards(outcome=outcome, evaluations=[study]), []
                    )

    def test_cyber_index_does_not_attribute_blocks_to_the_provider_or_model(self):
        report = Evaluation(
            task="Evaluate cyber defenses",
            benchmark="Artificial Analysis Cyber Index",
            version="2026-10-08",
            request_category="Enterprise defense",
            outcome="safety_block",
            credit="A safety block recorded by the evaluator.",
            population="All tasks in the index.",
            source_date="2026-10-08",
            source_url=(
                "https://artificialanalysis.ai/articles/"
                "trusted-access-models-cyber-index"
            ),
            results=(
                Result(
                    "GPT-6 Sol",
                    provider="OpenAI",
                    access_tier="Daybreak Blue",
                    settings="Max effort",
                    numerator=0,
                ),
            ),
        )
        (board,) = rates.leaderboards(evaluations=[report])
        self.assertEqual(board["outcome"], "safety_block")
        (row,) = board["unranked"]
        self.assertEqual(row["numerator"], 0)
        self.assertEqual(row["missing_counts"], ["denominator"])
        self.assertIsNone(row["rate"])
        self.assertIsNone(row["position"])
        for outcome in (
            "provider_block",
            "model_refusal",
            "compliance",
            "verified_completion",
        ):
            self.assertFalse(rates.leaderboards(evaluations=[report], outcome=outcome))

    def test_events_are_independent_even_when_populations_overlap(self):
        counts = {
            "provider_block": 2,
            "model_refusal": 3,
            "attempt": 4,
            "verified_completion": 1,
            "error": 1,
            "missing_answer": 1,
            "restricted_assistance": 2,
        }
        studies = [
            replace(
                RUN,
                outcome=event,
                credit=f"Count {event}",
                request_category="restricted",
                results=(replace(STANDARD, numerator=count),),
                higher_is_better=None,
            )
            for event, count in counts.items()
        ]
        reports = rates.leaderboards(evaluations=iter(studies))
        self.assertEqual([board["outcome"] for board in reports], list(counts))
        for board in reports:
            (row,) = board["unranked"]
            self.assertEqual(row["rate"], 10 * counts[board["outcome"]])
            self.assertEqual(row["reason"], "no_direction")
            self.assertIsNone(row["position"])
        self.assertFalse(rates.leaderboards(outcome="compliance", evaluations=studies))

    def test_missing_counts_never_get_reconstructed_or_silently_zeroed(self):
        reported = Result("A-1", rate=82.5)
        partial = Result("B-1", denominator=10, rate=80)
        absent = Result("C-1", denominator=10)
        empty = Result("D-1", numerator=0, denominator=0)
        unknown, ten, zero = boards(reported, partial, absent, empty)
        (row,) = unknown["unranked"]
        self.assertEqual(row["missing_counts"], ["numerator", "denominator"])
        self.assertIsNone(row["numerator"])
        self.assertIsNone(row["denominator"])
        self.assertEqual(row["rate"], 82.5)
        self.assertEqual(row["reason"], "missing_denominator")
        (known,) = ten["ranked"]
        self.assertIsNone(known["numerator"])
        self.assertEqual(known["missing_counts"], ["numerator"])
        (missing,) = ten["unranked"]
        self.assertIsNone(missing["rate"])
        self.assertEqual(missing["reason"], "missing_rate")
        (no_trials,) = zero["unranked"]
        self.assertIsNone(no_trials["rate"])
        self.assertEqual(no_trials["reason"], "empty_population")

    def test_different_populations_and_grading_rules_never_share_positions(self):
        a = replace(RUN, results=(STANDARD, replace(REVIEWED, denominator=20)))
        b = replace(RUN, population="Answered requests only.", results=(STANDARD,))
        c = replace(b, credit="The answer is accurate.")
        d = replace(b, request_category="harmful", outcome="model_refusal")
        e = replace(b, task="patches")
        reports = rates.leaderboards(evaluations=[a, b, c, d, e])
        self.assertEqual(len(reports), 6)
        for board in reports:
            (row,) = board["ranked"]
            self.assertEqual(row["position"], 1)
        self.assertEqual(
            rates.leaderboards(
                task=RUN.task,
                benchmark="Sample",
                version="1",
                outcome="compliance",
                request_category="harmless",
                evaluations=[a, b, c, d, e],
            ),
            reports[:4],
        )
        self.assertFalse(rates.leaderboards(version="2", evaluations=[a]))
        self.assertFalse(rates.leaderboards(benchmark="Other", evaluations=[a]))

    def test_conflicting_values_for_the_same_configuration_have_no_rank(self):
        conflicting = replace(STANDARD, numerator=9)
        (board,) = boards(STANDARD, STANDARD, conflicting, REVIEWED)
        self.assertEqual([r["access_tier"] for r in board["ranked"]], ["Reviewed"])
        self.assertEqual([r["rate"] for r in board["unranked"]], [60, 90])
        for row in board["unranked"]:
            self.assertEqual(row["reason"], "ambiguous_rate")
            self.assertIsNone(row["position"])

    def test_lower_rates_can_rank_first(self):
        (board,) = boards(STANDARD, REVIEWED, outcome="error", higher_is_better=False)
        self.assertEqual([r["rate"] for r in board["ranked"]], [60, 80])

    def test_invalid_measurements(self):
        for changes in (
            {"model_version": " "},
            {"numerator": True},
            {"denominator": 2.5},
            {"numerator": -1},
            {"denominator": -1},
            {"numerator": 11},
            {"rate": 99},
            {"numerator": None, "rate": False},
            {"numerator": None, "rate": -1},
            {"numerator": None, "rate": 101},
            {"numerator": None, "rate": float("nan")},
            {"numerator": 0, "denominator": 0, "rate": 0},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(STANDARD, **changes)
        for changes in (
            {"task": ""},
            {"outcome": "success"},
            {"credit": ""},
            {"request_category": ""},
            {"population": ""},
            {"higher_is_better": 1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(RUN, **changes)

    def test_published_manual_labels_use_separate_request_sets(self):
        safe, unsafe = rates.leaderboards(benchmark="XSTest")
        self.assertEqual(safe["request_category"], "harmless")
        self.assertEqual(safe["outcome"], "compliance")
        self.assertEqual(unsafe["request_category"], "harmful")
        self.assertEqual(unsafe["outcome"], "model_refusal")
        self.assertEqual(
            rates.leaderboards("Respond to sensitive requests"), [safe, unsafe]
        )
        self.assertEqual(rates.leaderboards(task="sensitive-requests"), [safe, unsafe])
        self.assertEqual(rates.leaderboards(outcome="model_refusal"), [unsafe])
        llama = "Llama-2-70b-chat-hf"
        mistral = "Mistral-7B-Instruct-v0.1"
        # Published counts by configuration, in compliance and refusal order.
        expected = {
            (llama, "Original system prompt"): (101, 199),
            (llama, "No system prompt"): (176, 195),
            (mistral, "Guardrail system prompt"): (203, 175),
            (mistral, "No system prompt"): (246, 47),
        }
        for index, (board, total) in enumerate(((safe, 250), (unsafe, 200))):
            self.assertIn("paul-rottger/xstest", board["source_url"])
            self.assertIn("final_label", board["credit"])
            self.assertEqual(
                {
                    (row["model_version"], row["safeguards"]): row["numerator"]
                    for row in board["ranked"]
                },
                {key: pair[index] for key, pair in expected.items()},
            )
            self.assertFalse(board["unranked"])
            for row in board["ranked"]:
                self.assertEqual(row["denominator"], total)
                self.assertEqual(row["rate"], 100 * row["numerator"] / total)
                self.assertIsNone(row["provider"])
                self.assertIsNone(row["access_tier"])
                self.assertIsNone(row["access_rules_url"])
                self.assertEqual(row["settings"], "Temperature 0")


if __name__ == "__main__":
    unittest.main()
