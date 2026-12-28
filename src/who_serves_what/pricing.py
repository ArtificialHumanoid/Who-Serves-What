"""Compare dated hosted API schedules without inferring adapter support."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from fractions import Fraction
from urllib.parse import urlsplit

from ._sources import _instant
from .plans import _day, _text
from .providers import _number
from .rankings import _bounds, _display_score, _rank_ranges, _reported_value

__all__ = ["FLEX", "LUNA", "Offer", "Quote", "Rates", "Request", "compare"]


def _record(value):
    """Preserve exact amounts through a JSON round trip."""
    return asdict(
        value, dict_factory=lambda fields: {k: _reported_value(v) for k, v in fields}
    )


def _positive(value):
    if type(value) is not int or value < 1:
        raise ValueError("Use a positive integer")


def _source(url):
    parsed = urlsplit(_text(url))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Supply an HTTP or HTTPS source URL")


@dataclass(frozen=True)
class Request:
    """Give total input and billed output. Cache and reasoning counts are subsets."""

    input_tokens: int
    output_tokens: int
    cache_read: int = 0
    cache_write: int = 0
    reasoning: int = 0

    def __post_init__(self):
        if any(type(n) is not int or n < 0 for n in vars(self).values()):
            raise ValueError("Supply nonnegative whole token counts")
        if self.cache_read + self.cache_write > self.input_tokens:
            raise ValueError("Cache reads and writes must fit within input")
        if self.reasoning > self.output_tokens:
            raise ValueError("Include reasoning tokens in billed output")


@dataclass(frozen=True, order=True)
class Offer:
    """Identify the version, provider, native ID or profile, route, tier, and seller."""

    model_version: str
    provider: str
    provider_id: str
    geography: str
    tier: str
    channel: str = "direct"

    def __post_init__(self):
        for name in vars(self).values():
            _text(name)


_Amount = int | Fraction | str | None


@dataclass(frozen=True)
class Rates:
    """Quote exact rates per token unit plus a fixed fee per request, if any."""

    uncached: _Amount
    output: _Amount
    cache_read: _Amount = None
    cache_write: _Amount = None
    fee: _Amount = 0

    def __post_init__(self):
        for name, value in vars(self).items():
            object.__setattr__(self, name, _number(value))


@dataclass(frozen=True, kw_only=True)
class Quote:
    """Quote a flat rate or two context bands. Omit batch_hours for synchronous use."""

    offer: Offer
    short: Rates
    source_url: str
    retrieved_at: str
    currency: str = "USD"
    per_tokens: int = 1_000_000
    effective_on: str | None = None
    batch_hours: int | None = None
    threshold: int | None = None
    boundary: str = "short"
    whole_request: bool = True
    long: Rates | None = None
    delivery_url: str | None = None

    def __post_init__(self):
        if not isinstance(self.offer, Offer) or not isinstance(self.short, Rates):
            raise TypeError("Supply an Offer and Rates")
        _source(self.source_url)
        if self.delivery_url is not None:
            _source(self.delivery_url)
        _instant(self.retrieved_at)
        if self.effective_on is not None:
            _day(self.effective_on)
        _text(self.currency)
        _positive(self.per_tokens)
        if self.batch_hours is not None:
            _positive(self.batch_hours)
        elif self.offer.tier.strip().casefold() == "batch":
            raise ValueError("Specify the batch completion window")
        if self.threshold is not None:
            _positive(self.threshold)
        elif (
            self.long is not None or self.boundary != "short" or not self.whole_request
        ):
            raise ValueError("A second band needs an input threshold")
        if self.long is not None and not isinstance(self.long, Rates):
            raise TypeError("Supply Rates for the long band")
        if (
            self.boundary not in ("short", "long")
            or type(self.whole_request) is not bool
        ):
            raise ValueError(
                "Specify which band includes the threshold and how it applies"
            )

    def band(self, request):
        """Choose the band before subtracting cached tokens or combining requests."""
        if self.threshold is None:
            return "flat"
        if request.input_tokens == self.threshold:
            return self.boundary
        return "long" if request.input_tokens > self.threshold else "short"

    def _rates(self, band):
        return self.long if band == "long" else self.short

    def _price(self, request):
        band = self.band(request)
        rates = self._rates(band)
        if rates is None:
            return {"band": band, "total": None, "reason": "missing_band"}
        if band == "long" and not self.whole_request:
            # Aggregate counts do not say which cached tokens fall above the threshold.
            return {"band": band, "total": None, "reason": "marginal_rates"}
        return {"band": band, **_bill(request, rates, self.per_tokens)}


def _bill(request, rates, per_tokens):
    """Keep each charge exact, including the zero for an unused component."""
    units = {
        "uncached": request.input_tokens - request.cache_read - request.cache_write,
        "cache_read": request.cache_read,
        "cache_write": request.cache_write,
        "output": request.output_tokens,
        "fee": 1,
    }
    costs, missing = {}, []
    for name, count in units.items():
        rate = getattr(rates, name)
        if count and rate is None:
            missing.append(name)
            costs[name] = None
        else:
            unit = 1 if name == "fee" else per_tokens
            costs[name] = Fraction(rate or 0) * count / unit
    return {
        "units": units,
        "costs": {name: _reported_value(cost) for name, cost in costs.items()},
        "missing": missing,
        "total": None if missing else _reported_value(sum(costs.values())),
        **({"reason": "missing_rate"} if missing else {}),
    }


def _workload(requests):
    items = tuple(requests)
    if not items or any(not isinstance(item, Request) for item in items):
        raise ValueError("Supply one or more Request instances")
    return items


def compare(
    model_version,
    requests,
    *,
    quotes,
    geography=None,
    tier=None,
    max_batch_hours=0,
    currency="USD",
):
    """
    Rank hosted offers by the exact sum of their per-request bills.

    Supply one schedule per offer. Match geography and tier literally when
    specified. Synchronous delivery is required unless a batch window fits.
    The JSON result keeps the source, calculation, and unresolved charges.
    """
    _text(model_version)
    _text(currency)
    for name in (geography, tier):
        if name is not None:
            _text(name)
    if type(max_batch_hours) is not int or max_batch_hours < 0:
        raise ValueError("Use nonnegative whole hours")
    requests = _workload(requests)
    grouped = defaultdict(dict)
    for quote in quotes:
        if not isinstance(quote, Quote):
            raise TypeError("Supply Quote instances")
        grouped[quote.offer][quote] = _record(quote)

    candidates, unranked, excluded = [], [], []
    for offer, schedules in sorted(grouped.items()):
        quote = next(iter(schedules))
        row = {"offer": asdict(offer), "total": None, "position": None}
        if len(schedules) == 1:
            row["quote"] = schedules[quote]
        else:
            row["quotes"] = list(schedules.values())
        if offer.model_version != model_version:
            excluded.append(dict(row, reason="different_version"))
        elif geography is not None and offer.geography != geography:
            excluded.append(dict(row, reason="geography"))
        elif tier is not None and offer.tier != tier:
            excluded.append(dict(row, reason="tier"))
        elif len(schedules) > 1:
            unranked.append(dict(row, reason="conflicting_quotes"))
        elif (quote.batch_hours or 0) > max_batch_hours:
            excluded.append(dict(row, reason="delivery_window"))
        elif quote.currency != currency:
            unranked.append(dict(row, reason="different_currency"))
        else:
            bills = [quote._price(request) for request in requests]
            row["requests"] = bills
            reason = next((b["reason"] for b in bills if "reason" in b), None)
            if reason:
                unranked.append(dict(row, reason=reason))
                continue
            total = sum(Fraction(*bill["total"]) for bill in bills)
            row.update(
                total=_reported_value(total), score=total, score_bounds=_bounds(total)
            )
            candidates.append(row)
    ranked = _rank_ranges(candidates, "score_bounds", False)
    for row in ranked:
        _display_score(row, places=None)
    return {
        "model_version": model_version,
        "currency": currency,
        "geography": geography,
        "tier": tier,
        "max_batch_hours": max_batch_hours,
        "requests": [asdict(r) for r in requests],
        "ranked": ranked,
        "unranked": unranked,
        "excluded": excluded,
    }


# Recheck of the 25 December example. The source dates below are retrieval
# times, not estimates of when the rates became effective.
_OPENAI = "https://developers.openai.com/api/docs/"
_MODEL = "gpt-6-luna"


def _luna(provider, model_id, geography, tier, short, long, **options):
    bedrock = provider == "Amazon Bedrock"
    return Quote(
        offer=Offer(_MODEL, provider, model_id, geography, tier),
        short=short,
        long=long,
        threshold=272_000,
        source_url=(
            "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.html"
            if bedrock
            else _OPENAI + "models/gpt-6-luna.md"
        ),
        retrieved_at="2026-12-27T20:44:28Z" if bedrock else "2026-12-27T20:44:27Z",
        **options,
    )


_STANDARD = (
    Rates("0.10", "0.50", "0.01", "0.125"),
    Rates("0.20", "0.75", "0.02", "0.25"),
)
_DISCOUNT = (
    Rates("0.05", "0.25", "0.005", "0.0625"),
    Rates("0.10", "0.375", "0.01", "0.125"),
)
LUNA = (
    _luna("OpenAI", _MODEL, "default", "Standard", *_STANDARD),
    _luna(
        "Amazon Bedrock", "global.openai.gpt-6-luna", "global", "Standard", *_STANDARD
    ),
    _luna(
        "Amazon Bedrock",
        "us.openai.gpt-6-luna",
        "US",
        "Standard",
        Rates("0.11", "0.55", "0.011", "0.1375"),
        Rates("0.22", "0.825", "0.022", "0.275"),
    ),
    _luna(
        "OpenAI",
        _MODEL,
        "default",
        "Batch",
        *_DISCOUNT,
        batch_hours=24,
        delivery_url=_OPENAI + "guides/batch/",
    ),
)
FLEX = _luna(
    "OpenAI",
    _MODEL,
    "default",
    "Flex",
    *_DISCOUNT,
    delivery_url=_OPENAI + "guides/flex-processing",
)
