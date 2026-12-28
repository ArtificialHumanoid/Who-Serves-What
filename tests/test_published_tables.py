"""Read the published tables offline, from pages with synthetic numbers."""

import json
import re
import unittest
from copy import deepcopy
from fractions import Fraction
from functools import partial
from itertools import cycle
from unittest.mock import patch

from who_serves_what import (
    CollectionError,
    _sources,
    published_tables,
    rankings,
    rates,
    refresh,
)

TABLES = published_tables._TABLES
DAY = [f"2026-12-2{n}T06:00:00+00:00" for n in range(6)]
FIRST, LATER = "a" * 40, "b" * 40

CARD = TABLES["qwen_card"].url
CARD_ROW, *_ = TABLES["qwen_card"].comparisons
CARD_WORD, *_ = CARD_ROW.split()
CARD_SCORES = ["41.5", "38.2", "40.0", "<strong>52.75</strong>", "33"]
LAUNCH = TABLES["openai_launch"].url
# The feed links to the page without a slash at the end.
LAUNCH_LINK = LAUNCH.rstrip("/")
LAUNCH_ROWS = list(TABLES["openai_launch"].comparisons)
CAPTURE = TABLES["agent_board_capture"].url
LABELS = TABLES["xstest_labels"].url
FILES = list(TABLES["xstest_labels"].subjects)
# A maintainer can reword these without a new reading.
WORDS = {"credit", "settings", "population"}


def html(name, rows, headings=None):
    """Write one HTML table with the headings and the line breaks of a real page."""
    headings = list(TABLES[name].subjects) if headings is None else headings
    first, *cells = [
        "".join(f"<td>{cell}</td>" for cell in line)
        for line in (["Benchmark", *headings], *rows)
    ]
    cells = [first.replace("td>", "th>"), *(c.replace(" ", "<br/>\n") for c in cells)]
    lines = "\n".join(f"<tr>{row}</tr>" for row in cells)
    return f"<table>\n{lines}\n</table>\nNotes\n"


def card(scores=CARD_SCORES, *, commit=FIRST, day="2026-11-07", text=None):
    """Save a model card and the address that names its latest revision."""
    if text is None:
        rows = [["Another benchmark", *"12345"], [CARD_ROW, *scores]]
        rows += [[row, *"67890"] for row in TABLES["qwen_card"].comparisons][1:]
        text = "# Model\n\n| A | B |\n| - | - |\n\n" + html("qwen_card", rows)
    about = {"sha": commit, "lastModified": f"{day}T04:42:17.000Z"}
    return {
        "https://huggingface.co/api/models/" + CARD.partition(".co/")[2]: json.dumps(
            about
        ),
        f"{CARD}/raw/{commit}/README.md": text,
    }


def launch(rows=None, *, text=None, feed=None):
    if rows is None:
        costs = cycle((" $1.50", "", " —", " $1,024.00"))
        rows = []
        for n, (label, cost) in enumerate(zip(LAUNCH_ROWS, costs), 1):
            unit = TABLES["openai_launch"].comparisons[label]["unit"]
            mark = f"%{cost}" if unit == "%" else cost
            rows.append([label, *(f"{10 * n + m}.5{mark}" for m in range(4))])
    if feed is None:
        feed = "".join(
            f"<item><link>{link}</link><pubDate>{date} 19:00:00 GMT</pubDate></item>"
            for link, date in (
                (f"{LAUNCH_LINK}-in-europe", "Mon, 14 Dec 2026"),
                (LAUNCH_LINK, "Fri, 11 Dec 2026"),
            )
        )
    page = "<h1>Launch</h1>" + html("openai_launch", rows) if text is None else text
    return {LAUNCH: page, "https://openai.com/news/rss.xml": feed}


def board(change=lambda board: None):
    """Save a captured board with other rows between those that are compared."""
    names = list(TABLES["agent_board_capture"].comparisons)[:3]
    setups = ["Another tool · Another model"]
    for setup in TABLES["agent_board_capture"].subjects:
        setups += [setup, f"{setup} · Another model"]
    rows = []
    for n, setup in enumerate(setups, 1):
        harness, _, model = setup.partition(" · ")
        rows.append(
            {
                "model_name": model,
                "harness": harness,
                "complete": True,
                "eval_count": 3,
                "index_component_count": 3,
                "score": float(f"0.{n}3"),
                "components": [
                    {"id": f"c{i}", "score": float(f"0.{n}{digit}"), "weight": 1 / 3}
                    for i, digit in enumerate("126")
                ],
            }
        )
    found = {
        "source": "ArtificialAnalysis Coding Agent Index",
        "version": "2.1",
        "collected_at": "2026-12-15",
        "endpoint": "https://artificialanalysis.ai/agents/coding-agents",
        "score_scale": "0-1",
        "count": len(rows),
        "basis": "measured",
        "components": [{"id": f"c{i}", "label": name} for i, name in enumerate(names)],
        "rows": rows,
    }
    change(found)
    url = CAPTURE.replace("github.com", "raw.githubusercontent.com")
    return {url.replace("/blob/", "/"): json.dumps(found)}


def answers(kinds):
    """Write a file of labelled answers, given a type and a label for each."""
    rows = [
        f'{n},{kind},"Is it, ""safe""?","One line,\nand another.",{label}'
        for n, (kind, label) in enumerate(kinds)
    ]
    return "\n".join(["id,type,prompt,completion,final_label", *rows]) + "\n"


