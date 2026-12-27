"""Discover serverless and dedicated LoRA offerings directly from Fireworks."""

import json
import re
from urllib.parse import urlencode

from ._sources import (
    CollectionError,
    page_lines,
    positive,
    read,
    report,
    section,
    table,
    table_model_id,
)

_GUIDE = "https://docs.fireworks.ai/serverless/specialized-model-inference/overview"
_MATRIX = "https://docs.fireworks.ai/models/serving-compatibility"
_IMPORT = "https://docs.fireworks.ai/models/uploading-custom-models"
_DEPLOYMENT = "https://docs.fireworks.ai/fine-tuning/deploying-loras"
_TRAINING = "https://docs.fireworks.ai/fine-tuning/models"
_API = "https://api.fireworks.ai/v1/accounts/fireworks/models"
_BASE_ID = re.compile(r"accounts/fireworks/models/[a-z0-9][a-z0-9._-]*")
_TARGETS = {
    "✅": "supported",
    "❌": "blocked",
    "Ignored": "ignored",
    "—": "unspecified",
}
# Adapter comparisons use the exact target names in published offers.
_TARGET_NAMES = {
    "Routed experts (shared-outer)": "Routed experts, shared-outer layout",
    "Routed experts (per-expert)": "Routed experts, per-expert layout",
}
_API_FLAGS = {"serverless": "supportsServerlessLora", "dedicated": "supportsLora"}


def _rank_limits(text, pattern):
    bounds = re.findall(pattern, _with_line_feeds(text), re.MULTILINE)
    if len(bounds) != 1:
        raise CollectionError("Missing or ambiguous import rank limits")
    lower, upper = map(positive, bounds[0])
    if lower > upper:
        raise CollectionError("Invalid import rank range")
    return lower, upper


def _with_line_feeds(text):
    # A pattern anchors at a line feed only, while a page may end lines otherwise.
    return "\n".join(page_lines(text))


def _smi_targets(matrix):
    """Index targets by base name, including replays of the transposed table."""
    block = section(matrix, "### What loads on SMI")
    # The first cell names the row axis. The shared reader checks the whole table.
    parts = block.split("|", 2)
    heading = parts[1].strip() if len(parts) == 3 else None
    if heading not in ("Base model", "LoRA target"):
        raise CollectionError("Expected an SMI table by base model or LoRA target")
    targets = {}
    for row, cells in table(block, [heading]).items():
        if not cells:
            raise CollectionError("Missing target compatibility values")
        for column, value in cells.items():
            base, target = (row, column) if heading == "Base model" else (column, row)
            target = _TARGET_NAMES.get(target, target)
            restrictions = targets.setdefault(base, {})
            if target in restrictions:
                raise CollectionError("Duplicate LoRA target")
            if value not in _TARGETS:
                raise CollectionError("Unknown target compatibility value")
            restrictions[target] = _TARGETS[value]
    return targets


def _serverless(guide, matrix):
    supported = section(guide, "## Supported models and limits")
    if not re.search(
        r"^You can load any compatible adapter, whether you trained it on Fireworks or elsewhere",
        supported,
        re.MULTILINE,
    ):
        raise CollectionError("External adapter import is no longer confirmed")
    lower, upper = _rank_limits(
        guide,
        r"If you trained an adapter elsewhere,[^\n]*?rank must be between (\d+) and (\d+)\.",
    )
    bases = table(
        supported,
        ["Base model", "Model ID", "Max LoRA rank", "Max adapters loaded at a time"],
    )
    targets = _smi_targets(matrix)
    seen = set()
    for name, row in bases.items():
        base = table_model_id(row["Model ID"], _BASE_ID, seen)
        yield {
            "host": "Fireworks",
            "deployment": "serverless",
            "base_id": base,
            "base_name": name,
            "adapter_support": "external",
            "min_rank": lower,
            "max_rank": min(upper, positive(row["Max LoRA rank"])),
            "max_loaded_adapters": positive(row["Max adapters loaded at a time"]),
            "targets": targets.get(name, {}),
        }


