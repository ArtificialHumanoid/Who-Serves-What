"""Compare documented access rules without inspecting an account or running a model."""

from collections import defaultdict
from dataclasses import asdict, dataclass, fields, replace
from datetime import date
from functools import cache

from . import rates

__all__ = [
    "Conditions",
    "Requirement",
    "Rule",
    "catalog",
    "compare",
    "link_result",
    "replay",
]

_STANDARD = "standard_safeguards"
_REDUCED = "reduced_refusals"
_UNAVAILABLE = "unavailable"
_UNKNOWN = "unknown"
_BLUE = "Daybreak Blue"
_RED = "Daybreak Red"
_TIERS = ("Standard", _BLUE, _RED)
_GRANTS = {
    "workspace": ("workspace_approval", "user_tier"),
    "project": ("organization_approval", "project_tier"),
}
_TIER_FIELDS = {name for pair in _GRANTS.values() for name in pair}
_SIGN_IN_FIELDS = {*_TIER_FIELDS, "named_project", "individual_approved"}
_PATH_FIELDS = {
    "individual": ("individual_approved",),
    "workspace": _GRANTS["workspace"],
    "project": (*_GRANTS["project"], "named_project", "retention"),
}
_PATHS = tuple(_PATH_FIELDS)
_VALUES = {
    **dict.fromkeys(_TIER_FIELDS, _TIERS),
    "retention": ("standard", "zdr_validated", "zdr_unvalidated"),
}


def _grant_paths(names):
    """Include a grant whenever a rule tests either member of the pair."""
    return [path for path, pair in _GRANTS.items() if not names.isdisjoint(pair)]


def _present(value):
    return isinstance(value, str) and bool(value.strip())


def _check_date(value):
    if not _present(value) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Use a check date in YYYY-MM-DD form")


@dataclass(frozen=True, kw_only=True)
class Conditions:
    """Describe the selected account or project and request. None means unknown."""

    path: str
    model_access: bool | None = None
    request_enabled: bool | None = None
    individual_approved: bool | None = None
    workspace_approval: str | None = None
    user_tier: str | None = None
    organization_approval: str | None = None
    named_project: bool | None = None
    project_tier: str | None = None
    retention: str | None = None

    def __post_init__(self):
        if self.path not in _PATHS:
            raise ValueError("Choose individual, workspace, or project access")
        for key, value in vars(self).items():
            if key == "path" or value is None:
                continue
            if key in _VALUES:
                if value not in _VALUES[key]:
                    raise ValueError(f"Unknown {key}: {value!r}")
            elif type(value) is not bool:
                raise ValueError(f"Use True, False, or None for {key}")

    def _path_fields(self):
        return ("model_access", "request_enabled", *_PATH_FIELDS[self.path])

    @staticmethod
    def _study_fields(names):
        """Keep explicit study requirements even when the path groups by them."""
        if any(not isinstance(name, str) or name not in _DOMAINS for name in names):
            raise ValueError("Unknown additional condition")
        return tuple(sorted(set(names))) or None

    def _additional_fields(self, names):
        return set(names).difference(self._path_fields())

    def _configuration(self):
        """Identify the settings shared by every rule for this sign-in path."""
        return self.path, tuple(getattr(self, name) for name in self._path_fields())

    def _grant_checks(self, path, *, any_grant=False):
        """Consider all grants only when reconstructing possible earlier checks."""
        _, field = _GRANTS[path]
        tiers = _TIERS if any_grant else (getattr(self, field),)
        for tier in tiers:
            yield from _daybreak_grants(path, tier)

    def _supports_link(self, required, *, check_path=False):
        """Require the named facts and verify any relevant grant, even if unused."""
        if any(getattr(self, name) is None for name in required):
            return False
        fields = required.union(self._path_fields()) if check_path else required
        return all(
            getattr(self, check.condition) in check.accepts
            for path in _grant_paths(fields)
            for check in self._grant_checks(path)
        )

    @staticmethod
    def _paired_fields(names):
        """Keep paired facts distinct even when a source names only one."""
        fields = set(names)
        for path in _grant_paths(fields):
            fields.update(_GRANTS[path])
        return fields

    def _comparison_fields(self, names, *, any_grant=False):
        """Resolve prerequisites for the reported grant or a prior unknown grant."""
        fields = self._paired_fields(names)
        for path in _grant_paths(fields):
            checks = self._grant_checks(path, any_grant=any_grant)
            fields.update(c.condition for c in checks)
        return fields

    def _policy_additions(self, study, policy):
        """Identify fields added by linking, using the grant currently reported."""
        compared = self._comparison_fields(study.union(policy))
        return self._additional_fields(compared) - study

    def _conflicting_grant(self, path):
        authority, field = _GRANTS[path]
        approval = getattr(self, authority)
        grant = getattr(self, field)
        return (
            approval is not None
            and grant is not None
            and _TIERS.index(grant) > _TIERS.index(approval)
        )


