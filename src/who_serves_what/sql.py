"""Query evaluations, host routes, and offline provider comparisons with SQLite."""

import json
import sqlite3
from collections.abc import Mapping
from contextlib import closing, contextmanager
from copy import deepcopy
from fractions import Fraction

from . import access, plans, pricing, providers, rankings, terms

__all__ = ["snapshot"]


_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE evaluations (
    evaluation_id INTEGER PRIMARY KEY,
    view TEXT, task TEXT, scope TEXT, benchmark TEXT, version TEXT,
    test TEXT, metric TEXT, credit TEXT, settings TEXT, unit TEXT,
    higher_is_better INTEGER, display_places INTEGER, source_date TEXT, source_url TEXT
);
CREATE VIEW catalog AS
    SELECT view, task, scope, benchmark, version, min(evaluation_id) AS first_evaluation
    FROM evaluations GROUP BY view, task, scope, benchmark, version;
CREATE TABLE results (
    result_id INTEGER PRIMARY KEY,
    evaluation_id INTEGER NOT NULL REFERENCES evaluations,
    model_version TEXT, agent TEXT,
    score_low TEXT COLLATE rational, score_high TEXT COLLATE rational, reason TEXT
);
CREATE TABLE participants (
    result_id INTEGER PRIMARY KEY REFERENCES results,
    source TEXT, report_id TEXT, source_snapshot TEXT, kind TEXT,
    name TEXT, participant_version TEXT, configuration TEXT, reference INTEGER
);
CREATE TABLE observations (
    result_id INTEGER NOT NULL REFERENCES results, ordinal INTEGER NOT NULL,
    score_json TEXT, evidence_json TEXT,
    PRIMARY KEY (result_id, ordinal)
);
CREATE TABLE hosts (
    host TEXT PRIMARY KEY NOT NULL, checked_at TEXT, sources_json TEXT
);
CREATE TABLE aliases (
    result_id INTEGER NOT NULL REFERENCES results, host TEXT NOT NULL, base_id TEXT NOT NULL,
    PRIMARY KEY (result_id, host, base_id)
);
CREATE TABLE requirements (target TEXT PRIMARY KEY NOT NULL, rank INTEGER NOT NULL);
CREATE TABLE routes (
    route_id INTEGER PRIMARY KEY,
    host TEXT NOT NULL REFERENCES hosts, base_id TEXT NOT NULL, deployment TEXT NOT NULL,
    listed INTEGER NOT NULL, status TEXT, reason TEXT, target TEXT,
    UNIQUE (host, base_id, deployment)
);
CREATE TABLE offerings (
    offering_id INTEGER PRIMARY KEY, route_id INTEGER NOT NULL REFERENCES routes,
    adapter_support TEXT, min_rank INTEGER, max_rank INTEGER, default_max_rank INTEGER,
    evidence_json TEXT
);
CREATE TABLE targets (
    offering_id INTEGER NOT NULL REFERENCES offerings,
    target TEXT NOT NULL, support TEXT, PRIMARY KEY (offering_id, target)
);
CREATE TABLE reviews (
    route_id INTEGER NOT NULL REFERENCES routes, ordinal INTEGER NOT NULL,
    reason TEXT, evidence_json TEXT, PRIMARY KEY (route_id, ordinal)
);
CREATE TABLE matches (
    result_id INTEGER NOT NULL REFERENCES results,
    route_id INTEGER NOT NULL REFERENCES routes, PRIMARY KEY (result_id, route_id)
);
CREATE TABLE unmatched (
    evaluation_id INTEGER NOT NULL REFERENCES evaluations,
    route_id INTEGER NOT NULL REFERENCES routes, reason TEXT,
    PRIMARY KEY (evaluation_id, route_id)
);
CREATE VIEW eligible_offerings AS
    SELECT result_id, route_id, host, base_id, deployment
    FROM matches JOIN routes USING (route_id) WHERE status = 'eligible';

