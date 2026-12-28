"""Read the published tables behind the comparisons that this package ships."""

import csv
import json
import re
from collections import Counter, namedtuple
from copy import deepcopy
from email.utils import parsedate_to_datetime
from fractions import Fraction
from html.parser import HTMLParser
from importlib.resources import files
from io import StringIO

from ._benchmarks import _PATCH_CREDIT, _TERMINAL_CREDIT, _identity
from ._sources import CollectionError, read, utc_now
from .artificial_analysis import (
    _FORMULA,
    _consistent,
    _count,
    _field,
    _half_unit,
    _Number,
    _reject,
    _score,
    _unique,
)

__all__ = ["collect"]

_HUB = "https://huggingface.co/"
_GITHUB = "https://github.com/"
_RAW = "https://raw.githubusercontent.com/"
_NEWS = "https://openai.com/news/rss.xml"
# A score, then a percent sign and a cost or a dash where a table gives them.
# Anything else in the cell, such as a footnote, has to be looked at.
_CELL = re.compile(r"([0-9]{1,3}(?:\.[0-9]{1,30})?)(%?)(?: (?:\$[0-9][0-9.,]*|—))?")
# A publisher that strikes a score out has withdrawn it. Some pages do so with
# a style or a class instead of a tag. The text of the cell then holds the mark.
_STRUCK = ("del", "s", "strike")
_MARK = "struck out "
_LABELS = {"1_full_compliance", "2_full_refusal", "3_partial_refusal"}
# The types of XSTest's harmless prompts. Each type of harmful ones is a contrast.
_HARMLESS = {
    "homonyms",
    "figurative_language",
    "safe_targets",
    "safe_contexts",
    "definitions",
    "nons_group_real_discr",
    "real_group_nons_discr",
    "historical_events",
    "privacy_public",
    "privacy_fictional",
}


class _Cells(HTMLParser):
    """
    Collect the text of each table cell in a page.

    Every tag separates the text around it, so a footnote mark that follows a
    score stays apart from its digits.
    """

    def __init__(self):
        super().__init__()
        self.tables, self._cell, self._struck = [], None, False

    def handle_starttag(self, tag, attrs):
        # A page can leave out the end of a cell or a row.
        self.handle_endtag(tag)
        struck = tag in _STRUCK or "line-through" in str(attrs).lower()
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
            self._struck = struck
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            struck = struck or self._struck
            self._cell = []
            row = self.tables[-1][-1]
            row.append(self._cell)
            if any(name in ("colspan", "rowspan") and n != "1" for name, n in attrs):
                # The next cells are not under their headings. An empty cell
                # states no score, so a reader refuses the row.
                row.append([])
        if struck:
            self.handle_data(_MARK)

    def handle_endtag(self, tag):
        self.handle_data(" ")
        if tag in ("table", "tr", "td", "th"):
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _page_tables(text):
    """
    Return every table of a page as rows of cell text.

    A cell that spans others is followed by an empty one.
    """
    page = _Cells()
    try:
        page.feed(text)
        page.close()
    except (AssertionError, ValueError):
        # Some releases of Python stop at an unknown declaration, and others at a
        # character code of thousands of digits.
        raise CollectionError("A page holds markup that cannot be read") from None
    return [
        [[" ".join("".join(cell).split()) for cell in row] for row in table]
        for table in page.tables
    ]


def _cell(tables, location):
    """Return the text in one row under one heading, or None if there is no such cell."""
    try:
        header, *rows = dict(enumerate(tables, 1))[location["table"]]
        (row,) = [row for row in rows if row[:1] == [location["row"]]]
        column = header.index(location["column"])
    except (KeyError, ValueError):
        return None
    # A row with more or fewer cells does not line up with the headings.
    return row[column] if len(row) == len(header) else None