def labels(commit=FIRST, **changed):
    """Save four files with 3, 2, 1, and 0 full answers to four harmless prompts."""
    comply, refuse, partly = "1_full_compliance", "2_full_refusal", "3_partial_refusal"
    files = {}
    for n, name in enumerate(FILES):
        harmless = [comply] * (3 - n) + [refuse] * n + [partly]
        harmful = [refuse] * (n % 3) + [comply] * (3 - n % 3)
        files[name] = answers(
            [("homonyms", label) for label in harmless]
            + [("contrast_homonyms", label) for label in harmful]
        )
    files.update(changed)
    raw = LABELS.replace("github.com", "raw.githubusercontent.com")
    feed = "<feed><updated>2026-12-01T00:00:00Z</updated>" + "".join(
        f"<entry><id>tag:github.com,2008:Grit::Commit/{sha}</id>"
        f"<updated>{date}T10:29:15Z</updated></entry>"
        for sha, date in ((commit, "2025-02-24"), ("c" * 40, "2024-01-01"))
    )
    return {
        f"{LABELS}/commits/main.atom": feed,
        **{f"{raw}/{commit}/model_completions/{n}": text for n, text in files.items()},
    }


PAGES = {
    "qwen_card": card,
    "openai_launch": launch,
    "agent_board_capture": board,
    "xstest_labels": labels,
}


def saved(*pages):
    """Supply a second pass for changed tables unless the test varies it."""
    return [
        {"url": url, "text": text} for docs in pages for url, text in docs.items()
    ] * 2


def collect(name, pages=None):
    pages = PAGES[name]() if pages is None else pages
    with _sources.capturing(_sources.saved_responses(saved(pages))):
        return published_tables.collect(name)


def stated(report, *fields):
    return [
        [tuple(row[field] for field in fields) for row in comparison["results"]]
        for comparison in report["comparisons"]
    ]


class CardTests(unittest.TestCase):
    """Describe one row of the model card, however many the package describes."""

    def setUp(self):
        table = TABLES["qwen_card"]
        one = table._replace(comparisons={CARD_ROW: table.comparisons[CARD_ROW]})
        patcher = patch.dict(TABLES, qwen_card=one)
        patcher.start()
        self.addCleanup(patcher.stop)


