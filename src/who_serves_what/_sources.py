"""Read provider sources and validate the shared parts of a discovery report."""

import hashlib
import re
from collections import defaultdict, namedtuple
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, Request, build_opener


class CollectionError(Exception):
    """A source could not be read or interpreted reliably."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = build_opener(_NoRedirect)
_CAPTURES = ContextVar("captures", default=None)
_SAVED = ContextVar("saved", default=None)
# A fenced code block opens with three or more backticks or tildes, also in a
# quotation or a list item. Text between backticks on one line opens none.
_FENCE = re.compile(r"(?:[>\s]|([-*+]|\d{1,9}[.)])\s)*(`{3,}(?=[^`]*$)|~{3,})(.*)")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def _instant(text):
    # Python 3.10 does not read the Z that later versions accept.
    moment = datetime.fromisoformat(re.sub(r"[Zz]\Z", "+00:00", text))
    if moment.tzinfo is None:
        raise ValueError("Give the time with a UTC offset")
    try:
        return moment.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("Give a time between the years 1 and 9999 in UTC") from None


def digest(text):
    """Hash the UTF-8 bytes of a response body."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def page_lines(text):
    """
    Split a page into the lines that an editor numbers.

    A line ends at a line feed, a carriage return, or the pair, as in Markdown.
    `str.splitlines` also breaks at a form feed and at several separators,
    which would let two table rows share one numbered line.
    """
    return re.split(r"\r\n|\r|\n", text)


def outside_code(text):
    """
    Split a page into its lines, each line of a fenced code block left empty.

    In a sample, a comment can look like a heading and a pipe like a table.
    """
    lines, fence = [], None
    for line in page_lines(text):
        mark = _FENCE.match(line)
        lines.append("" if fence or mark else line)
        if fence is None:
            fence = mark and mark[2]
        elif mark and mark[2].startswith(fence) and not (mark[1] or mark[3].strip()):
            # The line that closes a block starts no list item and holds no text.
            fence = None
    return lines


def _replayable(capture):
    """Tell whether a saved capture names its address and holds text or an error."""
    if not isinstance(capture, dict):
        return False
    body = capture.get("error" if "error" in capture else "text")
    return isinstance(capture.get("url"), str) and isinstance(body, str)


def saved_responses(captures):
    """Consume each capture once. A reading cannot serve as its own confirmation."""
    saved = defaultdict(list)
    for capture in captures:
        if not _replayable(capture):
            raise ValueError(
                "Each saved response needs a url and either text or an error"
            )
        saved[capture["url"]].append(capture)
    return {address: iter(responses) for address, responses in saved.items()}


class _Captures(list):
    """The responses read in one block, and every table row parsed from them."""

    def __init__(self):
        super().__init__()
        self.rows = {}
        self.saved_parsers = {}


@contextmanager
def capturing(saved=None):
    """
    Record every response read in this block.

    # Parameters
    - `saved`: the result of `saved_responses`. It replaces the network. Each
      address serves its saved responses in order. A missing response or a
      capture with an `error` fails that read.

    # Returns
    - The list that receives one capture per read, with the address, the
      retrieval time, the SHA-256 of the body, its size, and its text. A read
      that fails leaves the address, the time, and the `error` instead, so a
      replay fails at the same read. Its `rows` maps each table row that
      `table` read to its cells by heading, which tells a row that a collector
      rejected from one it missed.
    """
    captures = _Captures()
    recording, replaying = _CAPTURES.set(captures), _SAVED.set(saved)
    try:
        yield captures
    finally:
        _SAVED.reset(replaying)
        _CAPTURES.reset(recording)


def _replay(address, saved):
    """Return the next saved text for an address, or the reason it cannot be read."""
    if address not in saved or (capture := next(saved[address], None)) is None:
        return None, f"No saved response for {address}", utc_now()
    retrieved_at = capture.get("retrieved_at") or utc_now()
    current = _CAPTURES.get()
    if "parsers" in capture and current is not None:
        current.saved_parsers[address] = capture["parsers"]
    if "error" in capture:
        return None, capture["error"], retrieved_at
    text = capture["text"]
    if capture.get("sha256", digest(text)) != digest(text):
        return None, f"The saved response for {address} fails its hash", retrieved_at
    return text, None, retrieved_at


