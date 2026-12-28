"""Reviewed listings and the dated evidence for the offline coverage examples."""

from dataclasses import dataclass

from . import pricing
from ._sources import _instant
from .plans import _day, _text
from .pricing import Offer, Quote, Rates


@dataclass(frozen=True)
class Target:
    """Describe one reference band independently of any price or observation."""

    offer: Offer
    band: str
    threshold: int | None = None
    boundary: str = "short"
    whole_request: bool = True

    def __post_init__(self):
        if not isinstance(self.offer, Offer):
            raise TypeError("Supply the reference offer")
        if self.threshold is None:
            if (
                self.band != "flat"
                or self.boundary != "short"
                or not self.whole_request
            ):
                raise ValueError("Use flat for a schedule with no threshold")
        else:
            pricing._positive(self.threshold)
            if self.band not in ("short", "long") or self.boundary not in (
                "short",
                "long",
            ):
                raise ValueError("Use short or long for the band and boundary")
        if type(self.whole_request) is not bool:
            raise ValueError("State whether rates apply to the whole request")

    @classmethod
    def for_request(cls, quote, request):
        return cls(
            quote.offer,
            quote.band(request),
            quote.threshold,
            quote.boundary,
            quote.whole_request,
        )


@dataclass(frozen=True)
class Listing:
    """
    Relate one row to a reference target. Omit the target for a model name alone.

    The mapping records what a listing describes. Its prices are evidence
    only for the source that supplied them.
    """

    target: Target | None
    rates: Rates | None
    location: str
    match: str = "explicit"
    currency: str = "USD"
    per_tokens: int = 1_000_000

    def __post_init__(self):
        _text(self.location)
        _text(self.currency)
        pricing._positive(self.per_tokens)
        if self.target is not None and not isinstance(self.target, Target):
            raise TypeError("Supply a Target or None")
        if self.rates is not None and not isinstance(self.rates, Rates):
            raise TypeError("Supply Rates or None")
        if self.match not in ("explicit", "derived", "ambiguous"):
            raise ValueError("Explain how the listing identifies the target")


@dataclass(frozen=True, kw_only=True)
class Check:
    """
    Record a complete check of one surface for one model.

    An empty listing tuple confirms absence. Supply an error for a failed
    check. Use the original upstream source for a republished feed.
    """

    aggregator: str
    surface: str
    model_version: str
    source_url: str
    retrieved_at: str
    location: str
    revision: str | None
    listings: tuple[Listing, ...]
    upstream: str | None = None
    error: str | None = None
    observed_on: str | None = None
    evidence_url: str | None = None

    def __post_init__(self):
        for name in (self.aggregator, self.surface, self.model_version, self.location):
            _text(name)
        pricing._source(self.source_url)
        moment = _instant(self.retrieved_at)
        if self.evidence_url is not None:
            pricing._source(self.evidence_url)
        if self.observed_on is not None:
            _day(self.observed_on)
            if self.observed_on > moment.date().isoformat():
                raise ValueError("The observation cannot follow its retrieval")
        if self.upstream is not None:
            _text(self.upstream)
        rows = tuple(self.listings)
        if self.error is not None:
            _text(self.error)
            if rows:
                raise ValueError("A failed check cannot confirm rows")
        else:
            _text(self.revision)
        for row in rows:
            if not isinstance(row, Listing):
                raise TypeError("Supply Listing instances")
            if row.target and row.target.offer.model_version != self.model_version:
                raise ValueError("A listing must describe the checked version")
        object.__setattr__(self, "listings", rows)


# Transcription of the short-context rows from the December 25 comparison.
# Retain the exact day of observation and the separate retrieval of the issue
# body. The digest covers that UTF-8 body, not the underlying live pages.
def _luna(aggregator, surface, url, *listings, upstream=None):
    return Check(
        aggregator=aggregator,
        surface=surface,
        model_version="gpt-6-luna",
        source_url=url,
        location=f"First example / {aggregator}",
        evidence_url="https://github.com/ArtificialHumanoid/Who-Serves-What/issues/17",
        observed_on="2026-12-25",
        retrieved_at="2026-12-27T20:49:19Z",
        revision="6fd4b4758aa293c04f035f52146e2d6b1404a21b0aefad261f743787efb8823e",
        listings=listings,
        upstream=upstream,
    )


def _row(offer, location, input_rate="0.10", output_rate="0.50", *, match="explicit"):
    # No cache rates were recorded in this check. Never copy missing fields
    # from the reference schedule, even if the other prices agree.
    return Listing(
        Target(offer, "short", 272_000), Rates(input_rate, output_rate), location, match
    )


