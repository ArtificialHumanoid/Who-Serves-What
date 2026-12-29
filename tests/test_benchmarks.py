"""Monitor a caller's PII masking comparisons without contacting a service."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from tempfile import TemporaryDirectory
from unittest.mock import patch

from who_serves_what import CollectionError, benchmarks, rankings, refresh, watch

TASK = "Mask personally identifiable information"
SUITE = "PII Masking Benchmark"
URL = "https://example.org/masking/results"
FEED = "https://example.org/benchmarks"
NOW = "2026-12-22T00:00:00Z"
LATER = "2026-12-25T00:00:00Z"
METRICS = {
    "f2": benchmarks.Metric("proportion", True, display_places=3),
    "fpr": benchmarks.Metric("proportion", False, rounded=True),
}
ROWS = [
    {"revision": "Alpha@1", "f2": "0.9210", "fpr": "0.042"},
    {"revision": "Beta@7", "f2": "0.83", "fpr": "0.010"},
]


def collect():
    page = benchmarks.read(URL)
    yield benchmarks.Table(
        url=URL,
        task="pii",
        benchmark="piimb",
        version=page["version"],
        test=page["test"],
        credit=page["method"],
        settings="Sentence masking",
        rows="/results",
        model="revision",
        metrics=METRICS,
    )


def discover():
    for row in benchmarks.read(FEED):
        yield benchmarks.Candidate(**row)


def catalog(**kwargs):
    options = {
        "tasks": {TASK: {SUITE: ["0.3"]}},
        "task_aliases": {"pii": TASK},
        "benchmark_aliases": {"piimb": SUITE},
        "collectors": {"mask": collect},
        "feeds": {"directory": discover},
    }
    return benchmarks.Catalog(**(options | kwargs))


def page(rows=ROWS, **overrides):
    data = {
        "version": "0.3",
        "test": "ai4privacy-en",
        "method": "Characters",
        "results": rows,
    }
    return {"url": URL, "text": json.dumps(data | overrides), "retrieved_at": NOW}


def run(accepted=None, first=None, again=None, **kwargs):
    first = first or page()
    return refresh.run(
        accepted,
        catalog=kwargs.pop("catalog", catalog()),
        now=kwargs.pop("now", NOW),
        replay=[first, again or first],
        **kwargs,
    )


def board(snapshot, metric, **kwargs):
    return rankings.leaderboard(
        "pii",
        "piimb",
        "0.3",
        metric=metric,
        catalog=catalog(),
        evaluations=refresh.evaluations(snapshot),
        **kwargs,
    )


class MonitorTests(unittest.TestCase):
    def test_separate_model_and_test_files_preserve_both_citations(self):
        # Synthetic counterparts of model_meta.json and scores.test in each result file.
        def per_model():
            for directory in ("A", "B"):
                folder = f"{URL}/{directory}"
                metadata = folder + "/model_meta.json"
                test = folder + "/ai4privacy-en.json"
                model = benchmarks.read(metadata)
                result = benchmarks.read(test)
                yield benchmarks.Table(
                    url=test,
                    source_url=URL,
                    task="pii",
                    benchmark="piimb",
                    version=result["piimb_version"],
                    test=result["task_name"],
                    settings=f"{model['dtype']} on {result['dataset_revision']}",
                    credit="Character masking",
                    metrics=METRICS,
                    rows="/scores/test",
                    model=benchmarks.Model(url=metadata),
                )

        responses = []
        for folder, row in zip(("A", "B"), ROWS, strict=True):
            name, revision = row["revision"].split("@")
            documents = {
                "model_meta.json": {
                    "name": name,
                    "revision": revision,
                    "dtype": "bfloat16",
                },
                "ai4privacy-en.json": {
                    "task_name": "ai4privacy-en",
                    "dataset_revision": "d1",
                    "piimb_version": "0.3",
                    "scores": {
                        "test": [
                            {
                                "hf_subset": "sentences",
                                "f2": row["f2"],
                                "fpr": row["fpr"],
                            }
                        ]
                    },
                },
            }
            responses += [
                {"url": f"{URL}/{folder}/{file}", "text": json.dumps(data)}
                for file, data in documents.items()
            ]
        project = catalog(collectors={"mask": per_model})
        result = refresh.run(catalog=project, replay=responses * 2, now=NOW)
        for metric, expected in (("f2", "Alpha@1"), ("fpr", "Beta@7")):
            selected = board(result["snapshot"], metric)
            self.assertEqual(selected["source_url"], URL)
            top = selected["ranked"][0]
            self.assertEqual(top["model_version"], expected)
            (citation,) = top["evidence"]
            self.assertTrue(citation["url"].endswith("ai4privacy-en.json"))
            self.assertEqual(
                citation["location"]["pointer"], "/scores/test/0/" + metric
            )
            name, revision = citation["identity"]
            self.assertTrue(name["url"].endswith("model_meta.json"))
            self.assertEqual(name["sha256"], revision["sha256"])
            self.assertEqual(f"{name['quote']}@{revision['quote']}", expected)
        # A missing metadata file cannot withdraw the associated model.
        snapshot = result["snapshot"]
        partial = refresh.run(
            snapshot, catalog=project, replay=responses[1:], now=LATER
        )
        self.assertEqual(partial["snapshot"]["data"], snapshot["data"])
        self.assertEqual(partial["report"]["sources"]["mask"]["status"], "failed")

    def test_metrics_share_each_revision_but_keep_their_own_precision_and_evidence(
        self,
    ):
        result = run()
        snapshot = result["snapshot"]
        rows = snapshot["data"]["mask"]["records"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["value"]["scores"], {"f2": "0.9210", "fpr": "0.042"})
        higher, lower = (board(snapshot, name) for name in METRICS)
        self.assertEqual(higher["ranked"][0]["model_version"], "Alpha@1")
        self.assertEqual(lower["ranked"][0]["model_version"], "Beta@7")
        self.assertTrue(higher["higher_is_better"])
        self.assertFalse(lower["higher_is_better"])
        for ranking in (higher, lower):
            self.assertEqual(ranking["unit"], "proportion")
            self.assertEqual(ranking["task"], TASK)
            self.assertEqual(ranking["benchmark"], SUITE)
            self.assertEqual(ranking["test"], "ai4privacy-en")
            for row in ranking["ranked"]:
                (citation,) = row["evidence"]
                self.assertEqual(citation["url"], URL)
                self.assertTrue(
                    citation["location"]["pointer"].endswith("/" + ranking["metric"])
                )
                self.assertIn(citation["sha256"], result["bodies"])
        self.assertEqual(higher["display_places"], 3)
        self.assertEqual(lower["ranked"][0]["reported_scores"], ["0.010"])
        self.assertEqual(lower["ranked"][0]["score_bounds"], [[19, 2000], [21, 2000]])
        self.assertEqual(higher["ranked"][0]["score_bounds"], [[921, 1000]] * 2)
        evaluations = refresh.evaluations(snapshot)
        with self.assertRaisesRegex(ValueError, "metric"):
            rankings.leaderboard(evaluations=evaluations)
        self.assertEqual(
            rankings.catalog(evaluations=evaluations), {TASK: {SUITE: ["0.3"]}}
        )
        self.assertEqual(len(rankings.leaderboards(evaluations=evaluations)), 2)
        self.assertEqual(refresh.publication(snapshot)["data"], {})
        json.dumps(result, allow_nan=False)
        json.dumps([higher, lower], allow_nan=False)

    def test_replay_reorder_correction_and_review(self):
        original = run()["snapshot"]
        reordered = run(original, page(ROWS[::-1]))
        self.assertFalse(reordered["report"]["changed"])
        self.assertFalse(reordered["report"]["notifications"])
        self.assertFalse(reordered["report"]["alerts"])
        changed = [dict(ROWS[0], f2="0.7450"), ROWS[1]]
        result = run(original, page(changed), page(changed[::-1]), now=LATER)
        self.assertEqual(
            [n["reason"] for n in result["report"]["notifications"]], ["corrected"]
        )
        corrected = result["snapshot"]
        self.assertEqual(board(corrected, "f2")["ranked"][0]["model_version"], "Beta@7")
        row = corrected["data"]["mask"]["records"][0]
        self.assertEqual(row["history"][0]["value"]["scores"]["f2"], "0.9210")
        self.assertNotEqual(
            row["evidence"][0]["sha256"], row["history"][0]["evidence"][0]["sha256"]
        )
        self.assertEqual(original["data"]["mask"]["records"][0]["history"], [])
        with TemporaryDirectory() as directory:
            refresh.save(result, directory)
            self.assertEqual(refresh.load(directory), corrected)
            replayed = refresh.run(
                original,
                now=LATER,
                catalog=catalog(),
                replay=refresh.captured(directory),
            )
            self.assertEqual(replayed, result)
        method = page(changed, method="Exact spans")
        held = run(corrected, method, now=LATER)
        self.assertEqual(held["snapshot"]["data"], corrected["data"])
        (review,) = held["report"]["review"]
        self.assertEqual(review["reason"], "method_changed")
        self.assertEqual(len(held["report"]["notifications"]), 1)
        self.assertEqual(board(held["snapshot"], "f2")["credit"], "Characters")
        repeat = run(held["snapshot"], method, now=LATER)
        self.assertFalse(repeat["report"]["notifications"])
        approved = run(held["snapshot"], method, now=LATER, approved=review["id"])
        self.assertEqual(board(approved["snapshot"], "f2")["credit"], "Exact spans")
        self.assertFalse(approved["report"]["review"])
        record = approved["snapshot"]["data"]["mask"]["records"][0]
        self.assertEqual(record["history"][-1]["method"]["credit"], "Characters")
        self.assertEqual(record["history"][-1]["evidence"], row["evidence"])
        self.assertNotEqual(record["evidence"], row["evidence"])

    def test_method_hold_survives_failure_and_approval_tracks_the_proposal(self):
        initial = run()["snapshot"]
        method = page(method="Spans")
        held = run(initial, method)
        (review,) = held["report"]["review"]
        failed = run(held["snapshot"], {"url": URL, "error": "offline"})
        self.assertEqual(
            [n["reason"] for n in failed["report"]["notifications"]], ["failed"]
        )
        repeat = run(failed["snapshot"], method)
        self.assertFalse(repeat["report"]["notifications"])
        changed = page([dict(ROWS[0], f2="0.01"), ROWS[1]], method="Spans")
        rejected = run(held["snapshot"], changed, approved=review["id"])
        self.assertEqual(rejected["report"]["unmatched"], [review["id"]])
        self.assertEqual(rejected["snapshot"]["data"], initial["data"])
        mismatch = run(held["snapshot"], method, page(), approved=review["id"])
        self.assertEqual(mismatch["report"]["sources"]["mask"]["status"], "failed")
        self.assertEqual(mismatch["snapshot"]["data"], initial["data"])
        approved = run(
            held["snapshot"],
            page(ROWS[::-1], method="Spans"),
            approved=review["id"],
            now=LATER,
        )
        board_after = board(approved["snapshot"], "f2")
        self.assertEqual(board_after["source_date"], LATER[:10])
        self.assertFalse(approved["report"]["notifications"])
        self.assertIn("mask", refresh.summary(held["report"]))

    def test_tests_and_metrics_never_pool_and_aliases_work_in_both_directions(self):
        def tests():
            (table,) = collect()
            yield table
            yield replace(table, test="translation", rows="/translated")

        project = catalog(collectors={"mask": tests})
        other = [dict(ROWS[0], f2="0.4"), ROWS[1]]
        result = run(first=page(translated=other), catalog=project)
        snapshot = result["snapshot"]
        evaluations = refresh.evaluations(snapshot)
        self.assertEqual(len(evaluations), 4)
        self.assertEqual(
            rankings.catalog(evaluations=evaluations, catalog=project)["pii"],
            {SUITE: ["0.3"]},
        )
        with self.assertRaisesRegex(ValueError, "test"):
            board(snapshot, "f2")
        selected = board(snapshot, "f2", test="translation")
        self.assertEqual(selected["ranked"][0]["model_version"], "Beta@7")
        self.assertEqual(
            selected["ranked"][0]["score_bounds"],
            [list(Fraction("0.83").as_integer_ratio())] * 2,
        )
        evaluations[0].results[0].evidence.clear()
        self.assertTrue(
            board(snapshot, "f2", test="ai4privacy-en")["ranked"][0]["evidence"][0]
        )
        alias = replace(evaluations[-1], benchmark="piimb", task="pii")
        self.assertEqual(
            rankings.catalog(TASK, SUITE, evaluations=[alias], catalog=project),
            project.tasks,
        )

    def test_a_broken_collector_does_not_stop_another_or_publish_its_error(self):
        def broken():
            raise RuntimeError("local diagnostic")

        project = catalog(collectors={"broken": broken, "mask": collect})
        result = run(catalog=project)
        self.assertEqual(set(result["snapshot"]["data"]), {"mask"})
        self.assertEqual(result["report"]["sources"]["broken"]["status"], "failed")
        self.assertNotIn("local diagnostic", json.dumps(result))
        self.assertFalse(refresh.publication(result["snapshot"])["health"])
        sources = refresh.inventory(result["snapshot"], catalog=project)
        (entry,) = (s for s in sources if s["source"] == "mask")
        self.assertEqual(len(entry["covers"]["comparisons"]), 2)
        self.assertNotIn("mask", [s["source"] for s in refresh.inventory()])
        stale = refresh.run(result["snapshot"], sources=(), catalog=project, now=LATER)
        self.assertEqual(
            [n["source"] for n in stale["report"]["notifications"]], ["mask"]
        )

    def test_only_captured_complete_unambiguous_tables_can_supply_scores(self):
        original = run()["snapshot"]
        for document in (
            page(version="1"),
            page([*ROWS, ROWS[0]]),
            page([dict(ROWS[0], f2="1/2")]),
            page([dict(ROWS[0], f2=True)]),
            dict(page(), text=page()["text"].replace('"0.9210"', '"0.9210", "f2": 0')),
        ):
            with self.subTest(document=document):
                result = run(original, document)
                self.assertEqual(
                    result["report"]["sources"]["mask"]["status"], "failed"
                )
                self.assertEqual(result["snapshot"]["data"], original["data"])
        with patch("who_serves_what._sources._fetch") as network:
            unconfirmed = refresh.run(catalog=catalog(), replay=[page()], now=NOW)
            self.assertEqual(unconfirmed["snapshot"]["data"], {})
            network.assert_not_called()

        def conflicting():
            (table,) = collect()
            yield table
            yield replace(table, settings="Another method")

        self.assertFalse(
            run(catalog=catalog(collectors={"mask": conflicting}))["snapshot"]["data"]
        )

    def test_review_after_opt_in_to_a_new_edition_keeps_the_old_board(self):
        initial = run()["snapshot"]
        project = catalog(tasks={TASK: {SUITE: ("0.3", "0.4")}})
        newer = page(version="0.4")
        held = run(initial, newer, catalog=project)
        review = held["report"]["review"]
        self.assertEqual(
            {item["reason"] for item in review}, {"new_edition", "retired_edition"}
        )
        self.assertEqual(held["snapshot"]["data"], initial["data"])
        accepted = run(
            held["snapshot"], newer, catalog=project, approved=[r["id"] for r in review]
        )
        self.assertFalse(accepted["report"]["notifications"])
        snapshot = accepted["snapshot"]
        self.assertEqual(len(snapshot["data"]["mask"]["frozen"]), 2)
        self.assertEqual(
            rankings.catalog(evaluations=refresh.evaluations(snapshot)),
            {TASK: {SUITE: ["0.3", "0.4"]}},
        )
        self.assertEqual(len(board(snapshot, "f2")["ranked"]), 2)

    def test_metric_definition_changes_are_reviewable_even_without_a_score_change(self):
        initial = run()["snapshot"]

        def revised():
            (table,) = collect()
            yield replace(
                table, metrics={**METRICS, "f2": benchmarks.Metric("ratio", False)}
            )

        project = catalog(collectors={"mask": revised})
        held = run(initial, catalog=project)
        (decision,) = held["report"]["review"]
        self.assertIn("metrics", decision["changed"])
        self.assertTrue(board(held["snapshot"], "f2")["higher_is_better"])
        changed = run(initial, catalog=project, policy=benchmarks.Policy(review=set()))
        winner = board(changed["snapshot"], "f2")
        self.assertFalse(winner["higher_is_better"])
        self.assertEqual(winner["unit"], "ratio")
        self.assertEqual(winner["ranked"][0]["model_version"], "Beta@7")

    def test_independent_readers_of_one_address_replay_in_collection_order(self):
        project = catalog(collectors={"z": collect, "a": collect})
        readings = [page(), page(), page(ROWS[1:]), page(ROWS[1:])]
        result = refresh.run(catalog=project, now=NOW, replay=readings)
        with TemporaryDirectory() as directory:
            refresh.save(result, directory)
            self.assertEqual(
                refresh.run(
                    catalog=project, now=NOW, replay=refresh.captured(directory)
                ),
                result,
            )
        with self.assertRaisesRegex(ValueError, "single source"):
            board(result["snapshot"], "f2")

    def test_declarations_and_source_options_are_checked_before_collection(self):
        for kwargs in (
            {"tasks": {TASK: {SUITE: "0.3"}}},
            {"tasks": {TASK: {SUITE: ["1", "1"]}}},
            {"task_aliases": {"pii": "undeclared"}},
            {"benchmark_aliases": {SUITE: SUITE}},
            {"collectors": {"missing": None}},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                catalog(**kwargs)
        with self.assertRaises(ValueError):
            benchmarks.Policy(review={"new_family"})
        with self.assertRaises(ValueError):
            benchmarks.Policy(notify={"typo"})
        with self.assertRaises(ValueError):
            run(catalog=catalog(collectors={"fireworks": collect}))
        with self.assertRaises(ValueError):
            run(sources={"mask": {"unsupported": True}})
        with self.assertRaises(ValueError):
            watch.run(catalog=catalog(), task="other", replay=[])
        with self.assertRaises(ValueError):
            watch.run({"seen": []}, replay=[])

    def test_collectors_cannot_change_captured_scores_or_drop_unread_pages(self):
        def modified():
            source = benchmarks.read(URL)
            source["results"][0]["f2"] = "0.0"
            yield benchmarks.Table(
                url=URL,
                task="pii",
                benchmark="piimb",
                version="0.3",
                test="ai4privacy-en",
                credit="Characters",
                settings="Sentence masking",
                rows="/results",
                model="revision",
                metrics=METRICS,
            )

        result = run(catalog=catalog(collectors={"mask": modified}))
        (citation,) = board(result["snapshot"], "f2")["ranked"][0]["evidence"]
        self.assertEqual(citation["quote"], "0.9210")

        def incomplete():
            yield from collect()
            try:
                benchmarks.read(URL + "/unavailable")
            except CollectionError:
                return

        saved = result["snapshot"]
        partial = run(
            saved, page(ROWS[1:]), catalog=catalog(collectors={"mask": incomplete})
        )
        self.assertEqual(partial["snapshot"]["data"], saved["data"])
        self.assertEqual(partial["report"]["sources"]["mask"]["status"], "failed")

    def test_handled_json_errors_cannot_confirm_a_withdrawal_or_a_sighting(self):
        def missing_page():
            try:
                benchmarks.read(URL + "/more")
            except ValueError:
                pass

        def incomplete():
            yield from collect()
            missing_page()

        def partial_feed():
            yield benchmarks.Candidate(task=TASK, benchmark="Unseen", url=URL)
            missing_page()

        saved = run()["snapshot"]
        project = catalog(
            collectors={"mask": incomplete}, feeds={"directory": partial_feed}
        )
        malformed = {"url": URL + "/more", "text": "{"}
        result = refresh.run(
            saved, catalog=project, now=LATER, replay=[page(ROWS[1:]), malformed] * 2
        )
        self.assertEqual(result["report"]["sources"]["mask"]["status"], "failed")
        self.assertFalse(result["report"]["sources"]["mask"]["removed"])
        self.assertEqual(result["snapshot"]["data"], saved["data"])
        with TemporaryDirectory() as directory:
            refresh.save(result, directory)
            replayed = refresh.run(
                saved, catalog=project, now=LATER, replay=refresh.captured(directory)
            )
            self.assertEqual(replayed, result)
        discovery = watch.run(catalog=project, task=TASK, now=LATER, replay=[malformed])
        self.assertFalse(discovery["state"]["seen"])
        self.assertFalse(discovery["report"]["families"])
        self.assertEqual(discovery["report"]["notifications"][0]["reason"], "failed")

    def test_citations_must_bind_each_metric_to_its_model_even_for_equal_scores(self):
        tied = page([ROWS[0], dict(ROWS[1], f2=ROWS[0]["f2"])])
        extract = refresh._measurements

        def switched(*args, **kwargs):
            result = extract(*args, **kwargs)
            first, second = result[0]
            first["evidence"][0]["location"] = second["evidence"][0]["location"]
            return result

        with patch.object(refresh, "_measurements", switched):
            result = run(first=tied)
        self.assertFalse(result["snapshot"]["data"])
        self.assertEqual(result["report"]["sources"]["mask"]["status"], "failed")

    def test_escaped_column_names_and_trailing_zeros_survive_numeric_json(self):
        def escaped():
            (table,) = collect()
            yield replace(
                table,
                model="name/id",
                rows="/a~1b~0c",
                metrics={"rate~/": benchmarks.Metric("ratio", False, rounded=True)},
            )

        text = '{"a/b~c":[{"name/id":"M@2","rate~/":0.0100}]}'
        payload = json.loads(page()["text"])
        document = dict(page(), text=json.dumps(payload)[:-1] + "," + text[1:])
        result = run(first=document, catalog=catalog(collectors={"mask": escaped}))
        winner = board(result["snapshot"], "rate~/")["ranked"][0]
        self.assertEqual(winner["reported_scores"], ["0.0100"])
        self.assertEqual(
            winner["evidence"][0]["location"]["pointer"], "/a~1b~0c/0/rate~0~1"
        )

    def test_absence_needs_confirmation_and_failure_keeps_stale_scores(self):
        original = run()["snapshot"]
        absent = page(ROWS[1:])
        for first, again in [
            ({"url": URL, "error": "unavailable"}, absent),
            ({"url": URL, "text": "{"}, absent),
            (dict(absent, sha256="bad"), absent),
            (page([{"revision": "Beta@7", "fpr": "0.01"}]), absent),
            (absent, page()),
            (absent, {"url": URL, "error": "unavailable"}),
            (page([]), page([])),
        ]:
            with self.subTest(first=first, again=again):
                result = run(original, first, again, now=LATER)
                self.assertEqual(original["data"], result["snapshot"]["data"])
                state = result["snapshot"]["health"]["mask"]
                self.assertTrue(state["stale"])
                self.assertEqual(state["status"], "failed")
                self.assertFalse(result["report"]["sources"]["mask"]["removed"])
        removed = run(original, absent)
        self.assertEqual(len(removed["snapshot"]["data"]["mask"]["withdrawn"]), 1)
        self.assertEqual(removed["report"]["notifications"][0]["reason"], "removed")
        returned = run(removed["snapshot"])
        self.assertIn(
            "withdrawn_at",
            returned["snapshot"]["data"]["mask"]["records"][0]["history"][0],
        )

    def test_new_model_with_missing_metric_and_selective_policy(self):
        policy = benchmarks.Policy(review={"added"}, notify={"removed"})
        initial = run()["snapshot"]
        added = page([*ROWS, {"revision": "Gamma@1", "f2": None, "fpr": "0.002"}])
        held = run(initial, added, policy=policy)
        self.assertEqual(held["snapshot"]["data"], initial["data"])
        (item,) = held["report"]["review"]
        self.assertEqual(item["reason"], "added")
        self.assertFalse(held["report"]["notifications"])
        result = run(initial, added, policy=policy, approved=item["id"])
        f2, fpr = (board(result["snapshot"], name) for name in METRICS)
        self.assertEqual(f2["unranked"][0]["reason"], "missing_score")
        self.assertEqual(fpr["ranked"][0]["model_version"], "Gamma@1")
        self.assertFalse(result["report"]["notifications"])

    def test_discovery_is_scoped_deduplicated_and_separate_from_acceptance(self):
        original = run()["snapshot"]
        before = deepcopy(original)
        rows = [
            {"task": "pii", "benchmark": "piimb", "version": "0.3", "url": URL},
            {"task": TASK, "benchmark": SUITE, "version": "0.4", "url": URL + "/next"},
            {
                "task": "pii",
                "benchmark": "piimb",
                "version": "0.4",
                "url": URL + "/other",
            },
            {
                "task": "pii",
                "benchmark": "Redaction",
                "version": "1",
                "url": URL + "/new",
            },
            {"task": TASK, "benchmark": "Redaction", "version": "2", "url": URL + "/2"},
            {"task": "other", "benchmark": "Other", "version": "2", "url": URL},
        ]
        options = {
            "catalog": catalog(),
            "task": "pii",
            "now": NOW,
            "replay": [{"url": FEED, "text": json.dumps(rows)}],
        }
        found = watch.run(**options)
        report = found["report"]
        self.assertEqual([e["benchmark"] for e in report["families"]], ["Redaction"])
        self.assertEqual([e["version"] for e in report["versions"]], ["0.4"])
        self.assertEqual(report["versions"][0]["url"], URL + "/next")
        self.assertEqual(len(report["notifications"]), 2)
        self.assertIn(URL + "/new", watch.summary(report))
        repeated = watch.run(json.loads(json.dumps(found["state"])), **options)
        for key in ("notifications", "families", "versions"):
            self.assertFalse(repeated["report"][key])
        self.assertEqual(original, before)
        self.assertEqual(
            rankings.catalog(evaluations=refresh.evaluations(original)),
            {TASK: {SUITE: ["0.3"]}},
        )

    def test_failed_feeds_cannot_advance_discovery_and_can_be_muted(self):
        def partial():
            yield benchmarks.Candidate(task="pii", benchmark="New", url=URL)
            raise RuntimeError("feed interrupted")

        project = catalog(feeds={"interrupted": partial})
        options = {"catalog": project, "task": TASK, "now": NOW, "replay": []}
        failed = watch.run(**options)
        self.assertEqual(failed["state"]["seen"], [])
        self.assertEqual(failed["report"]["notifications"][0]["reason"], "failed")
        repeated = watch.run(failed["state"], **options)
        self.assertFalse(repeated["report"]["notifications"])
        muted = watch.run(**options, policy=benchmarks.Policy(notify=set()))
        self.assertFalse(muted["report"]["notifications"])
        self.assertFalse(muted["report"]["alert"])
        self.assertFalse(repeated["report"]["alert"])
        self.assertTrue(muted["report"]["sources"]["interrupted"]["error"])


if __name__ == "__main__":
    unittest.main()
