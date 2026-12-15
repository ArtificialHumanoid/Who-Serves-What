"""Discover serverless LoRA offerings directly from Fireworks."""

import json
import re
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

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


class CollectionError(Exception):
    """A source could not be read or interpreted reliably."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect)


def _read(url, *, api_key=None):
    request = Request(url, headers={"User-Agent": "Who-Serves-What"})
    if api_key:
        request.add_unredirected_header("Authorization", f"Bearer {api_key}")
    try:
        with _OPENER.open(request, timeout=20) as response:
            if response.status != 200:
                raise CollectionError("Expected a complete HTTP response")
            return response.read().decode("utf-8")
    except (OSError, HTTPException, ValueError):
        # A transport exception can contain headers or an opaque pagination token.
        raise CollectionError(f"Could not read {url.partition('?')[0]}") from None


def _section(text, title):
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == title]
    if len(starts) != 1:
        raise CollectionError(f"Expected one Fireworks section named {title}")
    start = starts[0] + 1
    end = next(
        (i for i in range(start, len(lines)) if lines[i].startswith("#")), len(lines)
    )
    return "\n".join(lines[start:end])


def _table(section, required):
    """Read a single Markdown table and index rows by its first column."""
    rows = []
    for line in section.splitlines():
        line = line.strip()
        if "|" not in line:
            continue
        if not line.startswith("|") or not line.endswith("|"):
            raise CollectionError(f"Incomplete {required[0]} table row")
        rows.append([cell.strip() for cell in line[1:-1].split("|")])
    if len(rows) < 3:
        raise CollectionError("Missing or empty Fireworks table")
    header, rule, *data = rows
    if (
        header[0] != required[0]
        or not set(required).issubset(header)
        or len(set(header)) != len(header)
        or not all(header)
        or len(rule) != len(header)
        or not all(re.fullmatch(r":?-+:?", x) for x in rule)
    ):
        raise CollectionError(f"Invalid column headings for {required[0]}")
    indexed = {}
    for row in data:
        if len(row) != len(header) or not all(row) or row[0] in indexed:
            raise CollectionError(f"Invalid or duplicate {required[0]} row")
        indexed[row[0]] = dict(zip(header[1:], row[1:]))
    return indexed


def _positive(text):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
        raise CollectionError("Expected a positive Fireworks limit")
    return int(text)


def _check_base(name):
    if not isinstance(name, str) or not _BASE_ID.fullmatch(name):
        raise CollectionError("Invalid Fireworks base model ID")


def _documented(guide, matrix):
    supported = _section(guide, "## Supported models and limits")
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
    lower, upper = map(_positive, bounds[0])
    if lower > upper:
        raise CollectionError("Invalid import rank range")
    bases = _table(
        supported,
        ["Base model", "Model ID", "Max LoRA rank", "Max adapters loaded at a time"],
    )
    targets = _table(_section(matrix, "### What loads on SMI"), ["LoRA target"])
    seen = set()
    for name, row in bases.items():
        base = row["Model ID"]
        if base.startswith("`") and base.endswith("`"):
            base = base[1:-1]
        _check_base(base)
        if base in seen:
            raise CollectionError("Duplicate Fireworks base model ID")
        seen.add(base)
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
            "max_rank": min(upper, _positive(row["Max LoRA rank"])),
            "max_loaded_adapters": _positive(row["Max adapters loaded at a time"]),
            "targets": restrictions,
        }


def _api_bases(key):
    """Read every public base. Add-ons can inherit their parent's LoRA flag."""
    flags = {}
    tokens = set()
    params = {"pageSize": 100}
    while True:
        try:
            page = json.loads(_read(_API + "?" + urlencode(params), api_key=key))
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
            _check_base(base)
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
    bases = list(_documented(_read(_GUIDE + ".md"), _read(_MATRIX + ".md")))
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
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "offerings": offerings,
        "review": review,
    }
