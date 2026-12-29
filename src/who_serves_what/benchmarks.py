"""Describe a caller's benchmarks and read sources under capture or replay."""

import json
import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from urllib.parse import urlsplit

from . import _sources
from ._benchmarks import Evaluation, Participant, Result
from ._text_tables import Parser, TextTable

__all__ = [
    "Candidate",
    "Catalog",
    "Metric",
    "Model",
    "Parser",
    "Participants",
    "Policy",
    "Table",
    "TextTable",
    "read",
    "read_text",
]

_CHANGES = frozenset(
    {
        "added",
        "corrected",
        "identity_changed",
        "removed",
        "new_edition",
        "retired_edition",
        "method_changed",
        "mass_withdrawal",
    }
)


@dataclass(frozen=True, kw_only=True)
class Policy:
    """Choose changes to hold before acceptance and events to announce once."""

    review: frozenset[str] = frozenset(
        {
            "identity_changed",
            "new_edition",
            "retired_edition",
            "method_changed",
            "mass_withdrawal",
        }
    )
    notify: frozenset[str] = _CHANGES | {"new_family", "failed", "stale"}

    def __post_init__(self):
        for name in ("review", "notify"):
            choices = frozenset(getattr(self, name))
            allowed = _CHANGES
            if name == "notify":
                allowed = allowed | {"new_family", "failed", "stale"}
            if choices - allowed:
                raise ValueError(f"Unknown {name} event")
            object.__setattr__(self, name, choices)


def _name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Specify a nonempty name")
    value.encode("utf-8")
    return value


def _address(url):
    parts = urlsplit(_name(url))
    if (
        parts.scheme not in ("https", "http")
        or not parts.hostname
        or parts.username is not None
        or any(c.isspace() for c in url)
    ):
        raise ValueError("Use an HTTP or HTTPS address without credentials")
    return url


def _aliases(aliases, names):
    for key, target in aliases.items():
        if _name(key) in names or target not in names:
            raise ValueError(
                "Each alias must identify one declared name without shadowing another"
            )


@dataclass(frozen=True, kw_only=True)
class Catalog:
    """A local set of tasks, benchmarks, and versions, in rankings.catalog order.

    Each collector returns an iterable of Tables. Each discovery feed returns
    an iterable of Candidates. Aliases map alternate names to canonical names.
    """

    tasks: Mapping[str, Mapping[str, tuple[str, ...] | list[str]]]
    collectors: Mapping = field(default_factory=dict)
    feeds: Mapping = field(default_factory=dict)
    parsers: Mapping[str, Parser] = field(default_factory=dict)
    task_aliases: Mapping[str, str] = field(default_factory=dict)
    benchmark_aliases: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        names = set()
        for task, benchmarks in self.tasks.items():
            _name(task)
            for benchmark, versions in benchmarks.items():
                names.add(_name(benchmark))
                if not isinstance(versions, (list, tuple)) or not versions:
                    raise ValueError("List the tracked versions of each benchmark")
                if len({_name(v) for v in versions}) != len(versions):
                    raise ValueError("List each version once")
        _aliases(self.task_aliases, self.tasks)
        _aliases(self.benchmark_aliases, names)
        for name, parser in self.parsers.items():
            if not re.fullmatch("[a-zA-Z0-9_-]+", name) or not isinstance(
                parser, Parser
            ):
                raise ValueError("Register a named benchmark parser")
        for group in (self.collectors, self.feeds):
            for name, collect in group.items():
                if not re.fullmatch("[a-zA-Z0-9_-]+", name) or not callable(collect):
                    raise ValueError(
                        "Give each collector or feed a simple name and callable"
                    )

    def task(self, name):
        return self.task_aliases.get(name, name)

    def benchmark(self, name):
        return self.benchmark_aliases.get(name, name)


@dataclass(frozen=True)
class Metric:
    """One result column. Only rounded values imply uncertain last digits."""

    unit: str
    higher_is_better: bool
    display_places: int | None = None
    rounded: bool = False

    def __post_init__(self):
        _name(self.unit)
        if type(self.higher_is_better) is not bool or type(self.rounded) is not bool:
            raise ValueError("Specify direction and rounding as booleans")
        if self.display_places is not None and (
            type(self.display_places) is not int or self.display_places < 0
        ):
            raise ValueError("Specify a nonnegative number of display places")


@dataclass(frozen=True, kw_only=True)
class Model:
    """Read a model from metadata. A report_id names the shared parent directory."""

    url: str
    name: str = "/name"
    revision: str = "/revision"
    report_id: str | None = None
    configuration: str | None = None

    def __post_init__(self):
        if self.report_id is not None and (
            not self.revision or self.name == self.revision
        ):
            raise ValueError("Specify separate name and revision pointers")


