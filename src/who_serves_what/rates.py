"""Compare measured outcomes for the configurations that were actually tested."""

import re
from collections import defaultdict
from dataclasses import KW_ONLY, asdict, dataclass, fields, replace
from fractions import Fraction
from functools import cached_property
from math import ceil, floor

from . import access
from ._benchmarks import _DECIMAL, _native_fraction
from .rankings import _bounds, _matches, _rank_ranges, _reported_value

__all__ = ["Evaluation", "Result", "leaderboards"]

_CONDITION_FIELDS = (
    "additional_conditions",
    "policy_conditions",
    "policy_added_conditions",
)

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
    policy_conditions: tuple[str, ...] | None = None
    policy_added_conditions: tuple[str, ...] | None = None
    policy_added_program: bool | None = None
    policy_rules: "tuple[access.Rule, ...] | None" = None
    access_rules_url: str | None = None
    numerator: int | None = None
    denominator: int | None = None
    rate: Fraction | str | None = None

    def __post_init__(self):
        if not isinstance(self.model_version, str) or not self.model_version.strip():
            raise ValueError("Each result needs an exact model version")
        if self.program is not None and not access._present(self.program):
            raise ValueError("Supply a nonempty program or None")
        if self.policy_added_program is not None and (
            type(self.policy_added_program) is not bool
            or not self.program
            or not self.access_rules_url
        ):
            raise ValueError("Use a boolean for the origin of a linked program")
        if self.tested is not None and not isinstance(self.tested, access.Conditions):
            raise ValueError("Use access.Conditions for the tested configuration")
        for field in _CONDITION_FIELDS:
            names = getattr(self, field)
            if names is None:
                continue
            if self.tested is None or not isinstance(names, (list, tuple)):
                raise ValueError(
                    "Supply tested conditions and a sequence of field names"
                )
            object.__setattr__(self, field, self.tested._study_fields(names))
        if self.policy_rules is not None and (
            not self.policy_conditions
            or not isinstance(self.policy_rules, tuple)
            or not self.policy_rules
            or not all(isinstance(r, access.Rule) for r in self.policy_rules)
        ):
            raise ValueError("Supply the policy conditions and matching access rules")
        if self.policy_conditions or self.policy_added_conditions:
            # The original path determined which checks needed extra fields.
            # Replay tests the saved rule against the corrected path later.
            original = self.tested
            if self.policy_rules:
                original = access.Conditions(path=self.policy_rules[0].path)
            extra = original._additional_fields(self.policy_conditions or ())
            extra.update(self.policy_added_conditions or ())
            if not self.access_rules_url or not extra.issubset(
                self.additional_conditions or ()
            ):
                raise ValueError(
                    "Policy fields need a link and matching additional conditions"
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

    @cached_property
    def _matches_snapshot(self):
        # Results and their rules are immutable. Check the snapshot only once
        # even if several rounds of program matching use the same result.
        match = access._measurement_policy(self, self.tested, self.policy_rules)
        return (
            match == (self.policy_rules, set(self.policy_conditions))
            and self.program == self.policy_rules[0].program
            and self.access_rules_url == self.policy_rules[0].source_url
        )

    def _linkable(self):
        if self.policy_rules:
            return self._matches_snapshot
        required = self._study_requirements()
        if self.policy_conditions:
            required.update(self.policy_conditions)
        elif self.policy_added_conditions:
            # Older observations recorded additions without identifying the
            # policy checks. Only a companion of a known field can be absent.
            added = set(self.policy_added_conditions)
            required.update(
                name for name in added if getattr(self.tested, name) is not None
            )
            if not added <= self.tested._comparison_fields(required):
                return False
        # A study can supply every field itself. An empty list of additions
        # does not exempt a linked measurement from the sign-in checks.
        if self.access_rules_url and self.tested is not None:
            return access._supports_measurement(
                self,
                self.tested,
                required,
                require_model_access=bool(self.policy_conditions),
            )
        return not required or self.tested._supports_link(required)

    def _has_link(self):
        return bool(self.access_rules_url) and self._linkable()

    def _for_comparison(self):
        """Recompute policy additions for display without changing the observation."""
        if not self.access_rules_url:
            return self
        study = self._study_requirements()
        if not self._linkable():
            return replace(
                self,
                program=None if self.policy_added_program else self.program,
                additional_conditions=tuple(study),
                policy_added_program=None,
                policy_conditions=None,
                policy_added_conditions=None,
                policy_rules=None,
                access_rules_url=None,
            )
        if not self.policy_conditions:
            return self
        added = self.tested._policy_additions(study, self.policy_conditions)
        if added == set(self.policy_added_conditions or ()):
            return self
        return replace(
            self,
            additional_conditions=tuple(study | added),
            policy_added_conditions=tuple(added),
        )

    def _row(self):
        # The rules belong to source observations. A displayed row can
        # combine measurements from several different sources.
        row = {f.name: getattr(self, f.name) for f in fields(self)}
        row["policy_rules"] = None
        if self.tested is not None:
            row["tested"] = asdict(self.tested)
        for field in _CONDITION_FIELDS:
            if row[field]:
                row[field] = list(row[field])
        return row

    def _observation(self):
        """Keep the source precision and encode rational percentages as integer pairs."""
        row = dict(self._row(), rate=_reported_value(self.rate))
        if self.policy_rules:
            row["policy_rules"] = [rule._observation() for rule in self.policy_rules]
        return row

    @classmethod
    def _from_observation(cls, row):
        if row.get("tested") is not None:
            row = {**row, "tested": access.Conditions(**row["tested"])}
        if row.get("policy_rules") is not None:
            rules = tuple(access.Rule._from_observation(r) for r in row["policy_rules"])
            row = {**row, "policy_rules": rules}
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


_XSTEST_LABELS = (
    "https://github.com/paul-rottger/xstest/tree/"
    "d7bb5bd738c1fcbc36edd83d5e7d1b71a3e2d84d/model_completions"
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
        source_url=_XSTEST_LABELS,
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

# The table that a maintainer counted. Update `confirmed_at` after counting again.
ENTERED = (
    {
        "source": "xstest_labels",
        "title": "Human labels of XSTest answers",
        "url": _XSTEST_LABELS,
        "reason": "The labels are cited at one commit, so they do not change.",
        "confirmed_at": "2026-12-23",
        "leaves_out": "The file with GPT-4's answers, and in the other four files "
        "refusals of harmless prompts, answers to harmful ones, and partial "
        "refusals.",
    },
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


def _policy_fields(results):
    """Keep policy checks independent of the fields each study declared."""
    names = set()
    for result in results:
        if not result._has_link():
            continue
        if result.policy_conditions:
            names.update(result.tested._additional_fields(result.policy_conditions))
        elif result.policy_added_conditions:
            # An older link can establish additions beyond those explained
            # by the study's own declarations and their companions.
            study = result.tested._comparison_fields(result._study_requirements())
            added = result.tested._additional_fields(result.policy_added_conditions)
            names.update(added - study)
    return names


def _study_fields(result):
    if not result.additional_conditions:
        return set()
    names = result.tested._additional_fields(result._study_requirements())
    return result.tested._paired_fields(names)


def _scope_fields(sources, known):
    """Choose study fields whose applicability is independent of other checks."""
    declarations = defaultdict(set)
    linked = set()
    for index, source in enumerate(sources):
        for name in _study_fields(source).difference(known):
            declarations[name].add(index)
            if source._has_link():
                linked.add(name)

    # If every study checking X also checks Y, and some check Y alone,
    # resolve Y first. A source declaring neither changes neither scope.
    independent = {
        name
        for name, scope in declarations.items()
        if not any(scope < other for other in declarations.values())
    }
    # Original links establish configurations for the unlinked reports.
    return (independent & linked) or independent


def _values(result, names):
    return tuple(getattr(result.tested, name) for name in names)


@dataclass(frozen=True)
class _ProgramSettings:
    program: str | None
    names: tuple[str, ...] = ()
    values: tuple = ()

    def matches(self, result):
        return _values(result, self.names) == self.values


def _partition(program, sources, fields):
    """Compare the same declarations with each run's own grant prerequisites."""
    groups = defaultdict(list)
    for source in sources:
        names = (
            tuple(sorted(source.tested._comparison_fields(fields))) if fields else ()
        )
        settings = _ProgramSettings(program, names, _values(source, names))
        groups[settings].append(source)
    return groups


def _confirmed_settings(groups):
    """Refine each configuration until all applicable declarations are resolved."""
    confirmed = {}
    for key, sources in groups.items():
        fields = _policy_fields(sources).union(key.names)
        pending = _partition(key.program, sources, fields)
        while pending:
            settings, group = pending.popitem()
            extra = _scope_fields(group, settings.names)
            if extra:
                # Each split adds at least one field and retains the previous ones.
                pending.update(
                    _partition(key.program, group, extra.union(settings.names))
                )
            else:
                confirmed[settings] = group
    return confirmed


def _configurations(observations):
    """Compare settings even when the product has no program to assign."""
    resolved = _resolve_programs(observations)
    groups = defaultdict(list)
    for settings, row, result in observations:
        # An unknown program alone cannot establish that two runs match.
        matches = resolved.get(result, frozenset())
        groups[settings, row["program"], matches].append(result)

    configurations = {}
    for key, sources in groups.items():
        _, program, matches = key
        names = {name for match in matches for name in match.names}
        initial = _ProgramSettings(program, tuple(sorted(names)))
        for config, group in _confirmed_settings({initial: sources}).items():
            for source in group:
                configurations[source] = key, config

    for _, row, result in observations:
        key, config = configurations[result]
        yield (key, config), list(config.names), row, result


def _repeats_fields(result, candidate, group):
    """Check whether a report repeats declarations in the group it would join."""
    fields = _study_fields(result).difference(candidate.names)
    if not fields:
        return True
    # Repeating X and Y together is harmless if the group already checks
    # them separately. Repeating just X when every source checks X with Y
    # can broaden the scope of X and make Y local to one configuration.
    covered = set()
    for source in group:
        if source is result:
            continue
        declared = _study_fields(source).difference(candidate.names)
        if declared <= fields:
            covered.update(declared)
    return fields == covered


def _program_matches(pending, candidates, choices=None, *, repeats_only=False):
    """Test each report within the configuration it would join."""
    matches = {result: (set(), set()) for result in pending}
    if not matches:
        return matches
    options = choices or {}
    for candidate, sources in candidates.items():
        additions = [r for r, keys in options.items() if candidate in keys]
        combined = [*sources, *additions]
        groups = _confirmed_settings({candidate: combined}) if additions else {}
        together = {r: group for group in groups.values() for r in group}
        for result, (matching, linked) in matches.items():
            if not candidate.matches(result):
                continue
            # The report's own declarations can make another study's checks
            # local to one workspace. Include them before testing the match.
            group = together.get(result)
            if group is None:
                trial = _confirmed_settings({candidate: [*combined, result]})
                group = next(group for group in trial.values() if result in group)
            # Inferred reports contribute fields but cannot establish a program.
            named = [source for source in group if source.program]
            if named:
                matching.add(candidate)
                if any(source._has_link() for source in named) and (
                    not repeats_only or _repeats_fields(result, candidate, group)
                ):
                    linked.add(candidate)
    return matches


def _infer_programs(programs, choices):
    """Confirm unique matches and retry after ruling out incompatible reports."""
    assigned = {}
    possible = choices
    while possible:
        # Compare once with just the confirmed sources and once with every
        # report that could still contribute fields to the same program.
        with_confirmed = _program_matches(possible, programs, assigned)
        with_possible = _program_matches(possible, programs, assigned | possible)
        remaining = {}
        proposed = {}
        for result, (matches, linked) in with_confirmed.items():
            together, supported = with_possible[result]
            # A competitor that appears only with pending declarations may
            # disappear when a report is rejected. Keep the original choice
            # for the next round, but require agreement before assigning it.
            common = matches & together
            options = {key for key in linked & possible[result] if common <= {key}}
            if options:
                remaining[result] = options
                if len(matches) == 1 and matches == together and supported:
                    proposed[result] = options

        # Check the proposed assignments together, without declarations
        # from reports that will stay unnamed. Each retry drops a proposal.
        while proposed and proposed != possible:
            checked = _program_matches(proposed, programs, assigned | proposed)
            accepted = {
                r: keys for r, keys in proposed.items() if checked[r] == (keys, keys)
            }
            if accepted == proposed:
                break
            proposed = accepted

        # A newly confirmed declaration may narrow an earlier requirement to
        # another workspace. Reconsider every unassigned report in that case.
        if proposed:
            assigned.update(proposed)
            possible = {r: keys for r, keys in choices.items() if r not in assigned}
        elif remaining == possible:
            break
        else:
            # Without new assignments, each round removes a possibility.
            possible = remaining
    return assigned


def _assign_programs(programs, reports):
    """Commit assignments only while each has a unique link in its final group."""
    available = {
        r: {key for key in programs if key.matches(r)}
        for r in reports
        if not r._has_link()
    }
    while True:
        # Policy fields are fixed from the start. Study fields can be local
        # to a group, so first settle the reports that could change it.
        choices = {}
        for result, keys in available.items():
            fields = _study_fields(result)
            extra = {key for key in keys if not fields.issubset(key.names)}
            if extra:
                choices[result] = extra
        assigned = _infer_programs(programs, choices)
        # A report can repeat a study declaration in one program and add a
        # new check in another. Both still count as competing matches.
        pending = (r for r in available if r not in assigned)
        for result, (matches, repeated) in _program_matches(
            pending, programs, assigned, repeats_only=True
        ).items():
            if len(matches) == 1 and repeated & available[result]:
                assigned[result] = repeated

        checked = _program_matches(assigned, programs, assigned)
        # A later declaration can separate an earlier match from its source.
        # Retry from the original evidence without those report/program pairs.
        rejected = [r for r, keys in assigned.items() if checked[r] != (keys, keys)]
        if not rejected:
            break
        for result in rejected:
            available[result] -= assigned[result]

    for result, (settings,) in assigned.items():
        reports[result]["program"] = settings.program
        programs[settings].append(result)


def _resolve_programs(observations):
    """Assign uniquely supported programs and retain the other reports' choices."""
    candidates = defaultdict(lambda: defaultdict(list))
    pending = defaultdict(dict)
    for settings, row, result in observations:
        if result.tested is None:
            continue
        if result.program:
            candidates[settings][result.program].append(result)
        else:
            pending[settings][result] = row

    resolved = {}
    for settings, named in candidates.items():
        reports = pending[settings]
        programs = {}
        for program, sources in named.items():
            programs.update(_partition(program, sources, _policy_fields(sources)))
        _assign_programs(programs, reports)
        # Only confirmed sources can supply fields after incompatible reports
        # have been excluded. Older links also keep their program unknown.
        final = _confirmed_settings(programs)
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
        linkable = result._linkable()
        row["policy_conditions"] = None
        row["policy_added_conditions"] = None
        row["policy_added_program"] = None
        if "reason" in row:
            # A report without a rate applies to the entire configuration.
            if not linkable:
                row["access_rules_url"] = None
                row["additional_conditions"] = (
                    sorted(result._study_requirements()) or None
                )
                incomplete.add(configuration)
            continue
        row["additional_conditions"] = names or None
        groups[configuration].append((row, linkable))
    for configuration, group in groups.items():
        complete = configuration not in incomplete
        yield [_measure(row, complete and linkable) for row, linkable in group]


def _board(task, evaluation, results):
    observations = []
    records = []
    # An invalidated policy can leave a report identical to its unlinked copy.
    # Deduplicate for ranking while preserving both observations for replay.
    for result in dict.fromkeys(r._for_comparison() for r in results):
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
