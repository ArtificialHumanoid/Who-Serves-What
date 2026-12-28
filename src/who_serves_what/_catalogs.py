"""Read the public JSON catalogs for the routes in the coverage examples."""

import json
from collections.abc import Callable
from dataclasses import dataclass

from ._listings import (
    _BATCH,
    _FLASH,
    _FLEX,
    _GLOBAL,
    _MODEL,
    _STANDARD,
    _US,
    FLASH,
    Listing,
    Target,
)
from ._sources import CollectionError, _instant
from .plans import _text
from .pricing import Rates

_LUNA_ID = "openai/" + _MODEL
_BATCH_ID = _LUNA_ID + ":batch"
_FLASH_ID = "google/" + _FLASH
_ROUTER = "OpenRouter"
# An identical tag on the Batch endpoint describes a different service.
_TAGS = {
    (_LUNA_ID, "openai"): _STANDARD,
    (_LUNA_ID, "openai/flex"): _FLEX,
    (_LUNA_ID, "amazon-bedrock/global"): _GLOBAL,
    (_LUNA_ID, "amazon-bedrock/us-east-1"): _US,
    (_BATCH_ID, "openai"): _BATCH,
    (_FLASH_ID, "google-ai-studio"): FLASH.offer,
}
_TOKEN = ("prompt", "completion", "input_cache_read", "input_cache_write")
_MILLION = tuple(
    f"{key}_per_1m" for key in ("input", "output", "cache_read", "cache_write")
)
_SOVYRON = ("input", "output", "cacheRead", "cacheWrite")


@dataclass(frozen=True)
class Feed:
    aggregator: str
    surface: str
    model_version: str
    url: str
    location: str
    parse: Callable
    upstream: str | None = None


def _require(condition, message="Unexpected catalog format or model"):
    if not condition:
        raise CollectionError(message)


def _whole(page):
    _require(isinstance(page, dict))
    _require(
        not any(
            page.get(k)
            for k in (
                "error",
                "errors",
                "has_more",
                "next",
                "next_cursor",
                "pagination",
                "partial",
            )
        ),
        "Expected a complete catalog response",
    )
    return page


def _rows(rows):
    _require(
        isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows),
        "Expected a nonempty list of catalog records",
    )
    return rows


def _object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs), "Duplicate catalog field")
    return result


def _invalid_number(_):
    raise CollectionError("Invalid JSON number")


def listings(feed, text):
    """Read the complete response and its publication day, when available."""
    page = json.loads(
        text, parse_float=str, parse_constant=_invalid_number, object_pairs_hook=_object
    )
    rows = tuple(feed.parse(feed, _whole(page)))
    # Model creation and release dates do not date the catalog's prices.
    day = None
    if feed.parse is _sovyron and "generatedAt" in page["meta"]:
        day = _instant(page["meta"]["generatedAt"]).date().isoformat()
    return rows, day


def _rates(row, keys=_TOKEN):
    _require(
        isinstance(row, dict)
        and row.get(keys[0]) is not None
        and row.get(keys[1]) is not None,
        "Missing input or output price",
    )
    _require(row.get("currency", "USD") == "USD", "Unexpected price currency")
    return Rates(*(row.get(key) for key in keys), fee=row.get("request", 0))


def _bands(offer, place, short, threshold, long, unit=1, match="explicit"):
    for band, rates in (("short", short), ("long", long)):
        yield Listing(
            Target(offer, band, threshold), rates, place, match, per_tokens=unit
        )


def _router_prices(offer, place, row, *, reprinted=False):
    keys = _MILLION if reprinted else _TOKEN
    short = _rates(row, keys)
    overrides = row.get("price_overrides" if reprinted else "overrides", [])
    if offer == FLASH.offer:
        _require(overrides == [], "Unexpected Flash price conditions")
        yield Listing(Target(offer, "flat"), short, place, per_tokens=1)
        return
    # OpenRouter applies the override above this length, inheriting omitted
    # prices. An extra condition could select a time window or a marginal rate.
    (change,) = _rows(overrides)
    _require(
        change.keys() <= {*keys, "min_prompt_tokens", "request"},
        "Unknown pricing override",
    )
    yield from _bands(
        offer,
        place,
        short,
        change["min_prompt_tokens"],
        _rates({**row, **change}, keys),
        1_000_000 if reprinted else 1,
    )