CREATE TABLE api_comparisons (
    comparison TEXT NOT NULL PRIMARY KEY, model_version TEXT, currency TEXT,
    geography TEXT, tier TEXT, max_batch_hours INTEGER
);
CREATE TABLE api_requests (
    request_id INTEGER PRIMARY KEY, comparison TEXT NOT NULL REFERENCES api_comparisons,
    ordinal INTEGER, input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER,
    cache_write INTEGER, reasoning INTEGER, UNIQUE (comparison, ordinal)
);
CREATE TABLE api_prices (
    price_id INTEGER PRIMARY KEY, comparison TEXT NOT NULL REFERENCES api_comparisons,
    model_version TEXT, provider TEXT, provider_id TEXT, geography TEXT, tier TEXT,
    channel TEXT, outcome TEXT, reason TEXT, position INTEGER, total TEXT COLLATE rational
);
CREATE TABLE api_quotes (
    quote_id INTEGER PRIMARY KEY, price_id INTEGER NOT NULL REFERENCES api_prices,
    source_url TEXT, retrieved_at TEXT, effective_on TEXT, delivery_url TEXT,
    currency TEXT, per_tokens INTEGER, batch_hours INTEGER, threshold INTEGER,
    boundary TEXT, whole_request INTEGER, evidence_json TEXT
);
CREATE TABLE api_rates (
    quote_id INTEGER NOT NULL REFERENCES api_quotes, band TEXT NOT NULL,
    uncached TEXT COLLATE rational, cache_read TEXT COLLATE rational,
    cache_write TEXT COLLATE rational, output TEXT COLLATE rational, fee TEXT COLLATE rational,
    PRIMARY KEY (quote_id, band)
);
CREATE TABLE api_bills (
    price_id INTEGER NOT NULL REFERENCES api_prices,
    request_id INTEGER NOT NULL REFERENCES api_requests, band TEXT, reason TEXT,
    uncached TEXT COLLATE rational, cache_read TEXT COLLATE rational,
    cache_write TEXT COLLATE rational, output TEXT COLLATE rational, fee TEXT COLLATE rational,
    total TEXT COLLATE rational, PRIMARY KEY (price_id, request_id)
);

CREATE TABLE workloads (
    comparison TEXT NOT NULL PRIMARY KEY, model_version TEXT, deployment TEXT,
    adapter_version TEXT, input_tokens INTEGER, output_tokens INTEGER, settings TEXT,
    concurrency INTEGER, currency TEXT, latency_statistic TEXT, throughput_statistic TEXT
);
CREATE TABLE workload_routes (
    comparison TEXT NOT NULL REFERENCES workloads, route_id INTEGER NOT NULL REFERENCES routes,
    status TEXT, reason TEXT, PRIMARY KEY (comparison, route_id)
);
CREATE TABLE workload_metrics (
    comparison TEXT NOT NULL, route_id INTEGER NOT NULL, metric TEXT NOT NULL,
    outcome TEXT, reason TEXT, unit TEXT, statistic TEXT, higher_is_better INTEGER,
    score_low TEXT COLLATE rational, score_high TEXT COLLATE rational,
    position INTEGER, position_low INTEGER, position_high INTEGER,
    source_date TEXT, source_url TEXT, reported_adapter TEXT,
    evidence_json TEXT, calculation_json TEXT, PRIMARY KEY (comparison, route_id, metric),
    FOREIGN KEY (comparison, route_id) REFERENCES workload_routes
);
CREATE VIEW workload_matches AS
    SELECT wr.comparison, m.result_id, wr.route_id
    FROM workload_routes AS wr JOIN workloads AS w USING (comparison)
    JOIN eligible_offerings AS m USING (route_id)
    JOIN results AS r ON r.result_id = m.result_id AND r.model_version = w.model_version
    WHERE wr.status = 'eligible';

