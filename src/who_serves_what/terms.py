"""Look up dated readings of provider terms. No network or inference calls."""

from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import date
from urllib.parse import urlsplit

from ._sources import CollectionError, _instant

__all__ = [
    "PUBLISHED",
    "Check",
    "Clause",
    "Scope",
    "Version",
    "changes",
    "compare",
    "refresh",
    "replay",
]


def _names(*values):
    if any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("Supply nonempty names and descriptions")


def _record(item):
    """Keep tuples of scopes and clauses stable across a JSON round trip."""

    def arrays(fields):
        return {k: list(v) if isinstance(v, tuple) else v for k, v in fields}

    return asdict(item, dict_factory=arrays)


@dataclass(frozen=True)
class Scope:
    """One product and deployment. Explain any uncertainty in scope_note."""

    product: str
    deployment: str
    scope_note: str | None = None

    def __post_init__(self):
        _names(self.product, self.deployment)
        if self.scope_note is not None:
            _names(self.scope_note)

    @property
    def _route(self):
        return self.product, self.deployment


def _validated_scopes(scopes):
    scopes = tuple(scopes)
    if not scopes or any(not isinstance(s, Scope) for s in scopes):
        raise ValueError("Supply product and deployment scopes")
    if len({s._route for s in scopes}) != len(scopes):
        raise ValueError("Duplicate scope")
    return scopes


@dataclass(frozen=True, kw_only=True)
class Clause:
    """Follow one reading by key. Omit scopes to cover the whole document."""

    key: str
    use: str
    action: str
    status: str
    section: str
    conditions: str
    exceptions: str = ""
    scopes: tuple[Scope, ...] | None = None

    def __post_init__(self):
        _names(self.key, self.use, self.action, self.section, self.conditions)
        if not isinstance(self.exceptions, str):
            raise TypeError("Describe exceptions in text")
        if self.status not in ("permitted", "restricted", "silent", "ambiguous"):
            raise ValueError("Unknown clause status")
        if self.scopes is not None:
            scopes = sorted(_validated_scopes(self.scopes), key=lambda s: s._route)
            object.__setattr__(self, "scopes", tuple(scopes))