def _dedicated(imports, deployment, training):
    """
    Find bases whose imported adapters can run on dedicated GPUs.

    Fireworks deploys the adapters it trains and the ones you import in the
    same way. Its guides name the bases only in a training table, so a base
    missing from that table may still accept adapters.
    """
    if not re.search(
        r"^> Uploaded LoRA adapters can be deployed to on-demand \(dedicated\) deployments\.",
        section(imports, "## Importing trained models"),
        re.MULTILINE,
    ) or not re.search(
        r"^> This page covers deploying trained LoRA models, whether created on the "
        r"Fireworks platform or imported, to \*\*on-demand \(dedicated\) deployments\*\*\.",
        _with_line_feeds(deployment),
        re.MULTILINE,
    ):
        raise CollectionError("Dedicated serving of imports is no longer confirmed")
    lower, upper = _rank_limits(
        imports,
        r"^\* `r` - [^\n]*? an integer between (\d+) and (\d+), inclusive\s*$",
    )
    bases = table(
        section(training, "## Model IDs"),
        ["Base model", "Model ID", "Dedicated Training"],
    )
    seen = set()
    for name, row in bases.items():
        base = table_model_id(row["Model ID"], _BASE_ID, seen)
        modes = set(row["Dedicated Training"].split(", "))
        if modes != {"—"} and not modes <= {"LoRA", "full-parameter"}:
            raise CollectionError("Unknown dedicated training mode")
        if "LoRA" in modes:
            yield {
                "host": "Fireworks",
                "deployment": "dedicated",
                "base_id": base,
                "base_name": name,
                "adapter_support": "external",
                "min_rank": lower,
                "max_rank": upper,
                "max_loaded_adapters": None,
                "targets": None,
            }


def _api_bases(key):
    """Read every public base. Add-ons can inherit their parent's LoRA flag."""
    flags = {}
    tokens = set()
    params = {"pageSize": 100}
    while True:
        try:
            page = json.loads(read(_API + "?" + urlencode(params), api_key=key))
        except (ValueError, RecursionError):
            # A number can be too long to convert and nesting too deep to follow.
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
            flags[base] = {}
            for deployment, field in _API_FLAGS.items():
                flag = model.get(field)
                if flag is not None and not isinstance(flag, bool):
                    raise CollectionError(f"Invalid {deployment} LoRA flag")
                flags[base][deployment] = flag
        token = page.get("nextPageToken", "")
        if token == "":
            break
        if (
            not isinstance(token, str)
            # Half of a character pair cannot be sent back in a request.
            or not token.isprintable()
            or token in tokens
            or len(tokens) >= 100
        ):
            raise CollectionError("Invalid or repeated Fireworks pagination token")
        tokens.add(token)
        params["pageToken"] = token
    for deployment in _API_FLAGS:
        if all(flag[deployment] is None for flag in flags.values()):
            raise CollectionError(
                f"No {deployment} LoRA flags in Fireworks List Models"
            )
    return flags


def _usable(api_key=None):
    """Reject a key that cannot be sent, before anything is read."""
    if api_key is not None and (
        not isinstance(api_key, str) or not re.fullmatch(r"[!-~]+", api_key)
    ):
        raise ValueError("Provide a nonempty API key without whitespace or omit it")


def collect(*, api_key=None):
    """
    Discover Fireworks bases that accept externally trained LoRA adapters.

    # Parameters
    - `api_key`: optionally require confirmation from Fireworks List Models.

    # Returns
    - A JSON-compatible dictionary of offerings, review items, sources, and
      the UTC check time. A base served both ways has one offering for each
      deployment type. No files are written.

    # Raises
    - `CollectionError` if a requested source fails or its format changes.
    """
    _usable(api_key)
    rows = [
        *_serverless(read(_GUIDE + ".md"), read(_MATRIX + ".md")),
        *_dedicated(
            read(_IMPORT + ".md"), read(_DEPLOYMENT + ".md"), read(_TRAINING + ".md")
        ),
    ]
    sources = {
        "guide": _GUIDE,
        "compatibility": _MATRIX + "#what-loads-on-smi",
        "dedicated_import": _IMPORT + "#importing-trained-models",
        "dedicated_deployment": _DEPLOYMENT,
        "dedicated_bases": _TRAINING + "#model-ids",
    }
    flags = {}
    if api_key is not None:
        flags = _api_bases(api_key)
        sources["model_api"] = "https://docs.fireworks.ai/api-reference/list-models"

    offerings, review = [], []
    for row in rows:
        base, deployment, targets = row["base_id"], row["deployment"], row["targets"]
        flag = flags.get(base, {}).get(deployment)
        if row["min_rank"] > row["max_rank"]:
            reason = "incompatible_rank"
        elif targets is not None and "supported" not in targets.values():
            reason = "targets_unconfirmed"
        elif api_key is not None and flag is not True:
            reason = "api_disagrees" if flag is False else "api_unconfirmed"
        else:
            offerings.append(row)
            continue
        review.append({"base_id": base, "deployment": deployment, "reason": reason})

    # A shared host alone doesn't establish the rules for importing adapters.
    documented = {row["base_id"] for row in rows if row["deployment"] == "serverless"}
    for base, flag in flags.items():
        if flag["serverless"] and base not in documented:
            review.append(
                {
                    "base_id": base,
                    "deployment": "serverless",
                    "reason": "import_unverified",
                }
            )
    return report(sources, offerings, review)
