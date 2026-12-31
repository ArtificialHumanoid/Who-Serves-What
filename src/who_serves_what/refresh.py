"""Collect, verify, and store snapshots of provider catalogs and benchmarks."""

import inspect
import json
import os
import re
import time
from collections import Counter, namedtuple
from collections.abc import Mapping
from copy import deepcopy
from datetime import timedelta
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from . import (
    _benchmarks,
    _catalogs,
    _smi,
    _text_tables,
    access,
    artificial_analysis,
    benchmarks,
    coreweave,
    fireworks,
    plans,
    published_tables,
    rates,
    terms,
)
from ._sources import (
    CollectionError,
    _instant,
    capturing,
    digest,
    outside_code,
    page_lines,
    read,
    saved_responses,
    section_lines,
    utc_now,
)

__all__ = [
    "PUBLISHED_URL",
    "alert_comment",
    "bundled",
    "captured",
    "daily",
    "evaluations",
    "fireworks_history",
    "inventory",
    "load",
    "outcomes",
    "private_board",
    "publication",
    "published",
    "reports",
    "run",
    "save",
    "summary",
]

PUBLISHED_URL = (
    "https://raw.githubusercontent.com/ArtificialHumanoid/Who-Serves-What/"
    "refs/heads/snapshots/snapshot.json"
)
_FORMAT = 1
# Each source keeps the time and outcome of its latest runs, up to this many.
_RUNS_RECORDED = 30
_CONFIRMED = ("current", "updated")
_PARTS = frozenset(
    ("accepted_at", "sources", "editions", "records", "withdrawn", "frozen")
)
_STATE = frozenset(
    (
        "status",
        "checked_at",
        "confirmed_at",
        "failing_since",
        "failures",
        "error",
        "review",
        "approved",
        "captures",
        "stale",
    )
)
# More removals than this in one run wait for a maintainer.
_MOST_REMOVED = 10
# Each list in a comment on an alert names up to this many entries and counts
# the rest, and each quoted value keeps up to this many characters.
_MOST_LISTED = 20
_LONGEST_QUOTE = 200
# GitHub limits the length of a comment. A text of this many bytes is below it.
_LONGEST_COMMENT = 60_000
# GitHub reads no code span whose delimiter has more backticks than this.
_LONGEST_FENCE = 80
_LONGEST_WAIT = 24 * 60 * 60
_CHANGES = ("added", "corrected", "removed", "frozen")
# The fields that the evidence of a result has to state.
_VERIFIED = {"score": ["score"], "count": ["numerator", "denominator"]}
_ACCEPTED = dict(zip(_CHANGES, ("added", "corrected", "removed", "froze")))
_PROPOSED = dict(
    zip(_CHANGES, ("would add", "would correct", "would remove", "would freeze"))
)
_Source = namedtuple("_Source", "about collect records terms check", defaults=(None,))
_Read = namedtuple("_Read", "records meta review lines parsed")
_Staged = namedtuple("_Staged", "added corrected unchanged removed frozen review")


def _evidence(capture, location, quote):
    return {
        "url": capture["url"],
        "retrieved_at": capture["retrieved_at"],
        "sha256": capture["sha256"],
        "location": location,
        "quote": quote,
    }


def _cells(line):
    """Split one Markdown table row into cells, with and without code delimiters."""
    # A tab or an accordion quotes its lines.
    line = line.strip().lstrip("> \t")
    if len(line) < 2 or not (line.startswith("|") and line.endswith("|")):
        return set()
    cells = {cell.strip() for cell in line[1:-1].split("|")}
    return cells | {cell.strip("`") for cell in cells}


def _table_rows(captures):
    """List each line of these pages under every table cell that it holds."""
    found = {}
    for capture in captures:
        for number, line in enumerate(outside_code(capture["text"]), 1):
            for cell in _cells(line):
                found.setdefault(cell, []).append((capture, number, line))
    return found


def _rows(table_rows, base_id):
    """Quote each table row that names this base in a cell of its own."""
    return [
        _evidence(capture, {"line": number}, line)
        for capture, number, line in table_rows.get(base_id, ())
    ]


def _offer_records(report, captures, *, host, pages, fields, inferred=()):
    """
    Pair each offering with the table rows that establish it.

    The last value holds the lines of each page that lists bases, by the kind,
    host, and deployment type, so that a removal can be checked against the
    page as an addition is.
    """
    tables, lines = {}, {}
    for deployment, names in pages.items():
        urls = {report["sources"][name].partition("#")[0] + ".md" for name in names}
        listing = [c for c in captures if c["url"] in urls]
        tables[deployment] = _table_rows(listing)
        lines["offering", host, deployment] = [
            line for c in listing for line in page_lines(c["text"])
        ]
    everywhere = _table_rows(captures)
    records = []
    for offer in report["offerings"]:
        deployment = offer["deployment"]
        records.append(
            {
                "key": ["offering", offer["host"], deployment, offer["base_id"]],
                "kind": "offering",
                "value": offer,
                "basis": "inferred" if deployment in inferred else "documented",
                "evidence": _rows(tables.get(deployment, {}), offer["base_id"]),
                "verified_fields": ["base_id", *fields.get(deployment, ())],
            }
        )
    for item in report["review"]:
        identity = item.get("host", host), item["deployment"], item["base_id"]
        records.append(
            {
                "key": ["review", *identity, item["reason"]],
                "kind": "review",
                "value": item,
                "basis": "documented",
                "evidence": _rows(everywhere, item["base_id"]),
                "verified_fields": [],
            }
        )
    meta = {"sources": report["sources"], "editions": []}
    if "smi" in report:
        smi = report["smi"]
        meta["smi"] = smi["layout"]
        matrix = next(c for c in captures if c["url"] == _smi.MATRIX + ".md")
        raw = page_lines(matrix["text"])
        for record in records:
            value = record["value"]
            if value["deployment"] == "serverless":
                for place in smi["locations"].get(value["base_id"], ()):
                    record["evidence"].append(
                        _evidence(matrix, place, _line(raw, place))
                    )
    return records, meta, [], lines


def _result_records(report, cite):
    """List every result, with the evidence that `cite` returns, and every edition."""
    records, editions = [], []
    for comparison in report["comparisons"]:
        edition = _benchmarks._identity(comparison)
        described = {k: v for k, v in comparison.items() if k != "results"}
        editions.append({"key": edition, **described})
        for row in comparison["results"]:
            kind = "score" if "score" in row else "count"
            record = {
                "key": [kind, *edition, row["id"]],
                "kind": kind,
                "edition": edition,
                "value": {
                    name: value
                    for name, value in row.items()
                    if name not in ("id", "evidence", "inputs")
                },
                "basis": comparison["basis"],
                "evidence": [cite(row)],
                "verified_fields": list(_VERIFIED[kind]),
            }
            if "inputs" in row:
                # A changed input revises the derived row even if the result is equal.
                record["value"]["inputs"] = [
                    {"benchmark": given["benchmark"], "score": given["score"]}
                    for given in row["inputs"]
                ]
                record["derivation"] = {
                    "formula": comparison["formula"],
                    "inputs": row["inputs"],
                }
            records.append(record)
    meta = {"sources": report["sources"], "editions": editions}
    return records, meta, report["review"], {}


def _directory(url):
    """Use the actual parent of a captured file as the report ID."""
    return urlsplit(url).path.rsplit("/", 2)[-2]


def _participant(table, source, page, cells, captured):
    """Cite identity fields separately from the collector's classification."""
    fields, identity = {}, []

    def cite(field, capture, place, value, quote=None):
        optional = value is None and field in ("version", "configuration")
        if not optional and (type(value) is not str or not value.strip()):
            raise CollectionError("Invalid participant metadata")
        fields[field] = value
        literal = "null" if value is None else value
        identity.append(
            _evidence(
                capture, {**place, "field": field}, literal if quote is None else quote
            )
        )

    if table.participants is not None:
        spec = table.participants
        for field, column in spec.columns().items():
            value, location, quote = cells[column]
            cite(field, page, location, value, quote)
        key = fields["report_id"]
        kind = spec.kind if isinstance(spec.kind, str) else spec.kind[key]
        reference = key in spec.references
    else:
        spec = table.model
        metadata, document = captured(spec.url)
        if spec.report_id != _directory(metadata["url"]) or (
            metadata["url"].rpartition("/")[0] != page["url"].rpartition("/")[0]
        ):
            raise CollectionError(
                "Expected metadata and scores in the named report directory"
            )
        cite("report_id", metadata, {"directory": True}, spec.report_id)
        for field, path in (
            ("name", spec.name),
            ("version", spec.revision),
            ("configuration", spec.configuration),
        ):
            if path is not None:
                cite(field, metadata, {"pointer": path}, benchmarks._at(document, path))
        kind, reference = "model", False
    participant = _benchmarks.Participant(
        source=source,
        source_snapshot=page["sha256"]
        if table.source_snapshot is None
        else table.source_snapshot,
        kind=kind,
        reference=reference,
        **fields,
    )
    return participant, identity


def _json_cells(table, document):
    columns = _columns(table)
    for pointer, row in benchmarks._rows(table, document):
        yield {
            column: (
                row[column],
                {"pointer": f"{pointer}/{benchmarks._field(column)}"},
                "null" if row[column] is None else row[column],
            )
            for column in columns
        }


def _columns(table):
    columns = set(table.metrics)
    if table.participants is not None:
        columns.update(table.participants.columns().values())
    elif isinstance(table.model, str):
        columns.add(table.model)
    return columns


def _measurements(tables, captures, *, catalog, source):
    """Extract scores from captured rows. A collector only describes the columns."""
    pages = {page["url"]: page for page in captures}
    if len(pages) != len(captures):
        raise CollectionError("Each result page needs a distinct capture URL")
    pins = {}
    for table in tables:
        if table.source_snapshot is not None:
            address = benchmarks._address(table.url).partition("?")[0]
            if pins.setdefault(address, table.source_snapshot) != table.source_snapshot:
                raise CollectionError("A page can have only one source snapshot")
        if table.parser is not None:
            page = pages[benchmarks._address(table.url).partition("?")[0]]
            page.setdefault("parsers", {})[table.parser] = catalog.parsers[
                table.parser
            ].version
    for address, expected in captures.saved_parsers.items():
        if pages[address].get("parsers") != expected:
            pages[address]["parsers"] = expected
            raise CollectionError("The parser version differs from the saved capture")
    documents, editions, records = {}, {}, []

    def captured(url):
        address = benchmarks._address(url).partition("?")[0]
        page = pages[address]
        if address not in documents:
            documents[address] = benchmarks._parse(page["text"], typed=True)
        return page, documents[address]

    for table in tables:
        edition = benchmarks._edition(table, catalog)
        key = edition["key"]
        if editions.setdefault(tuple(key), edition) != edition:
            raise CollectionError("A test must use one scoring method and source")
        if table.parser is None:
            page, document = captured(table.url)
            rows = _json_cells(table, document)
        else:
            page = pages[benchmarks._address(table.url).partition("?")[0]]
            parser = catalog.parsers[table.parser]
            parsed = parser(page["text"], table)
            text = benchmarks._text_document(page["text"], parsed.pointer)
            rows = _text_tables._Document(text).rows(parsed, table)
        for cells in rows:
            participant = None
            value, provenance = {}, {}
            if table.parser is not None:
                provenance["parser"] = edition["parser"]
            if edition["view"] == "participant":
                participant, identity = _participant(
                    table, source, page, cells, captured
                )
                model = participant.model_version
                report_id = participant.report_id
                details = vars(participant).copy()
                provenance["source"] = participant.source
                provenance["participant_kind"] = participant.kind
                provenance["source_snapshot"] = details.pop("source_snapshot")
                value["participant"] = details
            else:
                if isinstance(table.model, benchmarks.Model):
                    metadata, subject = captured(table.model.url)
                    paths = (table.model.name, table.model.revision)
                else:
                    metadata, subject = page, document
                    paths = (cells[table.model][1]["pointer"],)
                identity = [
                    _evidence(
                        metadata,
                        {"pointer": path},
                        benchmarks._name(benchmarks._at(subject, path)),
                    )
                    for path in paths
                ]
                model = report_id = "@".join(entry["quote"] for entry in identity)
            scores = benchmarks._scores(
                table, model, {k: c[0] for k, c in cells.items()}, participant
            )
            evidence = []
            for name in sorted(scores):
                place = {**cells[name][1], "metric": name}
                cell = _evidence(page, place, cells[name][2])
                evidence.append({**cell, **provenance, "identity": identity})
            records.append(
                {
                    "key": ["measurements", *key, report_id],
                    "kind": "measurements",
                    "edition": key,
                    "basis": "collected",
                    "value": {**value, "model_version": model, "scores": scores},
                    "evidence": evidence,
                }
            )
    if not records:
        raise CollectionError("The collector returned no results")
    meta = {"sources": {"pages": sorted(pages)}, "editions": list(editions.values())}
    if pins:
        meta["sources"]["snapshots"] = pins
    return records, meta, [], {}