def _fetch(url, address, api_key, key_header):
    """Return the text at a URL, or the reason it cannot be read."""
    request = Request(url, headers={"User-Agent": "Who-Serves-What"})
    if api_key:
        bearer = key_header == "Authorization"
        request.add_unredirected_header(
            key_header, f"Bearer {api_key}" if bearer else api_key
        )
    try:
        with _OPENER.open(request, timeout=20) as response:
            if response.status != 200:
                return None, "Expected a complete HTTP response"
            return response.read().decode("utf-8"), None
    except (OSError, HTTPException, ValueError):
        # A transport exception can contain headers or an opaque pagination token.
        return None, f"Could not read {address}"


def read(url, *, api_key=None, key_header="Authorization"):
    """Read one address as text. A key travels only to the requested host."""
    address = url.partition("?")[0]
    saved = _SAVED.get()
    if saved is None:
        text, error = _fetch(url, address, api_key, key_header)
        retrieved_at = utc_now()
    else:
        text, error, retrieved_at = _replay(address, saved)
    captures = _CAPTURES.get()
    if captures is not None:
        capture = {"url": address, "retrieved_at": retrieved_at}
        if error is None:
            capture.update(
                sha256=digest(text), bytes=len(text.encode("utf-8")), text=text
            )
        else:
            capture["error"] = error
        captures.append(capture)
    if error is not None:
        raise CollectionError(error)
    return text


def section(text, title):
    """
    Return the lines below a heading, with every sub-heading and its lines.

    A table that a sub-heading splits then counts as two, so `table` fails
    instead of returning the part above the sub-heading. Code samples are
    left empty.
    """
    return "\n".join(section_lines(text, title)[1])


def section_lines(text, title):
    """Keep the number of the first line below the heading for quotations."""
    lines = outside_code(text)
    starts = [i for i, line in enumerate(lines) if line.strip() == title]
    if len(starts) != 1:
        raise CollectionError(f"Expected one section named {title}")
    start = starts[0] + 1
    level = title.index(" ")
    ends = re.compile(rf"#{{1,{level}}}(?!#)")
    end = next(
        (i for i in range(start, len(lines)) if ends.match(lines[i])), len(lines)
    )
    return start + 1, lines[start:end]


Grid = namedtuple("Grid", "start lines header rows")


def grid(lines, label, start=1):
    """Keep original lines and their first line number alongside a rectangular grid."""
    raw = lines
    lines = [line.strip() for line in raw]
    if not all(line.startswith("|") and line.endswith("|") for line in lines):
        raise CollectionError(f"Incomplete {label} table row")
    rows = [[cell.strip() for cell in line[1:-1].split("|")] for line in lines]
    if len(rows) < 3:
        raise CollectionError(f"Missing or empty {label} table")
    header, rule, *data = rows
    if len(rule) != len(header) or not all(re.fullmatch(r":?-+:?", x) for x in rule):
        raise CollectionError(f"Invalid column headings for {label}")
    if any(len(row) != len(header) or not all(row) for row in data):
        raise CollectionError(f"Invalid or duplicate {label} row")
    return Grid(start, raw, header, data)


def table(section, required, *, field=None):
    """Read a single Markdown table and index rows by its first column."""
    blocks = [block for block in re.split(r"\n[ \t]*\n", section) if "|" in block]
    if len(blocks) != 1:
        raise CollectionError(f"Expected one {required[0]} table")
    block = grid(page_lines(blocks[0].strip()), required[0])
    header = block.header
    if field:
        names = {field(name): name for name in required}
        header = [names.get(field(h), field(h)) for h in header]
    if (
        header[0] != required[0]
        or not set(required).issubset(header)
        or len(set(header)) != len(header)
        or not all(header)
    ):
        raise CollectionError(f"Invalid column headings for {required[0]}")
    indexed = {}
    captures = _CAPTURES.get()
    for line, row in zip(block.lines[2:], block.rows):
        if row[0] in indexed:
            raise CollectionError(f"Invalid or duplicate {required[0]} row")
        indexed[row[0]] = dict(zip(header[1:], row[1:]))
        if captures is not None:
            captures.rows[line.strip()] = dict(zip(header, row))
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
        "checked_at": utc_now(),
        "sources": sources,
        "offerings": offerings,
        "review": review,
    }