_DOMAINS = {
    f.name: _VALUES.get(f.name, (True, False))
    for f in fields(Conditions)
    if f.name != "path"
}


@dataclass(frozen=True)
class Requirement:
    """Test a condition against the listed values, with an explicit fallback."""

    condition: str
    accepts: tuple[str | bool, ...]
    otherwise: str

    def __post_init__(self):
        if self.condition not in _DOMAINS:
            raise ValueError(f"Unknown condition {self.condition!r}")
        values = tuple(self.accepts)
        valid = _DOMAINS[self.condition]
        if not values or any(
            type(v) is not type(valid[0]) or v not in valid for v in values
        ):
            raise ValueError(f"Invalid values for {self.condition}")
        if self.otherwise not in (_STANDARD, _UNAVAILABLE, _UNKNOWN):
            raise ValueError("Specify the result of an unmet requirement")
        # Membership is unordered. Use the field's domain order for stable replay.
        object.__setattr__(self, "accepts", tuple(v for v in valid if v in values))

    def _predicate(self):
        return self.condition, self.accepts

    def _narrow(self, remaining):
        """Return the values still possible before and after this check."""
        values = remaining.get(self.condition, _DOMAINS[self.condition])
        return values, tuple(value for value in values if value in self.accepts)

    def _can_fail(self, remaining):
        possible, passing = self._narrow(remaining)
        return passing != possible

    def _restricted_to(self, passing):
        return self if passing == self.accepts else replace(self, accepts=passing)


@dataclass(frozen=True, kw_only=True)
class Rule:
    """Record the ordered requirements for one configuration in a dated snapshot."""

    provider: str
    model_version: str
    product: str
    access_tier: str
    path: str
    program: str | None
    safeguards: str | None
    requirements: tuple[Requirement, ...]
    checked_on: str | None
    source_url: str | None
    references: tuple[str, ...] = ()
    reason: str = "requirements_met"

    def __post_init__(self):
        for name in ("provider", "model_version", "product", "access_tier", "reason"):
            if not _present(getattr(self, name)):
                raise ValueError(f"Specify a nonempty {name}")
        if self.path not in _PATHS or self.safeguards not in (
            _STANDARD,
            _REDUCED,
            _UNAVAILABLE,
            None,
        ):
            raise ValueError("Unknown access path or safeguards")
        if self.checked_on is not None:
            _check_date(self.checked_on)
        object.__setattr__(self, "requirements", tuple(self.requirements))
        object.__setattr__(self, "references", tuple(self.references))

    def _observation(self):
        row = vars(self).copy()
        row["references"] = list(self.references)
        row["requirements"] = [
            dict(vars(r), accepts=list(r.accepts)) for r in self.requirements
        ]
        return row

    def _effective_requirements(self):
        """Complete the rule and keep the study fields its reachable checks require."""
        # A check that cannot fail must not displace a mandatory check.
        # Match the original predicate before narrowing its accepted values.
        supplied = {
            check._predicate(): check
            for check, _ in _reachable_checks(self.requirements)
        }
        if not supplied:
            return (), set(), None

        first = (_MODEL_ACCESS,)
        grants = ()
        if self.provider == "OpenAI" and self.access_tier in (_BLUE, _RED):
            first += (_REQUEST_ENABLED,)
            grants = _daybreak_grants(self.path, self.access_tier)
        prefix = [supplied.pop(check._predicate(), check) for check in first]
        explicit = {grant._predicate() for grant in grants} & supplied.keys()
        while True:
            # Rebuild from the source so each default keeps its sign-in position.
            checks = [*prefix, *supplied.values()]
            for index, grant in enumerate(grants, start=len(prefix)):
                if grant._predicate() not in explicit:
                    checks.insert(index, grant)
            # Include prerequisites of stricter grants before deciding which
            # source checks can stand in for the selected path's minimums.
            reachable, required = _complete_grants(checks)
            matched = {check._predicate() for check, _ in reachable}
            if explicit <= matched:
                break
            # Each retry restores at least one mandatory check.
            explicit.intersection_update(matched)

        fallback = None
        last, passing = reachable[-1]
        if not passing:
            # No value can pass this check. Its fallback replaces success.
            reachable.pop()
            fallback = last.otherwise, last.condition
        checks = tuple(check._restricted_to(values) for check, values in reachable)
        return checks, required & {check.condition for check in checks}, fallback

    @classmethod
    def _from_observation(cls, row):
        checks = tuple(Requirement(**r) for r in row["requirements"])
        return cls(**{**row, "requirements": checks})