CREATE TABLE plan_queries (
    comparison TEXT NOT NULL PRIMARY KEY, provider TEXT, product TEXT, access TEXT,
    model_version TEXT, endpoint TEXT, features_json TEXT, requests INTEGER, as_of TEXT
);
CREATE TABLE plans (
    plan_id INTEGER PRIMARY KEY, comparison TEXT NOT NULL REFERENCES plan_queries,
    provider TEXT, product TEXT, name TEXT, outcome TEXT, reason TEXT, access TEXT,
    billing TEXT, eligibility TEXT, request_limit INTEGER, reset TEXT, at_limit TEXT,
    quota_note TEXT, expires_on TEXT, UNIQUE (comparison, provider, product, name)
);
CREATE TABLE plan_sources (
    plan_id INTEGER NOT NULL REFERENCES plans, ordinal INTEGER NOT NULL, source_url TEXT,
    checked_on TEXT, references_json TEXT, observation_json TEXT, PRIMARY KEY (plan_id, ordinal)
);
CREATE TABLE plan_offers (
    offer_id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES plans,
    model_version TEXT, endpoint TEXT
);
CREATE TABLE plan_features (
    offer_id INTEGER NOT NULL REFERENCES plan_offers, feature TEXT NOT NULL,
    PRIMARY KEY (offer_id, feature)
);

CREATE TABLE access_queries (
    comparison TEXT NOT NULL PRIMARY KEY, provider TEXT, product TEXT,
    model_version TEXT, access_tier TEXT, path TEXT, as_of TEXT
);
CREATE TABLE access_conditions (
    comparison TEXT NOT NULL REFERENCES access_queries, condition TEXT NOT NULL,
    value, PRIMARY KEY (comparison, condition)
);
CREATE TABLE access_decisions (
    decision_id INTEGER PRIMARY KEY, comparison TEXT NOT NULL REFERENCES access_queries,
    provider TEXT, product TEXT, model_version TEXT, access_tier TEXT, path TEXT,
    outcome TEXT, status TEXT, reason TEXT, program TEXT, checked_on TEXT, source_url TEXT
);
CREATE TABLE access_rules (
    rule_id INTEGER PRIMARY KEY, decision_id INTEGER NOT NULL REFERENCES access_decisions,
    program TEXT, safeguards TEXT, reason TEXT, checked_on TEXT,
    source_url TEXT, references_json TEXT
);
CREATE TABLE access_requirements (
    rule_id INTEGER NOT NULL REFERENCES access_rules, ordinal INTEGER NOT NULL,
    condition TEXT, accepts_json TEXT, otherwise TEXT, PRIMARY KEY (rule_id, ordinal)
);

CREATE TABLE term_queries (
    comparison TEXT NOT NULL PRIMARY KEY, provider TEXT, product TEXT, deployment TEXT,
    use TEXT, intermediary TEXT, governing_json TEXT, as_of TEXT
);
CREATE TABLE term_checks (
    comparison TEXT NOT NULL REFERENCES term_queries, source TEXT NOT NULL,
    checked_at TEXT NOT NULL, provider TEXT, version_json TEXT,
    PRIMARY KEY (comparison, source, checked_at)
);
CREATE TABLE terms (
    term_id INTEGER PRIMARY KEY, comparison TEXT NOT NULL REFERENCES term_queries,
    provider TEXT, role TEXT, product TEXT, deployment TEXT, use TEXT,
    action TEXT, clause_key TEXT, outcome TEXT, status TEXT, reason TEXT, scope_note TEXT,
    section TEXT, conditions TEXT, exceptions TEXT, source TEXT, source_url TEXT,
    revision_date TEXT, effective_date TEXT, checked_at TEXT, attempted_at TEXT, stale INTEGER,
    FOREIGN KEY (comparison, source, checked_at) REFERENCES term_checks
);
"""


def _rational(a, b):
    left, right = Fraction(a), Fraction(b)
    return (left > right) - (left < right)


def _json(value):
    return None if value is None else json.dumps(value, allow_nan=False)


def _amount(value):
    """Store the exact amount or endpoint, even when it exceeds SQLite's integer range."""
    if value is None:
        return None
    return str(Fraction(*value) if isinstance(value, list) else Fraction(value))


