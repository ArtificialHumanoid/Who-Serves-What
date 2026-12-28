"""Collect synthetic model and coding agent boards in AA's API format, offline."""

import io
import json
import unittest
from fractions import Fraction
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from who_serves_what import CollectionError, artificial_analysis, rankings

API = "https://artificialanalysis.ai/api/v2/language/agents/coding"
MODELS = "https://artificialanalysis.ai/api/v2/language/models/free"
INDEX = "artificial_analysis_intelligence_index"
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


def model(slug, name, creator, score, **changes):
    return {
        "id": "id-" + slug,
        "slug": slug,
        "name": name,
        "model_creator": {"id": "creator-" + creator, "name": creator},
        "release_date": None,
        "evaluations": {INDEX: score, "artificial_analysis_coding_index": 79},
        **changes,
    }


def models(rows, *, version=5.1, page=1, total=1, tier="free"):
    response = board(rows, page=page, total=total, tier=tier)
    del response["coding_agent_index_version"]
    return {**response, "intelligence_index_version": version}


FLASH = model("deepseek-v4-1-flash", "DeepSeek V4.1 Flash 1214 (Max)", "DeepSeek", 48)
SMALL = model("inkling-2-small", "Inkling 2 Small", "Thinking Machines", 41)


class Requests(unittest.TestCase):
    def setUp(self):
        self.pages = []
        self.requests = []
        stub = patch("urllib.request.OpenerDirector.open", side_effect=self.respond)
        self.get = stub.start()
        self.addCleanup(stub.stop)

    def respond(self, request, *, timeout):
        self.assertGreater(timeout, 0)
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url.partition("?")[0], self.api)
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