def _score_records(report, captures):
    """Pair each score of AA's API with the JSON location it was read from."""
    pages = [c for c in captures if c["url"] == report["sources"]["api"]]

    def cite(row):
        quote = "null" if row["score"] is None else row["score"]
        number = row["evidence"]["page"]
        if type(number) is not int or not 1 <= number <= len(pages):
            raise CollectionError("No captured evidence for this AA page")
        return _evidence(pages[number - 1], dict(row["evidence"]), quote)

    # The board has no date of its own, so its editions are described without one.
    comparisons = [
        {name: value for name, value in comparison.items() if name != "source_date"}
        for comparison in report["comparisons"]
    ]
    found = _result_records({**report, "comparisons": comparisons}, cite)
    for record in found[0]:
        # A change to the model name or agent configuration needs review.
        value = record["value"]
        record["label"] = [value["model_version"], value["agent"]]
    return found


def _table_records(report, captures):
    """Pair each result of a published table with the place it was read from."""
    pages = {capture["url"]: capture for capture in captures}

    def cite(row):
        cited = row["evidence"]
        return _evidence(pages[cited["url"]], cited["location"], cited["quote"])

    records, *rest = _result_records(report, cite)
    # The dated board gives a set of equally weighted components. The
    # pointers follow the page, but their order does not define the index.
    for record in records:
        if "derivation" in record:
            record["value"]["inputs"].sort(key=lambda item: item["benchmark"])
    return records, *rest


_REVIEW = "Decide on the changes that a run holds."
_ADAPT = "Adapt the collector when the source changes its format."


def _board_source(title, url, collect, *, key, leaves_out, manual=()):
    """AA's two endpoints use the same private storage and evidence checks."""
    return _Source(
        {
            "title": title,
            "url": url,
            "refreshed": "on_demand",
            "reason": f"The API needs {key}. AA's scores stay out of the published copy.",
            "leaves_out": leaves_out,
            "manual_steps": [
                "Supply a key on demand or configure a private daily run.",
                *manual,
                _REVIEW,
                _ADAPT,
            ],
        },
        collect,
        _score_records,
        "Private API data. See Artificial Analysis's Data Platform Terms at "
        + artificial_analysis._TERMS,
        artificial_analysis._usable,
    )


_BOARDS = {
    "artificial_analysis_models": _board_source(
        "AA's Intelligence Index",
        artificial_analysis._MODELS_BOARD,
        artificial_analysis.collect_models,
        key="a Free, Pro, or Commercial key",
        leaves_out="Patch versions, component scores, and host aliases for unreviewed configurations.",
        manual=("Check new host matches against the exact model and setting.",),
    ),
    "artificial_analysis": _board_source(
        "AA's coding agent board",
        artificial_analysis._BOARD,
        artificial_analysis.collect,
        key="a Pro or Commercial key",
        leaves_out="AA's other boards and changes of method that leave "
        "the reported configuration and edition intact.",
    ),
}
_SOURCES = {
    "coreweave": _Source(
        {
            "title": "CoreWeave's serverless LoRA guide",
            "url": coreweave._GUIDE,
            "refreshed": "daily",
            "reason": None,
            "leaves_out": "Dedicated deployments, and any base that the guide lists "
            "only outside its table of supported bases.",
            "manual_steps": [_REVIEW, _ADAPT],
        },
        coreweave.collect,
        partial(
            _offer_records,
            host="CoreWeave",
            pages={"serverless": ("guide",)},
            fields={"serverless": ("max_rank",)},
        ),
        None,
    ),
    "fireworks": _Source(
        {
            "title": "Fireworks' LoRA documentation",
            "url": _smi.GUIDE,
            "refreshed": "daily",
            "reason": None,
            "leaves_out": "Any base that the documentation lists only outside the "
            "tables of its serverless guide and its training page. The daily run "
            "has no key, so it does not ask the List Models API.",
            "manual_steps": [_REVIEW, _ADAPT],
        },
        fireworks._collect,
        partial(
            _offer_records,
            host="Fireworks",
            pages={"serverless": ("guide",), "dedicated": ("dedicated_bases",)},
            fields={
                "serverless": ("base_name", "max_loaded_adapters"),
                "dedicated": ("base_name",),
            },
            # Fireworks does not name the bases that accept an imported adapter
            # on dedicated GPUs. The collector takes the bases that it trains.
            inferred=("dedicated",),
        ),
        None,
        fireworks._usable,
    ),
    **_BOARDS,
    **{
        name: _Source(
            {
                "title": table.title,
                "url": table.url,
                "refreshed": "on_demand" if table.terms else "daily",
                "reason": table.terms,
                "leaves_out": table.leaves_out,
                "manual_steps": [
                    "Review the daily discovery report and describe a newer table.",
                    "Choose a reading to ship with the package.",
                    _REVIEW,
                    _ADAPT,
                ],
            },
            partial(published_tables.collect, name),
            _table_records,
            table.terms,
        )
        for name, table in published_tables._TABLES.items()
    },
}
# Keep the ordinary host check independent of the scheduled benchmark readings.
_HOSTS = ("coreweave", "fireworks")
_DAILY = tuple(n for n, s in _SOURCES.items() if s.about["refreshed"] == "daily")
# These pages need a maintainer to interpret the rules for each sign-in path.
_ACCESS_SOURCES = {
    "openai_daybreak_codex": (
        "OpenAI's Daybreak access table for Codex",
        access._TABLE,
    ),
    "openai_daybreak_api": (
        "OpenAI's Daybreak guide for the Responses API",
        access._API,
    ),
}
_PLAN_SOURCES = {
    "artificial_analysis_plans": ("Artificial Analysis Data API plans", plans._AA),
    "gemini_plans": ("Google's Gemini API plans for 3.1 Flash-Lite", plans._GEMINI),
}


def _canonical(value):
    # NaN and the infinities are not JSON, so nothing stored may hold one.
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _revision(data):
    """Identify the accepted data by the hash of its canonical JSON."""
    return digest(_canonical(data))


def _sealed(snapshot):
    """Add the hash of everything else in a snapshot, so that any change shows."""
    rest = {name: value for name, value in snapshot.items() if name != "checksum"}
    return {**rest, "checksum": digest(_canonical(rest))}


def _validate(snapshot, error):
    try:
        intact = (
            # True and 1.0 equal 1, and neither is the format that `run` writes.
            type(snapshot["format"]) is int
            and snapshot["format"] == _FORMAT
            and isinstance(snapshot["data"], dict)
            and isinstance(snapshot["health"], dict)
            and set(snapshot["data"]) <= set(snapshot["health"])
            and all(
                isinstance(part, dict) and _PARTS <= part.keys()
                for part in snapshot["data"].values()
            )
            and all(
                isinstance(state, dict) and _STATE <= state.keys()
                for state in snapshot["health"].values()
            )
            and snapshot["revision"] == _revision(snapshot["data"])
            and snapshot == _sealed(snapshot)
        )
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
        intact = False
    if not intact:
        raise error("The snapshot is incomplete or fails its revision or checksum")


def _line(lines, location):
    number = location["line"]
    return lines[number - 1] if 0 < number <= len(lines) else None


def _numbers_as_text(text):
    # Keep each number as written so no digit is lost before comparing.
    return json.loads(text, parse_float=str, parse_int=str)