def _insert(db, table, row=None, columns="", **values):
    """Bind report values using only the table and column names declared here."""
    for column in columns.split():
        values[column] = row.get(column)
    names = ", ".join(values)
    placeholders = ", ".join("?" for _ in values)
    return db.execute(
        f"INSERT INTO {table} ({names}) VALUES ({placeholders})", tuple(values.values())
    ).lastrowid


def _outcomes(report, *groups):
    for group in groups:
        for row in report[group]:
            yield group, row


def _charges(values):
    return {
        name: _amount(values.get(name))
        for name in ("uncached", "cache_read", "cache_write", "output", "fee")
    }


def _pricing(db, name, options):
    """Keep each complete schedule and the bill for each individual prompt."""
    report = pricing.compare(**options)
    _insert(
        db,
        "api_comparisons",
        report,
        "model_version currency geography tier max_batch_hours",
        comparison=name,
    )
    requests = [
        _insert(
            db,
            "api_requests",
            request,
            "input_tokens output_tokens cache_read cache_write reasoning",
            comparison=name,
            ordinal=i,
        )
        for i, request in enumerate(report["requests"])
    ]
    for outcome, row in _outcomes(report, "ranked", "unranked", "excluded"):
        price = _insert(
            db,
            "api_prices",
            row["offer"],
            "model_version provider provider_id geography tier channel",
            comparison=name,
            outcome=outcome,
            reason=row.get("reason"),
            position=row["position"],
            total=_amount(row["total"]),
        )
        for quote in row["quotes"] if "quotes" in row else [row["quote"]]:
            key = _insert(
                db,
                "api_quotes",
                quote,
                "source_url retrieved_at effective_on delivery_url currency per_tokens "
                "batch_hours threshold boundary whole_request",
                price_id=price,
                evidence_json=_json(quote),
            )
            for band in ("short", "long"):
                if quote[band] is not None:
                    _insert(
                        db,
                        "api_rates",
                        quote_id=key,
                        band="flat" if quote["threshold"] is None else band,
                        **_charges(quote[band]),
                    )
        if "requests" in row:
            for request, bill in zip(requests, row["requests"], strict=True):
                _insert(
                    db,
                    "api_bills",
                    bill,
                    "band reason",
                    price_id=price,
                    request_id=request,
                    total=_amount(bill["total"]),
                    **_charges(bill.get("costs", {})),
                )


def _workload(db, name, options, routes, reports, rank, targets):
    """Use the same reports and adapter constraints for every named workload."""
    report = providers.compare(**options, reports=reports, rank=rank, targets=targets)
    _insert(
        db,
        "workloads",
        report["workload"],
        "input_tokens output_tokens settings concurrency",
        comparison=name,
        model_version=report["model_version"],
        deployment=report["deployment"],
        adapter_version=report["adapter_version"],
        currency=report["cost"]["unit"],
        latency_statistic=report["latency"]["statistic"],
        throughput_statistic=report["throughput"]["statistic"],
    )
    # Several review items or excluded observations can concern one route.
    # Its complete source records remain in reviews and offerings.
    seen = set()
    for status, row in _outcomes(report, "eligible", "review", "excluded"):
        route = _route_id(routes, row)
        if route not in seen:
            _insert(
                db,
                "workload_routes",
                row,
                "reason",
                comparison=name,
                route_id=route,
                status=status,
            )
            seen.add(route)
    for metric in ("cost", "latency", "throughput"):
        board = report[metric]
        for outcome, row in _outcomes(board, "ranked", "unranked"):
            low, high = row["score_bounds"] or (None, None)
            best, worst = row["position_bounds"] or (None, None)
            evidence = row.get("evidence", {})
            _insert(
                db,
                "workload_metrics",
                board,
                "unit statistic higher_is_better",
                comparison=name,
                route_id=_route_id(routes, row),
                metric=metric,
                outcome=outcome,
                reason=row.get("reason"),
                position=row["position"],
                position_low=best,
                position_high=worst,
                score_low=_amount(low),
                score_high=_amount(high),
                source_date=evidence.get("source_date"),
                source_url=evidence.get("source_url"),
                reported_adapter=evidence.get("adapter_version"),
                evidence_json=_json(row.get("evidence")),
                calculation_json=_json(row.get("calculation")),
            )