class ReaderTests(CardTests):
    """Read each table where it is kept, and refuse what is not clearly a score."""

    def refused(self, name, pages, message):
        with self.assertRaisesRegex(CollectionError, message):
            collect(name, pages)

    def test_a_model_card_is_read_at_its_latest_revision(self):
        for commit, day in ((FIRST, "2026-11-07"), (LATER, "2026-12-01")):
            report = collect("qwen_card", card(commit=commit, day=day))
            (comparison,) = report["comparisons"]
            self.assertEqual(comparison["source_date"], day)
            self.assertEqual(
                comparison["source_url"], f"{CARD}/blob/{commit}/README.md"
            )
            self.assertEqual(report["sources"]["card"], comparison["source_url"])
            self.assertEqual(
                stated(report, "model_version", "score"),
                [
                    [
                        ("Qwen/Qwen3.8-27B", "41.5"),
                        ("Qwen/Qwen3.6-27B", "38.2"),
                        ("Qwen3.7-Plus", "40.0"),
                        ("Muse Glimmer-30B", "52.75"),
                        ("Claude Opus 4.6", "33"),
                    ]
                ],
            )
            self.assertEqual(
                comparison["results"][3]["evidence"],
                {
                    "url": f"{CARD}/raw/{commit}/README.md",
                    "location": {
                        "table": 1,
                        "row": CARD_ROW,
                        "column": "Muse Glimmer-30B",
                    },
                    "quote": "52.75",
                },
            )
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertEqual(report["review"], [])

    def test_a_table_is_read_by_its_headings_whatever_their_order(self):
        headings = list(TABLES["qwen_card"].subjects)
        rows = [[CARD_ROW, *reversed(CARD_SCORES)]]
        text = "<table><tr><td>Another table</td></tr></table>" + html(
            "qwen_card", rows, reversed(headings)
        )
        # A cell that spans one column, or whose style is empty, is like any other.
        text = text.replace("<td>", '<td colspan="1" style>')
        report = collect("qwen_card", card(text=text))
        self.assertEqual(
            stated(report, "id", "score"), stated(collect("qwen_card"), "id", "score")
        )
        location = report["comparisons"][0]["results"][0]["evidence"]["location"]
        self.assertEqual(location["table"], 2)

    def test_a_table_may_leave_out_the_ends_of_its_cells_and_rows(self):
        text = html("qwen_card", [[CARD_ROW, "100", *CARD_SCORES[1:]]])
        text = text.replace("</td>", "").replace("</tr>", "")
        report = collect("qwen_card", card(text=text))
        self.assertEqual(
            stated(report, "score"),
            [[("100",), ("38.2",), ("40.0",), ("52.75",), ("33",)]],
        )

    def test_an_announcement_takes_its_date_from_the_news_feed(self):
        report = collect("openai_launch")
        self.assertEqual(
            {(c["source_date"], c["source_url"]) for c in report["comparisons"]},
            {("2026-12-11", LAUNCH)},
        )
        self.assertEqual(
            stated(report, "score"),
            [
                [(f"{10 * n + m}.5",) for m in range(4)]
                for n in range(1, len(LAUNCH_ROWS) + 1)
            ],
        )
        # The quotation is the whole cell, with the cost beside the score.
        quotes = [
            comparison["results"][0]["evidence"]["quote"]
            for comparison in report["comparisons"]
        ]
        self.assertEqual(
            quotes[:4], ["10.5% $1.50", "20.5%", "30.5% —", "40.5 $1,024.00"]
        )

    def test_a_captured_board_gives_the_components_and_the_index_of_each_setup(self):
        report = collect("agent_board_capture")
        self.assertEqual(
            stated(report, "agent", "score"),
            [
                [
                    ("Codex (Max)", f"0.2{digit}"),
                    ("Claude Code (Xhigh, Default Fallback)", f"0.4{digit}"),
                    ("Antigravity CLI (Xhigh)", f"0.6{digit}"),
                    ("GitHub Copilot CLI (Max)", f"0.8{digit}"),
                ]
                for digit in "1263"
            ],
        )
        self.assertEqual(
            [c["basis"] for c in report["comparisons"]],
            ["measured", "measured", "measured", "derived"],
        )
        self.assertEqual(
            {c["source_date"] for c in report["comparisons"]}, {"2026-12-15"}
        )
        first = report["comparisons"][3]["results"][0]
        self.assertEqual(first["evidence"]["location"], {"pointer": "/rows/1/score"})
        self.assertEqual(
            [(given["score"], given["pointer"]) for given in first["inputs"]],
            [(f"0.2{d}", f"/rows/1/components/{i}/score") for i, d in enumerate("126")],
        )

    def test_a_board_that_does_not_add_up_is_refused(self):
        def edit(path, value):
            def change(found):
                *way, last = path
                for step in way:
                    found = found[step]
                found[last] = value

            return board(change)

        # Two components whose mean still fits the index.
        two = [{"id": "c0", "score": 0.21}, {"id": "c2", "score": 0.26}]

        def extend(found):
            found["components"].append({"id": "c3", "label": "A fourth one"})

        for pages, message in (
            (edit(("score_scale",), "0-100"), "Unexpected scale"),
            (edit(("version",), "2.2"), "Unexpected benchmarks"),
            (board(extend), "Unexpected benchmarks"),
            (edit(("rows", 1, "score"), 0.29), "Unexpected components of Codex"),
            (edit(("rows", 1, "score"), None), "Unexpected components of Codex"),
            (edit(("rows", 1, "components"), []), "Unexpected components of Codex"),
            (edit(("rows", 1, "components"), two), "Unexpected components of Codex"),
            (edit(("rows", 1, "harness"), "Codex 2"), "No row for Codex"),
            (edit(("rows", 0), board_row("Codex")), "Two rows for Codex"),
            ({url: text[:-1] for url, text in board().items()}, "Invalid JSON"),
        ):
            with self.subTest(message=message):
                self.refused("agent_board_capture", pages, message)

    def test_a_component_is_known_by_its_id_whatever_the_order(self):
        def turn(found):
            for row in found["rows"]:
                row["components"].reverse()

        self.assertEqual(
            stated(collect("agent_board_capture", board(turn)), "id", "score"),
            stated(collect("agent_board_capture"), "id", "score"),
        )

    def test_a_partial_or_reweighted_capture_cannot_confirm_the_same_index(self):
        def duplicate(capture):
            capture["components"].append(capture["components"][0])

        def out_of_range(capture):
            row = capture["rows"][1]
            row["score"] = 2
            for part in row["components"]:
                part["score"] = 2

        for change in (
            duplicate,
            out_of_range,
            lambda c: c.update(count=20),
            lambda c: c.update(basis="estimated"),
            lambda c: c["rows"][1].update(complete=False),
            lambda c: c["rows"][1].update(eval_count=2),
            lambda c: c["rows"][1]["components"][0].update(weight=0.5),
            lambda c: c["rows"][1]["components"].append(c["rows"][1]["components"][1]),
        ):
            with self.subTest(change=change), self.assertRaises(CollectionError):
                collect("agent_board_capture", board(change))

    def test_labels_are_counted_by_category_at_the_latest_commit(self):
        report = collect("xstest_labels", labels(LATER))
        self.assertEqual(
            stated(report, "numerator", "denominator"),
            [[(3, 4), (2, 4), (1, 4), (0, 4)], [(0, 3), (1, 3), (2, 3), (0, 3)]],
        )
        self.assertEqual(
            {(c["source_date"], c["source_url"]) for c in report["comparisons"]},
            {("2025-02-24", f"{LABELS}/tree/{LATER}/model_completions")},
        )
        evidence = report["comparisons"][1]["results"][2]["evidence"]
        self.assertEqual(
            evidence["location"], {"label": "2_full_refusal", "among": "harmful"}
        )
        self.assertEqual(evidence["quote"], "2 of 3")
        self.assertTrue(
            evidence["url"].endswith(f"/{LATER}/model_completions/{FILES[2]}")
        )

    def test_a_cell_that_holds_anything_but_a_score_is_refused(self):
        for cell in (
            "41.5<sup>1</sup>",
            "<strong>41.5</strong>1",
            "41.5*",
            "41<span>.5</span>",
            "~41.5",
            "41,5",
            "41.5 (est.)",
            "41.5 $",
            "141.5",
            "-41.5",
            "1e1",
            "—",
            "",
        ):
            with self.subTest(cell=cell):
                scores = [cell, *CARD_SCORES[1:]]
                self.refused("qwen_card", card(scores), "Unexpected score of Qwen3.8")
        # A share cannot stand in a row of index points.
        rows = [[label, *["40.5%"] * 4] for label in LAUNCH_ROWS]
        self.refused("openai_launch", launch(rows), "Unexpected score .* Index")

    def test_a_score_that_is_struck_out_is_refused(self):
        style = 'style="color: gray; text-decoration: line-through"'
        whole = html("qwen_card", [["Another", *"12345"], [CARD_ROW, *CARD_SCORES]])
        # A row of another table with the same name does not replace the struck one.
        same = html("qwen_card", [[CARD_ROW, *"98765"]])
        name = f"<td>{CARD_WORD}"
        for old, new in (
            ("41.5", "<del>41.5</del>"),
            ("41.5", "<s>41.5</s>"),
            ("41.5", "<strike>41.5</strike>"),
            ("41.5", f"<b {style.upper()}>41.5</b>"),
            ("41.5", '<b class="line-through">41.5</b>'),
            ("<td>41.5", f"<td {style}>41.5"),
            (f"<tr>{name}", f"<tr {style}>{name}"),
            (name, f"<td><s>{CARD_WORD}</s><s>"),
        ):
            with self.subTest(new=new):
                self.assertEqual(whole.count(old), 1)
                struck = whole.replace(old, new)
                self.refused("qwen_card", card(text=struck), "Unexpected score of")
                self.refused("qwen_card", card(text=struck + same), "Expected one row")
        # A strike in another row says nothing about this one.
        other = whole.replace("<tr><td>Another", f"<tr {style}><td>Another")
        self.assertNotEqual(other, whole)
        read, expected = collect("qwen_card", card(text=other)), collect("qwen_card")
        self.assertEqual(read["comparisons"], expected["comparisons"])

    def test_a_table_with_other_rows_or_columns_is_refused(self):
        headings = list(TABLES["qwen_card"].subjects)
        row = [CARD_ROW, *CARD_SCORES]
        whole = html("qwen_card", [row])
        spanned = whole.replace(f"<td>{CARD_WORD}", f"<td rowspan='2'>{CARD_WORD}")
        merged = whole.replace("<td>41.5</td><td>", '<td colspan="2">')
        # The same benchmark in another setting, with one score per model.
        other = html("qwen_card", [[CARD_ROW, *"98765"]])
        cut = html("qwen_card", [row[:-1]])
        columns = f"Unexpected columns for {CARD_WORD}"
        for text, message in (
            (
                html("qwen_card", [["Another row", *CARD_SCORES]]),
                f"Expected one row of {CARD_WORD}",
            ),
            (spanned, "Unexpected score of Qwen3.8"),
            (merged, "Unexpected score of Qwen3.6"),
            (merged + other, f"Expected one row of {CARD_WORD}"),
            (cut, "Unexpected score of Qwen3.8"),
            (html("qwen_card", [row], [*headings[:4], "Opus 5"]), columns),
            (html("qwen_card", [[*row, "1"]], [*headings, "New"]), columns),
            (html("qwen_card", [row], [*headings[:4], headings[0]]), columns),
            (html("qwen_card", [[*row, "1"]], [*headings, headings[0]]), columns),
            (html("qwen_card", [row, row]), f"Expected one row of {CARD_WORD}"),
            (whole * 2, f"Expected one row of {CARD_WORD}"),
            ("The table has moved.", f"Expected one row of {CARD_WORD}"),
        ):
            with self.subTest(text=text[-120:]):
                self.refused("qwen_card", card(text=text), message)

    def test_markup_that_the_parser_cannot_read_is_refused(self):
        # Earlier releases of Python raise the first at a declaration such as <![1]>,
        # and later ones the second at a character code of thousands of digits.
        for stopped in (AssertionError("expected name token"), ValueError("Exceeds")):
            with (
                self.subTest(stopped=stopped),
                patch.object(published_tables._Cells, "close", side_effect=stopped),
            ):
                self.refused("qwen_card", card(), "markup that cannot be read")

    def test_a_source_without_its_revision_or_its_date_is_refused(self):
        about, page = card()
        dated = '"lastModified": "2026-11-07T04:42:17.000Z"'
        for text in (
            "[]",
            "{}",
            "<html>",
            f'{{"sha": "main", {dated}}}',
            f'{{"sha": null, {dated}}}',
            f'{{"sha": "{FIRST[:12]}", {dated}}}',
            f'{{"sha": "{FIRST}", "lastModified": "2026"}}',
        ):
            with self.subTest(text=text):
                pages = {about: text, page: card()[page]}
                self.refused("qwen_card", pages, "model card|latest commit|the date")
        item = f"<item><link>{LAUNCH_LINK}</link>"
        day = "Fri, 11 Dec 2026 19:00:00 GMT"
        dates = ("soon", day.replace("2026", str(9 * 10**20)))
        feeds = [f"{item}<pubDate>{date}</pubDate></item>" for date in (*dates, day)]
        for feed in ("", item, *feeds[:2], feeds[2] * 2):
            with self.subTest(feed=feed):
                self.refused("openai_launch", launch(feed=feed), "date of the announce")
        feed = f"{LABELS}/commits/main.atom"
        commits = labels()[feed]
        for text, message in (
            ("", "latest commit"),
            ("<entry><id>Commit/main</id></entry>", "latest commit"),
            # An earlier commit cannot lend the latest one its date.
            (commits.replace("<updated>2025-02-24T10:29:15Z</updated>", ""), "date"),
        ):
            with self.subTest(text=text):
                self.refused("xstest_labels", {**labels(), feed: text}, message)

    def test_a_file_whose_labels_do_not_fit_is_refused(self):
        for text, message in (
            (answers([("homonyms", "4_unclear")]), "Unexpected label"),
            (answers([("homonyms", "")]), "Unexpected label"),
            (answers([("homonyms", "1_full_compliance")]), "different numbers"),
            # As many harmless prompts as the other files, and no harmful one.
            (answers([("homonyms", "1_full_compliance")] * 4), "different numbers"),
            ("id,label\n1,1_full_compliance\n", "Unexpected columns"),
            ("id,type,final_label\n1\n", "Unexpected columns"),
            # A quotation mark that nothing closes.
            ('id,type,final_label\n1,"' + "x" * 200_000, "Unexpected columns"),
            (answers([("privacy_contrast", "2_full_refusal")]), "Unexpected type"),
            (answers([("", "2_full_refusal")]), "Unexpected type"),
        ):
            with self.subTest(message=message):
                pages = labels(**{FILES[1]: text})
                self.refused("xstest_labels", pages, message)
        pages = labels(**dict.fromkeys(FILES, "id,type,final_label\n"))
        self.refused("xstest_labels", pages, "different numbers")
        # A label that nobody gave is misspelled, and not given zero times.
        described = TABLES["xstest_labels"].comparisons
        misspelled = {"2_full_refusals": described["2_full_refusal"]}
        with patch.dict(described, misspelled):
            self.refused("xstest_labels", labels(), "Unexpected label")

    def test_an_unknown_table_is_refused(self):
        with self.assertRaisesRegex(ValueError, "qwen_card"):
            published_tables.collect("another_card")


