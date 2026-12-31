"""Discover serverless and dedicated LoRA offerings directly from Fireworks."""

import json
import re
from typing import NamedTuple
from urllib.parse import urlencode

from . import _smi
from ._sources import (
    CollectionError,
    digest,
    outside_code,
    positive,
    read,
    report,
    section,
    table,
    table_model_id,
)

_IMPORT = "https://docs.fireworks.ai/models/uploading-custom-models"
_DEPLOYMENT = "https://docs.fireworks.ai/fine-tuning/deploying-loras"
_TRAINING = "https://docs.fireworks.ai/fine-tuning/models"
_BASES = "## Model IDs"
_API = "https://api.fireworks.ai/v1/accounts/fireworks/models"
_BASE_ID = re.compile(r"accounts/fireworks/models/[a-z0-9][a-z0-9._-]*")
_API_FLAGS = {"serverless": "supportsServerlessLora", "dedicated": "supportsLora"}
# Reviewed notes after the dedicated deployment statements. Both point to
# serverless support for selected bases. The second also explains billing.
_UPLOAD_NOTE = "6e505e2100b2d78e7238ba4599624b7603dbe456143c8df79d339e6fb83d70d4"
_DEPLOYMENT_NOTE = "3b6d5c02ccea8a9274dc0212e24f200b0fe37ebecf4acebe97e8a1340060dde0"
_RANKS = {
    "serverless": (
        r"If you trained an adapter elsewhere, import it as a (?:Hugging Face )?PEFT folder\. "
        r"(?:The|The folder needs `adapter_config\.json` and `adapter_model\.safetensors`, and the) "
        r"rank must be between (\d+) and (\d+)\."
    ),
    "dedicated": (
        r"[-+*] `r` - (?:The (?:number of LoRA ranks|LoRA rank)\. )?"
        r"Must be an integer between (\d+) and (\d+), inclusive"
        r"(?:\.(?: Multi-LoRA deployments load adapters up to rank (?P<default>\d+) by default,"
        r" and (?:a|the) deployment shape can set a different limit\."
        r" Serverless loads adapters up to rank (?P<serverless>\d+)\.)?)?"
    ),
}


class _Ranks(NamedTuple):
    lower: int
    upper: int
    line: int
    end_line: int
    default: int | None = None
    serverless: int | None = None


def _paragraphs(lines, *, quoted=False):
    """Keep each rule with its continuations and original line range."""
    start, end, item_indent, words = 0, 0, None, []
    for number, line in enumerate(lines, 1):
        if quoted:
            line = line.removeprefix(">")
        if not line.strip():
            continue
        bullet = re.match(r"^ {0,3}([-+*])[ \t]", line)
        indent = bullet.start(1) if bullet else None
        heading = re.match(r"^#{1,6}[ \t]", line)
        # Deeper bullets and indented paragraphs can qualify the current rule.
        sibling = indent is not None and indent <= (item_indent or 0)
        continued = item_indent is not None and line.startswith((" ", "\t"))
        if words and (sibling or heading or (number > end + 1 and not continued)):
            yield start, end, " ".join(words)
            words = []
        if not words:
            if heading or line.startswith(("    ", "\t")):
                continue
            start, item_indent = number, indent
        end = number
        words.extend(line.split())
    if words:
        yield start, end, " ".join(words)


def _rank_limits(text, deployment):
    """Require one complete, reviewed import rule outside examples."""
    bounds = []
    quoted = deployment == "serverless"
    for start, end, prose in _paragraphs(outside_code(text), quoted=quoted):
        if quoted:
            if "If you trained an adapter elsewhere," not in prose:
                continue
        elif not re.match(r"[-+*] `r`", prose):
            continue
        bounds.append((start, end, re.fullmatch(_RANKS[deployment], prose)))
    if len(bounds) != 1 or not bounds[0][2]:
        raise CollectionError("Missing or ambiguous import rank limits")
    ((line, end, match),) = bounds
    lower, upper = map(positive, match.group(1, 2))
    if lower > upper:
        raise CollectionError("Invalid import rank range")
    if match.groupdict().get("default") is None:
        return _Ranks(lower, upper, line, end)
    # The upload guide can also specify separate loading limits. The default
    # can vary with the deployment shape without changing the import range.
    default, serverless = map(positive, match.group("default", "serverless"))
    if not (lower <= default <= upper and lower <= serverless <= upper):
        raise CollectionError("Loading limits disagree with the import range")
    return _Ranks(lower, upper, line, end, default, serverless)


