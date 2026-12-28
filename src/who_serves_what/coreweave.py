"""Discover serverless LoRA offerings directly from CoreWeave."""

import re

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

_GUIDE = "https://docs.coreweave.com/products/inference/serverless/lora"
_SUPPORTED = "## Supported base models"
_UPLOAD_SECTIONS = ("## LoRA requirements", "### Pin an artifact version")
_BASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")


def _requirement(text, pattern, name):
    matches = re.findall(pattern, text)
    if len(matches) != 1:
        raise CollectionError(f"Missing or ambiguous CoreWeave {name}")
    return matches[0]


def _upload_requirements(guide):
    """Extract the rules for an uploaded artifact separately from per-base limits."""
    requirements, pin = _UPLOAD_SECTIONS
    rules = section(guide, requirements)
    file_format, artifact_type = _requirement(
        rules,
        r"Saved in ([\w-]+) format as a `([\w-]+)` type artifact",
        "artifact format",
    )
    region = _requirement(
        rules, r"Stored in the `([\w-]+)` storage region", "storage region"
    )
    field = _requirement(rules, r"in the `([\w.]+)` metadata field", "base model field")
    version = section(guide, pin)
    if "don't omit the version" not in version:
        raise CollectionError("Explicit artifact version is no longer confirmed")
    return {
        "format": file_format,
        "artifact_type": artifact_type,
        "storage_region": region,
        "base_model_field": field,
        "explicit_version": True,
    }


def collect():
    """
    Discover CoreWeave bases that accept externally trained LoRA adapters.

    # Returns
    - A JSON-compatible report of serverless offerings, upload requirements,
      sources, and the UTC check time. Unpublished limits are left unknown.

    # Raises
    - `CollectionError` if the guide is unavailable, ambiguous, or incomplete.
    """
    guide = read(_GUIDE + ".md")
    supported = section(guide, _SUPPORTED)
    tabs = page_lines(section(guide, "## Add a LoRA"))
    # CoreWeave also describes training on its platform, with different ranks.
    if "> [tab] Upload a LoRA you trained elsewhere" not in tabs or not re.search(
        r"(?:^|\. )(?:It's|This is) a limit for adapters you train elsewhere and upload\b",
        supported,
        re.MULTILINE,
    ):
        raise CollectionError("CoreWeave external adapter import is unconfirmed")
    requirements = _upload_requirements(guide)
    bases = table(supported, ["Model ID (for API usage)", "Maximum LoRA Rank"])
    offerings = []
    seen = set()
    for model, row in bases.items():
        base = table_model_id(model, _BASE_ID, seen)
        offerings.append(
            {
                "host": "CoreWeave",
                "deployment": "serverless",
                "base_id": base,
                "base_name": base.split("/")[1],
                "adapter_support": "external",
                "min_rank": None,
                "max_rank": positive(row["Maximum LoRA Rank"]),
                "max_loaded_adapters": None,
                "targets": None,
                "upload_requirements": requirements.copy(),
            }
        )
    return report({"guide": _GUIDE}, offerings, [])
