"""Compare compatible LoRA inference offers using supplied reports and evidence."""

import re
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import asdict, dataclass
from fractions import Fraction
from functools import partial

from ._benchmarks import _DECIMAL, _native_fraction
from .rankings import _bounds, _display_score, _rank_ranges, _reported_value

__all__ = ["Measurement", "Price", "Workload", "compare"]

_Number = int | Fraction | str


def _present(value):
    return isinstance(value, str) and bool(value.strip())


def _validate_route(model_version, deployment):
    if not _present(model_version) or deployment not in ("serverless", "dedicated"):
        raise ValueError(
            "Specify an exact version and serverless or dedicated deployment"
        )


def _validate_adapter(adapter_version, rank, targets):
    """Check the version and rank and freeze the targets in a stable order."""
    if not _present(adapter_version):
        raise ValueError("Specify an exact adapter version")
    return _shape(rank, targets)


def _shape(rank, targets):
    """Validate the constraints a host can check before weights are chosen."""
    if type(rank) is not int or rank < 1:
        raise ValueError("Use a positive integer for the adapter rank")
    names = (targets,) if isinstance(targets, str) else tuple(targets)
    if not names or not all(_present(name) for name in names):
        raise ValueError("Specify at least one target and use nonempty target names")
    return tuple(sorted(set(names)))


def _number(value):
    if isinstance(value, Fraction):
        value = _native_fraction(value)
    elif isinstance(value, str) and re.fullmatch(_DECIMAL, value):
        return value
    elif value is None:
        return None
    elif type(value) is not int:
        raise ValueError("Use an integer, Fraction, decimal string, or None")
    if value < 0:
        raise ValueError("Prices and measurements must be nonnegative")
    return value


@dataclass(frozen=True)
class Workload:
    """One request and the conditions under which it is served."""

    input_tokens: int
    output_tokens: int
    settings: str
    concurrency: int = 1

    def __post_init__(self):
        for count in (self.input_tokens, self.output_tokens):
            if type(count) is not int or count < 0:
                raise ValueError("Token counts must be nonnegative integers")
        if type(self.concurrency) is not int or self.concurrency < 1:
            raise ValueError("Use a positive integer for concurrency")
        if not _present(self.settings):
            raise ValueError("Specify the workload settings")


@dataclass(frozen=True, kw_only=True)
class _Evidence:
    """Record which adapter version and configuration a source describes."""

    adapter_version: str
    rank: int
    targets: Iterable[str]
    source_url: str | None
    source_date: str | None

    def __post_init__(self):
        targets = _validate_adapter(self.adapter_version, self.rank, self.targets)
        object.__setattr__(self, "targets", targets)

    def _observation(self):
        values = asdict(self)
        values["targets"] = list(self.targets)
        return {k: _reported_value(v) for k, v in values.items()}


@dataclass(frozen=True, kw_only=True)
class Price(_Evidence):
    """Exact token rates and an explicit per-request adapter charge in one currency."""

    input_rate: _Number | None
    output_rate: _Number | None
    per_tokens: int | None
    adapter_charge: _Number | None
    currency: str
    settings: str

    def __post_init__(self):
        super().__post_init__()
        if self.per_tokens is not None and (
            type(self.per_tokens) is not int or self.per_tokens < 1
        ):
            raise ValueError("per_tokens must be a positive integer")
        for field in ("input_rate", "output_rate", "adapter_charge"):
            object.__setattr__(self, field, _number(getattr(self, field)))


@dataclass(frozen=True, kw_only=True)
class Measurement(_Evidence):
    """A timing or generation rate. A decimal string denotes a rounded reading."""

    value: _Number | None
    workload: Workload
    unit: str
    statistic: str

    def __post_init__(self):
        super().__post_init__()
        object.__setattr__(self, "value", _number(self.value))


