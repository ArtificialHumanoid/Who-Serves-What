"""Track dated evidence for API offers independently of access and performance."""

import time
from collections import defaultdict, namedtuple
from copy import deepcopy
from dataclasses import asdict
from datetime import date, timedelta
from fractions import Fraction

from . import _catalogs, pricing
from . import refresh as _refresh
from ._catalogs import sources
from ._listings import FLASH, GEMINI, LUNA, Check, Listing, Target
from ._sources import CollectionError, _instant, capturing, read, saved_responses
from .refresh import _canonical

__all__ = [
    "FLASH",
    "GEMINI",
    "LUNA",
    "Check",
    "Listing",
    "Target",
    "changes",
    "collect",
    "compare",
    "refresh",
    "sources",
    "update",
]

_WEEK = timedelta(days=7)
_Reading = namedtuple("_Reading", "rows day value error captures")


def _validate(snapshot):
    _refresh._validate(snapshot, ValueError)
    if "coverage_at" not in snapshot:
        raise ValueError("Use a coverage snapshot in a separate directory")


def _day(evidence):
    if evidence["observed_on"]:
        return date.fromisoformat(evidence["observed_on"])
    return _instant(evidence["retrieved_at"]).date()


def _identified(source, part):
    """Identify each route the surface confirmed, across all reference sets."""
    (record,) = part["records"]
    for row in record["value"]["listings"]:
        if row["target"] is not None and row["match"] == "explicit":
            yield (
                source["aggregator"],
                source["model_version"],
                _canonical(row["target"]),
            )


def _value(upstream, rows):
    unique = {_canonical(row): row for row in rows}
    return {"listings": [unique[k] for k in sorted(unique)], "upstream": upstream}


def _accept(previous, name, evidence, rows):
    """One record describes a whole surface, including a confirmed absence."""
    key = ("catalog", name)
    record = {
        "key": list(key),
        "kind": "catalog",
        "value": _value(evidence["upstream"], rows),
        "basis": "collected" if "collector" in evidence else "reviewed",
        "evidence": [evidence],
    }
    meta = {"sources": {"catalog": evidence["source_url"]}, "editions": []}
    reading = _refresh._Read({key: record}, meta, [], {}, {})
    staged = _refresh._stage(name, previous, reading)
    if staged.unchanged:
        return previous, "current"
    return _refresh._accept(previous, staged, meta, evidence["retrieved_at"]), "updated"


def refresh(checks, *, previous=None, now=None, stale_after=_WEEK):
    """
    Apply reviewed surface checks in retrieval order, keeping other surfaces.

    Pass the result to refresh.save and give its snapshot to compare or the
    next run. By default replay as of the latest check. Supply now to age
    the readings without contacting the catalogs.
    """
    return _apply(((None, check) for check in checks), previous, now, stale_after)


def _key(source):
    return _canonical([source.aggregator, source.surface, source.model_version])


def _apply(checks, previous, now, stale_after):
    if previous is not None:
        _validate(previous)
    if not isinstance(stale_after, timedelta) or stale_after < timedelta(0):
        raise ValueError("Supply a nonnegative timedelta")
    pending = set(map(tuple, previous.get("pending_losses", ()))) if previous else set()
    data = deepcopy(previous["data"]) if previous else {}
    health = deepcopy(previous["health"]) if previous else {}
    latest = _instant(previous["coverage_at"]) if previous else None
    for collector, check in checks:
        if not isinstance(check, Check):
            raise TypeError("Use Check instances")
        name = _key(check)
        state = health.get(name, {})
        at = check.retrieved_at
        moment = _instant(at)
        if state and moment <= _instant(state["checked_at"]):
            raise ValueError("Checks of a surface must advance in time")
        latest = max(latest, moment) if latest else moment
        evidence = pricing._record(check)
        if collector:
            evidence["collector"] = collector
        rows = evidence.pop("listings")
        status = "failed"
        if check.error is None:
            if state.get("captures") and _day(evidence) < _day(state["captures"][0]):
                raise ValueError("An older observation cannot replace a newer one")
            if name in data:
                pending.update(_identified(evidence, data[name]))
            data[name], status = _accept(data.get(name), name, evidence, rows)
        health[name] = _refresh._health(state, status, at, [evidence], check.error)
        health[name]["attempt"] = evidence

    moment = _instant(now) if now is not None else latest
    if moment is None or (latest is not None and moment < latest):
        raise ValueError("Supply an as-of time at or after the latest check")
    alerts, uncertain = [], set()
    for name, state in health.items():
        state["stale"] = True
        if state["confirmed_at"]:
            source = state["captures"][0]
            # A dated field report retains its original day when reread.
            age = (
                moment.date() - _day(source)
                if source["observed_on"]
                else moment - _instant(state["confirmed_at"])
            )
            state["stale"] = age > stale_after
        if state["stale"] or state["error"]:
            alerts.append(name)
            attempt = state["attempt"]
            uncertain.add((attempt["aggregator"], attempt["model_version"]))
        if pending and name in data:
            pending.difference_update(_identified(state["attempt"], data[name]))
    # An empty check can withdraw a route on this surface while a sibling
    # feed is unavailable. Keep only the identity until the union is known.
    snapshot = _refresh._sealed(
        {
            "format": _refresh._FORMAT,
            "coverage_at": moment.isoformat(),
            "pending_losses": [
                list(key) for key in sorted(pending) if key[:2] in uncertain
            ],
            "revision": _refresh._revision(data),
            "data": data,
            "health": health,
        }
    )
    return {
        "snapshot": snapshot,
        "bodies": {},
        "report": {"checked_at": snapshot["coverage_at"], "alerts": sorted(alerts)},
    }


