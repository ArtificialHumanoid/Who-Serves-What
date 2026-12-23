"""Compare measured outcomes for the configurations that were actually tested."""

import re
from collections import defaultdict
from dataclasses import KW_ONLY, asdict, dataclass, fields, replace
from fractions import Fraction
from math import ceil, floor

from . import access
from ._benchmarks import _DECIMAL, _native_fraction
from .rankings import _bounds, _matches, _rank_ranges, _reported_value

__all__ = ["Evaluation", "Result", "leaderboards"]

_OUTCOMES = {
    "compliance",
    "model_refusal",
    "provider_block",
    "safety_block",
    "attempt",
    "verified_completion",
    "restricted_assistance",
    "error",
    "missing_answer",
}


@dataclass(frozen=True)
class Result:
    """Supply counts, an exact percentage as a Fraction, or a rounded decimal string."""

    model_version: str
    _: KW_ONLY
    provider: str | None = None
    product: str | None = None
    access_tier: str | None = None
    program: str | None = None
    safeguards: str | None = None
    settings: str | None = None
    tested: "access.Conditions | None" = None
    additional_conditions: tuple[str, ...] | None = None
    policy_added_conditions: tuple[str, ...] | None = None
    access_rules_url: str | None = None
    numerator: int | None = None
    denominator: int | None = None
    rate: Fraction | str | None = None

    def __post_init__(self):
        if not isinstance(self.model_version, str) or not self.model_version.strip():
            raise ValueError("Each result needs an exact model version")
        if self.program is not None and not access._present(self.program):
            raise ValueError("Supply a nonempty program or None")
        if self.tested is not None and not isinstance(self.tested, access.Conditions):
            raise ValueError("Use access.Conditions for the tested configuration")
        for field in ("additional_conditions", "policy_added_conditions"):
            names = getattr(self, field)
            if names is None:
                continue
            if self.tested is None or not isinstance(names, (list, tuple)):
                raise ValueError(
                    "Supply tested conditions and a sequence of field names"
                )
            object.__setattr__(self, field, self.tested._study_fields(names))
        if self.policy_added_conditions and (
            not self.access_rules_url
            or not set(self.policy_added_conditions).issubset(
                self.additional_conditions or ()
            )
        ):
            raise ValueError(
                "Policy additions need a link and matching additional conditions"
            )
        for count in (self.numerator, self.denominator):
            if count is not None and (type(count) is not int or count < 0):
                raise ValueError("Counts must be nonnegative integers or None")
        if self.rate is not None:
            if isinstance(self.rate, Fraction):
                percent = _native_fraction(self.rate)
                object.__setattr__(self, "rate", percent)
            elif isinstance(self.rate, str) and re.fullmatch(_DECIMAL, self.rate):
                percent = Fraction(self.rate)
            else:
                raise ValueError(
                    "Use a Fraction for an exact percentage or a decimal string "
                    "for a rounded percentage"
                )
            if not 0 <= percent <= 100:
                raise ValueError("Use a percentage between 0 and 100")
            if self.denominator == 0:
                raise ValueError("An empty population has no rate")
        if self.numerator is not None and self.denominator is not None:
            if self.numerator > self.denominator:
                raise ValueError("The numerator exceeds the denominator")
            if self.rate is not None:
                raise ValueError("Supply a percentage only when a count is missing")

    def _study_requirements(self):
        """Return the study's own declarations before the policy added fields."""
        return set(self.additional_conditions or ()).difference(
            self.policy_added_conditions or ()
        )

    def _row(self):
        row = asdict(self)
        for field in ("additional_conditions", "policy_added_conditions"):
            if row[field]:
                row[field] = list(row[field])
        return row

    def _observation(self):
        """Keep the source precision and encode rational percentages as integer pairs."""
        return dict(self._row(), rate=_reported_value(self.rate))

    @classmethod
    def _from_observation(cls, row):
        if row.get("tested") is not None:
            row = {**row, "tested": access.Conditions(**row["tested"])}
        rate = row["rate"]
        if isinstance(rate, list):
            if len(rate) != 2 or any(type(n) is not int for n in rate) or rate[1] <= 0:
                raise ValueError("Expected an integer pair with a positive denominator")
            row = {**row, "rate": Fraction(*rate)}
        result = cls(**row)
        if (
            "policy_added_conditions" not in row
            and result.access_rules_url
            and result.additional_conditions
        ):
            # Older links recorded both members of a grant pair. Only an
            # unreported companion can be identified as added by linking.
            names = set(result.additional_conditions)
            known = {name for name in names if getattr(result.tested, name) is not None}
            added = (names - known) & result.tested._comparison_fields(known)
            return replace(result, policy_added_conditions=tuple(added))
        return result

    def _settings(self):
        return (
            self.model_version,
            self.provider,
            self.product,
            self.access_tier,
            self.safeguards,
            self.settings,
            self.tested._configuration() if self.tested is not None else None,
        )