def _routes(db, reports, rank, targets):
    """Retain conflicting evidence and resolve each route once across evaluations."""
    routes_by_key, listed = {}, {}
    for host, report in reports.items():
        routes, _ = providers._routes(host, report)
        db.execute(
            "INSERT INTO hosts VALUES (?, ?, ?)",
            (host, report.get("checked_at"), _json(report.get("sources"))),
        )
        for (base, deployment), (offers, pending) in routes.items():
            providers._validate_route(base, deployment)
            status, decisions = providers._decision(offers, pending, rank, targets)
            decision = decisions[0]
            route = db.execute(
                "INSERT INTO routes VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)",
                (
                    host,
                    base,
                    deployment,
                    bool(offers),
                    status,
                    decision.get("reason"),
                    decision.get("target"),
                ),
            ).lastrowid
            routes_by_key[host, base, deployment] = route
            if offers:
                listed[host, base, deployment] = route
            for offer in offers:
                item = db.execute(
                    "INSERT INTO offerings VALUES (NULL, ?, ?, ?, ?, ?, ?)",
                    (
                        route,
                        offer.get("adapter_support"),
                        offer.get("min_rank"),
                        offer.get("max_rank"),
                        offer.get("default_max_rank"),
                        _json(offer),
                    ),
                ).lastrowid
                db.executemany(
                    "INSERT INTO targets VALUES (?, ?, ?)",
                    ((item, k, v) for k, v in (offer.get("targets") or {}).items()),
                )
            db.executemany(
                "INSERT INTO reviews VALUES (?, ?, ?, ?)",
                (
                    (route, i, item.get("reason"), _json(item))
                    for i, item in enumerate(pending)
                ),
            )
    return routes_by_key, listed


def _plans(db, name, options):
    """Keep conflicting readings separate from offers that can be selected."""
    query = dict(options)
    if query.get("as_of") is None:
        query["as_of"] = plans.utc_now()[:10]
    query["features"] = plans._names(query.get("features", ()))
    report = plans.catalog(**query)
    _insert(
        db,
        "plan_queries",
        query,
        "provider product access model_version endpoint requests as_of",
        comparison=name,
        features_json=_json(query["features"]),
    )
    report["providers"] = [
        row for group in report["providers"].values() for row in group
    ]
    for outcome, row in _outcomes(report, "providers", "review", "excluded"):
        plan = _insert(
            db,
            "plans",
            row,
            "provider product name reason access billing eligibility "
            "request_limit reset at_limit quota_note expires_on",
            comparison=name,
            outcome=outcome,
        )
        for i, source in enumerate(row.get("evidence", row.get("observations", ()))):
            _insert(
                db,
                "plan_sources",
                source,
                "source_url checked_on",
                plan_id=plan,
                ordinal=i,
                references_json=_json(source["references"]),
                observation_json=_json(source) if "observations" in row else None,
            )
        for offer in row.get("offers", ()):
            key = _insert(
                db, "plan_offers", offer, "model_version endpoint", plan_id=plan
            )
            db.executemany(
                "INSERT INTO plan_features VALUES (?, ?)",
                ((key, feature) for feature in offer["features"]),
            )