def _confirms(lines, subject, claim, *notes):
    """Require one complete statement, followed only by a reviewed note."""
    statement = subject + claim
    found = False
    for _, _, prose in _paragraphs(lines, quoted=True):
        # Keep the link label. A different destination cannot erase a qualifier.
        text = re.sub(
            r"(?<!!)\[([^\[\]]+)\]\((?:https://docs\.fireworks\.ai/|#)[^()\s]+\)",
            r"\1",
            prose,
        ).replace("**", "")
        # A second statement can contradict the first without repeating it.
        if subject not in text:
            continue
        if found or not text.startswith(statement):
            return False
        note = text[len(statement) :].strip()
        if note and digest(note) not in notes:
            return False
        found = True
    return found


def _serverless(guide, matrix):
    supported = section(guide, _smi.SUPPORTED)
    if not _confirms(
        supported.split("\n"),
        "You can load any compatible adapter",
        ", whether you trained it on Fireworks or elsewhere and imported it.",
    ):
        raise CollectionError("External adapter import is no longer confirmed")
    limits = _rank_limits(guide, "serverless")
    bases = table(
        supported,
        ["Base model", "Model ID", "Max LoRA rank", "Max adapters loaded at a time"],
        field=_smi.field,
    )
    ids, rows, seen = {}, [], set()
    for raw, row in bases.items():
        name = _smi.label(raw)
        if name in ids:
            raise CollectionError(f"Duplicate SMI guide name {name!r}")
        ids[name] = base = table_model_id(row["Model ID"], _BASE_ID, seen)
        rows.append(
            {
                "host": "Fireworks",
                "deployment": "serverless",
                "base_id": base,
                "base_name": name,
                "adapter_support": "external",
                "min_rank": limits.lower,
                "max_rank": min(limits.upper, positive(row["Max LoRA rank"])),
                "max_loaded_adapters": positive(row["Max adapters loaded at a time"]),
            }
        )
    targets, smi = _smi.read(guide, matrix, ids)
    for row in rows:
        row["targets"] = targets.get(row["base_id"], {})
    return rows, smi


def _dedicated(imports, deployment, training, serverless):
    """
    Find bases whose imported adapters can run on dedicated GPUs.

    Fireworks deploys the adapters it trains and the ones you import in the
    same way. Its guides name the bases only in a training table, so a base
    missing from that table may still accept adapters.
    """
    if not _confirms(
        section(imports, "## Importing trained models").split("\n"),
        "Uploaded LoRA adapters",
        " can be deployed to on-demand (dedicated) deployments.",
        digest("Some can also be served on serverless."),
        _UPLOAD_NOTE,
    ) or not _confirms(
        outside_code(deployment),
        "This page covers deploying trained LoRA models",
        ", whether created on the Fireworks platform or imported, "
        "to on-demand (dedicated) deployments.",
        digest("See the guide."),
        _DEPLOYMENT_NOTE,
    ):
        raise CollectionError("Dedicated serving of imports is no longer confirmed")
    limits = _rank_limits(imports, "dedicated")
    if limits.serverless is not None and any(
        row["max_rank"] > limits.serverless for row in serverless
    ):
        raise CollectionError("Serverless rank exceeds the upload guide's limit")
    bases = table(
        section(training, _BASES),
        ["Base model", "Model ID", "Dedicated Training"],
    )
    seen = set()
    for name, row in bases.items():
        base = table_model_id(row["Model ID"], _BASE_ID, seen)
        modes = set(row["Dedicated Training"].split(", "))
        if modes != {"—"} and not modes <= {"LoRA", "full-parameter"}:
            raise CollectionError("Unknown dedicated training mode")
        if "LoRA" in modes:
            offer = {
                "host": "Fireworks",
                "deployment": "dedicated",
                "base_id": base,
                "base_name": name,
                "adapter_support": "external",
                "min_rank": limits.lower,
                "max_rank": limits.upper,
                "max_loaded_adapters": None,
                "targets": None,
            }
            if limits.default is not None:
                offer["default_max_rank"] = limits.default
            yield offer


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
    result = _collect(api_key=api_key)
    del result["smi"]
    return result


def _collect(*, api_key=None):
    """Keep matrix locations until the refresh has paired them with captures."""
    _usable(api_key)
    serverless, smi = _serverless(read(_smi.GUIDE + ".md"), read(_smi.MATRIX + ".md"))
    rows = [
        *serverless,
        *_dedicated(
            read(_IMPORT + ".md"),
            read(_DEPLOYMENT + ".md"),
            read(_TRAINING + ".md"),
            serverless,
        ),
    ]
    sources = {
        "guide": _smi.GUIDE,
        "compatibility": _smi.MATRIX + "#" + smi["layout"]["anchor"],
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
        item = {"base_id": base, "deployment": deployment, "reason": reason}
        if targets:
            # A blocked route still has known facts to check on later runs.
            item.update(base_name=row["base_name"], targets=targets)
        review.append(item)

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
    return {**report(sources, offerings, review), "smi": smi}
