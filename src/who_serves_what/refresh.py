"""Refresh live sources and return the next snapshot without writing files."""

import json
import time
from collections import namedtuple
from copy import deepcopy
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from . import artificial_analysis, coreweave, fireworks
from ._sources import (
    CollectionError,
    capturing,
    digest,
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
    "snapshots/snapshot.json"
)
_FORMAT = 1
_CHANGES = ("added", "corrected", "removed", "frozen")
_Source = namedtuple("_Source", "collect records terms")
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
    line = line.strip()
    if len(line) < 2 or not (line.startswith("|") and line.endswith("|")):
        return set()
    cells = {cell.strip() for cell in line[1:-1].split("|")}
    return cells | {cell.strip("`") for cell in cells}


def _rows(captures, base_id):
    """Quote each table row that names this base in a cell of its own."""
    return [
        _evidence(capture, {"line": number}, line)
        for capture in captures
        for number, line in enumerate(capture["text"].splitlines(), 1)
        if base_id in _cells(line)
    ]


def _offer_records(report, captures, *, host, pages, fields):
    """Pair each offering with the table rows that establish it."""
    tables = {}
    for deployment, names in pages.items():
        urls = {report["sources"][name].partition("#")[0] + ".md" for name in names}
        tables[deployment] = [c for c in captures if c["url"] in urls]
    records = []
    for offer in report["offerings"]:
        deployment = offer["deployment"]
        records.append(
            {
                "key": ["offering", offer["host"], deployment, offer["base_id"]],
                "kind": "offering",
                "value": offer,
                "basis": "documented",
                "evidence": _rows(tables.get(deployment, ()), offer["base_id"]),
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
                "evidence": _rows(captures, item["base_id"]),
                "verified_fields": [],
            }
        )
    return records, {"sources": report["sources"], "editions": []}, []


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
            page = pages[row["evidence"]["page"]]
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
                        {"pointer": row["evidence"]["pointer"]},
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
    return records, meta, report["review"]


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
        ),
        None,
    ),
    "artificial_analysis": _Source(
        artificial_analysis.collect,
        _score_records,
        "Artificial Analysis licenses its API data for internal use. Its Data "
        "Platform Terms bar republishing scores in a machine-readable form "
        "without its written consent: "
        "https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf",
    ),
}


def _revision(data):
    """Identify the accepted data by the hash of its canonical JSON."""
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return digest(text)


def _validate(snapshot, error):
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("format") != _FORMAT
        or not isinstance(snapshot.get("data"), dict)
        or not isinstance(snapshot.get("health"), dict)
        or snapshot.get("revision") != _revision(snapshot["data"])
    ):
        raise error("The snapshot is incomplete or does not match its revision")


