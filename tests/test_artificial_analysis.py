"""Collect a synthetic coding agent board in the documented API format, offline."""

import io
import json
import unittest
from fractions import Fraction
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from who_serves_what import CollectionError, artificial_analysis, rankings

API = "https://artificialanalysis.ai/api/v2/language/agents/coding"
TERMINAL = ("terminal-bench-v4", "Terminal-Bench 4.1")
PATCHES = ("frontiercode-v2.0", "FrontierCode-AA 2.0")
QUESTIONS = ("swe-atlas-qna", "SWE-Atlas-QnA-AA")
COMPONENTS = (PATCHES, TERMINAL, QUESTIONS)


def row(uid, agent, release, setup, index, scores, components=COMPONENTS, **changes):
    """Build one fictional leaderboard row with the documented fields."""
    name = f"{release} ({setup})" if setup else release
    return {
        "id": uid,
        "variant_of": None,
        "agent": {"name": agent},
        "agent_creator": None,
        "model_label": name,
        "model": {
            "slug": release.lower().replace(" ", "-"),
            "name": name,
            "release_slug": release.lower().replace(" ", "-"),
            "release_name": release,
            "effort": setup.lower() if setup else None,
            "reasoning_model": True,
        },
        "model_creators": [],
        "provider": "example",
        "is_router": False,
        "publicly_available": True,
        "evaluations_completed": sum(score is not None for score in scores),
        "index_components": len(components),
        "coding_agent_index": index,
        "evaluations": [
            {
                "slug": slug,
                "name": title,
                "score": score,
                "agent_version": "1.4.0",
                "agent_version_release_date": None,
                "safety": None,
                "reward_hacking": None,
            }
            for (slug, title), score in zip(components, scores)
        ],
        **changes,
    }


def board(rows, *, version="2.1", page=1, total=1, **changes):
    return {
        "tier": "pro",
        "coding_agent_index_version": version,
        "pagination": {
            "page": page,
            "page_size": 1 if total > 1 else 200,
            "total_pages": total,
            "has_more": page < total,
        },
        "data": rows,
        **changes,
    }


# Patches, terminal tasks, then codebase questions. Each index is their mean.
FORGE = row("a1", "Forge", "Alpha 1", "Max", 57, (45, 60, 66))
ANVIL = row("b2", "Anvil", "Beta 2", "High", 55.29, (44.59, 66.16, 55.11))


class ArtificialAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.pages = [board([FORGE, ANVIL])]
        self.requests = []
        stub = patch("urllib.request.OpenerDirector.open", side_effect=self.respond)
        self.get = stub.start()
        self.addCleanup(stub.stop)

    def respond(self, request, *, timeout):
        self.assertGreater(timeout, 0)
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url.partition("?")[0], API)
        self.assertEqual(request.get_header("X-api-key"), "test-key")
        self.assertFalse(request.has_header("Authorization"))
        (number,) = parse_qs(urlsplit(request.full_url).query)["page"]
        self.requests.append(int(number))
        page = self.pages[int(number) - 1]
        if isinstance(page, Exception):
            raise page
        text = page if isinstance(page, str) else json.dumps(page)
        response = io.BytesIO(text.encode())
        response.status = 200
        return response

    def collect(self):
        return artificial_analysis.collect(api_key="test-key")

    def test_every_row_yields_the_index_and_its_component_scores(self):
        report = self.collect()
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertNotIn("test-key", json.dumps(report))
        self.assertEqual(report["index_version"], "2.1")
        self.assertEqual(report["review"], [])
        self.assertEqual(report["sources"]["api"], API)
        index, patches, questions, terminal = report["comparisons"]
        self.assertEqual(
            [
                (c["view"], c.get("task") or c["scope"], c["benchmark"], c["version"])
                for c in report["comparisons"]
            ],
            [
                ("index", "coding", "AA Coding Agent Index", "2.1"),
                ("agent", "patches", "FrontierCode-AA", "2.0"),
                (
                    "agent",
                    "codebase-qa",
                    "SWE-Atlas-QnA-AA",
                    "AA Coding Agent Index 2.1",
                ),
                ("agent", "terminal", "Terminal-Bench", "4.1"),
            ],
        )
        self.assertEqual(index["basis"], "derived")
        self.assertEqual(index["unit"], "points")
        self.assertEqual(
            index["credit"],
            "Equal weight for FrontierCode-AA 2.0, SWE-Atlas-QnA-AA, Terminal-Bench 4.1.",
        )
        self.assertEqual(
            {c["basis"] for c in (patches, questions, terminal)}, {"measured"}
        )
        forge, anvil = index["results"]
        self.assertEqual(
            (forge["id"], forge["model_version"], forge["agent"], forge["score"]),
            ("a1", "Alpha 1", "Forge (Max)", "57"),
        )
        # The decimal text survives, so no digit depends on a float conversion.
        self.assertEqual(anvil["score"], "55.29")
        self.assertEqual(
            anvil["evidence"], {"page": 1, "pointer": "/data/1/coding_agent_index"}
        )
        self.assertEqual(
            anvil["inputs"],
            [
                {
                    "benchmark": "FrontierCode-AA 2.0",
                    "score": "44.59",
                    "pointer": "/data/1/evaluations/0/score",
                },
                {
                    "benchmark": "SWE-Atlas-QnA-AA",
                    "score": "55.11",
                    "pointer": "/data/1/evaluations/2/score",
                },
                {
                    "benchmark": "Terminal-Bench 4.1",
                    "score": "66.16",
                    "pointer": "/data/1/evaluations/1/score",
                },
            ],
        )
        self.assertEqual(terminal["results"][1]["details"]["agent_version"], "1.4.0")
        self.assertEqual(
            terminal["results"][1]["evidence"],
            {"page": 1, "pointer": "/data/1/evaluations/1/score"},
        )

        boards = artificial_analysis.evaluations(report)
        ranked = rankings.leaderboard(scope="coding", view="index", evaluations=boards)
        self.assertEqual(
            [(r["position"], r["agent"], r["score"]) for r in ranked["ranked"]],
            [(1, "Forge (Max)", 57), (2, "Anvil (High)", 55.29)],
        )
        terminal_board = rankings.leaderboard(
            "terminal", view="agent", evaluations=boards
        )
        top = terminal_board["ranked"][0]
        self.assertEqual(
            (top["agent"], top["model_version"]), ("Anvil (High)", "Beta 2")
        )
        self.assertEqual(top["score_bounds"], [[1654, 25], [1654, 25]])
        self.assertEqual(Fraction(1654, 25), Fraction("66.16"))

    def test_pages_are_read_in_order_and_must_describe_one_board(self):
        self.pages = [
            board([FORGE], total=2),
            board([ANVIL], page=2, total=2),
        ]
        report = self.collect()
        self.assertEqual(self.requests, [1, 2])
        index = report["comparisons"][0]
        self.assertEqual([r["id"] for r in index["results"]], ["a1", "b2"])
        # Pages count from 1, as in the request that reads them.
        self.assertEqual(
            index["results"][1]["evidence"],
            {"page": 2, "pointer": "/data/0/coding_agent_index"},
        )
        for second in [
            board([ANVIL], page=2, total=2, coding_agent_index_version="2.2"),
            board([ANVIL], page=2, total=2, tier="commercial"),
            board([ANVIL], page=1, total=2),
            board([ANVIL], page=2, total=3)
            | {"pagination": {"page": 2, "total_pages": 3, "has_more": False}},
            board([], page=2, total=2),
            board([FORGE], page=2, total=2),
            URLError("unavailable"),
        ]:
            with self.subTest(second=second), self.assertRaises(CollectionError):
                self.pages[1] = second
                self.collect()

    def test_an_incomplete_response_cannot_pass_as_a_smaller_board(self):
        first = board([FORGE], total=2)
        second = board([ANVIL], page=2, total=2)
        same_id = (PATCHES, (PATCHES[0], TERMINAL[1]), QUESTIONS)
        same_family = (PATCHES, ("frontiercode-v1", "FrontierCode-AA 1.0"), QUESTIONS)
        for pages in [
            [board([FORGE], total=3), second],
            [first, {**second, "pagination": {**second["pagination"], "page_size": 2}}],
            [{**first, "pagination": {**first["pagination"], "page_size": 2}}, second],
            [first, board([ANVIL, {**ANVIL, "id": "more"}], page=2, total=2)],
            [board([{**FORGE, "index_components": 4}])],
            [board([{**FORGE, "index_components": 0}])],
            [board([{**FORGE, "evaluations_completed": 2}])],
            [board([{**FORGE, "evaluations_completed": "3"}])],
            [board([{**FORGE, "evaluations": FORGE["evaluations"][:2]}])],
            [board([row("a1", "Forge", "Alpha", "", 55, (50, 60), COMPONENTS[:2])])],
            [board([row("a1", "Forge", "Alpha", "", 55, (50, 60, 55), same_id)])],
            [board([row("a1", "Forge", "Alpha", "", 55, (50, 60, 55), same_family)])],
            [board([row("a1", "Forge", "Alpha", "", None, (None, None, None))])],
            [
                json.dumps(board([FORGE])).replace(
                    '"score": 45', '"score": 42, "score": 45'
                )
            ],
        ]:
            with self.subTest(pages=pages), self.assertRaises(CollectionError):
                self.pages = pages
                self.collect()

    def test_every_row_of_an_index_must_name_the_same_components(self):
        extra = ("design-v1", "DesignCheck 1.0")
        for components in [
            (PATCHES, (TERMINAL[0], "Terminal-Bench 4.2"), QUESTIONS),
            (PATCHES, ("other-grader", TERMINAL[1]), QUESTIONS),
            ((TERMINAL[0], PATCHES[1]), (PATCHES[0], TERMINAL[1]), QUESTIONS),
            (*COMPONENTS, extra),
        ]:
            # Even a pending score on the last page belongs to this index.
            scores = (60, None, 60, 60)[: len(components)]
            pending = row("c3", "Lathe", "Gamma 3", "", None, scores, components)
            self.pages = [board([FORGE], total=2), board([pending], page=2, total=2)]
            with (
                self.subTest(components=components),
                self.assertRaises(CollectionError),
            ):
                self.collect()

    def test_unidentified_rows_cannot_hide_a_board_without_usable_measurements(self):
        pending = row("c3", "Lathe", "Gamma 3", "", None, (None, None, None))
        unnamed = {**FORGE, "model": None, "model_label": None}
        scaled = row("d4", "Plane", "Delta 4", "", 0.57, (0.45, 0.60, 0.66))
        for rows in [
            [{**pending, "model": None, "model_label": None}],
            [unnamed, pending],
            [unnamed, scaled],
        ]:
            with self.subTest(rows=rows), self.assertRaises(CollectionError):
                self.pages = [board(rows)]
                self.collect()

    def test_a_changed_format_never_returns_a_partial_board(self):
        def changed(**changes):
            return board([FORGE, {**ANVIL, **changes}])

        def evaluation(**changes):
            first, *rest = ANVIL["evaluations"]
            return changed(evaluations=[{**first, **changes}, *rest])

        missing = {k: v for k, v in ANVIL.items() if k != "coding_agent_index"}
        for page in [
            changed(coding_agent_index="55.29"),
            changed(coding_agent_index=100.5),
            changed(coding_agent_index=-1),
            changed(coding_agent_index=True),
            changed(id=""),
            changed(id="a1"),
            changed(agent={"name": None}),
            changed(evaluations=None),
            changed(evaluations=[ANVIL["evaluations"][0]] * 2),
            changed(publicly_available="yes"),
            evaluation(score="44.59"),
            evaluation(name=""),
            board([FORGE, missing]),
            board([row("a1", "Forge", "Alpha 1", "Max", 0.57, (0.45, 0.6, 0.66))]),
            board([FORGE, ANVIL], tier="free"),
            board([FORGE, ANVIL], coding_agent_index_version=2.1),
            board([FORGE, ANVIL]) | {"pagination": None},
            {"error": "Rate limit exceeded"},
            json.dumps(board([FORGE])).replace("57", "NaN"),
            json.dumps(board([FORGE])).replace("57", "5.7e1"),
            # Neither a number too long to convert nor a document nested too
            # deeply to parse may end the collection with another error.
            json.dumps(board([FORGE])).replace("57", "0." + "5" * 5000),
            json.dumps(board([FORGE])).replace("57", "5" * 5000),
            "[" * 100000 + "]" * 100000,
            "<html>Sign in</html>",
        ]:
            with self.subTest(page=page), self.assertRaises(CollectionError):
                self.pages = [page]
                self.collect()

    def test_missing_scores_stay_unranked(self):
        pending = row("c3", "Lathe", "Gamma 3", "", None, (None, 61.5, None))
        self.pages = [board([FORGE, pending])]
        report = self.collect()
        self.assertEqual(report["review"], [])
        index, _, _, terminal = report["comparisons"]
        self.assertEqual(index["results"][1]["agent"], "Lathe")
        self.assertIsNone(index["results"][1]["score"])
        boards = artificial_analysis.evaluations(report)
        ranked = rankings.leaderboard(scope="coding", view="index", evaluations=boards)
        self.assertEqual([r["agent"] for r in ranked["ranked"]], ["Forge (Max)"])
        self.assertEqual(
            [(r["agent"], r["reason"]) for r in ranked["unranked"]],
            [("Lathe", "missing_score")],
        )
        self.assertEqual(terminal["results"][1]["score"], "61.5")

    def test_unsettled_rows_go_to_review(self):
        scaled = row("d4", "Plane", "Delta 4", "Low", 0.57, (45, 60, 66))
        partial = row("e5", "Rasp", "Epsilon 5", "", 60, (60, None, 60))
        router = {**row("g7", "Switch", "Unused", "", 57, (45, 60, 66)), "model": None}
        unlabelled = {**router, "id": "h8", "model_label": None}
        twin = {**FORGE, "id": "i9"}
        self.pages = [board([FORGE, scaled, partial, router, unlabelled, twin])]
        report = self.collect()
        self.assertEqual(
            report["review"],
            [
                {
                    "reason": "derived_mismatch",
                    "row": "d4",
                    "index": "0.57",
                    "components": {
                        "FrontierCode-AA 2.0": "45",
                        "Terminal-Bench 4.1": "60",
                        "SWE-Atlas-QnA-AA": "66",
                    },
                },
                {
                    "reason": "derived_mismatch",
                    "row": "e5",
                    "index": "60",
                    "components": {
                        "FrontierCode-AA 2.0": "60",
                        "Terminal-Bench 4.1": None,
                        "SWE-Atlas-QnA-AA": "60",
                    },
                },
                {"reason": "unidentified_model", "row": "h8"},
                {
                    "reason": "ambiguous_labels",
                    "model_version": "Alpha 1",
                    "agent": "Forge (Max)",
                    "rows": ["a1", "i9"],
                },
            ],
        )
        index = report["comparisons"][0]
        ids = [r["id"] for r in index["results"]]
        self.assertEqual(ids, ["a1", "d4", "e5", "g7", "i9"])
        routed = index["results"][3]
        self.assertEqual(
            (routed["model_version"], routed["agent"]), ("Unused", "Switch")
        )

    def test_an_unassigned_benchmark_counts_toward_the_index_and_goes_to_review(self):
        extra = ("design-v1", "DesignCheck 1.0")
        wider = row(
            "f6", "Chisel", "Zeta 6", "", 50, (40, 50, 60, 50), (*COMPONENTS, extra)
        )
        self.pages = [board([wider])]
        report = self.collect()
        (item,) = report["review"]
        self.assertEqual(
            item,
            {
                "reason": "unassigned_benchmark",
                "benchmark": "DesignCheck 1.0",
                "slug": "design-v1",
            },
        )
        index = report["comparisons"][0]
        self.assertEqual(len(index["results"][0]["inputs"]), 4)
        self.assertIn("DesignCheck 1.0", index["credit"])
        self.assertEqual(
            [c["benchmark"] for c in report["comparisons"]],
            [
                "AA Coding Agent Index",
                "FrontierCode-AA",
                "SWE-Atlas-QnA-AA",
                "Terminal-Bench",
            ],
        )

    def test_an_index_may_differ_from_its_components_only_by_rounding(self):
        # The mean is 55.28667. Each score is rounded to two places.
        for index, reasons in [
            (55.28, []),
            (55.29, []),
            (55.27, ["derived_mismatch"]),
            (55.31, ["derived_mismatch"]),
        ]:
            with self.subTest(index=index):
                self.pages = [board([{**ANVIL, "coding_agent_index": index}])]
                found = [item["reason"] for item in self.collect()["review"]]
                self.assertEqual(found, reasons)

    def test_a_model_name_that_departs_from_its_release_is_kept_whole(self):
        odd = row("j1", "Forge", "Alpha 1", "", 57, (45, 60, 66))
        odd["model"]["name"] = "Alpha One Max"
        self.pages = [board([odd])]
        (result,) = self.collect()["comparisons"][0]["results"]
        self.assertEqual(result["model_version"], "Alpha 1")
        self.assertEqual(result["agent"], "Forge (Alpha One Max)")

    def test_a_failed_request_never_exposes_the_key_or_a_partial_result(self):
        self.pages = [URLError("test-key in a transport message")]
        with self.assertRaises(CollectionError) as failure:
            self.collect()
        self.assertEqual(str(failure.exception), f"Could not read {API}")
        self.assertIsNone(failure.exception.__cause__)
        for key in [None, "", "two words", "line\nbreak", 7]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                artificial_analysis.collect(api_key=key)
        self.assertEqual(self.requests, [1])


if __name__ == "__main__":
    unittest.main()