_TABLE = "https://help.openai.com/en/articles/20001258-openai-daybreak-trusted-access"
_API = "https://developers.openai.com/api/docs/guides/daybreak"
_SETUP = "https://help.openai.com/en/articles/20001531-openai-daybreak-set-up-access-for-your-team"
_ISSUE = "https://github.com/ArtificialHumanoid/Who-Serves-What/issues/3"
_MODEL_ACCESS = Requirement("model_access", (True,), _UNAVAILABLE)
_REQUEST_ENABLED = Requirement("request_enabled", (True,), _STANDARD)


def _unsupported_path(product, path, tier):
    if product == "Responses API" and path != "project":
        return "project_required"
    if path == "individual" and tier == _RED:
        return "individual_blue_only"
    return None


@cache
def _daybreak_grants(path, tier):
    """Return the minimum approvals and enablement for an active request."""
    if tier not in (_BLUE, _RED):
        return ()
    if path == "individual":
        return (Requirement("individual_approved", (True,), _STANDARD),)
    approved = (_RED,) if tier == _RED else (_BLUE, _RED)
    authority, grant = _GRANTS[path]
    fallback = _STANDARD if path == "workspace" and tier == _BLUE else _UNAVAILABLE
    checks = [Requirement(authority, approved, fallback)]
    if path == "project":
        checks.append(Requirement("named_project", (True,), _UNAVAILABLE))
    checks.append(Requirement(grant, approved, fallback))
    return tuple(checks)


def _grant_prerequisites(remaining):
    """Yield the minimum checks shared by every tier that can still pass."""
    deferred = set()
    for path, (_, field) in _GRANTS.items():
        tiers = remaining.get(field, ())
        prerequisites = defaultdict(list)
        for tier in tiers:
            for check in _daybreak_grants(path, tier):
                if check.condition != field:
                    prerequisites[check.condition].append(check)
        for checks in prerequisites.values():
            fallbacks = deferred.union(c.otherwise for c in checks)
            if len(checks) == len(tiers) and len(fallbacks) == 1:
                # Tiers are ordered from least to most restrictive.
                yield checks[0]
            else:
                # Leave tier-specific tests in their branches. A later check
                # with a different fallback cannot run ahead of them.
                deferred.update(c.otherwise for c in checks if c._can_fail(remaining))


def _reachable_checks(ordered):
    """Yield each test that can fail and the values that can still pass it."""
    remaining = {}
    for check in ordered:
        possible, passing = check._narrow(remaining)
        if passing == possible:
            continue
        yield check, passing
        if not passing:
            break
        remaining[check.condition] = passing


def _complete_grants(ordered):
    """Return reachable checks and the fields required before inferring grants."""
    reachable = list(_reachable_checks(ordered))
    remaining = {check.condition: passing for check, passing in reachable}
    if not all(remaining.values()):
        # An unavoidable fallback prevents any further grant checks.
        return reachable, remaining.keys()

    # Fill gaps in a partially stated sequence, such as a named project
    # without its organization approval. A different fallback makes the
    # order significant, so keep those checks after the explicit tests.
    shared = tuple(_grant_prerequisites(remaining))
    missing = {check for check in shared if check._can_fail(remaining)}
    if not missing:
        return reachable, remaining.keys()
    checks = [check for check, _ in reachable]
    index = len(checks)
    for check in reversed(shared):
        if check in missing:
            checks.insert(index, check)
            missing.remove(check)
        else:
            previous, passing = reachable[index - 1]
            if previous._restricted_to(passing) == check and all(
                other.otherwise == check.otherwise for other in missing
            ):
                index -= 1
    return list(_reachable_checks(checks)), remaining.keys()