@dataclass(frozen=True, kw_only=True)
class Participants:
    """Name the columns identifying a report. Assign kinds and references by key."""

    key: str
    kind: str | Mapping[str, str]
    name: str | None = None
    version: str | None = None
    configuration: str | None = None
    references: tuple[str, ...] = ()

    def __post_init__(self):
        _name(self.key)
        for column in (self.name, self.version, self.configuration):
            if column is not None:
                _name(column)
        if isinstance(self.references, str):
            raise TypeError("List the reference report IDs")
        if self.version is not None and self.version in (self.name, self.key):
            raise ValueError("Use a separate version column")

    def columns(self):
        return {
            field: column
            for field, column in (
                ("report_id", self.key),
                ("name", self.name or self.key),
                ("version", self.version),
                ("configuration", self.configuration),
            )
            if column is not None
        }


@dataclass(frozen=True, kw_only=True)
class Table:
    """One comparable test. Each metric names a field in the source rows.

    Give the column holding the exact model version, or supply a Model when
    a file holds results for only one revision. For several files, supply
    their common source_url as the link for the entire comparison. Use
    participants to compare reports, and parser for a registered text reader.
    """

    url: str
    task: str
    benchmark: str
    version: str
    test: str
    credit: str
    settings: str
    metrics: Mapping[str, Metric]
    rows: str = "/rows"
    model: str | Model = "model_version"
    source_url: str | None = None
    participants: Participants | None = None
    source_snapshot: str | None = None
    parser: str | None = None
    means: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Candidate:
    """A feed's evidence link for a benchmark family or edition."""

    task: str
    benchmark: str
    url: str
    version: str | None = None

    def __post_init__(self):
        _name(self.task)
        _name(self.benchmark)
        if self.version is not None:
            _name(self.version)
        _address(self.url)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def _invalid_number(value):
    raise ValueError("Expected a finite JSON number")


class _Number(str):
    """Preserve the distinction between JSON numbers and identifiers."""


def _parse(text, *, typed=False):
    # Decimal places including trailing zeroes are part of the evidence.
    return json.loads(
        text,
        parse_float=_Number if typed else str,
        parse_int=_Number if typed else str,
        parse_constant=_invalid_number,
        object_pairs_hook=_unique,
    )


def _invoke(callback, expected, captures, /, **options):
    """Finish the entire callback inside capture. Never report its private arguments."""
    try:
        items = list(callback(**options))
    except Exception as error:  # noqa: BLE001 - isolate caller-defined exceptions by source
        # A caller's parser can raise its own exception with sensitive details.
        raise _sources.CollectionError(
            f"Collector raised {type(error).__name__}"
        ) from None
    if any("error" in c or c.get("invalid_json") for c in captures):
        raise _sources.CollectionError("A required page could not be read")
    if not all(isinstance(item, expected) for item in items):
        raise _sources.CollectionError(f"Expected {expected.__name__} entries")
    return items


def read_text(url, **options):
    """Capture the original UTF-8 text or replay it from a saved response."""
    return _sources.read(_address(url), **options)


def read(url, **options):
    """Read and capture a JSON page, preserving numbers as text. Replay uses the same call."""
    text = read_text(url, **options)
    try:
        return _parse(text)
    except (ValueError, RecursionError):
        # Keep the body for replay. A callback that catches the parse error
        # still cannot establish an absence from a partial set of pages.
        captures = _sources._CAPTURES.get()
        if captures:
            captures[-1]["invalid_json"] = True
        raise


def _field(name):
    return _name(name).replace("~", "~0").replace("/", "~1")