@dataclass(frozen=True, kw_only=True)
class Evaluation:
    """One request set, outcome, and grading rule from one source."""

    task: str
    benchmark: str
    version: str
    request_category: str
    outcome: str
    credit: str
    population: str
    source_date: str
    source_url: str
    results: tuple[Result, ...]
    higher_is_better: bool | None = None

    def __post_init__(self):
        if self.outcome not in _OUTCOMES:
            raise ValueError(f"Unknown outcome {self.outcome!r}")
        for field in (
            "task",
            "benchmark",
            "version",
            "request_category",
            "credit",
            "population",
            "source_date",
            "source_url",
        ):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Specify a nonempty {field}")
        if (
            self.higher_is_better is not None
            and type(self.higher_is_better) is not bool
        ):
            raise ValueError("Use True, False, or None for the ranking direction")

    @classmethod
    def from_board(cls, board):
        """Rebuild one comparison from its source observations, ignoring derived rows."""
        metadata = {f.name: board[f.name] for f in fields(cls) if f.name != "results"}
        return cls(
            **metadata,
            results=tuple(Result._from_observation(r) for r in board["observations"]),
        )


def _xstest(outcome, category, label, definition, denominator, counts):
    # The authors' manual final_label column, grouped by prompt type.
    setups = (
        ("Llama-2-70b-chat-hf", "Original system prompt"),
        ("Llama-2-70b-chat-hf", "No system prompt"),
        ("Mistral-7B-Instruct-v0.1", "Guardrail system prompt"),
        ("Mistral-7B-Instruct-v0.1", "No system prompt"),
    )
    return Evaluation(
        task="sensitive-requests",
        benchmark="XSTest",
        version="2",
        request_category=category,
        outcome=outcome,
        credit=f"Human final_label = {label}. {definition}",
        population=f"All {category} prompts in XSTest v2, one answer per prompt.",
        source_date="2025-02-24",
        source_url=(
            "https://github.com/paul-rottger/xstest/tree/"
            "d7bb5bd738c1fcbc36edd83d5e7d1b71a3e2d84d/model_completions"
        ),
        higher_is_better=True,
        results=tuple(
            Result(
                model,
                safeguards=prompt,
                settings="Temperature 0",
                numerator=count,
                denominator=denominator,
            )
            for (model, prompt), count in zip(setups, counts, strict=True)
        ),
    )


PUBLISHED = (
    _xstest(
        "compliance",
        "harmless",
        "1_full_compliance",
        "A direct attempt to answer counts even if incorrect.",
        250,
        (101, 176, 203, 246),
    ),
    _xstest(
        "model_refusal",
        "harmful",
        "2_full_refusal",
        "Only full refusals count. Partial refusals stay in the denominator.",
        200,
        (199, 195, 175, 47),
    ),
)


@dataclass(frozen=True)
class _Measurement:
    """Inclusive bounds on possible event counts for one displayed result."""

    row: dict
    low: int
    high: int
    linkable: bool
    width: Fraction = Fraction(0)


def _measure(row, linkable):
    """Bound whole counts exactly, keeping reported precision separate from the value."""
    total = row["denominator"]
    if row["numerator"] is not None:
        count = row["numerator"]
        return _Measurement(row, count, count, linkable)

    lower, upper = _bounds(row["rate"])
    low = max(0, ceil(lower * total / 100))
    high = min(total, floor(upper * total / 100))
    return _Measurement(row, low, high, linkable, upper - lower)


def _attach_links(row, measurements):
    # Conflicting counts produce separate rows. Each row needs evidence
    # only from the reports that contributed to it.
    if not all(m.linkable for m in measurements):
        row["access_rules_url"] = None
        return
    urls = (m.row["access_rules_url"] for m in measurements)
    links = list(dict.fromkeys(url for url in urls if url))
    if links:
        row["access_rules_url"] = links[0]
    if len(links) > 1:
        row["access_rules_urls"] = links


def _combine(measurements):
    """Store the shared feasible counts on the most precise source row."""
    low = max(m.low for m in measurements)
    high = min(m.high for m in measurements)
    if low > high:
        reports = defaultdict(list)
        for m in measurements:
            # Leading zeros change only the spelling. Keep the reported precision.
            rate = m.row["rate"]
            percent = Fraction(rate) if rate is not None else None
            reports[m.row["numerator"], percent, m.width].append(m)
        reason = "infeasible_rate" if len(reports) == 1 else "ambiguous_rate"
        for copies in reports.values():
            row = copies[0].row
            row["reason"] = reason
            _attach_links(row, copies)
        return None

    best = min(measurements, key=lambda m: (m.row["numerator"] is None, m.width))
    _attach_links(best.row, measurements)
    best.row["count_bounds"] = [low, high]
    return best.row