class ModelIndexTests(Requests):
    api = MODELS

    def collect(self, *pages):
        self.pages = pages
        return artificial_analysis.collect_models(api_key="test-key")

    def test_every_page_contributes_models_without_a_fixed_participant_list(self):
        rows = [model(f"m-{n}", f"Release {n}", "Lab", n) for n in range(6)]
        rows.append(model("new", "New (High)", "Lab", None))
        self.pages = [
            models([r], page=i, total=len(rows)) for i, r in enumerate(rows, 1)
        ]
        self.pages[4] = json.dumps(self.pages[4]).replace(
            f'"{INDEX}": 4', f'"{INDEX}": 4.00000000000000001'
        )
        report = self.collect(*self.pages)
        self.assertEqual(self.requests, list(range(1, 8)))
        self.assertEqual(report["tier"], "free")
        self.assertEqual(report["index_version"], "5.1")
        self.assertEqual(report["sources"]["api"], MODELS)
        self.assertNotIn("test-key", json.dumps(report))
        (comparison,) = report["comparisons"]
        self.assertEqual(comparison["benchmark"], "AA Intelligence Index")
        result = comparison["results"][4]
        self.assertEqual(result["score"], "4.00000000000000001")
        self.assertEqual(
            result["evidence"],
            {"page": 5, "pointer": f"/data/0/evaluations/{INDEX}"},
        )
        (data,) = artificial_analysis.evaluations(json.loads(json.dumps(report)))
        self.assertEqual(data.results[4].score, Fraction("4.00000000000000001"))
        ranked = rankings.leaderboard(view="index", scope="general", evaluations=[data])
        self.assertEqual(
            [r["model_version"] for r in ranked["ranked"]],
            [r["name"] for r in reversed(rows[:-1])],
        )
        self.assertEqual(ranked["unranked"][0]["reason"], "missing_score")

    def test_a_null_creator_keeps_the_score_without_assigning_a_host(self):
        report = self.collect(models([dict(FLASH, model_creator=None), SMALL]))
        (index,) = report["comparisons"]
        flash, small = index["results"]
        self.assertIsNone(flash["details"]["creator_id"])
        self.assertIsNone(flash["details"]["creator_name"])
        self.assertEqual(flash["base_ids"], [])
        self.assertTrue(small["base_ids"])
        board = rankings.leaderboard(
            view="index",
            scope="general",
            evaluations=artificial_analysis.evaluations(report),
        )
        self.assertEqual(
            [r["model_version"] for r in board["ranked"]],
            [FLASH["name"], SMALL["name"]],
        )

    def test_only_reviewed_releases_and_settings_identify_host_bases(self):
        earlier = model(
            "deepseek-v4-1-flash-1017", "DeepSeek V4.1 Flash 1017 (Max)", "DeepSeek", 55
        )
        other = model(
            "deepseek-v4-1-flash-1214-high",
            "DeepSeek V4.1 Flash 1214 (High)",
            "DeepSeek",
            89,
        )
        glm = model("glm-5-3-flash", "GLM-5.3-Flash (Max)", "Z.ai", 32)
        qwen = model("qwen3-8-27b", "Qwen3.8 27B (Xhigh)", "Alibaba", 36)
        report = self.collect(models([FLASH, SMALL, earlier, other, glm, qwen]))
        fw = "accounts/fireworks/models/"
        offers = [
            ("Fireworks", fw + suffix)
            for suffix in (
                "deepseek-v4p1-flash-1214",
                "glm-5p3-flash",
                "inkling-2-small",
                "qwen3p8-27b",
            )
        ] + [("CoreWeave", "Qwen/Qwen3.8-27B")]
        host = {
            "offerings": [
                {"host": h, "base_id": b, "deployment": "serverless"} for h, b in offers
            ]
        }
        board = rankings.leaderboard(
            scope="general",
            view="index",
            reports=[host],
            deployment="serverless",
            evaluations=artificial_analysis.evaluations(report),
        )
        self.assertEqual(
            [r["model_version"] for r in board["ranked"]],
            [r["name"] for r in (FLASH, SMALL, qwen, glm)],
        )
        self.assertEqual(len(board["ranked"][2]["hosts"]), 2)
        self.assertEqual(board["unranked"], [])
        # AA changed the creator's spelling while keeping both IDs.
        old = {**glm, "model_creator": {**glm["model_creator"], "name": "Z AI"}}
        (historic,) = artificial_analysis.evaluations(self.collect(models([old])))
        self.assertEqual(
            historic.results[0].base_ids, (("Fireworks", fw + "glm-5p3-flash"),)
        )
        for change in (
            {"slug": "different"},
            {"name": earlier["name"]},
            {"model_creator": SMALL["model_creator"]},
        ):
            with self.subTest(change=change):
                changed = self.collect(models([{**FLASH, **change}]))
                (data,) = artificial_analysis.evaluations(changed)
                self.assertFalse(data.results[0].base_ids)

    def test_reviewed_base_ids_do_not_follow_similarly_named_models(self):
        rows = [
            model("kimi-k3", "Kimi K3 (Max)", "Kimi", 27),
            model("kimi-k3-1-pro", "Kimi K3.1 Pro (Max)", "Kimi", 68),
            model("muse-glimmer", "Muse Glimmer (High)", "Meta", 36),
            model("muse-glimmer-1-5", "Muse Glimmer 1.5 (Xhigh)", "Meta", 55),
            model("qwen3-6-35b-a3b", "Qwen3.6 35B A3B (Reasoning)", "Alibaba", None),
            model("gemma-4-26b-a4b", "Gemma 4 26B A4B (Reasoning)", "Google", 41),
            model("llama-3-1-instruct-8b", "Llama 3.1 Instruct 8B", "Meta", 15),
            model("nemotron-3-5-lightning", "Nemotron 3.5 Lightning", "NVIDIA", 30),
            model(
                "deepseek-v4-1-flash-1017",
                "DeepSeek V4.1 Flash 1017 (Max)",
                "DeepSeek",
                37,
            ),
        ]
        (evaluation,) = artificial_analysis.evaluations(self.collect(models(rows)))
        self.assertEqual(
            [r.base_ids for r in evaluation.results],
            [
                (("Fireworks", "accounts/fireworks/models/kimi-k3"),),
                (),
                (("Fireworks", "accounts/fireworks/models/muse-glimmer-30b"),),
                (),
                (("CoreWeave", "Qwen/Qwen3.6-35B-A3B"),),
                (("CoreWeave", "google/gemma-4-26B-A4B-it"),),
                (("CoreWeave", "meta-llama/Llama-3.1-8B-Instruct"),),
                (("CoreWeave", "nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B"),),
                (("Fireworks", "accounts/fireworks/models/deepseek-v4p1-flash-1017"),),
            ],
        )

    def test_numbers_versions_tiers_and_identity_are_checked(self):
        for tier in ("free", "pro", "commercial"):
            report = self.collect(models([FLASH], version=5, tier=tier))
            self.assertEqual(report["index_version"], "5.0")
            self.assertEqual(report["tier"], tier)
        first = models([FLASH], total=2)
        last = models([SMALL], total=2, page=2)
        for pages in (
            [first, {**last, "intelligence_index_version": 5.2}],
            [first, {**last, "tier": "pro"}],
            [first, {**last, "data": [FLASH]}],
            [first, URLError("failed")],
            [models([FLASH], tier="trial")],
            [models([FLASH], version="5.1.1")],
            [models([FLASH], version=True)],
            [models([FLASH], version=0)],
            [board([FORGE])],
            [models([FLASH, dict(SMALL, slug=FLASH["slug"])])],
            [models([FLASH, dict(SMALL, name=FLASH["name"])])],
            [models([{k: v for k, v in FLASH.items() if k != "model_creator"}])],
            [models([dict(FLASH, model_creator={})])],
            [models([dict(FLASH, release_date="2026-02-31")])],
            [models([dict(FLASH, evaluations={})])],
            [models([dict(FLASH, evaluations={INDEX: None})])],
            *(
                [models([dict(FLASH, evaluations={INDEX: s})])]
                for s in ("43", True, -1, 101)
            ),
        ):
            with self.subTest(pages=pages), self.assertRaises(CollectionError):
                self.collect(*pages)


class ArtificialAnalysisTests(Requests):
    api = API

    def setUp(self):
        super().setUp()
        self.pages = [board([FORGE, ANVIL])]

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