def _compatibility(offer, rank, targets):
    """A known incompatibility takes precedence over a gap in the evidence."""
    lower, upper = offer.get("min_rank"), offer.get("max_rank")
    if lower is not None and upper is not None and lower > upper:
        return "review", dict(offer, reason="incompatible_rank")
    if (lower is not None and rank < lower) or (upper is not None and rank > upper):
        return "excluded", dict(offer, reason="rank_out_of_range")
    support = offer.get("targets") or {}
    missing = None
    for target in targets:
        status = support.get(target)
        if status in ("blocked", "ignored"):
            return "excluded", dict(offer, reason=f"{status}_target", target=target)
        if status != "supported" and missing is None:
            missing = target
    if offer.get("adapter_support") != "external":
        return "review", dict(offer, reason="import_unverified")
    if lower is None or upper is None:
        return "review", dict(offer, reason="unknown_rank")
    default = offer.get("default_max_rank")
    if default is not None and rank > default:
        return "review", dict(offer, reason="deployment_shape_unconfirmed")
    if missing:
        return "review", dict(offer, reason="unknown_target", target=missing)
    return "eligible", offer


def _routes(host, report, base=None, deployment=None):
    """Group distinct offers and pending checks for each route in one report."""
    if not _present(host):
        raise ValueError("Use exact host names and base IDs")
    routes, excluded = {}, []
    for offer in report["offerings"]:
        if offer["host"] != host:
            raise ValueError("Report key must match the offering's host")
        if base is not None and offer["base_id"] != base:
            excluded.append(dict(offer, reason="different_version"))
        elif deployment is not None and offer["deployment"] != deployment:
            excluded.append(dict(offer, reason="different_deployment"))
        else:
            key = offer["base_id"], offer["deployment"]
            matches, _ = routes.setdefault(key, ([], []))
            if offer not in matches:
                matches.append(offer)
    for item in report.get("review", ()):
        if item.get("host", host) != host:
            raise ValueError("Report key must match the review item's host")
        if base is not None and item["base_id"] != base:
            continue
        if deployment is not None and item["deployment"] != deployment:
            continue
        key = item["base_id"], item["deployment"]
        _, pending = routes.setdefault(key, ([], []))
        pending.append(dict(item, host=host))
    return routes, excluded


def _decision(matches, pending, rank, targets):
    """Give a collector's review precedence over all offers for the same route."""
    if pending:
        return "review", pending
    if len(matches) > 1:
        route = {k: matches[0][k] for k in ("host", "base_id", "deployment")}
        return "review", [dict(route, reason="conflicting_offers")]
    if rank is None:
        return None, matches
    group, offer = _compatibility(matches[0], rank, targets)
    return group, [offer]


def _select(reports, model_version, base_ids, deployment, rank, targets):
    """Select at most one route per host. Collector review rows may omit the host."""
    groups = {"eligible": [], "excluded": [], "review": [], "report_metadata": {}}
    for host, report in sorted(reports.items()):
        base = base_ids.get(host, model_version)
        if not _present(base):
            raise ValueError("Use exact host names and base IDs")
        groups["report_metadata"][host] = {
            "checked_at": report.get("checked_at"),
            "sources": report.get("sources"),
        }
        routes, excluded = _routes(host, report, base, deployment)
        groups["excluded"].extend(excluded)
        for matches, pending in routes.values():
            group, decisions = _decision(matches, pending, rank, targets)
            groups[group].extend(decisions)
    # A subsequent refresh of the input reports must not change this comparison.
    return deepcopy(groups)


def _cost(row, price, workload, currency):
    if None in (
        price.input_rate,
        price.output_rate,
        price.adapter_charge,
        price.per_tokens,
    ):
        return "missing_price"
    if price.currency != currency:
        return "different_currency"
    if price.settings != workload.settings:
        return "different_settings"
    input_rate = Fraction(price.input_rate) / price.per_tokens
    output_rate = Fraction(price.output_rate) / price.per_tokens
    parts = {
        "input_cost": input_rate * workload.input_tokens,
        "output_cost": output_rate * workload.output_tokens,
        "adapter_charge": Fraction(price.adapter_charge),
    }
    row["calculation"] = {key: _reported_value(n) for key, n in parts.items()}
    row["score"] = sum(parts.values())
    row["score_bounds"] = _bounds(row["score"])