_MODEL = "gpt-6-luna"
_STANDARD, _BATCH, _FLEX = (
    Offer(_MODEL, "OpenAI", _MODEL, "default", tier)
    for tier in ("Standard", "Batch", "Flex")
)
_GLOBAL = Offer(
    _MODEL, "Amazon Bedrock", "global.openai.gpt-6-luna", "global", "Standard"
)
_US = Offer(_MODEL, "Amazon Bedrock", "us.openai.gpt-6-luna", "US", "Standard")
_ENDPOINTS = "/api/v1/models/openai/gpt-6-luna/endpoints"
LUNA = (
    _luna(
        "OpenRouter",
        "global",
        "https://openrouter.ai" + _ENDPOINTS,
        _row(_STANDARD, "OpenAI Standard"),
        _row(_GLOBAL, "Amazon Bedrock Global"),
    ),
    _luna(
        "OpenRouter",
        "us",
        "https://us.openrouter.ai" + _ENDPOINTS,
        _row(_US, "Amazon Bedrock US", "0.11", "0.55"),
    ),
    _luna(
        "OpenRouter",
        "batch",
        "https://openrouter.ai/openai/gpt-6-luna%3Abatch",
        _row(_BATCH, "OpenAI Batch", "0.05", "0.25"),
    ),
    _luna(
        "Sovyron",
        "model",
        "https://sovyron.com/models/gpt-6-luna/",
        _row(_STANDARD, "OpenAI Standard"),
        _row(_GLOBAL, "global.openai.gpt-6-luna"),
        _row(_US, "us.openai.gpt-6-luna", "0.11", "0.55"),
    ),
    _luna(
        "Vercel AI Gateway",
        "endpoints",
        "https://ai-gateway.vercel.sh/v1/models/openai/gpt-6-luna/endpoints",
        _row(_STANDARD, "openai.pricing"),
        _row(
            _GLOBAL,
            "bedrock.pricing matches Global without a profile ID",
            match="derived",
        ),
        _row(_US, "bedrock.inference_regions[geo_region=us].pricing", "0.11", "0.55"),
    ),
    _luna(
        "Benchmark Heaven",
        "model",
        "https://benchmarkheaven.com/api/models/gpt-6-luna",
        _row(_STANDARD, "OpenAI via OpenRouter"),
        _row(_GLOBAL, "Bedrock Global via OpenRouter"),
        upstream="OpenRouter",
    ),
    _luna(
        "Artificial Analysis",
        "providers",
        "https://artificialanalysis.ai/models/gpt-6-luna/providers",
        _row(_STANDARD, "OpenAI Standard"),
        _row(_FLEX, "OpenAI Flex", "0.05", "0.25"),
    ),
    _luna("Pareto Inference", "providers", "https://paretoinference.com/providers"),
    _luna("Hugging Face", "models", "https://router.huggingface.co/v1/models"),
)

# Paid text schedule through December 31, 2026. Storage is time based.
_FLASH = "gemini-3.8-flash"
FLASH = Quote(
    offer=Offer(_FLASH, "Google AI Studio", _FLASH, "default", "Standard"),
    short=Rates("0.75", "3.75", "0.075"),
    source_url="https://aistudio.google.com/docs/pricing#gemini-3.8-flash",
    retrieved_at="2026-12-27T20:45:04Z",
)
GEMINI = (
    Check(
        aggregator="OpenRouter",
        surface="global",
        model_version=_FLASH,
        source_url="https://openrouter.ai/api/v1/models/google/gemini-3.8-flash/endpoints",
        retrieved_at="2026-12-27T20:44:28Z",
        revision="134a03ce0177fde23959049e1229b721768facea5f2410aef2bcd64a19a978b5",
        location="data.endpoints",
        listings=(
            Listing(
                Target(
                    Offer(_FLASH, "Google AI Studio", _FLASH, "default", "Standard"),
                    "flat",
                ),
                Rates("0.00000075", "0.00000375", "0.000000075"),
                "tag=google-ai-studio / pricing",
                per_tokens=1,
            ),
        ),
    ),
    Check(
        aggregator="MartLLM",
        surface="model",
        model_version=_FLASH,
        source_url="https://api.martllm.com/v1/models/google/gemini-3.8-flash",
        retrieved_at="2026-12-27T20:44:28Z",
        revision="7cd583d3186fd740667760be49da23d617c699b8c72b2768273bbd404ac05ade",
        location="pricing",
        listings=(
            Listing(
                Target(FLASH.offer, "flat"),
                Rates("0.75", "3.75"),
                "list_input_usd and list_output_usd give no serving route",
                match="ambiguous",
            ),
            Listing(
                None,
                Rates("0.071565", "0.357825"),
                "input_usd and output_usd with price_basis=offers_now",
            ),
        ),
    ),
)