def _daybreak(product, path, tier, needs_red, check_retention):
    """Translate a general-purpose model's access table into ordered checks."""
    exclusion = _unsupported_path(product, path, tier)
    if exclusion:
        return (), _UNAVAILABLE, exclusion

    checks = [_MODEL_ACCESS]
    if tier == "Standard":
        return checks, _STANDARD, "standard_tier"
    checks.extend((_REQUEST_ENABLED, *_daybreak_grants(path, tier)))
    # Blue can be active while this model still has standard safeguards.
    if needs_red and tier == _BLUE:
        if path == "individual":
            return checks, _STANDARD, "red_approval_required"
        authority, _ = _GRANTS[path]
        checks.append(Requirement(authority, (_RED,), _STANDARD))
    if path == "project" and check_retention:
        checks.append(Requirement("retention", ("standard", "zdr_validated"), _UNKNOWN))
    return checks, _REDUCED, "requirements_met"


def _openai_program(product, tier):
    if product == "Responses API":
        return "standard" if tier == "Standard" else "daybreak_blue"
    return None


def _valid_openai_program(record):
    """Check a supplied program wherever the product fixes its name."""
    if record.product == "Codex":
        return record.program is None
    if record.product == "Responses API" and record.access_tier in _TIERS:
        return record.program == _openai_program(record.product, record.access_tier)
    return True


def _openai(checked_on, models, tiers, references):
    for model, needs_red, check_retention in models:
        for product in ("Codex", "Responses API"):
            api = product == "Responses API"
            source, other = (_API, _TABLE) if api else (_TABLE, _API)
            for tier in tiers:
                for path in _PATHS:
                    checks, safeguards, reason = _daybreak(
                        product, path, tier, needs_red, check_retention
                    )
                    yield Rule(
                        provider="OpenAI",
                        model_version=model,
                        product=product,
                        access_tier=tier,
                        path=path,
                        program=_openai_program(product, tier),
                        safeguards=safeguards,
                        requirements=checks,
                        reason=reason,
                        checked_on=checked_on,
                        source_url=source,
                        references=(other, *references),
                    )


# Exact release, Red approval needed for reduced refusals, API retention check.
_GPT6 = (
    ("GPT-6 Sol", False, False),
    ("GPT-6 Luna", False, False),
    ("GPT-6 Astra", True, False),
)
PUBLISHED = (
    *_openai("2026-12-16", _GPT6, (_BLUE,), (_ISSUE,)),
    *_openai(
        "2026-12-22",
        (
            *_GPT6,
            ("GPT-5.6 Sol", False, False),
            ("GPT-5.6 Terra", False, False),
            ("GPT-5.6 Luna", False, False),
            ("GPT-6.1 Sol", True, False),
            ("GPT-6.1 Terra", True, False),
            ("GPT-6.2 Astra", True, True),
            ("GPT-6.2 Sol", True, True),
            ("GPT-6.3 Astra", True, True),
        ),
        _TIERS,
        (_SETUP,),
    ),
)


def catalog(
    *,
    provider=None,
    model_version=None,
    product=None,
    access_tier=None,
    path=None,
    as_of=None,
    rules=PUBLISHED,
):
    """Select the last complete snapshot per provider on or before as_of."""
    if as_of is not None:
        _check_date(as_of)
    eligible = []
    latest = {}
    for rule in rules:
        if provider is not None and rule.provider != provider:
            continue
        if rule.checked_on is not None:
            if as_of is not None and rule.checked_on > as_of:
                continue
            latest[rule.provider] = max(rule.checked_on, latest.get(rule.provider, ""))
        eligible.append(rule)

    # Select the snapshot before filtering releases. Otherwise a model removed
    # from the latest table would appear to have its old terms indefinitely.
    filters = {
        "model_version": model_version,
        "product": product,
        "access_tier": access_tier,
        "path": path,
    }
    return tuple(
        dict.fromkeys(
            rule
            for rule in eligible
            if rule.checked_on in (None, latest.get(rule.provider))
            and all(
                value is None or getattr(rule, key) == value
                for key, value in filters.items()
            )
        )
    )


def _check_policy(rule, checks):
    """Resolve unsupported paths and contradictory evidence before applying a rule."""
    # Model access is the first check of every conditional rule.
    if checks and checks[0].otherwise == _STANDARD:
        return _UNKNOWN, "conflicting_rules"
    if rule.provider != "OpenAI":
        return None
    exclusion = _unsupported_path(rule.product, rule.path, rule.access_tier)
    if exclusion:
        return _UNAVAILABLE, exclusion
    if rule.access_tier == "Standard" and rule.safeguards == _REDUCED:
        return _UNKNOWN, "conflicting_rules"
    if not checks:
        return None
    if rule.product == "Responses API" and not _present(rule.program):
        return _UNKNOWN, "missing_evidence"
    if not _valid_openai_program(rule):
        return _UNKNOWN, "conflicting_rules"
    return None


