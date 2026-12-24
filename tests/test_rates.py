"""Offline configuration and outcome comparisons."""

import json
import unittest
from dataclasses import replace
from decimal import localcontext
from fractions import Fraction
from importlib.util import find_spec
from itertools import combinations, permutations, product

from who_serves_what import access, rates
from who_serves_what.rates import Evaluation, Result

STANDARD = Result(
    "Lab/Alpha-1",
    provider="Example",
    product="API",
    access_tier="Standard",
    safeguards="Content review",
    settings="Default",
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
        reported = Result("A-1", rate="82.5")
        partial = Result("B-1", denominator=10, rate="80")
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

    def test_all_counts_through_100_tie_exact_percentages_after_json_replay(self):
        for total in range(1, 101):
            exact = [
                Result(f"A-{n}", numerator=n, denominator=total)
                for n in range(total + 1)
            ]
            reported = [
                Result(f"B-{n}", rate=Fraction(100 * n, total), denominator=total)
                for n in range(total + 1)
            ]
            with self.subTest(denominator=total):
                (board,) = boards(*exact, *reported)
                self.assertFalse(board["unranked"])
                self.assertEqual(
                    [(r["model_version"], r["position"]) for r in board["ranked"]],
                    [
                        (f"{model}-{n}", 2 * (total - n) + 1)
                        for n in range(total, -1, -1)
                        for model in ("A", "B")
                    ],
                )
                saved = json.loads(json.dumps(board, allow_nan=False))
                replay = Evaluation.from_board(saved)
                self.assertEqual(replay.results, tuple(exact + reported))
                self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])

    @unittest.skipUnless(find_spec("numpy"), "requires NumPy")
    def test_fixed_width_percentages_survive_grouping_and_replay(self):
        from numpy import int64

        # In the second case even comparing the percentage with 100 can overflow.
        for n, d, count, total in ((200, 3, 2, 3), (1, 10**17, 1, 10**19)):
            with self.subTest(n=n, d=d):
                rate = Fraction(int64(n), int64(d))
                exact = Result("A", rate=rate, denominator=total)
                counted = Result("B", numerator=count, denominator=total)
                (board,) = boards(exact, exact, counted)
                saved = json.loads(json.dumps(board))
                self.assertEqual([r["position"] for r in saved["ranked"]], [1, 1])
                self.assertEqual(saved["observations"][0]["rate"], [n, d])
                replay = Evaluation.from_board(saved)
                self.assertEqual(replay.results, (exact, counted))
                self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])

    def test_rate_requires_explicit_evidence(self):
        for value in (2 / 3 * 100, 100 * 2 / 3, 67, 67.0):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "Fraction.*decimal string"),
            ):
                Result("A", rate=value, denominator=3)

    def test_rounding_does_not_guess_how_a_float_was_calculated(self):
        known = Result("A", numerator=2, denominator=3)
        rounded = Result("B", rate="66.66666666666667", denominator=3)
        truncated = Result("C", rate="66.66666666666666", denominator=3)
        exact = Result("D", rate=Fraction(200, 3), denominator=3)
        (board,) = boards(known, rounded, truncated, exact)
        self.assertEqual(
            [(r["model_version"], r["position"]) for r in board["ranked"]],
            [("A", 1), ("B", 1), ("D", 1)],
        )
        (invalid,) = board["unranked"]
        self.assertEqual(invalid["model_version"], "C")
        self.assertEqual(invalid["reason"], "infeasible_rate")
        self.assertEqual(board["observations"][3]["rate"], [200, 3])

    def test_trailing_zeros_constrain_whole_counts_and_survive_replay(self):
        known = Result("A", numerator=6704, denominator=10000)
        tenth = Result("B", rate="67.0", denominator=10000)
        hundredth = Result("B", rate="67.00", denominator=10000)
        (coarse,) = boards(known, tenth)
        self.assertFalse(coarse["ranked"])
        self.assertEqual(
            [r["position_bounds"] for r in coarse["unranked"]], [[1, 2], [1, 2]]
        )
        (fine,) = boards(known, tenth, hundredth)
        self.assertEqual([r["position"] for r in fine["ranked"]], [1, 2])
        saved = json.loads(json.dumps(fine))
        self.assertEqual(
            [r["rate"] for r in saved["observations"]], [None, "67.0", "67.00"]
        )
        self.assertEqual(
            rates.leaderboards(evaluations=[Evaluation.from_board(saved)]), [fine]
        )

    def test_an_exact_percentage_is_not_a_rounded_report_or_an_observed_count(self):
        rounded = Result("A", rate="67", denominator=3)
        exact = Result("B", rate=Fraction(67), denominator=3)
        (board,) = boards(rounded, exact)
        self.assertEqual(board["ranked"][0]["model_version"], "A")
        self.assertEqual(board["unranked"][0]["reason"], "infeasible_rate")
        valid = replace(exact, rate=Fraction(200, 3))
        (single,) = boards(valid)
        self.assertEqual(single["ranked"][0]["missing_counts"], ["numerator"])
        counted = replace(valid, numerator=2, rate=None)
        for pair in permutations((valid, counted)):
            (both,) = boards(*pair)
            self.assertEqual(both["ranked"], boards(counted)[0]["ranked"])
            self.assertFalse(both["unranked"])

    def test_identical_displays_do_not_merge_distinct_exact_rates(self):
        total = 10**20
        a = Result("A", rate=Fraction(50), denominator=total)
        b = Result("B", rate=Fraction(50) + Fraction(100, total), denominator=total)
        (board,) = boards(a, b)
        self.assertEqual(
            [row["count_bounds"] for row in json.loads(json.dumps(board))["ranked"]],
            [[total // 2 + 1] * 2, [total // 2] * 2],
        )
        self.assertEqual(
            [(r["model_version"], r["rate"], r["position"]) for r in board["ranked"]],
            [("B", 50, 1), ("A", 50, 2)],
        )
        (conflict,) = boards(a, replace(b, model_version="A"))
        self.assertEqual(
            [r["reason"] for r in conflict["unranked"]],
            ["ambiguous_rate", "ambiguous_rate"],
        )

    def test_all_observations_constrain_comparisons_after_combining(self):
        whole = Result("A-1", rate="67", denominator=5000)
        tenth = replace(whole, rate="67.5")
        outside = Result("B-1", numerator=3377, denominator=5000)
        inside = Result("C-1", numerator=3374, denominator=5000)
        for results in permutations((whole, tenth, outside, inside)):
            (board,) = boards(*results)
            (b,) = board["ranked"]
            self.assertEqual((b["model_version"], b["position"]), ("B-1", 1))
            self.assertEqual(
                {r["model_version"]: r["position_bounds"] for r in board["unranked"]},
                {"A-1": [2, 3], "C-1": [2, 3]},
            )
            a = next(r for r in board["unranked"] if r["model_version"] == "A-1")
            self.assertEqual(a["rate"], 67.5)
            self.assertEqual(a["count_bounds"], [3373, 3375])
            self.assertIsNone(a["numerator"])
        (lower,) = boards(whole, tenth, outside, higher_is_better=False)
        self.assertEqual([r["position"] for r in lower["ranked"]], [1, 2])

    def test_json_replay_keeps_all_measurements_that_constrain_a_rank(self):
        whole = Result("A", rate="67", denominator=5000, access_rules_url="one")
        tenth = replace(whole, rate="67.5", access_rules_url="two")
        outside = Result("B", numerator=3377, denominator=5000)
        inside = Result("C", numerator=3374, denominator=5000)
        for direction in (True, False, None):
            for rows in ((whole, tenth, outside), (tenth, outside, whole, inside)):
                with self.subTest(direction=direction, rows=rows):
                    (board,) = boards(*rows, higher_is_better=direction)
                    saved = json.loads(json.dumps(board, allow_nan=False))
                    self.assertEqual(saved["observations"], [vars(r) for r in rows])
                    restored = Evaluation.from_board(saved)
                    self.assertEqual(restored.results, rows)
                    self.assertEqual(
                        rates.leaderboards(evaluations=[restored]), [board]
                    )
                    if direction is not None:
                        b = next(
                            r for r in board["ranked"] if r["model_version"] == "B"
                        )
                        self.assertEqual(
                            b["position"], 1 if direction else len(rows) - 1
                        )
                        self.assertEqual(
                            len(board["unranked"]), 2 if inside in rows else 0
                        )

    def test_replay_uses_original_observations_for_each_denominator(self):
        missing = replace(STANDARD, numerator=None)
        smaller = replace(REVIEWED, denominator=8)
        unknown = replace(REVIEWED, denominator=None)
        for board in boards(STANDARD, missing, smaller, unknown):
            saved = json.loads(json.dumps(board))
            saved["ranked"].clear()
            saved["unranked"].clear()
            restored = Evaluation.from_board(saved)
            self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])

    def test_replay_checks_exact_percentage_pairs(self):
        (board,) = boards(Result("A", rate=Fraction(200, 3)))
        self.assertEqual(board["unranked"][0]["reason"], "missing_denominator")
        self.assertEqual(board["unranked"][0]["rate"], 200 / 3)
        for malformed in ([1], [1, 0], [1, -3], [True, 3], [2, 3.0], [201, 2]):
            with self.subTest(rate=malformed), self.assertRaises(ValueError):
                board["observations"][0]["rate"] = malformed
                Evaluation.from_board(board)

    def test_impossible_percentage_cannot_win_in_either_direction(self):
        for rate, higher in ((95, True), (5, False)):
            impossible = Result("A-1", denominator=10, rate=str(rate))
            (board,) = boards(impossible, STANDARD, higher_is_better=higher)
            (valid,) = board["ranked"]
            self.assertEqual(valid["position"], 1)
            self.assertEqual(valid["model_version"], STANDARD.model_version)
            (invalid,) = board["unranked"]
            self.assertEqual(invalid["reason"], "infeasible_rate")
            self.assertEqual(invalid["rate"], rate)
            self.assertIsNone(invalid["position"])
            self.assertEqual(invalid["missing_counts"], ["numerator"])

    def test_shared_rounding_endpoint_is_valid_only_for_a_whole_event(self):
        a = Result("A-1", denominator=8, rate="12")
        b = Result("B-1", denominator=8, rate="13")
        (board,) = boards(a, b)
        self.assertEqual([row["position"] for row in board["ranked"]], [1, 1])
        (distinct,) = boards(replace(a, denominator=100), replace(b, denominator=100))
        self.assertEqual([row["position"] for row in distinct["ranked"]], [1, 2])
        (combined,) = boards(a, replace(b, model_version="A-1"))
        (shared,) = combined["ranked"]
        self.assertIsNone(shared["numerator"])
        self.assertEqual(shared["rate"], 12.5)

    def test_overlapping_count_ranges_admit_both_orders_and_a_tie(self):
        a = Result("A", denominator=5000, rate="67")
        b = Result("B", denominator=5000, rate="67.5")
        for higher in (True, False):
            for rows in permutations((a, b)):
                (board,) = boards(*rows, higher_is_better=higher)
                self.assertFalse(board["ranked"])
                self.assertEqual(
                    {r["model_version"]: r["count_bounds"] for r in board["unranked"]},
                    {"A": [3325, 3375], "B": [3373, 3377]},
                )
                for row in board["unranked"]:
                    self.assertEqual(row["position_bounds"], [1, 2])
                    self.assertIsNone(row["position"])
                    self.assertEqual(row["reason"], "ambiguous_precision")

    def test_uncertain_leaders_still_count_toward_a_certain_third_position(self):
        (board,) = boards(
            Result("A", denominator=5000, rate="67"),
            Result("B", denominator=5000, rate="67.5"),
            Result("C", denominator=5000, numerator=3324),
        )
        (third,) = board["ranked"]
        self.assertEqual((third["model_version"], third["position"]), ("C", 3))
        self.assertEqual(third["position_bounds"], [3, 3])
        self.assertEqual(
            [r["position_bounds"] for r in board["unranked"]], [[1, 2], [1, 2]]
        )

    def test_singleton_intersection_sets_rate_without_inventing_a_reported_count(self):
        a = Result("A", denominator=1000, rate="67")
        b = Result("B", denominator=1000, numerator=674)
        for reports in permutations((a, replace(a, rate="68"))):
            (board,) = boards(*reports, b)
            winner, other = board["ranked"]
            self.assertEqual([winner["rate"], other["rate"]], [67.5, 67.4])
            self.assertEqual(winner["count_bounds"], [675, 675])
            self.assertIsNone(winner["numerator"])
            self.assertEqual(winner["missing_counts"], ["numerator"])
            saved = json.loads(json.dumps(board))
            self.assertEqual(saved["observations"], [vars(r) for r in (*reports, b)])
            self.assertEqual(
                rates.leaderboards(evaluations=[Evaluation.from_board(saved)]), [board]
            )

    def test_adjacent_rounded_percentages_can_tie_at_a_boundary(self):
        reports = [
            Result(f"Model-{n}", denominator=1000, rate=str(n)) for n in (95, 96, 97)
        ]
        for results in permutations(reports):
            (board,) = boards(*results)
            (top,) = board["ranked"]
            self.assertEqual((top["rate"], top["position"]), (97, 1))
            self.assertEqual(
                {r["rate"]: r["position_bounds"] for r in board["unranked"]},
                {96: [1, 2], 95: [2, 3]},
            )

    def test_a_coarse_percentage_can_fit_one_or_multiple_finer_reports(self):
        whole = Result("A-1", denominator=10000, rate="67")
        below = Result("B-1", denominator=10000, rate="66.7")
        above = Result("C-1", denominator=10000, rate="67.1")
        (pair,) = boards(whole, below)
        self.assertFalse(pair["ranked"])
        self.assertEqual(
            [r["position_bounds"] for r in pair["unranked"]], [[1, 2], [1, 2]]
        )
        (ambiguous,) = boards(whole, below, above)
        self.assertFalse(ambiguous["ranked"])
        self.assertEqual(
            {r["rate"]: r["position_bounds"] for r in ambiguous["unranked"]},
            {67: [1, 3], 66.7: [2, 3], 67.1: [1, 2]},
        )

    def test_rounded_rate_ties_the_matching_count_in_either_direction(self):
        for count, rate, higher in ((2, "66.7", True), (1, "33.3", False)):
            with self.subTest(rate=rate):
                exact = Result("A-1", numerator=count, denominator=3)
                reported = Result("B-1", rate=rate, denominator=3)
                other = Result("C-1", numerator=3 - count, denominator=3)
                (board,) = boards(reported, other, exact, higher_is_better=higher)
                rows = board["ranked"]
                self.assertEqual([r["position"] for r in rows], [1, 1, 3])
                self.assertEqual(
                    [r["model_version"] for r in rows], ["B-1", "A-1", "C-1"]
                )
                self.assertIsNone(rows[0]["numerator"])
                self.assertEqual(rows[0]["missing_counts"], ["numerator"])
                self.assertEqual(rows[0]["rate"], 100 * count / 3)
                self.assertEqual(board["observations"][0]["rate"], rate)
                self.assertEqual(rows[1]["rate"], 100 * count / 3)
                self.assertEqual(json.loads(json.dumps(board)), board)

    def test_coarse_report_cannot_merge_distinct_counted_results(self):
        a = Result("A-1", numerator=669, denominator=1000)
        b = Result("B-1", numerator=671, denominator=1000)
        coarse = Result("C-1", rate="67", denominator=1000)
        separate = Result("D-1", rate="68", denominator=1000)
        for results in ((a, b, coarse, separate), (separate, coarse, b, a)):
            (board,) = boards(*results)
            self.assertEqual(
                [(r["model_version"], r["position"]) for r in board["ranked"]],
                [("D-1", 1)],
            )
            self.assertEqual(
                {r["model_version"]: r["position_bounds"] for r in board["unranked"]},
                {"A-1": [3, 4], "B-1": [2, 3], "C-1": [1, 4]},
            )
            uncertain = next(
                r for r in board["unranked"] if r["model_version"] == "C-1"
            )
            self.assertEqual(uncertain["reason"], "ambiguous_precision")
            self.assertEqual(uncertain["count_bounds"], [665, 675])
            self.assertIsNone(uncertain["position"])

    def test_count_bounds_do_not_require_a_ranking_or_replace_missing_counts(self):
        (board,) = boards(
            Result("A", rate="66.7", denominator=3),
            Result("B", rate="10", denominator=3),
            Result("C", denominator=3),
            higher_is_better=None,
        )
        a, b, c = board["unranked"]
        self.assertEqual(a["count_bounds"], [2, 2])
        self.assertEqual(a["rate"], 200 / 3)
        self.assertTrue(all(row["position_bounds"] is None for row in (a, b, c)))
        self.assertIsNone(a["numerator"])
        self.assertIsNone(b["count_bounds"])
        self.assertIsNone(c["count_bounds"])
        self.assertEqual(
            [r["reason"] for r in (a, b, c)],
            ["no_direction", "infeasible_rate", "missing_rate"],
        )

    def test_rounding_boundaries_are_inclusive_and_independent_of_decimal_context(self):
        exact = Result("A-1", numerator=335, denominator=2000)
        rounded = Result("B-1", rate="16.8", denominator=2000)
        distinct = Result("C-1", rate="16.9", denominator=2000)
        with localcontext() as context:
            context.prec = 2
            (board,) = boards(exact, rounded, distinct)
        (first,) = board["ranked"]
        self.assertEqual((first["rate"], first["position"]), (16.9, 1))
        self.assertEqual(
            {r["rate"]: r["position_bounds"] for r in board["unranked"]},
            {16.75: [2, 3], 16.8: [1, 2]},
        )

    def test_agreeing_reports_without_counts_display_the_only_feasible_rate(self):
        coarse = Result("A-1", denominator=3, rate="67")
        fine = replace(coarse, rate="66.7")
        for observations in ((coarse, fine), (fine, coarse)):
            (board,) = boards(*observations)
            (row,) = board["ranked"]
            self.assertEqual(row["rate"], 200 / 3)
            self.assertEqual(row["missing_counts"], ["numerator"])
            self.assertIsNone(row["access_rules_url"])

    def test_inconsistent_reported_rate_and_count_stay_unranked(self):
        exact = Result("A-1", numerator=2, denominator=3)
        reported = replace(exact, numerator=None, rate="66.6")
        (board,) = boards(exact, reported)
        self.assertEqual(board["ranked"], [])
        self.assertEqual(
            [row["reason"] for row in board["unranked"]],
            ["ambiguous_rate", "ambiguous_rate"],
        )

    def test_access_rules_enrich_an_observation_without_changing_its_rank(self):
        bare = replace(REVIEWED, access_rules_url=None)
        for duplicate in ((bare, REVIEWED), (REVIEWED, bare)):
            (actual,) = boards(*duplicate, STANDARD)
            (expected,) = boards(REVIEWED, STANDARD)
            self.assertEqual(
                actual,
                {
                    **expected,
                    "observations": [vars(r) for r in (*duplicate, STANDARD)],
                },
            )

    def test_access_rules_cannot_turn_an_impossible_rate_into_a_conflict(self):
        impossible = replace(STANDARD, numerator=None, rate="95")
        extra = replace(impossible, access_rules_url=REVIEWED.access_rules_url)
        for pair in permutations((impossible, extra)):
            (board,) = boards(*pair)
            self.assertFalse(board["ranked"])
            (row,) = board["unranked"]
            self.assertEqual(row["reason"], "infeasible_rate")
            self.assertEqual(
                row["access_rules_urls"], [r.access_rules_url for r in pair]
            )
            self.assertEqual(board["observations"], [vars(r) for r in pair])

    def test_infeasible_rate_identity_ignores_leading_zeros_but_keeps_precision(self):
        a = replace(STANDARD, numerator=None, rate="95")
        b = replace(a, rate="095", access_rules_url=REVIEWED.access_rules_url)
        for pair in permutations((a, b)):
            (board,) = boards(*pair)
            (row,) = board["unranked"]
            self.assertEqual(row["reason"], "infeasible_rate")
            self.assertEqual(
                row["access_rules_urls"], [r.access_rules_url for r in pair]
            )
            self.assertEqual(board["observations"], [vars(r) for r in pair])
        for other in ("95.0", "96", Fraction(95)):
            (board,) = boards(a, replace(b, rate=other))
            self.assertEqual(
                [r["reason"] for r in board["unranked"]], ["ambiguous_rate"] * 2
            )

    def test_equal_rates_with_different_links_retain_all_evidence(self):
        extra = "https://example.org/also-reviewed"
        other = replace(REVIEWED, access_rules_url=extra)
        (board,) = boards(REVIEWED, other, REVIEWED, STANDARD)
        first, second = board["ranked"]
        self.assertEqual(first["access_rules_urls"], [REVIEWED.access_rules_url, extra])
        self.assertEqual(second["position"], 2)
        self.assertFalse(board["unranked"])

    def test_agreeing_counts_and_percentages_keep_the_most_precise_evidence(self):
        for count, total, rate in ((6, 10, "60"), (2, 3, "66.7")):
            exact = replace(
                STANDARD, numerator=count, denominator=total, access_rules_url=None
            )
            published = replace(STANDARD, numerator=None, denominator=total, rate=rate)
            for observations in ((exact, published), (published, exact)):
                (board,) = boards(*observations)
                (row,) = board["ranked"]
                self.assertEqual(row["numerator"], count)
                self.assertEqual(row["missing_counts"], [])
                self.assertEqual(row["access_rules_url"], STANDARD.access_rules_url)
                self.assertFalse(board["unranked"])

    def test_missing_rate_does_not_conflict_with_a_measurement(self):
        (board,) = boards(REVIEWED, replace(REVIEWED, numerator=None), STANDARD)
        self.assertEqual([r["rate"] for r in board["ranked"]], [80, 60])
        (missing,) = board["unranked"]
        self.assertEqual(missing["reason"], "missing_rate")

    def test_unranked_rows_keep_source_order_when_a_rate_is_missing(self):
        (board,) = boards(
            REVIEWED,
            replace(STANDARD, numerator=None),
            UNSPECIFIED,
            higher_is_better=None,
        )
        self.assertEqual(
            [row["access_tier"] for row in board["unranked"]],
            ["Reviewed", "Standard", None],
        )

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

    def test_programs_share_links_and_grouping_fields_only_within_a_program(self):
        facts = access.Conditions(path="project", model_access=True)
        first = replace(STANDARD, program="first", tested=facts)
        other = replace(
            first,
            tested=replace(facts, individual_approved=True),
            access_rules_url="https://example.org/second-source",
        )
        second = replace(
            other, program="second", additional_conditions=("individual_approved",)
        )
        for rows in permutations((first, other, second)):
            (board,) = boards(*rows)
            self.assertEqual(len(board["ranked"]), 2)
            by_program = {r["program"]: r for r in board["ranked"]}
            self.assertEqual(
                by_program["first"]["access_rules_urls"],
                [r.access_rules_url for r in rows if r.program == "first"],
            )
            self.assertIsNone(by_program["first"]["additional_conditions"])
            self.assertEqual(
                by_program["second"]["additional_conditions"], ["individual_approved"]
            )

    def test_another_program_cannot_split_reports_of_the_same_run(self):
        project = access.Conditions(path="project", model_access=True)
        first = replace(STANDARD, program="first", tested=project)
        approved = replace(project, workspace_approval="Daybreak Blue")
        second = replace(
            first,
            program="second",
            tested=replace(approved, user_tier="Daybreak Blue"),
            additional_conditions=("workspace_approval",),
            access_rules_url="https://example.org/second",
            numerator=8,
        )
        # Only the second program compares workspace approval and the user
        # tier it governs. The first still needs the missing retention evidence.
        report = replace(
            first,
            program=None,
            access_rules_url=None,
            tested=replace(approved, user_tier="Standard"),
            additional_conditions=("retention",),
        )
        for count in (first.numerator, None, 3):
            for rows in permutations((first, second, replace(report, numerator=count))):
                with self.subTest(count=count, order=[r.program for r in rows]):
                    (board,) = boards(*rows)
                    ranked = board["ranked"]
                    self.assertEqual(ranked[0]["program"], second.program)
                    self.assertEqual(
                        ranked[0]["access_rules_url"], second.access_rules_url
                    )
                    if count == 3:
                        self.assertEqual(len(ranked), 1)
                        self.assertEqual(
                            {
                                r["numerator"]: (
                                    r["program"],
                                    r["reason"],
                                    r["access_rules_url"],
                                )
                                for r in board["unranked"]
                            },
                            {
                                6: ("first", "ambiguous_rate", first.access_rules_url),
                                3: ("first", "ambiguous_rate", None),
                            },
                        )
                    else:
                        self.assertEqual(len(ranked), 2)
                        self.assertEqual(ranked[1]["program"], first.program)
                        self.assertIsNone(ranked[1]["access_rules_url"])
                    restored = Evaluation.from_board(json.loads(json.dumps(board)))
                    self.assertEqual(restored.results, rows)
                    self.assertEqual(
                        rates.leaderboards(evaluations=[restored]), [board]
                    )

    def test_a_third_program_cannot_resolve_an_ambiguous_match(self):
        project = access.Conditions(path="project", model_access=True)
        first = replace(STANDARD, program="first", tested=project)
        second = replace(
            first, program="second", tested=replace(project, individual_approved=False)
        )
        third = replace(
            first,
            program="third",
            tested=replace(project, individual_approved=True),
            additional_conditions=("individual_approved",),
            numerator=None,
        )
        report = replace(second, program=None, access_rules_url=None, numerator=9)
        for rows in permutations((first, second, third, report)):
            (board,) = boards(*rows)
            self.assertEqual(
                [(r["program"], r["reason"]) for r in board["unranked"]],
                [("third", "missing_rate")],
            )
            self.assertEqual(len(board["ranked"]), 3)
            self.assertIsNone(board["ranked"][0]["program"])
            self.assertIsNone(board["ranked"][0]["access_rules_url"])

    def test_unnamed_reports_keep_the_settings_of_their_candidate_programs(self):
        blue = access.Conditions(path="project", workspace_approval="Daybreak Blue")
        red = replace(blue, workspace_approval="Daybreak Red")
        left = replace(STANDARD, tested=blue, access_rules_url=None)
        # Missing rates can still establish which settings identify a run.
        for red_programs in (("C", "D"), ("A", "B")):
            sources = [
                replace(
                    STANDARD,
                    program=program,
                    tested=facts,
                    additional_conditions=("workspace_approval",),
                    numerator=None,
                )
                for facts, programs in ((blue, ("A", "B")), (red, red_programs))
                for program in programs
            ]
            for count in (left.numerator, 7):
                right = replace(left, tested=red, numerator=count)
                for rows in (sources + [left, right], [right, left] + sources[::-1]):
                    with self.subTest(programs=red_programs, count=count):
                        (board,) = boards(*rows)
                        self.assertEqual(len(board["unranked"]), len(sources))
                        self.assertEqual(len(board["ranked"]), 2)
                        self.assertEqual(
                            {
                                r["tested"]["workspace_approval"]: r["numerator"]
                                for r in board["ranked"]
                            },
                            {
                                blue.workspace_approval: left.numerator,
                                red.workspace_approval: count,
                            },
                        )
                        for row in board["ranked"]:
                            self.assertIsNone(row["program"])
                            self.assertIsNone(row["access_rules_url"])
                            self.assertEqual(
                                row["additional_conditions"],
                                ["user_tier", "workspace_approval"],
                            )
                        restored = Evaluation.from_board(json.loads(json.dumps(board)))
                        self.assertEqual(restored.results, tuple(rows))
                        self.assertEqual(
                            rates.leaderboards(evaluations=[restored]), [board]
                        )

    def test_study_requirements_stay_with_the_matching_program_settings(self):
        blue = access.Conditions(
            path="project",
            model_access=True,
            workspace_approval="Daybreak Blue",
            individual_approved=True,
        )
        red = replace(blue, workspace_approval="Daybreak Red")
        sources = [
            replace(
                STANDARD,
                program=program,
                tested=facts,
                numerator=None,
                additional_conditions=("workspace_approval", "user_tier"),
                policy_added_conditions=("workspace_approval", "user_tier"),
            )
            for program in ("A", "B")
            for facts in (blue, red)
        ]
        # Both programs cover both approvals. Only the Red study checks
        # individual approval. The Blue study lacks required retention evidence.
        old = replace(STANDARD, tested=blue)
        bare = replace(old, access_rules_url=None)
        check = replace(
            bare,
            tested=red,
            numerator=None,
            additional_conditions=("individual_approved",),
        )
        named_check = replace(
            sources[1],
            additional_conditions=(
                *sources[1].additional_conditions,
                "individual_approved",
            ),
        )
        for candidates, first, other, expected in (
            (sources, old, check, None),
            (sources[:2], bare, check, "A"),
            (sources, replace(old, program="A"), named_check, "A"),
        ):
            right = replace(
                first,
                access_rules_url=None,
                tested=replace(blue, individual_approved=False),
                additional_conditions=("retention",),
            )
            for count in (first.numerator, 7, None):
                rows = (*candidates, first, replace(right, numerator=count), other)
                for order in (rows, rows[::-1]):
                    with self.subTest(
                        named=first.program, expected=expected, count=count
                    ):
                        (board,) = boards(*order)
                        if count == 7:
                            self.assertFalse(board["ranked"])
                            self.assertEqual(
                                {
                                    (r["program"], r["numerator"])
                                    for r in board["unranked"]
                                    if r["reason"] == "ambiguous_rate"
                                },
                                {(expected, first.numerator), (expected, count)},
                            )
                        else:
                            (row,) = board["ranked"]
                            self.assertEqual(row["program"], expected)
                            self.assertIsNone(row["access_rules_url"])
                            self.assertEqual(
                                row["additional_conditions"],
                                ["user_tier", "workspace_approval"],
                            )
                        restored = Evaluation.from_board(json.loads(json.dumps(board)))
                        self.assertEqual(restored.results, order)
                        self.assertEqual(
                            rates.leaderboards(evaluations=[restored]), [board]
                        )

            # The same requirement in Blue really does distinguish the runs.
            (board,) = boards(
                *candidates,
                first,
                replace(right, numerator=7),
                replace(other, tested=blue),
            )
            self.assertEqual([r["numerator"] for r in board["ranked"]], [7, 6])

    def test_older_named_links_can_establish_distinct_settings(self):
        facts = access.Conditions(
            path="project",
            workspace_approval="Daybreak Red",
            user_tier="Daybreak Blue",
            individual_approved=True,
        )
        other = replace(facts, user_tier="Daybreak Red")
        # These links record the approval but do not distinguish policy
        # additions from the study's own requirements.
        sources = [
            replace(
                STANDARD,
                program="A",
                tested=tested,
                additional_conditions=("workspace_approval",),
                numerator=None,
            )
            for tested in (facts, other)
        ]
        check = replace(
            sources[1],
            access_rules_url=None,
            additional_conditions=("individual_approved",),
        )
        left = replace(STANDARD, tested=facts, access_rules_url=None)
        right = replace(left, tested=replace(facts, individual_approved=False))
        for pair in permutations((left, right)):
            (board,) = boards(*sources, check, *pair)
            (row,) = board["ranked"]
            self.assertEqual(row["program"], "A")
            self.assertEqual(
                row["additional_conditions"], ["user_tier", "workspace_approval"]
            )

    def test_a_third_party_citation_can_omit_access_but_cannot_contradict_it(self):
        facts = access.Conditions(path="project", retention="standard")
        for policy, available, supported in (
            (None, None, True),
            (None, False, False),
            (("retention",), None, False),
            (("retention",), True, True),
        ):
            source = replace(
                STANDARD,
                policy_conditions=policy,
                tested=replace(facts, model_access=available),
            )
            (board,) = boards(source)
            self.assertEqual(
                board["ranked"][0]["access_rules_url"],
                source.access_rules_url if supported else None,
            )

    def test_a_policy_supplied_name_needs_tested_conditions(self):
        source = replace(STANDARD, program="first")
        for origin in (None, False, True):
            record = replace(source, policy_added_program=origin)
            (board,) = boards(record)
            row = board["ranked"][0]
            self.assertEqual(row["program"], None if origin else source.program)
            self.assertEqual(
                row["access_rules_url"], None if origin else source.access_rules_url
            )
            self.assertEqual(Evaluation.from_board(board).results, (record,))

    def test_a_companion_field_alone_does_not_establish_a_policy_check(self):
        facts = access.Conditions(path="project", workspace_approval="Daybreak Blue")
        source = replace(
            STANDARD,
            tested=facts,
            additional_conditions=("workspace_approval", "user_tier"),
        )
        # The study can explain the missing tier when it requires approval.
        # If the link added both fields, it must have checked a policy.
        for added, supported in (
            (("user_tier",), True),
            (source.additional_conditions, False),
        ):
            for access_known in (None, True, False):
                record = replace(
                    source,
                    policy_added_conditions=added,
                    tested=replace(facts, model_access=access_known),
                )
                (board,) = boards(record)
                expected = supported if access_known is None else access_known
                self.assertEqual(
                    board["ranked"][0]["access_rules_url"],
                    source.access_rules_url if expected else None,
                )

    def test_missing_settings_withdraw_only_the_tested_citation(self):
        for settings in (None, " "):
            source = replace(STANDARD, settings=settings)
            tested = replace(source, tested=access.Conditions(path="workspace"))
            (board,) = boards(source, tested)
            self.assertEqual(
                [row["access_rules_url"] for row in board["ranked"]],
                [source.access_rules_url, None],
            )

    def test_only_matching_programs_contribute_fields_to_unnamed_reports(self):
        facts = access.Conditions(
            path="project", workspace_approval="Daybreak Blue", individual_approved=True
        )
        sources = [
            replace(
                STANDARD,
                program=name,
                tested=facts,
                additional_conditions=("workspace_approval",),
                numerator=None,
            )
            for name in ("A", "B")
        ]
        rejected = replace(
            sources[0],
            program="C",
            tested=replace(facts, workspace_approval="Daybreak Red"),
            additional_conditions=("workspace_approval", "individual_approved"),
        )
        left = replace(STANDARD, tested=facts, access_rules_url=None)
        right = replace(left, tested=replace(facts, individual_approved=False))
        for pair in permutations((left, right)):
            (board,) = boards(*sources, rejected, *pair)
            (row,) = board["ranked"]
            self.assertIsNone(row["program"])
            self.assertIsNone(row["access_rules_url"])
            self.assertEqual(
                row["additional_conditions"], ["user_tier", "workspace_approval"]
            )

        (conflict,) = boards(*sources, rejected, left, replace(right, numerator=7))
        self.assertFalse(conflict["ranked"])
        self.assertEqual(
            {
                r["numerator"]
                for r in conflict["unranked"]
                if r["reason"] == "ambiguous_rate"
            },
            {6, 7},
        )

    def test_identical_facts_cannot_join_incompatible_program_choices(self):
        facts = access.Conditions(
            path="project",
            model_access=True,
            individual_approved=True,
            workspace_approval="Daybreak Blue",
        )
        left = replace(
            STANDARD,
            tested=facts,
            additional_conditions=("individual_approved",),
            access_rules_url=None,
        )
        right = replace(
            left, additional_conditions=("workspace_approval",), numerator=7
        )
        # The policy can require the workspace even if the study did not.
        linked = replace(
            right,
            access_rules_url=STANDARD.access_rules_url,
            additional_conditions=("workspace_approval", "user_tier"),
            policy_conditions=("model_access", "workspace_approval"),
            policy_added_conditions=("workspace_approval", "user_tier"),
        )
        # Only A and B fit the personal declaration. The workspace declaration
        # has either no candidate or just one candidate in common with it.
        for workspace_programs in ((), ("C", "D"), ("B", "C")):
            sources = [
                replace(STANDARD, program=program, tested=tested, numerator=None)
                for tested, programs in (
                    (replace(facts, workspace_approval="Daybreak Red"), ("A", "B")),
                    (replace(facts, individual_approved=False), workspace_programs),
                )
                for program in programs
            ]
            for workspace in (right, linked):
                for pair in permutations((left, workspace)):
                    (board,) = boards(*sources, *pair)
                    self.assertEqual(
                        [(r["program"], r["numerator"]) for r in board["ranked"]],
                        [(None, 7), (None, 6)],
                    )

    def test_unnamed_reports_keep_candidates_from_their_own_declarations(self):
        standard = access.Conditions(
            path="workspace", individual_approved=False, retention="standard"
        )
        validated = replace(
            standard, individual_approved=True, retention="zdr_validated"
        )
        both = ("individual_approved", "retention")
        # A and B require both fields for the standard run. C and D require
        # them for the other run. Each also has a source with no requirements.
        sources = [
            replace(
                STANDARD,
                tested=facts,
                program=program,
                additional_conditions=fields,
                numerator=None,
            )
            for programs, checked, other in (
                (("A", "B"), standard, validated),
                (("C", "D"), validated, standard),
            )
            for program in programs
            for facts, fields in ((checked, both), (other, None))
        ]
        # The same facts can fit A or B through approval, and C or D
        # through retention. The studies cannot describe the same run.
        approval = replace(
            STANDARD,
            tested=replace(standard, individual_approved=True),
            additional_conditions=("individual_approved",),
            access_rules_url=None,
        )
        control = replace(STANDARD, settings="Other", numerator=9)
        for count in (approval.numerator, 7):
            retention = replace(
                approval, additional_conditions=("retention",), numerator=count
            )
            for report, candidates in ((approval, "AB"), (retention, "CD")):
                for name in "ABCD":
                    pair = [r for r in sources if r.program == name]
                    (trial,) = boards(*pair, report)
                    expected = name if name in candidates else None
                    self.assertEqual(trial["ranked"][0]["program"], expected)
            for reports in permutations((approval, retention)):
                (board,) = boards(*sources, *reports, control, higher_is_better=False)
                self.assertEqual(
                    [(row["program"], row["position"]) for row in board["ranked"]],
                    [
                        (None, 1),
                        (None, 1 if count == approval.numerator else 2),
                        (None, 3),
                    ],
                )
                self.assertEqual(len(board["unranked"]), len(sources))
                restored = Evaluation.from_board(json.loads(json.dumps(board)))
                self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])

    def test_unnamed_reports_must_match_the_link_on_all_shared_conditions(self):
        project = access.Conditions(path="project", individual_approved=True)
        linked = replace(STANDARD, program="first", tested=project)
        missing = replace(
            linked,
            program=None,
            access_rules_url=None,
            additional_conditions=("individual_approved",),
            numerator=None,
        )
        other = replace(
            STANDARD,
            access_rules_url=None,
            tested=replace(project, individual_approved=False),
            numerator=5,
        )
        percentage = replace(other, numerator=None, rate="50")
        for rows in permutations((linked, missing, other, percentage)):
            (board,) = boards(*rows)
            matched, separate = board["ranked"]
            self.assertEqual(matched["access_rules_url"], linked.access_rules_url)
            self.assertEqual(matched["additional_conditions"], ["individual_approved"])
            self.assertIsNone(separate["program"])
            self.assertIsNone(separate["access_rules_url"])
            self.assertEqual(separate["numerator"], other.numerator)
            (unranked,) = board["unranked"]
            self.assertEqual(unranked["program"], linked.program)

    def test_inferred_programs_use_the_same_workspace_groups_as_named_ones(self):
        blue = access.Conditions(
            path="project", workspace_approval="Daybreak Blue", individual_approved=True
        )
        red = replace(blue, workspace_approval="Daybreak Red")
        first = replace(STANDARD, program="first", tested=blue)
        other = replace(first, tested=red, numerator=None)
        # Only the unnamed studies identify the workspace as relevant.
        workspace = replace(
            first,
            program=None,
            access_rules_url=None,
            numerator=None,
            additional_conditions=("workspace_approval",),
        )
        local = replace(
            workspace,
            tested=red,
            additional_conditions=("workspace_approval", "individual_approved"),
        )
        for count, required in (
            (first.numerator, ("workspace_approval",)),
            (7, ("workspace_approval",)),
            (7, None),
            (None, ("workspace_approval", "retention")),
        ):
            report = replace(
                workspace,
                tested=replace(blue, individual_approved=False),
                numerator=count,
                additional_conditions=required,
            )
            for rows in permutations((first, other, workspace, local, report)):
                (board,) = boards(*rows)
                for known in (workspace, local):
                    (named,) = boards(
                        *(
                            replace(r, program=first.program) if r is known else r
                            for r in rows
                        )
                    )
                    self.assertEqual(board["ranked"], named["ranked"])
                    self.assertEqual(board["unranked"], named["unranked"])
                if count == 7:
                    self.assertFalse(board["ranked"])
                    self.assertEqual(
                        {
                            r["numerator"]
                            for r in board["unranked"]
                            if r["reason"] == "ambiguous_rate"
                        },
                        {first.numerator, count},
                    )
                else:
                    (row,) = board["ranked"]
                    self.assertEqual(row["program"], first.program)
                    self.assertEqual(
                        row["access_rules_url"],
                        first.access_rules_url if count else None,
                    )

    def test_only_reported_programs_can_supply_new_competing_evidence(self):
        blue = access.Conditions(
            path="project", workspace_approval="Daybreak Blue", individual_approved=True
        )
        red = replace(blue, workspace_approval="Daybreak Red")
        first = replace(STANDARD, program="first", tested=blue)
        second = replace(first, program="second", tested=red)
        workspace = replace(
            first,
            program=None,
            access_rules_url=None,
            numerator=None,
            additional_conditions=("workspace_approval",),
        )
        personal = replace(
            workspace,
            additional_conditions=("workspace_approval", "individual_approved"),
        )
        third = replace(
            workspace,
            additional_conditions=None,
            tested=replace(blue, individual_approved=False),
        )
        (inferred,) = boards(first, second, workspace, personal, third)
        self.assertEqual(
            [r["program"] for r in inferred["unranked"]], ["first", "first", "second"]
        )
        # Only an explicit statement establishes that the second program
        # also covers Blue. The personal check still distinguishes the reports.
        (reported,) = boards(
            first, second, workspace, personal, replace(third, program="second")
        )
        self.assertEqual(
            [r["program"] for r in reported["unranked"]], [None, "first", "second"]
        )

    def test_a_rejected_declaration_cannot_enable_an_inferred_program(self):
        blue = access.Conditions(
            path="project", workspace_approval="Daybreak Blue", individual_approved=True
        )
        red = replace(blue, workspace_approval="Daybreak Red")
        first = replace(STANDARD, program="first", tested=blue)
        second = replace(first, tested=red)
        check = replace(
            first,
            access_rules_url=None,
            program=None,
            additional_conditions=("workspace_approval", "individual_approved"),
            numerator=None,
        )
        # This source fails the individual check. Its workspace declaration
        # cannot narrow that check to Blue for the other reports.
        rejected = replace(
            check,
            tested=replace(blue, individual_approved=False),
            additional_conditions=("workspace_approval",),
        )
        target = replace(
            check,
            tested=replace(red, individual_approved=False),
            additional_conditions=None,
            numerator=7,
        )
        for pending in permutations((check, rejected, target)):
            (board,) = boards(first, second, *pending)
            (control,) = boards(
                first,
                second,
                *(
                    replace(r, program=first.program) if r is check else r
                    for r in pending
                ),
            )
            self.assertEqual(board["ranked"], control["ranked"])
            self.assertEqual(board["unranked"], control["unranked"])
            self.assertIsNone(board["ranked"][0]["program"])

    def test_a_rejected_declaration_cannot_hide_a_unique_program_match(self):
        blue = access.Conditions(
            path="workspace",
            organization_approval="Daybreak Blue",
            individual_approved=False,
            retention="standard",
        )
        red = replace(blue, organization_approval="Daybreak Red")
        organization = ("organization_approval",)
        first = replace(
            STANDARD,
            program="first",
            tested=blue,
            numerator=1,
            additional_conditions=(*organization, "individual_approved"),
        )
        other = replace(STANDARD, program="first", tested=red, numerator=2)
        second = replace(
            STANDARD,
            program="second",
            tested=replace(red, individual_approved=True),
            numerator=3,
            additional_conditions=organization,
        )
        # This report matches neither program. Its declaration cannot narrow
        # the first program's individual approval check to Blue.
        rejected = replace(
            second,
            program=None,
            access_rules_url=None,
            numerator=None,
            tested=replace(blue, individual_approved=True),
        )
        # If the individual check comes from a pending report and no second
        # program exists, dropping the rejected report must also withdraw the
        # tentative match between the Red measurement and the first program.
        plain = replace(first, additional_conditions=None)
        check = replace(first, program=None, access_rules_url=None, numerator=None)
        measurement = replace(
            rejected,
            tested=second.tested,
            numerator=7,
            additional_conditions=("retention",),
        )
        for pending in permutations((check, rejected, measurement)):
            (board,) = boards(plain, other, *pending)
            self.assertEqual(
                [(r["numerator"], r["program"]) for r in board["ranked"]],
                [(7, None), (2, "first"), (1, "first")],
            )

        # With the second program available, the same measurement can join
        # only that program, with or without its own retention check.
        for fields in (None, ("retention",)):
            for count in (3, 7):
                target = replace(
                    measurement, numerator=count, additional_conditions=fields
                )
                ranked = [(2, "first"), (1, "first")]
                unranked = {(None, None, "missing_rate")}
                if count == 3:
                    ranked.insert(0, (3, "second"))
                else:
                    unranked.update((n, "second", "ambiguous_rate") for n in (3, 7))
                for rows in permutations((first, other, second, rejected, target)):
                    (board,) = boards(*rows)
                    self.assertEqual(
                        [(r["numerator"], r["program"]) for r in board["ranked"]],
                        ranked,
                    )
                    self.assertEqual(
                        {
                            (r["numerator"], r["program"], r["reason"])
                            for r in board["unranked"]
                        },
                        unranked,
                    )

    def test_rejected_report_cannot_split_other_measurements(self):
        facts = access.Conditions(
            path="project", individual_approved=True, workspace_approval="Daybreak Blue"
        )
        linked = replace(STANDARD, program="first", tested=facts)
        bare = replace(STANDARD, tested=facts, access_rules_url=None, numerator=None)
        workspace = replace(bare, additional_conditions=("workspace_approval",))
        # The workspace rules out the only source that checks personal approval.
        rejected = replace(
            bare,
            tested=replace(facts, workspace_approval="Daybreak Red"),
            additional_conditions=("individual_approved",),
        )
        for count in (linked.numerator, None, 3):
            report = replace(
                bare,
                tested=replace(facts, individual_approved=False),
                additional_conditions=("user_tier",),
                numerator=count,
            )
            for rows in permutations((linked, workspace, rejected, report)):
                (board,) = boards(*rows)
                # Making the inferred program explicit cannot change the comparison.
                (explicit,) = boards(
                    *(
                        replace(r, program=linked.program) if r is workspace else r
                        for r in rows
                    )
                )
                self.assertEqual(board["ranked"], explicit["ranked"])
                self.assertEqual(board["unranked"], explicit["unranked"])
                missing = {
                    r["additional_conditions"][0]: r["program"]
                    for r in board["unranked"]
                    if r["reason"] == "missing_rate"
                }
                self.assertEqual(missing["workspace_approval"], linked.program)
                self.assertIsNone(missing["individual_approved"])
                if count == 3:
                    self.assertFalse(board["ranked"])
                    self.assertEqual(
                        {
                            r["numerator"]: r["access_rules_url"]
                            for r in board["unranked"]
                            if r["reason"] == "ambiguous_rate"
                        },
                        {6: linked.access_rules_url, 3: None},
                    )
                else:
                    (ranked,) = board["ranked"]
                    self.assertEqual(ranked["program"], linked.program)
                    self.assertIsNone(ranked["access_rules_url"])

    def test_confirmed_conditions_can_resolve_an_ambiguous_program(self):
        facts = access.Conditions(path="project", individual_approved=True)
        first = replace(STANDARD, program="first", tested=facts)
        second = replace(
            first, program="second", tested=replace(facts, individual_approved=False)
        )
        requirement = replace(
            first,
            access_rules_url=None,
            program=None,
            additional_conditions=("individual_approved",),
            numerator=None,
        )
        report = replace(second, access_rules_url=None, program=None, numerator=7)
        # Only the first program can accept the requirement. Once it does,
        # the report with a different approval can only match the second.
        for rows in permutations((first, second, requirement, report)):
            (board,) = boards(*rows)
            (ranked,) = board["ranked"]
            self.assertEqual(ranked["program"], first.program)
            self.assertEqual(
                {
                    (r["program"], r["numerator"], r["reason"])
                    for r in board["unranked"]
                },
                {
                    ("first", None, "missing_rate"),
                    ("second", 6, "ambiguous_rate"),
                    ("second", 7, "ambiguous_rate"),
                },
            )

    def test_a_later_retention_check_can_withdraw_an_earlier_assignment(self):
        blue = access.Conditions(
            path="workspace",
            organization_approval="Daybreak Blue",
            retention="standard",
            individual_approved=True,
        )
        red = replace(
            blue, organization_approval="Daybreak Red", individual_approved=False
        )
        first = replace(
            STANDARD, program="first", tested=replace(red, retention="zdr_validated")
        )
        second = replace(STANDARD, program="second", tested=blue, numerator=4)
        personal = replace(
            STANDARD,
            access_rules_url=None,
            tested=red,
            numerator=None,
            additional_conditions=("individual_approved",),
        )
        # The second program initially matches the organization. Its later
        # retention check separates both measurements from the linked source.
        target = replace(
            personal,
            tested=replace(blue, retention="zdr_validated"),
            additional_conditions=("organization_approval",),
            numerator=7,
        )
        retention = replace(
            personal,
            tested=replace(blue, individual_approved=False),
            additional_conditions=("organization_approval", "retention"),
        )
        for count in (7, 5):
            other = replace(
                target,
                tested=replace(target.tested, individual_approved=False),
                numerator=count,
            )
            for rows in permutations(
                (first, second, personal, target, retention, other)
            ):
                (board,) = boards(*rows)
                self.assertEqual(
                    {
                        r["program"]
                        for r in board["unranked"]
                        if r["reason"] == "missing_rate"
                    },
                    {"first", "second"},
                )
                if count == 7:
                    self.assertEqual(
                        [(r["numerator"], r["program"]) for r in board["ranked"]],
                        [(7, None), (6, "first"), (4, "second")],
                    )
                else:
                    self.assertEqual(len(board["ranked"]), 2)
                    self.assertEqual(
                        {
                            (r["numerator"], r["program"])
                            for r in board["unranked"]
                            if r["reason"] == "ambiguous_rate"
                        },
                        {(5, None), (7, None)},
                    )

    def test_a_later_organization_check_can_withdraw_a_retention_match(self):
        red = access.Conditions(
            path="workspace",
            organization_approval="Daybreak Red",
            individual_approved=False,
            retention="standard",
        )
        source = replace(STANDARD, tested=red, program="first")
        retention = replace(
            STANDARD,
            access_rules_url=None,
            tested=replace(red, organization_approval="Daybreak Blue"),
            additional_conditions=("retention",),
            numerator=7,
        )
        personal = replace(
            retention,
            tested=replace(red, retention="zdr_validated"),
            additional_conditions=("individual_approved",),
            numerator=None,
        )
        organization = replace(
            retention,
            tested=replace(red, individual_approved=True),
            additional_conditions=("organization_approval", "retention"),
            numerator=None,
        )
        # Standard retention excludes the personal check. The organization
        # check can then join Red, separating the Blue report from its link.
        # Retrying without that assignment leaves the other two incompatible.
        for rows in permutations((source, retention, personal, organization)):
            (board,) = boards(*rows)
            self.assertEqual(
                [(r["numerator"], r["program"]) for r in board["ranked"]],
                [(7, None), (source.numerator, source.program)],
            )
            self.assertEqual([r["program"] for r in board["unranked"]], [None, None])

    def test_an_organization_check_can_rule_out_the_only_program(self):
        blue = access.Conditions(
            path="workspace",
            organization_approval="Daybreak Blue",
            individual_approved=True,
            retention="zdr_validated",
            named_project=True,
        )
        red = replace(
            blue, organization_approval="Daybreak Red", individual_approved=False
        )
        first = replace(STANDARD, program="shared", tested=red)
        second = replace(first, tested=blue, numerator=4)
        check = replace(
            STANDARD,
            access_rules_url=None,
            tested=replace(blue, retention="standard"),
            numerator=None,
        )
        retention = replace(
            check, additional_conditions=("individual_approved", "retention")
        )
        organization = replace(
            check,
            additional_conditions=("individual_approved", "organization_approval"),
        )
        # The only link matching this report's individual approval is in Red.
        report = replace(
            check, tested=replace(check.tested, individual_approved=False), numerator=7
        )
        # A project check shared by the two organizations cannot preserve
        # an earlier match once the organization itself rules it out.
        for fields in (None, ("named_project",)):
            target = replace(report, additional_conditions=fields)
            for rows in permutations((first, second, retention, organization, target)):
                (board,) = boards(*rows)
                self.assertEqual(
                    [(r["numerator"], r["program"]) for r in board["ranked"]],
                    [(7, None), (6, "shared"), (4, "shared")],
                )
                self.assertEqual(
                    {
                        tuple(r["additional_conditions"]): r["program"]
                        for r in board["unranked"]
                    },
                    {
                        retention.additional_conditions: None,
                        organization.additional_conditions: "shared",
                    },
                )

    def test_newly_confirmed_fields_can_rule_out_another_report_in_turn(self):
        facts = access.Conditions(
            path="workspace",
            individual_approved=True,
            retention="standard",
            organization_approval="Daybreak Blue",
            named_project=True,
        )
        linked = replace(STANDARD, program="first", tested=facts)
        # Each confirmed declaration excludes the next report, so the one
        # after that can match. The last match needs three rounds.
        declarations = (
            ("individual_approved", {}),
            ("retention", {"individual_approved": False}),
            ("organization_approval", {"retention": "zdr_validated"}),
            ("named_project", {"organization_approval": "Daybreak Red"}),
            ("user_tier", {"named_project": False}),
        )
        reports = [
            replace(
                STANDARD,
                tested=replace(facts, **changes),
                additional_conditions=(field,),
                access_rules_url=None,
                numerator=None,
            )
            for field, changes in declarations
        ]
        for order in (reports, reversed(reports)):
            (board,) = boards(linked, *order)
            self.assertEqual(
                {
                    r["additional_conditions"][0]: r["program"]
                    for r in board["unranked"]
                },
                {
                    "individual_approved": "first",
                    "retention": None,
                    "organization_approval": "first",
                    "named_project": None,
                    "user_tier": "first",
                },
            )

    def test_mutually_exclusive_reports_cannot_choose_a_program_by_order(self):
        facts = access.Conditions(
            path="project", individual_approved=True, workspace_approval="Daybreak Blue"
        )
        linked = replace(STANDARD, program="first", tested=facts)
        # Either report matches alone. Neither can join the other at this link.
        workspace = replace(
            STANDARD,
            access_rules_url=None,
            tested=replace(facts, individual_approved=False),
            additional_conditions=("workspace_approval",),
            numerator=7,
        )
        individual = replace(
            workspace,
            tested=replace(facts, workspace_approval="Daybreak Red"),
            additional_conditions=("individual_approved",),
            numerator=8,
        )
        # A third report contributes no checks to the dispute. Once the two
        # incompatible declarations are set aside, it has a unique match.
        copy = replace(
            individual, additional_conditions=None, numerator=linked.numerator
        )
        for extra in ((), (copy,)):
            for rows in permutations((linked, workspace, individual, *extra)):
                (board,) = boards(*rows)
                self.assertEqual(
                    [(r["numerator"], r["program"]) for r in board["ranked"]],
                    [(8, None), (7, None), (6, linked.program)],
                )
                self.assertFalse(board["unranked"])

    def test_a_rejected_report_cannot_decide_between_incompatible_reports(self):
        facts = access.Conditions(
            path="workspace",
            model_access=True,
            retention="standard",
            organization_approval="Daybreak Blue",
            individual_approved=False,
        )
        source = replace(STANDARD, tested=facts, program="first", numerator=3)
        # Each study fits the link alone. Their checks rule each other out.
        organization = replace(
            STANDARD,
            access_rules_url=None,
            tested=replace(facts, individual_approved=True),
            additional_conditions=("organization_approval", "retention"),
            numerator=5,
        )
        personal = replace(
            organization,
            tested=replace(facts, organization_approval="Daybreak Red"),
            additional_conditions=("individual_approved", "retention"),
        )
        # Counting this study would make personal approval apply as widely
        # as retention. It either fits no link or fits two programs.
        rejected = replace(
            personal,
            tested=replace(
                personal.tested, individual_approved=True, retention="zdr_validated"
            ),
            additional_conditions=("individual_approved",),
            numerator=None,
        )
        alternate = replace(source, tested=rejected.tested, numerator=None)
        second = replace(
            alternate, program="second", additional_conditions=("retention",)
        )
        control = replace(STANDARD, settings="Other", numerator=9)
        for count in (source.numerator, 7):
            measurement = replace(personal, numerator=count)
            for rows in permutations((source, organization, measurement, rejected)):
                without = tuple(r for r in rows if r is not rejected)
                for extra in ((), (alternate, second)):
                    (board,) = boards(*rows, *extra, control, higher_is_better=False)
                    (before,) = boards(
                        *without, *extra, control, higher_is_better=False
                    )
                    self.assertEqual(board["ranked"], before["ranked"])
                    self.assertEqual(board["ranked"][-1]["position"], 4)
                    missing = board["unranked"][0]
                    self.assertEqual(
                        (missing["program"], missing["reason"]), (None, "missing_rate")
                    )

    def test_a_missing_rate_cannot_break_a_three_way_program_tie(self):
        facts = access.Conditions(
            path="workspace",
            individual_approved=False,
            named_project=False,
            organization_approval="Daybreak Blue",
            retention="standard",
        )
        source = replace(STANDARD, tested=facts, program="first", numerator=3)
        organization = replace(
            STANDARD,
            access_rules_url=None,
            numerator=5,
            tested=replace(facts, individual_approved=True),
            additional_conditions=("organization_approval", "retention"),
        )
        missing = replace(
            organization,
            numerator=None,
            tested=replace(facts, organization_approval="Daybreak Red"),
            additional_conditions=("individual_approved", "named_project"),
        )
        control = replace(STANDARD, settings="Other", numerator=9)
        for count in (source.numerator, 7):
            approvals = replace(
                organization,
                numerator=count,
                tested=replace(facts, retention="zdr_validated", named_project=True),
                additional_conditions=("individual_approved", "organization_approval"),
            )
            for rows in permutations((source, organization, approvals, missing)):
                (board,) = boards(*rows, control, higher_is_better=False)
                self.assertEqual(board["ranked"][-1]["position"], 4)
                self.assertEqual(
                    [r["program"] for r in board["ranked"] if r["program"]],
                    [source.program],
                )
                (unranked,) = board["unranked"]
                self.assertEqual(
                    (unranked["program"], unranked["reason"]), (None, "missing_rate")
                )

    def test_pairwise_incompatible_studies_keep_their_program_unknown(self):
        facts = access.Conditions(
            path="workspace",
            individual_approved=False,
            named_project=False,
            organization_approval="Daybreak Blue",
            retention="standard",
        )
        source = replace(STANDARD, tested=facts, program="first")
        alternatives = {
            "individual_approved": True,
            "named_project": True,
            "organization_approval": "Daybreak Red",
            "retention": "zdr_validated",
        }
        # Each study agrees with the link on everything it declares.
        # Require each pair to disagree on a field declared by each side.
        studies = []
        for roles in product(("check", "change", "ignore"), repeat=len(alternatives)):
            fields = dict(zip(alternatives, roles))
            checks = {k for k, role in fields.items() if role == "check"}
            changes = {
                k: alternatives[k] for k, role in fields.items() if role == "change"
            }
            if checks and changes:
                study = replace(
                    STANDARD,
                    tested=replace(facts, **changes),
                    additional_conditions=tuple(checks),
                    access_rules_url=None,
                    numerator=None,
                )
                studies.append((checks, set(changes), study))
        for size in (2, 3, 4):
            for group in combinations(studies, size):
                if all(
                    a & y and b & x for (a, x, _), (b, y, _) in combinations(group, 2)
                ):
                    (board,) = boards(source, *(r for _, _, r in group))
                    self.assertEqual(
                        [r["program"] for r in board["unranked"]], [None] * size
                    )

    def test_repeating_a_study_check_cannot_settle_a_mutual_exclusion(self):
        blue = access.Conditions(
            path="workspace",
            organization_approval="Daybreak Blue",
            individual_approved=False,
            retention="standard",
        )
        red = replace(blue, organization_approval="Daybreak Red")
        source = replace(
            STANDARD,
            tested=blue,
            program="first",
            additional_conditions=("organization_approval", "retention"),
            numerator=None,
        )
        linked = replace(source, tested=red, additional_conditions=None, numerator=3)
        # The first report repeats the split established in Blue. The second
        # makes approval apply first and confines the retention check to Blue.
        repeated = replace(
            source,
            tested=replace(red, individual_approved=True),
            access_rules_url=None,
            program=None,
        )
        local = replace(
            repeated,
            tested=replace(red, retention="zdr_validated"),
            additional_conditions=("organization_approval", "individual_approved"),
        )
        for report in (repeated, local):
            (single,) = boards(source, linked, report)
            self.assertEqual(single["unranked"][-1]["program"], linked.program)

        # Together both checks apply in Red. Neither report fits the link.
        control = replace(STANDARD, settings="Other", numerator=9)
        for count, other in product((3, 7), (None, 5)):
            reports = (
                replace(repeated, numerator=count),
                replace(local, numerator=other),
            )
            for rows in permutations((source, linked, *reports)):
                (board,) = boards(*rows, control, higher_is_better=False)
                self.assertEqual(
                    board["ranked"][-1]["position"], 3 if other is None else 4
                )
                self.assertEqual(
                    [r["program"] for r in board["ranked"] if r["program"]],
                    [linked.program],
                )
                self.assertTrue(
                    all(r["reason"] == "missing_rate" for r in board["unranked"])
                )
                restored = Evaluation.from_board(json.loads(json.dumps(board)))
                self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])

    def test_repeating_a_policy_field_cannot_change_a_program_match(self):
        self._check_repeated_retention(("retention",), ("retention",))

    def test_repeating_a_study_field_cannot_change_a_program_match(self):
        self._check_repeated_retention(("model_access",), None)

    def test_a_study_field_still_counts_after_it_separates_its_source(self):
        self._check_repeated_retention(("model_access",), None, inherited=True)

    def _check_repeated_retention(self, policy, added, *, inherited=False):
        facts = access.Conditions(
            path="workspace",
            model_access=True,
            retention="standard",
            individual_approved=False,
            organization_approval="Daybreak Blue",
        )
        retention = ("retention",)
        linked = replace(
            STANDARD,
            tested=facts,
            program="first",
            additional_conditions=retention,
            policy_conditions=policy,
            policy_added_conditions=added,
        )
        # Either declaration fits alone. Together they exclude both reports.
        personal = replace(
            STANDARD,
            access_rules_url=None,
            tested=replace(facts, organization_approval="Daybreak Red"),
            additional_conditions=("individual_approved",),
            numerator=None,
        )
        organization = replace(
            personal,
            tested=replace(facts, individual_approved=True),
            additional_conditions=("organization_approval",),
        )
        control = replace(STANDARD, settings="Other", numerator=1)
        if inherited:
            # Only the study in the other retention group declared the split.
            control = replace(
                linked, tested=replace(facts, retention="zdr_validated"), numerator=1
            )
            linked = replace(linked, additional_conditions=None)
        repeated = replace(
            personal,
            tested=replace(personal.tested, individual_approved=True),
            numerator=linked.numerator,
            additional_conditions=retention,
        )
        for count in (linked.numerator, 7):
            report = replace(repeated, numerator=count)
            for rows in permutations((linked, personal, organization, report)):
                (board,) = boards(*rows, control)
                (bare,) = boards(
                    *(
                        replace(r, additional_conditions=None) if r is report else r
                        for r in rows
                    ),
                    control,
                )
                self.assertEqual(board["ranked"], bare["ranked"])
                self.assertEqual(board["unranked"], bare["unranked"])
                restored = Evaluation.from_board(json.loads(json.dumps(board)))
                self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])
                expected = 2 if count == linked.numerator else 1
                self.assertEqual(board["ranked"][-1]["position"], expected)
                self.assertEqual(
                    [
                        r["program"]
                        for r in board["unranked"]
                        if r["reason"] == "missing_rate"
                    ],
                    [None, None],
                )

        if inherited:
            return

        # The same declaration can rule out a different program whose
        # policy leaves retention optional. Without it the match is ambiguous.
        second = replace(
            STANDARD,
            program="second",
            tested=replace(facts, retention="zdr_validated"),
            numerator=2,
        )
        for report, expected in (
            (repeated, ["first", "second"]),
            (replace(repeated, additional_conditions=None), ["first", None, "second"]),
        ):
            (board,) = boards(linked, second, personal, organization, report)
            self.assertEqual([row["program"] for row in board["ranked"]], expected)

    def test_repeating_only_part_of_a_study_can_change_the_grouping(self):
        facts = access.Conditions(
            path="workspace", retention="standard", individual_approved=False
        )
        first = replace(
            STANDARD,
            tested=facts,
            program="first",
            additional_conditions=("retention", "individual_approved"),
        )
        other = replace(
            first,
            tested=replace(facts, retention="zdr_validated", individual_approved=True),
            additional_conditions=None,
            numerator=2,
        )
        # Each report alone makes its own check apply first. The other
        # check then applies only to the first study's configuration.
        pending = []
        for count, field in enumerate(first.additional_conditions, start=3):
            report = replace(
                STANDARD,
                access_rules_url=None,
                tested=replace(facts, **{field: getattr(other.tested, field)}),
                additional_conditions=(field,),
                numerator=count,
            )
            (board,) = boards(first, other, report)
            self.assertEqual(
                [(r["program"], r["reason"]) for r in board["unranked"]],
                [(first.program, "ambiguous_rate")] * 2,
            )
            pending.append(report)

        # Together the checks apply equally. Neither report matches.
        for rows in permutations((first, other, *pending)):
            (board,) = boards(*rows)
            self.assertEqual(
                {r["numerator"]: r["program"] for r in board["ranked"]},
                {first.numerator: first.program, 2: first.program, 3: None, 4: None},
            )

    def test_programs_remain_distinct_without_matching_policy_evidence(self):
        facts = access.Conditions(path="project", model_access=True)
        bare = replace(STANDARD, tested=facts, access_rules_url=None)
        known = replace(bare, program="first")
        old = replace(bare, access_rules_url=STANDARD.access_rules_url)
        current = replace(known, access_rules_url=STANDARD.access_rules_url)
        untested = replace(bare, tested=None)
        for pair in (
            (bare, known),
            (old, current),
            (untested, current),
            (untested, replace(current, tested=None)),
        ):
            for rows in permutations(pair):
                (board,) = boards(*rows)
                self.assertEqual(
                    {r["program"] for r in board["ranked"]}, {None, "first"}
                )
                self.assertEqual(
                    Evaluation.from_board(json.loads(json.dumps(board))).results, rows
                )

        # A named source without a link can still prevent a unique match.
        competitor = replace(known, program="second")
        for rows in permutations((bare, current, competitor)):
            (board,) = boards(*rows)
            self.assertEqual(
                {r["program"]: r["access_rules_url"] for r in board["ranked"]},
                {None: None, "first": current.access_rules_url, "second": None},
            )

    def test_replay_accepts_older_observations_and_validates_tested_conditions(self):
        (board,) = boards(STANDARD)
        (record,) = board["observations"]
        record.pop("program")
        record.pop("tested")
        record.pop("policy_conditions")
        record.pop("policy_added_conditions")
        record.pop("policy_added_program")
        self.assertEqual(Evaluation.from_board(board).results, (STANDARD,))
        record["policy_conditions"] = ["retention"]
        with self.assertRaises(ValueError):
            Evaluation.from_board(board)
        record.pop("policy_conditions")
        record["tested"] = {"path": "workspace", "request_enabled": "yes"}
        with self.assertRaises(ValueError):
            Evaluation.from_board(board)

    def test_invalid_measurements(self):
        for changes in (
            {"model_version": " "},
            {"program": " "},
            {"program": 1},
            {"policy_added_program": True},
            {"policy_checks_outside_path": True},
            {"policy_checks_outside_path": 1},
            {"program": "first", "policy_added_program": 1},
            {
                "program": "first",
                "policy_added_program": True,
                "access_rules_url": None,
            },
            {"tested": {"path": "workspace"}},
            {"numerator": True},
            {"denominator": 2.5},
            {"numerator": -1},
            {"denominator": -1},
            {"numerator": 11},
            {"rate": "99"},
            {"numerator": None, "rate": False},
            {"numerator": None, "rate": -1},
            {"numerator": None, "rate": "100.01"},
            {"numerator": None, "rate": Fraction(-1, 10)},
            {"numerator": None, "rate": Fraction(201, 2)},
            {"numerator": None, "rate": "1e1"},
            {"numerator": None, "rate": "1/3"},
            {"numerator": None, "rate": " "},
            {"numerator": None, "rate": "NaN"},
            {"numerator": None, "rate": "67%"},
            {"numerator": None, "rate": "67."},
            {"numerator": None, "rate": float("nan")},
            {"numerator": 0, "denominator": 0, "rate": "0"},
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