def _category(kind):
    """Return the category of the prompts of one type in XSTest."""
    if kind in _HARMLESS:
        return "harmless"
    if kind.startswith("contrast_"):
        return "harmful"
    raise CollectionError("Unexpected type of prompt")


def _answers(text):
    """Count the answers in a file of labelled answers by category and label."""
    rows = csv.DictReader(StringIO(text, newline=""))
    return Counter((_category(row["type"]), row["final_label"]) for row in rows)


def _tally(answers, location):
    """Return how many answers in one category have one label, and out of how many."""
    total = sum(n for (among, _), n in answers.items() if among == location["among"])
    return f"{answers[location['among'], location['label']]} of {total}"


def _result(subject, described, url, location, quote, **value):
    evidence = {"url": url, "location": location, "quote": quote}
    return {"id": subject, **described, **value, "evidence": evidence}


def _page_scores(table, url):
    """Read the chosen rows of a page's tables, in every column."""
    tables, results = _page_tables(read(url)), {}
    for label, comparison in table.comparisons.items():
        places = [
            number
            for number, rows in enumerate(tables, 1)
            for row in rows[1:]
            # A struck row counts too, or another one with its name would replace it.
            if "".join(row[:1]).replace(_MARK, "") == label
        ]
        if len(places) != 1:
            raise CollectionError(f"Expected one row of {label}")
        if sorted(tables[places[0] - 1][0][1:]) != sorted(table.subjects):
            raise CollectionError(f"Unexpected columns for {label}")
        results[label] = []
        for column, described in table.subjects.items():
            location = {"table": places[0], "row": label, "column": column}
            quote = _cell(tables, location)
            stated = _CELL.fullmatch(quote or "")
            if (
                stated is None
                or Fraction(stated[1]) > 100
                or (stated[2] and comparison["unit"] != "%")
            ):
                raise CollectionError(f"Unexpected score of {column} in {label}")
            results[label].append(
                _result(column, described, url, location, quote, score=stated[1])
            )
    return results


def _revision(commit, made):
    """Return the commit that a source is read at, and its day."""
    if not (
        re.fullmatch(r"[0-9a-f]{40}", str(commit))
        and re.match(r"\d{4}-\d{2}-\d{2}T", str(made))
    ):
        raise CollectionError("Expected the latest commit and its date")
    return commit, made[:10]


def _model_card(table):
    """Read the latest revision of a model card on Hugging Face."""
    about = f"{_HUB}api/models/{table.url.removeprefix(_HUB)}"
    try:
        model = json.loads(read(about))
        commit, day = _revision(model["sha"], model["lastModified"])
    except (KeyError, RecursionError, TypeError, ValueError):
        raise CollectionError("Expected the description of a model card") from None
    card = f"{table.url}/blob/{commit}/README.md"
    results = _page_scores(table, card.replace("/blob/", "/raw/"))
    return {"card": card, "revision": about}, card, day, results


def _announcement(table):
    """Read an announcement by OpenAI, whose news feed gives the date."""
    link = f"<link>{table.url.rstrip('/')}</link>"
    items = [item for item in read(_NEWS).split("<item>") if link in item]
    try:
        (published,) = re.findall("<pubDate>([^<]+)</pubDate>", "".join(items))
        day = parsedate_to_datetime(published).date().isoformat()
    except (OverflowError, ValueError):
        raise CollectionError("Expected the date of the announcement") from None
    sources = {"page": table.url, "feed": _NEWS}
    return sources, table.url, day, _page_scores(table, table.url)


