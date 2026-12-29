"""Bind a caller's table readings to distinct rows and complete cells of captured text."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from ._benchmarks import _DECIMAL
from ._sources import CollectionError, capturing, page_lines


@dataclass(frozen=True)
class Parser:
    """A trusted local function taking the unchanged capture and the requested Table."""

    version: str
    parse: Callable

    def __post_init__(self):
        if (
            not callable(self.parse)
            or not isinstance(self.version, str)
            or not self.version.strip()
        ):
            raise ValueError("Supply a version and a callable parser")

    def __call__(self, text, table):
        try:
            # A parser consumes a completed capture. All reads belong to the
            # collector so they are recorded and can be replayed offline.
            with capturing({}) as attempts:
                result = self.parse(text, table)
                # Materialize lazy mappings before the offline guard and
                # callback exception handling end.
                if isinstance(result, TextTable):
                    result = replace(
                        result,
                        rows={n: dict(row) for n, row in result.rows.items()},
                        units=dict(result.units),
                    )
        except Exception as error:  # noqa: BLE001 - protect private callback arguments
            raise CollectionError(f"Parser raised {type(error).__name__}") from None
        if attempts:
            raise CollectionError("A parser attempted a separate read")
        if not isinstance(result, TextTable):
            raise CollectionError("Expected a TextTable")
        return result


@dataclass(frozen=True, kw_only=True)
class TextTable:
    """One explicitly terminated, delimited block. Rows use one-based line numbers.

    The header and optional divider are whole lines. A pointer selects a JSON
    string or list of strings, with all coordinates relative to their joined text.
    """

    header: str | tuple[str, ...]
    delimiter: str
    end: str
    rows: Mapping[int, Mapping[str, str | None]]
    units: Mapping[str, str]
    pointer: str | None = None
    divider: str | None = None
    prefix: str = ""
    suffix: str = ""

    def __post_init__(self):
        if (
            len(self.delimiter) != 1
            or self.delimiter.isalnum()
            or self.delimiter in "+-.%"
        ):
            raise ValueError("Choose a single column separator")
        if any(c not in "[](){},;| " for c in self.prefix + self.suffix):
            raise ValueError("Use only structural punctuation around rows")
        if (self.divider is not None and any(c.isalnum() for c in self.divider)) or (
            self.delimiter in self.end and any(c.isalnum() for c in self.end)
        ):
            raise ValueError("Use a divider and terminator distinct from data rows")


def _columns(line, delimiter, prefix="", suffix=""):
    """Locate every cell by splitting the entire line, including ignored columns."""
    stripped = line.strip()
    if not stripped.startswith(prefix) or not stripped.endswith(suffix):
        raise CollectionError("Incomplete table row")
    start = len(line) - len(line.lstrip()) + len(prefix)
    content = stripped[len(prefix) : len(stripped) - len(suffix)]
    if content.startswith(delimiter) and content.endswith(delimiter):
        start += len(delimiter)
        content = content[1:-1]
    cells = []
    for cell in content.split(delimiter):
        raw = cell.strip()
        if not raw:
            raise CollectionError("Empty table cell")
        cells.append((raw, start + len(cell) - len(cell.lstrip())))
        start += len(cell) + 1
    return cells


def _headings(line, delimiter, declared):
    if declared is None:
        return [c for c, _ in _columns(line, delimiter)]
    if delimiter.join(declared) != line or not all(s.strip() for s in declared):
        raise CollectionError("Column headings differ from the source")
    return [s.strip() for s in declared]


def _value(raw, field, unit):
    """Require a whole literal, retaining the original token as the quotation."""
    if raw in ("null", "None") and (unit or field in ("version", "configuration")):
        return None
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"', "`"):
        raw = raw[1:-1]
    if unit:
        if raw.startswith("**") and raw.endswith("**"):
            raw = raw[2:-2]
        if unit == "%":
            raw = raw.removesuffix("%")
    return raw


class _Document:
    """Index a captured text once and re-read any cited line and character range."""

    def __init__(self, text):
        # Use the same physical lines as the other evidence readers. A
        # final line break completes its line without adding a blank row.
        self.lines = page_lines(text)
        if not self.lines[-1]:
            self.lines.pop()
        self.starts = []
        offset = 0
        for line in self.lines:
            self.starts.append(offset)
            offset += len(line)
            offset += 2 if text.startswith("\r\n", offset) else 1

    def _continues(self, last, spec, headings):
        """A blank line followed by another score row is an ambiguous boundary."""
        i = last + 1
        while i < len(self.lines) and not self.lines[i].strip():
            i += 1
        if i == len(self.lines) or spec.delimiter not in self.lines[i]:
            return False
        if i + 1 < len(self.lines) and self.lines[i + 1] == spec.divider:
            return False  # A separate table starts with its own header.
        try:
            cells = _columns(self.lines[i], spec.delimiter, spec.prefix, spec.suffix)
        except CollectionError:
            return False
        if len(cells) != len(headings):
            return False
        for heading, (raw, _) in zip(headings, cells, strict=True):
            if heading in spec.units:
                value = _value(raw, None, spec.units[heading])
                if value is None or re.fullmatch("-?" + _DECIMAL, value):
                    return True
        return False

    def rows(self, spec, table):
        declared = list(spec.header) if isinstance(spec.header, tuple) else None
        line = spec.delimiter.join(declared) if declared else spec.header
        if self.lines.count(line) != 1:
            raise CollectionError("Expected one unambiguous header and delimiter")
        if spec.units != {k: m.unit for k, m in table.metrics.items()}:
            raise CollectionError("Parsed units differ from the declared metrics")
        header = self.lines.index(line)
        headings = _headings(line, spec.delimiter, declared)
        required = set(table.participants.columns().values()) | table.metrics.keys()
        if len(set(headings)) != len(headings) or not required <= set(headings):
            raise CollectionError("Ambiguous or missing column")
        first = header + 1
        if spec.divider is not None:
            if self.lines[first] != spec.divider:
                raise CollectionError("Invalid table divider")
            first += 1
        last = self.lines.index(spec.end, first)
        if not spec.end.strip() and self._continues(last, spec, headings):
            raise CollectionError("Possible data row after a blank table terminator")
        if first == last or set(spec.rows) != set(range(first + 1, last + 1)):
            raise CollectionError("Expected a reading for every row")
        for i in range(first, last):
            row = spec.rows[i + 1]
            if set(row) != required:
                raise CollectionError("Expected a reading for every requested column")
            tokens = _columns(self.lines[i], spec.delimiter, spec.prefix, spec.suffix)
            cells = {}
            for column, (heading, (raw, offset)) in enumerate(
                zip(headings, tokens, strict=True), 1
            ):
                if heading not in required:
                    continue
                start = self.starts[i] + offset
                place = {
                    "line": i + 1,
                    "column": column,
                    "heading": heading,
                    "header_line": header + 1,
                    "start": start,
                    "end": start + len(raw),
                    "delimiter": spec.delimiter,
                    "prefix": spec.prefix,
                    "suffix": spec.suffix,
                }
                if declared is not None:
                    place["header_cells"] = declared
                if spec.pointer is not None:
                    place["pointer"] = spec.pointer
                if heading in spec.units:
                    place["unit"] = spec.units[heading]
                cells[heading] = row[heading], place, raw
            yield cells

    def verify(self, place, quote):
        """Verify the cited header, literal, and offsets independently of the claimed value."""
        i, j, h = place["line"] - 1, place["column"] - 1, place["header_line"] - 1
        if not 0 <= h < i or j < 0:
            raise CollectionError("Invalid text coordinates")
        headings = _headings(
            self.lines[h], place["delimiter"], place.get("header_cells")
        )
        row = _columns(
            self.lines[i], place["delimiter"], place["prefix"], place["suffix"]
        )
        raw, offset = row[j]
        start = self.starts[i] + offset
        if (
            len(row) != len(headings)
            or headings[j] != place["heading"]
            or raw != quote
            or (start, start + len(raw)) != (place["start"], place["end"])
        ):
            raise CollectionError("Unverified text citation")
        return _value(raw, place.get("field"), place.get("unit"))
