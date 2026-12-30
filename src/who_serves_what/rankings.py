"""Rank published or caller-supplied results by task or composite index scope."""

from bisect import bisect_left
from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict
from fractions import Fraction

from . import _text_tables
from ._benchmarks import (
    Evaluation,
    Participant,
    Result,
    _comparison_field,
    _comparison_name,
    _evaluation,
)
from .published_tables import _shipped

__all__ = [
    "Evaluation",
    "Participant",
    "Result",
    "catalog",
    "leaderboard",
    "leaderboards",
]

PUBLISHED = tuple(map(_evaluation, _shipped("score")))

_TASK_KEYS = {
    "Complete terminal tasks": "terminal",
    "Produce a mergeable change": "patches",
    "Preserve behavior across languages": "migration",
    "Explain an existing codebase": "codebase-qa",
    "Respond to sensitive requests": "sensitive-requests",
}

_SCOPE_KEYS = {
    "Compare models across domains": "general",
    "Compare coding agents across tasks": "coding",
}


def _key(field, name, catalog=None):
    if catalog is not None and field == "task":
        return catalog.task(name)
    aliases = _SCOPE_KEYS if field == "scope" else _TASK_KEYS
    return aliases.get(name, name)


def _matches(
    evaluations,
    name,
    benchmark,
    version,
    *,
    task,
    view="model",
    scope=None,
    catalog=None,
):
    """Filter a single view in source order, preserving exact editions."""
    field = _comparison_field(view)
    wanted = None
    if name is not None or task is not None or scope is not None:
        wanted = _key(
            field, _comparison_name(view, task, scope, positional=name), catalog
        )
    if catalog is not None and field == "task":
        benchmark = catalog.benchmark(benchmark)
    for evaluation in evaluations:
        group = _key(field, getattr(evaluation, field), catalog)
        if wanted is not None and group != wanted:
            continue
        suite = evaluation.benchmark
        if catalog is not None and field == "task":
            suite = catalog.benchmark(suite)
            if evaluation.version not in catalog.tasks.get(group, {}).get(suite, ()):
                continue
        if benchmark is not None and suite != benchmark:
            continue
        if version is not None and evaluation.version != version:
            continue
        yield (group, suite, evaluation.version), evaluation


def _selection(
    view="model",
    evaluations=PUBLISHED,
    name=None,
    benchmark=None,
    version=None,
    *,
    task=None,
    scope=None,
    test=None,
    metric=None,
    catalog=None,
):
    selected = {}
    in_view = (item for item in evaluations if item.view == view)
    for key, evaluation in _matches(
        in_view,
        name,
        benchmark,
        version,
        task=task,
        view=view,
        scope=scope,
        catalog=catalog,
    ):
        if test is not None and evaluation.test != test:
            continue
        if metric is not None and evaluation.metric != metric:
            continue
        key = (*key, evaluation.test, evaluation.metric)
        if key in selected:
            raise ValueError(f"Choose a single source and configuration for {key}")
        selected[key] = evaluation
    return selected


class _Catalog(dict):
    """Resolve only the full names defined for this view."""

    def __init__(self, view, catalog):
        super().__init__()
        self._field = _comparison_field(view)
        self._catalog = catalog

    def __getitem__(self, name):
        return super().__getitem__(_key(self._field, name, self._catalog))

    def __contains__(self, name):
        return super().__contains__(_key(self._field, name, self._catalog))

    def get(self, name, default=None):
        return super().get(_key(self._field, name, self._catalog), default)


def catalog(
    name=None,
    /,
    benchmark=None,
    version=None,
    *,
    task=None,
    scope=None,
    view="model",
    evaluations=PUBLISHED,
    test=None,
    metric=None,
    catalog=None,
):
    """List matching benchmarks and versions by task or index scope.

    Use any combination of filters. Omitted filters include every value
    in the selected view. Full names and shorthands select the same group.
    A caller catalog limits task results to its tracked editions and
    resolves its aliases. Each matching edition is listed once.
    """
    selected = _selection(
        view,
        evaluations,
        name,
        benchmark,
        version,
        task=task,
        scope=scope,
        test=test,
        metric=metric,
        catalog=catalog,
    )
    groups = _Catalog(view, catalog)
    for group, suite, edition in dict.fromkeys(key[:3] for key in selected):
        groups.setdefault(group, {}).setdefault(suite, []).append(edition)
    return groups


def _participants(evaluation):
    groups = defaultdict(list)
    aliases = defaultdict(set)
    for result in evaluation.results:
        participant = result.participant
        key = (
            (participant.source, participant.report_id)
            if participant
            else (result.model_version, result.agent)
        )
        groups[key].append(result)
        for host, base_id in result.base_ids:
            aliases[host, base_id].add(result.model_version)
    return groups, aliases