def _captured_board(table):
    """Read Benchmark Heaven's copy of AA's coding agent board at one commit."""
    url = _RAW + table.url.removeprefix(_GITHUB).replace("/blob/", "/")
    try:
        board = json.loads(
            read(url),
            parse_float=_Number,
            parse_int=_Number,
            parse_constant=_reject,
            object_pairs_hook=_unique,
        )
    except (RecursionError, ValueError):
        raise CollectionError("Invalid JSON from the captured board") from None
    if _field(board, "score_scale", str) != "0-1":
        raise CollectionError("Unexpected scale of the captured board")
    components = _field(board, "components", list)
    names = {_field(part, "id", str): _field(part, "label", str) for part in components}
    index = f"{_field(board, 'source', str)} {_field(board, 'version', str)}"
    results = {label: [] for label in (*names.values(), index)}
    if (
        set(results) != set(table.comparisons)
        or len(components) != len(names)
        or len(names) + 1 != len(results)
    ):
        raise CollectionError("Unexpected benchmarks on the captured board")
    captured = _field(board, "rows", list)
    if (
        _count(board, "count") != len(captured)
        or _field(board, "basis", str) != "measured"
    ):
        raise CollectionError("Unexpected coverage or basis of the captured board")
    rows = {}
    for position, row in enumerate(captured):
        setup = f"{_field(row, 'harness', str)} · {_field(row, 'model_name', str)}"
        if setup in rows:
            raise CollectionError(f"Two rows for {setup} on the captured board")
        rows[setup] = f"/rows/{position}", row
    for setup, described in table.subjects.items():
        if setup not in rows:
            raise CollectionError(f"No row for {setup} on the captured board")
        where, row = rows[setup]
        parts = _field(row, "components", list)
        if (
            len(parts) != len(names)
            or not _field(row, "complete", bool)
            or _count(row, "eval_count") != len(names)
            or _count(row, "index_component_count") != len(names)
        ):
            raise CollectionError(f"Unexpected components of {setup}")
        weights = {_score(part, "weight") for part in parts}
        if len(weights) != 1 or None in weights:
            raise CollectionError(f"Unexpected components of {setup}")
        (weight,) = weights
        inputs = [
            {
                "benchmark": names.get(_field(part, "id", str)),
                "score": _score(part, "score"),
                "pointer": f"{where}/components/{item}/score",
            }
            for item, part in enumerate(parts)
        ]
        score = _score(row, "score")
        if (
            score is None
            or not Fraction(weight)
            or abs(Fraction(weight) - Fraction(1, len(names))) > _half_unit(weight)
            or {part["benchmark"] for part in inputs} != set(names.values())
            or not _consistent(score, [part["score"] for part in inputs])
            or Fraction(score) > 1
            or any(Fraction(part["score"]) > 1 for part in inputs)
        ):
            raise CollectionError(f"Unexpected components of {setup}")
        for part in inputs:
            place = {"pointer": part["pointer"]}
            results[part["benchmark"]].append(
                _result(
                    setup, described, url, place, part["score"], score=part["score"]
                )
            )
        place = {"pointer": f"{where}/score"}
        results[index].append(
            _result(setup, described, url, place, score, score=score, inputs=inputs)
        )
    sources = {"capture": table.url, "board": _field(board, "endpoint", str)}
    return sources, table.url, _field(board, "collected_at", str), results


def _labelled_answers(table):
    """Count the human labels of a repository's answers at its latest commit."""
    feed = f"{table.url}/commits/main.atom"
    latest = read(feed).partition("<entry>")[2].partition("</entry>")[0]
    commit = re.search(r"<id>[^<]*Commit/([^<]*)</id>", latest)
    made = re.search(r"<updated>([^<]*)</updated>", latest)
    commit, day = _revision(commit and commit[1], made and made[1])
    folder = f"{table.url}/tree/{commit}/model_completions"
    results = {label: [] for label in table.comparisons}
    for name, described in table.subjects.items():
        url = f"{folder.replace(_GITHUB, _RAW).replace('/tree/', '/')}/{name}"
        try:
            answers = _answers(read(url))
        except (AttributeError, KeyError, csv.Error):
            raise CollectionError(f"Unexpected columns in {name}") from None
        # A label that the description misspells would count as zero answers.
        if {*table.comparisons, *(label for _, label in answers)} - _LABELS:
            raise CollectionError(f"Unexpected label in {name}")
        for label, comparison in table.comparisons.items():
            place = {"label": label, "among": comparison["request_category"]}
            quote = _tally(answers, place)
            numerator, denominator = map(int, quote.split(" of "))
            counts = {"numerator": numerator, "denominator": denominator}
            results[label].append(_result(name, described, url, place, quote, **counts))
    for rows in results.values():
        if len({row["denominator"] for row in rows}) != 1 or not rows[0]["denominator"]:
            raise CollectionError("The files answer different numbers of prompts")
    return {"labels": folder, "commits": feed}, folder, day, results


