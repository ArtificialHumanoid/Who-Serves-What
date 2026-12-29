"""Replay source-scoped reports, mixed participants, and published text cells."""

import json
import unittest
from collections import UserDict
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from who_serves_what import CollectionError, benchmarks, rankings, refresh

URL = "https://example.org/results"
NOW = "2026-12-24T00:00:00Z"
LATER = "2026-12-25T00:00:00Z"
TASKS = {"mask": {"privacy": ["1"]}}
OFFER = {"host": "Example", "base_id": "Alpha@v1", "deployment": "serverless"}
REPORTS = [{"offerings": [OFFER, dict(OFFER, base_id="Alpha")]}]


def table(**kwargs):
    defaults = {
        "url": URL,
        "task": "mask",
        "benchmark": "privacy",
        "version": "1",
        "settings": "English",
        "credit": "Character recall",
        "test": "detection",
        "metrics": {"recall": benchmarks.Metric("%", True)},
    }
    return benchmarks.Table(**(defaults | kwargs))


def capture(body, url=URL):
    text = body if isinstance(body, str) else json.dumps(body)
    return {"url": url, "text": text, "retrieved_at": NOW}


def check(catalog, pages, previous=None, **options):
    return refresh.run(
        previous,
        catalog=catalog,
        replay=pages * 2,
        now=LATER if previous else NOW,
        **options,
    )


def board(snapshot, **options):
    return rankings.leaderboard(
        view="participant", evaluations=refresh.evaluations(snapshot), **options
    )


def status(result):
    return result["report"]["sources"]["lab"]["status"]


def reports(rows, snapshot="s1"):
    def collect():
        benchmarks.read(URL)
        yield table(
            participants=benchmarks.Participants(
                key="run", name="name", version="revision", kind="model"
            ),
            source_snapshot=snapshot,
        )

    catalog = benchmarks.Catalog(tasks=TASKS, collectors={"lab": collect})
    return catalog, [capture({"rows": rows})]