@dataclass(frozen=True)
class _Decision:
    status: str
    reason: str
    required: frozenset[str] = frozenset()


def _decide(evidence, conditions):
    policies = set()
    required = set()
    for rule in evidence:
        checks, fields, fallback = rule._effective_requirements()
        if (
            not _present(rule.source_url)
            or rule.checked_on is None
            or rule.safeguards is None
            or (not checks and rule.safeguards != _UNAVAILABLE)
        ):
            return _Decision(_UNKNOWN, "missing_evidence")
        # Keep each source's study requirements. Inferred prerequisites
        # depend on which grants the study actually reports.
        required.update(fields)
        # An unavoidable fallback replaces the success outcome and prevents
        # the final grant checks. Validate the source's program either way.
        outcome = fallback or (rule.safeguards, rule.reason)
        grants = (
            ()
            if fallback
            else tuple(path for path, (_, grant) in _GRANTS.items() if grant in fields)
        )
        policies.add(
            (rule.program, checks, outcome, grants, _check_policy(rule, checks))
        )
    if len(policies) > 1:
        return _Decision(_UNKNOWN, "conflicting_rules")
    _, checks, outcome, grants, decision = policies.pop()
    if decision is not None:
        return _Decision(*decision)
    outcome = _apply_checks(
        checks,
        conditions,
        outcome,
        remaining={},
        grants=grants,
        conflicting_grant=any(
            conditions._conflicting_grant(path) for path in _grant_paths(required)
        ),
    )
    return _Decision(*outcome, frozenset(required))


def _apply_checks(
    checks, conditions, outcome, *, remaining, grants=(), conflicting_grant=False
):
    """Apply ordered checks, then verify the grants that could pass them."""
    missing = []
    for check in checks:
        # Resolve earlier conditions in order, including request activation.
        if conflicting_grant and check.condition in _SIGN_IN_FIELDS:
            return _UNKNOWN, "conflicting_conditions"
        actual = getattr(conditions, check.condition)
        if actual is None:
            # Only values that passed all earlier checks can reach this one.
            possible, passing = check._narrow(remaining)
            if not passing:
                outcome = check.otherwise, check.condition
                break
            if passing != possible:
                missing.append(check)
                remaining[check.condition] = passing
            continue
        if actual not in check.accepts:
            outcome = check.otherwise, check.condition
            break
    else:
        # Each grant has independent prerequisites. Work back from success
        # so an earlier grant's fallback takes priority. Each tier inherits
        # only the values that passed the explicit checks.
        for path in reversed(grants):
            _, field = _GRANTS[path]
            tiers = remaining.get(field, (getattr(conditions, field),))
            outcomes = [
                _apply_checks(
                    _daybreak_grants(path, tier),
                    conditions,
                    outcome,
                    remaining={**remaining, field: (tier,)},
                )
                for tier in tiers
            ]
            outcome = outcomes[0]
            if any(status != outcome[0] for status, _ in outcomes):
                outcome = _UNKNOWN, field
    # A missing fact matters only if its fallback could change the outcome,
    # whether a later check failed or all the remaining checks passed.
    for pending in missing:
        if pending.otherwise != outcome[0]:
            return _UNKNOWN, pending.condition
    return outcome


def compare(
    conditions,
    *,
    provider=None,
    model_version=None,
    product=None,
    access_tier=None,
    as_of=None,
    rules=PUBLISHED,
):
    """Apply dated policy to supplied facts. Return unknown cases in review."""
    filters = {
        "provider": provider,
        "model_version": model_version,
        "product": product,
        "access_tier": access_tier,
        "as_of": as_of,
    }
    selected = catalog(**filters, path=conditions.path, rules=rules)
    groups = defaultdict(list)
    for rule in selected:
        groups[
            rule.provider, rule.model_version, rule.product, rule.access_tier
        ].append(rule)
    results, review = [], []
    if not groups:
        review.append(
            dict(filters, path=conditions.path, status=_UNKNOWN, reason="missing_rule")
        )
    for evidence in groups.values():
        decision = _decide(evidence, conditions)
        first = evidence[0]
        row = {
            key: getattr(first, key)
            for key in ("provider", "model_version", "product", "access_tier", "path")
        }
        row.update(status=decision.status, reason=decision.reason)
        for key in ("checked_on", "source_url", "program"):
            values = {getattr(r, key) for r in evidence}
            row[key] = values.pop() if len(values) == 1 else None
        (review if decision.status == _UNKNOWN else results).append(row)
    return {
        "filters": filters,
        "conditions": asdict(conditions),
        "rules": [r._observation() for r in selected],
        "results": results,
        "review": review,
    }