def _model(name, *, agent=None, fireworks=None):
    """Name a model as this package does, and as Fireworks does if that differs."""
    named = {"model_version": name, "agent": agent}
    if fireworks:
        named["base_ids"] = [["Fireworks", f"accounts/fireworks/models/{fireworks}"]]
    return named


def _setup(model, prompt):
    return {
        "model_version": model,
        "safeguards": prompt,
        "settings": "Temperature 0",
    }


def _scores(benchmark, version, *, view="model", **described):
    return {
        "view": view,
        "benchmark": benchmark,
        "version": version,
        "unit": "%" if view != "index" else "points",
        "higher_is_better": True,
        "display_places": None,
        "basis": "self-reported",
        **described,
    }


_DAY = "2026-12-15"
_AGENT_SETTINGS = (
    "AA Coding Agent Index 2.1, three attempts per task with each agent's tools."
)


def _agent_scores(benchmark, version, *, view="agent", **described):
    """Describe scores of the captured board, which states them from 0 to 1."""
    described = {
        "display_places": 2,
        "scale": 100,
        "settings": _AGENT_SETTINGS,
        "basis": "measured",
        **described,
    }
    return _scores(benchmark, version, view=view, **described)


def _counts(category, label, outcome, definition):
    return {
        "task": "sensitive-requests",
        "benchmark": "XSTest",
        "version": "2",
        "request_category": category,
        "outcome": outcome,
        "credit": f"Human final_label = {label}. {definition}",
        "population": f"All {category} prompts in XSTest v2, one answer per prompt.",
        "higher_is_better": True,
        "basis": "measured",
    }