class ReportTests(unittest.TestCase):
    def test_same_report_id_at_two_sources_is_never_an_automatic_model_join(self):
        project, pages = reports(
            [{"run": "a", "name": "Alpha", "revision": None, "recall": "90.0"}]
        )
        project = replace(
            project,
            collectors={
                "first": project.collectors["lab"],
                "second": project.collectors["lab"],
            },
        )
        result = check(project, pages * 2)
        one, two = refresh.evaluations(result["snapshot"])
        with self.assertRaisesRegex(ValueError, "single source"):
            rankings.leaderboard(evaluations=[one, two], view="participant")
        combined = replace(one, results=one.results + two.results)
        rows = rankings.leaderboard(view="participant", evaluations=[combined])[
            "ranked"
        ]
        self.assertEqual(
            [r["participant"]["source"] for r in rows], ["first", "second"]
        )
        with self.assertRaises(ValueError):
            replace(one, results=one.results * 2)
        with self.assertRaises(ValueError):
            replace(one, view="model")
        with self.assertRaises(ValueError):
            replace(one.results[0], model_version="Alpha")
        with self.assertRaises(ValueError):
            replace(one.results[0], base_ids=(("Example", "Alpha"),))

    def test_one_name_two_reports_then_resolution_needs_review(self):
        a = {"run": "a", "name": "Alpha", "revision": None, "recall": "91.20"}
        b = dict(a, run="b", revision="v1", recall="87.1")
        original = check(*reports([a, b]))["snapshot"]
        first, second = board(original, reports=REPORTS)["ranked"]
        self.assertEqual(first["participant"]["report_id"], "a")
        self.assertEqual(first["participant"]["source"], "lab")
        self.assertEqual(first["participant"]["source_snapshot"], "s1")
        self.assertIsNone(first["participant"]["version"])
        self.assertEqual(first["participant"]["label"], "Alpha (revision unspecified)")
        self.assertIsNone(first["model_version"])
        self.assertFalse(first["hosts"])
        self.assertEqual(second["model_version"], "Alpha@v1")
        self.assertEqual(second["hosts"], [OFFER])
        (evaluation,) = refresh.evaluations(original)
        uncited = replace(
            evaluation,
            results=tuple(replace(r, evidence=None) for r in evaluation.results),
        )
        self.assertFalse(
            rankings.leaderboard(
                view="participant",
                evaluations=[uncited],
                reports=REPORTS,
                hosts="Example",
            )["ranked"]
        )
        self.assertEqual(
            board(original, reports=REPORTS, hosts="Example")["ranked"][0][
                "participant"
            ]["report_id"],
            "b",
        )
        same = check(*reports([b, a], "s2"), original)
        self.assertEqual(status(same), "current")
        self.assertFalse(same["report"]["notifications"])
        resolved = reports([b, dict(a, revision="v1")], "s2")
        held = check(*resolved, original)
        self.assertEqual(held["snapshot"]["data"], original["data"])
        (item,) = held["report"]["review"]
        self.assertEqual(item["reason"], "identity_changed")
        moved = check(
            *reports([dict(a, revision="v1"), b], "s3"),
            held["snapshot"],
            approved=item["id"],
        )
        self.assertEqual(status(moved), "held")
        fixed = check(*resolved, held["snapshot"], approved=item["id"])
        self.assertEqual(status(fixed), "updated")
        current = fixed["snapshot"]
        self.assertEqual(
            len(board(current, reports=REPORTS, hosts="Example")["ranked"]), 2
        )
        report = current["data"]["lab"]["records"][0]
        (past,) = report["history"]
        self.assertIsNone(past["value"]["participant"]["version"])
        self.assertEqual(past["evidence"][0]["source_snapshot"], "s1")
        self.assertEqual(report["evidence"][0]["source_snapshot"], "s2")
        self.assertEqual(past["evidence"][0]["identity"][-1]["quote"], "null")

    def test_host_match_requires_the_cited_report_and_revision(self):
        row = {"run": "a", "name": "Alpha", "revision": "v1", "recall": "90"}
        original = check(*reports([row]))["snapshot"]
        (evaluation,) = refresh.evaluations(original)
        (result,) = evaluation.results
        for other in (
            dict(row, run="b"),
            dict(row, name="Beta"),
            dict(row, revision=None),
            dict(row, revision="v2"),
        ):
            with self.subTest(other=other):
                other_snapshot = check(*reports([other]))["snapshot"]
                (other_evaluation,) = refresh.evaluations(other_snapshot)
                mismatch = replace(
                    result, evidence=other_evaluation.results[0].evidence
                )
                selection = replace(evaluation, results=(mismatch,))
                filtered = rankings.leaderboard(
                    view="participant",
                    reports=REPORTS,
                    hosts="Example",
                    evaluations=[selection],
                )
                self.assertFalse(filtered["ranked"])
        for evidence in (
            {"quote": "90"},
            {**result.evidence, "source": "another"},
            {**result.evidence, "source_snapshot": "earlier"},
        ):
            modified = replace(
                evaluation, results=(replace(result, evidence=evidence),)
            )
            rows = rankings.leaderboard(
                view="participant", reports=REPORTS, evaluations=[modified]
            )["ranked"]
            self.assertFalse(rows[0]["hosts"])

    def test_metadata_report_id_is_bound_to_both_pages_and_null_is_explicit(self):
        folder = URL + "/s1/run-a/"
        meta = folder + "model_meta.json"
        scores = folder + "scores.json"

        def collect():
            benchmarks.read(meta)
            benchmarks.read(scores)
            yield table(
                url=scores,
                source_url=URL,
                source_snapshot="s1",
                model=benchmarks.Model(url=meta, report_id="run-a"),
            )

        catalog = benchmarks.Catalog(tasks=TASKS, collectors={"lab": collect})
        pages = [
            capture({"name": "Alpha", "revision": None}, meta),
            capture({"rows": [{"recall": "90.00"}]}, scores),
        ]
        initial = check(catalog, pages)["snapshot"]
        (row,) = board(initial)["ranked"]
        self.assertEqual(row["participant"]["report_id"], "run-a")
        (citation,) = row["evidence"]
        self.assertEqual(citation["url"], scores)
        self.assertEqual(citation["identity"][0]["url"], meta)
        self.assertIn("run-a", [c["quote"] for c in citation["identity"]])
        errors = []
        for page in (
            {"url": meta, "error": "missing"},
            capture({"name": "Alpha"}, meta),
            capture({"name": "Alpha", "revision": ""}, meta),
            capture({"name": "Alpha", "revision": 3}, meta),
            capture({"name": "Alpha", "revision": {}}, meta),
        ):
            result = check(catalog, [page, pages[1]], initial)
            self.assertEqual(status(result), "failed")
            self.assertEqual(result["snapshot"]["data"], initial["data"])
            self.assertFalse(result["report"]["sources"]["lab"]["removed"])
            errors.append(result["report"]["sources"]["lab"]["error"])
        self.assertNotEqual(errors[0], errors[1])

        def wrong():
            (item,) = collect()
            yield replace(item, model=replace(item.model, report_id="not-run-a"))

        self.assertEqual(
            status(check(replace(catalog, collectors={"lab": wrong}), pages)), "failed"
        )

    def test_mixed_board_and_reference_survive_correction_save_and_replay(self):
        kinds = {
            "m": "model",
            "p": "pipeline",
            "q": "pipeline",
            "t": "tool",
            "r": "baseline",
            "a": "agent",
        }

        def collect():
            benchmarks.read(URL)
            for test in ("detection", "replacement"):
                yield table(
                    rows="/" + test,
                    test=test,
                    participants=benchmarks.Participants(
                        key="run",
                        name="name",
                        version="version",
                        configuration="setup",
                        kind=kinds,
                        references=("r",),
                    ),
                )

        project = benchmarks.Catalog(tasks=TASKS, collectors={"lab": collect})
        rows = [
            {
                "run": key,
                "name": name,
                "version": version,
                "setup": config,
                "recall": value,
            }
            for key, name, version, config, value in (
                ("m", "Alpha", "v1", "base", 70),
                ("p", "Fast", "2", "Alpha@v1", 80),
                ("q", "Safe", "2", "Alpha@v1", 90),
                ("t", "Filter", None, "regex", 55),
                ("r", "Unmodified", None, "pass through", 100),
                ("a", "Assistant", "3", "Alpha@v1", 40),
            )
        ]

        def data():
            return [capture({"detection": rows, "replacement": [rows[1]]})]

        original = check(project, data())["snapshot"]
        rows[1]["recall"] = 95
        revised = check(project, data(), original)
        with TemporaryDirectory() as directory:
            refresh.save(revised, directory)
            snapshot = refresh.load(directory)
            self.assertEqual(
                refresh.run(
                    original,
                    catalog=project,
                    replay=refresh.captured(directory),
                    now=LATER,
                ),
                revised,
            )
        evaluations = refresh.evaluations(snapshot)
        self.assertFalse(rankings.leaderboards(evaluations=evaluations))
        self.assertFalse(rankings.leaderboards(view="agent", evaluations=evaluations))
        self.assertEqual(
            len(rankings.leaderboards(view="participant", evaluations=evaluations)), 2
        )
        selected = board(snapshot, test="detection", reports=REPORTS)
        self.assertEqual(
            [r["participant"]["name"] for r in selected["ranked"]],
            ["Fast", "Safe", "Alpha", "Filter", "Assistant"],
        )
        winner = selected["ranked"][0]
        self.assertEqual(winner["position"], 1)
        self.assertEqual(winner["participant"]["configuration"], "Alpha@v1")
        self.assertEqual(
            winner["evidence"][0]["location"]["pointer"], "/detection/1/recall"
        )
        self.assertIsNone(winner["model_version"])
        self.assertFalse(winner["hosts"])
        (baseline,) = [r for r in selected["unranked"] if r["reason"] == "reference"]
        self.assertEqual(baseline["score"], 100)
        self.assertIsNone(baseline["position_bounds"])
        for filters in ({"hosts": "Example"}, {"deployment": "serverless"}):
            filtered = board(snapshot, test="detection", reports=REPORTS, **filters)
            self.assertEqual(
                [r["model_version"] for r in filtered["ranked"]], ["Alpha@v1"]
            )
            self.assertFalse(any(r.get("participant") for r in filtered["unranked"]))
        self.assertEqual(len(board(snapshot, test="replacement")["ranked"]), 1)


