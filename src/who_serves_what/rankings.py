"""Build task-specific leaderboards from published or caller-supplied results."""

from collections import defaultdict

from ._benchmarks import PUBLISHED, Evaluation, Result

__all__ = ["Evaluation", "Result", "catalog", "leaderboard"]


def _selection(view, evaluations):
    if view not in {"model", "agent", "index"}:
        raise ValueError("Choose the model, agent or index view")
    selected = {}
    for evaluation in evaluations:
        if evaluation.view != view:
            continue
        key = (evaluation.task, evaluation.benchmark, evaluation.version)
        if key in selected:
            raise ValueError(f"Choose a single source and configuration for {key}")
        selected[key] = evaluation
    return selected


def catalog(*, view="model", evaluations=PUBLISHED):
    """List tasks, benchmarks and versions in one view, in source order."""
    tasks = {}
    for task, benchmark, version in _selection(view, evaluations):
        choices = tasks.setdefault(task, {})
        choices.setdefault(benchmark, []).append(version)
    return tasks


def _participants(evaluation):
    scores = defaultdict(set)
    aliases = defaultdict(set)
    for result in evaluation.results:
        model = result.model_version
        scores[model, result.agent].add(result.score)
        for host, base_id in result.base_ids:
            aliases[host, base_id].add(model)
    return scores, aliases


def _match_hosts(reports, hosts, deployment, versions, aliases):
    # Display names can identify a whole family. Only exact base IDs and
    # explicitly documented host-specific aliases can establish a match.
    offers = {
        (offer["host"], offer["base_id"], offer["deployment"])
        for report in reports
        for offer in report["offerings"]
        if (hosts is None or offer["host"] in hosts)
        and deployment in (None, offer["deployment"])
    }
    matched = defaultdict(list)
    unresolved = []
    for host, base_id, kind in sorted(offers):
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
                    "position": None,
                    "hosts": [identity],
                    "reason": reason,
                }
            )
    return matched, unresolved


def leaderboard(
    task,
    benchmark,
    version,
    *,
    view="model",
    reports=(),
    hosts=None,
    deployment=None,
    evaluations=PUBLISHED,
):
    """Rank one benchmark version under one evaluation protocol.

    Reports attach host IDs to exact versions. Supplying hosts restricts
    the board to offerings from those hosts. Supplying a deployment restricts
    it to "serverless" or "dedicated" offerings. The JSON-compatible result
    gives tied scores the same position within the selected participants.
    """
    if deployment not in (None, "serverless", "dedicated"):
        raise ValueError("Choose serverless or dedicated deployments")
    key = (task, benchmark, version)
    evaluation = _selection(view, evaluations).get(key)
    if evaluation is None:
        raise ValueError(f"Unknown {view} evaluation {key}")

    if hosts is not None:
        hosts = {hosts} if isinstance(hosts, str) else set(hosts)
    scores, aliases = _participants(evaluation)
    versions = {model for model, _ in scores}
    matched, unranked = _match_hosts(reports, hosts, deployment, versions, aliases)
    restricted = hosts is not None or deployment is not None
    ranked = []
    for (model, agent), values in sorted(scores.items()):
        if restricted and model not in matched:
            continue
        score = next(iter(values)) if len(values) == 1 else None
        row = {
            "model_version": model,
            "agent": agent,
            "score": score,
            "position": None,
            "hosts": matched.get(model, []),
        }
        if score is None:
            row["reason"] = "ambiguous_score" if len(values) > 1 else "missing_score"
            unranked.append(row)
        else:
            ranked.append(row)

    ranked.sort(key=lambda row: row["score"], reverse=evaluation.higher_is_better)
    for index, row in enumerate(ranked):
        if index == 0 or row["score"] != ranked[index - 1]["score"]:
            position = index + 1
        row["position"] = position

    metadata = {
        key: value for key, value in vars(evaluation).items() if key != "results"
    }
    return {**metadata, "ranked": ranked, "unranked": unranked}