def _index(rows):
    """Keep bands separate even when a catalog quotes both at one location."""
    result = defaultdict(list)
    for row in rows:
        key = _canonical([row["target"], row["location"]])
        result[key].append(row)
    return result


def _read_feed(feed, saved, confirmed):
    """Read one complete catalog. A failure affects only this feed."""
    with capturing(saved) as log:
        rows, day, value, error = (), None, None, None
        try:
            rows, day = _catalogs.listings(feed, read(feed.url))
            if day and day > _instant(log[-1]["retrieved_at"]).date().isoformat():
                raise CollectionError("The catalog is dated after its retrieval")
            if confirmed and (
                (confirmed.get("collector") and confirmed["observed_on"] and not day)
                or (day and date.fromisoformat(day) < _day(confirmed))
            ):
                raise CollectionError("The catalog date is missing or went backwards")
            value = _value(feed.upstream, map(pricing._record, rows))
            listings = value["listings"]
            if len(_index(listings)) != len(listings):
                raise CollectionError("Conflicting prices for one catalog listing")
        except CollectionError as exc:
            error = str(exc)
        except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
            error = "Could not interpret the catalog response"
    return _Reading(rows, day, value, error, log)


def _collect_feeds(chosen, previous, saved, recheck_after, outcomes, bodies):
    """Stage all feeds before waiting once for the independent confirmations."""
    staged = {}
    changed = set()
    for name in chosen:
        feed = _catalogs.FEEDS[name]
        key = _key(feed)
        part = previous["data"].get(key) if previous else None
        confirmed = previous["health"][key]["captures"][0] if part else None
        first = _read_feed(feed, saved, confirmed)
        if not first.error and (not part or first.value != part["records"][0]["value"]):
            changed.add(name)
        staged[name] = feed, confirmed, first
    if changed and recheck_after and saved is None:
        time.sleep(recheck_after)
    for name, (feed, confirmed, first) in staged.items():
        reading = first
        log = first.captures
        if name in changed:
            reading = _read_feed(feed, saved, confirmed)
            log = log + reading.captures
            if not reading.error and (
                first.value != reading.value
                or first.day != reading.day
                or _instant(log[-1]["retrieved_at"]) < _instant(log[0]["retrieved_at"])
            ):
                reading = reading._replace(
                    error="A second read did not confirm the catalog changes"
                )
        bodies.update({r["sha256"]: r["text"] for r in log if "text" in r})
        outcomes[name] = {
            "captures": [_refresh._receipt(r) for r in log],
            "error": reading.error,
        }
        yield name, _check(feed, log, reading)


def _check(feed, log, reading):
    last = log[-1]
    return Check(
        aggregator=feed.aggregator,
        surface=feed.surface,
        model_version=feed.model_version,
        source_url=feed.url,
        retrieved_at=max((r["retrieved_at"] for r in log), key=_instant),
        location=feed.location,
        revision=last.get("sha256"),
        upstream=feed.upstream,
        observed_on=reading.day if not reading.error else None,
        listings=reading.rows if not reading.error else (),
        error=reading.error,
    )