HEADER = "| System | Recall | Accuracy |"
RULE = "| --- | --- | --- |"
ALPHA = "| Quick | **90.00%** | 80.2% |"
BETA = "| Careful | 90.00% | 85.5% |"


def markdown(first=ALPHA, second=BETA):
    return f"## Results\r\n{HEADER}\r\n{RULE}\r\n{first}\r\n{second}\r\n\r\nMore text"


def parse_markdown(text, table):
    rows = {}
    for number, line in enumerate(text.splitlines()[3:], 4):
        if not line:
            break
        name, recall, accuracy = (c.strip(" *%") for c in line.strip("|").split("|"))
        rows[number] = {"System": name, "Recall": recall, "Accuracy": accuracy}
    return benchmarks.TextTable(
        header=HEADER,
        divider=RULE,
        delimiter="|",
        end="",
        rows=rows,
        units={"Recall": "%", "Accuracy": "%"},
    )


def notebook():
    return json.dumps(
        {
            "cells": [
                {
                    "cell_type": "code",
                    "source": [
                        'raise RuntimeError("Do not run this cell")\n',
                        "scores = [\n",
                        "    # Group, System, Recall, Accuracy\n",
                        '    ["ML", "Filter", 82.30, 75.0],\n',
                        '    ["None", "Unmodified", 99, None],\n',
                        "]\n",
                    ],
                }
            ]
        }
    )