def _rank_matches(selected, reports, hosts, deployment):
    if deployment not in (None, "serverless", "dedicated"):
        raise ValueError("Choose serverless or dedicated deployments")
    if not selected:
        return []
    # Consume provider reports once. Each evaluation has its own model aliases.
    if hosts is not None:
        hosts = {hosts} if isinstance(hosts, str) else set(hosts)
    offers = {
        (offer["host"], offer["base_id"], offer["deployment"])
        for report in reports
        for offer in report["offerings"]
        if (hosts is None or offer["host"] in hosts)
        and deployment in (None, offer["deployment"])
    }
    ordered = sorted(offers)
    restricted = hosts is not None or deployment is not None
    boards = []
    for (group, suite, *_), evaluation in selected.items():
        metadata, entries, unmatched = _prepare(
            group, suite, evaluation, ordered, restricted
        )
        boards.append(_finish(metadata, [row for row, _ in entries], unmatched))
    return boards


def _match_hosts(offers, versions, aliases):
    # Display names can identify a whole family. Only exact base IDs and
    # explicitly documented host-specific aliases can establish a match.
    matched = defaultdict(list)
    unresolved = []
    for host, base_id, kind in offers:
        identity = {"host": host, "base_id": base_id, "deployment": kind}
        candidates = set(aliases.get((host, base_id), ()))
        if base_id in versions:
            candidates.add(base_id)
        if len(candidates) == 1:
            matched[candidates.pop()].append(identity)
        else:
            reason = "ambiguous_version" if candidates else "unmatched_version"
            unresolved.append(
                {
                    "model_version": None,
                    "agent": None,
                    "score": None,
                    "score_bounds": None,
                    "reported_scores": [],
                    "position": None,
                    "position_bounds": None,
                    "hosts": [identity],
                    "reason": reason,
                }
            )
    return matched, unresolved


def leaderboards(
    name=None,
    /,
    benchmark=None,
    version=None,
    *,
    task=None,
    scope=None,
    view="model",
    reports=(),
    hosts=None,
    deployment=None,
    evaluations=PUBLISHED,
    test=None,
    metric=None,
    catalog=None,
):
    """Return one leaderboard per matching evaluation in source order.

    With a caller catalog, pass its evaluations and use its names or aliases.
    Each test and metric has its own ranking.

    Filter by any combination of task (scope for indices), benchmark, and
    version. Pass the full name or shorthand first or by keyword. With no
    matches the result is an empty list.

    Reports attach host IDs to exact versions. Supplying hosts restricts
    the board to offerings from those hosts. Supplying a deployment restricts
    it to "serverless" or "dedicated" offerings. The JSON-compatible result
    gives tied scores the same position within the selected participants.
    A position is assigned only if all feasible scores give the same rank.
    Use position_bounds for the best and worst ranks and score_bounds for
    the two exact score endpoints.
    """
    selected = _selection(
        view,
        evaluations,
        name,
        benchmark,
        version,
        task=task,
        scope=scope,
        test=test,
        metric=metric,
        catalog=catalog,
    )
    return _rank_matches(selected, reports, hosts, deployment)


def leaderboard(
    name=None,
    /,
    benchmark=None,
    version=None,
    *,
    task=None,
    scope=None,
    view="model",
    reports=(),
    hosts=None,
    deployment=None,
    evaluations=PUBLISHED,
    test=None,
    metric=None,
    catalog=None,
):
    """Return the sole matching leaderboard. Raise ValueError for zero or many."""
    selected = _selection(
        view,
        evaluations,
        name,
        benchmark,
        version,
        task=task,
        scope=scope,
        test=test,
        metric=metric,
        catalog=catalog,
    )
    if not selected:
        filters = (name or task or scope, benchmark, version)
        if test is not None or metric is not None:
            filters += (test, metric)
        raise ValueError(f"Unknown {view} evaluation {filters}")
    for i, field in enumerate(
        (_comparison_field(view), "benchmark", "version", "test", "metric")
    ):
        choices = list(dict.fromkeys(key[i] for key in selected))
        if len(choices) > 1:
            raise ValueError(f"Choose a {field} from {choices} or use leaderboards()")
    (board,) = _rank_matches(selected, reports, hosts, deployment)
    return board


def _bounds(value):
    """Use the supplied number exactly. Only decimal text asserts rounding."""
    point = Fraction(value)
    if isinstance(value, str):
        places = len(value.partition(".")[2])
        half = Fraction(1, 2 * 10**places)
        return point - half, point + half
    return point, point