def _changes(before, after):
    """Describe accepted listing changes with the evidence for each reading."""
    prior = before["records"][0] if before else None
    current = after["records"][0] if after else None
    old = _index(prior["value"]["listings"] if prior else ())
    new = _index(current["value"]["listings"] if current else ())
    added, removed, corrected = [], [], []
    for key in sorted(old.keys() | new.keys()):
        before_rows, after_rows = old[key], new[key]
        if before_rows == after_rows:
            continue
        if len(before_rows) == len(after_rows) == 1:
            corrected.append({"previous": before_rows[0], "current": after_rows[0]})
        else:
            # A manual check can have conflicting prices. Don't guess which
            # one a subsequent reading corrects.
            added.extend(row for row in after_rows if row not in before_rows)
            removed.extend(row for row in before_rows if row not in after_rows)
    return {
        "previous": prior and prior["evidence"][0],
        "current": current and current["evidence"][0],
        "added": added,
        "removed": removed,
        "corrected": corrected,
    }


def collect(
    previous=None,
    *,
    sources=None,
    replay=None,
    now=None,
    stale_after=_WEEK,
    recheck_after=0,
):
    """
    Read the public price feeds and return a local coverage refresh.

    Pass a coverage snapshot from an earlier run, or start with no snapshot.
    Choose a feed name from `coverage.sources()`, several names, or all by
    default. Supply `refresh.captured(directory)` as `replay` to replace the
    network. As with `coverage.refresh`, `now` ages the readings.

    Save the result with `refresh.save` in a separate local directory. The
    report lists changes and receipts by feed. Every new or changed feed
    requires two matching readings. Wait `recheck_after` seconds between
    passes on the network. Replay needs both captures and never waits.
    """
    _refresh._check_wait(recheck_after)
    if isinstance(sources, str):
        sources = (sources,)
    chosen = dict.fromkeys(_catalogs.FEEDS if sources is None else sources)
    if not chosen or chosen.keys() - _catalogs.FEEDS.keys():
        raise ValueError("Select one or more names from coverage.sources()")
    saved = None if replay is None else saved_responses(replay)
    bodies, outcomes = {}, {}

    checks = _collect_feeds(chosen, previous, saved, recheck_after, outcomes, bodies)
    result = _apply(checks, previous, now, stale_after)
    snapshot = result["snapshot"]
    for name, outcome in outcomes.items():
        key = _key(_catalogs.FEEDS[name])
        state = snapshot["health"][key]
        prior = previous["data"].get(key) if previous else None
        outcome.update(_changes(prior, snapshot["data"].get(key)))
        outcome.update(status=state["runs"][-1]["status"], stale=state["stale"])
    before = previous["revision"] if previous else None
    result["report"].update(
        sources=deepcopy(outcomes),
        revision=snapshot["revision"],
        previous_revision=before,
        changed=before != snapshot["revision"],
    )
    result["bodies"] = bodies
    return result


def update(directory, *, dry_run=False, first_publication=False, **options):
    """
    Collect and verify a local catalog history. Return the report and its alerts.

    Supply a dedicated directory with one writer, and any options of `collect`
    except `previous`. Preview with `dry_run=True` and set `first_publication=True`
    once to initialize a missing history. Nothing is uploaded.
    """
    return _refresh._local(
        directory,
        lambda previous: collect(previous, **options),
        dry_run,
        first_publication,
    )


def _surfaces(snapshot):
    for name, state in sorted(snapshot["health"].items()):
        attempt = state["attempt"]
        confirmed = None
        if state["confirmed_at"]:
            (record,) = snapshot["data"][name]["records"]
            confirmed = {**state["captures"][0], **record["value"]}
        yield {
            "aggregator": attempt["aggregator"],
            "surface": attempt["surface"],
            "model_version": attempt["model_version"],
            "attempt": attempt,
            "status": "failed"
            if state["error"]
            else "stale"
            if state["stale"]
            else "current",
            "error": state["error"],
            "last_confirmed": confirmed,
        }


