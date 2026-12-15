"""Discover serverless LoRA offerings directly from Fireworks."""

import json
import re
from urllib.parse import urlencode

from ._sources import (
    CollectionError,
    positive,
    read,
    report,
    section,
    table,
    table_model_id,
)

_GUIDE = "https://docs.fireworks.ai/serverless/specialized-model-inference/overview"
_MATRIX = "https://docs.fireworks.ai/models/serving-compatibility"
_API = "https://api.fireworks.ai/v1/accounts/fireworks/models"
_BASE_ID = re.compile(r"accounts/fireworks/models/[a-z0-9][a-z0-9._-]*")
_TARGETS = {
    "✅": "supported",
    "❌": "blocked",
    "Ignored": "ignored",
    "—": "unspecified",
}


def _documented(guide, matrix):
    supported = section(guide, "## Supported models and limits")
    if not re.search(
        r"^You can load any compatible adapter, whether you trained it on Fireworks or elsewhere",
        supported,
        re.MULTILINE,
    ):
        raise CollectionError("External adapter import is no longer confirmed")
    bounds = re.findall(
        r"If you trained an adapter elsewhere,[^\n]*?rank must be between (\d+) and (\d+)\.",
        guide,
    )
    if len(bounds) != 1:
        raise CollectionError("Missing or ambiguous import rank limits")
    lower, upper = map(positive, bounds[0])
    if lower > upper:
        raise CollectionError("Invalid import rank range")
    bases = table(
        supported,
        ["Base model", "Model ID", "Max LoRA rank", "Max adapters loaded at a time"],
    )
    targets = table(section(matrix, "### What loads on SMI"), ["LoRA target"])
    seen = set()
    for name, row in bases.items():
        base = table_model_id(row["Model ID"], _BASE_ID, seen)
        restrictions = {}
        for target, cells in targets.items():
            if name in cells:
                if cells[name] not in _TARGETS:
                    raise CollectionError("Unknown target compatibility value")
                restrictions[target] = _TARGETS[cells[name]]
        yield {
            "host": "Fireworks",
            "deployment": "serverless",
            "base_id": base,
            "base_name": name,
            "adapter_support": "external",
            "min_rank": lower,
            "max_rank": min(upper, positive(row["Max LoRA rank"])),
            "max_loaded_adapters": positive(row["Max adapters loaded at a time"]),
            "targets": restrictions,
        }


def _api_bases(key):
    """Read every public base. Add-ons can inherit their parent's LoRA flag."""
    flags = {}
    tokens = set()
    params = {"pageSize": 100}
    while True:
        try:
            page = json.loads(read(_API + "?" + urlencode(params), api_key=key))
        except json.JSONDecodeError:
            raise CollectionError("Invalid JSON from Fireworks List Models") from None
        models = page.get("models") if isinstance(page, dict) else None
        if not isinstance(models, list) or not models:
            raise CollectionError("Missing or empty Fireworks model page")
        for model in models:
            if not isinstance(model, dict):
                raise CollectionError("Invalid Fireworks model")
            if model.get("kind") != "HF_BASE_MODEL" or model.get("public") is not True:
                continue
            base = model.get("name")
            if not isinstance(base, str) or not _BASE_ID.fullmatch(base):
                raise CollectionError("Invalid Fireworks base model ID")
            if base in flags:
                raise CollectionError("Duplicate model in Fireworks List Models")
            flag = model.get("supportsServerlessLora")
            if flag is not None and not isinstance(flag, bool):
                raise CollectionError("Invalid serverless LoRA flag")
            flags[base] = flag
        token = page.get("nextPageToken", "")
        if token == "":
            break
        if not isinstance(token, str) or token in tokens or len(tokens) >= 100:
            raise CollectionError("Invalid or repeated Fireworks pagination token")
        tokens.add(token)
        params["pageToken"] = token
    if not any(flag is not None for flag in flags.values()):
        raise CollectionError("No serverless LoRA flags in Fireworks List Models")
    return flags


def collect(*, api_key=None):
    """
    Discover Fireworks bases that accept externally trained LoRA adapters.

    # Parameters
    - `api_key`: optionally require confirmation from Fireworks List Models.

    # Returns
    - A JSON-compatible dictionary of offerings, review items, sources, and
      the UTC check time. No files are written.

    # Raises
    - `CollectionError` if a requested source fails or its format changes.
    """
    if api_key is not None and (
        not isinstance(api_key, str) or not re.fullmatch(r"[!-~]+", api_key)
    ):
        raise ValueError("Provide a nonempty API key without whitespace or omit it")
    bases = list(_documented(read(_GUIDE + ".md"), read(_MATRIX + ".md")))
    sources = {"guide": _GUIDE, "compatibility": _MATRIX + "#what-loads-on-smi"}
    flags = None
    if api_key is not None:
        flags = _api_bases(api_key)
        sources["model_api"] = "https://docs.fireworks.ai/api-reference/list-models"

    offerings, review = [], []
    for row in bases:
        base = row["base_id"]
        flag = flags.pop(base, None) if flags is not None else None
        if row["min_rank"] > row["max_rank"]:
            reason = "incompatible_rank"
        elif "supported" not in row["targets"].values():
            reason = "targets_unconfirmed"
        elif flags is not None and flag is not True:
            reason = "api_disagrees" if flag is False else "api_unconfirmed"
        else:
            offerings.append(row)
            continue
        review.append({"base_id": base, "reason": reason})

    # A shared host alone doesn't establish the rules for importing adapters.
    for base, flag in (flags or {}).items():
        if flag:
            review.append({"base_id": base, "reason": "import_unverified"})
    return report(sources, offerings, review)
