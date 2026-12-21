"""Rank published or caller-supplied results by task or composite index scope."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from fractions import Fraction

from ._benchmarks import (
    PUBLISHED,
    Evaluation,
    Result,
    _comparison_field,
    _comparison_name,
)

__all__ = ["Evaluation", "Result", "catalog", "leaderboard", "leaderboards"]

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


def _key(field, name):
    aliases = _SCOPE_KEYS if field == "scope" else _TASK_KEYS
    return aliases.get(name, name)


def _matches(evaluations, name, benchmark, version, *, task, view="model", scope=None):
    """Filter a single view in source order, preserving exact editions."""
    field = _comparison_field(view)
    wanted = None
    if name is not None or task is not None or scope is not None:
        wanted = _key(field, _comparison_name(view, task, scope, positional=name))
    for evaluation in evaluations:
        group = _key(field, getattr(evaluation, field))
        if wanted is not None and group != wanted:
            continue
        if benchmark is not None and evaluation.benchmark != benchmark:
            continue
        if version is not None and evaluation.version != version:
            continue
        yield (group, evaluation.benchmark, evaluation.version), evaluation


def _selection(view, evaluations, name, benchmark, version, *, task, scope):
    selected = {}
    in_view = (item for item in evaluations if item.view == view)
    for key, evaluation in _matches(
        in_view, name, benchmark, version, task=task, view=view, scope=scope
    ):
        if key in selected:
            raise ValueError(f"Choose a single source and configuration for {key}")
        selected[key] = evaluation
    return selected


class _Catalog(dict):
    """Resolve only the full names defined for this view."""

    def __init__(self, view):
        super().__init__()
        self._field = _comparison_field(view)

    def __getitem__(self, name):
        return super().__getitem__(_key(self._field, name))

    def __contains__(self, name):
        return super().__contains__(_key(self._field, name))

    def get(self, name, default=None):
        return super().get(_key(self._field, name), default)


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
):
    """List matching benchmarks and versions by task or index scope.

    Use any combination of filters. Omitted filters include every value
    in the selected view. Full names and shorthands select the same group.
    """
    selected = _selection(
        view, evaluations, name, benchmark, version, task=task, scope=scope
    )
    groups = _Catalog(view)
    for group, suite, edition in selected:
        groups.setdefault(group, {}).setdefault(suite, []).append(edition)
    return groups


def _participants(evaluation):
    scores = defaultdict(set)
    aliases = defaultdict(set)
    for result in evaluation.results:
        model = result.model_version
        scores[model, result.agent].add(result.score)
        for host, base_id in result.base_ids:
            aliases[host, base_id].add(model)
    return scores, aliases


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
    return [
        _rank(group, evaluation, ordered, restricted)
        for (group, _, _), evaluation in selected.items()
    ]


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
                    "position": None,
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
):
    """Return one leaderboard per matching evaluation in source order.

    Filter by any combination of task (scope for indices), benchmark, and
    version. Pass the full name or shorthand first or by keyword. With no
    matches the result is an empty list.

    Reports attach host IDs to exact versions. Supplying hosts restricts
    the board to offerings from those hosts. Supplying a deployment restricts
    it to "serverless" or "dedicated" offerings. The JSON-compatible result
    gives tied scores the same position within the selected participants.
    Use the two integer pairs in score_bounds for further calculations.
    """
    selected = _selection(
        view, evaluations, name, benchmark, version, task=task, scope=scope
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
):
    """Return the sole matching leaderboard. Raise ValueError for zero or many."""
    selected = _selection(
        view, evaluations, name, benchmark, version, task=task, scope=scope
    )
    if not selected:
        filters = (name or task or scope, benchmark, version)
        raise ValueError(f"Unknown {view} evaluation {filters}")
    for i, field in enumerate((_comparison_field(view), "benchmark", "version")):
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
    """Give each minimal observed interval a position, in score or count units."""
    # Visit contained ranges before their supersets. Every earlier range
    # ends at or below this high, so only a new low above all previous lows
    # can establish another position. Both endpoint lists increase strictly.
    starts, ends = [], []
    intervals = (row[field] for row in rows)
    for low, high in sorted(intervals, key=lambda pair: (pair[1], -pair[0])):
        if not starts or low > starts[-1]:
            starts.append(low)
            ends.append(high)

    groups = [[] for _ in starts]
    for row in rows:
        # Every observation contains at least one of the retained ranges.
        low, high = row[field]
        left = bisect_left(starts, low)
        right = bisect_right(ends, high)
        if right - left > 1:
            row["reason"] = "ambiguous_precision"
        else:
            groups[left].append(row)

    ranked = []
    for group in reversed(groups) if higher_is_better else groups:
        for row in group:
            row["position"] = len(ranked) + 1
        ranked.extend(group)
    return ranked


def _score(row, values):
    """Intersect reports for one participant and keep the finest for display."""
    if None in values:
        row["reason"] = "ambiguous_score" if len(values) > 1 else "missing_score"
        return
    reports = [_bounds(value) for value in values]
    low = max(start for start, _ in reports)
    high = min(end for _, end in reports)
    if low > high:
        row["reason"] = "ambiguous_score"
        return
    row["score_bounds"] = low, high
    start, end = min(reports, key=lambda pair: (pair[1] - pair[0], pair[0]))
    row["score"] = (start + end) / 2


def _display_score(row, places):
    """Serialize the decision bounds separately from the displayed number."""
    row["score_bounds"] = [[n.numerator, n.denominator] for n in row["score_bounds"]]
    score = row["score"]
    if places is not None:
        score = round(score, places)
    try:
        row["score"] = score.numerator if score.denominator == 1 else float(score)
    except OverflowError:
        # JSON can still display an integer outside the range of a float.
        row["score"] = round(row["score"])


def _rank(key, evaluation, offers, restricted):
    scores, aliases = _participants(evaluation)
    versions = {model for model, _ in scores}
    matched, unranked = _match_hosts(offers, versions, aliases)
    rows = []
    for (model, agent), values in sorted(scores.items()):
        if restricted and model not in matched:
            continue
        row = {
            "model_version": model,
            "agent": agent,
            "score": None,
            "score_bounds": None,
            "position": None,
            "hosts": matched.get(model, []),
        }
        _score(row, values)
        rows.append(row)

    candidates = [row for row in rows if row["score_bounds"] is not None]
    ranked = _rank_ranges(candidates, "score_bounds", evaluation.higher_is_better)
    for row in candidates:
        _display_score(row, evaluation.display_places)
    unranked.extend(row for row in rows if "reason" in row)

    metadata = {
        k: value
        for k, value in vars(evaluation).items()
        if k not in {"results", "task", "scope"}
    }
    metadata[_comparison_field(evaluation.view)] = key
    return {**metadata, "ranked": ranked, "unranked": unranked}