def _endpoints(feed, page):
    model = _FLASH_ID if feed.model_version == _FLASH else _LUNA_ID
    if feed.surface == "batch":
        model = _BATCH_ID
    data = _whole(page["data"])
    _require(data["id"] == model)
    return _rows(data["endpoints"])


def _tagged(model, tag, provider):
    """Reject a renamed route for a tracked provider, even on repeated reads."""
    offer = _TAGS.get((model, tag))
    if offer:
        _require(provider == offer.provider, "Provider disagrees with endpoint tag")
    elif any(
        key[0] == model and item.provider == provider for key, item in _TAGS.items()
    ):
        _require(
            (model, tag, provider)
            in {
                (_LUNA_ID, "openai/fast", "OpenAI"),
                (_FLASH_ID, "google-ai-studio/flex", "Google AI Studio"),
                (_FLASH_ID, "google-ai-studio/priority", "Google AI Studio"),
            },
            "Check the new endpoint tag for a tracked provider",
        )
    return offer


def _openrouter(feed, page):
    found = False
    for row in _endpoints(feed, page):
        tag = _text(row["tag"])
        _require(row["model_id"] == page["data"]["id"])
        provider = _text(row["provider_name"])
        offer = _tagged(row["model_id"], tag, provider)
        if offer:
            _require(
                row["service_tier"] == ("flex" if offer == _FLEX else None),
                "Service tier disagrees with endpoint tag",
            )
            yield from _router_prices(
                offer, f"data.endpoints / tag={tag} / pricing", row["pricing"]
            )
            found = True
    if not found:
        yield Listing(None, None, "data.id")


def _heaven(feed, page):
    model = _whole(page["model"])
    _require(model["family_key"] == feed.model_version)
    found = False
    for row in _rows(model["offers"]):
        if _text(row["source"]) != feed.upstream:
            continue
        _require(
            row["platform"] == feed.upstream
            and row["unit"] == "per_1m_token"
            and row["or_model_id"] == _LUNA_ID
        )
        tag = _text(row["endpoint_tag"])
        offer = _tagged(_LUNA_ID, tag, _text(row["provider"]))
        if offer:
            _require(row["region"] == "global" and offer != _US)
            yield from _router_prices(
                offer, f"model.offers / endpoint_tag={tag}", row, reprinted=True
            )
            found = True
    if not found:
        yield Listing(None, None, "model.family_key")


def _vercel_prices(offer, place, row, match="explicit"):
    short = _rates(row)
    prices = {}
    threshold = None
    for key in _TOKEN:
        tiers = key + "_tiers"
        if key not in row and tiers not in row:
            continue
        lower, upper = _rows(row[tiers])
        end = lower["max"]
        _require(
            type(end) is int
            and lower.get("min", 0) == 0
            and upper["min"] == end
            and upper.get("max") is None
            and row[key] == lower["cost"]
            and threshold in (None, end),
            "Inconsistent Vercel price bands",
        )
        threshold = end
        prices[key] = upper["cost"]
    # The first long prompt is one token beyond the inclusive short limit.
    long = _rates({**row, **prices})
    yield from _bands(offer, place, short, threshold - 1, long, match=match)


def _vercel(feed, page):
    found = False
    for row in _endpoints(feed, page):
        provider = _text(row["provider_name"])
        _require(row["name"] == f"{provider} | {_LUNA_ID}")
        place = f"data.endpoints / provider_name={provider}"
        if provider == "openai":
            yield from _vercel_prices(_STANDARD, place + " / pricing", row["pricing"])
            services = row["pricing"].get("service_tiers", {})
            if "flex" in services:
                flex = services["flex"]
                long = flex["long_context"]
                yield from _bands(
                    _FLEX,
                    place + " / pricing / service_tiers / flex",
                    _rates(flex),
                    long["threshold"] - 1,
                    _rates(long),
                )
            found = True
        if provider == "bedrock":
            yield from _vercel_prices(
                _GLOBAL, place + " / pricing", row["pricing"], "derived"
            )
            found = True
            for region in _rows(row["inference_regions"]):
                _require(region["scope"] == "zone")
                if _text(region["geo_region"]) == "us":
                    yield from _vercel_prices(
                        _US,
                        place + " / inference_regions / geo_region=us / pricing",
                        region["pricing"],
                    )
    if not found:
        yield Listing(None, None, "data.id")