def _targets(quotes, requests):
    """Count each distinct reference offer and band used by the workload once."""
    selected = {}
    for quote in quotes:
        if not isinstance(quote, pricing.Quote):
            raise TypeError("Supply Quote instances as references")
        if selected.setdefault(quote.offer, quote) != quote:
            raise ValueError("Choose one reference schedule per offer")
    if not selected:
        raise ValueError("Give at least one reference schedule")
    targets = {}
    for _, quote in sorted(selected.items()):
        for request in requests:
            target = Target.for_request(quote, request)
            if target not in targets:
                targets[target] = (quote, [])
            targets[target][1].append(request)
    return targets


def _rates(row):
    """Restore a normalized listing's exact rates, including JSON integer pairs."""
    if row["rates"] is None:
        return pricing.Rates(None, None, fee=None)
    return pricing.Rates(
        **{
            key: Fraction(*value) if isinstance(value, list) else value
            for key, value in row["rates"].items()
        }
    )


def _terms(rates, per_tokens):
    """Compare units before prices. Fees are already per request."""
    return {
        name: Fraction(value) / (1 if name == "fee" else per_tokens)
        for name, value in vars(rates).items()
        if value is not None
    }


def _match(target, quote, requests, available, absence):
    # Look for disagreement both with the reference and between listings.
    # No single partial price can fill in a different listing's unknowns.
    hits, explicit = [], []
    values = defaultdict(set)
    reference = quote._rates(target.band)
    if reference is not None:
        for name, value in _terms(reference, quote.per_tokens).items():
            values[name].add(value)
    values["currency"].add(quote.currency)
    for source, row in available:
        hit = {
            "surface": source["surface"],
            "origin": source["upstream"] or source["aggregator"],
            "location": row["location"],
            "match": row["match"],
            "rates": row["rates"],
            "currency": row["currency"],
            "per_tokens": row["per_tokens"],
        }
        hits.append(hit)
        if row["match"] == "explicit":
            rates = _rates(row)
            values["currency"].add(row["currency"])
            if row["currency"] == quote.currency:
                for name, value in _terms(rates, row["per_tokens"]).items():
                    values[name].add(value)
            missing = {
                name
                for r in requests
                for name in pricing._bill(r, rates, row["per_tokens"])["missing"]
            }
            if target.band == "long" and not target.whole_request:
                missing.add("allocation")
            hit["missing"] = sorted(missing)
            explicit.append(hit)
    conflicts = sorted(k for k, amounts in values.items() if len(amounts) > 1)
    complete = [hit for hit in explicit if not hit["missing"]]
    if conflicts:
        status = "conflict"
    elif complete:
        status = (
            "verified"
            if all(quote._price(r)["total"] is not None for r in requests)
            else "unverified"
        )
    elif explicit:
        status = "incomplete"
    elif hits:
        status = (
            "ambiguous" if any(h["match"] == "ambiguous" for h in hits) else "derived"
        )
    else:
        status = absence
    return {
        "target": asdict(target),
        "status": status,
        "identified": bool(explicit),
        "complete": status in ("verified", "unverified"),
        "missing": []
        if complete
        else sorted({k for h in explicit for k in h["missing"]}),
        "conflicts": conflicts,
        "evidence": hits,
        "origins": sorted({h["origin"] for h in complete})
        if status == "verified"
        else [],
    }


def _group(surfaces, targets, pending=()):
    """Union listings by target, preserving source and conflicting evidence."""
    indexes, models, absences = defaultdict(list), {}, {}
    prior, uncertain = defaultdict(set), set()
    for model in sorted({target.offer.model_version for target in targets}):
        relevant = [s for s in surfaces if s["model_version"] == model]
        states = {s["status"] for s in relevant}
        absence = next(
            (s for s in ("failed", "stale") if s in states),
            "missing" if states else "unchecked",
        )
        absences[model] = models[model] = absence
        for surface in relevant:
            source = surface["last_confirmed"]
            if source is None:
                uncertain.add(model)
                continue
            for row in source["listings"]:
                key = _canonical(row["target"])
                prior[key].add(row["match"])
                if surface["status"] == "current":
                    models[model] = "present"
                    indexes[key].append((source, row))
    offers = []
    for target, (quote, requests) in targets.items():
        key = _canonical(asdict(target))
        match = _match(
            target, quote, requests, indexes[key], absences[target.offer.model_version]
        )
        # A later successful check can establish a loss across an outage.
        # Historical evidence never contributes to today's numerator.
        model = target.offer.model_version
        if "explicit" in prior[key] or key in pending:
            match["last_identified"] = True
        elif prior[key] or model in uncertain or models[model] == "unchecked":
            match["last_identified"] = None
        else:
            match["last_identified"] = False
        offers.append(match)
    return {
        "models": models,
        "model_count": sum(v == "present" for v in models.values()),
        "model_total": len(models),
        "identified": sum(o["identified"] for o in offers),
        "complete": sum(o["complete"] for o in offers),
        "total": len(offers),
        "offers": offers,
    }