def parse_notebook(text, table):
    lines = "".join(json.loads(text)["cells"][0]["source"]).splitlines()
    rows = {}
    for number, line in enumerate(lines[3:-1], 4):
        _, name, recall, accuracy = (
            c.strip(' "') for c in line.strip(" [],").split(",")
        )
        rows[number] = {
            "System": name,
            "Recall": recall,
            "Accuracy": None if accuracy == "None" else accuracy,
        }
    return benchmarks.TextTable(
        pointer="/cells/0/source",
        header=lines[2],
        delimiter=",",
        end="]",
        prefix="[",
        suffix="],",
        rows=rows,
        units={"Recall": "%", "Accuracy": "%"},
    )


def text_catalog(parse=parse_markdown, version="v1"):
    def collect():
        benchmarks.read_text(URL)
        yield table(
            parser="results",
            participants=benchmarks.Participants(
                key="System",
                kind={
                    "Quick": "pipeline",
                    "Careful": "pipeline",
                    "Filter": "tool",
                    "Unmodified": "baseline",
                },
                references=("Unmodified",),
            ),
            metrics={
                "Recall": benchmarks.Metric("%", True),
                "Accuracy": benchmarks.Metric("%", True),
            },
            means={"Mean": ("Recall", "Accuracy")},
        )

    return benchmarks.Catalog(
        tasks=TASKS,
        collectors={"lab": collect},
        parsers={"results": benchmarks.Parser(version, parse)},
    )