def _at(page, pointer):
    if not isinstance(pointer, str) or re.search("~(?![01])", pointer):
        raise ValueError("Invalid JSON pointer")
    if pointer:
        if not pointer.startswith("/"):
            raise ValueError("Give the path to a JSON array as a JSON pointer")
        for part in pointer[1:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(page, list):
                if not re.fullmatch("0|[1-9][0-9]*", part):
                    raise ValueError("Invalid JSON array index")
                page = page[int(part)]
            else:
                page = page[part]
    return page


def _text_document(text, pointer):
    if pointer is None:
        return text
    value = _at(_parse(text, typed=True), pointer)
    if type(value) is str:
        return value
    if isinstance(value, list) and all(type(line) is str for line in value):
        return "".join(value)
    raise ValueError("Expected a JSON string or an array of strings")


def _edition(table, catalog):
    """Require a tracked test and declare its scoring rules once."""
    task = catalog.task(table.task)
    suite = catalog.benchmark(table.benchmark)
    if table.version not in catalog.tasks.get(task, {}).get(suite, ()):
        raise _sources.CollectionError("The collector returned an untracked edition")
    view = "model"
    if table.participants is not None:
        if (
            table.model != "model_version"
            or set(table.participants.columns().values()) & table.metrics.keys()
        ):
            raise ValueError("Give distinct participant and measurement columns")
        view = "participant"
    elif isinstance(table.model, Model) and table.model.report_id is not None:
        view = "participant"
    elif table.source_snapshot is not None or (
        isinstance(table.model, Model) and table.model.configuration is not None
    ):
        raise ValueError("Specify the report identity")
    key = [view, task, suite, table.version, _name(table.test)]
    if (
        not table.metrics
        or (
            view == "model"
            and not isinstance(table.model, Model)
            and _name(table.model) in table.metrics
        )
        or not all(isinstance(metric, Metric) for metric in table.metrics.values())
    ):
        raise ValueError("Specify distinct model and measurement columns")
    method = {}
    if table.parser is not None:
        parser = catalog.parsers[table.parser]
        if table.participants is None:
            raise ValueError("Identify the participants in the text table")
        method["parser"] = {"name": table.parser, "version": parser.version}
    for name, inputs in table.means.items():
        if (
            _name(name) in table.metrics
            or not isinstance(inputs, (tuple, list))
            or len(inputs) < 2
            or len(set(inputs)) != len(inputs)
            or len(
                {
                    (table.metrics[i].unit, table.metrics[i].higher_is_better)
                    for i in inputs
                }
            )
            != 1
            or any(table.metrics[i].rounded for i in inputs)
        ):
            raise ValueError(
                "Average distinct, exact columns with the same unit and direction"
            )
        method.setdefault("means", {})[name] = list(inputs)
    return {
        **method,
        "key": key,
        "task": task,
        "benchmark": suite,
        "version": table.version,
        "test": table.test,
        "view": view,
        "source_url": _address(table.source_url or table.url).partition("?")[0],
        "credit": _name(table.credit),
        "settings": _name(table.settings),
        "metrics": {_name(k): asdict(v) for k, v in table.metrics.items()},
    }


def _rows(table, document):
    """Read each metric from the same row, preserving nulls and trailing zeros."""
    rows = _at(document, table.rows)
    if isinstance(rows, dict) and isinstance(table.model, Model):
        yield table.rows, rows
        return
    if not isinstance(rows, list) or not rows:
        raise _sources.CollectionError("Expected a nonempty result table")
    for index, row in enumerate(rows):
        yield f"{table.rows}/{index}", row


def _scores(table, model, row, participant=None):
    scores = {
        name: str(row[name]) if isinstance(row[name], _Number) else row[name]
        for name in table.metrics
    }
    for value in scores.values():
        if value is None:
            continue
        if not isinstance(value, str):
            raise TypeError("Expected a decimal number or null")
        # Validate decimal notation and ensure the ratio can be reconstructed.
        Result(model, value, participant=participant)
        Fraction(value)
    return scores


def _evaluations(edition, records):
    """Project the same participants and evidence onto each named metric."""
    metrics = edition["metrics"]
    means = edition.get("means", {})
    for name in sorted(metrics.keys() | means.keys()):
        inputs = means.get(name)
        metric = metrics[inputs[0] if inputs else name]
        results = []
        for record in records:
            value = record["value"]
            citations = {e["location"]["metric"]: e for e in record["evidence"]}
            if inputs:
                values = [value["scores"][i] for i in inputs]
                score = (
                    None if None in values else sum(map(Fraction, values)) / len(inputs)
                )
                evidence = {
                    "formula": "arithmetic_mean",
                    "inputs": [citations[i] for i in inputs],
                }
            else:
                score = value["scores"][name]
                if score is not None and not metric["rounded"]:
                    score = Fraction(score)
                evidence = citations[name]
            participant = None
            if "participant" in value:
                participant = Participant(
                    **value["participant"],
                    source_snapshot=record["evidence"][0]["source_snapshot"],
                )
            results.append(
                Result(
                    value["model_version"],
                    score,
                    participant=participant,
                    evidence=deepcopy(evidence),
                )
            )
        yield Evaluation(
            view=edition["view"],
            task=edition["task"],
            benchmark=edition["benchmark"],
            version=edition["version"],
            test=edition["test"],
            metric=name,
            settings=edition["settings"],
            credit=edition["credit"],
            source_url=edition["source_url"],
            source_date=edition["source_date"],
            results=tuple(results),
            unit=metric["unit"],
            higher_is_better=metric["higher_is_better"],
            display_places=None if inputs else metric["display_places"],
        )