@dataclass(frozen=True, kw_only=True)
class Version:
    """A complete reading. Set withdrawn only to confirm all tracked clauses are gone."""

    source_url: str
    scopes: tuple[Scope, ...]
    clauses: tuple[Clause, ...]
    revision_date: str | None = None
    effective_date: str | None = None
    withdrawn: bool = False

    def __post_init__(self):
        _names(self.source_url)
        url = urlsplit(self.source_url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError("Supply a source URL")
        for day in (self.revision_date, self.effective_date):
            if day is not None and date.fromisoformat(day).isoformat() != day:
                raise ValueError("Use YYYY-MM-DD for a provider date")
        scopes, clauses = _validated_scopes(self.scopes), tuple(self.clauses)
        empty = len(clauses) == 0
        if self.withdrawn is not empty:
            raise ValueError("Set withdrawn=True only for a confirmed empty reading")
        if any(not isinstance(c, Clause) for c in clauses):
            raise ValueError("Supply the reviewed clauses")
        if any(c.scopes and not set(c.scopes).issubset(scopes) for c in clauses):
            raise ValueError("Use only scopes declared on the document")
        if len({c.key for c in clauses}) != len(clauses):
            raise ValueError("Duplicate clause key")
        object.__setattr__(self, "scopes", scopes)
        object.__setattr__(self, "clauses", clauses)


@dataclass(frozen=True)
class Check:
    """An observation of a named source. None records a failed attempt."""

    source: str
    provider: str
    checked_at: str
    version: Version | None

    def __post_init__(self):
        _names(self.source, self.provider, self.checked_at)
        object.__setattr__(self, "checked_at", _instant(self.checked_at).isoformat())
        if self.version is not None and not isinstance(self.version, Version):
            raise ValueError("Supply a reviewed Version or None")

    @classmethod
    def _restore(cls, row):
        def restore_scopes(item):
            if item.get("scopes") is None:
                return item
            return {**item, "scopes": tuple(Scope(**s) for s in item["scopes"])}

        version = row["version"]
        if version is not None:
            clauses = tuple(Clause(**restore_scopes(c)) for c in version["clauses"])
            version = Version(**{**restore_scopes(version), "clauses": clauses})
        return cls(row["source"], row["provider"], row["checked_at"], version)


_FIREWORKS = (
    Scope("Inference API", "serverless"),
    Scope("Inference API", "dedicated"),
)
_COREWEAVE = (
    Scope("Cloud Platform", "dedicated"),
    Scope(
        "Inference API",
        "serverless",
        "Confirm the agreement for the Forge or W&B account before applying "
        "the Cloud Platform terms to serverless inference.",
    ),
)
_LAW = "Where applicable law bars this restriction."
_CLOUD_TERMS = "https://docs.coreweave.com/policies/terms-of-service"

_CHECKED = "2026-12-24T19:47:30Z"
PUBLISHED = (
    Check(
        "fireworks_terms",
        "Fireworks",
        _CHECKED,
        Version(
            source_url="https://cdn.sanity.io/files/pv37i0yn/production/"
            "60909f1a2f0cae74deb6ba7fc0f6eda8ab3bac4b.pdf",
            revision_date="2026-07-10",
            scopes=_FIREWORKS,
            clauses=(
                Clause(
                    key="access",
                    use="service_access",
                    section="§ 2.1",
                    action="Use the service for personal or internal business purposes",
                    status="permitted",
                    conditions="Follow the terms, documentation, feature limits, and "
                    "applicable subscription requirements.",
                ),
                Clause(
                    key="account",
                    use="account_information",
                    section="§ 1.2(d)",
                    action="Register and maintain an account",
                    status="restricted",
                    conditions="Supply accurate, complete details and keep them current.",
                ),
                Clause(
                    key="identity",
                    use="identity",
                    section="§ 2.2(p)",
                    action="Represent yourself or an affiliation on the service",
                    status="restricted",
                    conditions="No impersonation, false affiliations, or attempts "
                    "to conceal identity.",
                    exceptions=_LAW,
                ),
                Clause(
                    key="automation",
                    use="automated_access",
                    section="§ 2.2(b)",
                    action="Automate access to the service",
                    status="restricted",
                    conditions="Applies above the request volume a human could "
                    "reasonably produce in the same time with a normal browser.",
                    exceptions=_LAW
                    + " Public search engines have revocable permission "
                    "to index public material, excluding caches and archives.",
                ),
                Clause(
                    key="benchmark",
                    use="benchmarking",
                    section="§ 2.2(i)",
                    action="Use or display the service to benchmark or competitively "
                    "analyze the service itself",
                    status="restricted",
                    conditions="Covers the service as the subject of the comparison.",
                    exceptions=_LAW,
                ),
                Clause(
                    key="model",
                    use="model_evaluation",
                    section="§ 2.2(i)",
                    action="Evaluate a model through a live endpoint",
                    status="ambiguous",
                    conditions="Check whether the test also benchmarks the service "
                    "or involves competition with Fireworks.",
                    exceptions=_LAW,
                ),
                Clause(
                    key="scores",
                    use="published_scores",
                    section="§ 2.2(i)",
                    action="Read an independently published model score offline",
                    status="silent",
                    conditions="No use or display of the Fireworks service. Check "
                    "the score publisher's terms separately.",
                ),
                Clause(
                    key="retention",
                    use="data_handling",
                    section="§ 3.6",
                    action="Log content for human review or keep it after delivery",
                    status="restricted",
                    conditions="Fireworks commits to zero retention for inference. "
                    "It may screen content for safety and pledges to exclude it "
                    "from its own model training and service improvements.",
                    exceptions="Legal, service, or support needs. The retention commitment "
                    "excludes features requiring further processing or storage, including "
                    "the Response API, training, fine-tuning, and agents.",
                ),
            ),
        ),
    ),
    Check(
        "coreweave_terms",
        "CoreWeave",
        _CHECKED,
        Version(
            source_url=_CLOUD_TERMS,
            revision_date="2022-06-30",
            scopes=_COREWEAVE,
            clauses=(
                Clause(
                    key="billing",
                    use="account_information",
                    section="Default Payment Terms and Billing",
                    action="Link payment methods to an account",
                    status="restricted",
                    conditions="Provide valid and complete billing details, keep them "
                    "accurate, and promptly report changes.",
                ),
                Clause(
                    key="benchmark",
                    use="benchmarking",
                    section="Rules of Conduct",
                    action="Benchmark the service",
                    status="silent",
                    conditions="No express benchmark grant or prohibition identified "
                    "here. Check the AUP and the terms for any trial or evaluation access.",
                ),
                Clause(
                    key="data",
                    use="data_handling",
                    section="Use of Customer Data",
                    action="CoreWeave processes customer data to deliver the service",
                    status="permitted",
                    conditions="The customer's license to CoreWeave is limited to service "
                    "delivery and subject to the privacy policy.",
                    exceptions="The Rules of Conduct also cover preservation and "
                    "disclosure, including legal requests and support.",
                ),
                Clause(
                    key="reseller",
                    use="resale",
                    section="Service Level Objectives",
                    action="Supply the platform through an authorized reseller",
                    status="restricted",
                    conditions="In an authorized partner or reseller program the partner "
                    "or reseller is the customer under these terms. Check the downstream "
                    "agreement for the end user's obligations.",
                ),
            ),
        ),
    ),
    Check(
        "coreweave_aup",
        "CoreWeave",
        _CHECKED,
        Version(
            source_url=_CLOUD_TERMS + "/acceptable-use-policy",
            revision_date="2021-09-17",
            scopes=_COREWEAVE,
            clauses=(
                Clause(
                    key="identity",
                    use="identity",
                    section="Network Abuse, Withholding Identity",
                    action="Withhold identity or contact information",
                    status="restricted",
                    conditions="Covers intentional concealment, including false routing details.",
                    exceptions="The separate Falsification of Origin rule under Security "
                    "Violations excludes aliases and anonymous remailers from that rule.",
                ),
                Clause(
                    key="automation",
                    use="automated_access",
                    section="Network Abuse, Monitoring or Crawling",
                    action="Monitor, crawl, harvest, or scrape",
                    status="restricted",
                    conditions="Covers disruptive monitoring or crawling and other "
                    "harvesting or scraping of service content.",
                ),
            ),
        ),
    ),
)


def _by_source(history, as_of=None):
    """Keep each source's history independent, including failed attempts."""
    cutoff = _instant(as_of) if as_of is not None else None
    groups = defaultdict(list)
    for check in history:
        if cutoff is not None and _instant(check.checked_at) > cutoff:
            continue
        group = groups[check.source]
        if group and group[0].provider != check.provider:
            raise ValueError("A source cannot change providers")
        group.append(check)
    for group in groups.values():
        group.sort(key=lambda check: check.checked_at)
        if len({c.checked_at for c in group}) != len(group):
            raise ValueError(
                "Supply a distinct check time for each reading of a source"
            )
    return dict(sorted(groups.items()))


def _source(history, source):
    checks = _by_source(history).get(source)
    if not checks:
        raise ValueError("Unknown source")
    return checks


def refresh(history, *, source, checked_at, read):
    """Append a check without mutating history. read() supplies a reviewed Version.

    Return None from read, or raise CollectionError or OSError, when the source
    could not be verified. ValueError and TypeError while reading or validating
    a version also count as failed attempts.
    """
    if not callable(read):
        raise TypeError("Supply a reader for one reviewed document")
    history = tuple(history)
    last = _source(history, source)[-1]
    attempt = replace(last, checked_at=checked_at, version=None)
    if attempt.checked_at <= last.checked_at:
        raise ValueError("Refresh after the last attempt")
    try:
        attempt = replace(attempt, version=read())
    except (OSError, CollectionError, TypeError, ValueError):
        # Keep only the failure time. Reader errors can include private data.
        pass
    return (*history, attempt)


def _verified(checks, *, on=None):
    """Return the last verified reading, optionally excluding future editions."""
    for check in reversed(checks):
        if check.version is None:
            continue
        start = check.version.effective_date
        if on is None or start is None or start <= on:
            return check
    return None


def _scopes(check):
    return [asdict(s) for s in sorted(check.version.scopes, key=lambda s: s._route)]


def changes(history, *, source, since=None):
    """Compare the last two verified versions or start with the one known at since.

    On a failed check, show no removals and flag the comparison as stale.
    """
    checks = _source(history, source)
    latest = checks[-1]
    current = _verified(checks)
    if since is None:
        previous = _verified(checks[:-1])
    else:
        cutoff = _instant(since)
        if cutoff > _instant(latest.checked_at):
            raise ValueError("Start no later than the last check")
        previous = _verified([c for c in checks if _instant(c.checked_at) <= cutoff])
    before = {c.key: c for c in previous.version.clauses} if previous else {}
    after = {c.key: c for c in current.version.clauses} if current else {}
    scope_change = None
    if previous and set(previous.version.scopes) != set(current.version.scopes):
        scope_change = {"before": _scopes(previous), "after": _scopes(current)}
    return {
        "source": source,
        "scope_change": scope_change,
        "previous_at": previous and previous.checked_at,
        "checked_at": current and current.checked_at,
        "attempted_at": latest.checked_at,
        "stale": latest.version is None,
        "added": [_record(after[k]) for k in sorted(after.keys() - before.keys())],
        "removed": [_record(before[k]) for k in sorted(before.keys() - after.keys())],
        "changed": [
            {"before": _record(before[k]), "after": _record(after[k])}
            for k in sorted(before.keys() & after.keys())
            if before[k] != after[k]
        ],
    }


def _match(editions, route, use):
    """Prefer a current clause, then a pending one. Retain gaps for stale checks."""
    gap = None
    for check in editions:
        for scope in check.version.scopes:
            if scope._route != route:
                continue
            clauses = [
                c
                for c in check.version.clauses
                if c.use == use and (c.scopes is None or scope in c.scopes)
            ]
            if clauses:
                return check, scope, clauses
            if gap is None:
                gap = check, scope, []
    return gap


def _evidence(checks, product, deployment, use, day):
    """Keep gaps visible even if another document addresses the same use."""
    readings, rows = [], []
    query = {"product": product, "deployment": deployment, "use": use}
    for group in checks:
        last = group[-1]
        known = _verified(group)
        if not known:
            readings.append(last)
            rows.append(dict(query, source=last.source, attempted_at=last.checked_at))
            continue
        # Choose editions before filtering so a deleted rule cannot reappear.
        current = _verified(group, on=day)
        editions = [known]
        if current is not None and current is not known:
            editions.insert(0, current)
        match = _match(editions, (product, deployment), use)
        if match is None:
            continue
        verified, scope, matches = match
        version = verified.version
        readings.extend(editions)
        if last.version is None:
            readings.append(last)
        evidence = {
            **asdict(scope),
            "source": verified.source,
            "source_url": version.source_url,
            "revision_date": version.revision_date,
            "effective_date": version.effective_date,
            "checked_at": verified.checked_at,
            "attempted_at": last.checked_at,
            "stale": last.version is None,
        }
        if not matches and last.version is None:
            rows.append(dict(evidence, use=use))
        rows.extend({**evidence, **_record(c)} for c in matches)
    return readings, rows or [query]


def _reason(row, unresolved, day):
    if "status" in row and row["effective_date"] and row["effective_date"] > day:
        return "not_yet_effective"
    if row.get("stale"):
        return "stale"
    if "status" not in row:
        return "missing"
    if unresolved or row["scope_note"]:
        return "scope"
    if row["status"] == "ambiguous":
        return "ambiguous"
    return None


def compare(
    provider,
    *,
    product,
    deployment,
    use,
    intermediary=None,
    governing=None,
    as_of=None,
    history=PUBLISHED,
):
    """Look up a use on a direct or mediated route at a given instant.

    Use checks through as_of, defaulting to the latest check in history.
    Compare effective dates against the UTC day of that instant.

    For a mediated route, governing names the parties whose terms the caller
    has verified apply. Omit it to review both. A result describes a clause,
    including any conditions and exceptions. It never authorizes a request.
    """
    _names(provider, product, deployment, use)
    parties = {provider: "host"}
    if intermediary is not None:
        _names(intermediary)
        if intermediary == provider:
            raise ValueError("Supply a distinct intermediary")
        parties[intermediary] = "intermediary"
    if governing is not None:
        if isinstance(governing, str):
            governing = [governing]
        governing = sorted(set(governing))
        if not governing or not set(governing).issubset(parties):
            raise ValueError("Name one or both parties to the route")
    groups = _by_source(history, as_of)
    if as_of is None:
        # Replay may omit the source that supplied the most recent check.
        as_of = max((g[-1].checked_at for g in groups.values()), default=None)
    day = _instant(as_of).date().isoformat() if as_of is not None else None
    filters = {
        "provider": provider,
        "product": product,
        "deployment": deployment,
        "use": use,
        "intermediary": intermediary,
        "governing": governing,
        "as_of": as_of,
    }
    report = {"filters": filters, "checks": [], "results": [], "review": []}
    for name, role in parties.items():
        if governing is not None and name not in governing:
            continue
        checks = (group for group in groups.values() if group[0].provider == name)
        readings, rows = _evidence(checks, product, deployment, use, day)
        report["checks"].extend(_record(c) for c in readings)
        for row in rows:
            reason = _reason(row, intermediary is not None and governing is None, day)
            item = dict(row, provider=name, role=role)
            if reason:
                report["review"].append(dict(item, reason=reason))
            else:
                report["results"].append(item)
    # A clause cannot settle the route if another governing document is
    # missing, uncertain, or inconsistent with it.
    results = report["results"]
    if report["review"] or len({r["status"] for r in results}) > 1:
        reason = "incomplete" if report["review"] else "conflict"
        report["review"].extend(dict(r, reason=reason) for r in results)
        results.clear()
    return report


def replay(report):
    """Recompute a JSON comparison using only its saved checks and filters."""
    checks = (Check._restore(row) for row in report["checks"])
    return compare(**report["filters"], history=checks)