def replay(report):
    """Recompute a saved comparison without consulting newer rules or derived rows."""
    return compare(
        Conditions(**report["conditions"]),
        **report["filters"],
        rules=(Rule._from_observation(r) for r in report["rules"]),
    )


def _matches_daybreak_tier(tier, tested):
    """Match the study's tier to the path used for the request."""
    if tier == "Standard":
        return tested.request_enabled is False
    # Older observations can omit activation from the list of checks.
    # Standard safeguards alone cannot tell us whether the request was active.
    if tested.request_enabled is None:
        return False
    if tested.path == "individual":
        return tier == _BLUE and tested.individual_approved is True
    _, grant = _GRANTS[tested.path]
    return getattr(tested, grant) == tier


def _supports_measurement(result, tested, required, *, policy_link=True):
    """Apply the same sign-in checks when linking and replaying a measurement."""
    openai = result.provider == "OpenAI"
    # Third-party studies can cite a source without reporting model access.
    # A recorded denial always contradicts a link.
    if tested.model_access is False or (
        tested.model_access is None and (openai or policy_link)
    ):
        return False
    if not tested._supports_link(required, check_path=openai):
        return False
    if not openai:
        # A third-party citation may use the study's own descriptive label.
        # A policy link also needs a definite outcome.
        return not policy_link or result.safeguards not in (_UNKNOWN, _UNAVAILABLE)
    if result.safeguards not in (_STANDARD, _REDUCED):
        return False
    if _unsupported_path(result.product, tested.path, result.access_tier):
        return False
    # An older citation can omit the program. A contradictory name makes
    # the citation unusable as evidence for this or another measurement.
    if result.program is not None and not _valid_openai_program(result):
        return False
    if result.access_tier not in _TIERS:
        return True
    return _matches_daybreak_tier(result.access_tier, tested) and (
        result.safeguards != _REDUCED or tested.request_enabled is True
    )


def _has_configuration(result):
    """Require the same tested configuration for a new or a replayed link."""
    return all(
        _present(value)
        for value in (
            result.provider,
            result.product,
            result.access_tier,
            result.settings,
            result.safeguards,
        )
    )


def _measurement_policy(result, tested, rules, as_of=None):
    """Check a measurement against the supplied snapshot, including fallbacks."""
    if not _has_configuration(result):
        return None
    evidence = catalog(
        path=tested.path,
        provider=result.provider,
        model_version=result.model_version,
        product=result.product,
        access_tier=result.access_tier,
        as_of=as_of,
        rules=rules,
    )
    if not evidence:
        return None
    decision = _decide(evidence, tested)
    # A definite decision requires all sources to agree on the program.
    program = evidence[0].program
    policy = set(decision.required)
    if result.provider == "OpenAI" and result.access_tier == "Standard":
        # Standard tier matching requires evidence that Daybreak was off.
        policy.add("request_enabled")
    required = policy.union(result._study_requirements())
    if (
        decision.status not in (_STANDARD, _REDUCED)
        or decision.status != result.safeguards
        or (program is not None and not _present(program))
        or (result.program is not None and result.program != program)
        or len({r.source_url for r in evidence}) != 1
        or not _supports_measurement(result, tested, required)
    ):
        return None
    return evidence, policy


def link_result(
    result: "rates.Result", *, tested: Conditions, as_of: str, rules=PUBLISHED
) -> "rates.Result":
    """Keep the study's tested conditions and dated policy on a matching measurement."""
    _check_date(as_of)
    if result.access_rules_url or (
        result.tested is not None and result.tested != tested
    ):
        return result
    match = _measurement_policy(result, tested, rules, as_of)
    if match is None:
        return result
    evidence, policy = match
    # Record what the policy checks even when the study already requires it.
    # Linking can also add a companion field for a study-only declaration.
    study_fields = result._study_requirements()
    added = tested._policy_additions(study_fields, policy)
    return replace(
        result,
        program=evidence[0].program,
        policy_added_program=result.program is None if evidence[0].program else None,
        tested=tested,
        additional_conditions=tuple(study_fields | added),
        policy_conditions=tuple(policy),
        policy_rules=evidence,
        policy_added_conditions=tuple(added) or None,
        access_rules_url=evidence[0].source_url,
    )
