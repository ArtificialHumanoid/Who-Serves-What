"""Refresh live sources and return the next snapshot without writing files."""

import inspect
import json
import os
import re
import time
from collections import namedtuple
from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path

from . import artificial_analysis, coreweave, fireworks
from ._sources import (
    CollectionError,
    capturing,
    digest,
    outside_code,
    page_lines,
    read,
    saved_responses,
    utc_now,
)

__all__ = [
    "PUBLISHED_URL",
    "captured",
    "evaluations",
    "load",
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
_LONGEST_WAIT = 24 * 60 * 60
_CHANGES = ("added", "corrected", "removed", "frozen")
_ACCEPTED = dict(zip(_CHANGES, ("added", "corrected", "removed", "froze")))
_PROPOSED = dict(
    zip(_CHANGES, ("would add", "would correct", "would remove", "would freeze"))
)
_Source = namedtuple("_Source", "collect records terms check", defaults=(None,))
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
    return records, {"sources": report["sources"], "editions": []}, [], lines


def _score_records(report, captures):
    """Pair each score with the JSON location it was read from."""
    pages = [c for c in captures if c["url"] == report["sources"]["api"]]
    records, editions = [], []
    for comparison in report["comparisons"]:
        group = comparison["scope" if comparison["view"] == "index" else "task"]
        edition = [
            comparison["view"],
            group,
            comparison["benchmark"],
            comparison["version"],
        ]
        described = {
            name: value
            for name, value in comparison.items()
            if name not in ("results", "source_date")
        }
        editions.append({"key": edition, **described})
        for row in comparison["results"]:
            page = pages[row["evidence"]["page"] - 1]
            value = {
                name: row[name]
                for name in ("model_version", "agent", "score", "details")
            }
            record = {
                "key": ["score", *edition, row["id"]],
                "kind": "score",
                "edition": edition,
                "label": [row["model_version"], row["agent"]],
                "value": value,
                "basis": comparison["basis"],
                "evidence": [
                    _evidence(
                        page,
                        dict(row["evidence"]),
                        "null" if row["score"] is None else row["score"],
                    )
                ],
                "verified_fields": ["score"],
            }
            if "inputs" in row:
                # A changed input revises the derived row even if the result is equal.
                value["inputs"] = [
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


_SOURCES = {
    "coreweave": _Source(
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
        fireworks.collect,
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
    "artificial_analysis": _Source(
        artificial_analysis.collect,
        _score_records,
        "Artificial Analysis licenses its API data for internal use. Its Data "
        "Platform Terms bar republishing scores in a machine-readable form "
        "without its written consent: "
        "https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf",
        artificial_analysis._usable,
    ),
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


def _found(sha256, location, bodies, documents):
    """Return the text at one location of a captured body, or None."""
    text = bodies.get(sha256)
    if text is None:
        return None
    if "line" in location:
        if (sha256, "lines") not in documents:
            documents[sha256, "lines"] = page_lines(text)
        lines, number = documents[sha256, "lines"], location["line"]
        return lines[number - 1] if 0 < number <= len(lines) else None
    if (sha256, "json") not in documents:
        # Keep each number as written so no digit is lost before comparing.
        documents[sha256, "json"] = json.loads(text, parse_float=str, parse_int=str)
    value = documents[sha256, "json"]
    try:
        for part in location["pointer"].split("/")[1:]:
            value = value[int(part)] if isinstance(value, list) else value[part]
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return "null" if value is None else value if isinstance(value, str) else None


def _check(records, captures):
    """Re-read every quoted location and each field it has to state."""
    bodies = {
        c["sha256"]: c["text"] for c in captures if digest(c["text"]) == c["sha256"]
    }
    documents = {}
    for record in records:
        quoted = []
        for entry in record["evidence"]:
            location, quote = entry["location"], entry["quote"]
            if _found(entry["sha256"], location, bodies, documents) != quote:
                raise CollectionError(f"No captured evidence for {record['key']}")
            quoted.append(_cells(quote) if "line" in location else {quote})
        fields = record["verified_fields"]
        values = {
            field: "null"
            if record["value"][field] is None
            else str(record["value"][field])
            for field in fields
        }
        # One quotation has to state every field, so that two rows cannot each
        # vouch for a part of the record.
        unstated = min(
            (
                [field for field in fields if values[field] not in cells]
                for cells in quoted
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
            if _found(sha256, location, bodies, documents) != expected:
                raise CollectionError(f"No captured input for {record['key']}")


def _collect(name, options, saved, log):
    """Collect one source, index its records, and check them against the capture."""
    source = _SOURCES[name]
    try:
        with capturing(saved) as captures:
            try:
                report = source.collect(**options)
            finally:
                log.extend(captures)
        pages = [capture for capture in captures if "error" not in capture]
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
        _check(records, pages)
    except RecursionError:
        # How deep a parser goes depends on the interpreter and its stack.
        raise CollectionError("The source sent a document nested too deeply") from None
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
    added, corrected, unchanged, removed, frozen = [], [], [], [], []
    for key, record in sorted(current.items()):
        accepted = old.get(key)
        if accepted is None:
            added.append(record)
            # A row that returns is compared with the row that left.
            earlier = gone.get(key)
        elif accepted["value"] == record["value"]:
            unchanged.append(accepted)
            continue
        else:
            corrected.append((accepted, record))
            earlier = accepted
        if earlier is not None and earlier.get("label") != record.get("label"):
            changes.append(
                {
                    "reason": "relabelled",
                    "key": list(key),
                    "from": earlier.get("label"),
                    "to": record.get("label"),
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
        mark = digest(json.dumps([name, base, item], sort_keys=True))[:16]
        return {"id": mark, "source": name, **item}

    # An approval names the content it was given for. A change is also bound to
    # the accepted state it departs from, so the same change at a later date
    # needs a new approval. What a collector reports describes the source as
    # it stands, so that approval lasts while the description stays the same.
    base = previous.get("accepted_at")
    review = [
        *(identified(item, None) for item in read.review),
        *(identified(item, base) for item in changes),
    ]
    return _Staged(added, corrected, unchanged, removed, frozen, review)


def _confirm(staged, first, again):
    """Require a separate read to show the same changes."""
    for record in [*staged.added, *(new for _, new in staged.corrected)]:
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


def _past(record, ended, when):
    return {
        "value": record["value"],
        "evidence": record["evidence"],
        "observed_at": record["observed_at"],
        ended: when,
    }


def _accept(previous, staged, meta, now):
    """Build the next accepted data for one source, keeping every earlier value."""
    previous = previous or {"editions": [], "withdrawn": [], "frozen": []}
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
        history = [*accepted["history"], _past(accepted, "replaced_at", now)]
        records.append({**record, "observed_at": now, "history": history})
    for record in staged.removed:
        # It was frozen until now if its edition has returned without it.
        gone.pop(tuple(record["key"]), None)
    kept = {"withdrawn": [], "frozen": []}
    for group, record in gone.values():
        kept[group].append(record)
    kept["withdrawn"] += [{**r, "withdrawn_at": now} for r in staged.removed]
    kept["frozen"] += [{**r, "frozen_at": now} for r in staged.frozen]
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


def _instant(text):
    # Python 3.10 does not read the Z that later versions accept.
    moment = datetime.fromisoformat(re.sub(r"[Zz]\Z", "+00:00", text))
    if moment.tzinfo is None:
        raise ValueError("Give the time with a UTC offset")
    try:
        return moment.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("Give a time between the years 1 and 9999 in UTC") from None


def run(
    accepted=None,
    *,
    sources=("coreweave", "fireworks"),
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
    - `sources`: one source name, several names, or a mapping from each name
      to keyword arguments for its collector, such as
      `{"artificial_analysis": {"api_key": key}}`.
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
      `alerts` names every source that needs a maintainer. `bodies` maps each
      SHA-256 to the text that was fetched.

    # Raises
    - `ValueError` or `TypeError` for a request that cannot succeed. Nothing
      has been read by then.
    """
    if accepted is not None:
        _validate(accepted, ValueError)
    moment = _instant(utc_now() if now is None else now)
    now = moment.isoformat()
    if isinstance(sources, str):
        sources = (sources,)
    named = isinstance(sources, Mapping)
    chosen = dict(sources) if named else dict.fromkeys(sources)
    chosen = {name: options or {} for name, options in chosen.items()}
    unknown = sorted(set(chosen) - set(_SOURCES))
    if unknown:
        raise ValueError(f"Unknown sources {unknown}")
    for name, options in chosen.items():
        try:
            inspect.signature(_SOURCES[name].collect).bind(**options)
        except TypeError:
            # The options may hold a key, so they are not echoed.
            raise ValueError(
                f"The options for {name} do not fit its collector"
            ) from None
        if _SOURCES[name].check is not None:
            _SOURCES[name].check(**options)
    if not isinstance(stale_after, timedelta):
        raise TypeError("Give stale_after as a timedelta")
    if isinstance(recheck_after, bool) or not isinstance(recheck_after, (int, float)):
        raise TypeError("Give recheck_after as a number of seconds")
    if not 0 <= recheck_after <= _LONGEST_WAIT:
        raise ValueError("Give recheck_after as zero seconds to one day")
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
    for name, options in chosen.items():
        state = health.get(name, {})
        waiting, kept = list(state.get("review", ())), set(state.get("approved", ()))
        log, confirmed, staged = [], 0, None
        outcome = {kind: [] for kind in _CHANGES}
        outcome.update(unchanged=0, review=[], approved=[], error=None)
        try:
            first = _collect(name, options, saved, log)
            confirmed = len(log)
            staged = _stage(name, data.get(name), first)
            outcome.update(_changes(staged))
            # An approval stays in force while the same item is raised.
            raised = {item["id"] for item in staged.review}
            allowed = sorted((approved | kept) & raised)
            outcome["approved"] = allowed
            outcome["review"] = [r for r in staged.review if r["id"] not in allowed]
            waiting = [item["id"] for item in outcome["review"]]
            if outcome["review"]:
                status = "held"
            elif any(outcome[kind] for kind in _CHANGES):
                if recheck_after and saved is None:
                    time.sleep(recheck_after)
                _confirm(staged, first, _collect(name, options, saved, log))
                data[name] = _accept(data.get(name), staged, first.meta, now)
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
        current_state = status in ("current", "updated")
        health[name] = {
            "status": "current" if current_state else status,
            "checked_at": now,
            "confirmed_at": now if current_state else state.get("confirmed_at"),
            "failing_since": None
            if current_state
            else state.get("failing_since") or now,
            "failures": 0 if current_state else state.get("failures", 0) + 1,
            "error": outcome["error"],
            "review": waiting,
            "approved": outcome["approved"],
            "captures": (
                [_receipt(capture) for capture in log[:confirmed]]
                if current_state
                else state.get("captures", [])
            ),
        }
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
    }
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
    - `ValueError` if the snapshot was altered after its run. Nothing has been
      written by then.
    """
    root = Path(directory)
    documents = {
        "report.json": result["report"],
        "publication.json": publication(result["snapshot"]),
        "snapshot.json": result["snapshot"],
    }
    files = {
        root / "evidence" / sha256: text.encode("utf-8")
        for sha256, text in result["bodies"].items()
    }
    for name, document in documents.items():
        text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
        files[root / name] = (text + "\n").encode("utf-8")
    (root / "evidence").mkdir(parents=True, exist_ok=True)
    for path, content in files.items():
        partial_file = path.with_name(path.name + ".partial")
        try:
            partial_file.write_bytes(content)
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
    for outcome in report["sources"].values():
        for receipt in outcome["captures"]:
            capture = dict(receipt)
            if "sha256" in receipt:
                page = (root / "evidence" / receipt["sha256"]).read_bytes()
                capture["text"] = page.decode("utf-8")
            # A read that failed is kept, so the replay fails there too.
            found.append(capture)
    return found


def reports(snapshot):
    """
    Rebuild each host's collector report from a snapshot.

    # Returns
    - A mapping from host name to a report for `providers.compare`. Pass its
      values to `rankings.leaderboards(reports=...)`. `checked_at` is the last
      time the source confirmed these offerings.
    """
    found = {}
    for name, source in snapshot["data"].items():
        for record in source["records"]:
            if record["kind"] not in ("offering", "review"):
                continue
            report = found.setdefault(
                record["key"][1],
                {
                    "checked_at": snapshot["health"][name]["confirmed_at"],
                    "sources": source["sources"],
                    "offerings": [],
                    "review": [],
                },
            )
            group = "offerings" if record["kind"] == "offering" else "review"
            report[group].append(record["value"])
    return deepcopy(found)


def evaluations(snapshot):
    """
    Rebuild the refreshed comparisons for `rankings`, superseded editions included.

    Each comparison takes the date of its most recent accepted change, which
    may be the withdrawal of a row.
    """
    found = []
    for source in snapshot["data"].values():
        rows, dates = {}, {}
        for record in (*source["records"], *source["frozen"]):
            if record["kind"] == "score":
                rows.setdefault(_edition(record), []).append(record)
                dates.setdefault(_edition(record), []).append(record["observed_at"])
        for record in source["withdrawn"]:
            if record["kind"] == "score":
                dates.setdefault(_edition(record), []).append(record["withdrawn_at"])
        for edition in source["editions"]:
            key = tuple(edition["key"])
            found.append(
                artificial_analysis._evaluation(
                    {
                        **edition,
                        "source_date": max(dates[key])[:10],
                        "results": [record["value"] for record in rows[key]],
                    }
                )
            )
    return tuple(found)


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
    fence = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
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


def summary(report):
    """
    Describe a run in Markdown, by source, for a job summary or an alert.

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
            state = ("stale, " if alert["stale"] else "") + alert["status"]
            waiting = ""
            if alert["status"] == "failed" and alert["review"]:
                marks = ", ".join(f"`{mark}`" for mark in alert["review"])
                waiting = f" Awaiting review since its last read: {marks}."
            lines.append(
                f"- {alert['source']}: {state}. Last confirmed "
                f"{alert['confirmed_at'] or 'never'}, {alert['failures']} "
                f"unconfirmed runs.{waiting}"
            )
    return "\n".join(lines) + "\n"