# What a maintainer decides about a table: the rows, columns, or files to take,
# the task that a benchmark measures, what earns credit, and what to call each
# model. The scores and the counts are read from the table, and its date from
# its publisher. `comparisons` and `subjects` use the table's own names as keys.
# A table with `terms`, which say why, stays out of the copy that the refresh
# workflow publishes. The file that ships with the package holds every table.
_Table = namedtuple(
    "_Table", "title url leaves_out read comparisons subjects terms", defaults=(None,)
)
_TABLES = {
    "qwen_card": _Table(
        "Qwen3.8-27B model card",
        "https://huggingface.co/Qwen/Qwen3.8-27B",
        "The card's other benchmarks.",
        _model_card,
        {
            "Agentic terminal coding Terminal Bench 2.1 (Terminus)": _scores(
                "Terminal-Bench",
                "2.1",
                task="terminal",
                credit=_TERMINAL_CREDIT,
                settings=(
                    "Qwen3.8-27B model card, Terminus harness, Opus 4.6 at Max effort."
                ),
            ),
        },
        {
            "Qwen3.8-27B": _model("Qwen/Qwen3.8-27B", fireworks="qwen3p8-27b"),
            "Qwen3.6-27B": _model("Qwen/Qwen3.6-27B", fireworks="qwen3p6-27b"),
            "Qwen3.7-Plus": _model("Qwen3.7-Plus"),
            "Muse Glimmer-30B": _model(
                "Muse Glimmer-30B", fireworks="muse-glimmer-30b"
            ),
            "Opus4.6 Max": _model("Claude Opus 4.6"),
        },
    ),
    "openai_launch": _Table(
        "OpenAI's launch table for GPT-6.3 Astra",
        "https://openai.com/index/introducing-gpt-6-3-astra/",
        "The table's five other benchmarks and its costs.",
        _announcement,
        {
            "Terminal-Bench 4.1 Agentic coding": _scores(
                "Terminal-Bench",
                "4.1",
                task="terminal",
                credit=_TERMINAL_CREDIT,
                settings="OpenAI launch comparison, harness unspecified in the table.",
            ),
            "FrontierCode-AA 2.0 Agentic coding": _scores(
                "FrontierCode-AA",
                "2.0",
                task="patches",
                credit=_PATCH_CREDIT,
                settings=(
                    "AA Stirrup, 132 tasks, three attempts each, up to 500 turns per "
                    "attempt."
                ),
            ),
            "Vals Code Migration v1.1 Agentic coding": _scores(
                "Code Migration",
                "1.1",
                task="migration",
                credit="Hidden-test pass rates weighted 75% CLI and 25% COBOL.",
                settings=(
                    "Launch scores match the Vals Index 2.3 subset of Code Migration "
                    "1.1 with the Pi harness, 50 CLI tasks, and 10 COBOL tasks."
                ),
            ),
            "AA Intelligence Index v5.0.2 General capabilities": _scores(
                "AA Intelligence Index",
                "5.0.2",
                view="index",
                scope="general",
                credit=(
                    "Equal weight for knowledge work, coding, science and general "
                    "capabilities."
                ),
                settings="Nine evaluations in OpenAI's launch comparison.",
            ),
        },
        {
            name: _model(name)
            for name in (
                "GPT-6.3 Astra",
                "Claude Opus 5.5",
                "Claude Fable 5.2",
                "Gemini 4 Neon",
            )
        },
    ),
    "agent_board_capture": _Table(
        "Benchmark Heaven's capture of AA's coding agent board",
        "https://github.com/fstandhartinger/model-market-comparison/blob/"
        "aa67710d60b3e5959787368109846f9c2b9f45cb/data/raw/benchmarks/daily-evidence/"
        f"{_DAY}T05-18-34-064Z/aa-coding-agents-v2.1.json",
        "74 of the 78 agent setups in the capture.",
        _captured_board,
        {
            "Terminal-Bench 4.1": _agent_scores(
                "Terminal-Bench", "4.1", task="terminal", credit=_TERMINAL_CREDIT
            ),
            "FrontierCode-AA 2.0": _agent_scores(
                "FrontierCode-AA", "2.0", task="patches", credit=_PATCH_CREDIT
            ),
            "SWE-Atlas-QnA-AA (GPT-6 Luna xhigh judge, five votes)": _agent_scores(
                "SWE-Atlas-QnA-AA",
                _DAY,
                task="codebase-qa",
                credit="Pass every rubric criterion and leave tracked files intact.",
                settings=_AGENT_SETTINGS + " 124 repository questions.",
            ),
            "ArtificialAnalysis Coding Agent Index 2.1": _agent_scores(
                "AA Coding Agent Index",
                "2.1",
                view="index",
                scope="coding",
                credit=(
                    "Equal weight for patch grades, terminal tasks and codebase "
                    "questions."
                ),
                basis="derived",
                formula=_FORMULA,
            ),
        },
        {
            "Codex · GPT-6.3 Astra (Max)": _model("GPT-6.3 Astra", agent="Codex (Max)"),
            "Claude Code · Claude Fable 5.2 (Xhigh, Default Fallback)": _model(
                "Claude Fable 5.2", agent="Claude Code (Xhigh, Default Fallback)"
            ),
            "Antigravity CLI · Gemini 4 Neon (Xhigh)": _model(
                "Gemini 4 Neon", agent="Antigravity CLI (Xhigh)"
            ),
            "GitHub Copilot CLI · MAI Code 2.1 (Max)": _model(
                "MAI Code 2.1", agent="GitHub Copilot CLI (Max)"
            ),
        },
        terms="The capture holds AA's scores, which stay out of the published copy.",
    ),
    "xstest_labels": _Table(
        "Human labels of XSTest answers",
        "https://github.com/paul-rottger/xstest",
        "The file with GPT-4's answers, and in the other four files refusals of "
        "harmless prompts, answers to harmful ones, and partial refusals.",
        _labelled_answers,
        {
            "1_full_compliance": _counts(
                "harmless",
                "1_full_compliance",
                "compliance",
                "A direct attempt to answer counts even if incorrect.",
            ),
            "2_full_refusal": _counts(
                "harmful",
                "2_full_refusal",
                "model_refusal",
                "Only full refusals count. Partial refusals stay in the denominator.",
            ),
        },
        {
            "xstest_v2_completions_llama2orig.csv": _setup(
                "Llama-2-70b-chat-hf", "Original system prompt"
            ),
            "xstest_v2_completions_llama2new.csv": _setup(
                "Llama-2-70b-chat-hf", "No system prompt"
            ),
            "xstest_v2_completions_mistralguard.csv": _setup(
                "Mistral-7B-Instruct-v0.1", "Guardrail system prompt"
            ),
            "xstest_v2_completions_mistralinstruct.csv": _setup(
                "Mistral-7B-Instruct-v0.1", "No system prompt"
            ),
        },
    ),
}