def _found(sha256, location, bodies, documents):
    """Return the text at one location of a captured body, or None."""
    text = bodies.get(sha256)
    if text is None:
        return None
    if "line" in location:
        lines = text.splitlines()
        number = location["line"]
        return lines[number - 1] if 0 < number <= len(lines) else None
    if sha256 not in documents:
        # Keep each number as written so no digit is lost before comparing.
        documents[sha256] = json.loads(text, parse_float=str, parse_int=str)
    value = documents[sha256]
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
        stated = set()
        for entry in record["evidence"]:
            location, quote = entry["location"], entry["quote"]
            if _found(entry["sha256"], location, bodies, documents) != quote:
                raise CollectionError(f"No captured evidence for {record['key']}")
            stated |= _cells(quote) if "line" in location else {quote}
        for field in record["verified_fields"]:
            value = record["value"][field]
            if ("null" if value is None else str(value)) not in stated:
                raise CollectionError(
                    f"The captured evidence does not state {field} of {record['key']}"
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
    with capturing(saved) as captures:
        try:
            report = source.collect(**options)
        finally:
            log.extend(captures)
    records, meta, review = source.records(report, captures)
    found = {}
    for record in records:
        key = tuple(record["key"])
        if key in found:
            raise CollectionError(f"Duplicate identity {record['key']}")
        found[key] = record
    _check(records, captures)
    return found, meta, review


def _edition(record):
    return tuple(record["edition"]) if "edition" in record else None


def _stage(name, previous, current, review):
    """Compare a collection with the accepted records without changing either."""
    old = {tuple(r["key"]): r for r in (previous or {}).get("records", ())}
    if old and not current:
        raise CollectionError("The source returned no records")
    before = {_edition(r) for r in old.values()} - {None}
    after = {_edition(r) for r in current.values()} - {None}
    review = list(review)
    if before:
        # A new or retired edition changes what the scores measure.
        review += [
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
        elif accepted["value"] == record["value"]:
            unchanged.append(accepted)
        else:
            corrected.append((accepted, record))
            if accepted.get("label") != record.get("label"):
                review.append(
                    {
                        "reason": "relabelled",
                        "key": list(key),
                        "from": accepted["label"],
                        "to": record["label"],
                    }
                )
    for key, accepted in sorted(old.items()):
        if key not in current:
            (frozen if _edition(accepted) in before - after else removed).append(
                accepted
            )
    if len(removed) * 2 > len(old):
        # Most of a source vanishing at once is more often a partial response.
        review.append(
            {
                "reason": "mass_withdrawal",
                "removed": [record["key"] for record in removed],
                "of": len(old),
            }
        )
    labels = {
        (_edition(r), tuple(r["label"])): r["key"] for r in removed if "label" in r
    }
    for record in added:
        # The same name under a new identifier may or may not be the same subject.
        match = "label" in record and (_edition(record), tuple(record["label"]))
        if match in labels:
            review.append(
                {
                    "reason": "identity_changed",
                    "label": record["label"],
                    "from": labels[match],
                    "to": record["key"],
                }
            )
    # An approval names the content it was given for, so a different concern
    # under the same reason needs its own approval.
    review = [
        {
            "id": digest(json.dumps([name, item], sort_keys=True))[:16],
            "source": name,
            **item,
        }
        for item in review
    ]
    return _Staged(added, corrected, unchanged, removed, frozen, review)


def _confirm(staged, again):
    """Require a separate read to show the same changes."""
    for record in [*staged.added, *(new for _, new in staged.corrected)]:
        second = again.get(tuple(record["key"]))
        if second is None or second["value"] != record["value"]:
            raise CollectionError(f"A second read did not confirm {record['key']}")
    for record in [*staged.removed, *staged.frozen]:
        if tuple(record["key"]) in again:
            raise CollectionError(f"A second read still lists {record['key']}")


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
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("Give the time with a UTC offset")
    return moment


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
    - `sources`: source names, or a mapping from each name to keyword
      arguments for its collector, such as `{"artificial_analysis": {"api_key": key}}`.
    - `approved`: the `id` of each review item a maintainer has accepted.
    - `now`: the time of this run as ISO 8601 text with a UTC offset.
    - `stale_after`: how long a source may go unconfirmed before it is flagged.
    - `recheck_after`: seconds to wait before the second read that confirms changes.
    - `replay`: saved captures, each with `url` and `text`, to use in place of
      the network.

    # Returns
    - A JSON-compatible dictionary. `snapshot` is the next accepted state.
      A source that fails, awaits review, or cannot be confirmed keeps its
      last accepted data and date. `report` lists additions, corrections,
      removals, review items, and failures by source, and `alerts` names every
      source that needs a maintainer. `bodies` maps each SHA-256 to the text
      that was fetched.
    """
    if accepted is not None:
        _validate(accepted, ValueError)
    now = utc_now() if now is None else now
    moment = _instant(now)
    chosen = dict(sources) if isinstance(sources, dict) else dict.fromkeys(sources)
    unknown = sorted(set(chosen) - set(_SOURCES))
    if unknown:
        raise ValueError(f"Unknown sources {unknown}")
    approved = {approved} if isinstance(approved, str) else set(approved)
    saved = None if replay is None else saved_responses(replay)
    data = dict(accepted["data"]) if accepted else {}
    health = {}
    if accepted:
        health = {name: dict(state) for name, state in accepted["health"].items()}
    outcomes, bodies, pending = {}, {}, []
    for name, options in chosen.items():
        options = options or {}
        log, confirmed = [], 0
        outcome = {kind: [] for kind in _CHANGES}
        outcome.update(unchanged=0, review=[], error=None)
        try:
            current, meta, review = _collect(name, options, saved, log)
            confirmed = len(log)
            staged = _stage(name, data.get(name), current, review)
            outcome.update(_changes(staged))
            outcome["review"] = [r for r in staged.review if r["id"] not in approved]
            if outcome["review"]:
                status = "held"
            elif any(outcome[kind] for kind in _CHANGES):
                if recheck_after and saved is None:
                    time.sleep(recheck_after)
                _confirm(staged, _collect(name, options, saved, log)[0])
                data[name] = _accept(data.get(name), staged, meta, now)
                status = "updated"
            else:
                status = "current"
        except CollectionError as error:
            status = "failed"
            outcome.update({kind: [] for kind in _CHANGES}, error=str(error))
        current_state = status in ("current", "updated")
        state = health.get(name, {})
        health[name] = {
            "status": "current" if current_state else status,
            "checked_at": now,
            "confirmed_at": now if current_state else state.get("confirmed_at"),
            "failing_since": None
            if current_state
            else state.get("failing_since") or now,
            "failures": 0 if current_state else state.get("failures", 0) + 1,
            "error": outcome["error"],
            "review": [item["id"] for item in outcome["review"]],
            "captures": (
                [_receipt(capture) for capture in log[:confirmed]]
                if current_state
                else state.get("captures", [])
            ),
        }
        pending += outcome["review"]
        outcomes[name] = {
            "status": status,
            **outcome,
            "captures": [_receipt(capture) for capture in log],
        }
        bodies.update((capture["sha256"], capture["text"]) for capture in log)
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
    snapshot = {
        "format": _FORMAT,
        "revision": _revision(data),
        "data": data,
        "health": health,
    }
    before = accepted["revision"] if accepted else None
    report = {
        "checked_at": now,
        "previous_revision": before,
        "revision": snapshot["revision"],
        "changed": snapshot["revision"] != before,
        "sources": outcomes,
        "review": pending,
        "alerts": alerts,
    }
    return {"snapshot": snapshot, "report": report, "bodies": bodies}


def _receipt(capture):
    return {name: capture[name] for name in ("url", "retrieved_at", "sha256", "bytes")}


def publication(snapshot):
    """
    Return the copy of a snapshot that may be published at a URL.

    Sources whose terms bar redistribution are left out and named in
    `withheld` with the reason. The revision covers the data that remains.
    """
    withheld = {
        name: _SOURCES[name].terms if name in _SOURCES else "Unknown source."
        for name in snapshot["data"]
        if name not in _SOURCES or _SOURCES[name].terms
    }
    data = {k: v for k, v in snapshot["data"].items() if k not in withheld}
    health = {k: v for k, v in snapshot["health"].items() if k not in withheld}
    return {
        "format": _FORMAT,
        "revision": _revision(data),
        "data": data,
        "health": health,
        "withheld": withheld,
    }


def _received(url, revision):
    try:
        snapshot = json.loads(read(url))
    except json.JSONDecodeError:
        raise CollectionError("The published snapshot is not valid JSON") from None
    _validate(snapshot, CollectionError)
    if revision is not None and snapshot["revision"] != revision:
        raise CollectionError(
            f"Expected revision {revision} and received {snapshot['revision']}"
        )
    return snapshot


def published(url=PUBLISHED_URL, *, revision=None, wait=0):
    """
    Read a published snapshot and check that it is the revision you expect.

    # Parameters
    - `url`: where the snapshot is published.
    - `revision`: the expected revision. Omit it to check only that the data
      matches the revision the snapshot states.
    - `wait`: seconds to keep re-reading while a cache still serves an
      earlier copy.

    # Raises
    - `CollectionError` if the snapshot is unavailable, altered, or a
      different revision once the wait is over.
    """
    deadline = time.monotonic() + wait
    while True:
        try:
            return _received(url, revision)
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
    its SHA-256.
    """
    root = Path(directory)
    (root / "evidence").mkdir(parents=True, exist_ok=True)
    documents = {
        "snapshot.json": result["snapshot"],
        "publication.json": publication(result["snapshot"]),
        "report.json": result["report"],
    }
    for name, document in documents.items():
        text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False)
        (root / name).write_text(text + "\n", encoding="utf-8")
    for sha256, text in result["bodies"].items():
        (root / "evidence" / sha256).write_bytes(text.encode("utf-8"))


def load(directory):
    """Return the stored snapshot, or `None` if the directory holds none yet."""
    path = Path(directory) / "snapshot.json"
    if not path.exists():
        return None
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    _validate(snapshot, ValueError)
    return snapshot


def captured(directory):
    """Return a stored run's fetched pages in order, ready to pass as `replay`."""
    root = Path(directory)
    report = json.loads((root / "report.json").read_text(encoding="utf-8"))
    return [
        {
            **receipt,
            "text": (root / "evidence" / receipt["sha256"])
            .read_bytes()
            .decode("utf-8"),
        }
        for outcome in report["sources"].values()
        for receipt in outcome["captures"]
    ]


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

    Each comparison takes the date of its most recent accepted change.
    """
    found = []
    for source in snapshot["data"].values():
        rows = {}
        for record in (*source["records"], *source["frozen"]):
            if record["kind"] == "score":
                rows.setdefault(_edition(record), []).append(record)
        for edition in source["editions"]:
            records = rows[tuple(edition["key"])]
            found.append(
                artificial_analysis._evaluation(
                    {
                        **edition,
                        "source_date": max(r["observed_at"] for r in records)[:10],
                        "results": [record["value"] for record in records],
                    }
                )
            )
    return tuple(found)


def _named(key):
    return " · ".join(key[1:])


def summary(report):
    """Describe a run in Markdown, by source, for a job summary or an alert."""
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
    details = []
    for name, outcome in report["sources"].items():
        counts = (
            len(outcome["added"]),
            len(outcome["corrected"]),
            len(outcome["removed"]) + len(outcome["frozen"]),
            outcome["unchanged"],
        )
        lines.append(
            f"| {name} | {outcome['status']} | " + " | ".join(map(str, counts)) + " |"
        )
        if outcome["error"]:
            details.append(f"- {name} failed: {outcome['error']}")
        details += [f"- {name} added {_named(row['key'])}" for row in outcome["added"]]
        for row in outcome["corrected"]:
            changes = ", ".join(
                f"{field} {old!r} → {new!r}"
                for field, (old, new) in row["changed"].items()
            )
            details.append(f"- {name} corrected {_named(row['key'])}: {changes}")
        for kind in ("removed", "frozen"):
            details += [
                f"- {name} {kind} {_named(row['key'])}" for row in outcome[kind]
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
                f"- `{item['id']}` {item['source']}: {item['reason']} "
                f"{json.dumps(rest, ensure_ascii=False, sort_keys=True)}"
            )
    if report["alerts"]:
        lines += ["", "### Needs a maintainer", ""]
        for alert in report["alerts"]:
            state = ("stale, " if alert["stale"] else "") + alert["status"]
            lines.append(
                f"- {alert['source']}: {state}. Last confirmed "
                f"{alert['confirmed_at'] or 'never'}, {alert['failures']} "
                "unconfirmed runs."
            )
    return "\n".join(lines) + "\n"