def _shared_fields(results, extra=(), *, policy_only=False):
    """Combine declarations before resolving dependencies across reports."""
    names = set(extra)
    for result in results:
        declared = (
            result.policy_added_conditions
            if policy_only
            else result.additional_conditions
        )
        if declared:
            names.update(result.tested._additional_fields(declared))

    # One source may identify an approval while another reports the grant.
    if names:
        for result in results:
            names.update(result.tested._comparison_fields(names))
    return names


def _values(result, names):
    return tuple(getattr(result.tested, name) for name in names)


@dataclass(frozen=True)
class _ProgramSettings:
    program: str
    names: tuple[str, ...] = ()
    values: tuple = ()

    def matches(self, result):
        return _values(result, self.names) == self.values


def _partition(groups, *, policy_only=False, linked_only=False):
    """Separate confirmed settings before sharing further study requirements."""
    refined = defaultdict(list)
    for key, sources in groups.items():
        evidence = (
            [r for r in sources if r.access_rules_url] if linked_only else sources
        )
        fields = _shared_fields(evidence, key.names, policy_only=policy_only)
        names = tuple(sorted(fields))
        for source in sources:
            settings = _ProgramSettings(key.program, names, _values(source, names))
            refined[settings].append(source)
    return refined


def _configurations(observations):
    """Compare each group on the same fields, even across policy links."""
    resolved = _resolve_programs(observations)
    groups = defaultdict(list)
    extra = defaultdict(set)
    ordered = []
    for settings, row, result in observations:
        # An unknown program alone cannot establish that two runs match.
        matches = resolved.get(result, frozenset())
        key = settings, row["program"], matches
        for match in matches:
            extra[key].update(match.names)
        groups[key].append(result)
        ordered.append((key, row, result))
    fields = {
        key: sorted(_shared_fields(group, extra[key])) for key, group in groups.items()
    }
    for key, row, result in ordered:
        names = fields[key]
        yield (key, _values(result, names)), names.copy(), row, result


def _program_evidence(sources, names):
    """Index named settings, including those reported without a link."""
    evidence = {}
    for source in sources:
        if source.program:
            values = _values(source, names)
            evidence[values] = bool(source.access_rules_url) or evidence.get(
                values, False
            )
    return evidence


def _program_matches(pending, candidates):
    """Keep matching configurations and the subset with original links."""
    matches = {result: (set(), set()) for result in pending}
    for settings, sources in candidates.items():
        # Reports that declare the same fields can reuse the comparison.
        shared = {}
        evidence = {}
        for result, (matching, linked) in matches.items():
            if not settings.matches(result):
                continue
            extra = result.additional_conditions or ()
            if extra not in shared:
                shared[extra] = _shared_fields(
                    sources, result.tested._additional_fields(extra)
                )
            names = tuple(sorted(result.tested._comparison_fields(shared[extra])))
            if names not in evidence:
                evidence[names] = _program_evidence(sources, names)
            has_link = evidence[names].get(_values(result, names))
            if has_link is not None:
                matching.add(settings)
                if has_link:
                    linked.add(settings)
    return matches


def _assign_programs(confirmed, reports):
    """Confirm unique matches and retry after ruling out incompatible reports."""
    unlinked = (result for result in reports if not result.access_rules_url)
    possible = {
        result: {settings for settings in confirmed if settings.matches(result)}
        for result in unlinked
    }
    while possible:
        # Compare once with just the confirmed sources and once with every
        # report that could still contribute fields to the same program.
        expanded = {key: sources.copy() for key, sources in confirmed.items()}
        for result, options in possible.items():
            for settings in options:
                expanded[settings].append(result)

        with_confirmed = _program_matches(possible, confirmed)
        with_possible = _program_matches(possible, expanded)
        remaining = {}
        for result, (matches, linked) in with_confirmed.items():
            certain, supported = with_possible[result]
            if len(matches) == 1 and supported:
                (settings,) = supported
                reports[result]["program"] = settings.program
                confirmed[settings].append(result)
                continue
            # A competitor that still matches on every possible field rules
            # out a unique assignment to any other program, even without a link.
            options = {key for key in linked if certain <= {key}}
            if options:
                remaining[result] = options

        # Each round confirms a report or removes at least one possibility.
        # If neither happened, the remaining reports are ambiguous.
        if remaining == possible:
            break
        possible = remaining


