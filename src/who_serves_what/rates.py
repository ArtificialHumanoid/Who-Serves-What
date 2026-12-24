"""Compare measured outcomes for the configurations that were actually tested."""

import re
from collections import defaultdict
from dataclasses import KW_ONLY, asdict, dataclass, fields, replace
from fractions import Fraction
from functools import cached_property
from math import ceil, floor

from . import access
from ._benchmarks import _DECIMAL, _native_fraction
from .published_tables import _shipped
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
    policy_checks_outside_path: bool = False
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
        if type(self.policy_checks_outside_path) is not bool or (
            self.policy_checks_outside_path
            and (self.policy_rules is not None or not self._fits_extra_checks())
        ):
            raise ValueError("Only older policy check lists can omit the sign-in path")
        if self.policy_rules is not None and (
            not self.policy_conditions
            or not isinstance(self.policy_rules, tuple)
            or not self.policy_rules
            or not all(isinstance(r, access.Rule) for r in self.policy_rules)
        ):
            raise ValueError("Supply the policy conditions and matching access rules")
        if self.policy_conditions or self.policy_added_conditions:
            # Before snapshots, the checks and additions together constrain
            # the original path. A correction can change the reported path.
            paths = (self.policy_rules[0].path,) if self.policy_rules else access._PATHS
            if (
                not self.access_rules_url
                or not set(self.policy_added_conditions or ()).issubset(
                    self.additional_conditions or ()
                )
                or not any(self._checks_fit(access.Conditions(path=p)) for p in paths)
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

    def _checks_fit(self, conditions):
        """Check which policy fields must fall inside or outside the sign-in path."""
        extra = conditions._additional_fields(self.policy_conditions or ())
        outside = set(self.policy_added_conditions or ())
        if self.policy_checks_outside_path:
            # Even checks shared with the study were outside the original path.
            outside.update(self.policy_conditions or ())
        return extra.issubset(self.additional_conditions or ()) and outside.isdisjoint(
            conditions._path_fields()
        )

    def _study_requirements(self):
        """Return the study's own declarations before the policy added fields."""
        return set(self.additional_conditions or ()).difference(
            self.policy_added_conditions or ()
        )

    def _fits_extra_checks(self):
        """Could an early link have recorded this list of off-path checks?"""
        if self.policy_conditions:
            return "model_access" not in self.policy_conditions
        # A null list can also be a default filled in by a later writer.
        # The study alone must be able to explain every added field, even
        # if the original grant has since been corrected.
        study = self._study_requirements()
        if not self.access_rules_url or not study:
            return False
        possible = self.tested._comparison_fields(study, any_grant=True)
        return set(self.policy_added_conditions or ()) <= possible

    @property
    def _recorded_checks(self):
        """An empty list of extra checks is distinct from an unrecorded list."""
        if self.policy_checks_outside_path:
            return self.policy_conditions or ()
        return self.policy_conditions

    def _extra_policy_fields(self):
        """Identify checks beyond the sign-in path from the available evidence."""
        if self._recorded_checks is not None:
            return self.tested._additional_fields(self._recorded_checks)
        if self.policy_added_conditions:
            # Older links can add companion fields for the study alone.
            study = self.tested._comparison_fields(self._study_requirements())
            return set(self.policy_added_conditions) - study
        return set()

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
        if self.tested is None:
            return not self.policy_added_program
        if not self.access_rules_url:
            return not required or self.tested._supports_link(required)
        if (
            not access._present(self.access_rules_url)
            or not access._has_configuration(self)
            or not self._checks_fit(self.tested)
        ):
            return False
        if self._recorded_checks is not None:
            required.update(self._recorded_checks)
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
        return access._supports_measurement(
            self,
            self.tested,
            required,
            policy_link=bool(
                self.policy_added_program
                or self.policy_conditions
                or self._extra_policy_fields()
            ),
        )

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
                additional_conditions=tuple(study) or None,
                policy_added_program=None,
                policy_conditions=None,
                policy_checks_outside_path=False,
                policy_added_conditions=None,
                policy_rules=None,
                access_rules_url=None,
            )
        if self._recorded_checks is None:
            return self
        added = self.tested._policy_additions(study, self._recorded_checks)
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
        # Early writers saved null when all checks were on the sign-in path.
        # For those links, only the study could add comparison fields. Older
        # writers omitted the key entirely. Full lists include model access.
        if (
            "policy_checks_outside_path" not in row
            and "policy_rules" not in row
            and "policy_added_program" not in row
            and "policy_conditions" in row
            and result._fits_extra_checks()
        ):
            result = replace(result, policy_checks_outside_path=True)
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