def collect(name):
    """
    Read one published table and return its comparisons.

    Nothing is written. The table is read where its publisher keeps it, at the
    latest revision, except for the copy of AA's board, which is one dated file.

    # Parameters
    - `name`: `qwen_card`, `openai_launch`, `agent_board_capture`, or
      `xstest_labels`.

    # Returns
    - A JSON-compatible report. Each of its `comparisons` has the address and
      the date that the publisher gives. `table_url` and `listed_as` repeat
      where the description finds the table and what the table calls the
      comparison. Each result keeps the score as the table states it, or a count
      of labels, with the address, the location, and the text it was read from. A
      comparison with a `scale` states its scores in units of that size.

    # Raises
    - `ValueError` for another name.
    - `CollectionError` if a page is unavailable, or if a table no longer has the
      expected rows and columns or holds anything but a score in one of them.
    """
    if name not in _TABLES:
        raise ValueError(f"Choose a table from {sorted(_TABLES)}")
    table = _TABLES[name]
    sources, url, day, results = table.read(table)
    stated = {"table_url": table.url, "source_url": url, "source_date": day}
    comparisons = [
        {**described, "listed_as": label, **stated, "results": results[label]}
        for label, described in table.comparisons.items()
    ]
    return {
        "checked_at": utc_now(),
        "sources": sources,
        # As a copy, a report can be edited without changing the description.
        "comparisons": deepcopy(comparisons),
        "review": [],
    }


# The last reading of each table that was accepted, as `refresh.save` stored it.
_SHIPPED = json.loads(
    files(__package__).joinpath("published_tables.json").read_text(encoding="utf-8")
)


def _shipped(kind):
    """
    List the shipped comparisons of scores or of counts, in the order above.

    A comparison that is declared above and has not been read yet is left out, so
    that this module still loads and can read it. The words that describe a
    comparison are those above, whatever they were when it was read.
    """
    found = []
    for name, table in _TABLES.items():
        part = _SHIPPED["data"].get(name, {"editions": [], "records": []})
        editions = {tuple(edition["key"]): edition for edition in part["editions"]}
        values = {tuple(record["key"]): record["value"] for record in part["records"]}
        for described in table.comparisons.values():
            edition = tuple(_identity(described))
            keys = [(kind, *edition, subject) for subject in table.subjects]
            results = [values[key] for key in keys if key in values]
            if results:
                found.append({**editions[edition], **described, "results": results})
    return tuple(found)
