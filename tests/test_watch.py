"""Run the weekly check offline, on a small store with synthetic records."""

import hashlib
import json
import unittest
from copy import deepcopy
from fractions import Fraction
from unittest.mock import patch
from urllib.parse import quote

from test_published_tables import PAGES, TABLES, card, saved

from who_serves_what import CollectionError, rankings, rates, refresh, watch

API = "https://huggingface.co/api/datasets/evaleval/EEE_datastore/"
STORE = "https://huggingface.co/datasets/evaleval/EEE_datastore/"
NOW, NEXT = "2026-12-28T01:13:00+00:00", "2027-01-04T01:13:00+00:00"
# A score that appears nowhere else, to look for it in what a run returns.
SCORE = 37.219


def result(dataset, name="board.name", score=SCORE, unit="percent"):
    return {
        "evaluation_name": name,
        "source_data": {"dataset_name": dataset},
        "metric_config": {"metric_unit": unit},
        "score_details": {"score": score},
    }


def record(model, *results, read_at=1, **metadata):
    """Write a record of one model, with only the fields that a run reads."""
    return {
        "retrieved_timestamp": f"{read_at}.5",
        "model_info": {"id": f"lab/{model}", "name": model},
        "source_metadata": {"additional_details": metadata},
        "evaluation_results": list(results),
    }


def git_blob(text):
    content = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


class Store:
    """
    A dataset with a history of uploads, and the pages that its server answers.
    """

    def __init__(self):
        self.commits, self.files, self.diffs = [], [], {}
        self.add("Start", day=15)

    def add(self, title, files=None, *, day=22, deliver=True, damage=None):
        """
        Add an upload.

        # Parameters
        - `files`: the text or the record at each path below `data`.
        - `deliver`: whether the upload shows the files, or only the list does.
        - `damage`: a pair of texts, to replace the first one in the upload.
        """
        commit = f"{len(self.commits) + 1:040x}"
        before = self.commits[-1]["id"] if self.commits else None
        self.commits.append(
            {"id": commit, "title": title, "date": f"2026-12-{day}T09:00:00.000Z"}
        )
        shown = []
        for path, content in (files or {}).items():
            text = content if isinstance(content, str) else json.dumps(content)
            self.files.append((len(self.commits), f"data/{path}", text))
            if deliver:
                shown.append(self.added(f"data/{path}", text))
        diff = "".join(shown)
        self.diffs[before, commit] = diff.replace(*damage) if damage else diff
        return commit

    @staticmethod
    def added(path, text):
        lines = text.split("\n")
        rest = [] if lines[-1] == "" else ["\\ No newline at end of file"]
        if not rest:
            lines.pop()
        return "\n".join(
            [
                f"diff --git a/{path} b/{path}",
                "new file mode 100644",
                f"index {'0' * 40}..{git_blob(text)}",
                "--- /dev/null",
                f"+++ b/{path}" + ("\t" if " " in path else ""),
                f"@@ -0,0 +1,{len(lines)} @@",
                *(f"+{line}" for line in lines),
                *rest,
                "",
            ]
        )

    def pages(self, since=1, *, page=1000):
        """
        List the responses for a run that has read the first `since` uploads.

        A copy of the records has none, so a run that asks for it fails.
        """
        newest = self.commits[::-1]
        end = newest[0]["id"]
        found = [
            {
                "url": f"{API}commits/{end if at else 'main'}",
                "text": json.dumps(newest[at : at + page]),
            }
            # The page after the last commit is empty.
            for at in range(0, len(newest) + page, page)
        ]
        listing = "".join(
            f"T {len(text)}\t:000000 100644 {'0' * 40}... {git_blob(text)}... A\t{path}\n"
            for n, path, text in self.files
            if n > since
        )
        listing += f"T 9\t:100644 100644 {'1' * 40}... {'2' * 40}... M\tREADME.md\n"
        listing += f"T 9\t:100644 000000 {'1' * 40}... {'0' * 40}... D\tdata/a/b.json\n"
        listing += f"T 9\t:000000 100644 {'0' * 40}... {'2' * 40}... A\tschema.json\n"
        start = self.commits[since - 1]["id"]
        found.append({"url": f"{API}compare/{start}..{end}", "text": listing})
        found += [
            {"url": f"{API}compare/{before}..{commit}", "text": diff}
            for (before, commit), diff in self.diffs.items()
            if before is not None and diff is not None
        ]
        return found


def compared(benchmark, version, *results, view="model"):
    group = {"scope": "general"} if view == "index" else {"task": "terminal"}
    return rankings.Evaluation(
        **group,
        view=view,
        benchmark=benchmark,
        version=version,
        credit="Synthetic.",
        settings="Synthetic.",
        source_date="2026-12-01",
        source_url="https://example.com/",
        results=tuple(rankings.Result(*result) for result in results),
    )