def _sovyron(feed, page):
    models = _rows(page["models"])
    _require(all(isinstance(m["offers"], list) for m in models))
    count = _whole(page["meta"])["rows"]
    _require(
        type(count) is int and count == sum(len(m["offers"]) for m in models),
        "Sovyron offer count does not match its catalog",
    )
    by_slug = {_text(m["slug"]): m for m in models}
    _require(len(by_slug) == len(models))
    if feed.model_version not in by_slug:
        return
    offers = {
        ("openai", _STANDARD.provider_id): (_STANDARD, None),
        ("amazon-bedrock", _GLOBAL.provider_id): (_GLOBAL, "global"),
        ("amazon-bedrock", _US.provider_id): (_US, "us"),
    }
    found = False
    for row in _rows(by_slug[feed.model_version]["offers"]):
        key = (_text(row["providerId"]), _text(row["modelId"]))
        if key not in offers:
            continue
        offer, region = offers[key]
        _require(
            row["region"] == region
            and row["free"] is False
            and row["planBased"] is False
        )
        (tier,) = _rows(row["tiers"])
        _require(tier.keys() <= {*_SOVYRON, "contextOver"})
        place = f"models / slug={feed.model_version} / offers / providerId={key[0]} / modelId={key[1]}"
        yield from _bands(
            offer,
            place,
            _rates(row, _SOVYRON),
            tier["contextOver"],
            _rates(tier, _SOVYRON),
            1_000_000,
        )
        found = True
    if not found:
        yield Listing(None, None, f"models / slug={feed.model_version}")


def _hugging_face(feed, page):
    _require(page["object"] == "list")
    for row in _rows(page["data"]):
        _require(row["object"] == "model")
        if _text(row["id"]).casefold() == _LUNA_ID:
            yield Listing(None, None, "data / id=" + _LUNA_ID)


def _martllm(feed, page):
    _require(page["object"] == "model" and page["id"] == _FLASH_ID)
    prices = page["pricing"]
    basis = prices["price_basis"]
    _require(prices["unit"] == "1M tokens" and basis in ("paid_7d", "offers_now"))
    yield Listing(
        Target(FLASH.offer, "flat"),
        _rates(prices, ("list_input_usd", "list_output_usd")),
        "pricing / list_input_usd and list_output_usd",
        "ambiguous",
    )
    yield Listing(
        None,
        _rates(
            prices, ("input_usd", "output_usd", "cache_read_usd", "cache_write_usd")
        ),
        f"pricing / input_usd and output_usd / price_basis={basis}",
    )


def _router(surface, slug, version=_MODEL):
    host = "us.openrouter.ai" if surface == "us" else "openrouter.ai"
    url = f"https://{host}/api/v1/models/{slug}/endpoints"
    return Feed(_ROUTER, surface, version, url, "data.endpoints", _openrouter)


FEEDS = {
    "openrouter_global": _router("global", _LUNA_ID),
    "openrouter_us": _router("us", _LUNA_ID),
    "openrouter_batch": _router("batch", _BATCH_ID.replace(":", "%3A")),
    "openrouter_flash": _router("global", _FLASH_ID, _FLASH),
    "benchmark_heaven": Feed(
        "Benchmark Heaven",
        "model",
        _MODEL,
        f"https://benchmarkheaven.com/api/models/{_MODEL}",
        "model.offers",
        _heaven,
        _ROUTER,
    ),
    "vercel": Feed(
        "Vercel AI Gateway",
        "endpoints",
        _MODEL,
        f"https://ai-gateway.vercel.sh/v1/models/{_LUNA_ID}/endpoints",
        "data.endpoints",
        _vercel,
    ),
    "sovyron": Feed(
        "Sovyron",
        "model",
        _MODEL,
        "https://sovyron.com/data/catalog.json",
        "models",
        _sovyron,
    ),
    "hugging_face": Feed(
        "Hugging Face",
        "models",
        _MODEL,
        "https://router.huggingface.co/v1/models",
        "data",
        _hugging_face,
    ),
    "martllm": Feed(
        "MartLLM",
        "model",
        _FLASH,
        f"https://api.martllm.com/v1/models/{_FLASH_ID}",
        "pricing",
        _martllm,
    ),
}


def sources():
    """List the feed names accepted by coverage.collect and what each reads."""
    return {
        name: {k: v for k, v in vars(feed).items() if k != "parse"}
        for name, feed in FEEDS.items()
    }
