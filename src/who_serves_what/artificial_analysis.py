"""Collect Artificial Analysis (AA) coding agent results through its documented API."""

import json
import re
from fractions import Fraction
from urllib.parse import urlencode

from ._benchmarks import _PATCH_CREDIT, _TERMINAL_CREDIT, _evaluation
from ._sources import CollectionError, read, utc_now

__all__ = ["collect", "evaluations"]

_API = "https://artificialanalysis.ai/api/v2/language/agents/coding"
_BOARD = "https://artificialanalysis.ai/agents/coding-agents"
_METHODOLOGY = "https://artificialanalysis.ai/methodology/coding-agents-benchmarking"
_TERMS = "https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf"
_INDEX = "AA Coding Agent Index"
_FORMULA = "Mean of the component scores on the same row."
# A score on the 0–100 scale. The bounds keep a malformed number from being parsed.
_DECIMAL = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,30})?")
_EDITION = re.compile(r"(?P<family>.*\S) v?(?P<version>[0-9]+(?:\.[0-9]+)*)")
_MAX_PAGES = 50
_HTTP_ERRORS = {
    400: "AA rejected the query parameters (HTTP 400)",
    401: "AA rejected the API key (HTTP 401)",
    403: "AA denied access (HTTP 403). Check the organization's plan for coding agents.",
    429: "AA rate limit reached (HTTP 429)",
    500: "AA server error (HTTP 500)",
}

# Maintainers assign each benchmark family to a task and state what earns credit.
# A new edition of a known family needs no entry here.
_FAMILIES = {
    "Terminal-Bench": ("terminal", _TERMINAL_CREDIT),
    "FrontierCode-AA": ("patches", _PATCH_CREDIT),
    "SWE-Atlas-QnA-AA": (
        "codebase-qa",
        "Pass every rubric criterion and leave tracked files intact.",
    ),
}


class _Number(str):
    """A JSON number kept as its source text."""


def _reject(constant):
    raise ValueError(constant)