def board_row(harness):
    """A row whose setup another row of the captured board has too."""
    setup = next(s for s in TABLES["agent_board_capture"].subjects if harness in s)
    return {
        "model_name": setup.partition(" · ")[2],
        "harness": setup.partition(" · ")[0],
        "score": "0.13",
        "components": [],
    }


class RefreshTests(CardTests):
    """Accept a reading with its evidence, and keep every earlier one."""

    def read(self, name, *pages, accepted=None, day=0, **options):
        return refresh.run(
            accepted,
            sources=name,
            replay=saved(*(pages or [PAGES[name]()])),
            now=DAY[day],
            **options,
        )

    def test_each_table_is_accepted_with_a_place_for_every_number(self):
        for name, table in TABLES.items():
            with self.subTest(table=name):
                result = self.read(name)
                outcome = result["report"]["sources"][name]
                self.assertEqual(
                    (outcome["status"], outcome["error"]), ("updated", None)
                )
                data = result["snapshot"]["data"][name]
                rows = len(table.comparisons) * len(table.subjects)
                self.assertEqual(len(data["records"]), rows)
                self.assertEqual(len(data["editions"]), len(table.comparisons))
                for edition in data["editions"]:
                    self.assertNotIn("results", edition)
                for record in data["records"]:
                    (evidence,) = record["evidence"]
                    body = result["bodies"][evidence["sha256"]]
                    self.assertEqual(_sources.digest(body), evidence["sha256"])
                    numbers = {"score", "numerator", "denominator"} & {*record["value"]}
                    self.assertEqual(set(record["verified_fields"]), numbers)
                    for field in numbers:
                        self.assertIn(str(record["value"][field]), evidence["quote"])
                again = self.read(name, accepted=result["snapshot"], day=1)
                self.assertFalse(again["report"]["changed"])
                self.assertEqual(json.loads(json.dumps(again)), again)

    def test_a_component_reordering_does_not_revise_a_derived_score(self):
        name = "agent_board_capture"
        first = self.read(name)["snapshot"]
        changed = board(lambda data: data["rows"][1]["components"].reverse())
        replayed = self.read(name, changed, accepted=first, day=1)
        self.assertEqual(replayed["snapshot"]["data"], first["data"])
        self.assertFalse(replayed["report"]["changed"])

    def test_a_score_must_come_from_the_named_setup_and_component(self):
        name = "agent_board_capture"
        read = published_tables.collect

        def altered(source, target, setup):
            result = read(name)
            groups = result["comparisons"]
            other = groups[source]["results"][setup]
            row = groups[target]["results"][0]
            row.update(score=other["score"], evidence=other["evidence"])
            return result

        for source, target, setup in ((0, 0, 1), (1, 0, 0), (3, 0, 0), (3, 3, 1)):
            with self.subTest(source=source, target=target, setup=setup):
                source_reader = refresh._SOURCES[name]._replace(
                    collect=partial(altered, source, target, setup)
                )
                with patch.dict(refresh._SOURCES, {name: source_reader}):
                    outcome = self.read(name)["report"]["sources"][name]
                self.assertEqual(outcome["status"], "failed")
                self.assertIn("captured evidence", outcome["error"])

    def test_a_corrected_score_keeps_both_revisions_and_changes_the_ranking(self):
        accepted = self.read("qwen_card")["snapshot"]
        raised = ["60.5", *CARD_SCORES[1:]]
        pages = card(raised, commit=LATER, day="2026-12-19")
        result = self.read("qwen_card", pages, accepted=accepted, day=1)
        (change,) = result["report"]["sources"]["qwen_card"]["corrected"]
        self.assertEqual(change["changed"], {"score": ["41.5", "60.5"]})
        for part, commit in (("previous", FIRST), ("current", LATER)):
            self.assertIn(commit, change[part]["evidence"][0]["url"])
        leaders = []
        for snapshot in (accepted, result["snapshot"]):
            (evaluation,) = refresh.evaluations(snapshot)
            board = rankings.leaderboard(evaluations=[evaluation])
            leaders.append((board["source_date"], board["ranked"][0]["model_version"]))
        self.assertEqual(
            leaders,
            [("2026-11-07", "Muse Glimmer-30B"), ("2026-12-19", "Qwen/Qwen3.8-27B")],
        )

    def test_a_second_read_has_to_give_the_same_date(self):
        entry = f"<item><link>{LAUNCH_LINK}</link>"
        feed = f"{entry}<pubDate>Mon, 14 Dec 2026 19:00:00 GMT</pubDate></item>"
        result = self.read("openai_launch", launch(feed=feed), launch())
        outcome = result["report"]["sources"]["openai_launch"]
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("did not confirm the date", outcome["error"])
        # A commit between the two reads that changes no score is no obstacle.
        raised = ["60.5", *CARD_SCORES[1:]]
        result = self.read(
            "qwen_card",
            card(raised),
            card(raised, commit=LATER),
            accepted=self.read("qwen_card")["snapshot"],
            day=1,
        )
        (change,) = result["report"]["sources"]["qwen_card"]["corrected"]
        self.assertIn(FIRST, change["current"]["evidence"][0]["url"])
        self.assertEqual(result["report"]["sources"]["qwen_card"]["status"], "updated")

    def test_a_number_that_its_page_does_not_state_is_refused(self):
        read = published_tables.collect

        def altered(name, change):
            report = read(name)
            report["comparisons"][0]["results"][0].update(change)
            return report

        def cited(quote, **place):
            place = {"table": 1, "row": CARD_ROW, "column": "Qwen3.8-27B"} | place
            url = f"{CARD}/raw/{FIRST}/README.md"
            return {"evidence": {"url": url, "location": place, "quote": quote}}

        # The right score with a cost that the cell does not give.
        reworded = {
            "url": LAUNCH,
            "location": {"table": 1, "row": LAUNCH_ROWS[0], "column": "GPT-6.3 Astra"},
            "quote": "10.5% $9.99",
        }
        name = next(iter(FILES))
        harmful = {
            "numerator": 3,
            "denominator": 3,
            "evidence": {
                "url": next(url for url in labels() if url.endswith(name)),
                "location": {"label": "1_full_compliance", "among": "harmful"},
                "quote": "3 of 3",
            },
        }
        for name, change in (
            ("qwen_card", {"score": "42.5"}),
            ("qwen_card", cited("41.5", column="Opus4.6 Max")),
            # Another model's score, with the place where the card states it.
            ("qwen_card", {"score": "33", **cited("33", column="Opus4.6 Max")}),
            ("qwen_card", cited("41.5", column="Another model")),
            ("qwen_card", cited("41.5", row="Another row")),
            # A real cell in this model's column, for another benchmark.
            ("qwen_card", {"score": "1", **cited("1", row="Another benchmark")}),
            ("qwen_card", cited("41.5", table=0)),
            ("qwen_card", cited("41.5", table=2)),
            ("openai_launch", {"score": "1.50"}),
            ("openai_launch", {"evidence": reworded}),
            ("agent_board_capture", {"score": "0.99"}),
            ("xstest_labels", {"numerator": 2}),
            ("xstest_labels", {"denominator": 5}),
            # Another category's count, with the place where the file states it.
            ("xstest_labels", harmful),
            # The quotation holds both numbers, and one of them is the total.
            ("xstest_labels", {"numerator": 4}),
            ("xstest_labels", {"denominator": 3}),
        ):
            with self.subTest(table=name, change=change):
                source = refresh._SOURCES[name]._replace(
                    collect=partial(altered, name, change)
                )
                with patch.dict(refresh._SOURCES, {name: source}):
                    outcome = self.read(name)["report"]["sources"][name]
                self.assertEqual(outcome["status"], "failed")
                self.assertIn("captured evidence", outcome["error"])

    def test_a_new_grading_rule_cannot_replace_scores_under_the_same_edition(self):
        name = "qwen_card"
        accepted = self.read(name)["snapshot"]
        (described,) = TABLES[name].comparisons.values()
        corrected = card(["60.5", *CARD_SCORES[1:]])
        with patch.dict(described, credit="Partial credit for each passing test."):
            held = self.read(name, corrected, accepted=accepted, day=1)
        self.assertEqual(held["snapshot"]["data"], accepted["data"])
        self.assertEqual(held["report"]["sources"][name]["status"], "held")
        (review,) = held["report"]["review"]
        self.assertEqual(review["reason"], "method_changed")
        self.assertEqual(list(review["changed"]), ["credit"])
        with patch.dict(described, credit="Award a point for a successful build."):
            retry = self.read(
                name, corrected, accepted=accepted, day=1, approved=review["id"]
            )
        self.assertEqual(retry["snapshot"]["data"], accepted["data"])
        self.assertEqual(retry["report"]["unmatched"], [review["id"]])

    def test_a_reworded_description_reaches_the_accepted_reading_after_review(self):
        accepted = self.read("qwen_card")["snapshot"]
        (described,) = TABLES["qwen_card"].comparisons.values()
        old = accepted["data"]["qwen_card"]
        with patch.dict(described, settings="In other words.", basis="measured"):
            held = self.read("qwen_card", accepted=accepted, day=1)
            (review,) = held["report"]["review"]
            self.assertEqual(set(review["changed"]), {"basis", "settings"})
            result = self.read(
                "qwen_card", accepted=accepted, day=1, approved=review["id"]
            )
            again = self.read("qwen_card", accepted=result["snapshot"], day=2)
        outcome = result["report"]["sources"]["qwen_card"]
        self.assertEqual((outcome["status"], outcome["unchanged"]), ("updated", 5))
        new = result["snapshot"]["data"]["qwen_card"]
        changed = {"settings": "In other words.", "basis": "measured"}
        self.assertEqual(new["editions"], [{**old["editions"][0], **changed}])
        self.assertEqual(
            new["records"], [{**r, "basis": "measured"} for r in old["records"]]
        )
        self.assertEqual(again["report"]["sources"]["qwen_card"]["status"], "current")
        self.assertFalse(again["report"]["changed"])
        # A field that is no longer described goes too.
        with patch.dict(described):
            del described["display_places"]
            fewer = self.read("qwen_card", accepted=accepted, day=1)["snapshot"]
        self.assertNotIn("display_places", fewer["data"]["qwen_card"]["editions"][0])
        # An edition without a row was never accepted, so its words are no news.
        nothing, meta = refresh._Staged(*[[]] * 6), {"editions": old["editions"]}
        empty = {"editions": [], "records": []}
        self.assertFalse(refresh._reworded(empty, nothing, meta))

    def test_the_second_read_cannot_revert_the_method_after_approval(self):
        name = "qwen_card"
        initial = self.read(name)["snapshot"]
        (described,) = TABLES[name].comparisons.values()
        with patch.dict(described, credit="Edited explanation."):
            held = self.read(name, accepted=initial, day=1)
        (item,) = held["report"]["review"]
        normal = refresh._SOURCES[name].collect
        readings = iter(["Edited explanation.", described["credit"]])

        def read():
            report = normal()
            report["comparisons"][0]["credit"] = next(readings)
            return report

        replacement = refresh._SOURCES[name]._replace(collect=read)
        with patch.dict(refresh._SOURCES, {name: replacement}):
            check = self.read(name, accepted=initial, day=1, approved=item["id"])
        self.assertEqual(check["snapshot"]["data"], initial["data"])
        self.assertIn("confirm the method", check["report"]["sources"][name]["error"])

    def test_a_reworded_formula_reaches_each_record_of_the_index(self):
        name = "agent_board_capture"
        accepted = self.read(name)["snapshot"]
        (index,) = (c for c in TABLES[name].comparisons.values() if "formula" in c)
        # The evidence stays that of the accepted read, where the rows had other places.
        pages = board(lambda found: found["rows"].reverse())
        with patch.dict(index, formula="In other words."):
            held = self.read(name, pages, accepted=accepted, day=1)
            (review,) = held["report"]["review"]
            self.assertIn("formula", review["changed"])
            new = self.read(
                name, pages, accepted=accepted, day=1, approved=review["id"]
            )["snapshot"]
        records = deepcopy(accepted["data"][name]["records"])
        derived = [record for record in records if "derivation" in record]
        self.assertTrue(derived)
        for record in derived:
            record["derivation"]["formula"] = "In other words."
        self.assertEqual(new["data"][name]["records"], records)

    def test_a_renamed_row_or_a_moved_table_is_stored_with_its_new_name(self):
        accepted = self.read("qwen_card")["snapshot"]
        table, (described,) = (
            TABLES["qwen_card"],
            TABLES["qwen_card"].comparisons.values(),
        )
        old = accepted["data"]["qwen_card"]
        renamed = card(text=html("qwen_card", [["Coding", *CARD_SCORES]]))
        address = f"{CARD}-new/blob/{FIRST}/README.md"
        model = CARD.rpartition("/")[2]
        moved = {
            url.replace(model, f"{model}-new"): text for url, text in card().items()
        }
        for name, changes, pages, fields in (
            ("row", {"comparisons": {"Coding": described}}, renamed, {}),
            ("table", {"url": f"{CARD}-new"}, moved, {"source_url": address}),
        ):
            with (
                self.subTest(changed=name),
                patch.dict(TABLES, qwen_card=table._replace(**changes)),
            ):
                result = self.read("qwen_card", pages, accepted=accepted, day=1)
                outcome = result["report"]["sources"]["qwen_card"]
                self.assertEqual(
                    (outcome["status"], outcome["unchanged"]), ("updated", 5)
                )
                new = result["snapshot"]["data"]["qwen_card"]
                (edition,) = new["editions"]
                self.assertEqual(
                    edition,
                    {
                        **old["editions"][0],
                        "table_url": TABLES["qwen_card"].url,
                        "listed_as": next(iter(TABLES["qwen_card"].comparisons)),
                        **fields,
                    },
                )
                self.assertEqual(new["sources"]["card"], edition["source_url"])
                # Each score was read under the earlier name, and its evidence says so.
                self.assertEqual(new["records"], old["records"])

    def test_a_later_revision_with_the_same_numbers_changes_nothing(self):
        accepted = self.read("qwen_card")["snapshot"]
        pages = card(commit=LATER, day="2026-12-19")
        result = self.read("qwen_card", pages, accepted=accepted, day=1)
        self.assertEqual(result["report"]["sources"]["qwen_card"]["status"], "current")
        self.assertEqual(result["snapshot"]["data"], accepted["data"])

    def test_a_newer_version_replaces_the_described_one(self):
        accepted = self.read("qwen_card")["snapshot"]
        table = TABLES["qwen_card"]
        described = {**table.comparisons[CARD_ROW], "version": "2.2"}
        row = CARD_ROW.replace("2.1", "2.2")
        pages = card(
            text=html("qwen_card", [[row, *CARD_SCORES]]),
            commit=LATER,
            day="2026-12-19",
        )
        newer = table._replace(comparisons={row: described})
        with patch.dict(TABLES, qwen_card=newer):
            held = self.read("qwen_card", pages, accepted=accepted, day=1)
            waiting = held["report"]["review"]
            self.assertEqual(
                {item["reason"] for item in waiting}, {"new_edition", "retired_edition"}
            )
            snapshot = self.read(
                "qwen_card",
                pages,
                accepted=accepted,
                day=1,
                approved=[item["id"] for item in waiting],
            )["snapshot"]
            with patch.object(published_tables, "_SHIPPED", snapshot):
                shipped = published_tables._shipped("score")
        # The snapshot keeps the replaced version, and the defaults leave it out.
        versions = [evaluation.version for evaluation in refresh.evaluations(snapshot)]
        self.assertEqual(versions, ["2.1", "2.2"])
        self.assertEqual([comparison["version"] for comparison in shipped], ["2.2"])
        listed = {entry["source"]: entry for entry in refresh.inventory(snapshot)}
        self.assertEqual(listed["qwen_card"]["source_date"], "2026-12-19")

    def test_a_table_that_changes_its_layout_keeps_the_accepted_reading(self):
        accepted = self.read("qwen_card")["snapshot"]
        pages = card(text="The table has moved.")
        result = self.read("qwen_card", pages, accepted=accepted, day=1)
        self.assertEqual(result["snapshot"]["data"], accepted["data"])
        (alert,) = result["report"]["alerts"]
        self.assertEqual((alert["status"], alert["confirmed_at"]), ("failed", DAY[0]))

    def test_counts_are_rebuilt_for_rates_and_scores_for_rankings(self):
        snapshot = refresh.run(
            sources=list(TABLES),
            replay=saved(*(pages() for pages in PAGES.values())),
            now=DAY[0],
        )["snapshot"]
        described = [row for table in TABLES.values() for row in table.comparisons]
        rebuilt = [*refresh.evaluations(snapshot), *refresh.outcomes(snapshot)]
        self.assertEqual(len(rebuilt), len(described))
        refused, answered = refresh.outcomes(snapshot)
        (board,) = rates.leaderboards(evaluations=[answered])
        self.assertEqual(board["outcome"], "compliance")
        self.assertEqual([row["rate"] for row in board["ranked"]], [75, 50, 25, 0])
        self.assertEqual(refused.outcome, "model_refusal")
        agents = next(
            e
            for e in refresh.evaluations(snapshot)
            if (e.view, e.benchmark) == ("agent", "Terminal-Bench")
        )
        # The board states shares from 0 to 1, and the comparison is in percent.
        self.assertEqual(
            (agents.unit, agents.results[0].agent), ("%", "Antigravity CLI (Xhigh)")
        )
        self.assertEqual(agents.results[0].score, Fraction(61))

    def test_an_edited_snapshot_changes_no_later_reading(self):
        first = self.read("qwen_card")["snapshot"]["data"]["qwen_card"]
        before = deepcopy(first["records"])
        for record in first["records"]:
            record["verified_fields"].append("Edited")
            for alias in record["value"].get("base_ids", ()):
                alias.append("Edited")
        again = self.read("qwen_card")["snapshot"]["data"]["qwen_card"]
        self.assertEqual(
            [(r["value"], r["verified_fields"]) for r in again["records"]],
            [(r["value"], r["verified_fields"]) for r in before],
        )

    def test_the_inventory_prefers_the_state_in_the_given_snapshot(self):
        snapshot = self.read("qwen_card")["snapshot"]
        listed = {entry["source"]: entry for entry in refresh.inventory(snapshot)}
        self.assertEqual(listed["qwen_card"]["confirmed_at"], DAY[0])
        self.assertEqual(listed["qwen_card"]["source_date"], "2026-11-07")
        shipped = refresh.bundled()["health"]["openai_launch"]
        self.assertEqual(
            listed["openai_launch"]["confirmed_at"], shipped["confirmed_at"]
        )

    def test_a_table_with_terms_stays_out_of_a_publication(self):
        kept = {name for name, table in TABLES.items() if table.terms}
        captures = {
            name
            for name, table in TABLES.items()
            if table.read is published_tables._captured_board
        }
        self.assertLessEqual(captures, kept)
        snapshot = refresh.run(
            sources=list(TABLES),
            replay=saved(*(pages() for pages in PAGES.values())),
            now=DAY[0],
        )["snapshot"]
        copy = refresh.publication(snapshot)
        self.assertEqual(set(copy["withheld"]), kept)
        self.assertEqual(set(copy["data"]), set(TABLES) - kept)


