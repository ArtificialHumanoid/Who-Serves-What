"""Describe results and comparisons. Each evaluation is one set of comparable results."""

import re
from dataclasses import dataclass, field, fields
from fractions import Fraction
from math import isfinite

_DECIMAL = r"[0-9]+(?:\.[0-9]+)?"


def _native_fraction(value: Fraction) -> Fraction:
    """Use Python integers for arithmetic, hashing, and JSON output."""
    # Fraction(value) can retain fixed-width integers from the original ratio.
    return Fraction(int(value.numerator), int(value.denominator))


@dataclass(frozen=True, kw_only=True)
class Participant:
    """The system tested in one source's report, independent of its score."""

    source: str
    report_id: str
    source_snapshot: str
    kind: str
    name: str
    version: str | None = None
    configuration: str | None = None
    reference: bool = False

    def __post_init__(self):
        if self.kind not in ("model", "agent", "pipeline", "tool", "baseline"):
            raise ValueError("Unknown participant type")
        for value in (self.source, self.report_id, self.source_snapshot, self.name):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Specify the source, snapshot, report ID, and name")
        for value in (self.version, self.configuration):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError("Expected a version or configuration as text")
        if type(self.reference) is not bool:
            raise ValueError("Specify reference status as a boolean")
        if self.model_version and ("@" in self.name or "@" in self.version):
            raise ValueError("Ambiguous model name or revision")

    @property
    def model_version(self):
        if self.kind == "model" and self.version is not None:
            return f"{self.name}@{self.version}"
        return None

    @property
    def label(self):
        if self.kind == "model":
            return self.model_version or f"{self.name} (revision unspecified)"
        return self.name if self.version is None else f"{self.name} {self.version}"


@dataclass(frozen=True)
class Result:
    """Supply a point score or a decimal string rounded to its last place."""

    model_version: str | None
    score: int | Fraction | float | str | None
    agent: str | None = None
    base_ids: tuple[tuple[str, str], ...] = ()
    evidence: dict | None = field(default=None, hash=False, kw_only=True)
    participant: Participant | None = field(default=None, kw_only=True)

    def __post_init__(self):
        if self.participant is not None:
            if (
                not isinstance(self.participant, Participant)
                or self.model_version != self.participant.model_version
                or self.agent is not None
                or self.base_ids
            ):
                raise ValueError("A report can identify only its tested participant")
        elif not isinstance(self.model_version, str) or not self.model_version.strip():
            raise ValueError("Each result needs an exact model version")
        if self.agent is not None and (
            not isinstance(self.agent, str) or not self.agent.strip()
        ):
            raise ValueError("Each agent needs a name")
        if isinstance(self.score, Fraction):
            object.__setattr__(self, "score", _native_fraction(self.score))
        elif not (
            self.score is None
            or type(self.score) is int
            or (type(self.score) is float and isfinite(self.score))
            or (
                isinstance(self.score, str)
                and re.fullmatch("-?" + _DECIMAL, self.score)
            )
        ):
            raise ValueError("Use a finite number, a rounded decimal string, or None")


def _comparison_field(view):
    if view == "index":
        return "scope"
    if view in ("model", "agent", "participant"):
        return "task"
    raise ValueError("Choose the model, agent, participant, or index view")


def _comparison_name(view, task, scope, *, positional=None):
    field = _comparison_field(view)
    name, other = (scope, task) if field == "scope" else (task, scope)
    if positional is not None:
        if name is not None or other is not None:
            raise ValueError("Supply the task or scope only once")
        name = positional
    if other is not None:
        raise ValueError(f"Use only {field} in the {view} view")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Specify a nonempty {field} in the {view} view")
    return name


@dataclass(frozen=True, kw_only=True)
class Evaluation:
    """One set of comparable results for a work task or a composite index scope."""

    task: str | None = None
    scope: str | None = None
    benchmark: str
    version: str
    credit: str
    settings: str
    source_date: str
    source_url: str
    results: tuple[Result, ...]
    unit: str = "%"
    higher_is_better: bool = True
    view: str = "model"
    display_places: int | None = None
    test: str | None = None
    metric: str | None = None

    def __post_init__(self):
        _comparison_name(self.view, self.task, self.scope)
        for name in (self.test, self.metric):
            if name is not None and (not isinstance(name, str) or not name.strip()):
                raise ValueError("Use nonempty names for tests and metrics")
        if type(self.higher_is_better) is not bool:
            raise ValueError("Specify the score direction as True or False")
        if self.display_places is not None and (
            type(self.display_places) is not int or self.display_places < 0
        ):
            raise ValueError("Specify a nonnegative number of decimal places")
        reports = set()
        subjects = set()
        for row in self.results:
            if row.participant is None:
                subjects.add("agent" if row.agent else "model")
                continue
            key = (row.participant.source, row.participant.report_id)
            if self.view != "participant" or key in reports:
                raise ValueError("Use each report once in a participant comparison")
            reports.add(key)
            subjects.add("participant")
        if len(subjects) > 1:
            raise ValueError("Compare models and complete agents separately")
        if self.view != "index" and subjects and self.view not in subjects:
            raise ValueError(f"Expected {self.view} results")


_TERMINAL_CREDIT = "An attempt passes when all tests for the terminal task pass."
_PATCH_CREDIT = (
    "Mean patch grade. A failed blocking check or verified solution lookup earns "
    "zero. The remaining rubric awards 70 to 100 percent."
)


def _identity(comparison):
    """Identify what the results of one comparison measure, from its JSON form."""
    if "outcome" in comparison:
        names = ("task", "benchmark", "version", "request_category", "outcome")
    else:
        group = _comparison_field(comparison["view"])
        names = ("view", group, "benchmark", "version")
    return [comparison[name] for name in names]


def _evaluation(comparison):
    """
    Rebuild one comparison of scores for `rankings` from its JSON form.

    A source may state its scores on another scale than the unit that they are
    shown in. The comparison then has a `scale`, which each score is multiplied by.
    """
    names = [field.name for field in fields(Evaluation) if field.name in comparison]
    results = tuple(
        Result(
            row["model_version"],
            None
            if row["score"] is None
            else Fraction(row["score"]) * comparison.get("scale", 1),
            agent=row["agent"],
            base_ids=tuple(map(tuple, row.get("base_ids", ()))),
        )
        for row in comparison["results"]
    )
    return Evaluation(
        **{name: comparison[name] for name in names} | {"results": results}
    )
