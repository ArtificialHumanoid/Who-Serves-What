"""Read provider sources and validate the shared parts of a discovery report."""

import re
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, Request, build_opener


class CollectionError(Exception):
    """A source could not be read or interpreted reliably."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect)


def read(url, *, api_key=None):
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


def section(text, title):
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.strip() == title]
    if len(starts) != 1:
        raise CollectionError(f"Expected one section named {title}")
    start = starts[0] + 1
    end = next(
        (i for i in range(start, len(lines)) if lines[i].startswith("#")), len(lines)
    )
    return "\n".join(lines[start:end])


def table(section, required):
    """Read a single Markdown table and index rows by its first column."""
    blocks = [block for block in re.split(r"\n[ \t]*\n", section) if "|" in block]
    if len(blocks) != 1:
        raise CollectionError(f"Expected one {required[0]} table")
    rows = []
    for line in blocks[0].strip().splitlines():
        line = line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            raise CollectionError(f"Incomplete {required[0]} table row")
        rows.append([cell.strip() for cell in line[1:-1].split("|")])
    if len(rows) < 3:
        raise CollectionError("Missing or empty table")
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


def positive(text):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
        raise CollectionError("Expected a positive limit")
    return int(text)


def table_model_id(text, pattern, seen):
    """Validate a model ID after removing optional Markdown code delimiters."""
    if text.startswith("`") and text.endswith("`"):
        text = text[1:-1]
    if not pattern.fullmatch(text) or text in seen:
        raise CollectionError("Invalid or duplicate base model ID")
    seen.add(text)
    return text


def report(sources, offerings, review):
    """Return a JSON-compatible report after all requested sources have been read."""
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "sources": sources,
        "offerings": offerings,
        "review": review,
    }