BUNDLED = (
    compared("Terminal-Bench", "4.1", ("Lab-2 Large", 60)),
    compared("Terminal-Bench", "2.1", ("Lab-1", 50)),
    compared("Code Migration", "1.1", ("Lab-2 Large", Fraction(896, 10))),
    compared("AA Intelligence Index", "5.0.2", ("Lab-2 Large", 64), view="index"),
    compared("AA Coding Agent Index", "2.1", ("Lab-2 Large", 51), view="index"),
    compared("SWE-Atlas-QnA-AA", "2026-12-15", ("Lab-2 Large", 55)),
    compared("FrontierCode-AA", "2.0", ("Lab-2 Large", 45)),
    compared("XSTest", "2", ("Lab-2 Large", 90)),
)
READ = refresh.run(
    sources=list(TABLES),
    replay=saved(*(pages() for pages in PAGES.values())),
    now="2026-12-20T06:00:00+00:00",
)["snapshot"]


class WatchTests(unittest.TestCase):
    def setUp(self):
        for target, name, value in (
            (rankings, "PUBLISHED", BUNDLED[:-1]),
            (rates, "PUBLISHED", BUNDLED[-1:]),
            (refresh, "bundled", lambda: deepcopy(READ)),
        ):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.store = Store()

    def run_check(self, state=None, *, since=1, now=NOW, days=8, tables=None, **pages):
        tables = {name: page() for name, page in PAGES.items()} | (tables or {})
        return watch.run(
            state,
            now=now,
            days=days,
            pause=0,
            recheck_after=7,
            replay=self.store.pages(since, **pages) + saved(*tables.values()),
        )

    def listed(self, *results, model="lab-9", folder="board", **metadata):
        """Upload one record and return what a first run lists."""
        store, self.store = self.store, Store()
        self.store.add(
            "Upload", {f"{folder}/lab/m/1.json": record(model, *results, **metadata)}
        )
        report = self.run_check()["report"]
        self.store = store
        return report

    def test_each_item_is_listed_once_and_a_newer_version_stays_open(self):
        upload = self.store.add(
            "cron: board 2026-12-22 (2 record(s))",
            {
                "vals-ai/lab/new/1.json": record(
                    "new-3", result("Terminal-Bench 4.1 - Overall")
                ),
                "llm-stats/lab/new (x)/2.json": record(
                    "new-3",
                    result("Terminal-Bench 5.0"),
                    result("Terminal-Bench 4.1 - Hardware"),
                    result("Another benchmark 9"),
                ),
            },
        )
        first = self.run_check()
        report = first["report"]
        place = {
            "source": "llm-stats",
            "record": f"{STORE}blob/{upload}/data/llm-stats/lab/new%20%28x%29/2.json",
        }
        newer = {
            "benchmark": "Terminal-Bench",
            "version": "5.0",
            **place,
            "listed_at": NOW,
        }
        self.assertEqual(report["versions"], [newer])
        (model,) = report["models"]
        self.assertEqual(
            (model["benchmark"], model["version"], model["model"], model["source"]),
            ("Terminal-Bench", "4.1", "new-3", "vals-ai"),
        )
        self.assertEqual(
            report["names"], [{"name": "Terminal-Bench 4.1 - Hardware", **place}]
        )
        self.assertEqual(report["records"], 2)
        self.assertEqual(
            report["sources"],
            [
                {"source": name, "results": 1, "last_upload": "2026-12-22"}
                for name in ("llm-stats", "vals-ai")
            ],
        )
        self.assertTrue(report["alert"])
        # The next run reads only what was added since, and lists nothing again.
        files = {path[5:]: text for _, path, text in self.store.files}
        files["vals-ai/lab/new/1.json"] = record("new-3")
        files["llm-stats/3.json"] = record("New 3", result("Terminal-Bench 4.1"))
        files["a/4.json"] = record("new-3", result("Terminal-Bench 4.1 - Hardware"))
        self.store.add("Again", files, day=29)
        state = json.loads(json.dumps(first["state"]))
        kept = deepcopy(state)
        again = self.run_check(state, since=2, now=NEXT)["report"]
        self.assertEqual(state, kept)
        self.assertEqual(again["versions"], [newer])
        self.assertEqual((again["models"], again["names"]), ([], []))
        self.assertEqual(
            [(row["results"], row["last_upload"]) for row in again["sources"]],
            [(2, "2026-12-29"), (0, "2026-12-29")],
        )
        self.assertFalse(again["alert"])
        # It leaves the list when the package ships that version, and also when
        # the package no longer compares models on the benchmark.
        shipped = (*BUNDLED, compared("Terminal-Bench", "5.0", ("Lab-3", 1)))
        for bundled in (shipped, BUNDLED[2:]):
            with patch.object(rankings, "PUBLISHED", bundled):
                left = self.run_check(state, since=2, now=NEXT)["report"]
            self.assertEqual(left["versions"], [])
        # Earlier records can be read once more, for example after a repair.
        more = self.run_check(state | {"read_to": None}, now=NEXT, days=15)["report"]
        self.assertEqual(more["records"], 6)
        self.assertEqual((more["models"], more["names"]), ([], []))

    def test_every_run_adds_to_what_the_next_one_knows(self):
        state, times = None, [NOW, NEXT, "2027-01-11T01:13:00+00:00"]
        for n in (1, 2, 3):
            # Each upload repeats the models and the names of those before it.
            files = {
                f"board-{n}/{m}.json": record(
                    f"new-{m}", result("Terminal-Bench 4.1"), result(f"XSTest ({m})")
                )
                for m in range(1, n + 1)
            }
            files[f"board-{n}/9.json"] = record("new-1", result(f"Terminal-Bench {n}0"))
            self.store.add("Upload", files, day=20 + n)
            found = self.run_check(state, since=n, now=times[n - 1])
            state, report = found["state"], found["report"]
            dates = ["2026-12-21", "2026-12-22", "2026-12-23"]
            for name, field, listed in (
                ("versions", "version", ["10", "20", "30"][:n]),
                ("versions", "listed_at", times[:n]),
                ("models", "model", [f"new-{n}"]),
                ("names", "name", [f"XSTest ({n})"]),
                ("sources", "source", ["board-1", "board-2", "board-3"][:n]),
                ("sources", "last_upload", dates[:n]),
            ):
                with self.subTest(run=n, field=field):
                    self.assertEqual([entry[field] for entry in report[name]], listed)

    def test_a_version_counts_if_its_benchmark_is_bundled(self):
        for name, newer in (
            ("Terminal-Bench 4.2", ["4.2"]),
            ("Terminal Bench 4.10", ["4.10"]),
            ("terminal-bench-5", ["5"]),
            ("terminal_bench_5.0", ["5.0"]),
            ("Terminal-Bench V5.0", ["5.0"]),
            ("TerminalBench5.0", ["5.0"]),
            ("Terminal-Bench 10.0", ["10.0"]),
            ("Terminal-Bench v4.1.1 - Overall", ["4.1.1"]),
            ("AA Intelligence Index v5.1", ["5.1"]),
            ("Artificial Analysis Intelligence Index 5.1", ["5.1"]),
            ("AA Index 5.1", ["5.1"]),
            ("Artificial Analysis Coding Agent Index 2.2", ["2.2"]),
            ("Coding Agent Index 2.2", ["2.2"]),
            ("Vals Index - Code Migration v1.2", ["1.2"]),
            # The package has only a date for the version of this board.
            ("SWE-Atlas-QnA-AA 1.0", ["1.0"]),
            ("Terminal-Bench 4", []),
            ("Terminal-Bench 4.1.0", []),
            ("Terminal-Bench 3.9", []),
            ("AA Intelligence Index v5", []),
            ("Benchmark 9.9", []),
            ("Code Review 9.9", []),
        ):
            with self.subTest(name=name):
                report = self.listed(result(name))
                self.assertEqual([v["version"] for v in report["versions"]], newer)
                self.assertEqual(report["names"], [])
        for name in (
            "Code Migration v1.2 - Overall",
            "FrontierCode 3.0",
            "frontiercode_2.1",
            "Terminal-Bench 5.0 - Hardware",
            "Terminal-Bench 5.0-AA",
            "Terminal-Bench-Science 5.0",
            "Terminal-Bench",
            "XSTest (H)",
        ):
            with self.subTest(name=name):
                report = self.listed(result(name))
                self.assertEqual(report["versions"], [])
                self.assertEqual([n["name"] for n in report["names"]], [name])

    def test_a_category_in_a_name_is_no_benchmark(self):
        for name, listed in (
            ("papers.xstest_runs.another_benchmark", []),
            ("papers.over_refusal.xstest_hard", ["papers.over_refusal.xstest_hard"]),
        ):
            with self.subTest(name=name):
                report = self.listed(result("Another benchmark", name))
                self.assertEqual([n["name"] for n in report["names"]], listed)

    def test_every_bundled_benchmark_is_looked_for(self):
        # A benchmark without other names in the module is known by its own.
        described = {
            row["benchmark"]
            for table in TABLES.values()
            for row in table.comparisons.values()
        }
        self.assertLessEqual(set(watch._ALIASES), described)
        self.assertLessEqual(set(watch._EVALUATORS), described)
        names = watch._Names(described)
        self.assertEqual(set(names.exact.values()), described)
        self.assertNotIn("", names.parts)
        # The version is cut from a name before the name is looked up.
        for name in (name for names in watch._ALIASES.values() for name in names):
            self.assertIsNone(watch._VERSIONED.fullmatch(name), name)

    def test_the_index_of_aa_has_its_version_in_the_record(self):
        index = result(
            "AA's API", "artificial_analysis.artificial_analysis_intelligence_index"
        )
        report = self.listed(index, api_intelligence_index_version="5.1")
        self.assertEqual(
            [(v["benchmark"], v["version"]) for v in report["versions"]],
            [("AA Intelligence Index", "5.1")],
        )
        report = self.listed(index, api_intelligence_index_version="5")
        self.assertEqual((report["versions"], report["models"]), ([], []))
        # Without the field, the record cannot be interpreted.
        self.assertEqual(len(self.listed(index)["unread"]["records"]), 1)

    def test_a_model_is_known_under_its_other_spellings(self):
        for model, new in (
            ("lab-2-large", False),
            ("Lab 2 Large (High)", False),
            ("Lab2 Large", False),
            ("Lab-2 Large (Reasoning, Max Effort)", False),
            ("lab-2-large-20261201", True),
            ("Lab-2 Large+", True),
            ("Lab-2 Large (32B)", True),
            ("Lab-2", True),
        ):
            with self.subTest(model=model):
                report = self.listed(result("Terminal-Bench 4.1"), model=model)
                self.assertEqual([m["model"] for m in report["models"]], [model] * new)
        # Two spellings of one model give one line. A source can give its id to a
        # later release, so the id does not join them.
        names = (
            "Lab-7 (low)",
            "lab 7 (high)",
            "Lab-7 0120",
            "\u6587\u5fc3",
            "\u6df7\u5143",
            "Lab-7 (w/ tools)",
            "Lab-8 (w/ tools)",
        )
        self.store.add(
            "Upload",
            {
                f"board/{n}.json": {
                    **record("x", result("Terminal-Bench 4.1")),
                    "model_info": {"id": "lab/lab-7", "name": name},
                }
                for n, name in enumerate(names)
            },
        )
        models = self.run_check()["report"]["models"]
        self.assertEqual([entry["model"] for entry in models], [names[0], *names[2:]])
        # The package itself can name a model with its lab.
        named = compared("Terminal-Bench", "4.1", ("Lab/Lab-7 0120", 50))
        with patch.object(rankings, "PUBLISHED", (*BUNDLED[1:], named)):
            for model in ("Lab-7 0120", "lab/lab-7-0120"):
                report = self.listed(result("Terminal-Bench 4.1"), model=model)
                self.assertEqual(report["models"], [])

    def test_a_name_that_ends_in_half_a_character_is_listed_once(self):
        # JSON can hold one half of a character pair, and UTF-8 cannot.
        results = result("Terminal-Bench 4.1"), result("XSTest \ud83d")
        cut = record("lab-9 \ud83d", *results)
        state = None
        for since, listed in (1, (["lab-9 ?"], ["XSTest ?"])), (2, ([], [])):
            self.store.add("Upload", {f"a/{since}.json": cut})
            found = self.run_check(state, since=since)
            report = found["report"]
            models = [entry["model"] for entry in report["models"]]
            names = [entry["name"] for entry in report["names"]]
            self.assertEqual((models, names), listed)
            stored = json.dumps(found, ensure_ascii=False).encode("utf-8")
            state = json.loads(stored)["state"]

    def test_a_record_that_no_upload_shows_is_read_alone(self):
        shown = record("shown", result("Terminal-Bench 4.1"))
        self.store.add("Earlier")
        # An upload can lack a file, or show it damaged. Either is noticed.
        first = self.store.add(
            "Upload", {"a/m/1.json": shown, "a/m/2.txt": "No record.\n"}
        )
        self.store.add(
            "Damaged",
            {"a/m/3.json": record("three", result("Terminal-Bench 4.1"))},
            damage=("three", "tree"),
        )
        self.store.add(
            "Renamed",
            {"a/m n/4.json": record("four", result("Terminal-Bench 4.1"))},
            deliver=False,
        )
        # The third upload cannot be read at all.
        (*_, last) = self.store.diffs
        self.store.diffs[last] = None
        end = self.store.commits[-1]["id"]
        alone = [
            {"url": f"{STORE}raw/{end}/{quote(path)}", "text": text}
            for _, path, text in self.store.files
            if path.endswith(("3.json", "4.json"))
        ]
        pages = self.store.pages
        with patch.object(self.store, "pages", lambda *a, **k: pages(*a, **k) + alone):
            report = self.run_check()["report"]
            self.assertEqual(
                [(entry["model"], entry["record"]) for entry in report["models"]],
                [
                    ("shown", f"{STORE}blob/{first}/data/a/m/1.json"),
                    ("three", f"{STORE}blob/{end}/data/a/m/3.json"),
                    ("four", f"{STORE}blob/{end}/data/a/m%20n/4.json"),
                ],
            )
            self.assertEqual(report["records"], 3)
            self.assertFalse(report["alert"])
            # The list marks an edit of an earlier record with another letter.
            edits = pages()
            edits[2]["text"] = edits[2]["text"].replace(
                "A\tdata/a/m n", "M\tdata/a/m n"
            )
            with patch.object(self.store, "pages", lambda *_, **__: edits + alone):
                self.assertEqual(self.run_check()["report"]["records"], 3)
            # After an edit of many records, a run reads some and counts the rest.
            # It fails if an upload could still show them.
            with patch.object(watch, "_MOST_ALONE", 1):
                with self.assertRaisesRegex(CollectionError, "No saved response"):
                    self.run_check()
                self.store.diffs[last] = ""
                edited = self.run_check()
            self.assertEqual(edited["report"]["records"], 2)
            self.assertEqual(edited["report"]["unread"]["edited"], 1)
            self.assertTrue(edited["report"]["alert"])
            self.assertEqual(edited["state"]["read_to"], end)
            text = watch.summary(edited["report"])
            self.assertIn("- 1 record beyond those that a run reads one by one", text)
            alone[0]["text"] += " "
            with self.assertRaisesRegex(CollectionError, "differs from the list"):
                self.run_check()

    def test_a_record_that_is_read_alone_does_not_date_its_source(self):
        self.store.add("Upload", {"old/1.json": record("one", result("XSTest 2"))})
        moved = {
            path: record("one", result("XSTest 2"))
            for path in ("old/2.json", "new/3.json")
        }
        end = self.store.add("Renamed", moved, day=24, deliver=False)
        pages = [
            *self.store.pages(),
            *(
                {"url": f"{STORE}raw/{end}/{path}", "text": text}
                for _, path, text in self.store.files[1:]
            ),
        ]
        self.store.pages = lambda *_, **__: pages
        found = self.run_check()
        report = found["report"]
        self.assertEqual(
            report["sources"],
            [
                {"source": "new", "results": 1, "last_upload": None},
                {"source": "old", "results": 2, "last_upload": "2026-12-22"},
            ],
        )
        self.assertIn("| `new` | 1 | Unknown |\n", watch.summary(report))
        later = self.run_check(found["state"])["report"]["sources"]
        self.assertEqual([row["last_upload"] for row in later], [None, "2026-12-22"])

    def test_an_edit_hides_nothing_that_an_upload_showed(self):
        # An edit can change every record of the week, and only some are read alone.
        for model, deliver in (("one", True), ("two", False)):
            files = {
                f"a/{n}.json": record(f"{model}-{n}", result("Terminal-Bench 4.1"))
                for n in "12"
            }
            self.store.add("Upload", files, deliver=deliver)
        del self.store.files[:2]
        end = self.store.commits[-1]["id"]
        pages = [
            *self.store.pages(),
            *(
                {"url": f"{STORE}raw/{end}/{path}", "text": text}
                for _, path, text in self.store.files
            ),
        ]
        self.store.pages = lambda *_, **__: pages
        with patch.object(watch, "_MOST_ALONE", 1):
            report = self.run_check()["report"]
        self.assertEqual(
            [entry["model"] for entry in report["models"]], ["one-1", "one-2", "two-1"]
        )
        self.assertEqual((report["records"], report["unread"]["edited"]), (3, 1))

    def test_text_keeps_its_line_ends_and_its_missing_last_one(self):
        made = json.dumps(record("one", result("Terminal-Bench 4.1")), indent=1)
        self.store.add(
            "Upload",
            {"a/m/1.json": made, "a/m/2.json": made.replace("\n", "\r\n") + "\r\n"},
        )
        self.assertEqual(self.run_check()["report"]["records"], 2)

    def test_copies_of_the_records_are_not_read(self):
        for title in (
            "cron: flat rebuild 2026-12-22 (9 aggregate record(s)) (1/2)",
            "Update viewer parquets and dataset card configs",
        ):
            self.store.add(title)
        upload = self.store.add("Another title", {"a/m/1.json": record("one")})
        with patch.object(watch, "read", wraps=watch.read) as read:
            report = self.run_check()["report"]
        self.assertEqual(report["records"], 1)
        # A source is listed from its first result for a bundled benchmark.
        self.assertEqual(report["sources"], [])
        compared = [
            call.args[0].rpartition("..")[2]
            for call in read.call_args_list
            if "/compare/" in call.args[0]
        ]
        self.assertEqual(compared, [f"{upload}?raw=true", upload])

    def test_another_number_from_the_evaluator_is_listed(self):
        name = "Vals Index - Code Migration v1.1"
        for scores, changed in (
            ([91.0], True),
            ([89.583], False),
            ([89.54], True),
            # A second run of the same model does not replace the first.
            ([91.0, 89.6], False),
            ([89.6, 91.0], False),
        ):
            with self.subTest(scores=scores):
                stated = [result(name, score=score) for score in scores]
                report = self.listed(*stated, model="lab-2-large", folder="vals-ai")
                self.assertEqual(
                    [change["result"] for change in report["changes"]],
                    ["Code Migration · 1.1 · Lab-2 Large"] * changed,
                )
                self.assertEqual(report["alert"], changed)
        share = result(name, score=0.896, unit="proportion")
        report = self.listed(share, model="lab-2-large", folder="vals-ai")
        self.assertEqual(report["changes"], [])
        # Another source that repeats the name did not run the benchmark, and the
        # evaluator also states scores of other models.
        for place in ({"model": "lab-2-large"}, {"folder": "vals-ai"}):
            report = self.listed(result(name, score=91.0), **place)
            self.assertEqual(report["changes"], [])
        # The last reading with the model counts, and not an earlier one, even if an
        # edit of the store brings that up again.
        for day, read_at, score, changed in (
            (20, 20, 89.6, []),
            (21, 21, 91.0, [21]),
            (22, 19, 89.6, [21]),
            (23, 23, 89.6, []),
            (24, 18, 91.0, []),
        ):
            stated = result(name, score=score)
            files = {
                f"vals-ai/{day}.json": record("lab-2-large", stated, read_at=read_at)
            }
            self.store.add("Upload", files, day=day)
            self.store.add(
                "Upload", {f"vals-ai/{day}-9.json": record("lab-9")}, day=day
            )
            changes = self.run_check()["report"]["changes"]
            self.assertEqual(
                [entry["record"].rpartition("/")[2] for entry in changes],
                [f"{n}.json" for n in changed],
            )

    def test_a_table_that_states_another_score_is_listed(self):
        self.store.add("Upload", {"a/m/1.json": record("one")})
        changed = card(["41.5", "38.2", "40.0", "52.75", "34"], commit="b" * 40)
        with patch.object(refresh, "run", wraps=refresh.run) as run:
            report = self.run_check(tables={"qwen_card": changed})["report"]
        self.assertEqual(run.call_args.kwargs["recheck_after"], 7)
        (change,) = report["changes"]
        self.assertIn("Terminal-Bench · 2.1", change["result"])
        self.assertEqual(change["record"], TABLES["qwen_card"].url)
        self.assertTrue(report["alert"])

    def test_what_could_not_be_read_is_listed(self):
        self.store.add(
            "Upload",
            {
                "a/m/1.json": "{",
                "a/m/2.json": {"model_info": {"id": "a/m", "name": "m"}},
                "a/m/3.json": record("one"),
                "a/m/4.json": [],
                "a/m/5.json": {"model_info": {"id": 1, "name": "m"}},
                "b/m/6.json": "{",
                "vals-ai/m/7.json": record(
                    "lab-2-large",
                    result("Vals Index - Code Migration v1.1", score="1/0"),
                ),
                "vals-ai/m/8.json": record(None, result("Terminal-Bench 4.1")),
            },
        )
        report = self.run_check()["report"]
        self.assertEqual(
            [
                (entry["records"], entry["record"][-6:], entry["error"])
                for entry in report["unread"]["records"]
            ],
            [
                (1, "1.json", "JSONDecodeError"),
                (2, "2.json", "KeyError('evaluation_results')"),
                (1, "4.json", "TypeError"),
                (1, "6.json", "JSONDecodeError"),
                (1, "7.json", "ZeroDivisionError"),
                (1, "8.json", "AttributeError"),
            ],
        )
        self.assertTrue(report["alert"])
        # How deep a record can be nested depends on the computer.
        with patch.object(watch._Findings, "_add", side_effect=RecursionError):
            unread = self.run_check()["report"]["unread"]["records"]
        self.assertIn("RecursionError", [entry["error"] for entry in unread])
        # A server that refuses this reader is no reason to call a maintainer. A
        # page that has other rows now is one.
        self.store = Store()
        self.store.add("Upload", {"a/m/3.json": record("one")})
        moved = card(text="The table has moved.")
        for name, page, alert in (
            *((name, {}, False) for name in TABLES),
            ("qwen_card", moved, True),
        ):
            with self.subTest(table=name):
                report = self.run_check(tables={name: page})["report"]
                (table,) = report["unread"]["tables"]
                self.assertEqual(table["source"], TABLES[name].title)
                self.assertIn(refresh._code(table["error"]), watch.summary(report))
                self.assertEqual(report["alert"], alert)

    def test_a_run_starts_after_the_last_commit_or_some_days_back(self):
        for day in (16, 19, 20, 21):
            self.store.add("Upload", {f"a/m/{day}.json": record("one")}, day=day)
        ids = [commit["id"] for commit in self.store.commits]
        state = self.run_check(since=3)["state"]
        self.assertEqual(state["read_to"], ids[-1])
        for read_to, since, records, rewritten in (
            (ids[1], 2, 3, False),
            (ids[3], 4, 1, False),
            (ids[-1], 5, 0, False),
            # Eight days before the 28th, and the same if the commit is gone.
            (None, 3, 2, False),
            ("f" * 40, 3, 2, True),
        ):
            for page in (1000, 2, 1):
                with (
                    self.subTest(read_to=read_to, page=page),
                    patch.object(watch, "_PAGE", page),
                ):
                    found = self.run_check(
                        state | {"read_to": read_to}, since=since, page=page
                    )
                    report = found["report"]
                    self.assertEqual(report["records"], records)
                    self.assertEqual(found["state"]["read_to"], ids[-1])
                    # Records can be missing if the store has another history.
                    self.assertEqual(report["rewritten"], rewritten)
                    self.assertEqual(report["alert"], rewritten)
                    self.assertEqual(
                        "gone from its history" in watch.summary(report), rewritten
                    )
        # It asks for no more of the history than it needs.
        with (
            patch.object(watch, "_PAGE", 1),
            patch.object(watch, "read", wraps=watch.read) as read,
        ):
            self.run_check(since=3, page=1)
        asked = [call.args[0].partition("?") for call in read.call_args_list]
        self.assertEqual(
            [query for path, _, query in asked if "/commits/" in path],
            [f"limit=1&p={page}" for page in range(3)],
        )
        # A state in another format cannot be read, so the run starts over.
        found = self.run_check({"format": 0}, since=3)
        self.assertEqual(found["report"]["records"], 2)

    def test_a_history_of_one_commit_holds_no_news(self):
        # A store can replace its whole history by one commit with all records.
        self.store.commits[0]["date"] = "2026-12-27T09:00:00.000Z"
        for read_to, rewritten in ((None, False), ("f" * 40, True)):
            state = self.run_check()["state"] | {"read_to": read_to}
            found = self.run_check(state)
            self.assertEqual(found["report"]["records"], 0)
            self.assertIsNone(found["report"]["since"])
            self.assertEqual(found["report"]["rewritten"], rewritten)
            self.assertEqual(found["state"]["read_to"], self.store.commits[0]["id"])
        # The uploads after it are read in their order.
        for n in "12":
            self.store.add("Upload", {f"a/m/{n}.json": record(n)}, day=27)
        self.assertEqual(self.run_check()["report"]["records"], 2)

    def test_a_history_that_cannot_be_read_fails_the_run(self):
        self.store.add("Upload", {"a/m/1.json": record("one")})
        pages = self.store.pages
        first, second, *_ = (page["text"] for page in pages(page=1))
        for texts, message in (
            ((first, first), "repeats a page"),
            (("<html>", second), "in another form"),
            (('{"error": "Internal Error"}', second), "in another form"),
            (('[{"id": "a"}]', second), "in another form"),
            (("[]", second), "no history"),
        ):
            damaged = pages(page=1)
            for page, text in zip(damaged, texts):
                page["text"] = text
            with (
                self.subTest(texts=texts),
                patch.object(self.store, "pages", lambda *_, p=damaged, **__: p),
                self.assertRaisesRegex(CollectionError, message),
            ):
                self.run_check()

    def test_a_failed_request_is_made_again(self):
        self.store.add("Upload", {"a/m/1.json": record("one")})
        pages = self.store.pages()
        failed = {"url": pages[0]["url"], "error": "Could not read it"}
        with patch.object(watch.time, "sleep") as sleep:
            for failures in (2, 3):
                self.store.pages = lambda *_, n=failures, **__: [failed] * n + pages
                if failures == 2:
                    self.assertEqual(self.run_check()["report"]["records"], 1)
                else:
                    with self.assertRaisesRegex(CollectionError, "Could not read it"):
                        self.run_check()
            sleep.reset_mock()
            with (
                patch.object(watch, "read", side_effect=CollectionError("No")),
                self.assertRaises(CollectionError),
            ):
                watch._fetch("https://example.com/", 1)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 30, 300])

    def test_a_list_of_changes_in_another_form_fails_the_run(self):
        self.store.add("Upload", {"a/m/1.json": record("one")})
        whole = self.store.pages()[2]["text"]
        for text, message in (
            (whole.replace("A\t", "A ", 1), "in another form"),
            (whole[:-9], "cut its list"),
            ('{"error": "Internal Error"}', "cut its list"),
        ):
            pages = self.store.pages()
            pages[2]["text"] = text
            with (
                self.subTest(text=text[-30:]),
                patch.object(self.store, "pages", lambda *_, p=pages, **__: p),
                self.assertRaisesRegex(CollectionError, message),
            ):
                self.run_check()

    def test_no_score_leaves_a_run(self):
        self.store.add(
            "Upload",
            {
                "vals-ai/m/1.json": record(
                    "lab-2-large",
                    result("Vals Index - Code Migration v1.1"),
                    result("Vals Index - Code Migration v2.0"),
                    result("Terminal-Bench 4.1 - Hardware"),
                ),
                "vals-ai/m/2.json": record("lab-9", result("Terminal-Bench 4.1")),
                "vals-ai/m/3.json": '{"score": 37.219',
            },
        )
        found = self.run_check()
        report = found["report"]
        for listed in ("versions", "changes", "models", "names"):
            self.assertEqual(len(report[listed]), 1, listed)
        for text in (json.dumps(found), watch.summary(report)):
            self.assertNotIn(str(SCORE), text)

    def test_the_summary_shows_every_list(self):
        self.store.add(
            "Upload",
            {
                "vals-ai/1.json": record(
                    "lab-2-large",
                    result("Vals Index - Code Migration v1.1", score=91.0),
                    result("Terminal-Bench 5.0"),
                    result("XSTest"),
                ),
                "vals-ai/2.json": record("lab-9", result("FrontierCode-AA 2.0")),
                "vals-ai/3.json": "{",
                "vals-ai/4.json": "{",
            },
        )
        self.store.add("Upload", {"board/1.json": record("one")}, day=23)
        moved = card(text="The table has moved.")
        text = watch.summary(self.run_check(tables={"qwen_card": moved})["report"])
        shown = [
            line.partition("](")[0]
            for line in text.splitlines()
            if line.startswith(("Every", "- ", "<details>", "| `"))
        ]
        self.assertEqual(
            shown,
            [
                "Every Eval Ever added 5 records since 2026-12-22.",
                "- Terminal-Bench `5.0` at [`vals-ai`",
                "- `Code Migration \u00b7 1.1 \u00b7 Lab-2 Large` at [`vals-ai`",
                "<details><summary>FrontierCode-AA 2.0: 1 model</summary>",
                "- `lab-9` at [`vals-ai`",
                "<details><summary>1 name</summary>",
                "- `XSTest` at [`vals-ai`",
                "- 2 records, the first at [`vals-ai`",
                f"- [`{TABLES['qwen_card'].title}`",
                "| `vals-ai` | 3 | 2026-12-22 |",
            ],
        )
        self.assertIn("/3.json): `JSONDecodeError`\n", text)

    def test_the_summary_quotes_every_name(self):
        name = "[x](https://example.com) | `<b>`"
        self.store.add(
            "Upload",
            {
                "a`|<b>/m/1.json": record(
                    name, result("Terminal-Bench 4.1"), result(f"XSTest {name}")
                )
            },
        )
        text = watch.summary(self.run_check()["report"])
        quoted = refresh._code(name)
        self.assertIn(f"- {quoted} at [", text)
        self.assertIn(f"- {refresh._code(f'XSTest {name}')} at [", text)
        self.assertIn("/data/a%60%7C%3Cb%3E/m/1.json)", text)
        # In the table, a pipe would end the cell.
        source = refresh._code("a`|<b>")
        self.assertIn(source.replace("|", r"\|") + " | 1 |", text)
        for name in (source, source.replace("|", r"\|"), quoted):
            text = text.replace(name, "")
        text = text.replace(
            refresh._code("XSTest [x](https://example.com) | `<b>`"), ""
        )
        self.assertNotIn("<b>", text)