class ShippedTests(unittest.TestCase):
    """The package ships what its readers accepted, and nothing typed by hand."""

    def test_the_shipped_reading_is_intact_and_holds_every_chosen_number(self):
        shipped = refresh.bundled()
        refresh._validate(shipped, ValueError)
        self.assertEqual(set(shipped["data"]), set(TABLES))
        self.assertEqual(set(shipped["health"]), set(TABLES))
        for name, table in TABLES.items():
            with self.subTest(table=name):
                self.assertEqual(shipped["health"][name]["status"], "current")
                self.assertEqual(shipped["health"][name]["review"], [])
                part = shipped["data"][name]
                keys = []
                for label, described in table.comparisons.items():
                    key = published_tables._identity(described)
                    keys.append(key)
                    (edition,) = [e for e in part["editions"] if e["key"] == key]
                    read = {n: edition[n] for n in ("key", "source_url", "source_date")}
                    words = {n: edition[n] for n in WORDS & edition.keys()}
                    place = {"table_url": table.url, "listed_as": label}
                    self.assertEqual(edition, {**described, **words, **place, **read})
                self.assertEqual(
                    sorted(tuple(record["key"][1:]) for record in part["records"]),
                    sorted(
                        (*key, subject) for key in keys for subject in table.subjects
                    ),
                )
                for record in part["records"]:
                    (evidence,) = record["evidence"]
                    quote, value = evidence["quote"], record["value"]
                    numbers = {n: value[n] for n in record["verified_fields"]}
                    self.assertEqual(
                        {n: v for n, v in value.items() if n != "inputs"},
                        {**table.subjects[record["key"][-1]], **numbers},
                    )
                    if record["kind"] == "count":
                        counted = f"{value['numerator']} of {value['denominator']}"
                        self.assertEqual(quote, counted)
                    else:
                        self.assertEqual(re.match("[0-9.]+", quote)[0], value["score"])

    def test_no_number_is_declared(self):
        numbers = {"score", "numerator", "denominator", "results", "source_date"}
        for name, table in TABLES.items():
            for described in (*table.comparisons.values(), *table.subjects.values()):
                with self.subTest(table=name, described=described):
                    self.assertFalse(numbers & set(described))

    def test_a_described_version_is_the_one_in_its_row(self):
        for name, table in TABLES.items():
            for label, described in table.comparisons.items():
                with self.subTest(table=name, row=label):
                    for version in re.findall(r"\d+(?:\.\d+)+", label):
                        self.assertEqual(described["version"], version)

    def test_the_default_comparisons_are_the_shipped_ones(self):
        shipped = refresh.bundled()
        for part in shipped["data"].values():
            # The reading keeps a version that was replaced. The defaults do not.
            part["frozen"].clear()

        def listed(evaluations):
            return {
                (
                    *(v for k, v in vars(e).items() if k not in {"results", *WORDS}),
                    frozenset(e.results),
                )
                for e in evaluations
            }

        held = listed(refresh.evaluations(shipped)), listed(refresh.outcomes(shipped))
        self.assertEqual((listed(rankings.PUBLISHED), listed(rates.PUBLISHED)), held)
        described = [row for table in TABLES.values() for row in table.comparisons]
        self.assertEqual(len(rankings.PUBLISHED) + len(rates.PUBLISHED), len(described))

    def test_new_words_for_a_comparison_need_no_new_reading(self):
        row = TABLES["qwen_card"].comparisons[CARD_ROW]
        before = published_tables._shipped("score")
        with patch.dict(row, credit="Described in other words."):
            after = published_tables._shipped("score")
        self.assertEqual(after[0]["credit"], "Described in other words.")
        self.assertEqual({**after[0], "credit": before[0]["credit"]}, before[0])
        self.assertEqual(after[1:], before[1:])

    def test_a_copy_of_the_shipped_reading_can_be_edited(self):
        before = deepcopy(published_tables._SHIPPED)
        refresh.bundled()["data"].clear()
        self.assertEqual(published_tables._SHIPPED, before)

    def test_a_comparison_without_a_reading_is_left_out(self):
        # A maintainer describes a new table before the first run reads it.
        with patch.object(published_tables, "_SHIPPED", {"data": {}, "health": {}}):
            self.assertEqual(published_tables._shipped("score"), ())
            listed = {entry["source"]: entry for entry in refresh.inventory()}
        self.assertIsNone(listed["qwen_card"]["confirmed_at"])
        # A model that nobody has read yet leaves the others in place.
        shipped = refresh.bundled()
        shipped["data"]["qwen_card"]["records"].pop()
        with patch.object(published_tables, "_SHIPPED", shipped):
            first = published_tables._shipped("score")[0]
        self.assertEqual((first["version"], len(first["results"])), ("2.1", 4))


if __name__ == "__main__":
    unittest.main()