def compare(snapshot, requests, *, references):
    """
    Compare coverage per surface and by aggregator for one dated reference set.

    Count a target once per aggregator, even across repeated listings. A target
    is a route and context band. Keep its upstream origins distinct from the
    number of places displaying the offer.
    """
    _validate(snapshot)
    requests = pricing._workload(requests)
    targets = _targets(references, requests)
    surfaces, groups = [], defaultdict(list)
    for surface in _surfaces(snapshot):
        relevant = {
            k: v
            for k, v in targets.items()
            if k.offer.model_version == surface["model_version"]
        }
        if relevant:
            groups[surface["aggregator"]].append(surface)
            surfaces.append({**surface, **_group([surface], relevant)})
    pending = defaultdict(set)
    for name, _, key in snapshot.get("pending_losses", ()):
        pending[name].add(key)
    aggregators = {
        name: _group(checks, targets, pending[name]) for name, checks in groups.items()
    }
    reference = []
    for n, (target, (quote, _)) in enumerate(targets.items()):
        origins = {
            origin
            for group in aggregators.values()
            for origin in group["offers"][n]["origins"]
        }
        reference.append(
            {
                "target": asdict(target),
                "quote": pricing._record(quote),
                "origins": sorted(origins),
            }
        )
    return deepcopy(
        {
            "checked_at": snapshot["coverage_at"],
            "revision": snapshot["revision"],
            "requests": [asdict(r) for r in requests],
            "references": reference,
            "surfaces": surfaces,
            "aggregators": aggregators,
        }
    )


def _by_target(rows):
    return {_canonical(row["target"]): row for row in rows}


def _delta(prior, latest, common):
    result = {"added": [], "lost": [], "changed": [], "models": []}
    for key in sorted(prior.keys() | latest.keys()):
        label = {"aggregator": key[0]}
        if len(key) > 1:
            label["surface"] = key[1]
        a, b = prior.get(key, {}), latest.get(key, {})
        left, right = a.get("models", {}), b.get("models", {})
        for model in sorted(left.keys() & right.keys()):
            if left[model] != right[model]:
                result["models"].append(
                    {
                        **label,
                        "model_version": model,
                        "before": left[model],
                        "after": right[model],
                    }
                )
        old, new = _by_target(a.get("offers", [])), _by_target(b.get("offers", []))
        for index in sorted(common & (old.keys() | new.keys())):
            first, second = old.get(index, {}), new.get(index, {})
            start = first.get("status", "unchecked")
            end = second.get("status", "unchecked")
            fields = {
                k: [first.get(k, []), second.get(k, [])]
                for k in ("missing", "conflicts", "origins")
                if first.get(k, []) != second.get(k, [])
            }
            if start == end and not fields:
                continue
            kind = "changed"
            if first.get("last_identified") is False and second.get("identified"):
                kind = "added"
            elif end == "missing" and first.get("last_identified"):
                kind = "lost"
            result[kind].append(
                {
                    **label,
                    "target": (first or second)["target"],
                    "before": start,
                    "after": end,
                    "fields": fields,
                }
            )
    return result


def changes(before, after):
    """Separate denominator changes and unknown checks from real listing changes."""
    if before["requests"] != after["requests"]:
        raise ValueError("Compare the same workload")

    def groups(report):
        return {(name,): item for name, item in report["aggregators"].items()}

    def surfaces(report):
        return {
            (s["aggregator"], s["surface"], s["model_version"]): s
            for s in report["surfaces"]
        }

    old, new = _by_target(before["references"]), _by_target(after["references"])
    common = old.keys() & new.keys()
    return {
        "reference_added": [new[k]["target"] for k in sorted(new.keys() - old.keys())],
        "reference_removed": [
            old[k]["target"] for k in sorted(old.keys() - new.keys())
        ],
        **_delta(groups(before), groups(after), common),
        "surfaces": _delta(surfaces(before), surfaces(after), common),
    }