def _performance(row, reading, workload, unit, statistic):
    if reading.value is None:
        return "missing_measurement"
    if reading.workload != workload:
        return "different_workload"
    if not workload.output_tokens:
        return "no_output_tokens"
    if reading.unit != unit:
        return "different_unit"
    if reading.statistic != statistic:
        return "different_statistic"
    row["score"] = Fraction(reading.value)
    low, high = _bounds(reading.value)
    row["score_bounds"] = max(low, Fraction(0)), high


def _board(offers, workload, adapter, records, unit, *, statistic=None, higher=False):
    """Join evidence on the full route and rank only like-for-like observations."""
    expected = Price if statistic is None else Measurement
    candidates, unranked = [], []
    for offer in offers:
        key = offer["host"], offer["base_id"], offer["deployment"]
        record = records.get(key)
        row = {
            "host": offer["host"],
            "base_id": offer["base_id"],
            "deployment": offer["deployment"],
            "position": None,
            "position_bounds": None,
            "score": None,
            "score_bounds": None,
        }
        if record is None:
            reason = "missing_price" if expected is Price else "missing_measurement"
        elif not isinstance(record, expected):
            raise TypeError(f"Expected {expected.__name__} for {key}")
        else:
            row["evidence"] = record._observation()
            if (record.adapter_version, record.rank, record.targets) != adapter:
                reason = "different_adapter"
            elif not _present(record.source_date) or not _present(record.source_url):
                reason = "missing_source"
            elif expected is Price:
                reason = _cost(row, record, workload, unit)
            else:
                reason = _performance(row, record, workload, unit, statistic)
        if reason:
            row["reason"] = reason
            unranked.append(row)
        else:
            candidates.append(row)

    ranked = _rank_ranges(candidates, "score_bounds", higher)
    for row in candidates:
        _display_score(row, places=None)
        if "reason" in row:
            unranked.append(row)
    return {
        "unit": unit,
        "statistic": statistic,
        "higher_is_better": higher,
        "ranked": ranked,
        "unranked": unranked,
    }


def compare(
    model_version,
    *,
    reports,
    deployment,
    adapter_version,
    rank,
    targets,
    workload,
    base_ids=None,
    prices=None,
    latency=None,
    throughput=None,
    currency="USD",
    latency_statistic="p50",
    throughput_statistic="mean",
):
    """Compare one base version, deployment, and adapter without making requests.

    Map each host to its collector report. Use base_ids to specify an exact
    provider ID wherever it differs from model_version. Key prices (Price),
    time to first token (Measurement in ms), and generation throughput
    (Measurement in tokens/s) by (host, base_id, deployment).

    Supply the exact adapter_version, LoRA rank, and at least one target on
    both the request and each record. Use the same identifier for the same
    weights across hosts. Target order and duplicates do not affect matching.

    The JSON-compatible result separates incompatible and unresolved offers
    from the ranked and unranked rows for each metric.
    """
    _validate_route(model_version, deployment)
    targets = _validate_adapter(adapter_version, rank, targets)
    if not isinstance(workload, Workload):
        raise TypeError("Supply a Workload")
    if not all(
        _present(s) for s in (currency, latency_statistic, throughput_statistic)
    ):
        raise ValueError("Specify the currency and statistics to compare")

    groups = _select(reports, model_version, base_ids or {}, deployment, rank, targets)
    adapter = (adapter_version, rank, targets)
    board = partial(_board, groups["eligible"], workload, adapter)
    return {
        "model_version": model_version,
        "deployment": deployment,
        "adapter_version": adapter_version,
        "rank": rank,
        "targets": list(targets),
        "workload": asdict(workload),
        **groups,
        "cost": board(prices or {}, currency),
        "latency": board(latency or {}, "ms", statistic=latency_statistic),
        "throughput": board(
            throughput or {}, "tokens/s", statistic=throughput_statistic, higher=True
        ),
    }