def _access(db, name, options):
    """Link each decision to the ordered rules for its exact configuration."""
    report = access.compare(**options)
    facts = report["conditions"]
    _insert(
        db,
        "access_queries",
        report["filters"],
        "provider product model_version access_tier as_of",
        comparison=name,
        path=facts["path"],
    )
    db.executemany(
        "INSERT INTO access_conditions VALUES (?, ?, ?)",
        ((name, k, v) for k, v in facts.items() if k != "path"),
    )
    fields = "provider product model_version access_tier path"
    decisions = {}
    for outcome, row in _outcomes(report, "results", "review"):
        key = tuple(row.get(field) for field in fields.split())
        decisions[key] = _insert(
            db,
            "access_decisions",
            row,
            fields + " status reason program checked_on source_url",
            comparison=name,
            outcome=outcome,
        )
    for rule in report["rules"]:
        key = tuple(rule[field] for field in fields.split())
        rule_id = _insert(
            db,
            "access_rules",
            rule,
            "program safeguards reason checked_on source_url",
            decision_id=decisions[key],
            references_json=_json(rule["references"]),
        )
        for i, requirement in enumerate(rule["requirements"]):
            _insert(
                db,
                "access_requirements",
                requirement,
                "condition otherwise",
                rule_id=rule_id,
                ordinal=i,
                accepts_json=_json(requirement["accepts"]),
            )


def _terms(db, name, options):
    """Retain the requested route and each party's evidence and disposition."""
    report = terms.compare(**options)
    _insert(
        db,
        "term_queries",
        report["filters"],
        "provider product deployment use intermediary as_of",
        comparison=name,
        governing_json=_json(report["filters"]["governing"]),
    )
    for check in report["checks"]:
        _insert(
            db,
            "term_checks",
            check,
            "source provider checked_at",
            comparison=name,
            version_json=_json(check["version"]),
        )
    for outcome, row in _outcomes(report, "results", "review"):
        _insert(
            db,
            "terms",
            row,
            "provider role product deployment use action status reason scope_note "
            "section conditions exceptions source source_url revision_date effective_date "
            "checked_at attempted_at stale",
            comparison=name,
            outcome=outcome,
            clause_key=row.get("key"),
        )


def _cases(cases):
    if cases is None:
        return
    if not isinstance(cases, Mapping):
        raise TypeError("Use a mapping from comparison names to keyword arguments")
    for name, options in cases.items():
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(options, Mapping)
        ):
            raise ValueError(
                "Supply a nonempty comparison name and a mapping of arguments"
            )
        yield name, options


def _route_id(listed, host):
    return listed[host["host"], host["base_id"], host["deployment"]]


def _result(db, evaluation_id, row, observations):
    low, high = map(str, row["score_bounds"]) if row["score_bounds"] else (None, None)
    result_id = db.execute(
        "INSERT INTO results VALUES (NULL, ?, ?, ?, ?, ?, ?)",
        (
            evaluation_id,
            row["model_version"],
            row["agent"],
            low,
            high,
            row.get("reason"),
        ),
    ).lastrowid
    if "participant" in row:
        db.execute(
            "INSERT INTO participants VALUES (:result_id, :source, :report_id, "
            ":source_snapshot, :kind, :name, :version, :configuration, :reference)",
            dict(row["participant"], result_id=result_id),
        )
    db.executemany(
        "INSERT INTO aliases VALUES (?, ?, ?)",
        {
            (result_id, host, base)
            for item in observations
            for host, base in item.base_ids
        },
    )
    db.executemany(
        "INSERT INTO observations VALUES (?, ?, ?, ?)",
        (
            (
                result_id,
                i,
                _json(rankings._reported_value(item.score)),
                _json(item.evidence),
            )
            for i, item in enumerate(observations)
        ),
    )
    return result_id


