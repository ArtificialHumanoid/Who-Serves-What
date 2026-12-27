"""Find plans for model inference and benchmark data from dated, offline evidence."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

from ._sources import utc_now

__all__ = ["PUBLISHED", "Offer", "Plan", "catalog"]


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Use nonempty names and descriptions")
    return value


def _day(value):
    if date.fromisoformat(_text(value)).isoformat() != value:
        raise ValueError("Use YYYY-MM-DD")


def _names(values):
    if isinstance(values, str):
        values = (values,)
    return tuple(sorted({_text(value) for value in values}))


def _count(value):
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("Use a nonnegative integer for a request count")


@dataclass(frozen=True, kw_only=True)
class Offer:
    """Features available together on one model version or endpoint."""

    model_version: str | None = None
    endpoint: str | None = None
    features: tuple[str, ...] = ()

    def __post_init__(self):
        if self.model_version is None and self.endpoint is None:
            raise ValueError("Name a model version or endpoint")
        for value in (self.model_version, self.endpoint):
            if value is not None:
                _text(value)
        object.__setattr__(self, "features", _names(self.features))


@dataclass(frozen=True, kw_only=True)
class Plan:
    """One reading of a product plan. expires_on is the first ineligible day."""

    provider: str
    product: str
    name: str
    offers: tuple[Offer, ...]
    eligibility: str
    billing: str | None
    source_url: str | None
    checked_on: str | None
    references: tuple[str, ...] = ()
    request_limit: int | None = None
    reset: str | None = None
    at_limit: str | None = None
    quota_note: str | None = None
    expires_on: str | None = None

    def __post_init__(self):
        for value in (self.provider, self.product, self.name, self.eligibility):
            _text(value)
        for value in (self.reset, self.quota_note):
            if value is not None:
                _text(value)
        if self.billing not in (
            "free",
            "subscription",
            "metered",
            "trial",
            "credit",
            None,
        ):
            raise ValueError("Unknown billing method")
        if self.at_limit not in ("blocked", "paid", None):
            raise ValueError("Unknown overage rule")
        _count(self.request_limit)
        for day in (self.checked_on, self.expires_on):
            if day is not None:
                _day(day)
        references = _names(self.references)
        for url in (self.source_url, *references):
            if url is None:
                continue
            parts = urlsplit(_text(url))
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError("Supply an HTTP or HTTPS source URL")
        offers = tuple(self.offers)
        if not offers or any(not isinstance(item, Offer) for item in offers):
            raise ValueError("Supply at least one Offer")

        def order(offer):
            return offer.model_version or "", offer.endpoint or "", offer.features

        object.__setattr__(self, "offers", tuple(sorted(set(offers), key=order)))
        object.__setattr__(self, "references", references)


_AA = "https://artificialanalysis.ai/data-api/docs"
_GEMINI = "https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite"
_CHECKED = "2026-12-27"


def _aa(name, billing, limit, eligibility):
    # All keys can request the limited response, including paid keys.
    offers = [
        Offer(
            endpoint="/api/v2/language/models/free",
            features=("intelligence_index", "token_prices"),
        )
    ]
    references = [
        "https://artificialanalysis.ai/data-api",
        _AA + "/reference#getLanguageModelsFree",
    ]
    if billing == "subscription":
        offers.extend(
            (
                Offer(
                    endpoint="/api/v2/language/models",
                    features=("intelligence_index", "token_prices", "benchmark_scores"),
                ),
                Offer(
                    endpoint="/api/v2/language/agents/coding",
                    features=("coding_agent_index", "benchmark_scores"),
                ),
            )
        )
        references.extend(
            (_AA + "/reference#getLanguageModels", _AA + "/reference#getCodingAgents")
        )
    return Plan(
        provider="Artificial Analysis",
        product="Data API",
        name=name,
        billing=billing,
        offers=tuple(offers),
        eligibility="Organization API key. " + eligibility,
        request_limit=limit,
        reset="24 hours after the first request in the window",
        at_limit="blocked",
        quota_note="All keys in the same scope share the REST quota. "
        "HTTP 429 gives the wait in Retry-After."
        + (" The contract sets the limit." if limit is None else ""),
        source_url=_AA,
        checked_on=_CHECKED,
        references=tuple(references),
    )


def _gemini(name, billing, eligibility, features):
    return Plan(
        provider="Google",
        product="Gemini API",
        name=name,
        billing=billing,
        offers=(
            Offer(
                model_version="gemini-3.1-flash-lite",
                features=("text_input", "text_output", *features),
            ),
        ),
        eligibility=eligibility,
        reset="Daily requests reset at midnight Pacific time.",
        at_limit="blocked",
        quota_note="Standard inference. Check the project's current limits in AI Studio. "
        "Minute limits on requests and input tokens also apply.",
        source_url=_GEMINI,
        checked_on=_CHECKED,
        references=(
            "https://aistudio.google.com/docs/rate-limits",
            "https://aistudio.google.com/docs/billing",
        ),
    )


PUBLISHED = (
    _aa("Free", "free", 100, "For organizations with fewer than 150 employees."),
    _aa(
        "Pro",
        "subscription",
        500,
        "Pro seat in an organization with fewer than 150 employees.",
    ),
    _aa(
        "Commercial",
        "subscription",
        None,
        "Commercial agreement for organizations with 150 or more employees.",
    ),
    _gemini("Free", "free", "Active project. Some projects require verification.", ()),
    _gemini(
        "Paid", "metered", "Project with active paid billing.", ("context_caching",)
    ),
)


def _readings(plans, provider, product, day):
    """Choose whole snapshots before filtering. Independent sources may disagree."""
    snapshots = defaultdict(list)
    for plan in plans:
        if not isinstance(plan, Plan):
            raise TypeError("Supply Plan records")
        if provider is not None and provider != plan.provider:
            continue
        if product is not None and product != plan.product:
            continue
        if plan.checked_on is None or plan.checked_on <= day:
            snapshots[plan.provider, plan.product, plan.source_url].append(plan)

    groups = defaultdict(list)
    for snapshot in snapshots.values():
        latest = max(p.checked_on or "" for p in snapshot)
        for plan in dict.fromkeys(snapshot):
            if plan.checked_on is None or plan.checked_on == latest:
                groups[plan.provider, plan.product, plan.name].append(plan)
    return groups.values()


def _record(plan):
    """Separate the terms to compare from the evidence that supports them."""
    row = vars(plan).copy()
    evidence = {key: row.pop(key) for key in ("checked_on", "source_url", "references")}
    evidence["references"] = list(evidence["references"])
    row["offers"] = [dict(vars(o), features=list(o.features)) for o in plan.offers]
    return row, evidence


def _classify(group, requests, day, access):
    """Return the destination and reason for a plan, or skip a different access type."""
    if any(p.source_url is None or p.checked_on is None for p in group):
        return "review", "missing_evidence"
    plan = group[0]
    if plan.expires_on is not None and day >= plan.expires_on:
        return "excluded", "expired"
    if plan.billing is None:
        return "review", "unknown_billing"
    if plan.billing in ("trial", "credit"):
        return "excluded", plan.billing
    kind = "free" if plan.billing == "free" else "paid"
    # Only a free allowance with a possible overage can change category.
    can_charge = kind == "free" and requests is not None and plan.at_limit != "blocked"
    if access is not None and access != kind and not can_charge:
        return None
    if kind == "free" and plan.request_limit is not None:
        if plan.request_limit == 0:
            return "review", "zero_allowance"
        if plan.reset is None:
            return "review", "unknown_reset"
    if requests is not None:
        if plan.request_limit is None:
            return "review", "unknown_limit"
        if requests > plan.request_limit:
            if plan.at_limit is None:
                return "review", "unknown_overage"
            if plan.at_limit == "blocked":
                return "excluded", "limit_exceeded"
            if access == "free":
                return "excluded", "paid_overage"
            kind = "paid"
    if access is None or access == kind:
        return "providers", kind
    return None


def catalog(
    *,
    access=None,
    provider=None,
    product=None,
    model_version=None,
    endpoint=None,
    features=(),
    requests=None,
    as_of=None,
    plans=PUBLISHED,
):
    """Group qualifying plans by provider without contacting the provider.

    Omit access for both free and paid plans. Names are exact. One offer
    must cover every requested feature. requests is the total count in
    each plan's window, including usage already charged to that quota.
    as_of defaults to the UTC date. Supply complete readings per provider,
    product, source URL, and check date in plans to replace the bundled ones.

    The JSON-compatible report separates conflicting or incomplete evidence
    in review from expired, temporary, or over-limit offers in excluded.
    """
    if access not in (None, "free", "paid"):
        raise ValueError("Choose free or paid access, or omit it")
    for value in (provider, product, model_version, endpoint):
        if value is not None:
            _text(value)
    _count(requests)
    day = utc_now()[:10] if as_of is None else as_of
    _day(day)
    required = set(_names(features))

    def matches(offer):
        return (
            (model_version is None or offer.model_version == model_version)
            and (endpoint is None or offer.endpoint == endpoint)
            and required.issubset(offer.features)
        )

    report = {"providers": {}, "review": [], "excluded": []}
    for group in _readings(plans, provider, product, day):
        if not any(matches(o) for plan in group for o in plan.offers):
            continue
        first = group[0]
        rows, evidence = zip(*map(_record, group))
        row = rows[0]
        if any(other != row for other in rows[1:]):
            report["review"].append(
                {
                    "provider": first.provider,
                    "product": first.product,
                    "name": first.name,
                    "reason": "conflict",
                    "observations": [
                        dict(item, **ref) for item, ref in zip(rows, evidence)
                    ],
                }
            )
            continue
        selection = _classify(group, requests, day, access)
        if selection is None:
            continue
        destination, detail = selection
        row["evidence"] = list(evidence)
        row["offers"] = [
            item for o, item in zip(first.offers, row["offers"]) if matches(o)
        ]
        if destination == "providers":
            row["access"] = detail
            report["providers"].setdefault(first.provider, []).append(row)
        else:
            report[destination].append(dict(row, reason=detail))
    return report