def _pointed(value, location):
    try:
        value = benchmarks._at(value, location["pointer"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return "null" if value is None else value if isinstance(value, str) else None


def _whole(quote):
    return {quote}


# For each form of location, the ways to parse a page, to look the location up in
# it, and to split the text found there into the values that it states.
_PLACES = {
    "line": (page_lines, _line, _cells),
    "pointer": (_numbers_as_text, _pointed, _whole),
    "row": (
        published_tables._page_tables,
        published_tables._cell,
        lambda quote: set(re.split("[ %]+", quote)),
    ),
    "label": (published_tables._answers, published_tables._tally, _whole),
}


def _found(sha256, location, bodies, documents):
    """Return the text at one location of a captured body, or None, and its values."""
    if sha256 not in bodies:
        return None, set()
    form = next(form for form in _PLACES if form in location)
    parse, look_up, values = _PLACES[form]
    if (sha256, form) not in documents:
        documents[sha256, form] = parse(bodies[sha256])
    text = look_up(documents[sha256, form], location)
    return text, set() if text is None else values(text)


def _model_row(record, page, place):
    """Verify the model and the index edition at the cited score, including nulls."""
    match = re.fullmatch(
        r"/data/([0-9]+)/evaluations/artificial_analysis_intelligence_index",
        place["pointer"],
    )
    if not match or str(place["page"]) != page["pagination"]["page"]:
        return False
    row = page["data"][int(match[1])]
    creator = row["model_creator"]
    value = record["value"]
    version = artificial_analysis._model_edition(page["intelligence_index_version"])
    return (
        record["edition"] == ["index", "general", "AA Intelligence Index", version]
        and row["id"] == record["key"][-1]
        and value["agent"] is None
        and row["name"] == value["model_version"]
        and value["details"]
        == {
            "slug": row["slug"],
            "creator_id": None if creator is None else creator["id"],
            "creator_name": None if creator is None else creator["name"],
            "release_date": row["release_date"],
        }
        and value["base_ids"] == artificial_analysis._base_ids(row)
    )


def _board_row(record, page, place):
    """Check the row, edition, and input identities beside a quoted AA score."""
    match = re.fullmatch(
        r"/data/([0-9]+)/(?:coding_agent_index|evaluations/([0-9]+)/score)",
        place["pointer"],
    )
    if not match or str(place["page"]) != page["pagination"]["page"]:
        return False
    # The pointer already resolved to a number or an explicit null.
    row = page["data"][int(match[1])]
    value = record["value"]
    if row["id"] != record["key"][-1] or artificial_analysis._participant(row) != (
        value["model_version"],
        value["agent"],
    ):
        return False
    view, _, benchmark, version = record["edition"]
    index = page["coding_agent_index_version"]
    if match[2] is None:
        expected = {
            (item["name"], f"/data/{match[1]}/evaluations/{n}/score")
            for n, item in enumerate(row["evaluations"])
        }
        inputs = record.get("derivation", {}).get("inputs", ())
        return (
            view == "index"
            and version == index
            and len(inputs) == len(expected)
            and {(i["benchmark"], i["pointer"]) for i in inputs} == expected
        )
    evaluation = row["evaluations"][int(match[2])]
    name = evaluation["name"]
    return (
        view == "agent"
        and (
            name in (f"{benchmark} {version}", f"{benchmark} v{version}")
            or (
                name == benchmark and version == f"{artificial_analysis._INDEX} {index}"
            )
        )
        and evaluation["slug"] == value["details"]["slug"]
        and evaluation["agent_version"] == value["details"]["agent_version"]
    )


def _captured_row(record, board, place, label):
    """Check the harness, model, and component beside a captured index or score."""
    match = re.fullmatch(
        r"/rows/([0-9]+)(?:/components/([0-9]+))?/score", place["pointer"]
    )
    if not match:
        return False
    row = board["rows"][int(match[1])]
    if f"{row['harness']} · {row['model_name']}" != record["key"][-1]:
        return False
    names = {part["id"]: part["label"] for part in board["components"]}
    if match[2] is not None:
        return (
            "derivation" not in record
            and names[row["components"][int(match[2])]["id"]] == label
        )
    inputs = record.get("derivation", {}).get("inputs", ())
    expected = {
        (names[part["id"]], f"/rows/{match[1]}/components/{n}/score")
        for n, part in enumerate(row["components"])
    }
    return (
        label == f"{board['source']} {board['version']}"
        and len(inputs) == len(expected)
        and {(i["benchmark"], i["pointer"]) for i in inputs} == expected
    )


def _identifies(record, entry, documents, labels):
    """A matching number in another row or column does not verify a result."""
    place = entry["location"]
    if "row" in place:
        return (
            place["column"] == record["key"][-1]
            and place["row"] == labels[_edition(record)]
        )
    if "label" in place:
        return (
            place["among"] == record["edition"][3]
            and place["label"] == labels[_edition(record)]
            and entry["url"].endswith("/" + record["key"][-1])
        )
    if "page" in place:
        page = documents[entry["sha256"], "pointer"]
        if entry["url"] == artificial_analysis._MODELS_API:
            return _model_row(record, page, place)
        return _board_row(record, page, place)
    if "pointer" in place:
        return _captured_row(
            record,
            documents[entry["sha256"], "pointer"],
            place,
            labels[_edition(record)],
        )
    return True


def _check_smi(records, captures):
    """Verify each mark against its header, row, and exact guide binding."""
    pages = {c["url"]: c for c in captures}
    guide = pages[_smi.GUIDE + ".md"]
    matrix = pages[_smi.MATRIX + ".md"]
    bindings, blocks = _smi.expected(guide["text"], matrix["text"])
    for record in records:
        value = record["value"]
        if (
            value["deployment"] != "serverless"
            or value.get("reason") == "import_unverified"
        ):
            continue
        if value["base_id"] not in bindings:
            raise CollectionError(f"Missing SMI guide binding for {record['key']}")
        name, line, targets = bindings.pop(value["base_id"])
        expected = dict(value.get("targets", {}))
        if targets != expected.keys() or value.get("base_name", name) != name:
            raise CollectionError(f"Inconsistent SMI labels for {record['key']}")
        bound = False
        for entry in record["evidence"]:
            place = entry["location"]
            if "target" not in place:
                if (
                    entry["url"] == guide["url"]
                    and entry["sha256"] == guide["sha256"]
                    and place["line"] == line
                ):
                    bound = True
                continue
            block = blocks.get(place["header_line"])
            target = place["target"]
            if (
                block is None
                or target not in expected
                or entry["url"] != matrix["url"]
                or entry["sha256"] != matrix["sha256"]
                or not _smi.verifies(block, place, name, expected.pop(target))
            ):
                raise CollectionError(
                    f"Invalid SMI evidence for {record['key']} and {target}"
                )
        if expected or not bound:
            raise CollectionError(f"Incomplete SMI evidence for {record['key']}")
    if bindings:
        raise CollectionError(f"Missing SMI records for {sorted(bindings)}")


def _offer_rows(page, heading, parsed):
    """Index just the cited section by line, including the original column names."""
    start, lines = section_lines(page["text"], heading)
    return {
        (page["url"], page["sha256"], number): parsed[line.strip()]
        for number, line in enumerate(lines, start)
        if line.strip() in parsed
    }


def _check_offers(name, records, captures):
    """Check limits against the base row and the separately stated import rules."""
    pages = {page["url"]: page for page in captures}
    rows, rules, ranks = {}, {}, {}
    if name == "coreweave":
        guide = pages[coreweave._GUIDE + ".md"]
        rows["serverless"] = _offer_rows(guide, coreweave._SUPPORTED, captures.rows)
        requirements = coreweave._upload_requirements(guide["text"])
        rules["serverless"] = {
            **_receipt(guide),
            "location": {"sections": list(coreweave._UPLOAD_SECTIONS)},
        }
    else:
        for deploy, bases, heading, rules_url in (
            ("serverless", _smi.GUIDE, _smi.SUPPORTED, _smi.GUIDE),
            ("dedicated", fireworks._TRAINING, fireworks._BASES, fireworks._IMPORT),
        ):
            rows[deploy] = _offer_rows(pages[bases + ".md"], heading, captures.rows)
            page = pages[rules_url + ".md"]
            limits = ranks[deploy] = fireworks._rank_limits(page["text"], deploy)
            location = {"line": limits.line}
            if limits.end_line != limits.line:
                location["end_line"] = limits.end_line
            rules[deploy] = {**_receipt(page), "location": location}
    for record in records:
        if record["kind"] != "offering":
            continue
        offer = record["value"]
        deploy, base = offer["deployment"], offer["base_id"]
        for entry in record["evidence"]:
            address = entry["url"], entry["sha256"], entry["location"]["line"]
            row = rows[deploy].get(address, {})
            column = "Model ID (for API usage)" if name == "coreweave" else "Model ID"
            if row.get(column, "").strip("`") == base:
                break
        else:
            raise CollectionError(f"No matching row in the base table for {base}")
        if name == "coreweave":
            lower, upper = None, int(row["Maximum LoRA Rank"])
            if offer["upload_requirements"] != requirements:
                raise CollectionError(f"Unconfirmed upload requirements for {base}")
        else:
            limits = ranks[deploy]
            lower, upper = limits.lower, limits.upper
            if offer.get("default_max_rank") != limits.default:
                raise CollectionError(f"Unconfirmed default loading rank for {base}")
            if deploy == "serverless":
                upper = min(upper, int(row["Max LoRA rank"]))
                if offer["max_loaded_adapters"] != int(
                    row["Max adapters loaded at a time"]
                ):
                    raise CollectionError(f"Unconfirmed adapter count for {base}")
            elif "LoRA" not in row["Dedicated Training"].split(", "):
                raise CollectionError(f"Unconfirmed dedicated training for {base}")
        if (offer["min_rank"], offer["max_rank"]) != (lower, upper):
            raise CollectionError(f"Unconfirmed rank limits for {base}")
        entry["rule"] = rules[deploy]


def _check(records, captures, editions):
    """Re-read every quoted location and each field it has to state."""
    bodies = {
        c["sha256"]: c["text"] for c in captures if digest(c["text"]) == c["sha256"]
    }
    documents = {}
    labels = {tuple(e["key"]): e.get("listed_as") for e in editions}
    by_key = {tuple(e["key"]): e for e in editions}
    receipts = {(c["url"], c["sha256"], c["retrieved_at"]) for c in captures}
    for record in records:
        if record["kind"] == "measurements":
            _check_measurements(
                record, by_key[_edition(record)], receipts, bodies, documents
            )
            continue
        quoted = []
        for entry in record["evidence"]:
            place = entry["location"]
            text, stated = _found(entry["sha256"], place, bodies, documents)
            if text != entry["quote"] or not _identifies(
                record, entry, documents, labels
            ):
                raise CollectionError(f"No captured evidence for {record['key']}")
            if "target" in place:
                # A matrix cell cannot establish the limits stated in the guide.
                continue
            if entry["url"] == _smi.GUIDE + ".md":
                stated = stated | {_smi.label(cell) for cell in stated}
            quoted.append(stated)
        fields, value = record["verified_fields"], record["value"]
        values = {
            field: "null" if value[field] is None else str(value[field])
            for field in fields
        }
        if record["kind"] == "count":
            # Which of its two numbers is the total depends on their order.
            whole = f"{value['numerator']} of {value['denominator']}"
            values = dict.fromkeys(fields, whole)
        # One quotation has to state every field, so that two rows cannot each
        # vouch for a part of the record.
        unstated = min(
            (
                [field for field in fields if values[field] not in stated]
                for stated in quoted
            ),
            key=len,
            default=fields,
        )
        if unstated:
            raise CollectionError(
                f"The captured evidence does not state {unstated[0]} of {record['key']}"
            )
        for given in record.get("derivation", {}).get("inputs", ()):
            sha256 = record["evidence"][0]["sha256"]
            location = {"pointer": given["pointer"]}
            expected = "null" if given["score"] is None else given["score"]
            if _found(sha256, location, bodies, documents)[0] != expected:
                raise CollectionError(f"No captured input for {record['key']}")


def _measurement_value(entry, receipts, bodies, documents):
    """Recover the typed value from a receipt, preserving a published null."""
    url, sha = entry["url"], entry["sha256"]
    if (url, sha, entry["retrieved_at"]) not in receipts or sha not in bodies:
        raise CollectionError("Unverified capture")
    place, quote = entry["location"], entry["quote"]
    if "start" in place:
        pointer = place.get("pointer")
        key = (sha, "text", pointer)
        if key not in documents:
            text = benchmarks._text_document(bodies[sha], pointer)
            documents[key] = _text_tables._Document(text)
        return documents[key].verify(place, quote)
    if place.get("directory"):
        value = _directory(url)
    else:
        if sha not in documents:
            documents[sha] = benchmarks._parse(bodies[sha])
        value = benchmarks._at(documents[sha], place["pointer"])
    if quote != ("null" if value is None else value):
        raise CollectionError("Unverified measurement citation")
    return value


def _position(entry):
    place = entry["location"]
    if "start" in place:
        return entry["url"], place.get("pointer"), place["header_line"], place["line"]
    return entry["url"], place["pointer"].rpartition("/")[0]


def _identity_rows(record, identity, quoted):
    """Bind the identity to its row or to a separate metadata file."""
    value = record["value"]
    if "participant" not in value:
        model = "@".join(quoted(entry) for entry in identity)
        if model != value["model_version"] or model != record["key"][-1]:
            raise CollectionError("Model differs from its citation")
        if len(identity) == 1:
            return {_position(identity[0])}
        if len(identity) != 2 or identity[0]["url"] != identity[1]["url"]:
            raise CollectionError("Expected one model metadata file")
        return set()

    details = value["participant"]
    participant = _benchmarks.Participant(
        **details, source_snapshot=record["evidence"][0]["source_snapshot"]
    )
    if (
        participant.report_id != record["key"][-1]
        or participant.model_version != value["model_version"]
    ):
        raise CollectionError("Report identity differs from the tested participant")
    fields = {entry["location"]["field"]: quoted(entry) for entry in identity}
    if len(fields) != len(identity) or any(
        fields.get(name) != details[name]
        for name in ("report_id", "name", "version", "configuration")
    ):
        raise CollectionError("Participant differs from its citation")
    if not identity[0]["location"].get("directory"):
        return {_position(c) for c in identity}
    url = identity[0]["url"]
    if (
        "version" not in fields
        or any(c["url"] != url for c in identity)
        or any(
            c["url"].rpartition("/")[0] != url.rpartition("/")[0]
            for c in record["evidence"]
        )
    ):
        raise CollectionError("Inconsistent report metadata")
    return set()


def _check_measurements(record, edition, receipts, bodies, documents):
    """Verify each cell alongside its participant, even when two scores are equal."""
    quoted = partial(
        _measurement_value, receipts=receipts, bodies=bodies, documents=documents
    )
    value = record["value"]
    remaining = set(value["scores"])
    if (
        remaining != edition["metrics"].keys()
        or record["key"][1:-1] != edition["key"]
        or ("participant" in value) != (edition["view"] == "participant")
    ):
        raise CollectionError("Measurement group differs from its edition")
    first = record["evidence"][0]
    rows = _identity_rows(record, first["identity"], quoted)
    for entry in record["evidence"]:
        location = entry["location"]
        name = location["metric"]
        rows.add(_position(entry))
        if "parser" in edition:
            if (
                entry.get("parser") != edition["parser"]
                or location["unit"] != edition["metrics"][name]["unit"]
                or location["heading"] != name
            ):
                raise CollectionError("Unexpected parser, unit, or column")
        elif location["pointer"].rpartition("/")[2] != benchmarks._field(name):
            raise CollectionError("Unexpected measurement column")
        if (
            name not in remaining
            or len(rows) != 1
            or first["identity"] != entry["identity"]
            or first.get("source_snapshot") != entry.get("source_snapshot")
            or quoted(entry) != value["scores"][name]
        ):
            raise CollectionError(f"No captured measurement for {record['key']}")
        remaining.remove(name)
    if remaining:
        raise CollectionError(f"Missing metric evidence for {record['key']}")


def _collect(name, options, saved, log, source):
    """Collect one source, index its records, and check them against the capture."""
    try:
        with capturing(saved) as captures:
            try:
                if name in _SOURCES:
                    report = source.collect(**options)
                else:
                    report = benchmarks._invoke(
                        source.collect, benchmarks.Table, captures, **options
                    )
            finally:
                log.extend(captures)
        # _invoke already rejected a partial collection from a caller.
        pages = (
            captures
            if name not in _SOURCES
            else [capture for capture in captures if "error" not in capture]
        )
        records, meta, review, lines = source.records(report, pages)
        try:
            # Whatever is accepted has to survive storage as UTF-8.
            _canonical([records, meta, review]).encode("utf-8")
        except ValueError:
            raise CollectionError(
                "The source sent a value that cannot be stored"
            ) from None
        found = {}
        for record in records:
            key = tuple(record["key"])
            if key in found:
                raise CollectionError(f"Duplicate identity {record['key']}")
            found[key] = record
        _check(records, pages, meta["editions"])
        if name == "fireworks":
            _check_smi(records, pages)
        if name in ("coreweave", "fireworks"):
            _check_offers(name, records, captures)
    except RecursionError:
        # How deep a parser goes depends on the interpreter and its stack.
        raise CollectionError("The source sent a document nested too deeply") from None
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
    ) as error:
        if name in _SOURCES:
            raise
        # Keep details of the caller's data out of diagnostics.
        raise CollectionError(
            f"Could not collect {name} ({type(error).__name__})"
        ) from None
    return _Read(found, meta, review, lines, captures.rows)


def _still_named(record, read):
    """
    Return the lines that still name a removed base, unless a row explains it.

    If the collector parsed a row for that base, the row explains why the offer
    is gone, and there is nothing to return. Otherwise the page may have a new
    layout, so every line counts, even a row that was parsed for another base.
    An ID that goes on, as in `Lab/Base-mini` or `Lab/Base.1`, is another base.
    """
    *group, base = record["key"]
    # Underscores can be emphasis. A dot can end a sentence or start ".md".
    pattern = rf"(?<![^\W_]|[.-]){re.escape(base)}(?![-_]*[^\W_]|\.\d)"
    name = re.compile(pattern, re.ASCII)
    named = [line for line in read.lines.get(tuple(group), ()) if name.search(line)]
    for line in named:
        for heading, cell in read.parsed.get(line.strip(), {}).items():
            if heading.startswith("Model ID") and cell.strip("`") == base:
                return []
    return named


def _edition(record):
    return tuple(record["edition"]) if "edition" in record else None


def _method(edition):
    """Describe how a score or count was obtained, apart from the source revision."""
    fields = (
        "basis",
        "credit",
        "formula",
        "higher_is_better",
        "metrics",
        "population",
        "scale",
        "settings",
        "unit",
    )
    # Keep approval IDs stable for existing JSON tables.
    return {key: edition.get(key) for key in fields} | {
        key: edition[key] for key in ("means", "parser") if key in edition
    }


def _proposal(previous, read, changes, added, corrected, removed):
    """Include each caller-visible change and identify the proposal as a whole."""
    for reason, records in (("added", added), ("removed", removed)):
        changes.extend(
            {"reason": reason, "key": r["key"], "value": r["value"]} for r in records
        )
    changes.extend(
        {
            "reason": "corrected",
            "key": r["key"],
            "changed": [earlier["value"], r["value"]],
        }
        for earlier, r in corrected
        if earlier["value"] != r["value"]
        and (
            "participant" not in r["value"]
            or earlier["value"]["scores"] != r["value"]["scores"]
        )
    )
    if not changes:
        return None
    urls = {
        tuple(e["key"]): e["source_url"]
        for e in (*previous.get("editions", ()), *read.meta["editions"])
    }
    for event in changes:
        if "edition" in event:
            event["url"] = urls[tuple(event["edition"])]
        elif "key" in event:
            event["url"] = urls[tuple(event["key"][1:-1])]

    # Reordering the same rows must not invalidate a decision. A different
    # set of pages, readings, or methods needs a new one.
    return _revision(
        [
            _revision(previous),
            read.meta["sources"],
            sorted((r["key"], r["value"]) for r in read.records.values()),
            sorted(
                (e["key"], e["source_url"], _method(e)) for e in read.meta["editions"]
            ),
        ]
    )


def _stage(name, previous, read):
    """Compare a collection with the accepted records without changing either."""
    previous, current = previous or {}, read.records
    old = {tuple(r["key"]): r for r in previous.get("records", ())}
    gone = {
        tuple(r["key"]): r
        for group in ("withdrawn", "frozen")
        for r in previous.get(group, ())
    }
    if old and not current:
        raise CollectionError("The source returned no records")
    before = {_edition(r) for r in old.values()} - {None}
    after = {_edition(r) for r in current.values()} - {None}
    changes = []
    if name == "fireworks":
        # A named base can remain in review even when all its marks are
        # blocked. Only disappearance from the guide is a normal withdrawal.
        def serverless(records):
            return {
                key[3]: set(record["value"].get("targets", {}))
                for key, record in records.items()
                if key[2] == "serverless"
                and record["value"].get("reason") != "import_unverified"
            }

        earlier, later = serverless(old), serverless(current)
        lost = [
            [base, target]
            for base in sorted(earlier.keys() & later.keys())
            for target in sorted(earlier[base] - later[base])
        ]
        if lost:
            changes.append({"reason": "lost_target_coverage", "pairs": lost})
    if before:
        # A new or retired edition changes what the scores measure.
        changes += [
            {"reason": reason, "edition": list(edition)}
            for reason, editions in (
                ("new_edition", after - before),
                ("retired_edition", before - after),
            )
            for edition in sorted(editions)
        ]
    # The live board already ties its settings to the index edition.
    # A table's grading rules can change under an unchanged row label.
    measurements = any("metrics" in e for e in read.meta["editions"])
    if before and (name in published_tables._TABLES or measurements):
        methods = {tuple(e["key"]): _method(e) for e in previous["editions"]}
        for edition in read.meta["editions"]:
            key = tuple(edition["key"])
            if key not in methods or key not in after:
                continue
            prior = methods[key]
            method = _method(edition)
            changed = {
                field: [prior.get(field), method.get(field)]
                for field in sorted(prior.keys() | method.keys())
                if prior.get(field) != method.get(field)
            }
            if changed:
                changes.append(
                    {
                        "reason": "method_changed",
                        "edition": list(key),
                        "changed": changed,
                    }
                )
    changed_methods = {
        tuple(item["edition"]) for item in changes if item["reason"] == "method_changed"
    }
    added, corrected, unchanged, removed, frozen = [], [], [], [], []
    for key, record in sorted(current.items()):
        accepted = old.get(key)
        if accepted is None:
            added.append(record)
            # A row that returns is compared with the row that left.
            earlier = gone.get(key)
        elif accepted["value"] == record["value"] and not (
            measurements and _edition(record) in changed_methods
        ):
            # The basis and the formula are this package's words about the value.
            kept = {**accepted, "basis": record["basis"]}
            if "derivation" in record:
                formula = record["derivation"]["formula"]
                kept["derivation"] = {**accepted["derivation"], "formula": formula}
            unchanged.append(kept)
            continue
        else:
            corrected.append((accepted, record))
            earlier = accepted
        if (
            earlier is not None
            and "participant" in record["value"]
            and earlier["value"]["participant"] != record["value"]["participant"]
        ):
            changes.append(
                {
                    "reason": "identity_changed",
                    "key": list(key),
                    "from": earlier["value"]["participant"],
                    "to": record["value"]["participant"],
                }
            )
        if earlier is not None and earlier.get("label") != record.get("label"):
            changes.append(
                {
                    "reason": "relabelled",
                    "key": list(key),
                    "from": earlier.get("label"),
                    "to": record.get("label"),
                }
            )
        if earlier is not None and "label" in record:
            if (
                earlier["value"]["score"] is not None
                and record["value"]["score"] is None
            ):
                changes.append({"reason": "missing_score", "key": list(key)})
            old_details = earlier["value"]["details"]
            details = record["value"]["details"]
            if any(
                old_details.get(k) != details.get(k)
                for k in (
                    "agent_version",
                    "slug",
                    "variant_of",
                    "provider",
                    "creator_name",
                    "creator_id",
                    "release_date",
                )
            ):
                changes.append(
                    {
                        "reason": "configuration_changed",
                        "key": list(key),
                        "from": old_details,
                        "to": details,
                    }
                )
    for key, accepted in sorted(old.items()):
        if key not in current:
            (frozen if _edition(accepted) in before - after else removed).append(
                accepted
            )
    if len(removed) > min(_MOST_REMOVED, len(old) // 2):
        # So many rows vanishing at once is more often a partial response.
        changes.append(
            {
                "reason": "mass_withdrawal",
                "removed": [record["key"] for record in removed],
                "of": len(old),
            }
        )
    # An edition that returns lists its rows anew, and a frozen row that it
    # leaves out is withdrawn. Such a row had left the accepted ones before, so
    # it does not count towards a mass withdrawal.
    removed += [
        record
        for record in previous.get("frozen", ())
        if _edition(record) in after and tuple(record["key"]) not in current
    ]
    still = [
        {"key": record["key"], "lines": lines}
        for record in removed
        if (lines := _still_named(record, read))
    ]
    if still:
        # The page still names these bases, so its layout may have changed instead.
        changes.append({"reason": "still_named", "named": still})
    labels = {
        (_edition(r), tuple(r["label"])): r["key"]
        for r in (*gone.values(), *removed)
        if "label" in r and tuple(r["key"]) not in current
    }
    for record in added:
        # The same name under a new identifier may or may not be the same subject,
        # whether the earlier row left in this run or in an earlier one.
        match = "label" in record and (_edition(record), tuple(record["label"]))
        if match in labels:
            changes.append(
                {
                    "reason": "identity_changed",
                    "label": record["label"],
                    "from": labels[match],
                    "to": record["key"],
                }
            )

    def identified(item, base):
        if item["reason"] == "lost_target_coverage":
            # Parallel readings with the same date can disagree on support.
            base = digest(_canonical(previous))
        mark = digest(json.dumps([name, base, item], sort_keys=True))[:16]
        return {"id": mark, "source": name, **item}

    # An approval names the content it was given for. A change is also bound to
    # the accepted state it departs from, so the same change at a later date
    # needs a new approval. What a collector reports describes the source as
    # it stands, so that approval lasts while the description stays the same.
    base = previous.get("accepted_at")
    if measurements:
        base = _proposal(previous, read, changes, added, corrected, removed)
    review = [
        *(identified(item, None) for item in read.review),
        *(identified(item, base) for item in changes),
    ]
    return _Staged(added, corrected, unchanged, removed, frozen, review)


def _reworded(previous, staged, meta):
    """
    Tell whether this package now describes accepted data in other words.

    The address and the date of an edition belong to its accepted reading, so
    they do not count.
    """

    def described(edition):
        dated = ("source_url", "source_date")
        return {name: value for name, value in edition.items() if name not in dated}

    accepted = {tuple(e["key"]): described(e) for e in previous["editions"]}
    return staged.unchanged != previous["records"] or any(
        accepted.get(tuple(edition["key"]), described(edition)) != described(edition)
        for edition in meta["editions"]
    )


def _confirm(staged, first, again, rechecked):
    """Require a separate read to show the same changes."""
    editions = {tuple(e["key"]): e for e in again.meta["editions"]}
    for edition in first.meta["editions"]:
        other = editions.get(tuple(edition["key"]), {})
        if other.get("source_date") != edition.get("source_date"):
            raise CollectionError(
                f"A second read did not confirm the date of {edition['key']}"
            )
        if other and _method(other) != _method(edition):
            raise CollectionError(
                f"A second read did not confirm the method of {edition['key']}"
            )
    # A correction belongs to a comparison. Mixing it with a row that the
    # second read contradicts can produce a ranking that neither read supports.
    for record in first.records.values():
        second = again.records.get(tuple(record["key"]))
        if second is None or second["value"] != record["value"]:
            raise CollectionError(f"A second read did not confirm {record['key']}")
    for record in [*staged.removed, *staged.frozen]:
        lines = _still_named(record, again)
        # A maintainer may have approved the lines that the first read showed.
        if tuple(record["key"]) in again.records or (
            lines and lines != _still_named(record, first)
        ):
            raise CollectionError(f"A second read still names {record['key']}")
    # A new row can cast doubt on a withdrawal or a label even when every
    # score from the first read still matches. Only the first read was approved.
    approved = {item["id"] for item in staged.review}
    for item in rechecked.review:
        if item["id"] not in approved:
            raise CollectionError(f"A second read raised {item['reason']}")


def _past(record, ended, when):
    return {
        "value": record["value"],
        "evidence": record["evidence"],
        **({"method": record["method"]} if "method" in record else {}),
        "observed_at": record["observed_at"],
        ended: when,
    }


def _accept(previous, staged, meta, now):
    """Build the next accepted data for one source, keeping every earlier value."""
    previous = previous or {"editions": [], "withdrawn": [], "frozen": []}
    methods = {
        tuple(e["key"]): {
            k: e[k]
            for k in ("credit", "settings", "metrics", "parser", "means")
            if k in e
        }
        for e in previous["editions"]
        if "metrics" in e
    }

    def historical(record):
        # A later method can give the same number a different meaning.
        if record["kind"] == "measurements" and "method" not in record:
            return {**record, "method": methods[_edition(record)]}
        return record

    gone = {
        tuple(record["key"]): (group, record)
        for group in ("withdrawn", "frozen")
        for record in previous[group]
    }
    records = list(staged.unchanged)
    for record in staged.added:
        group, returned = gone.pop(tuple(record["key"]), (None, None))
        history = []
        if returned is not None:
            ended = f"{group}_at"
            history = [*returned["history"], _past(returned, ended, returned[ended])]
        records.append({**record, "observed_at": now, "history": history})
    for accepted, record in staged.corrected:
        history = [
            *accepted["history"],
            _past(historical(accepted), "replaced_at", now),
        ]
        records.append({**record, "observed_at": now, "history": history})
    for record in staged.removed:
        # It was frozen until now if its edition has returned without it.
        gone.pop(tuple(record["key"]), None)
    kept = {"withdrawn": [], "frozen": []}
    for group, record in gone.values():
        kept[group].append(record)
    kept["withdrawn"] += [
        {**historical(r), "withdrawn_at": now} for r in staged.removed
    ]
    kept["frozen"] += [{**historical(r), "frozen_at": now} for r in staged.frozen]
    for group in (records, *kept.values()):
        group.sort(key=lambda record: record["key"])
    described = {
        tuple(edition["key"]): edition
        for edition in (*previous["editions"], *meta["editions"])
    }
    held = {_edition(record) for record in (*records, *kept["frozen"])} - {None}
    return {
        "accepted_at": now,
        "sources": meta["sources"],
        "editions": [described[edition] for edition in sorted(held)],
        "records": records,
        **kept,
    }


def _brief(record):
    return {name: record[name] for name in ("key", "value", "evidence")}


def _changes(staged):
    """List staged changes with the evidence for each revision."""
    corrected = []
    for accepted, record in staged.corrected:
        old, new = accepted["value"], record["value"]
        if old == new:
            # A new method needs fresh evidence even if the value stayed the same.
            continue
        corrected.append(
            {
                "key": record["key"],
                "changed": {
                    field: [old.get(field), new.get(field)]
                    for field in sorted({*old, *new})
                    if old.get(field) != new.get(field)
                },
                "previous": {
                    **_brief(accepted),
                    "observed_at": accepted["observed_at"],
                },
                "current": _brief(record),
            }
        )
    return {
        "added": [_brief(record) for record in staged.added],
        "corrected": corrected,
        "removed": [_brief(record) for record in staged.removed],
        "frozen": [_brief(record) for record in staged.frozen],
        "unchanged": len(staged.unchanged),
    }


def daily(accepted=None, **options):
    """
    Refresh the public catalogs and benchmark tables for the scheduled workflow.

    Pass the last publication or `None`, and any options of `run` except
    `sources`. The result has the same form as that of `run`. Nothing is written.

    On the first check of a table, compare against its shipped reading. Keep
    that reading with its dates and evidence if the check fails. Later runs
    always start from the last publication, even after a package upgrade.

    # Raises
    - `ValueError` if a source would have to be withheld from a public run.
    """
    if accepted is not None:
        _validate(accepted, ValueError)
    data = dict(accepted["data"]) if accepted else {}
    health = dict(accepted["health"]) if accepted else {}
    # The report and the staged snapshot are themselves public artifacts.
    # Filtering just the final publication would let private data reach them.
    if any(n not in _SOURCES or _SOURCES[n].terms for n in {*health, *_DAILY}):
        raise ValueError("The daily publication takes only public sources")
    missing = set(_DAILY).intersection(published_tables._TABLES) - health.keys()
    if missing:
        shipped = bundled()
        _validate(shipped, ValueError)
        for name in sorted(missing & shipped["data"].keys()):
            data[name] = shipped["data"][name]
            health[name] = shipped["health"][name]
    start = _sealed(
        {"format": _FORMAT, "revision": _revision(data), "data": data, "health": health}
    )
    result = run(start, sources=_DAILY, **options)
    # The report compares publications, including the first addition of a
    # table whose values are identical to those in the package.
    previous = accepted["revision"] if accepted else None
    report = result["report"]
    report.update(previous_revision=previous, changed=previous != report["revision"])
    return result


def private_board(
    directory,
    *,
    api_key,
    source="artificial_analysis",
    dry_run=False,
    first_publication=False,
    **options,
):
    """
    Refresh one AA board in a directory for one authorized reader.

    Choose `artificial_analysis_models` for the free Intelligence Index or
    `artificial_analysis` for the paid coding agent board (the default).
    Use a dedicated private directory with one writer. Pass the options of
    `run` other than `accepted` and `sources`. Set `first_publication` once
    to start without a previous snapshot. Use `dry_run` to preview changes
    without writing any files, including before the first publication.

    # Returns
    - The private report. Check `alerts` after every run. A held or failed
      reading keeps the earlier data and updates its status.

    # Raises
    - `ValueError` for a missing or unrelated snapshot.
    - `CollectionError` if the first publication fails or the stored copy
      differs from the accepted snapshot.
    """

    if source not in _BOARDS:
        raise ValueError("Choose a private AA board")

    def collect(previous):
        if previous is not None and set(previous["health"]) != {source}:
            raise ValueError("Use a separate directory for the private board")
        return run(previous, sources={source: {"api_key": api_key}}, **options)

    return _local(directory, collect, dry_run, first_publication)


def _local(directory, collect, dry_run, first_publication):
    """Advance one private history, checking both the starting and stored copies."""
    previous = load(directory)
    if previous is None and not (first_publication or dry_run):
        raise ValueError("Check the missing history before setting first_publication")
    result = collect(previous)
    if not dry_run:
        if previous is None and not result["snapshot"]["data"]:
            raise CollectionError("Check a dry run before starting the private history")
        # A caller's usual umask may allow other users to read new files.
        Path(directory).mkdir(mode=0o700, parents=True, exist_ok=True)
        save(result, directory)
        if load(directory) != result["snapshot"]:
            raise CollectionError("The stored copy differs from the accepted snapshot")
    return result["report"]


def _health(state, status, now, captures, error, *, waiting=(), approved=()):
    """Advance one source's history while retaining the last confirmed evidence."""
    confirmed = status in _CONFIRMED
    return {
        "status": "current" if confirmed else status,
        "checked_at": now,
        "confirmed_at": now if confirmed else state.get("confirmed_at"),
        "failing_since": None if confirmed else state.get("failing_since") or now,
        "failures": 0 if confirmed else state.get("failures", 0) + 1,
        "error": error,
        "review": list(waiting),
        "approved": list(approved),
        "captures": (
            [_receipt(capture) for capture in captures]
            if confirmed
            else state.get("captures", [])
        ),
        # A snapshot from before this record has none, so it starts here.
        "runs": [
            *state.get("runs", ()),
            {
                "at": now,
                "status": status,
                # A source without any confirmation waits since its first run.
                "unconfirmed_since": state.get("confirmed_at")
                or state.get("failing_since")
                or now,
            },
        ][-_RUNS_RECORDED:],
    }


def _fireworks_pages(captures):
    return [
        (page["url"], page["sha256"])
        for page in captures
        if "sha256" in page and page["url"].startswith("https://docs.fireworks.ai/")
    ]


def _observe_fireworks(tracker, run, captures):
    """Compare each document with its last read, even after a partial collection."""
    seen = tracker.setdefault("pages", {})
    pages = _fireworks_pages(captures)
    compared = {url for url, _ in pages if url in seen}
    changed = {url for url, sha in pages if url in seen and sha != seen[url]}
    # Check both passes against the previous run, then keep the last read.
    seen.update(pages)
    # A failed fetch or an optional List Models check can stop collection
    # without the reader rejecting the documentation.
    rejected = run["status"] == "failed" and bool(pages) and len(pages) == len(captures)
    if rejected:
        tracker.setdefault("first_failed_at", run["at"])
    run["documentation"] = {
        "compared": len(compared),
        "changed": sorted(changed),
        "rejected": rejected,
        "first_failed_at": tracker.get("first_failed_at"),
    }
    if run["status"] in _CONFIRMED:
        tracker.pop("first_failed_at", None)


def _check_wait(recheck_after):
    if isinstance(recheck_after, bool) or not isinstance(recheck_after, (int, float)):
        raise TypeError("Give recheck_after as a number of seconds")
    if not 0 <= recheck_after <= _LONGEST_WAIT:
        raise ValueError("Give recheck_after as zero seconds to one day")


def _registry(catalog):
    """Extend this run without changing defaults or publication eligibility."""
    if catalog is None:
        return _SOURCES
    registry = dict(_SOURCES)
    reserved = (
        set(_ACCESS_SOURCES)
        | set(_PLAN_SOURCES)
        | set(terms._by_source(terms.PUBLISHED))
        | set(_catalogs.sources())
    )
    for name, collect in catalog.collectors.items():
        if name in registry or name in reserved:
            raise ValueError(f"Source name already in use: {name}")
        registry[name] = _Source(
            {
                **_unknown(name),
                "title": name,
                "refreshed": "on_demand",
                "reason": "Caller-supplied collector.",
            },
            collect,
            partial(_measurements, catalog=catalog, source=name),
            "Caller-supplied data.",
        )
    return registry


def _notify(name, events, prior, state, policy):
    """Announce a proposal once, including while it awaits a decision."""
    sent = set(prior.get("notified", ()))
    # Neither a skipped poll nor an outage resolves a pending change.
    retained = sent.copy() if events is None or state["status"] == "failed" else set()
    events = events or []
    if state["status"] == "failed":
        events = [{"reason": "failed", "source": name, "error": state["error"]}]
    if state["stale"]:
        events = [*events, {"reason": "stale", "source": name}]
    notices = []
    for item in events:
        if item["reason"] not in policy.notify:
            continue
        # Review IDs bind the entire proposal. Notifications concern one change.
        mark = _revision({k: v for k, v in item.items() if k != "id"})[:16]
        retained.add(mark)
        if mark not in sent:
            notices.append(item if "id" in item else {"id": mark, **item})
    state["notified"] = sorted(retained)
    return notices


def run(
    accepted=None,
    *,
    sources=None,
    catalog=None,
    policy=None,
    approved=(),
    now=None,
    stale_after=timedelta(days=2),
    recheck_after=0,
    replay=None,
):
    """
    Collect the chosen sources and stage their changes against the last accepted snapshot.

    Nothing is written and `accepted` is left unchanged, so every call is a dry
    run until you store or publish the returned snapshot.

    # Parameters
    - `accepted`: the last accepted snapshot, or `None` for the first run.
    - `catalog`: an optional benchmarks.Catalog. With a catalog the default
      sources are its collectors. Explicit names can also select built-in sources.
    - `policy`: a benchmarks.Policy for the caller's collectors. It selects
      review items and the events returned in report["notifications"].
    - `sources`: one source name, several names, or a mapping from each name
      to keyword arguments for its collector, such as
      `{"artificial_analysis_models": {"api_key": key}}`. The default checks CoreWeave
      and Fireworks. Use `daily` for the scheduled set of public sources.
    - `approved`: the `id` of each review item a maintainer accepts. The
      snapshot keeps an approval while its item is still raised, and through
      runs that cannot read the source.
    - `now`: the time of this run as ISO 8601 text with a UTC offset, such as
      `2026-12-23T06:00:00+00:00` or the same with `Z`. Which other spellings
      are read depends on the Python version. The time is stored in UTC and
      may not precede the accepted snapshot.
    - `stale_after`: a `timedelta`, how long a source may go unconfirmed
      before it is flagged.
    - `recheck_after`: seconds to wait before the second read that confirms
      changes, from zero to one day.
    - `replay`: saved captures, each with `url` and either `text` or `error`,
      to use in place of the network.

    # Returns
    - A JSON-compatible dictionary. `snapshot` is the next accepted state.
      A source that fails, awaits review, or cannot be confirmed keeps its
      last accepted data and date. `report` lists additions, corrections,
      removals, review items, approvals, and failures by source. `unmatched`
      lists each approval that names no item of the chosen sources, and
      `alerts` names every source that needs a maintainer. `inventory` lists
      every source of this package, as the function of that name does. `bodies`
      maps each SHA-256 to the text that was fetched.

    # Raises
    - `ValueError` or `TypeError` for a request that cannot succeed. Nothing
      has been read by then.
    """
    if accepted is not None:
        _validate(accepted, ValueError)
        if "coverage_at" in accepted:
            raise ValueError("Use coverage.refresh for price coverage snapshots")
    moment = _instant(utc_now() if now is None else now)
    now = moment.isoformat()
    registry = _registry(catalog)
    if policy is not None and (
        catalog is None or not isinstance(policy, benchmarks.Policy)
    ):
        raise ValueError("Supply a benchmarks.Policy with a caller catalog")
    if sources is None:
        sources = _HOSTS if catalog is None else tuple(catalog.collectors)
    if catalog is not None and policy is None:
        policy = benchmarks.Policy()
    if isinstance(sources, str):
        sources = (sources,)
    named = isinstance(sources, Mapping)
    chosen = dict(sources) if named else dict.fromkeys(sources)
    chosen = {name: options or {} for name, options in chosen.items()}
    unknown = sorted(set(chosen) - set(registry))
    if unknown:
        raise ValueError(f"Unknown sources {unknown}")
    for name, options in chosen.items():
        try:
            inspect.signature(registry[name].collect).bind(**options)
        except TypeError:
            # The options may hold a key, so they are not echoed.
            raise ValueError(
                f"The options for {name} do not fit its collector"
            ) from None
        if registry[name].check is not None:
            registry[name].check(**options)
    if not isinstance(stale_after, timedelta):
        raise TypeError("Give stale_after as a timedelta")
    _check_wait(recheck_after)
    approved = {approved} if isinstance(approved, str) else set(approved)
    if not all(isinstance(mark, str) for mark in approved):
        raise TypeError("Give each approval as the id of a review item")
    saved = None if replay is None else saved_responses(replay)
    data = dict(accepted["data"]) if accepted else {}
    health = {}
    if accepted:
        health = {name: dict(state) for name, state in accepted["health"].items()}
        if any(_instant(state["checked_at"]) > moment for state in health.values()):
            raise ValueError("The run is dated before the accepted snapshot")
    outcomes, bodies, pending, granted = {}, {}, [], []
    notifications = []
    for name, options in chosen.items():
        rules = policy if name not in _SOURCES else None
        state = health.get(name, {})
        previous = data.get(name)
        waiting, kept = list(state.get("review", ())), set(state.get("approved", ()))
        log, confirmed, staged = [], 0, None
        outcome = {kind: [] for kind in _CHANGES}
        outcome.update(unchanged=0, review=[], approved=[], error=None)
        if name == "fireworks":
            outcome.update(smi_rule=_smi.RULE, last_confirmed=state.get("confirmed_at"))
        try:
            first = _collect(name, options, saved, log, registry[name])
            if "smi" in first.meta:
                layout = first.meta["smi"]
                outcome["smi"] = layout
                prior = state.get("smi")
                if prior and prior != layout:
                    outcome["previous_smi"] = prior
                if prior and prior["legend"] and not layout["legend"]:
                    raise CollectionError("The confirmed SMI legend is missing")
            confirmed = len(log)
            staged = _stage(name, previous, first)
            outcome.update(_changes(staged))
            # An approval stays in force while the same item is raised.
            review = staged.review
            if rules is not None:
                review = [r for r in review if r["reason"] in rules.review]
            raised = {item["id"] for item in review}
            allowed = sorted((approved | kept) & raised)
            outcome["approved"] = allowed
            outcome["review"] = [r for r in review if r["id"] not in allowed]
            waiting = [item["id"] for item in outcome["review"]]
            if outcome["review"]:
                status = "held"
            elif any(outcome[kind] for kind in _CHANGES) or (
                previous is not None and _reworded(previous, staged, first.meta)
            ):
                if recheck_after and saved is None:
                    time.sleep(recheck_after)
                again = _collect(name, options, saved, log, registry[name])
                if first.meta.get("smi", {}).get("legend") != again.meta.get(
                    "smi", {}
                ).get("legend"):
                    raise CollectionError(
                        "A second read did not confirm the SMI legend"
                    )
                _confirm(staged, first, again, _stage(name, previous, again))
                data[name] = _accept(previous, staged, first.meta, now)
                status = "updated"
            else:
                status = "current"
        except CollectionError as error:
            status = "failed"
            outcome.update({kind: [] for kind in _CHANGES}, error=str(error))
        if staged is None:
            # Nothing could be staged, so the items of the last read still
            # stand, and an approval of one of them waits for the source.
            outcome["approved"] = sorted(kept | approved & set(waiting))
            waiting = [mark for mark in waiting if mark not in approved]
        health[name] = _health(
            state,
            status,
            now,
            log[:confirmed],
            outcome["error"],
            waiting=waiting,
            approved=outcome["approved"],
        )
        if name == "fireworks":
            tracker = deepcopy(state.get("observed", {}))
            # Before tracking began only a confirmed run kept its own reads.
            if not tracker and state.get("status") == "current":
                tracker["pages"] = dict(_fireworks_pages(state["captures"]))
            _observe_fireworks(tracker, health[name]["runs"][-1], log)
            health[name]["observed"] = tracker
        confirmed_layout = (
            outcome.get("smi") if status in _CONFIRMED else state.get("smi")
        )
        if confirmed_layout:
            health[name]["smi"] = confirmed_layout
        if rules is not None:
            outcome["events"] = staged.review if staged and status != "failed" else []
        pending += outcome["review"]
        granted += outcome["approved"]
        outcomes[name] = {
            "status": status,
            **outcome,
            "captures": [_receipt(capture) for capture in log],
        }
        bodies.update(
            (capture["sha256"], capture["text"]) for capture in log if "text" in capture
        )
    alerts = []
    for name, state in health.items():
        confirmed_at = state["confirmed_at"]
        state["stale"] = (
            confirmed_at is None or moment - _instant(confirmed_at) > stale_after
        )
        if catalog is not None and name in catalog.collectors:
            notifications.extend(
                _notify(
                    name,
                    outcomes.get(name, {}).get("events"),
                    accepted["health"].get(name, {}) if accepted else {},
                    state,
                    policy,
                )
            )
        if state["status"] != "current" or state["stale"]:
            alerts.append(
                {
                    "source": name,
                    **{
                        field: state[field]
                        for field in (
                            "status",
                            "stale",
                            "confirmed_at",
                            "failing_since",
                            "failures",
                            "error",
                            "review",
                        )
                    },
                }
            )
    snapshot = _sealed(
        {
            "format": _FORMAT,
            "revision": _revision(data),
            "data": data,
            "health": health,
        }
    )
    before = accepted["revision"] if accepted else None
    report = {
        "checked_at": now,
        "previous_revision": before,
        "revision": snapshot["revision"],
        "changed": snapshot["revision"] != before,
        "sources": outcomes,
        "review": pending,
        "approved": granted,
        "unmatched": sorted(approved - set(granted)),
        "alerts": alerts,
        "inventory": inventory(snapshot, catalog=catalog),
    }
    if catalog is not None:
        report["notifications"] = notifications
        report["source_order"] = list(outcomes)
    # The report quotes rows of both snapshots. As a copy, it can be edited
    # without changing either.
    return {"snapshot": snapshot, "report": deepcopy(report), "bodies": bodies}


def _receipt(capture):
    """Describe one read without its text: a page by its hash, a failure by its error."""
    return {name: value for name, value in capture.items() if name != "text"}


def publication(snapshot):
    """
    Return the copy of a snapshot that may be published at a URL.

    Sources whose terms bar redistribution are left out, with their data
    and their state, and named in `withheld` with the reason. The revision
    covers the data that remains, and the checksum covers this copy.

    # Raises
    - `ValueError` if the snapshot was altered after its run.
    """
    _validate(snapshot, ValueError)
    # A source that has failed so far has a state and no data yet.
    withheld = {
        name: _SOURCES[name].terms if name in _SOURCES else "Unknown source."
        for name in sorted({*snapshot["data"], *snapshot["health"]})
        if name not in _SOURCES or _SOURCES[name].terms
    }
    data = {k: v for k, v in snapshot["data"].items() if k not in withheld}
    health = {k: v for k, v in snapshot["health"].items() if k not in withheld}
    return _sealed(
        {
            "format": _FORMAT,
            "revision": _revision(data),
            "data": data,
            "health": health,
            "withheld": withheld,
        }
    )


def _received(url, expected):
    try:
        snapshot = json.loads(read(url))
    except (ValueError, RecursionError):
        raise CollectionError("The published snapshot is not valid JSON") from None
    _validate(snapshot, CollectionError)
    for name, value in expected.items():
        if value is not None and snapshot[name] != value:
            raise CollectionError(
                f"Expected {name} {value} and received {snapshot[name]}"
            )
    return snapshot


def published(url=PUBLISHED_URL, *, revision=None, checksum=None, wait=0):
    """
    Read a published snapshot and check that it is the copy you expect.

    Every read checks that the data matches the `revision` the snapshot states
    and that the whole snapshot matches its `checksum`.

    # Parameters
    - `url`: where the snapshot is published.
    - `revision`: the data you expect. It stays the same while no record changes.
    - `checksum`: the exact copy you expect, with the state of each source.
    - `wait`: seconds to keep re-reading while a cache still serves an
      earlier copy.

    # Raises
    - `CollectionError` if the snapshot is unavailable, altered, or a
      different copy once the wait is over.
    """
    expected = {"revision": revision, "checksum": checksum}
    deadline = time.monotonic() + wait
    while True:
        try:
            return _received(url, expected)
        except CollectionError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(remaining, 30))


def save(result, directory):
    """
    Store a run: the snapshot, its publishable copy, the report, and each fetched page.

    `snapshot.json` is the last accepted state for `load`. `publication.json`
    is the copy for a public URL. `evidence/` holds each fetched body under
    its SHA-256. Each file is replaced in one step and the snapshot goes
    last, so a write that fails leaves the earlier snapshot whole.

    # Raises
    - `ValueError` if the snapshot or the captured evidence no longer matches
      the run. Nothing has been written by then.
    """
    root = Path(directory)
    documents = {
        "report.json": result["report"],
        "publication.json": publication(result["snapshot"]),
        "snapshot.json": result["snapshot"],
    }
    report, bodies = result["report"], result["bodies"]
    expected = {
        receipt["sha256"]
        for outcome in report.get("sources", {}).values()
        for receipt in outcome["captures"]
        if "sha256" in receipt
    }
    if (
        ("sources" in report and report["revision"] != result["snapshot"]["revision"])
        or expected != bodies.keys()
        or any(digest(body) != key for key, body in bodies.items())
    ):
        raise ValueError("The captured evidence or snapshot differs from the report")
    files = {
        root / "evidence" / sha256: text.encode("utf-8")
        for sha256, text in bodies.items()
    }
    for name, document in documents.items():
        text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
        files[root / name] = (text + "\n").encode("utf-8")
    (root / "evidence").mkdir(parents=True, exist_ok=True)
    for path, content in files.items():
        partial_file = path.with_name(path.name + ".partial")
        try:
            partial_file.write_bytes(content)
            if partial_file.read_bytes() != content:
                raise OSError("The staged file differs from the content to store")
            os.replace(partial_file, path)
        finally:
            partial_file.unlink(missing_ok=True)


def load(directory):
    """Return the stored snapshot, or `None` if the directory holds none yet."""
    path = Path(directory) / "snapshot.json"
    if not path.exists():
        return None
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except RecursionError:
        raise ValueError("The stored snapshot is nested too deeply to read") from None
    _validate(snapshot, ValueError)
    return snapshot


def captured(directory):
    """Return a stored run's fetched pages in order, ready to pass as `replay`."""
    root = Path(directory)
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    found = []
    for name in report.get("source_order", report["sources"]):
        outcome = report["sources"][name]
        for receipt in outcome["captures"]:
            capture = dict(receipt)
            if "sha256" in receipt:
                page = (root / "evidence" / receipt["sha256"]).read_bytes()
                capture["text"] = page.decode("utf-8")
            # A read that failed is kept, so the replay fails there too.
            found.append(capture)
    return found


def reports(snapshot, *, historical=False):
    """
    Rebuild each host's collector report from a snapshot.

    A failed, held, or stale source sends its last offers to review. Set
    `historical=True` to compare the offers as of their last confirmation.

    # Returns
    - A mapping from host name to a report for `providers.compare`. Pass its
      values to `rankings.leaderboards(reports=...)`. `checked_at` is the last
      time the source confirmed these offerings.
    """
    found = {}
    for name, source in snapshot["data"].items():
        state = snapshot["health"][name]
        sources = source["sources"]
        if "smi" in state:
            # Both views cite the last confirmation, even when the section
            # moved after the offers were first accepted.
            sources = {
                **sources,
                "compatibility": _smi.MATRIX + "#" + state["smi"]["anchor"],
            }
        status = state["status"]
        if status == "current" and state["stale"]:
            status = "stale"
        for record in source["records"]:
            if record["kind"] not in ("offering", "review"):
                continue
            report = found.setdefault(
                record["key"][1],
                {
                    "checked_at": state["confirmed_at"],
                    "sources": sources,
                    "offerings": [],
                    "review": [],
                },
            )
            if record["kind"] == "review":
                report["review"].append(record["value"])
            elif historical or status == "current":
                report["offerings"].append(record["value"])
            else:
                report["review"].append(
                    dict(record["value"], reason=f"source_{status}")
                )
    return deepcopy(found)


def _comparisons(snapshot, kind, rebuild):
    """Rebuild each comparison that has results of one kind."""
    found = []
    wanted = {"score", "measurements"} if kind == "score" else {kind}
    for source in snapshot["data"].values():
        rows, dates = {}, {}
        for record in (*source["records"], *source["frozen"]):
            if record["kind"] in wanted:
                row = record if record["kind"] == "measurements" else record["value"]
                rows.setdefault(_edition(record), []).append(row)
                dates.setdefault(_edition(record), []).append(record["observed_at"])
        for record in source["withdrawn"]:
            if record["kind"] in wanted:
                dates.setdefault(_edition(record), []).append(record["withdrawn_at"])
        for edition in source["editions"]:
            key = tuple(edition["key"])
            if key in rows:
                # A published table has a date of its own, which goes first.
                changed = {"source_date": max(dates[key])[:10]}
                if "metrics" in edition:
                    found.extend(
                        benchmarks._evaluations({**changed, **edition}, rows[key])
                    )
                else:
                    found.append(rebuild({**changed, **edition, "results": rows[key]}))
    return tuple(found)


def evaluations(snapshot):
    """
    Rebuild the refreshed comparisons for `rankings`, superseded editions included.

    A comparison from a published table keeps the date of the table. Any other
    takes the date of its most recent accepted change, which may be the
    withdrawal of a row.
    """
    return _comparisons(snapshot, "score", _benchmarks._evaluation)


def outcomes(snapshot):
    """Rebuild the refreshed counts for `rates`, as `evaluations` does for scores."""
    return _comparisons(snapshot, "count", rates._evaluation)


def bundled():
    """
    Return the snapshot of the published tables that this package ships.

    `rankings` and `rates` compare its results by default. Pass it to `run` with
    the names of those tables to read them again.
    """
    return deepcopy(published_tables._SHIPPED)


def _documentation(runs):
    """Count page changes and group repeated rejections until confirmation."""
    if not runs:
        return None
    stops = []
    for run in runs:
        reading = run["documentation"]
        first = reading["first_failed_at"]
        if first is None:
            continue
        if (
            not stops
            or stops[-1]["first_failed_at"] != first
            or stops[-1]["confirmed_at"] is not None
        ):
            stops.append(
                {
                    "first_failed_at": first,
                    "changed_at_start": (
                        reading["changed"]
                        if first == run["at"] and reading["compared"]
                        else None
                    ),
                    "confirmed_at": None,
                    "recovery_hours": None,
                    "fixed_at": None,
                    "fix_hours": None,
                }
            )
        if run["status"] in _CONFIRMED:
            delay = _instant(run["at"]) - _instant(first)
            stops[-1].update(
                confirmed_at=run["at"],
                recovery_hours=round(delay / timedelta(hours=1), 1),
            )
    pages = [run["documentation"] for run in runs]
    return {
        "since": runs[0]["at"],
        "recorded": len(pages),
        "compared": sum(bool(p["compared"]) for p in pages),
        "changed": sum(bool(p["changed"]) for p in pages),
        "page_changes": sum(len(p["changed"]) for p in pages),
        "rejected": sum(p["rejected"] for p in pages),
        "stops": stops,
    }


def fireworks_history(reports, *, fixes=None):
    """
    Measure Fireworks page changes and stops across saved refresh reports.

    Pass one report per run in increasing time order, including failures.
    Reports that did not collect Fireworks are skipped. Return `None` when
    no report collected Fireworks.
    Each entry of `fixes` pairs a stop's `first_failed_at` with a verified
    fix time, both ISO 8601 timestamps with offsets. A later confirmation
    establishes recovery, but cannot establish when a fix was made.
    """
    tracker, runs = {}, []
    for report in reports:
        if "fireworks" not in report["sources"]:
            continue
        outcome = report["sources"]["fireworks"]
        at = _instant(report["checked_at"])
        if runs and at <= _instant(runs[-1]["at"]):
            raise ValueError("Supply one report per run in increasing time order")
        run = {"at": at.isoformat(), "status": outcome["status"]}
        _observe_fireworks(tracker, run, outcome["captures"])
        runs.append(run)
    history = _documentation(runs)
    if fixes:
        recorded = history["stops"] if history else []
        stops = {_instant(item["first_failed_at"]): item for item in recorded}
        for first, merged in fixes.items():
            start, fixed = _instant(first), _instant(merged)
            stop = stops.pop(start, None)
            if stop is None:
                raise ValueError("Match each fix to the first failed run of a stop")
            end = stop["confirmed_at"]
            if fixed < start or (end and fixed > _instant(end)):
                raise ValueError("The fix falls outside the stop")
            stop.update(
                fixed_at=fixed.isoformat(),
                fix_hours=round((fixed - start) / timedelta(hours=1), 1),
            )
    return history


def _frequency(runs):
    """Measure how often the recorded runs confirmed a source and changed it."""
    if not runs:
        return None
    # A wait can have begun before the first of these runs. It counts in full.
    waits = [_instant(run["at"]) - _instant(run["unconfirmed_since"]) for run in runs]
    counts = {
        "since": runs[0]["at"],
        "recorded": len(runs),
        "confirmed": sum(run["status"] in _CONFIRMED for run in runs),
        "changed": sum(run["status"] == "updated" for run in runs),
        "longest_gap_hours": round(max(waits) / timedelta(hours=1), 1) or None,
    }
    observed = [run for run in runs if "documentation" in run]
    if observed:
        counts["documentation"] = _documentation(observed)
    return counts


def _compared(found):
    """List each comparison with its number of results."""
    names = (
        "view",
        "task",
        "scope",
        "request_category",
        "outcome",
        "benchmark",
        "version",
        "test",
        "metric",
    )
    return [
        {
            **{
                name: getattr(evaluation, name)
                for name in names
                if getattr(evaluation, name, None) is not None
            },
            "results": len(evaluation.results),
        }
        for evaluation in found
    ]


def _unknown(name):
    """Describe a source that a snapshot holds and this version does not know."""
    return {
        "title": f"Unknown source: {name}",
        "url": None,
        "refreshed": "unknown",
        "reason": None,
        "leaves_out": None,
        "manual_steps": [],
    }


def _coverage(name, part):
    """Count what the accepted records of one source cover."""
    offers = Counter(r["key"][2] for r in part["records"] if r["kind"] == "offering")
    # A base can be unsettled for both deployment types. It counts once.
    unsettled = {r["key"][3] for r in part["records"] if r["kind"] == "review"}
    # A retired edition keeps its rows for ranking and is no longer refreshed.
    current = {_edition(row) for row in part["records"]} - {None}
    editions = [row for row in part["editions"] if tuple(row["key"]) in current]
    listed = {"data": {name: {**part, "editions": editions}}}
    return {
        "offerings": dict(offers),
        "unsettled": len(unsettled),
        "comparisons": _compared((*evaluations(listed), *outcomes(listed))),
    }


def _policy_source(name):
    """Count each rule or plan under its primary source, keeping the references."""
    if name in _PLAN_SOURCES:
        title, url = _PLAN_SOURCES[name]
        records = plans.PUBLISHED
        kind = "plans"
        reason = "A maintainer checks which features and limits apply to each plan."
        omitted = "Other products and the caller's current usage and quota."
        steps = [
            "Check eligibility, billing, features, and limits on the provider's pages.",
            "Add a complete dated reading and tests for changes, keeping earlier plans.",
        ]
    else:
        title, url = _ACCESS_SOURCES[name]
        records = access.PUBLISHED
        kind = "access_rules"
        reason = "A maintainer interprets the requirements for each sign-in path."
        omitted = "Account entitlements and measured refusal rates."
        steps = [
            "Check the page and its references against each model, tier, and path.",
            "Add dated rules and tests for changes, keeping the earlier readings.",
        ]
    by_date = {}
    for record in records:
        if record.source_url == url:
            by_date.setdefault(record.checked_on, []).append(record)
    checks = []
    for day, rows in sorted(by_date.items()):
        counts = (
            {"plans": len(rows)}
            if kind == "plans"
            else {"rules": len(rows), "models": len({r.model_version for r in rows})}
        )
        checks.append(
            {
                "checked_on": day,
                **counts,
                "references": sorted({ref for r in rows for ref in r.references}),
            }
        )
    return {
        "source": name,
        "title": title,
        "url": url,
        "refreshed": "by_hand",
        "reason": reason,
        "leaves_out": omitted,
        "manual_steps": steps,
        "confirmed_at": checks[-1]["checked_on"],
        "status": None,
        "accepted_at": None,
        "source_date": None,
        "runs": None,
        "covers": {
            "offerings": {},
            "unsettled": 0,
            "comparisons": [],
            kind: checks,
        },
        "waiting": [],
    }


def _terms_source(name, checks):
    """List each hand-checked edition, even when its URL or dates change."""
    latest = checks[-1]
    verified = terms._verified(checks)
    readings = [
        {
            "checked_at": check.checked_at,
            "source_url": check.version.source_url,
            "revision_date": check.version.revision_date,
            "effective_date": check.version.effective_date,
            "clauses": len(check.version.clauses),
        }
        for check in checks
        if check.version is not None
    ]
    title = "acceptable use policy" if name == "coreweave_aup" else "terms of service"
    return {
        "source": name,
        "title": f"{latest.provider} {title}",
        "url": verified and verified.version.source_url,
        "refreshed": "by_hand",
        "reason": "A maintainer checks the clauses and their scope.",
        "leaves_out": "Private contracts and unexamined uses.",
        "manual_steps": [
            "Check the provider's document and the products it covers.",
            "Append a dated reading and review the clause changes.",
        ],
        "confirmed_at": verified and verified.checked_at,
        "status": "failed" if latest.version is None else None,
        "accepted_at": None,
        "source_date": verified and verified.version.revision_date,
        "runs": None,
        "covers": {
            "offerings": {},
            "unsettled": 0,
            "comparisons": [],
            "terms": readings,
        },
        "waiting": [],
    }


def _catalog_source(name, state, part):
    """Describe a catalog check and its separate confirmation history."""
    attempt = state["attempt"]
    latest = state["captures"][0] if part else None
    collector = attempt.get("collector")
    return {
        "source": collector or name,
        "title": " / ".join(
            attempt[key] for key in ("aggregator", "surface", "model_version")
        ),
        "url": attempt["source_url"],
        "refreshed": "on_demand" if collector else "by_hand",
        "reason": (
            f"coverage.collect reads {collector} on demand or daily on a private runner."
            if collector
            else "A reader identifies the route and tier stated in each listing."
        ),
        "leaves_out": "Model access, availability, and performance.",
        "manual_steps": [
            "For daily checks, configure a private runner and start its local history.",
            "Review changes to the feed format or the mapping of provider IDs.",
        ]
        if collector
        else [
            "Check the whole surface for this version and record the source revision.",
            "Record an error if any required part of the listing could not be checked.",
        ],
        "status": state.get("status"),
        "stale": state.get("stale"),
        "confirmed_at": state.get("confirmed_at"),
        "accepted_at": part and part["accepted_at"],
        "source_date": latest and latest["observed_on"],
        "runs": _frequency(state.get("runs")),
        "covers": part
        and {
            "offerings": {},
            "unsettled": 0,
            "comparisons": [],
            "listings": len(part["records"][0]["value"]["listings"]),
        },
        "waiting": [],
    }


def inventory(snapshot=None, *, catalog=None):
    """
    List every source: how often it is refreshed, what it covers, and what stays manual.

    Nothing is fetched.

    # Parameters
    - `snapshot`: the state of the sources that a run collects, from `run`,
      `load`, or `published`. The published tables that it lacks are listed as
      this package ships them. Access rules, plans, and provider terms always come
      from the package.
      Any other source that it lacks has `None` for its dates and counts.
      Price feeds are listed on demand. A separate `coverage.collect` or
      `coverage.refresh` snapshot lists just its catalog checks, with their
      run counts and most recently confirmed listing counts.

    # Returns
    - A JSON-compatible list with one dictionary per source.
      `refreshed` is `daily` for a source that the refresh workflow collects,
      `on_demand` for one that waits for somebody to start it, `by_hand` for a
      manual reading, and `unknown` for a source of another version of this
      package. `reason` says why a source is not daily.
      `status` is `current`, `held`, or `failed` after the last run that
      collected the source.
      `confirmed_at` is when a run last read the source and accepted what it
      found, changed or not. `accepted_at` is when a run last accepted a change,
      and `source_date` is the date that a published table has from its publisher.
      `runs` counts the recorded runs since the first of them, those that
      confirmed the source, and how many of those changed it. It also gives the
      longest time without a confirmation in hours, which is `None` after the
      first run of a source. For tracked Fireworks runs, `documentation`
      measures page changes and stops as `fireworks_history` does.
      `covers` counts the offers by deployment type, the unsettled bases, and
      the results of each comparison. A withdrawn offer or a retired edition no
      longer counts. `leaves_out` says what is missing. An unknown source has
      neither `runs` nor `covers`, because its state can have another shape.
      `manual_steps` lists what a maintainer does, and `waiting` holds the `id`
      of each item that a maintainer has yet to decide on.
      For an access policy, `confirmed_at` gives the last manual check date.
      `covers["access_rules"]` gives the rule and model counts and references
      for each check date. `covers["plans"]` gives plan counts and references.
      For provider terms, `covers["terms"]` lists dates, URLs, and clause counts
      by check. These manual readings have no collector run history.
    """
    snapshot = {"data": {}, "health": {}} if snapshot is None else snapshot
    if "coverage_at" in snapshot:
        return [
            _catalog_source(name, state, snapshot["data"].get(name))
            for name, state in sorted(snapshot["health"].items())
        ]
    found = []
    registry = _registry(catalog)
    policies = terms._by_source(terms.PUBLISHED)
    for name in dict.fromkeys(
        (
            *registry,
            *_ACCESS_SOURCES,
            *policies,
            *_PLAN_SOURCES,
            *sorted(snapshot["health"]),
        )
    ):
        if name in policies:
            found.append(_terms_source(name, policies[name]))
            continue
        if name in _ACCESS_SOURCES or name in _PLAN_SOURCES:
            found.append(_policy_source(name))
            continue
        known = name in registry
        held = snapshot if name in snapshot["health"] else published_tables._SHIPPED
        state, part = held["health"].get(name, {}), held["data"].get(name)
        # Another version may store its runs and records in another shape.
        editions = part["editions"] if part and known else ()
        found.append(
            {
                "source": name,
                **(registry[name].about if known else _unknown(name)),
                "status": state.get("status"),
                "confirmed_at": state.get("confirmed_at"),
                "accepted_at": part and part["accepted_at"],
                "source_date": max(
                    (row["source_date"] for row in editions if "source_date" in row),
                    default=None,
                ),
                "runs": _frequency(state.get("runs")) if known else None,
                "covers": _coverage(name, part) if part and known else None,
                "waiting": state.get("review", []),
            }
        )
    for name, feed in _catalogs.sources().items():
        if name not in snapshot["health"]:
            attempt = {**feed, "source_url": feed["url"], "collector": name}
            found.append(_catalog_source(name, {"attempt": attempt}, None))
    # Copied one by one, because several sources share their list of steps.
    return [deepcopy(entry) for entry in found]


def _span(text):
    """Wrap text in a Markdown code span, whatever it holds."""
    # JSON leaves a no-break space, a line separator, and a mark that turns
    # the direction of text as they are. Spell them out, so that none of them
    # hides or rearranges what a reader sees.
    text = "".join(
        char
        if char.isprintable()
        else f"\\u{ord(char):04x}"
        if ord(char) < 0x10000
        else f"\\U{ord(char):08x}"
        for char in text
    )
    text = text or " "
    longest = max(map(len, re.findall("`+", text)), default=0)
    if longest >= _LONGEST_FENCE:
        # The delimiter has to be longer than every run of backticks in the
        # text. Beyond the longest one that is read, the text would be markup.
        text, longest = text.replace("`", "\\u0060"), 0
    fence = "`" * (longest + 1)
    # Markdown removes one space from each end when both ends have one.
    edges = text[0] in "` " or text[-1] in "` "
    pad = " " if edges and text.strip(" ") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _code(text):
    """Quote text that a source controls, with the escapes of a JSON string."""
    return _span(json.dumps(str(text), ensure_ascii=False)[1:-1])


def _named(key):
    return _code(" · ".join(map(str, key[1:])))


def _shown(value):
    return _span(json.dumps(value, ensure_ascii=False, sort_keys=True))


def _counted(count, noun):
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _source_row(entry):
    """Describe one source of the inventory in a table row."""
    title = _code(entry["title"]).replace("|", r"\|")
    if entry["url"]:
        title = f"[{entry['title']}]({entry['url']})"
    refreshed = entry["refreshed"].replace("_", " ")
    if entry["reason"]:
        refreshed += f". {entry['reason']}"
    confirmed, covers = "", []
    if runs := entry["runs"]:
        confirmed = f"{runs['confirmed']} of {runs['recorded']}"
        if runs["longest_gap_hours"] is not None:
            confirmed += f", longest gap {runs['longest_gap_hours']} h"
        pages = runs.get("documentation")
        if pages:
            if pages["compared"]:
                confirmed += f". Pages changed on {pages['changed']} of {pages['compared']} comparable runs"
            confirmed += (
                f", {_counted(pages['rejected'], 'rejection')}"
                f", {_counted(len(pages['stops']), 'stop')}"
            )
    if counts := entry["covers"]:
        covers = [
            _counted(count, f"{deployment} offer")
            for deployment, count in counts["offerings"].items()
        ]
        if counts["unsettled"]:
            covers.append(_counted(counts["unsettled"], "unsettled base"))
        if counts["comparisons"]:
            results = sum(row["results"] for row in counts["comparisons"])
            covers += [
                _counted(len(counts["comparisons"]), "comparison"),
                _counted(results, "result"),
            ]
        for kind, field, noun in (
            ("access_rules", "rules", "access rule"),
            ("plans", "plans", "plan"),
        ):
            if checks := counts.get(kind):
                count = _counted(sum(row[field] for row in checks), noun)
                covers.append(f"{count} in {_counted(len(checks), 'snapshot')}")
        if checks := counts.get("terms"):
            clauses = _counted(sum(row["clauses"] for row in checks), "clause")
            covers.append(f"{clauses} in {_counted(len(checks), 'snapshot')}")
    cells = (
        title,
        refreshed,
        (entry["confirmed_at"] or "never")[:10],
        confirmed,
        ", ".join(covers),
        entry["leaves_out"] or "",
        " ".join(entry["manual_steps"]),
    )
    return "| " + " | ".join(cells) + " |"


def _smi_changes(outcome):
    """Summarize structural changes without printing a whole pair of matrices."""
    layout = outcome.get("smi", {})
    section = f" under {_shown(layout['section'])}" if layout else ""
    lines = [
        (
            f"- SMI reader {_code(outcome['smi_rule'])}{section}. "
            f"Previously confirmed {outcome['last_confirmed'] or 'never'}."
        )
    ]
    if "previous_smi" in outcome:

        def describe(tables):
            axes = [f"{t['axis']} column {t['index'] + 1}" for t in tables]
            labels = {item for t in tables for item in t["header"] + t["labels"]}
            return ", ".join(axes), labels

        before, old = describe(outcome["previous_smi"]["tables"])
        after, new = describe(layout["tables"])
        if before != after:
            lines.append(f"- SMI tables {before} → {after}")
        if old != new:
            lines.append(
                f"- SMI labels {_shown(sorted(old - new))} → {_shown(sorted(new - old))}"
            )
    return lines


def summary(report):
    """
    Describe a run in Markdown, by source, for a job summary or an alert.

    The last table lists every source, also those that the run did not collect.

    Names and values that come from a source are quoted as code, so a page
    cannot add links, images, or markup to the summary. Control characters
    and every space other than the plain one are spelled out.
    """
    revision = f"`{report['revision'][:12]}`"
    if report["changed"] and report["previous_revision"]:
        revision += f", replacing `{report['previous_revision'][:12]}`"
    elif not report["changed"]:
        revision += " (unchanged)"
    lines = [
        f"## Refresh at {report['checked_at']}",
        "",
        f"Revision {revision}",
        "",
        "| Source | Status | Added | Corrected | Removed | Unchanged |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    details, proposed = [], []
    for name, outcome in report["sources"].items():
        counts = (
            len(outcome["added"]),
            len(outcome["corrected"]),
            len(outcome["removed"]) + len(outcome["frozen"]),
            outcome["unchanged"],
        )
        # A held source has accepted nothing, so its rows are only proposed.
        held = outcome["status"] == "held"
        status = "held, counts proposed" if held else outcome["status"]
        lines.append(f"| {name} | {status} | " + " | ".join(map(str, counts)) + " |")
        if outcome["error"]:
            details.append(f"- {name} failed: {_code(outcome['error'])}")
        if "smi_rule" in outcome and (
            "previous_smi" in outcome or held or outcome["error"]
        ):
            details.extend(_smi_changes(outcome))
        said, rows = (_PROPOSED, proposed) if held else (_ACCEPTED, details)
        rows += [
            f"- {name} {said['added']} {_named(row['key'])}" for row in outcome["added"]
        ]
        for row in outcome["corrected"]:
            changes = ", ".join(
                f"{field} {_shown(old)} → {_shown(new)}"
                for field, (old, new) in row["changed"].items()
            )
            rows.append(f"- {name} {said['corrected']} {_named(row['key'])}: {changes}")
        for kind in ("removed", "frozen"):
            rows += [
                f"- {name} {said[kind]} {_named(row['key'])}" for row in outcome[kind]
            ]
    if details:
        lines += ["", "### Changes and failures", "", *details]
    if report["review"]:
        lines += ["", "### Awaiting review", ""]
        for item in report["review"]:
            rest = {
                k: v for k, v in item.items() if k not in ("id", "source", "reason")
            }
            lines.append(
                f"- `{item['id']}` {item['source']}: {item['reason']} {_shown(rest)}"
            )
        if proposed:
            lines += [
                "",
                (
                    "After every item of a source is approved, its next run "
                    "accepts what the source states then. This run found:"
                ),
                "",
                *proposed,
            ]
    if report["approved"]:
        lines += ["", "### Approvals in force", ""]
        lines += [
            f"- {name}: " + ", ".join(f"`{mark}`" for mark in outcome["approved"])
            for name, outcome in report["sources"].items()
            if outcome["approved"]
        ]
    if report["unmatched"]:
        lines += ["", "### Approvals that matched nothing", ""]
        lines += [f"- {_code(mark)}" for mark in report["unmatched"]]
    if report["alerts"]:
        lines += ["", "### Needs a maintainer", ""]
        for alert in report["alerts"]:
            name = alert["source"]
            if name not in _SOURCES:
                name = _code(name)
            state = ("stale, " if alert["stale"] else "") + alert["status"]
            waiting = ""
            if alert["status"] == "failed" and alert["review"]:
                marks = ", ".join(f"`{mark}`" for mark in alert["review"])
                waiting = f" Awaiting review since its last read: {marks}."
            lines.append(
                f"- {name}: {state}. Last confirmed "
                f"{alert['confirmed_at'] or 'never'}, {alert['failures']} "
                f"unconfirmed runs.{waiting}"
            )
    if "inventory" in report:
        lines += [
            "",
            "### Sources",
            "",
            "| Source | Refreshed | Last confirmed | Confirmed runs | Covers | Leaves out | Stays manual |",
            "| --- | --- | --- | --- | --- | --- | --- |",
            *map(_source_row, report["inventory"]),
        ]
    return "\n".join(lines) + "\n"


def _clipped(text):
    """Quote text that a source controls, up to the length that a comment keeps."""
    text = str(text)
    if len(text) <= _LONGEST_QUOTE:
        return _code(text)
    left = _counted(len(text) - _LONGEST_QUOTE, "more character")
    return f"{_code(text[:_LONGEST_QUOTE])} and {left}"


def _joined(entries, separator=", "):
    """Join the first entries of a list for a comment and count the rest."""
    text = separator.join(entries[:_MOST_LISTED])
    if len(entries) > _MOST_LISTED:
        text += f", and {len(entries) - _MOST_LISTED} more"
    return text


def _itemized(heading, entries):
    """List the first entries under a heading of a comment and count the rest."""
    if not entries:
        return []
    lines = [f"  - {heading}", *(f"    - {entry}" for entry in entries[:_MOST_LISTED])]
    if len(entries) > _MOST_LISTED:
        lines.append(f"    - and {len(entries) - _MOST_LISTED} more")
    return lines


def _fitted(lines):
    """Join the lines of a comment, leaving out the last ones beyond its size."""
    kept, size = [], 0
    for line in lines:
        size += len(line.encode(errors="replace")) + 1
        if size > _LONGEST_COMMENT:
            left = _counted(len(lines) - len(kept), "more line")
            kept += ["", f"{left} did not fit this comment."]
            break
        kept.append(line)
    return "\n".join(kept) + "\n"


def _by_address(receipts):
    """Group the reads of one source by address, in the order of each first read."""
    found = {}
    for receipt in receipts:
        found.setdefault(receipt["url"], []).append(receipt)
    return found


def _content(receipt):
    """Identify what one read returned: a page by its hash, a failure by its error."""
    if "sha256" in receipt:
        return "page", str(receipt["sha256"])
    return "failure", str(receipt.get("error"))


def _sized(receipt):
    """Describe one read by its size and the start of its hash, or by its failure."""
    if "sha256" not in receipt:
        return f"could not be read, {_clipped(receipt.get('error'))}"
    size = receipt.get("bytes")
    # A stored report can hold anything here. Only a count needs no quoting.
    size = _counted(size, "byte") if type(size) is int else f"{_clipped(size)} bytes"
    return f"{size} {_code(str(receipt['sha256'])[:12])}"


def _each(receipts):
    """Describe the reads of one address, each content once, in the order read."""
    distinct = {}
    for receipt in receipts:
        distinct.setdefault(_content(receipt), receipt)
    return _joined(list(map(_sized, distinct.values())), ", then ")


def _page_changes(confirmed, reads):
    """Compare the reads of a run with those of its source's last confirmation."""
    before, after = _by_address(confirmed), _by_address(reads)
    # A source that names a revision in its addresses moves every page at
    # once. A page that kept its content is then told from one that changed.
    held = {}
    for url, receipts in before.items():
        if url not in after:
            for receipt in receipts:
                if "sha256" in receipt:
                    held.setdefault(_content(receipt), url)
    differ, fresh = [], []
    for url, receipts in after.items():
        if url in before:
            # Every read counts, so a change that a second read took back shows.
            known = set(map(_content, before[url]))
            if not known.issuperset(map(_content, receipts)):
                differ.append(
                    f"{_clipped(url)}: {_each(before[url])} → {_each(receipts)}"
                )
            continue
        row = f"{_clipped(url)}: {_each(receipts)}"
        origins = {held.get(_content(receipt)) for receipt in receipts}
        if len(origins) == 1 and None not in origins:
            (origin,) = origins
            row += f", the content of {_clipped(origin)} at the last confirmation"
        fresh.append(row)
    lines = _itemized("Differ from the last confirmed read:", differ)
    lines += _itemized("Not read at the last confirmation:", fresh)
    if after and not differ and not fresh:
        lines.append(
            "  - Every page that this run read matches the last confirmed read."
        )
    if unread := [_clipped(url) for url in before if url not in after]:
        lines.append(
            f"  - Read at the last confirmation, not in this run: {_joined(unread)}"
        )
    return lines


def alert_comment(report, snapshot, *, run_url=None):
    """
    Describe a run's alerts in Markdown, for a comment where alerts are recorded.

    Each alert names its source, its state, its error, and the ids of the
    items that await review. For a source that an earlier run confirmed, it
    then compares the run's pages, by address, with those of the last
    confirmed read: the pages whose content differs, the pages at an address
    that was not read then, and the addresses read then and not in this run.
    Every read of the run counts, so a page that a second read contradicts
    shows both reads. A page is shown by its size and the start of its hash.
    An alert for a source that the run did not collect only says so. The
    result is empty when the run raised no alert.

    Whatever a source controls is quoted as code, as in `summary`. A long
    value is cut and a long list is counted. Lines beyond the length that a
    comment can have are left out, and the last line then says how many.

    # Parameters
    - `report`: the report of a run.
    - `snapshot`: the snapshot that the same run returned. Its `health` keeps
      the reads of each source's last confirmation. The snapshot of a later
      run would compare with a later confirmation.
    - `run_url`: the address where the run can be inspected.
    """
    if not report["alerts"]:
        return ""
    lines = [f"### Refresh at {report['checked_at']} needs a maintainer", ""]
    if run_url:
        lines += [f"Run: {run_url}", ""]
    for alert in report["alerts"]:
        name = alert["source"]
        state = ("stale, " if alert["stale"] else "") + alert["status"]
        lines.append(
            f"- {name if name in _SOURCES else _clipped(name)}: {state}. "
            f"Last confirmed {alert['confirmed_at'] or 'never'}, "
            f"{_counted(alert['failures'], 'unconfirmed run')}."
        )
        if alert["error"]:
            lines.append(f"  - Error: {_clipped(alert['error'])}")
        if alert["review"]:
            marks = _joined(list(map(_clipped, alert["review"])))
            lines.append(f"  - Awaiting review: {marks}")
        outcome = report["sources"].get(name)
        if outcome is None:
            # The alert then repeats what an earlier run found.
            lines.append("  - Not collected in this run.")
            continue
        confirmed = snapshot["health"].get(name, {}).get("captures")
        # Without a confirmed read there is nothing to compare this run with.
        if confirmed:
            lines += _page_changes(confirmed, outcome["captures"])
    return _fitted(lines)