class _Snapshot:
    def __init__(self, db, selected, listed):
        self.db = db
        self._boards = []
        self._matches = {}
        offers = sorted(listed)
        for (group, suite, *_), evaluation in selected.items():
            meta, entries, unmatched = rankings._prepare(
                group, suite, evaluation, offers, restricted=False
            )
            evaluation_id = db.execute(
                "INSERT INTO evaluations VALUES (NULL, :view, :task, :scope, "
                ":benchmark, :version, :test, :metric, :credit, :settings, :unit, "
                ":higher_is_better, :display_places, :source_date, :source_url)",
                {"task": None, "scope": None, "test": None, "metric": None, **meta},
            ).lastrowid
            db.executemany(
                "INSERT INTO unmatched VALUES (?, ?, ?)",
                (
                    (evaluation_id, _route_id(listed, row["hosts"][0]), row["reason"])
                    for row in unmatched
                ),
            )
            rows = {}
            for row, observations in entries:
                result_id = _result(db, evaluation_id, row, observations)
                rows[result_id] = row
                matches = {_route_id(listed, host): host for host in row["hosts"]}
                self._matches[result_id] = matches
                db.executemany(
                    "INSERT INTO matches VALUES (?, ?)",
                    ((result_id, route_id) for route_id in matches),
                )
            self._boards.append((meta, rows))

    def leaderboards(self, query, parameters=()):
        """
        Rank selected result IDs independently within each evaluation.

        Select result_id alone for scores or include route_id to retain the
        selected matches. A left join can supply NULL for an absent route.
        Repeated rows never add votes. Bind values as in sqlite3.execute.
        """
        cursor = self.db.execute(query, parameters)
        fields = tuple(col[0] for col in cursor.description or ())
        if fields not in (("result_id",), ("result_id", "route_id")):
            raise ValueError("Select result_id and optionally route_id in that order")
        selected = {}
        for result_id, *route in cursor:
            if type(result_id) is not int or result_id not in self._matches:
                raise ValueError("Unknown result_id in this snapshot")
            matches = selected.setdefault(result_id, set())
            if route and route[0] is not None:
                route_id = route[0]
                if (
                    type(route_id) is not int
                    or route_id not in self._matches[result_id]
                ):
                    raise ValueError(
                        "The route_id does not match the selected result_id"
                    )
                matches.add(route_id)

        boards = []
        for meta, rows in self._boards:
            competitors = []
            for result_id, row in rows.items():
                if result_id in selected:
                    hosts = [
                        host
                        for key, host in self._matches[result_id].items()
                        if key in selected[result_id]
                    ]
                    competitors.append(deepcopy(dict(row, hosts=hosts)))
            boards.append(rankings._finish(meta, competitors, []))
        return boards


@contextmanager
def snapshot(
    *,
    reports=None,
    rank=None,
    targets=None,
    pricing=None,
    workloads=None,
    plans=None,
    access=None,
    terms=None,
    **selection,
):
    """
    Open an in-memory SQLite snapshot for trusted local queries.

    Pass view, task or scope, benchmark, version, test, metric, evaluations,
    and catalog by keyword as for rankings.leaderboards. Pass host reports
    by name as for providers.compare. Select hosts and deployments in SQL.
    Supply rank and targets together to check support for an adapter shape.

    Each optional comparison maps names to keyword arguments for pricing.compare,
    providers.compare (workloads), plans.catalog, access.compare, or terms.compare.
    Workloads share this snapshot's reports, rank, and targets.

    Use the snapshot's db connection for SQL and its leaderboards method
    to rank a query's results. Close the connection on context exit.
    """
    if (rank is None) != (targets is None):
        raise ValueError("Supply rank and targets together")
    if rank is not None:
        targets = providers._shape(rank, targets)
    reports = reports or {}
    if workloads:
        if rank is None:
            raise ValueError("Supply rank and targets for workload comparisons")
        # A caller may stream listings. All comparisons must see the same records.
        reports = {
            host: dict(
                report,
                offerings=tuple(report["offerings"]),
                review=tuple(report.get("review", ())),
            )
            for host, report in reports.items()
        }
    selected = rankings._selection(**selection)
    with closing(sqlite3.connect(":memory:")) as db:
        db.create_collation("rational", _rational)
        db.executescript(_SCHEMA)
        with db:
            if rank is not None:
                db.executemany(
                    "INSERT INTO requirements VALUES (?, ?)",
                    ((target, rank) for target in targets),
                )
            routes, listed = _routes(db, reports, rank, targets)
            result = _Snapshot(db, selected, listed)
            for cases, load in (
                (pricing, _pricing),
                (plans, _plans),
                (access, _access),
                (terms, _terms),
            ):
                for name, options in _cases(cases):
                    load(db, name, options)
            for name, options in _cases(workloads):
                _workload(db, name, options, routes, reports, rank, targets)
        db.execute("PRAGMA query_only = ON")
        yield result