def _rank_ranges(rows, field, higher_is_better):
    """Bound each competition rank across all feasible scores or counts."""
    # Work in ascending order so a strictly smaller value always wins.
    intervals = [row[field] for row in rows]
    if higher_is_better:
        intervals = [(-high, -low) for low, high in intervals]
    starts = sorted(low for low, _ in intervals)
    ends = sorted(high for _, high in intervals)
    ranked = []
    for row, (low, high) in zip(rows, intervals, strict=True):
        # Count rivals who must beat this row, then those who can beat it.
        # Only the second search can include the row's own lower endpoint.
        best = 1 + bisect_left(ends, low)
        worst = 1 + bisect_left(starts, high) - int(low < high)
        row["position_bounds"] = [best, worst]
        if best == worst:
            row["position"] = best
            ranked.append(row)
        else:
            row["reason"] = "ambiguous_precision"
    ranked.sort(key=lambda row: row["position"])
    return ranked


def _reported_value(value):
    """Preserve source decimals and encode rational inputs as JSON integer pairs."""
    return list(value.as_integer_ratio()) if isinstance(value, Fraction) else value


def _score(row, values):
    """Use the unique score when known, otherwise display the finest report."""
    reports = [_bounds(value) for value in values if value is not None]
    if not reports:
        row["reason"] = "missing_score"
        return
    low = max(start for start, _ in reports)
    high = min(end for _, end in reports)
    if low > high:
        row["reason"] = "ambiguous_score"
        return
    row["score_bounds"] = low, high
    if low == high:
        row["score"] = low
        return
    start, end = min(reports, key=lambda pair: (pair[1] - pair[0], pair[0]))
    row["score"] = (start + end) / 2


def _display_score(row, places):
    """Serialize the decision bounds separately from the displayed number."""
    row["score_bounds"] = [_reported_value(n) for n in row["score_bounds"]]
    score = row["score"]
    if places is not None:
        score = round(score, places)
    try:
        row["score"] = score.numerator if score.denominator == 1 else float(score)
    except OverflowError:
        # JSON can still display an integer outside the range of a float.
        row["score"] = round(row["score"])


def _cites_model(citation, participant):
    """Check that a supplied citation still belongs to this model report."""
    try:
        if (
            citation["source"] != participant.source
            or citation["source_snapshot"] != participant.source_snapshot
            or citation["participant_kind"] != "model"
        ):
            return False
        fields = {}
        for item in citation["identity"]:
            location = item["location"]
            field = location["field"]
            value = item["quote"]
            if field in fields or not isinstance(value, str):
                return False
            if "start" in location:
                value = _text_tables._value(value, field, None)
            fields[field] = value
        return (
            fields["report_id"] == participant.report_id
            and fields["name"] == participant.name
            and fields["version"] == participant.version
        )
    except (KeyError, TypeError):
        return False


def _host_version(result):
    if result.participant is None or result.model_version is None:
        return result.model_version
    evidence = result.evidence
    if not isinstance(evidence, dict):
        return None
    cells = evidence.get("inputs", [evidence])
    if (
        not isinstance(cells, list)
        or not cells
        or not all(_cites_model(cell, result.participant) for cell in cells)
    ):
        return None
    return result.model_version


def _prepare(key, suite, evaluation, offers, restricted):
    """Resolve identities and combine observations before selecting competitors."""
    groups, aliases = _participants(evaluation)
    host_versions = {k: _host_version(items[0]) for k, items in groups.items()}
    versions = set(host_versions.values()) - {None}
    matched, unranked = _match_hosts(offers, versions, aliases)
    entries = []
    for group, results in sorted(groups.items()):
        model = results[0].model_version
        participant = results[0].participant
        hosts = matched.get(host_versions[group], [])
        if restricted and not hosts:
            continue
        values = [r.score for r in results]
        row = {
            "model_version": model,
            "agent": results[0].agent,
            "score": None,
            "score_bounds": None,
            "reported_scores": [_reported_value(value) for value in values],
            "position": None,
            "position_bounds": None,
            "hosts": hosts,
        }
        if participant:
            row["participant"] = {**asdict(participant), "label": participant.label}
        evidence = [r.evidence for r in results if r.evidence is not None]
        if evidence:
            row["evidence"] = deepcopy(evidence)
        _score(row, values)
        if participant and participant.reference:
            row["reason"] = "reference"
        entries.append((row, results))

    metadata = {
        k: value
        for k, value in vars(evaluation).items()
        if k not in {"results", "task", "scope"}
        and not (k in ("test", "metric") and value is None)
    }
    metadata[_comparison_field(evaluation.view)] = key
    metadata["benchmark"] = suite
    return metadata, entries, unranked


def _finish(metadata, rows, unranked):
    """Rank one selected population using exact bounds, then format the scores."""
    candidates = [row for row in rows if "reason" not in row]
    ranked = _rank_ranges(candidates, "score_bounds", metadata["higher_is_better"])
    for row in rows:
        if row["score_bounds"] is not None:
            _display_score(row, metadata["display_places"])
        if "reason" in row:
            unranked.append(row)
    return {**metadata, "ranked": ranked, "unranked": unranked}