class TextTests(unittest.TestCase):
    def test_host_match_checks_every_input_of_a_text_mean(self):
        header = "System,Revision,Recall,Accuracy"
        text = header + '\n"Alpha","v1",92,84\nEND\n'

        def parse(text, table):
            return benchmarks.TextTable(
                header=header,
                delimiter=",",
                end="END",
                rows={
                    2: {
                        "System": "Alpha",
                        "Revision": "v1",
                        "Recall": "92",
                        "Accuracy": "84",
                    }
                },
                units={"Recall": "%", "Accuracy": "%"},
            )

        project = text_catalog(parse)

        def collect():
            (item,) = project.collectors["lab"]()
            yield replace(
                item,
                participants=benchmarks.Participants(
                    key="System", kind="model", version="Revision"
                ),
            )

        snapshot = check(
            replace(project, collectors={"lab": collect}), [capture(text)]
        )["snapshot"]
        evaluations = refresh.evaluations(snapshot)
        options = {
            "view": "participant",
            "reports": REPORTS,
            "deployment": "serverless",
            "metric": "Mean",
        }
        (row,) = rankings.leaderboard(evaluations=evaluations, **options)["ranked"]
        self.assertEqual(row["hosts"], [OFFER])
        mean = next(e for e in evaluations if e.metric == "Mean")
        mean.results[0].evidence["inputs"][1]["identity"] = []
        self.assertFalse(
            rankings.leaderboard(evaluations=evaluations, **options)["ranked"]
        )

    def test_blank_line_cannot_withdraw_a_row_still_in_the_capture(self):
        project = text_catalog()
        original = check(project, [capture(markdown())])["snapshot"]
        for gap in ("\r\n", "\r\n  \r\n"):
            with self.subTest(gap=gap):
                split = markdown().replace(BETA, gap + BETA)
                result = check(project, [capture(split)], original)
                self.assertEqual(status(result), "failed")
                self.assertFalse(result["report"]["sources"]["lab"]["removed"])
                self.assertEqual(result["snapshot"]["data"], original["data"])

        # An adjacent, separately headed table can have the same width.
        other = "| Year | 2025 | 2026 |\r\n" + RULE + "\r\n| Total | 30 | 32 |"
        shorter = markdown().replace(BETA + "\r\n", "").replace("More text", other)
        removed = check(project, [capture(shorter)], original)
        self.assertEqual(status(removed), "updated")
        (withdrawn,) = removed["snapshot"]["data"]["lab"]["withdrawn"]
        self.assertEqual(withdrawn["value"]["participant"]["name"], "Careful")

    def test_citations_use_physical_lines_and_exact_offsets(self):
        for mark in ("\u2028", "\x0c", "\x85"):
            with self.subTest(mark=mark):
                joined = markdown().replace(ALPHA + "\r\n", ALPHA + mark)
                self.assertEqual(
                    status(check(text_catalog(), [capture(joined)])), "failed"
                )
        for ending in ("\n", "\r", "\r\n"):
            with self.subTest(ending=ending):
                text = markdown().replace("\r\n", ending)
                result = check(text_catalog(), [capture(text)])
                rows = board(result["snapshot"], metric="Accuracy")["ranked"]
                for row in rows:
                    (citation,) = row["evidence"]
                    place = citation["location"]
                    self.assertEqual(
                        place["line"], 4 if row["participant"]["name"] == "Quick" else 5
                    )
                    self.assertEqual(
                        text[place["start"] : place["end"]], citation["quote"]
                    )
        # A newline completing the last data row is not a blank terminator.
        partial = markdown().removesuffix("\r\nMore text")
        self.assertEqual(status(check(text_catalog(), [capture(partial)])), "failed")

    def test_lazy_row_access_stays_in_the_parser_failure_and_replay_boundary(self):
        class DelayedRow(UserDict):
            def __getitem__(self, column):
                benchmarks.read_text(URL + "/other")
                return super().__getitem__(column)

        def deferred(text, table):
            parsed = parse_markdown(text, table)
            parsed.rows[4] = DelayedRow(parsed.rows[4])
            return parsed

        page = capture(markdown())
        initial = check(text_catalog(), [page])["snapshot"]
        with patch(
            "who_serves_what._sources._fetch", return_value=("untracked", None)
        ) as network:
            result = check(text_catalog(deferred), [page], initial)
            network.assert_not_called()
        self.assertEqual(status(result), "failed")
        self.assertEqual(result["snapshot"]["data"], initial["data"])

    def test_parser_cannot_fetch_an_extra_page_during_offline_replay(self):
        def broken(text, table):
            try:
                benchmarks.read_text(URL + "/other")
            except CollectionError:
                pass
            return parse_markdown(text, table)

        with patch(
            "who_serves_what._sources._fetch", return_value=("untracked", None)
        ) as network:
            result = check(text_catalog(broken), [capture(markdown())])
            network.assert_not_called()
            self.assertEqual(status(result), "failed")

    def test_markdown_corrections_and_exact_derived_scores_keep_separate_evidence(self):
        project = text_catalog()
        original = check(project, [capture(markdown())])["snapshot"]
        same = check(project, [capture(markdown(BETA, ALPHA))], original)
        self.assertEqual(status(same), "current")
        correction = markdown(BETA, ALPHA.replace("90.00", "96.40"))
        result = check(project, [capture(correction)], original)
        self.assertEqual(status(result), "updated")
        (change,) = result["report"]["sources"]["lab"]["corrected"]

        def recall(reading):
            return next(
                e for e in reading["evidence"] if e["location"]["metric"] == "Recall"
            )

        old, new = (recall(change[k]) for k in ("previous", "current"))
        self.assertEqual((old["quote"], new["quote"]), ("**90.00%**", "**96.40%**"))
        self.assertNotEqual(old["sha256"], new["sha256"])
        self.assertEqual(new["url"], URL)
        self.assertEqual(new["retrieved_at"], NOW)
        self.assertEqual(new["parser"], {"name": "results", "version": "v1"})
        place = new["location"]
        self.assertEqual((place["line"], place["column"], place["unit"]), (5, 2, "%"))
        self.assertEqual(correction[place["start"] : place["end"]], new["quote"])
        self.assertEqual(new["identity"][0]["quote"], "Quick")
        mean = board(result["snapshot"], metric="Mean")["ranked"][0]
        self.assertEqual(
            mean["score_bounds"], [list(Fraction("88.3").as_integer_ratio())] * 2
        )
        (derived,) = mean["evidence"]
        self.assertNotIn("quote", derived)
        self.assertEqual(derived["formula"], "arithmetic_mean")
        self.assertEqual(
            [e["quote"] for e in derived["inputs"]], ["**96.40%**", "80.2%"]
        )
        with TemporaryDirectory() as directory:
            refresh.save(result, directory)
            saved = refresh.captured(directory)
            self.assertEqual(saved[0]["parsers"], {"results": "v1"})
            with patch("who_serves_what._sources._fetch") as network:
                self.assertEqual(
                    refresh.run(original, catalog=project, replay=saved, now=LATER),
                    result,
                )
                unexpected = Mock()
                different = refresh.run(
                    original,
                    catalog=text_catalog(unexpected, version="v2"),
                    replay=saved,
                    now=LATER,
                )
                self.assertEqual(status(different), "failed")
                unexpected.assert_not_called()
                network.assert_not_called()
        held = check(text_catalog(version="v2"), [capture(markdown())], original)
        self.assertEqual(held["report"]["review"][0]["reason"], "method_changed")

    def test_notebook_pointer_and_characters_are_replayable_without_execution(self):
        body = notebook()
        project = text_catalog(parse_notebook)
        result = check(project, [capture(body)])
        self.assertEqual(status(result), "updated")
        rows = board(result["snapshot"], metric="Recall")
        (tool,) = rows["ranked"]
        self.assertEqual(tool["participant"]["kind"], "tool")
        self.assertEqual(rows["unranked"][0]["participant"]["kind"], "baseline")
        (cell,) = tool["evidence"]
        place = cell["location"]
        self.assertEqual(
            (place["pointer"], place["line"], place["column"]),
            ("/cells/0/source", 4, 3),
        )
        source = "".join(json.loads(body)["cells"][0]["source"])
        self.assertEqual(source[place["start"] : place["end"]], "82.30")
        self.assertEqual(cell["quote"], "82.30")
        self.assertEqual(cell["identity"][0]["quote"], '"Filter"')
        self.assertIsNone(
            board(result["snapshot"], metric="Mean")["unranked"][0]["score"]
        )
        with TemporaryDirectory() as directory:
            refresh.save(result, directory)
            replay = refresh.run(
                catalog=project, replay=refresh.captured(directory), now=NOW
            )
            self.assertEqual(replay, result)

    def test_embedded_delimiter_requires_explicit_verifiable_headings(self):
        body = notebook().replace("# Group,", "# Group, category,")

        def grouped(text, table):
            claims = parse_notebook(text, table)
            return replace(claims, header=tuple(claims.header.rsplit(",", 3)))

        self.assertEqual(
            status(check(text_catalog(parse_notebook), [capture(body)])), "failed"
        )
        result = check(text_catalog(grouped), [capture(body)])
        self.assertEqual(status(result), "updated")
        (row,) = board(result["snapshot"], metric="Recall")["ranked"]
        self.assertEqual(row["evidence"][0]["quote"], "82.30")

        def wrong(text, table):
            return replace(
                grouped(text, table),
                header=("# Group", " System", " Recall", " Accuracy"),
            )

        self.assertEqual(status(check(text_catalog(wrong), [capture(body)])), "failed")

    def test_parser_cannot_hide_a_data_row_as_a_divider_or_terminator(self):
        def hidden(text, table):
            claims = parse_markdown(text, table)
            del claims.rows[5]
            return replace(claims, end=BETA)

        def divider(text, table):
            claims = parse_markdown(markdown(), table)
            return replace(claims, divider=ALPHA, rows={4: claims.rows[5]})

        for callback, text in [
            (hidden, markdown()),
            (divider, markdown().replace(RULE + "\r\n", "")),
        ]:
            result = check(text_catalog(callback), [capture(text)])
            self.assertEqual(status(result), "failed")

    def test_incomplete_conflicting_ambiguous_or_failed_parses_cannot_withdraw(self):
        page = capture(markdown())
        original = check(text_catalog(), [page])["snapshot"]
        self.assertIn("lab", original["data"])

        def failed(text, table):
            raise RuntimeError("private failure detail")

        def bad(problem):
            def parse(text, table):
                claims = parse_markdown(text, table)
                if problem == "omitted":
                    del claims.rows[5]
                elif problem == "swapped":
                    claims.rows[4], claims.rows[5] = claims.rows[5], claims.rows[4]
                elif problem == "participant":
                    claims.rows[4]["System"] = "Careful"
                elif problem == "unit":
                    claims.units["Recall"] = "proportion"
                else:
                    claims.rows[4]["Recall"] = problem
                return claims

            return parse

        for parser, body in (
            (failed, page),
            *(
                (bad(problem), page)
                for problem in (
                    "omitted",
                    "swapped",
                    "participant",
                    "unit",
                    "91.00",
                    "90.0",
                )
            ),
            (parse_markdown, capture(markdown().split(BETA)[0])),
            (parse_markdown, capture(markdown().replace(RULE, "---"))),
            (parse_markdown, capture(markdown() + "\n" + markdown())),
            (parse_markdown, {"url": URL, "error": "incomplete read"}),
        ):
            result = check(text_catalog(parser), [body], original)
            self.assertEqual(status(result), "failed")
            self.assertEqual(result["snapshot"]["data"], original["data"])
            self.assertFalse(result["report"]["sources"]["lab"]["removed"])
            self.assertNotIn("private failure detail", json.dumps(result))

    def test_equal_scores_cannot_swap_citations_after_parsing(self):
        extract = refresh._measurements

        def swapped(*args, **kwargs):
            result = extract(*args, **kwargs)
            a, b = result[0]
            a["evidence"][1]["location"] = deepcopy(b["evidence"][1]["location"])
            return result

        with patch.object(refresh, "_measurements", swapped):
            result = check(
                text_catalog(), [capture(markdown(ALPHA.replace("**", ""), BETA))]
            )
            self.assertEqual(status(result), "failed")
            self.assertFalse(result["snapshot"]["data"])


if __name__ == "__main__":
    unittest.main()