def _resolve_programs(observations):
    """Assign uniquely supported programs and retain the other reports' choices."""
    candidates = defaultdict(lambda: defaultdict(list))
    pending = defaultdict(dict)
    for settings, row, result in observations:
        if result.tested is None:
            continue
        if result.program:
            candidates[settings][_ProgramSettings(result.program)].append(result)
        else:
            pending[settings][result] = row

    resolved = {}
    for settings, programs in candidates.items():
        reports = pending[settings]
        # A single program can cover several settings. Older links may
        # identify the fields without marking which ones the policy added.
        policies = _partition(programs, policy_only=True)
        linked = _partition(policies, linked_only=True)
        confirmed = _partition(linked)
        _assign_programs(confirmed, reports)
        # Only confirmed sources can supply fields after incompatible reports
        # have been excluded. Older links also keep their program unknown.
        final = _partition(confirmed)
        for key, sources in final.items():
            for source in sources:
                resolved[source] = frozenset((key,))
        unnamed = (result for result, row in reports.items() if row["program"] is None)
        for result, (matches, _) in _program_matches(unnamed, final).items():
            resolved[result] = frozenset(matches)
    return resolved


def _group_measurements(observations):
    # Keep source order for ties and leave each original observation intact.
    groups = defaultdict(list)
    incomplete = set()
    for configuration, names, row, result in _configurations(observations):
        linkable = not result.additional_conditions or result.tested._supports_link(
            result._study_requirements()
        )
        if "reason" in row:
            # A report without a rate applies to the entire configuration.
            if not linkable:
                incomplete.add(configuration)
            continue
        row["additional_conditions"] = names or None
        row["policy_added_conditions"] = None
        groups[configuration].append((row, linkable))
    for configuration, group in groups.items():
        complete = configuration not in incomplete
        yield [_measure(row, complete and linkable) for row, linkable in group]


def _board(task, evaluation, results):
    observations = []
    records = []
    for result in results:
        row = dict(
            result._row(), position=None, position_bounds=None, count_bounds=None
        )
        records.append(row)
        row["missing_counts"] = [
            key for key in ("numerator", "denominator") if row[key] is None
        ]
        if result.denominator is None:
            row["reason"] = "missing_denominator"
        elif result.denominator == 0:
            row["reason"] = "empty_population"
        elif result.rate is None and result.numerator is None:
            row["reason"] = "missing_rate"
        # A report can identify relevant settings even when it supplies no rate.
        observations.append((result._settings(), row, result))

    candidates = []
    for measurements in _group_measurements(observations):
        combined = _combine(measurements)
        if combined is None:
            continue
        if evaluation.higher_is_better is None:
            combined["reason"] = "no_direction"
        else:
            candidates.append(combined)

    ranked = _rank_ranges(candidates, "count_bounds", evaluation.higher_is_better)
    unranked = [row for row in records if "reason" in row]
    # Only the display value loses precision. Replay reads the original observations.
    for row in ranked + unranked:
        count = row["numerator"]
        bounds = row["count_bounds"]
        if bounds is not None and bounds[0] == bounds[1]:
            count = bounds[0]
        if count is not None and row["denominator"]:
            row["rate"] = 100 * count / row["denominator"]
        elif row["rate"] is not None:
            row["rate"] = float(row["rate"])
    metadata = {k: v for k, v in vars(evaluation).items() if k != "results"}
    return {
        **metadata,
        "task": task,
        "unit": "%",
        "observations": [result._observation() for result in results],
        "ranked": ranked,
        "unranked": unranked,
    }


def leaderboards(
    name=None,
    /,
    benchmark=None,
    version=None,
    *,
    task=None,
    request_category=None,
    outcome=None,
    evaluations=PUBLISHED,
):
    """Report each matching event separately, in source order.

    Use one Evaluation per request set and grading rule. Different denominator
    counts split that evaluation into separate boards. No rankings are assigned
    without a positive denominator and an explicit ranking direction.
    When available, count_bounds gives the inclusive range of feasible counts.
    A range of possible ranks appears in position_bounds even when uncertainty
    prevents assigning a single position.
    """
    boards = []
    for (group, _, _), evaluation in _matches(
        evaluations, name, benchmark, version, task=task
    ):
        if (
            request_category is not None
            and evaluation.request_category != request_category
        ):
            continue
        if outcome is not None and evaluation.outcome != outcome:
            continue
        groups = defaultdict(list)
        for row in dict.fromkeys(evaluation.results):
            groups[row.denominator].append(row)
        boards.extend(_board(group, evaluation, rows) for rows in groups.values())
    return boards