def _evaluation(comparison):
    """Rebuild one comparison of counts from its JSON form."""
    names = [field.name for field in fields(Evaluation) if field.name != "results"]
    return Evaluation(
        **{name: comparison[name] for name in names},
        results=tuple(Result(**row) for row in comparison["results"]),
    )


PUBLISHED = tuple(map(_evaluation, _shipped("count")))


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
        if result._has_link():
            names.update(result._extra_policy_fields())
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


def _refinements(key, sources, trial=None):
    """Resolve every group or follow a trial report and check each split it joins."""
    if trial is not None:
        sources = [*sources, trial]
    fields = _policy_fields(sources).union(key.names)
    pending = _partition(key.program, sources, fields)
    repeated = True
    while pending:
        settings, group = pending.popitem()
        # Partitioning preserves order, so the trial report stays last.
        if trial is not None and group[-1] is not trial:
            continue
        extra = _scope_fields(group, settings.names)
        if not extra:
            yield settings, group, repeated
            continue
        # A split still applies after the declaring source goes to another
        # group. Repeating just part of a joint check can change the split.
        if trial is not None and repeated:
            repeated = extra == _scope_fields(group[:-1], settings.names)
        # Each split adds at least one field and retains the previous ones.
        pending.update(_partition(key.program, group, extra.union(settings.names)))


def _confirmed_settings(groups):
    """Refine each configuration until all applicable declarations are resolved."""
    return {
        settings: group
        for key, sources in groups.items()
        for settings, group, _ in _refinements(key, sources)
    }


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


def _matching_groups(reports, candidates, choices=None):
    """Find the named sources each report would join under its own declarations."""
    if not reports:
        return
    options = choices or {}
    for candidate, sources in candidates.items():
        additions = [r for r, keys in options.items() if candidate in keys]
        combined = [*sources, *additions]
        groups = _confirmed_settings({candidate: combined}) if additions else {}
        together = {r: group for group in groups.values() for r in group}
        for result in reports:
            if not candidate.matches(result):
                continue
            # The report's own declarations can make another study's checks
            # local to one workspace. Include them before testing the match.
            group = together.get(result)
            repeated = True
            if group is None:
                _, group, repeated = next(_refinements(candidate, combined, result))
            # Inferred reports contribute fields but cannot establish a program.
            named = [source for source in group if source.program]
            if named:
                yield result, candidate, named, repeated


def _program_matches(pending, candidates, choices=None):
    """Distinguish competing programs from those with a supporting link."""
    matches = {result: (set(), set()) for result in pending}
    for result, candidate, named, _ in _matching_groups(matches, candidates, choices):
        matching, linked = matches[result]
        matching.add(candidate)
        if any(s._has_link() for s in named):
            linked.add(candidate)
    return matches


def _contested(result, proposal, programs, assigned, pending):
    """Can a competing study and this proposal exclude each other at the link?"""
    (key,) = proposal
    for other, keys in pending.items():
        if other == result or key not in keys:
            continue
        pair = {result: proposal, other: proposal}
        matches = _program_matches(pair, {key: programs[key]}, assigned | pair)
        if not any(linked for _, linked in matches.values()):
            return True
    return False