def _unique(pairs):
    """A repeated field would silently overwrite the value that preceded it."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


def _field(mapping, name, kind, *, optional=False):
    """Read one field of the documented response and check its JSON type."""
    if not isinstance(mapping, dict) or name not in mapping:
        raise CollectionError(f"Missing {name} in the coding agent board")
    value = mapping[name]
    if value is None and optional:
        return None
    # A number token is a string subclass, so compare the exact type.
    if type(value) is not kind or (kind is str and not value.strip()):
        raise CollectionError(f"Unexpected {name} in the coding agent board")
    return value


def _count(mapping, name):
    value = _field(mapping, name, _Number)
    if not re.fullmatch(r"[1-9][0-9]{0,3}", value):
        raise CollectionError(f"Unexpected {name} in the coding agent board")
    return int(value)


def _score(mapping, name):
    """Keep a score on the 0–100 scale as the decimal text the source sent."""
    value = _field(mapping, name, _Number, optional=True)
    if value is None:
        return None
    if not _DECIMAL.fullmatch(value) or Fraction(value) > 100:
        raise CollectionError(f"Unexpected {name} in the coding agent board")
    return str(value)


def _half_unit(decimal):
    """Half of one unit in the last written place."""
    return Fraction(1, 2 * 10 ** len(decimal.partition(".")[2]))


def _pages(api_key):
    """Read every page. Return the tier, the index version, and the rows of each page."""
    pages = []
    tier = version = total = size = None
    while True:
        number = len(pages) + 1
        text = read(
            _API + "?" + urlencode({"page": number}),
            api_key=api_key,
            key_header="x-api-key",
            http_errors=_HTTP_ERRORS,
        )
        try:
            body = json.loads(
                text,
                parse_float=_Number,
                parse_int=_Number,
                parse_constant=_reject,
                object_pairs_hook=_unique,
            )
        except (ValueError, RecursionError):
            raise CollectionError("Invalid JSON from the coding agent board") from None
        paging = _field(body, "pagination", dict)
        found = (
            _field(body, "tier", str),
            _field(body, "coding_agent_index_version", str),
            _count(paging, "total_pages"),
            _count(paging, "page_size"),
        )
        if found[0] not in ("pro", "commercial"):
            raise CollectionError("Unexpected tier in the coding agent board")
        if pages and found != (tier, version, total, size):
            raise CollectionError("The coding agent board changed between pages")
        tier, version, total, size = found
        more = _field(paging, "has_more", bool)
        if (
            _count(paging, "page") != number
            or total > _MAX_PAGES
            or more != (number < total)
        ):
            raise CollectionError("Inconsistent pages in the coding agent board")
        rows = _field(body, "data", list)
        if not rows or len(rows) > size or (more and len(rows) != size):
            raise CollectionError("Unexpected page length in the coding agent board")
        pages.append(rows)
        if not more:
            return tier, version, pages


def _participant(row):
    """Name the model release and the complete agent configuration of one row."""
    agent = _field(_field(row, "agent", dict), "name", str)
    model = _field(row, "model", dict, optional=True)
    if model is None:
        # A router lists each model it can call in the leaderboard label.
        return _field(row, "model_label", str, optional=True), agent
    release = _field(model, "release_name", str)
    name = _field(model, "name", str)
    setup = name[len(release) :].strip() if name.startswith(release) else f"({name})"
    return release, f"{agent} {setup}" if setup else agent


def _details(row):
    return {
        "provider": _field(row, "provider", str, optional=True),
        "publicly_available": _field(row, "publicly_available", bool),
        "variant_of": _field(row, "variant_of", str, optional=True),
    }


def _comparison(view, group, benchmark, version, **fields):
    return {
        "view": view,
        "scope" if view == "index" else "task": group,
        "benchmark": benchmark,
        "version": version,
        "display_places": 2,
        "higher_is_better": True,
        "source_url": _BOARD,
        **fields,
        "results": [],
    }


def _consistent(index, scores):
    """Check a published index against the mean of its published components."""
    if not scores or None in scores:
        return False
    mean = sum(map(Fraction, scores)) / len(scores)
    rounding = _half_unit(index) + sum(map(_half_unit, scores)) / len(scores)
    # Allow for the last digit of a binary mean printed in decimal.
    return abs(Fraction(index) - mean) <= rounding + Fraction(1, 10**9)


def _usable(api_key):
    """Reject a key that cannot be sent, before anything is read."""
    if not isinstance(api_key, str) or not re.fullmatch(r"[!-~]+", api_key):
        raise ValueError("Provide a nonempty API key without whitespace")


def collect(*, api_key):
    """
    Collect the AA Coding Agent Index and its component scores for every row.

    Each call reads AA's documented `GET /api/v2/language/agents/coding`
    endpoint with your key and writes no files. The endpoint needs a Pro or
    Commercial subscription. AA's Data Platform Terms govern what you may do
    with the result. Credit Artificial Analysis wherever you show it.

    # Parameters
    - `api_key`: your AA API key.

    # Returns
    - A JSON-compatible report. `comparisons` holds the index and one
      comparison per component edition. Each score keeps the decimal text
      AA sent, with the page it came from, counted from 1, and the JSON
      pointer on that page. `review` lists what a maintainer has to settle
      before relying on the result.

    # Raises
    - `CollectionError` if the API is unavailable or its format changes.
    """
    _usable(api_key)
    tier, version, pages = _pages(api_key)
    checked_at = utc_now()
    edition = f"{_INDEX} {version}"
    dated = {"source_date": checked_at[:10]}
    index = _comparison(
        "index", "coding", _INDEX, version, unit="points", basis="derived", **dated
    )
    components, unassigned, index_components = {}, {}, {}
    review, seen, labels = [], set(), {}
    stated, unidentified = [], []
    for page, rows in enumerate(pages, 1):
        for position, row in enumerate(rows):
            uid = _field(row, "id", str)
            if uid in seen:
                raise CollectionError("Duplicate row in the coding agent board")
            seen.add(uid)
            model, agent = _participant(row)
            participant = {
                "id": uid,
                "model_version": model,
                "agent": agent,
                "details": _details(row),
            }
            where = f"/data/{position}"
            inputs, families, by_slug = [], set(), {}
            for item, evaluation in enumerate(_field(row, "evaluations", list)):
                name = _field(evaluation, "name", str)
                match = _EDITION.fullmatch(name)
                family, number = match.groups() if match else (name, None)
                slug = _field(evaluation, "slug", str)
                if family in families or slug in by_slug:
                    raise CollectionError("Duplicate benchmark on one board row")
                families.add(family)
                by_slug[slug] = name
                score = _score(evaluation, "score")
                harness = _field(evaluation, "agent_version", str, optional=True)
                pointer = f"{where}/evaluations/{item}/score"
                inputs.append({"benchmark": name, "score": score, "pointer": pointer})
                # Even a row omitted from the rankings must describe the same index.
                if model is None:
                    continue
                if family not in _FAMILIES:
                    unassigned[name] = slug
                    continue
                task, credit = _FAMILIES[family]
                comparison = components.setdefault(
                    name,
                    _comparison(
                        "agent",
                        task,
                        family,
                        number or edition,
                        unit="%",
                        credit=credit,
                        settings=(
                            f"{edition}, three attempts per task with each "
                            "agent's tools."
                        ),
                        basis="measured",
                        **dated,
                    ),
                )
                comparison["results"].append(
                    {
                        **participant,
                        "score": score,
                        "details": {
                            **participant["details"],
                            "agent_version": harness,
                            "slug": slug,
                        },
                        "evidence": {"page": page, "pointer": pointer},
                    }
                )
            # A missing evaluation and an explicit null are different. Even
            # an incomplete agent must name the benchmarks still outstanding.
            scores = [given["score"] for given in inputs]
            completed = sum(score is not None for score in scores)
            if (
                _count(row, "index_components") != len(inputs)
                or _field(row, "evaluations_completed", _Number) != str(completed)
                or (version == "2.1" and len(inputs) < 3)
            ):
                raise CollectionError("Incomplete components in the coding agent board")
            # The same index must compare the same editions on every page.
            # Match names to identifiers even when the scores are still pending.
            if index_components and by_slug != index_components:
                raise CollectionError(
                    "Inconsistent components in the coding agent board"
                )
            index_components = by_slug
            score = _score(row, "coding_agent_index")
            if model is None:
                unidentified.extend([score, *scores])
                review.append({"reason": "unidentified_model", "row": uid})
                continue
            labels.setdefault((model, agent), []).append(uid)
            stated.extend([score, *scores])
            index["results"].append(
                {
                    **participant,
                    "score": score,
                    "inputs": sorted(inputs, key=lambda given: given["benchmark"]),
                    "evidence": {
                        "page": page,
                        "pointer": f"{where}/coding_agent_index",
                    },
                }
            )
            if score is not None and not _consistent(score, scores):
                # The components are part of what a maintainer accepts.
                review.append(
                    {
                        "reason": "derived_mismatch",
                        "row": uid,
                        "index": score,
                        "components": {
                            given["benchmark"]: given["score"] for given in inputs
                        },
                    }
                )
    # A board with only unidentified models goes to review. Otherwise,
    # the rows eligible for ranking must establish the scale on their own.
    measured = (Fraction(s) for s in (stated or unidentified) if s is not None)
    highest = max(measured, default=None)
    if highest is None:
        raise CollectionError("The coding agent board contains no measurements")
    if highest <= 1:
        # The endpoint's description mentions a 0–1 scale. Its schema uses 0–100.
        raise CollectionError("The coding agent board is not on the 0–100 scale")
    review.extend(
        {"reason": "unassigned_benchmark", "benchmark": name, "slug": slug}
        for name, slug in sorted(unassigned.items())
    )
    review.extend(
        {
            "reason": "ambiguous_labels",
            "model_version": model,
            "agent": agent,
            "rows": sorted(rows),
        }
        for (model, agent), rows in sorted(labels.items())
        if len(rows) > 1
    )
    weighted = ", ".join(sorted(index_components.values()))
    index["credit"] = f"Equal weight for {weighted}."
    index["settings"] = f"{edition}, complete agents with their own tools."
    index["formula"] = _FORMULA
    return {
        "checked_at": checked_at,
        "sources": {
            "api": _API,
            "board": _BOARD,
            "methodology": _METHODOLOGY,
            "terms": _TERMS,
        },
        "tier": tier,
        "index_version": version,
        "comparisons": [index, *(components[name] for name in sorted(components))],
        "review": review,
    }


def evaluations(report):
    """Convert a collected report to comparisons for `rankings`."""
    return tuple(_evaluation(comparison) for comparison in report["comparisons"])