def _infer_programs(programs, choices):
    """Confirm unique matches and retry after ruling out incompatible reports."""
    assigned = {}
    possible = choices
    while possible:
        # Only reports that could join a link on their own may contribute
        # declarations to the joint comparison. Otherwise even a rejected
        # report can change which checks apply to the remaining reports.
        with_confirmed = _program_matches(possible, programs, assigned)
        possible = {
            result: viable
            for result, (_, linked) in with_confirmed.items()
            if (viable := possible[result] & linked)
        }
        with_possible = _program_matches(possible, programs, assigned | possible)
        remaining = {}
        proposed = {}
        for result, keys in possible.items():
            matches, _ = with_confirmed[result]
            together, supported = with_possible[result]
            # A competitor that appears only with pending declarations may
            # disappear when a report is rejected. Keep the original choice
            # for the next round, but require agreement before assigning it.
            common = matches & together
            options = {key for key in keys if common <= {key}}
            if options:
                remaining[result] = options
                if len(matches) == 1 and matches == together and supported:
                    proposed[result] = options

        # Resolve the surviving choices again before committing any proposal
        # that may have depended on a discarded declaration.
        if remaining != possible:
            possible = remaining
            continue

        # A third declaration can make two incompatible studies appear
        # to have a winner. Check the proposals together and each one
        # in a pair with each remaining contender.
        while proposed and proposed != possible:
            pending = {r: keys for r, keys in possible.items() if r not in proposed}
            checked = _program_matches(proposed, programs, assigned | proposed)
            accepted = {
                r: keys
                for r, keys in proposed.items()
                if checked[r] == (keys, keys)
                and not _contested(r, keys, programs, assigned, pending)
            }
            if accepted == proposed:
                break
            proposed = accepted

        # A newly confirmed declaration may narrow an earlier requirement to
        # another workspace. Reconsider every unassigned report in that case.
        if proposed:
            assigned.update(proposed)
            possible = {r: keys for r, keys in choices.items() if r not in assigned}
        else:
            break
    return assigned


def _repeated_programs(programs, available, assigned, choices):
    """Check repeated declarations against all remaining unique matches."""
    pending = [r for r in available if r not in assigned]
    matches = defaultdict(list)
    for report, key, named, repeated in _matching_groups(pending, programs, assigned):
        matches[report].append((key, named, repeated))

    # A report can repeat a declaration in one program and add a check
    # in another. Both still count as competing matches.
    contenders = {}
    proposals = {}
    for report, options in matches.items():
        if len(options) != 1:
            continue
        key, named, repeated = options[0]
        if key not in available[report] or not any(s._has_link() for s in named):
            continue
        # Reports that only repeat fixed policy fields cannot change a split.
        if key in choices.get(report, ()):
            contenders[report] = {key}
        if repeated:
            proposals[report] = {key}

    # A check that repeats a split in isolation can change its scope
    # when paired with a different study. Decide all proposals together.
    return {
        r: keys
        for r, keys in proposals.items()
        if r not in contenders
        or not _contested(r, keys, programs, assigned, contenders)
    }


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
        assigned.update(_repeated_programs(programs, available, assigned, choices))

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
        # Try the report before the study splits. Its own declaration can
        # change which split applies. Keep the confirmed configurations
        # of the named sources it could join, even for ambiguous reports.
        unnamed = {r: set() for r, row in reports.items() if row["program"] is None}
        for result, _, sources, _ in _matching_groups(unnamed, programs):
            for source in sources:
                unnamed[result].update(resolved[source])
        for result, matches in unnamed.items():
            resolved[result] = frozenset(matches)
    return resolved


def _group_measurements(observations):
    # Keep source order for ties and leave each original observation intact.
    groups = defaultdict(list)
    incomplete = set()
    for configuration, names, row, result in _configurations(observations):
        linkable = result._linkable()
        row["policy_conditions"] = None
        row["policy_checks_outside_path"] = False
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
