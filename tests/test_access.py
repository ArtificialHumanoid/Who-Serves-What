"""Compare dated access rules offline and keep measured outcomes independent."""

import json
import unittest
from dataclasses import asdict, replace
from itertools import combinations, permutations
from typing import get_type_hints
from unittest.mock import patch

from who_serves_what import access, rates

BLUE = "Daybreak Blue"
RED = "Daybreak Red"
ISSUE_DATE = "2026-12-16"
CHECKED = "2026-12-22"
CODEX = {"provider": "OpenAI", "product": "Codex", "access_tier": BLUE}
API = dict(CODEX, product="Responses API")
WORKSPACE = access.Conditions(
    path="workspace",
    model_access=True,
    workspace_approval=BLUE,
    user_tier=BLUE,
    request_enabled=True,
)
PROJECT = access.Conditions(
    path="project",
    model_access=True,
    organization_approval=BLUE,
    named_project=True,
    project_tier=BLUE,
    request_enabled=True,
)
PERSON = access.Conditions(
    path="individual", model_access=True, individual_approved=True, request_enabled=True
)


def compare(conditions=WORKSPACE, **changes):
    return access.compare(
        conditions, **{**CODEX, "model_version": "GPT-6 Sol", **changes}
    )


def only(report, section="results"):
    (row,) = report[section]
    return row


class AccessTests(unittest.TestCase):
    def test_blue_only_and_red_workspace_change_on_the_issue_date(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
            report = access.compare(WORKSPACE, as_of=ISSUE_DATE, **CODEX)
        self.assertFalse(report["review"])
        self.assertEqual(
            {row["model_version"]: row["status"] for row in report["results"]},
            {
                "GPT-6 Sol": "reduced_refusals",
                "GPT-6 Luna": "reduced_refusals",
                "GPT-6 Astra": "standard_safeguards",
            },
        )
        for row in report["results"]:
            self.assertEqual(row["checked_on"], ISSUE_DATE)
            self.assertIn("help.openai.com", row["source_url"])
        for tier, expected in (
            (BLUE, "standard_safeguards"),
            (RED, "reduced_refusals"),
        ):
            result = only(
                compare(
                    replace(WORKSPACE, workspace_approval=tier),
                    model_version="GPT-6 Astra",
                    as_of=ISSUE_DATE,
                )
            )
            self.assertEqual(result["status"], expected)
            if tier == BLUE:
                self.assertEqual(result["reason"], "workspace_approval")

    def test_shared_responses_program_does_not_determine_approval(self):
        report = access.compare(PROJECT, as_of=ISSUE_DATE, **API)
        rows = {r["model_version"]: r for r in report["results"]}
        for model in ("GPT-6 Sol", "GPT-6 Astra"):
            self.assertEqual(rows[model]["program"], "daybreak_blue")
            self.assertIn("developers.openai.com", rows[model]["source_url"])
        self.assertEqual(rows["GPT-6 Sol"]["status"], "reduced_refusals")
        self.assertEqual(rows["GPT-6 Astra"]["status"], "standard_safeguards")
        self.assertEqual(rows["GPT-6 Astra"]["reason"], "organization_approval")
        red = replace(PROJECT, organization_approval=RED)
        self.assertEqual(
            only(compare(red, model_version="GPT-6 Astra", **API))["status"],
            "reduced_refusals",
        )

    def test_individual_approval_never_grants_key_based_access(self):
        self.assertEqual(only(compare(PERSON))["status"], "reduced_refusals")
        self.assertEqual(
            only(compare(PERSON, model_version="GPT-6 Astra"))["status"],
            "standard_safeguards",
        )
        self.assertEqual(only(compare(PERSON, **API))["status"], "unavailable")
        no_org = replace(
            PROJECT,
            individual_approved=True,
            organization_approval="Standard",
            project_tier="Standard",
        )
        for product in ("Codex", "Responses API"):
            row = only(compare(no_org, product=product))
            self.assertEqual(row["status"], "unavailable")
            self.assertEqual(row["reason"], "organization_approval")
        self.assertEqual(only(compare(PROJECT))["status"], "reduced_refusals")

    def test_a_disabled_request_differs_from_an_unavailable_program_or_model(self):
        for conditions, filters in (
            (WORKSPACE, CODEX),
            (PROJECT, API),
            (PERSON, CODEX),
        ):
            with self.subTest(path=conditions.path):
                off = only(
                    compare(replace(conditions, request_enabled=False), **filters)
                )
                self.assertEqual(off["status"], "standard_safeguards")
                self.assertEqual(off["reason"], "request_enabled")
                denied = only(
                    compare(
                        replace(conditions, model_access=False, request_enabled=False),
                        **filters,
                    )
                )
                self.assertEqual(denied["status"], "unavailable")
                self.assertEqual(denied["reason"], "model_access")
        for field, value in (("project_tier", "Standard"), ("named_project", False)):
            row = only(compare(replace(PROJECT, **{field: value}), **API))
            self.assertEqual((row["status"], row["reason"]), ("unavailable", field))
        disabled = only(compare(replace(WORKSPACE, user_tier="Standard")))
        self.assertEqual(disabled["status"], "standard_safeguards")
        self.assertEqual(disabled["reason"], "user_tier")

    def test_missing_decisive_condition_stays_in_review(self):
        for c, filters, fields in (
            (PROJECT, API, ["organization_approval", "project_tier", "named_project"]),
            (WORKSPACE, CODEX, ["workspace_approval", "user_tier"]),
            (PERSON, CODEX, ["individual_approved"]),
        ):
            for field in fields + ["request_enabled", "model_access"]:
                with self.subTest(field=field):
                    report = compare(replace(c, **{field: None}), **filters)
                    self.assertFalse(report["results"])
                    row = only(report, "review")
                    self.assertEqual((row["status"], row["reason"]), ("unknown", field))
        off = access.Conditions(
            path="workspace", model_access=True, request_enabled=False
        )
        self.assertEqual(only(compare(off))["status"], "standard_safeguards")

    def test_only_decisive_gaps_prevent_an_answer(self):
        project = replace(PROJECT, organization_approval=None, named_project=False)
        row = only(compare(project, **API))
        self.assertEqual(
            (row["status"], row["reason"]), ("unavailable", "named_project")
        )
        # An explicitly disabled request would use ordinary safeguards.
        unknown = replace(project, request_enabled=None)
        self.assertEqual(only(compare(unknown, **API), "review")["status"], "unknown")
        disabled = replace(WORKSPACE, workspace_approval=None, user_tier="Standard")
        row = only(compare(disabled))
        self.assertEqual(
            (row["status"], row["reason"]), ("standard_safeguards", "user_tier")
        )

    def test_an_omitted_project_grant_still_depends_on_the_project_type(self):
        standard = "standard_safeguards"
        for account, model, accepts, fallback, named, expected in (
            (WORKSPACE, "GPT-6 Sol", (BLUE, RED), "unavailable", False, "unavailable"),
            (WORKSPACE, "GPT-6 Sol", (BLUE, RED), "unavailable", True, "unknown"),
            (PERSON, "GPT-6 Astra", (BLUE, RED), standard, False, "unknown"),
            (PERSON, "GPT-6 Astra", (BLUE, RED), standard, True, standard),
            (PERSON, "GPT-6 Astra", ("Standard", BLUE), standard, False, "unknown"),
        ):
            with self.subTest(model=model, accepts=accepts, named=named):
                (base,) = access.catalog(
                    **CODEX, path=account.path, model_version=model
                )
                grant = access.Requirement("project_tier", accepts, fallback)
                rule = replace(base, requirements=(*base.requirements, grant))
                facts = replace(account, organization_approval=RED, named_project=named)
                outcomes = set()
                for tier in ("Standard", BLUE, RED):
                    known = replace(facts, project_tier=tier)
                    outcomes.add(only(access.compare(known, rules=[rule]))["status"])
                self.assertEqual(
                    expected, outcomes.pop() if len(outcomes) == 1 else "unknown"
                )
                report = access.compare(facts, rules=[rule])
                (row,) = report["review"] + report["results"]
                self.assertEqual(row["status"], expected)
                if expected == "unavailable":
                    self.assertEqual(row["reason"], "named_project")
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_only_grants_that_pass_all_checks_need_approval(self):
        (base,) = access.catalog(
            **CODEX, path="individual", model_version="GPT-6 Astra"
        )
        grant = access.Requirement("user_tier", (BLUE, RED), base.safeguards)
        rule = replace(base, requirements=(*base.requirements, grant))
        # With approval unknown, a Red grant could make the request unavailable.
        report = access.compare(PERSON, rules=[rule])
        self.assertEqual(only(report, "review")["reason"], "user_tier")
        blue = replace(grant, accepts=(BLUE,))
        narrowed = replace(rule, requirements=(*rule.requirements, blue))
        report = access.compare(PERSON, rules=[narrowed])
        self.assertEqual(only(report)["status"], "standard_safeguards")
        self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_missing_facts_do_not_obscure_a_fixed_safeguard(self):
        fixed = {
            "GPT-6 Astra",
            "GPT-6.1 Sol",
            "GPT-6.1 Terra",
            "GPT-6.2 Astra",
            "GPT-6.2 Sol",
            "GPT-6.3 Astra",
        }
        for facts in (
            replace(PERSON, request_enabled=None),
            replace(PERSON, individual_approved=None),
            access.Conditions(path="individual", model_access=True),
        ):
            with self.subTest(facts=facts):
                report = access.compare(facts, **CODEX, as_of=CHECKED)
                self.assertEqual({r["model_version"] for r in report["results"]}, fixed)
                for row in report["results"]:
                    self.assertEqual(row["status"], "standard_safeguards")
                    self.assertEqual(row["reason"], "red_approval_required")
                self.assertIn(
                    "GPT-6 Sol", {r["model_version"] for r in report["review"]}
                )
                unknown = compare(
                    replace(facts, model_access=None), model_version="GPT-6 Astra"
                )
                self.assertEqual(only(unknown, "review")["reason"], "model_access")

    def test_a_higher_grant_than_the_recorded_approval_needs_review(self):
        for facts, filters in (
            (replace(WORKSPACE, user_tier=RED), CODEX),
            (replace(PROJECT, project_tier=RED), API),
        ):
            with self.subTest(path=facts.path):
                report = compare(facts, **filters)
                self.assertFalse(report["results"])
                self.assertEqual(
                    only(report, "review")["reason"], "conflicting_conditions"
                )
                off = only(compare(replace(facts, request_enabled=False), **filters))
                self.assertEqual(off["status"], "standard_safeguards")
        self.assertEqual(only(compare(access_tier=RED))["status"], "unavailable")
        self.assertEqual(
            only(compare(replace(WORKSPACE, workspace_approval=RED), access_tier=RED))[
                "status"
            ],
            "unavailable",
        )

    def test_reordering_sign_in_checks_cannot_hide_a_conflicting_grant(self):
        for facts, product in (
            (replace(WORKSPACE, workspace_approval="Standard"), "Codex"),
            (replace(PROJECT, organization_approval="Standard"), "Responses API"),
        ):
            (base,) = access.catalog(
                provider="OpenAI",
                product=product,
                path=facts.path,
                model_version="GPT-6 Sol",
                access_tier=RED,
            )
            for order in permutations(base.requirements[2:]):
                rule = replace(base, requirements=base.requirements[:2] + order)
                with self.subTest(order=[c.condition for c in order]):
                    report = access.compare(facts, rules=[rule])
                    self.assertFalse(report["results"])
                    row = only(report, "review")
                    self.assertEqual(
                        (row["status"], row["reason"]),
                        ("unknown", "conflicting_conditions"),
                    )
                    self.assertEqual(
                        access.replay(json.loads(json.dumps(report))), report
                    )
                    for field, status in (
                        ("model_access", "unavailable"),
                        ("request_enabled", "standard_safeguards"),
                    ):
                        off = replace(facts, **{field: False})
                        row = only(access.compare(off, rules=[rule]))
                        self.assertEqual(
                            (row["status"], row["reason"]), (status, field)
                        )

    def test_retention_before_activation_cannot_trigger_a_grant_conflict(self):
        for facts in (
            replace(WORKSPACE, user_tier=RED),
            replace(PROJECT, project_tier=RED),
        ):
            (base,) = access.catalog(
                **CODEX, path=facts.path, model_version="GPT-6 Sol"
            )
            model, enabled, *grants = base.requirements
            for accepted in (
                ("standard",),
                ("standard", "zdr_validated", "zdr_unvalidated"),
            ):
                retention = access.Requirement("retention", accepted, "unavailable")
                rule = replace(
                    base,
                    provider="Example",
                    requirements=(model, retention, enabled, *grants),
                )
                for active, expected in (
                    (False, ("standard_safeguards", "request_enabled")),
                    (True, ("unknown", "conflicting_conditions")),
                ):
                    with self.subTest(
                        path=facts.path, accepted=accepted, active=active
                    ):
                        tested = replace(
                            facts, request_enabled=active, retention="standard"
                        )
                        report = access.compare(tested, rules=[rule])
                        row = only(report, "review" if active else "results")
                        self.assertEqual((row["status"], row["reason"]), expected)
                        self.assertEqual(
                            access.replay(json.loads(json.dumps(report))), report
                        )
                if len(accepted) == 1:
                    blocked = replace(
                        facts, request_enabled=False, retention="zdr_unvalidated"
                    )
                    row = only(access.compare(blocked, rules=[rule]))
                    self.assertEqual(
                        (row["status"], row["reason"]), ("unavailable", "retention")
                    )

    def test_partial_daybreak_rules_cannot_discard_sign_in_requirements(self):
        for facts, filters, field, value in (
            (WORKSPACE, CODEX, "workspace_approval", "Standard"),
            (PROJECT, API, "organization_approval", "Standard"),
            (WORKSPACE, CODEX, "user_tier", "Standard"),
            (PROJECT, API, "project_tier", "Standard"),
            (PROJECT, API, "named_project", False),
            (PERSON, CODEX, "individual_approved", False),
        ):
            (rule,) = access.catalog(
                **filters, path=facts.path, model_version="GPT-6 Sol"
            )
            for checks in (
                tuple(c for c in rule.requirements if c.condition != field),
                rule.requirements[:2],
            ):
                partial = replace(rule, requirements=checks)
                for supplied in (value, None):
                    tested = replace(facts, **{field: supplied})
                    for enabled in (True, False):
                        with self.subTest(
                            field=field,
                            supplied=supplied,
                            enabled=enabled,
                            rule=partial,
                        ):
                            request = replace(tested, request_enabled=enabled)
                            actual = access.compare(request, rules=[partial])
                            expected = access.compare(request, rules=[rule])
                            for section in ("results", "review"):
                                self.assertEqual(actual[section], expected[section])
                            saved = json.loads(json.dumps(actual))
                            self.assertEqual(access.replay(saved), actual)

    def test_custom_rules_cannot_grant_an_unsupported_sign_in_path(self):
        for facts, product, tier, reason in (
            (PERSON, "Responses API", BLUE, "project_required"),
            (WORKSPACE, "Responses API", BLUE, "project_required"),
            (PERSON, "Responses API", "Other tier", "project_required"),
            (WORKSPACE, "Responses API", "Other tier", "project_required"),
            (PERSON, "Codex", RED, "individual_blue_only"),
        ):
            with self.subTest(path=facts.path, product=product, tier=tier):
                (base,) = access.catalog(
                    **CODEX, path=facts.path, model_version="GPT-6 Sol"
                )
                rule = replace(base, product=product, access_tier=tier)
                report = access.compare(facts, rules=[rule])
                row = only(report)
                self.assertEqual(
                    (row["status"], row["reason"]), ("unavailable", reason)
                )
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)
                other = replace(rule, provider="Example")
                self.assertEqual(
                    only(access.compare(facts, rules=[other]))["status"],
                    base.safeguards,
                )

    def test_exact_filters_and_dated_catalog(self):
        rows = access.catalog(as_of=ISSUE_DATE)
        self.assertTrue(rows)
        for field, value in dict(
            **CODEX, model_version="GPT-6 Sol", path="workspace"
        ).items():
            self.assertEqual(
                access.catalog(as_of=ISSUE_DATE, **{field: value}),
                tuple(r for r in rows if getattr(r, field) == value),
            )
        self.assertFalse(access.catalog(model_version="GPT-6"))
        for unmatched in (
            {"provider": "Other"},
            {"model_version": "GPT-6 sol"},
            {"product": "Chat"},
            {"access_tier": "Blue"},
            {"rules": []},
            {"as_of": "2026-12-15"},
        ):
            with self.subTest(filters=unmatched):
                row = only(compare(**unmatched), "review")
                self.assertEqual(
                    (row["status"], row["reason"]), ("unknown", "missing_rule")
                )
        selected = access.catalog(**API, path="project", model_version="GPT-6 Astra")
        (rule,) = selected
        self.assertEqual(rule.checked_on, CHECKED)
        self.assertEqual(rule.program, "daybreak_blue")
        self.assertEqual(
            {r.condition for r in rule.requirements},
            {
                "model_access",
                "organization_approval",
                "named_project",
                "project_tier",
                "request_enabled",
            },
        )

    def test_conflicting_evidence_and_undocumented_claims_cannot_grant_access(self):
        (rule,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        conflict = replace(
            rule,
            safeguards="standard_safeguards",
            source_url="https://example.org/policy",
        )
        for rules in ((rule, conflict), (conflict, rule)):
            report = compare(rules=rules)
            self.assertFalse(report["results"])
            self.assertEqual(only(report, "review")["reason"], "conflicting_rules")
            self.assertEqual(len(report["rules"]), 2)
        for change in (
            {"source_url": None},
            {"source_url": " "},
            {"safeguards": None},
            {"checked_on": None},
            {"requirements": ()},
        ):
            report = compare(rules=[replace(rule, **change)])
            self.assertFalse(report["results"])
            self.assertEqual(only(report, "review")["reason"], "missing_evidence")
        same = replace(rule, source_url=conflict.source_url)
        report = compare(rules=iter([rule, rule, same]))
        self.assertEqual(only(report)["status"], "reduced_refusals")
        self.assertEqual(len(report["rules"]), 2)

    def test_snapshot_selection_and_json_replay_survive_policy_changes(self):
        (old,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        new = replace(old, checked_on="2026-12-25", safeguards="standard_safeguards")
        report = compare(rules=[new, old], as_of="2026-12-24")
        self.assertEqual(only(report)["status"], "reduced_refusals")
        self.assertEqual(
            only(compare(rules=[old, new]))["status"], "standard_safeguards"
        )
        saved = json.loads(json.dumps(report, allow_nan=False))
        self.assertEqual(saved, report)
        saved["results"].clear()
        self.assertEqual(access.replay(saved), report)
        missing = compare(rules=[old, replace(new, model_version="GPT-7")])
        self.assertEqual(only(missing, "review")["reason"], "missing_rule")
        self.assertEqual(access.replay(json.loads(json.dumps(missing))), missing)

    def test_agreement_includes_implicit_checks_but_keeps_the_source_rules(self):
        (rule,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        for field in ("model_access", "request_enabled", "workspace_approval"):
            other = replace(
                rule,
                source_url="https://example.org/policy",
                requirements=tuple(
                    c for c in rule.requirements if c.condition != field
                ),
            )
            for sources in ((rule, other), (other, rule)):
                for value in (getattr(WORKSPACE, field), None):
                    with self.subTest(field=field, value=value, first=sources[0]):
                        facts = replace(WORKSPACE, **{field: value})
                        report = access.compare(facts, rules=sources)
                        expected = access.compare(facts, rules=[rule])
                        (row,) = report["results"] + report["review"]
                        (single,) = expected["results"] + expected["review"]
                        self.assertEqual(row, dict(single, source_url=None))
                        self.assertEqual(
                            report["rules"],
                            [
                                access.compare(facts, rules=[s])["rules"][0]
                                for s in sources
                            ],
                        )
                        saved = json.loads(json.dumps(report))
                        self.assertEqual(access.replay(saved), report)

    def test_an_unconditional_check_cannot_create_a_source_conflict(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        check = access.Requirement(
            "retention", ("standard", "zdr_validated", "zdr_unvalidated"), "unknown"
        )
        other = replace(
            base,
            requirements=(*base.requirements, check),
            source_url="https://example.org/also",
        )
        for sources in ((base, other), (other, base)):
            report = compare(rules=sources)
            self.assertFalse(report["review"])
            self.assertEqual(only(report)["status"], base.safeguards)
            self.assertEqual(
                report["rules"], [only(compare(rules=[r]), "rules") for r in sources]
            )
            self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_unconditional_checks_leave_empty_rules_empty(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        checks = (
            access.Requirement("request_enabled", (True, False), "unknown"),
            access.Requirement("project_tier", ("Standard", BLUE, RED), "unavailable"),
        )
        for status in ("unavailable", "standard_safeguards", "reduced_refusals"):
            empty = replace(base, requirements=(), safeguards=status)
            padded = replace(empty, requirements=checks)
            for enabled in (False, True, None):
                facts = replace(WORKSPACE, request_enabled=enabled)
                expected = compare(facts, rules=[empty])
                if status == "unavailable":
                    self.assertEqual(only(expected)["status"], status)
                else:
                    self.assertEqual(
                        only(expected, "review")["reason"], "missing_evidence"
                    )
                for sources in ((padded,), (padded, empty), (empty, padded)):
                    with self.subTest(status=status, enabled=enabled):
                        report = compare(facts, rules=sources)
                        for section in ("results", "review"):
                            self.assertEqual(report[section], expected[section])
                        self.assertEqual(
                            access.replay(json.loads(json.dumps(report))), report
                        )

    def test_agreement_includes_prerequisites_of_another_sign_in_path(self):
        (base,) = access.catalog(**CODEX, path="individual", model_version="GPT-6 Sol")
        grant = access.Requirement("project_tier", (BLUE, RED), "unavailable")
        approval = access.Requirement(
            "organization_approval", (BLUE, RED), "unavailable"
        )
        named = access.Requirement("named_project", (True,), "unavailable")
        user = access.Requirement("user_tier", (RED,), "unavailable")
        workspace = access.Requirement("workspace_approval", (RED,), "unavailable")
        valid = replace(
            PERSON,
            project_tier=BLUE,
            organization_approval=BLUE,
            named_project=True,
            user_tier=RED,
            workspace_approval=RED,
        )
        for required, implied in (
            (grant, (approval, named)),
            (replace(grant, accepts=(BLUE,)), (approval, named)),
            (
                replace(grant, accepts=(RED,)),
                (replace(approval, accepts=(RED,)), named),
            ),
            (user, (workspace,)),
        ):
            checks = (*base.requirements, required)
            complete = replace(base, requirements=checks + implied)
            sources = [
                replace(base, requirements=checks + subset)
                for count in range(len(implied) + 1)
                for subset in combinations(implied, count)
            ]
            red = replace(valid, organization_approval=RED, project_tier=RED)
            for facts in (valid, red, PERSON, replace(valid, named_project=False)):
                with self.subTest(grant=required, facts=facts):
                    expected = access.compare(facts, rules=[complete])
                    for order in (sources, sources[::-1]):
                        report = access.compare(facts, rules=order)
                        for section in ("results", "review"):
                            self.assertEqual(report[section], expected[section])
                        self.assertEqual(len(report["rules"]), len(sources))
                        self.assertEqual(
                            access.replay(json.loads(json.dumps(report))), report
                        )

    def test_agreement_preserves_conditional_checks_and_explicit_fallbacks(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        named = access.Requirement("named_project", (True,), "unavailable")
        for tiers, extra in (
            (("Standard", BLUE), named),
            ((BLUE, RED), replace(named, otherwise="unknown")),
        ):
            grant = access.Requirement("project_tier", tiers, "unavailable")
            first = replace(base, requirements=(*base.requirements, grant))
            second = replace(first, requirements=(*first.requirements, extra))
            report = compare(rules=(first, second))
            self.assertEqual(only(report, "review")["reason"], "conflicting_rules")

    def test_an_implicit_project_check_cannot_skip_a_workspace_fallback(self):
        (base,) = access.catalog(**CODEX, path="individual", model_version="GPT-6 Sol")
        project = access.Requirement("project_tier", (BLUE, RED), "unavailable")
        facts = replace(
            PERSON,
            user_tier=BLUE,
            project_tier=BLUE,
            organization_approval=RED,
            named_project=False,
        )
        for tiers in (("Standard", BLUE), (BLUE, RED)):
            user = access.Requirement("user_tier", tiers, "standard_safeguards")
            rule = replace(base, requirements=(*base.requirements, user, project))
            # The Blue workspace grant could fall back to standard safeguards
            # before the default project makes the configuration unavailable.
            missing = access.compare(facts, rules=[rule])
            self.assertEqual(only(missing, "review")["reason"], "workspace_approval")
            approved = replace(facts, workspace_approval=BLUE)
            row = only(access.compare(approved, rules=[rule]))
            self.assertEqual(
                (row["status"], row["reason"]), ("unavailable", "named_project")
            )

    def test_a_missing_approval_cannot_override_an_explicit_project_denial(self):
        (base,) = access.catalog(**CODEX, path="individual", model_version="GPT-6 Sol")
        user = access.Requirement("user_tier", (BLUE,), "standard_safeguards")
        project = access.Requirement("project_tier", (BLUE,), "unavailable")
        named = access.Requirement("named_project", (True,), "unavailable")
        rule = replace(base, requirements=(*base.requirements, user, project, named))
        facts = replace(PERSON, user_tier=BLUE, project_tier=BLUE, named_project=False)
        report = access.compare(facts, rules=[rule])
        self.assertEqual(only(report)["reason"], "named_project")
        self.assertEqual(only(report)["status"], "unavailable")

    def test_explicit_fallback_survives_mandatory_checks_and_replay(self):
        for facts, filters, field, denied in (
            (PERSON, CODEX, "individual_approved", False),
            (WORKSPACE, CODEX, "user_tier", "Standard"),
            (PROJECT, API, "project_tier", "Standard"),
            (PROJECT, API, "named_project", False),
            (PROJECT, API, "request_enabled", False),
            (WORKSPACE, CODEX, "model_access", False),
        ):
            (base,) = access.catalog(
                **filters, path=facts.path, model_version="GPT-6 Sol"
            )
            tested = replace(facts, **{field: denied})
            for fallback in ("unknown", "unavailable"):
                with self.subTest(field=field, fallback=fallback):
                    rule = replace(
                        base,
                        requirements=tuple(
                            replace(c, otherwise=fallback)
                            if c.condition == field
                            else c
                            for c in base.requirements
                        ),
                    )
                    report = access.compare(tested, rules=[rule])
                    (row,) = report["results"] + report["review"]
                    self.assertEqual(bool(report["review"]), fallback == "unknown")
                    self.assertEqual((row["status"], row["reason"]), (fallback, field))
                    saved = json.loads(json.dumps(report))
                    self.assertEqual(access.replay(saved), report)
                    self.assertEqual(
                        only(access.compare(facts, rules=[rule]))["status"],
                        base.safeguards,
                    )

    def test_fallback_disagreements_and_weaker_grants_still_need_checks(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        grant = base.requirements[-1]
        explicit = replace(grant, otherwise="unknown")
        rule = replace(base, requirements=(*base.requirements[:-1], explicit))
        denied = replace(WORKSPACE, user_tier="Standard")
        for sources in ((base, rule), (rule, base)):
            report = access.compare(denied, rules=sources)
            self.assertEqual(only(report, "review")["reason"], "conflicting_rules")
        weaker = replace(explicit, accepts=("Standard", BLUE, RED))
        partial = replace(rule, requirements=(*rule.requirements[:-1], weaker))
        self.assertEqual(
            only(access.compare(denied, rules=[partial]))["status"],
            "standard_safeguards",
        )

    def test_repeating_a_grant_check_preserves_its_first_fallback(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        grant = base.requirements[-1]
        explicit = replace(grant, otherwise="unknown")
        denied = replace(WORKSPACE, user_tier="Standard")
        for first, last in ((grant, explicit), (explicit, grant)):
            rule = replace(base, requirements=(*base.requirements[:-1], first))
            repeated = replace(rule, requirements=(*rule.requirements, last))
            report = access.compare(denied, rules=[rule, repeated])
            (row,) = report["results"] + report["review"]
            self.assertEqual(
                (row["status"], row["reason"]), (first.otherwise, "user_tier")
            )
            self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def assert_equivalent_rules(self, facts, rule, other):
        expected = access.compare(facts, rules=[rule])
        for sources in ((other,), (rule, other), (other, rule)):
            report = access.compare(facts, rules=sources)
            for section in ("results", "review"):
                self.assertEqual(report[section], expected[section])
            self.assertEqual(
                report["rules"],
                json.loads(json.dumps([asdict(source) for source in sources])),
            )
            self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_a_broader_check_cannot_disagree_after_a_stricter_one(self):
        (base,) = access.catalog(
            **dict(CODEX, access_tier=RED), path="workspace", model_version="GPT-6 Sol"
        )
        red = replace(WORKSPACE, workspace_approval=RED, user_tier=RED)
        for strict in base.requirements[-2:]:
            wider = replace(strict, accepts=(BLUE, RED), otherwise="unknown")
            other = replace(base, requirements=(*base.requirements, wider))
            for value in (None, "Standard", BLUE, RED):
                facts = replace(red, **{strict.condition: value})
                with self.subTest(field=strict.condition, value=value):
                    self.assert_equivalent_rules(facts, base, other)
            # Before the strict check, the wider check can still fail.
            checks = list(base.requirements)
            checks.insert(checks.index(strict), wider)
            earlier = replace(base, requirements=checks)
            conflict = access.compare(red, rules=[base, earlier])
            self.assertEqual(only(conflict, "review")["reason"], "conflicting_rules")

    def test_a_denied_model_cannot_have_standard_safeguards(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        denied = replace(base.requirements[0], otherwise="standard_safeguards")
        rule = replace(base, requirements=(denied, *base.requirements[1:]))
        for value in (False, None):
            facts = replace(WORKSPACE, model_access=value, request_enabled=False)
            report = access.compare(facts, rules=[rule])
            self.assertFalse(report["results"])
            self.assertEqual(only(report, "review")["reason"], "conflicting_rules")

    def test_an_unreachable_grant_cannot_replace_the_minimum_check(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        *prefix, minimum = base.requirements
        strict = replace(minimum, accepts=(RED,))
        first = access.Requirement("retention", ("standard",), "standard_safeguards")
        stop = access.Requirement("retention", ("zdr_validated",), "unavailable")
        for suffix in (
            (strict,),
            (replace(strict, otherwise="unavailable"),),
            (first, stop),
        ):
            implicit = replace(base, requirements=(*prefix, *suffix))
            padded = replace(implicit, requirements=(*implicit.requirements, minimum))
            for tier in (None, "Standard", BLUE, RED):
                facts = replace(
                    WORKSPACE,
                    workspace_approval=RED,
                    user_tier=tier,
                    retention="standard",
                )
                with self.subTest(tier=tier, suffix=suffix):
                    self.assert_equivalent_rules(facts, implicit, padded)
                    if tier == "Standard":
                        self.assertEqual(
                            only(access.compare(facts, rules=[padded]))["status"],
                            "standard_safeguards",
                        )

    def test_inferred_approval_can_make_an_explicit_grant_unreachable(self):
        for product, tier, facts, excluded, fallback, expected in (
            (
                "Codex",
                BLUE,
                replace(WORKSPACE, user_tier="Standard"),
                "Standard",
                "unavailable",
                "standard_safeguards",
            ),
            (
                "Responses API",
                RED,
                replace(PROJECT, organization_approval=RED, project_tier="Standard"),
                BLUE,
                "standard_safeguards",
                "unavailable",
            ),
        ):
            (base,) = access.catalog(
                provider="OpenAI",
                product=product,
                path=facts.path,
                access_tier=tier,
                model_version="GPT-6 Sol",
            )
            model, enabled, approval, *rest = base.requirements
            grant = rest[-1]
            stop = replace(approval, accepts=(excluded,), otherwise=fallback)
            short = replace(base, requirements=(model, enabled, stop))
            padded = replace(short, requirements=(*short.requirements, grant))
            for value in ("Standard", None, tier):
                tested = replace(facts, **{grant.condition: value})
                with self.subTest(product=product, grant=value):
                    self.assert_equivalent_rules(tested, short, padded)
            row = only(access.compare(facts, rules=[padded]))
            self.assertEqual(
                (row["status"], row["reason"]), (expected, grant.condition)
            )

    def test_inferred_grant_can_make_the_approval_check_unreachable(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        model, enabled, approval, grant = base.requirements
        retention = access.Requirement("retention", ("standard",), "unavailable")
        stop = replace(grant, accepts=("Standard",), otherwise="unavailable")
        short = replace(base, requirements=(model, enabled, retention, stop))
        padded = replace(short, requirements=(*short.requirements, approval))
        for workspace in ("Standard", BLUE):
            facts = replace(
                WORKSPACE,
                workspace_approval=workspace,
                user_tier="Standard",
                retention="zdr_validated",
            )
            self.assert_equivalent_rules(facts, short, padded)
            row = only(access.compare(facts, rules=[padded]))
            self.assertEqual(row["status"], "standard_safeguards")

    def test_project_minimums_can_make_two_source_checks_unreachable_in_turn(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        model, enabled, approval, named, grant = base.requirements
        default = replace(named, accepts=(False,), otherwise="standard_safeguards")
        unapproved = replace(approval, accepts=("Standard",))
        # The minimum approval cuts off the final named-project check.
        # Restoring that check in turn cuts off the supplied grant.
        short = replace(base, requirements=(model, enabled, default, unapproved))
        padded = replace(
            base, requirements=(model, enabled, default, grant, unapproved, named)
        )
        for tier, expected in (
            ("Standard", "unavailable"),
            (None, "unknown"),
            (BLUE, "standard_safeguards"),
        ):
            facts = replace(PROJECT, project_tier=tier)
            self.assert_equivalent_rules(facts, short, padded)
            report = access.compare(facts, rules=[short, padded])
            (row,) = report["results"] + report["review"]
            self.assertEqual(row["status"], expected)

    def test_a_narrowed_minimum_keeps_its_explicit_fallback(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        model, enabled, approval, named, grant = base.requirements
        # Only Blue can pass both tests, but the second still decides Standard.
        first = replace(approval, accepts=("Standard", BLUE))
        minimum = replace(approval, otherwise="unknown")
        rule = replace(
            base, requirements=(model, enabled, first, minimum, named, grant)
        )
        facts = replace(
            PROJECT, organization_approval="Standard", project_tier="Standard"
        )
        report = access.compare(facts, rules=[rule])
        self.assertEqual(only(report, "review")["reason"], "organization_approval")
        self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_source_agreement_uses_only_values_that_can_reach_each_check(self):
        for facts, filters in ((WORKSPACE, CODEX), (PROJECT, API)):
            (rule,) = access.catalog(
                **filters, path=facts.path, model_version="GPT-6 Astra"
            )
            *prefix, red = rule.requirements
            wider = replace(red, accepts=("Standard", RED))
            other = replace(rule, requirements=(*prefix, wider))
            for value in (None, "Standard", BLUE, RED):
                tested = replace(facts, **{red.condition: value})
                with self.subTest(path=facts.path, value=value):
                    self.assert_equivalent_rules(tested, rule, other)
            # Blue still reaches this check, so its fallback matters.
            different = replace(
                rule, requirements=(*prefix, replace(wider, otherwise="unknown"))
            )
            conflict = access.compare(facts, rules=[rule, different])
            self.assertEqual(only(conflict, "review")["reason"], "conflicting_rules")

    def test_agreement_stops_at_an_unavoidable_fallback(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        first = access.Requirement("retention", ("standard",), "standard_safeguards")
        stop = access.Requirement("retention", ("zdr_validated",), "unavailable")
        rule = replace(base, requirements=(*base.requirements, first, stop))
        extra = access.Requirement("project_tier", (RED,), "unknown")
        other = replace(
            rule,
            requirements=(*rule.requirements, extra),
            safeguards="standard_safeguards",
            reason="different_unreachable_outcome",
        )
        for retention in (None, "standard", "zdr_validated", "zdr_unvalidated"):
            facts = replace(
                WORKSPACE,
                retention=retention,
                project_tier=RED,
                organization_approval=BLUE,
            )
            with self.subTest(retention=retention):
                self.assert_equivalent_rules(facts, rule, other)
        different = replace(
            rule,
            requirements=(
                *base.requirements,
                first,
                replace(stop, otherwise="unknown"),
            ),
        )
        report = access.compare(WORKSPACE, rules=[rule, different])
        self.assertEqual(only(report, "review")["reason"], "conflicting_rules")

    def test_only_the_order_of_checks_matters(self):
        (rule,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        checks = list(rule.requirements)
        checks[-1] = replace(checks[-1], accepts=(RED, BLUE, RED))
        other = replace(
            rule, requirements=checks, source_url="https://example.org/also"
        )
        for rules in ((rule, other), (other, rule)):
            report = compare(rules=rules)
            self.assertEqual(only(report)["status"], "reduced_refusals")
            self.assertEqual(
                [r["source_url"] for r in report["rules"]],
                [r.source_url for r in rules],
            )
            self.assertEqual(access.replay(json.loads(json.dumps(report))), report)
        for changes in (
            checks[::-1],
            [*checks[:-1], replace(checks[-1], accepts=(RED,))],
        ):
            conflict = compare(rules=(rule, replace(other, requirements=changes)))
            self.assertEqual(only(conflict, "review")["reason"], "conflicting_rules")

    def test_missing_values_cannot_fail_a_check_that_accepts_every_value(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        for field, values in (
            ("retention", ("zdr_validated", "standard", "zdr_unvalidated")),
            ("request_enabled", (False, True)),
            ("project_tier", (BLUE, "Standard", RED)),
        ):
            with self.subTest(field=field):
                check = access.Requirement(field, values, "unknown")
                rule = replace(
                    base, provider="Example", requirements=(base.requirements[0], check)
                )
                for value in (*values, None):
                    facts = replace(PROJECT, **{field: value})
                    report = access.compare(facts, rules=[rule])
                    self.assertFalse(report["review"])
                    self.assertEqual(only(report)["status"], "reduced_refusals")
                    self.assertEqual(
                        access.replay(json.loads(json.dumps(report))), report
                    )
                limited = replace(
                    rule,
                    requirements=(
                        base.requirements[0],
                        replace(check, accepts=values[:-1]),
                    ),
                )
                missing = replace(PROJECT, **{field: None})
                report = access.compare(missing, rules=[limited])
                self.assertEqual(only(report, "review")["reason"], field)

    def test_conditional_denial_cannot_skip_model_access_before_a_fallback(self):
        (base,) = access.catalog(**CODEX, path="individual", model_version="GPT-6 Sol")
        check = access.Requirement(
            "individual_approved", (True,), "standard_safeguards"
        )
        rule = replace(base, requirements=(check,), safeguards="unavailable")
        for model_access, expected in (
            (False, "unavailable"),
            (None, "unknown"),
            (True, "standard_safeguards"),
        ):
            with self.subTest(model_access=model_access):
                facts = replace(
                    PERSON, model_access=model_access, individual_approved=False
                )
                report = access.compare(facts, rules=[rule])
                (row,) = report["results"] + report["review"]
                self.assertEqual(row["status"], expected)

    def test_repeated_checks_only_consider_values_that_reach_them(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        standard = "standard_safeguards"
        first = access.Requirement("retention", ("standard",), standard)
        wider = access.Requirement(
            "retention", ("standard", "zdr_validated"), "unavailable"
        )
        disjoint = access.Requirement("retention", ("zdr_validated",), standard)
        enabled = access.Requirement("request_enabled", (True,), standard)
        for checks, expected in (
            ((first, wider, enabled), standard),
            ((first, disjoint), standard),
            ((first, enabled, wider), standard),
            ((wider, first, enabled), "unknown"),
            ((first, replace(disjoint, otherwise="unavailable")), "unknown"),
        ):
            with self.subTest(checks=checks):
                rule = replace(base, provider="Example", requirements=checks)
                off = replace(PROJECT, request_enabled=False)
                outcomes = {
                    only(access.compare(replace(off, retention=value), rules=[rule]))[
                        "status"
                    ]
                    for value in ("standard", "zdr_validated", "zdr_unvalidated")
                }
                self.assertEqual(
                    expected, outcomes.pop() if len(outcomes) == 1 else "unknown"
                )
                report = access.compare(off, rules=[rule])
                (row,) = report["results"] + report["review"]
                self.assertEqual(row["status"], expected)
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_tier_and_project_retention_checks_are_model_specific(self):
        red = replace(PROJECT, organization_approval=RED, project_tier=RED)
        for retention, status in (
            (None, "unknown"),
            ("zdr_unvalidated", "unknown"),
            ("zdr_validated", "reduced_refusals"),
            ("standard", "reduced_refusals"),
        ):
            with self.subTest(retention=retention):
                report = compare(
                    replace(red, retention=retention),
                    model_version="GPT-6.3 Astra",
                    product="Responses API",
                    access_tier=RED,
                )
                row = only(report, "review" if status == "unknown" else "results")
                self.assertEqual(row["status"], status)
                self.assertEqual(row["program"], "daybreak_blue")
        self.assertEqual(only(compare(red, **API))["status"], "reduced_refusals")
        self.assertEqual(
            only(compare(PERSON, access_tier=RED))["status"], "unavailable"
        )
        baseline = only(
            compare(PROJECT, product="Responses API", access_tier="Standard")
        )
        self.assertEqual(
            (baseline["program"], baseline["status"]),
            ("standard", "standard_safeguards"),
        )

    def test_program_validation_is_specific_to_supported_products_and_tiers(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        unavailable = replace(
            base,
            program=None,
            requirements=(),
            safeguards="unavailable",
            reason="not_offered",
        )
        for rule in (
            unavailable,
            replace(unavailable, access_tier="Other tier"),
            replace(base, product="Other API", program=None),
            replace(base, provider="Example", program=None),
            replace(base, product="Other API", program="other"),
            replace(base, provider="Example", program="other"),
            replace(base, access_tier="Other tier", program="other"),
        ):
            with self.subTest(rule=rule):
                report = access.compare(PROJECT, rules=[rule])
                row = only(report)
                self.assertEqual(
                    (row["status"], row["reason"]), (rule.safeguards, rule.reason)
                )
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_missing_sources_and_conflicts_are_replayable(self):
        (rule,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        for change in (
            {"program": "other"},
            {"source_url": None},
            {"checked_on": None},
        ):
            with self.subTest(change=change):
                report = compare(PROJECT, rules=[rule, replace(rule, **change)], **API)
                self.assertEqual(only(report, "review")["status"], "unknown")
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)

    def test_conditions_and_evidence_reject_misspellings_and_ambiguous_flags(self):
        for change in (
            {"path": "unknown"},
            {"user_tier": "blue"},
            {"model_access": 1},
            {"request_enabled": "false"},
            {"retention": "maybe"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(WORKSPACE, **change)
        for d in ("20261222", "2026-13-45", "", False):
            with self.subTest(date=d), self.assertRaises(ValueError):
                compare(as_of=d)
        (rule,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        for change in (
            {"model_version": " "},
            {"path": "other"},
            {"safeguards": "yes"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(rule, **change)
        for change in (
            {"condition": "unknown"},
            {"condition": "__dict__"},
            {"accepts": (1,)},
            {"otherwise": "granted"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(rule.requirements[0], **change)

    def test_newer_snapshot_for_another_provider_does_not_hide_a_rule(self):
        (a,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        b = replace(a, provider="Another", checked_on="2026-12-25")
        self.assertEqual(access.catalog(rules=iter((a, b))), (a, b))
        self.assertEqual(access.catalog(provider="Another", rules=(a, b)), (b,))


class MeasuredResultsTests(unittest.TestCase):
    measured = rates.Result(
        "GPT-6 Sol",
        **CODEX,
        safeguards="reduced_refusals",
        settings="Default effort",
        numerator=3,
        denominator=10,
    )

    study = rates.Evaluation(
        task="sensitive-requests",
        benchmark="Example",
        version="1",
        request_category="harmless",
        outcome="model_refusal",
        credit="Grader marked a refusal.",
        population="All ten responses.",
        source_date=ISSUE_DATE,
        source_url="https://example.org/study",
        results=(measured,),
        higher_is_better=False,
    )

    def test_public_type_hints_resolve_in_both_modules(self):
        hints = get_type_hints(access.link_result)
        self.assertIs(hints["result"], rates.Result)
        self.assertIs(hints["return"], rates.Result)
        self.assertIs(hints["tested"], access.Conditions)
        self.assertEqual(
            get_type_hints(rates.Result)["tested"], access.Conditions | None
        )

    def test_link_only_annotates_a_documented_tested_configuration(self):
        linked = access.link_result(self.measured, tested=WORKSPACE, as_of=ISSUE_DATE)
        self.assertEqual(
            linked.access_rules_url, only(compare(as_of=ISSUE_DATE))["source_url"]
        )
        self.assertEqual(
            replace(
                linked, access_rules_url=None, policy_conditions=None, policy_rules=None
            ),
            replace(self.measured, tested=WORKSPACE),
        )
        study = replace(self.study, results=(linked,))
        (board,) = rates.leaderboards(evaluations=[study])
        (row,) = board["ranked"]
        self.assertEqual(row["rate"], 30)
        self.assertEqual(row["access_rules_url"], linked.access_rules_url)
        self.assertEqual(
            rates.Evaluation.from_board(json.loads(json.dumps(board))), study
        )

    def test_paths_and_approvals_distinguish_runs_even_when_counts_agree(self):
        for first, second in (
            (PERSON, PROJECT),
            (WORKSPACE, replace(WORKSPACE, workspace_approval=RED)),
        ):
            for count in (3, 7):
                with self.subTest(first=first, second=second, count=count):
                    a = access.link_result(
                        self.measured, tested=first, as_of=ISSUE_DATE
                    )
                    b = access.link_result(
                        replace(self.measured, numerator=count),
                        tested=second,
                        as_of=ISSUE_DATE,
                    )
                    study = replace(self.study, results=(a, b))
                    (board,) = rates.leaderboards(evaluations=[study])
                    self.assertFalse(board["unranked"])
                    self.assertEqual(
                        [r["rate"] for r in board["ranked"]], [30, 10 * count]
                    )
                    saved = json.loads(json.dumps(board, allow_nan=False))
                    for section in ("ranked", "observations"):
                        self.assertEqual(
                            [r["tested"] for r in saved[section]],
                            [vars(first), vars(second)],
                        )
                    replay = rates.Evaluation.from_board(saved)
                    self.assertEqual(replay, study)
                    self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])

    def test_unrelated_approvals_remain_in_observations_without_changing_ranks(self):
        for facts, extra, product in (
            (PROJECT, replace(PROJECT, individual_approved=True), "Responses API"),
            (PROJECT, replace(PROJECT, workspace_approval=RED, user_tier=RED), "Codex"),
            (WORKSPACE, replace(WORKSPACE, project_tier=BLUE), "Codex"),
            (PERSON, replace(PERSON, workspace_approval=BLUE), "Codex"),
        ):
            with self.subTest(facts=facts, extra=extra):
                run = replace(self.measured, product=product)
                first = access.link_result(run, tested=facts, as_of=ISSUE_DATE)
                second = access.link_result(run, tested=extra, as_of=ISSUE_DATE)
                other = replace(first, settings="Higher effort", numerator=9)
                study = replace(self.study, results=(first, second, other))
                (board,) = rates.leaderboards(evaluations=[study])
                self.assertEqual([r["position"] for r in board["ranked"]], [1, 2])
                saved = json.loads(json.dumps(board, allow_nan=False))
                self.assertEqual(
                    [r["tested"] for r in saved["observations"]],
                    [vars(facts), vars(extra), vars(facts)],
                )
                replay = rates.Evaluation.from_board(saved)
                self.assertEqual(replay, study)
                self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])
                conflict = replace(study, results=(first, replace(second, numerator=7)))
                (board,) = rates.leaderboards(evaluations=[conflict])
                self.assertFalse(board["ranked"])
                self.assertEqual(
                    [r["reason"] for r in board["unranked"]], ["ambiguous_rate"] * 2
                )

    def test_each_fact_on_the_selected_path_still_distinguishes_runs(self):
        for facts, fields in (
            (PERSON, ("individual_approved",)),
            (WORKSPACE, ("workspace_approval", "user_tier")),
            (
                replace(PROJECT, retention="standard"),
                ("organization_approval", "project_tier", "named_project", "retention"),
            ),
        ):
            for field in ("model_access", "request_enabled", *fields):
                with self.subTest(path=facts.path, field=field):
                    first = replace(self.measured, tested=facts)
                    partial = replace(facts, **{field: None})
                    second = replace(first, tested=partial, numerator=7)
                    study = replace(self.study, results=(first, second))
                    (board,) = rates.leaderboards(evaluations=[study])
                    self.assertEqual([r["rate"] for r in board["ranked"]], [30, 70])

    def test_linking_respects_preexisting_facts_and_a_unique_source(self):
        run = replace(self.measured, tested=PROJECT)
        self.assertIs(access.link_result(run, tested=PERSON, as_of=CHECKED), run)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        self.assertTrue(linked.access_rules_url)
        (board,) = rates.leaderboards(
            evaluations=[replace(self.study, results=(run, linked))]
        )
        (row,) = board["ranked"]
        self.assertEqual(row["access_rules_url"], linked.access_rules_url)
        self.assertEqual(row["tested"], vars(PROJECT))
        (rule,) = access.catalog(
            **CODEX, path="project", model_version=run.model_version
        )
        other = replace(rule, source_url="https://example.org/also")
        self.assertIs(
            access.link_result(run, tested=PROJECT, as_of=CHECKED, rules=(rule, other)),
            run,
        )

    def test_inconsistent_tier_or_program_cannot_validate_a_measurement(self):
        reduced = {"safeguards": "reduced_refusals"}
        red = replace(PROJECT, organization_approval=RED, project_tier=RED)
        for facts, tier, changes in (
            (WORKSPACE, "Standard", reduced),
            (PERSON, "Standard", reduced),
            (PROJECT, "Standard", reduced),
            (PROJECT, "Standard", {"program": "daybreak_blue"}),
            (PROJECT, BLUE, {"program": "standard"}),
            (red, RED, {"program": "standard"}),
            (PROJECT, BLUE, {"program": None}),
            (red, RED, {"program": " "}),
            (PROJECT, BLUE, {"access_tier": "Other tier", "program": None}),
            (red, RED, {"access_tier": "Other tier", "program": " "}),
            (WORKSPACE, BLUE, {"program": "daybreak_blue"}),
            (
                WORKSPACE,
                BLUE,
                {"access_tier": "Other tier", "program": "daybreak_blue"},
            ),
        ):
            product = "Responses API" if facts.path == "project" else "Codex"
            (base,) = access.catalog(
                **dict(CODEX, product=product, access_tier=tier),
                path=facts.path,
                model_version=self.measured.model_version,
            )
            rule = replace(base, **changes)
            tested = replace(facts, request_enabled=tier != "Standard")
            run = replace(
                self.measured,
                product=product,
                access_tier=rule.access_tier,
                safeguards=rule.safeguards,
            )
            with self.subTest(rule=rule):
                report = access.compare(tested, rules=[rule])
                self.assertFalse(report["results"])
                incomplete = "program" in changes and not (rule.program or "").strip()
                reason = "missing_evidence" if incomplete else "conflicting_rules"
                self.assertEqual(only(report, "review")["reason"], reason)
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)
                self.assertIs(
                    access.link_result(run, tested=tested, as_of=CHECKED, rules=[rule]),
                    run,
                )

    def test_linking_requires_an_allowed_path_and_one_agreeing_source(self):
        (rule,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        partial = replace(rule, requirements=rule.requirements[2:])
        for pair in ((rule, partial), (partial, rule)):
            linked = access.link_result(
                self.measured, tested=WORKSPACE, as_of=CHECKED, rules=pair
            )
            self.assertEqual(linked.access_rules_url, rule.source_url)
        run = replace(self.measured, product="Responses API")
        unsupported = replace(partial, product=run.product)
        self.assertIs(
            access.link_result(
                run, tested=WORKSPACE, as_of=CHECKED, rules=[unsupported]
            ),
            run,
        )

    def test_custom_openai_tiers_link_against_their_own_requirements(self):
        for product, facts in (
            ("Codex", PERSON),
            ("Codex", WORKSPACE),
            ("Codex", PROJECT),
            ("Responses API", PROJECT),
        ):
            (base,) = access.catalog(
                **dict(CODEX, product=product),
                path=facts.path,
                model_version=self.measured.model_version,
            )
            rule = replace(
                base,
                access_tier="Other tier",
                source_url="https://example.org/policy",
                program="other" if product == "Responses API" else None,
            )
            run = replace(self.measured, product=product, access_tier=rule.access_tier)
            with self.subTest(product=product, path=facts.path):
                linked = access.link_result(
                    run, tested=facts, as_of=CHECKED, rules=[rule]
                )
                self.assertEqual(linked.access_rules_url, rule.source_url)
                self.assertEqual(linked.tested, facts)
                study = replace(self.study, results=(linked,))
                (board,) = rates.leaderboards(evaluations=[study])
                self.assertEqual(
                    only(board, "ranked")["access_rules_url"], rule.source_url
                )
                self.assertEqual(
                    rates.Evaluation.from_board(json.loads(json.dumps(board))), study
                )
                for check in rule.requirements:
                    missing = replace(facts, **{check.condition: None})
                    self.assertIs(
                        access.link_result(
                            run, tested=missing, as_of=CHECKED, rules=[rule]
                        ),
                        run,
                    )
                other = replace(rule, access_tier="Different tier")
                self.assertIs(
                    access.link_result(run, tested=facts, as_of=CHECKED, rules=[other]),
                    run,
                )

    def test_linking_checks_the_reported_program_and_keeps_the_original(self):
        run = replace(self.measured, product="Responses API", tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        self.assertEqual(linked.program, "daybreak_blue")
        self.assertIs(linked.policy_added_program, True)
        self.assertIsNone(run.program)
        reported = replace(run, program=linked.program)
        self.assertEqual(
            access.link_result(reported, tested=PROJECT, as_of=CHECKED),
            replace(linked, policy_added_program=False),
        )
        for original in (run, self.measured):
            conflict = replace(original, program="standard")
            self.assertIs(
                access.link_result(conflict, tested=PROJECT, as_of=CHECKED), conflict
            )
        for rows in permutations((run, linked)):
            study = replace(self.study, results=rows)
            (board,) = rates.leaderboards(evaluations=[study])
            ranked = only(board, "ranked")
            self.assertEqual(ranked["program"], linked.program)
            self.assertEqual(ranked["access_rules_url"], linked.access_rules_url)
            self.assertEqual(
                rates.Evaluation.from_board(json.loads(json.dumps(board))), study
            )

    def test_different_programs_keep_separate_measurements_and_links(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        first = replace(base, access_tier="Study tier", program="first")
        run = replace(
            self.measured, product=first.product, access_tier=first.access_tier
        )
        left = access.link_result(run, tested=PROJECT, as_of=CHECKED, rules=[first])
        for url in (first.source_url, "https://example.org/second"):
            second = replace(first, program="second", source_url=url)
            self.assertIs(
                access.link_result(
                    run, tested=PROJECT, as_of=CHECKED, rules=[first, second]
                ),
                run,
            )
            for count in (run.numerator, 7):
                right = access.link_result(
                    replace(run, numerator=count),
                    tested=PROJECT,
                    as_of=CHECKED,
                    rules=[second],
                )
                for rows in permutations((left, right)):
                    with self.subTest(url=url, count=count, rows=rows):
                        study = replace(self.study, results=rows)
                        (board,) = rates.leaderboards(evaluations=[study])
                        self.assertFalse(board["unranked"])
                        self.assertEqual(len(board["ranked"]), 2)
                        self.assertEqual(
                            {
                                r["program"]: (r["numerator"], r["access_rules_url"])
                                for r in board["ranked"]
                            },
                            {"first": (3, first.source_url), "second": (count, url)},
                        )
                        self.assertFalse(
                            any("access_rules_urls" in r for r in board["ranked"])
                        )
                        restored = rates.Evaluation.from_board(
                            json.loads(json.dumps(board))
                        )
                        self.assertEqual(restored, study)
                        self.assertEqual(
                            rates.leaderboards(evaluations=[restored]), [board]
                        )

    def test_matching_a_program_uses_the_fields_relevant_to_the_study(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        run = replace(self.measured, product=base.product, tested=PROJECT)
        other = replace(run, tested=replace(PROJECT, individual_approved=True))
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED, rules=[base])
        for rows in permutations((other, linked)):
            (board,) = rates.leaderboards(
                evaluations=[replace(self.study, results=rows)]
            )
            self.assertEqual(only(board, "ranked")["program"], base.program)

        # When the study requires individual approval, its value distinguishes runs.
        required = replace(other, additional_conditions=("individual_approved",))
        for rows in permutations((required, linked)):
            (board,) = rates.leaderboards(
                evaluations=[replace(self.study, results=rows)]
            )
            self.assertEqual(
                {
                    r["tested"]["individual_approved"]: r["program"]
                    for r in board["ranked"]
                },
                {None: base.program, True: None},
            )

    def test_an_unreported_program_cannot_join_two_different_programs(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        run = replace(
            self.measured, product=base.product, access_tier="Custom", tested=PROJECT
        )
        first, second = (
            access.link_result(
                run,
                tested=PROJECT,
                as_of=CHECKED,
                rules=[replace(base, access_tier=run.access_tier, program=name)],
            )
            for name in ("first", "second")
        )
        for rows in permutations((run, first, second)):
            study = replace(self.study, results=rows)
            (board,) = rates.leaderboards(evaluations=[study])
            self.assertEqual(
                {r["program"]: r["access_rules_url"] for r in board["ranked"]},
                {
                    None: None,
                    "first": first.access_rules_url,
                    "second": second.access_rules_url,
                },
            )
            self.assertEqual(
                rates.Evaluation.from_board(json.loads(json.dumps(board))), study
            )

    def test_a_linked_program_cannot_hide_other_reports_for_the_same_run(self):
        run = replace(self.measured, product="Responses API", tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        for count in (None, run.numerator, 7):
            evidence = replace(
                run, numerator=count, additional_conditions=("retention",)
            )
            for rows in permutations((linked, evidence)):
                study = replace(self.study, results=rows)
                (board,) = rates.leaderboards(evaluations=[study])
                if count == 7:
                    self.assertFalse(board["ranked"])
                    self.assertEqual(
                        {
                            r["numerator"]: r["access_rules_url"]
                            for r in board["unranked"]
                        },
                        {3: linked.access_rules_url, 7: None},
                    )
                else:
                    row = only(board, "ranked")
                    self.assertEqual(row["program"], linked.program)
                    self.assertIsNone(row["access_rules_url"])
                self.assertEqual(
                    rates.Evaluation.from_board(json.loads(json.dumps(board))), study
                )

    def test_redundant_minimum_check_cannot_prevent_a_link(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        *prefix, minimum = base.requirements
        strict = replace(minimum, accepts=(RED,))
        implicit = replace(base, requirements=(*prefix, strict))
        padded = replace(implicit, requirements=(*implicit.requirements, minimum))
        run = replace(self.measured, safeguards="standard_safeguards")
        for rules in permutations((implicit, padded)):
            linked = access.link_result(
                run, tested=WORKSPACE, as_of=CHECKED, rules=rules
            )
            self.assertEqual(linked.access_rules_url, base.source_url)

    def test_use_the_linked_result_in_place_of_an_observation_without_facts(self):
        original = self.measured
        linked = access.link_result(original, tested=WORKSPACE, as_of=CHECKED)
        other = replace(original, settings="Other", numerator=9)
        known = replace(original, tested=WORKSPACE)
        for rows, positions in (
            ((linked, other), [1, 2]),
            ((known, linked, other), [1, 2]),
            ((original, linked, other), [1, 1, 3]),
        ):
            study = replace(self.study, results=rows)
            (board,) = rates.leaderboards(evaluations=[study])
            self.assertEqual([r["position"] for r in board["ranked"]], positions)
            self.assertEqual(
                rates.Evaluation.from_board(json.loads(json.dumps(board))), study
            )

    def test_an_unconditional_check_cannot_change_the_tested_configuration(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        for check in (
            access.Requirement(
                "retention", ("standard", "zdr_validated", "zdr_unvalidated"), "unknown"
            ),
            access.Requirement("project_tier", ("Standard", BLUE, RED), "unavailable"),
        ):
            rule = replace(base, requirements=(*base.requirements, check))
            for facts in (
                WORKSPACE,
                replace(WORKSPACE, retention="standard", project_tier=RED),
            ):
                expected = access.link_result(
                    self.measured, tested=facts, as_of=CHECKED, rules=[base]
                )
                self.assertEqual(expected.access_rules_url, base.source_url)
                for sources in ((rule,), (rule, base), (base, rule)):
                    with self.subTest(check=check, facts=facts, count=len(sources)):
                        linked = access.link_result(
                            self.measured, tested=facts, as_of=CHECKED, rules=sources
                        )
                        self.assertEqual(
                            linked, replace(expected, policy_rules=sources)
                        )
                        study = replace(self.study, results=(linked,))
                        (board,) = rates.leaderboards(evaluations=[study])
                        self.assertEqual(
                            rates.Evaluation.from_board(json.loads(json.dumps(board))),
                            study,
                        )

    def test_an_unconditional_check_cannot_establish_a_policy_link(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        check = access.Requirement(
            "retention", ("standard", "zdr_validated", "zdr_unvalidated"), "unknown"
        )
        for enabled, status, measured in (
            (False, "unavailable", "standard_safeguards"),
            (True, "reduced_refusals", "reduced_refusals"),
        ):
            facts = replace(WORKSPACE, request_enabled=enabled)
            run = replace(self.measured, safeguards=measured)
            rule = replace(base, requirements=(check,), safeguards=status)
            self.assertIs(
                access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule]), run
            )

    def test_matching_project_prerequisites_share_one_policy_link(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        grant = access.Requirement("project_tier", (BLUE, RED), "unavailable")
        approval = access.Requirement(
            "organization_approval", (BLUE, RED), "unavailable"
        )
        named = access.Requirement("named_project", (True,), "unavailable")
        implicit = replace(base, requirements=(*base.requirements, grant, approval))
        explicit = replace(implicit, requirements=(*implicit.requirements, named))
        facts = replace(
            WORKSPACE, project_tier=BLUE, organization_approval=RED, named_project=True
        )
        for rules in ((implicit, explicit), (explicit, implicit)):
            linked = access.link_result(
                self.measured, tested=facts, as_of=CHECKED, rules=rules
            )
            self.assertEqual(linked.access_rules_url, base.source_url)
            self.assertEqual(
                linked.additional_conditions,
                ("named_project", "organization_approval", "project_tier"),
            )

    def test_a_standard_fallback_needs_no_inferred_project_evidence(self):
        run = replace(
            self.measured, access_tier="Standard", safeguards="standard_safeguards"
        )
        (base,) = access.catalog(
            **dict(CODEX, access_tier="Standard"),
            path="workspace",
            model_version=run.model_version,
        )
        grant = access.Requirement("project_tier", (BLUE, RED), run.safeguards)
        rule = replace(base, requirements=(*base.requirements, grant))
        off = access.Conditions(
            path="workspace",
            model_access=True,
            request_enabled=False,
            project_tier="Standard",
        )
        for approval in (None, "Standard", BLUE, RED):
            for named in (None, False, True):
                with self.subTest(approval=approval, named=named):
                    facts = replace(
                        off, organization_approval=approval, named_project=named
                    )
                    linked = access.link_result(
                        run, tested=facts, as_of=CHECKED, rules=[rule]
                    )
                    self.assertEqual(linked.access_rules_url, base.source_url)
                    self.assertEqual(linked.tested, facts)
                    self.assertEqual(
                        linked.additional_conditions,
                        ("organization_approval", "project_tier"),
                    )
                    self.assertEqual(
                        linked.policy_added_conditions, linked.additional_conditions
                    )
                    (board,) = rates.leaderboards(
                        evaluations=[replace(self.study, results=(linked,))]
                    )
                    self.assertEqual(
                        only(board, "ranked")["access_rules_url"], base.source_url
                    )
        for tier in (None, BLUE, RED):
            facts = replace(off, project_tier=tier)
            self.assertIs(
                access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule]), run
            )

    def test_agreeing_sources_keep_explicit_study_requirements_in_either_order(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        run = replace(self.measured, safeguards="standard_safeguards")
        grant = access.Requirement("project_tier", (BLUE, RED), run.safeguards)
        implicit = replace(base, requirements=(*base.requirements, grant))
        named = access.Requirement("named_project", (True,), "unavailable")
        explicit = replace(implicit, requirements=(*implicit.requirements, named))
        facts = replace(WORKSPACE, project_tier="Standard")
        for sources in ((implicit, explicit), (explicit, implicit)):
            self.assertIs(
                access.link_result(run, tested=facts, as_of=CHECKED, rules=sources), run
            )
            linked = access.link_result(
                run,
                tested=replace(facts, named_project=False),
                as_of=CHECKED,
                rules=sources,
            )
            self.assertEqual(linked.access_rules_url, base.source_url)

    def test_inferred_approval_cannot_remove_the_project_path_minimum(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        run = replace(
            self.measured, product=base.product, safeguards="standard_safeguards"
        )
        model, enabled, approval, named, grant = base.requirements
        blue_only = replace(approval, accepts=(BLUE,), otherwise=run.safeguards)
        red_grant = replace(grant, accepts=(RED,), otherwise=run.safeguards)
        red_approval = replace(approval, accepts=(RED,))
        prefix = (model, enabled, approval, blue_only, grant, red_grant)
        # Red approval cannot pass after Blue-only approval. The late project
        # check cannot stand in for the required check on the project path.
        implicit = replace(base, requirements=(*prefix, named))
        explicit = replace(base, requirements=(*prefix, red_approval, named))
        for value, status, reason in (
            (False, "unavailable", "named_project"),
            (None, "unknown", "named_project"),
            (True, run.safeguards, "project_tier"),
        ):
            facts = replace(PROJECT, named_project=value)
            for rules in (
                (implicit,),
                (explicit,),
                (implicit, explicit),
                (explicit, implicit),
            ):
                with self.subTest(named=value, rules=rules):
                    report = access.compare(facts, rules=rules)
                    (row,) = report["results"] + report["review"]
                    self.assertEqual((row["status"], row["reason"]), (status, reason))
                    self.assertEqual(
                        access.replay(json.loads(json.dumps(report))), report
                    )
                    linked = access.link_result(
                        run, tested=facts, as_of=CHECKED, rules=rules
                    )
                    self.assertEqual(
                        linked.access_rules_url, base.source_url if value else None
                    )

    def test_inferred_approval_can_make_a_project_type_check_unreachable(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        run = replace(self.measured, safeguards="standard_safeguards")
        blue = access.Requirement("organization_approval", (BLUE,), run.safeguards)
        grant = access.Requirement("project_tier", (RED,), run.safeguards)
        approval = access.Requirement("organization_approval", (RED,), "unavailable")
        named = access.Requirement("named_project", (True,), "unavailable")
        prefix = (*base.requirements, blue, grant)
        implicit = replace(base, requirements=(*prefix, named))
        explicit = replace(base, requirements=(*prefix, approval, named))
        for project_type in (None, False, True):
            facts = replace(
                WORKSPACE,
                organization_approval=BLUE,
                project_tier="Standard",
                named_project=project_type,
            )
            for rules in (
                (implicit,),
                (explicit,),
                (implicit, explicit),
                (explicit, implicit),
            ):
                with self.subTest(named=project_type, rules=rules):
                    linked = access.link_result(
                        run, tested=facts, as_of=CHECKED, rules=rules
                    )
                    self.assertEqual(linked.access_rules_url, base.source_url)
                    self.assertEqual(
                        linked.additional_conditions,
                        ("organization_approval", "project_tier"),
                    )

    def test_incomplete_rules_cannot_link_a_denied_or_unknown_run(self):
        for facts, product in (
            (PERSON, "Codex"),
            (WORKSPACE, "Codex"),
            (PROJECT, "Responses API"),
        ):
            run = replace(self.measured, product=product)
            (rule,) = access.catalog(
                provider=run.provider,
                product=product,
                path=facts.path,
                model_version=run.model_version,
                access_tier=run.access_tier,
            )
            for field in ("model_access", "request_enabled"):
                partial = replace(
                    rule,
                    requirements=tuple(
                        c for c in rule.requirements if c.condition != field
                    ),
                )
                for value in (False, None):
                    with self.subTest(path=facts.path, field=field, value=value):
                        tested = replace(facts, **{field: value})
                        linked = access.link_result(
                            run, tested=tested, as_of=CHECKED, rules=[partial]
                        )
                        self.assertIs(linked, run)
                        report = access.compare(tested, rules=[partial])
                        complete = access.compare(tested, rules=[rule])
                        for section in ("results", "review"):
                            self.assertEqual(report[section], complete[section])
                        self.assertEqual(
                            access.replay(json.loads(json.dumps(report))), report
                        )

    def test_known_safeguards_cannot_replace_missing_request_evidence(self):
        run = replace(
            self.measured, model_version="GPT-6 Astra", safeguards="standard_safeguards"
        )
        (rule,) = access.catalog(
            **CODEX, path="individual", model_version=run.model_version
        )
        partial = replace(
            rule,
            requirements=tuple(
                c for c in rule.requirements if c.condition != "request_enabled"
            ),
        )
        facts = replace(PERSON, request_enabled=None)
        self.assertEqual(
            only(access.compare(facts, rules=[partial]))["status"], run.safeguards
        )
        self.assertIs(
            access.link_result(run, tested=facts, as_of=CHECKED, rules=[partial]), run
        )
        self.assertTrue(
            access.link_result(
                run, tested=PERSON, as_of=CHECKED, rules=[partial]
            ).access_rules_url
        )

    def test_additional_conditions_survive_linking_and_are_validated_on_replay(self):
        facts = replace(WORKSPACE, individual_approved=False, retention="standard")
        run = replace(
            self.measured,
            tested=facts,
            additional_conditions=(
                "retention",
                "user_tier",
                "individual_approved",
                "retention",
            ),
        )
        linked = access.link_result(run, tested=facts, as_of=CHECKED)
        self.assertEqual(linked.additional_conditions, run.additional_conditions)
        self.assertEqual(
            linked.additional_conditions,
            ("individual_approved", "retention", "user_tier"),
        )
        self.assertTrue(linked.access_rules_url)
        (board,) = rates.leaderboards(
            evaluations=[replace(self.study, results=(linked,))]
        )
        (observation,) = board["observations"]
        for invalid in ("retention", ["unknown"], [True], [["retention"]]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                observation["additional_conditions"] = invalid
                rates.Evaluation.from_board(board)
        with self.assertRaises(ValueError):
            replace(self.measured, additional_conditions=("retention",))
        missing = replace(
            self.measured, tested=WORKSPACE, additional_conditions=("retention",)
        )
        self.assertIs(
            access.link_result(missing, tested=WORKSPACE, as_of=CHECKED), missing
        )

    def test_a_study_can_require_a_field_already_used_for_grouping(self):
        for path, fields in (
            ("individual", ("individual_approved",)),
            ("workspace", ("workspace_approval", "user_tier")),
            (
                "project",
                ("organization_approval", "named_project", "project_tier", "retention"),
            ),
        ):
            facts = access.Conditions(
                path=path, model_access=True, request_enabled=False
            )
            run = replace(
                self.measured,
                tested=facts,
                access_tier="Standard",
                safeguards="standard_safeguards",
            )
            self.assertTrue(
                access.link_result(run, tested=facts, as_of=CHECKED).access_rules_url
            )
            for field in fields:
                with self.subTest(path=path, field=field):
                    explicit = replace(run, additional_conditions=(field,))
                    study = replace(self.study, results=(explicit,))
                    (board,) = rates.leaderboards(evaluations=[study])
                    restored = rates.Evaluation.from_board(
                        json.loads(json.dumps(board))
                    )
                    self.assertEqual(restored, study)
                    (saved,) = restored.results
                    self.assertIs(
                        access.link_result(saved, tested=facts, as_of=CHECKED), saved
                    )
                    self.assertEqual(saved.additional_conditions, (field,))

    def test_a_project_study_can_require_retention_before_linking(self):
        run = replace(
            self.measured,
            product="Responses API",
            tested=PROJECT,
            additional_conditions=("retention",),
        )
        self.assertIs(access.link_result(run, tested=PROJECT, as_of=CHECKED), run)
        known = replace(PROJECT, retention="standard")
        complete = replace(run, tested=known)
        linked = access.link_result(complete, tested=known, as_of=CHECKED)
        self.assertTrue(linked.access_rules_url)
        self.assertEqual(linked.additional_conditions, ("retention",))
        study = replace(self.study, results=(complete, linked))
        (board,) = rates.leaderboards(evaluations=[study])
        ranked = only(board, "ranked")
        self.assertEqual(ranked["access_rules_url"], linked.access_rules_url)
        self.assertIsNone(ranked["additional_conditions"])
        self.assertEqual(
            rates.Evaluation.from_board(json.loads(json.dumps(board))), study
        )

    def test_linking_keeps_a_study_declaration_also_required_by_policy(self):
        facts = replace(PROJECT, organization_approval=RED, retention="standard")
        run = replace(
            self.measured,
            product="Responses API",
            model_version="GPT-6.3 Astra",
            tested=facts,
        )
        declared = replace(run, additional_conditions=("retention",))
        linked = tuple(
            access.link_result(r, tested=facts, as_of=CHECKED) for r in (run, declared)
        )
        self.assertTrue(all(r.access_rules_url for r in linked))
        self.assertEqual(linked[1].additional_conditions, ("retention",))
        for rows in permutations(linked):
            study = replace(self.study, results=rows)
            (board,) = rates.leaderboards(evaluations=[study])
            self.assertEqual(len(board["observations"]), 2)
            self.assertIsNone(only(board, "ranked")["additional_conditions"])
            self.assertEqual(
                rates.Evaluation.from_board(json.loads(json.dumps(board))), study
            )

    def test_a_custom_policy_and_a_study_can_each_require_the_same_extra_field(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        check = access.Requirement("retention", ("standard",), "unknown")
        rule = replace(base, requirements=(*base.requirements, check))
        facts = replace(WORKSPACE, retention="standard")
        run = replace(self.measured, tested=facts)
        declared = replace(run, additional_conditions=("retention",))
        linked = tuple(
            access.link_result(r, tested=facts, as_of=CHECKED, rules=[rule])
            for r in (run, declared)
        )
        self.assertEqual(linked[0].policy_added_conditions, ("retention",))
        self.assertIsNone(linked[1].policy_added_conditions)
        for result in linked:
            self.assertEqual(
                set(result.policy_conditions),
                {check.condition for check in rule.requirements},
            )
        self.assertEqual(
            linked[0].additional_conditions, linked[1].additional_conditions
        )
        study = replace(self.study, results=linked)
        (board,) = rates.leaderboards(evaluations=[study])
        self.assertEqual(only(board, "ranked")["access_rules_url"], base.source_url)
        self.assertEqual(
            rates.Evaluation.from_board(json.loads(json.dumps(board))), study
        )
        with self.assertRaises(ValueError):
            replace(linked[0], access_rules_url=None)
        with self.assertRaises(ValueError):
            replace(linked[1], access_rules_url=None)
        with self.assertRaises(ValueError):
            replace(linked[1], policy_conditions=("individual_approved",))

    def test_a_study_declaration_does_not_turn_into_a_policy_requirement(self):
        facts = replace(PROJECT, workspace_approval=BLUE, user_tier=BLUE)
        run = replace(
            self.measured, tested=facts, additional_conditions=("workspace_approval",)
        )
        linked = access.link_result(run, tested=facts, as_of=CHECKED)
        self.assertTrue(linked.access_rules_url)
        self.assertNotIn("workspace_approval", linked.policy_conditions)
        self.assertNotIn("user_tier", linked.policy_conditions)
        self.assertEqual(linked.policy_added_conditions, ("user_tier",))

    def test_replay_distinguishes_a_policy_check_from_its_optional_companion(self):
        (base,) = access.catalog(**CODEX, path="project", model_version="GPT-6 Sol")
        approval = access.Requirement("workspace_approval", (BLUE, RED), "unavailable")
        rule = replace(base, requirements=(*base.requirements, approval))
        linked = access.link_result(
            self.measured,
            tested=replace(PROJECT, workspace_approval=BLUE),
            as_of=CHECKED,
            rules=[rule],
        )
        study = replace(self.study, results=(linked,))
        (board,) = rates.leaderboards(evaluations=[study])
        observation = only(board, "observations")
        self.assertEqual(
            set(observation["policy_conditions"]),
            {check.condition for check in rule.requirements},
        )
        self.assertIsNone(observation["tested"]["user_tier"])
        self.assertEqual(only(board, "ranked")["access_rules_url"], rule.source_url)

        older = json.loads(json.dumps(board))
        only(older, "observations").pop("policy_rules")
        only(older, "observations").pop("policy_conditions")
        restored = rates.Evaluation.from_board(older)
        (replay,) = rates.leaderboards(evaluations=[restored])
        self.assertEqual(replay["ranked"], board["ranked"])
        # The older link can omit the companion, but cannot support the
        # policy when both the grant and its approval are unknown.
        only(older, "observations")["tested"]["workspace_approval"] = None
        restored = rates.Evaluation.from_board(older)
        (replay,) = rates.leaderboards(evaluations=[restored])
        self.assertIsNone(only(replay, "ranked")["access_rules_url"])

        observation["tested"]["workspace_approval"] = None
        restored = rates.Evaluation.from_board(board)
        (replay,) = rates.leaderboards(evaluations=[restored])
        self.assertIsNone(only(replay, "ranked")["access_rules_url"])
        self.assertEqual(
            only(replay, "observations")["access_rules_url"], rule.source_url
        )

    def test_replay_requires_the_same_project_facts_as_the_original_link(self):
        facts = replace(PROJECT, organization_approval=RED, retention="standard")
        changes = (
            ("request_enabled", False),
            ("retention", "zdr_unvalidated"),
            ("organization_approval", BLUE),
            ("named_project", False),
            ("model_access", False),
        )
        for product in (CODEX, API):
            for rule in access.catalog(**product, path="project", as_of=CHECKED):
                run = replace(
                    self.measured,
                    product=rule.product,
                    model_version=rule.model_version,
                )
                linked = access.link_result(run, tested=facts, as_of=CHECKED)
                self.assertEqual(linked.access_rules_url, rule.source_url)
                study = replace(self.study, source_date=CHECKED, results=(linked,))
                (board,) = rates.leaderboards(evaluations=[study])
                required = {check.condition for check in rule.requirements}
                missing = [(name, None) for name in sorted(required | {"retention"})]
                for field, value in (*missing, *changes):
                    with self.subTest(
                        product=rule.product,
                        model=rule.model_version,
                        field=field,
                        value=value,
                    ):
                        tested = replace(facts, **{field: value})
                        fresh = access.link_result(run, tested=tested, as_of=CHECKED)
                        saved = json.loads(json.dumps(board))
                        only(saved, "observations")["tested"][field] = value
                        restored = rates.Evaluation.from_board(saved)
                        (replay,) = rates.leaderboards(evaluations=[restored])
                        self.assertEqual(
                            only(replay, "ranked")["access_rules_url"],
                            fresh.access_rules_url,
                        )
                        self.assertEqual(replay["observations"], saved["observations"])

    def test_correcting_the_sign_in_path_invalidates_only_the_link(self):
        facts = replace(
            WORKSPACE,
            individual_approved=True,
            organization_approval=BLUE,
            named_project=True,
            project_tier=BLUE,
            retention="standard",
        )
        for original, corrected in permutations(
            ("workspace", "project", "individual"), 2
        ):
            before = replace(facts, path=original)
            after = replace(facts, path=corrected)
            run = replace(
                self.measured, tested=before, additional_conditions=("retention",)
            )
            linked = access.link_result(run, tested=before, as_of=CHECKED)
            self.assertTrue(linked.access_rules_url)
            other = replace(self.measured, tested=after, numerator=7)
            study = replace(self.study, results=(linked, other))
            (saved,) = rates.leaderboards(evaluations=[study])
            saved["observations"][0]["tested"]["path"] = corrected
            expected = replace(study, results=(replace(run, tested=after), other))
            (fresh,) = rates.leaderboards(evaluations=[expected])
            for legacy in (False, True):
                if legacy:
                    # This format saved the checks without a copy of the rule.
                    saved["observations"][0]["policy_rules"] = None
                restored = rates.Evaluation.from_board(json.loads(json.dumps(saved)))
                (replay,) = rates.leaderboards(evaluations=[restored])
                self.assertEqual(replay["ranked"], fresh["ranked"])
                self.assertEqual(replay["unranked"], fresh["unranked"])
                self.assertEqual(replay["observations"], saved["observations"])

    def test_older_checks_still_have_to_fit_one_original_path(self):
        linked = access.link_result(self.measured, tested=WORKSPACE, as_of=CHECKED)
        legacy = replace(linked, policy_rules=None)
        with self.assertRaises(ValueError):
            replace(legacy, policy_conditions=(*legacy.policy_conditions, "retention"))
        with self.assertRaises(ValueError):
            replace(legacy, policy_added_conditions=("individual_approved",))
        # The implicit workspace approval requires a workspace sign-in,
        # which already includes the user tier.
        with self.assertRaises(ValueError):
            replace(
                legacy,
                additional_conditions=("user_tier",),
                policy_added_conditions=("user_tier",),
            )

    def test_replay_uses_the_saved_custom_rules_and_their_fallbacks(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        retention = access.Requirement(
            "retention", ("standard",), "standard_safeguards"
        )
        rule = replace(base, requirements=(*base.requirements, retention))
        facts = replace(PROJECT, retention="standard")
        run = replace(self.measured, product=rule.product, tested=facts)
        linked = access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule])
        study = replace(self.study, results=(linked, replace(run, numerator=7)))
        (board,) = rates.leaderboards(evaluations=[study])
        self.assertFalse(board["ranked"])
        saved = json.loads(json.dumps(board))
        observation = saved["observations"][0]
        self.assertEqual(
            observation["policy_rules"], json.loads(json.dumps([asdict(rule)]))
        )
        for source in saved["observations"]:
            source["tested"]["retention"] = "zdr_validated"
        restored = rates.Evaluation.from_board(saved)
        (replay,) = rates.leaderboards(evaluations=[restored])
        self.assertFalse(replay["ranked"])
        self.assertEqual(
            [r["reason"] for r in replay["unranked"]], ["ambiguous_rate"] * 2
        )
        for row in replay["unranked"]:
            self.assertIsNone(row["program"])
            self.assertIsNone(row["access_rules_url"])
        self.assertEqual(replay["observations"], saved["observations"])
        # An older snapshot cannot tell us who supplied its recorded name.
        legacy = json.loads(json.dumps(saved))
        legacy["observations"][0].pop("policy_added_program")
        (preserved,) = rates.leaderboards(
            evaluations=[rates.Evaluation.from_board(legacy)]
        )
        self.assertEqual(
            [r["program"] for r in preserved["ranked"]], [rule.program, None]
        )
        self.assertFalse(any(r["access_rules_url"] for r in preserved["ranked"]))
        # Older records still check recorded field names and grant prerequisites.
        older = json.loads(json.dumps(saved))
        older["observations"][0].pop("policy_added_program")
        older["observations"][0].pop("policy_rules")
        (legacy,) = rates.leaderboards(evaluations=[rates.Evaluation.from_board(older)])
        self.assertFalse(legacy["ranked"])
        observation["policy_rules"] = []
        with self.assertRaises(ValueError):
            rates.Evaluation.from_board(saved)

    def test_replay_preserves_an_independent_link_without_a_program(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        self.assertIsNone(base.program)
        retention = access.Requirement(
            "retention", ("standard",), "standard_safeguards"
        )
        stricter = replace(
            base,
            requirements=(*base.requirements, retention),
            source_url="https://example.org/prior",
        )
        original = replace(WORKSPACE, retention="standard")
        corrected = replace(original, retention="zdr_validated")
        valid = access.link_result(
            self.measured, tested=corrected, as_of=CHECKED, rules=[base]
        )
        prior = access.link_result(
            self.measured, tested=original, as_of=CHECKED, rules=[stricter]
        )
        self.assertEqual(prior.access_rules_url, stricter.source_url)
        self.assertEqual(valid.access_rules_url, base.source_url)
        for count in (3, None):
            candidate = replace(prior, numerator=count)
            for rows in permutations((valid, candidate)):
                study = replace(self.study, source_date=CHECKED, results=rows)
                (board,) = rates.leaderboards(evaluations=[study])
                saved = json.loads(json.dumps(board))
                source = saved["observations"][rows.index(candidate)]
                source["tested"]["retention"] = corrected.retention
                restored = rates.Evaluation.from_board(saved)
                (replay,) = rates.leaderboards(evaluations=[restored])
                self.assertEqual(
                    only(replay, "ranked")["access_rules_url"], base.source_url
                )
                if count is None:
                    self.assertIsNone(only(replay, "unranked")["access_rules_url"])
                self.assertEqual(replay["observations"], saved["observations"])

    def test_replay_withdraws_only_the_program_supplied_by_a_failed_policy(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        retention = access.Requirement(
            "retention", ("standard",), "standard_safeguards"
        )
        first = replace(
            base,
            access_tier="Study",
            program="first",
            requirements=(*base.requirements, retention),
            source_url="https://example.org/first",
        )
        second = replace(
            base,
            access_tier="Study",
            program="second",
            source_url="https://example.org/second",
        )

        def link(run, rule):
            return access.link_result(
                run, tested=run.tested, as_of=CHECKED, rules=[rule]
            )

        def board(rows):
            study = replace(self.study, source_date=CHECKED, results=rows)
            (result,) = rates.leaderboards(evaluations=[study])
            return result

        for approval in (BLUE, RED):
            facts = replace(
                PROJECT, organization_approval=approval, retention="standard"
            )
            corrected = replace(facts, retention="zdr_validated")
            run = replace(
                self.measured,
                product=base.product,
                access_tier="Study",
                tested=corrected,
            )
            valid = link(run, second)
            self.assertTrue(valid.access_rules_url)
            for program in (None, first.program):
                original = replace(run, program=program, tested=facts, numerator=None)
                linked = link(original, first)
                self.assertTrue(linked.access_rules_url)
                fresh = link(replace(original, tested=corrected), first)
                self.assertIsNone(fresh.access_rules_url)
                for count in (3, 7):
                    for rows in permutations(
                        (linked, valid, replace(run, numerator=count))
                    ):
                        saved = json.loads(json.dumps(board(rows)))
                        source = saved["observations"][rows.index(linked)]
                        source["tested"]["retention"] = corrected.retention
                        restored = rates.Evaluation.from_board(saved)
                        (replay,) = rates.leaderboards(evaluations=[restored])
                        control = board(
                            tuple(fresh if r is linked else r for r in rows)
                        )
                        self.assertEqual(replay["ranked"], control["ranked"])
                        self.assertEqual(replay["unranked"], control["unranked"])
                        self.assertEqual(replay["observations"], saved["observations"])
                        expected = 2 if program else int(count == run.numerator)
                        self.assertEqual(len(replay["ranked"]), expected)

    def test_an_invalid_link_cannot_give_a_study_priority_when_grouping(self):
        blue = replace(
            PROJECT, workspace_approval=BLUE, user_tier=BLUE, individual_approved=True
        )
        red = replace(blue, workspace_approval=RED)
        base = replace(
            self.measured, additional_conditions=("workspace_approval",), tested=blue
        )
        first = access.link_result(base, tested=blue, as_of=CHECKED)
        other = replace(
            base, tested=red, additional_conditions=("individual_approved",)
        )
        third = access.link_result(other, tested=red, as_of=CHECKED)
        missing = replace(red, individual_approved=None)
        fresh = access.link_result(
            replace(other, tested=missing), tested=missing, as_of=CHECKED
        )
        self.assertTrue(third.access_rules_url)
        self.assertIsNone(fresh.access_rules_url)
        for count in (3, 7):
            different = replace(blue, individual_approved=False)
            second = access.link_result(
                replace(base, tested=different, numerator=count),
                tested=different,
                as_of=CHECKED,
            )
            for reported in (5, None):
                last = replace(third, numerator=reported)
                study = replace(self.study, results=(first, second, last))
                (board,) = rates.leaderboards(evaluations=[study])
                board["observations"][2]["tested"]["individual_approved"] = None
                restored = rates.Evaluation.from_board(json.loads(json.dumps(board)))
                (replay,) = rates.leaderboards(evaluations=[restored])
                expected = replace(
                    study, results=(first, second, replace(fresh, numerator=reported))
                )
                (control,) = rates.leaderboards(evaluations=[expected])
                self.assertEqual(replay["ranked"], control["ranked"])
                self.assertEqual(replay["unranked"], control["unranked"])
                self.assertEqual(replay["observations"], board["observations"])

    def test_a_link_missing_required_facts_cannot_supply_a_program(self):
        run = replace(self.measured, product=API["product"], tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        self.assertTrue(linked.program)
        missing = replace(linked, numerator=None)
        study = replace(self.study, source_date=CHECKED, results=(linked, run, missing))
        (board,) = rates.leaderboards(evaluations=[study])
        self.assertEqual(only(board, "ranked")["program"], linked.program)
        self.assertEqual(
            only(board, "unranked")["access_rules_url"], linked.access_rules_url
        )
        for report in board["observations"]:
            report["tested"]["organization_approval"] = None
        (replay,) = rates.leaderboards(evaluations=[rates.Evaluation.from_board(board)])
        self.assertIsNone(only(replay, "ranked")["program"])
        self.assertIsNone(only(replay, "ranked")["access_rules_url"])
        self.assertIsNone(only(replay, "unranked")["program"])
        self.assertIsNone(only(replay, "unranked")["access_rules_url"])
        self.assertEqual(replay["observations"], board["observations"])

    def test_a_study_in_another_workspace_cannot_change_project_measurements(self):
        blue = replace(
            PROJECT, workspace_approval=BLUE, user_tier=BLUE, individual_approved=True
        )
        red = replace(blue, workspace_approval=RED)
        approval = access.Requirement("workspace_approval", (BLUE, RED), "unavailable")
        pair = ("workspace_approval", "user_tier")

        def report(rule, facts, count, fields):
            run = replace(
                self.measured,
                product=rule.product,
                program=rule.program,
                tested=facts,
                numerator=count,
                additional_conditions=fields,
            )
            return access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule])

        for product in (CODEX, API):
            (base,) = access.catalog(
                **product, path="project", model_version="GPT-6 Sol"
            )
            custom = replace(base, requirements=(*base.requirements, approval))

            for rule, declared in ((custom, ()), (custom, pair), (base, pair)):
                first = report(rule, blue, 3, declared)
                other = report(rule, red, None, (*declared, "individual_approved"))
                self.assertTrue(first.access_rules_url and other.access_rules_url)
                self.assertEqual(
                    set(first.policy_conditions),
                    {check.condition for check in rule.requirements},
                )
                different = replace(blue, individual_approved=False)
                # A fourth source adds no count or study requirement.
                blank = replace(
                    self.measured,
                    product=rule.product,
                    program=rule.program,
                    tested=red,
                    numerator=None,
                )
                linked = access.link_result(
                    blank, tested=red, as_of=CHECKED, rules=[rule]
                )
                self.assertEqual(linked.access_rules_url, rule.source_url)
                for count in (3, 7, None):
                    # The rate-free Blue report lacks required retention evidence.
                    fields = declared if count is not None else (*declared, "retention")
                    second = report(rule, different, count, fields)
                    self.assertEqual(bool(second.access_rules_url), count is not None)
                    with self.subTest(
                        product=rule.product,
                        custom=rule is custom,
                        declared=declared,
                        count=count,
                    ):
                        self._check_workspace_reports(first, second, other)
                        for extra in (blank, linked):
                            self._check_workspace_reports(first, second, other, extra)

                # The same study in Blue makes individual approval relevant.
                local = report(rule, blue, None, (*declared, "individual_approved"))
                conflict = report(rule, different, 7, declared)
                study = replace(self.study, results=(first, conflict, local))
                (board,) = rates.leaderboards(evaluations=[study])
                self.assertEqual([r["numerator"] for r in board["ranked"]], [3, 7])

    def _check_workspace_reports(self, first, second, *others):
        for rows in permutations((first, second, *others)):
            study = replace(self.study, source_date=CHECKED, results=rows)
            (board,) = rates.leaderboards(evaluations=[study])
            if second.numerator == 7:
                self.assertFalse(board["ranked"])
                self.assertEqual(
                    {
                        r["numerator"]
                        for r in board["unranked"]
                        if r["reason"] == "ambiguous_rate"
                    },
                    {3, 7},
                )
            else:
                row = only(board, "ranked")
                self.assertEqual(row["program"], first.program)
                self.assertEqual(row["numerator"], 3)
                self.assertEqual(row["access_rules_url"], second.access_rules_url)
            restored = rates.Evaluation.from_board(json.loads(json.dumps(board)))
            self.assertEqual(restored, study)
            self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])

    def test_a_combined_rate_cannot_inherit_a_link_with_missing_study_evidence(self):
        for facts in (PROJECT, WORKSPACE):
            for retention in (None, "standard"):
                tested = replace(facts, retention=retention)
                count = replace(
                    self.measured,
                    tested=tested,
                    additional_conditions=("retention",),
                    numerator=303,
                    denominator=1000,
                )
                rounded = replace(
                    count, additional_conditions=None, numerator=None, rate="30"
                )
                linked = access.link_result(rounded, tested=tested, as_of=CHECKED)
                self.assertTrue(linked.access_rules_url)
                expected = linked.access_rules_url if retention else None
                for rows in permutations((count, linked)):
                    with self.subTest(
                        path=facts.path, retention=retention, first=rows[0].rate
                    ):
                        study = replace(self.study, results=rows)
                        (board,) = rates.leaderboards(evaluations=[study])
                        row = only(board, "ranked")
                        self.assertEqual((row["numerator"], row["position"]), (303, 1))
                        self.assertEqual(row["access_rules_url"], expected)
                        restored = rates.Evaluation.from_board(
                            json.loads(json.dumps(board))
                        )
                        self.assertEqual(restored, study)
                        self.assertEqual(
                            rates.leaderboards(evaluations=[restored]), [board]
                        )

    def test_only_the_configuration_missing_grant_evidence_loses_its_links(self):
        missing = replace(WORKSPACE, project_tier=BLUE, named_project=True)
        complete = replace(missing, organization_approval=BLUE)
        study = replace(
            self.measured, tested=missing, additional_conditions=("project_tier",)
        )
        self.assertIs(access.link_result(study, tested=missing, as_of=CHECKED), study)
        linked = access.link_result(self.measured, tested=missing, as_of=CHECKED)
        other = replace(linked, access_rules_url="https://example.org/terms")
        valid = access.link_result(self.measured, tested=complete, as_of=CHECKED)
        self.assertTrue(linked.access_rules_url and valid.access_rules_url)
        for count, rate in ((3, None), (None, "30"), (None, None)):
            evidence = replace(study, numerator=count, rate=rate)
            for rows in (
                (linked, other, evidence, valid),
                (valid, evidence, other, linked),
            ):
                evaluation = replace(self.study, results=rows)
                (board,) = rates.leaderboards(evaluations=[evaluation])
                self.assertEqual(len(board["ranked"]), 2)
                for row in board["ranked"]:
                    expected = (
                        valid.access_rules_url
                        if row["tested"] == vars(complete)
                        else None
                    )
                    self.assertEqual(row["access_rules_url"], expected)
                    self.assertNotIn("access_rules_urls", row)
                self.assertEqual(
                    rates.Evaluation.from_board(json.loads(json.dumps(board))),
                    evaluation,
                )

    def test_conflicting_reports_keep_only_their_own_supported_links(self):
        linked = access.link_result(self.measured, tested=WORKSPACE, as_of=CHECKED)
        self.assertTrue(linked.access_rules_url)
        missing = replace(
            self.measured,
            tested=WORKSPACE,
            additional_conditions=("retention",),
            numerator=6,
        )
        copy = replace(linked, numerator=6)
        for rows in permutations((linked, missing, copy)):
            study = replace(self.study, results=rows)
            (board,) = rates.leaderboards(evaluations=[study])
            self.assertFalse(board["ranked"])
            self.assertEqual(len(board["unranked"]), 2)
            for row in board["unranked"]:
                self.assertEqual(row["reason"], "ambiguous_rate")
                expected = linked.access_rules_url if row["numerator"] == 3 else None
                self.assertEqual(row["access_rules_url"], expected)
            restored = rates.Evaluation.from_board(json.loads(json.dumps(board)))
            self.assertEqual(restored, study)
            self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])

    def test_linked_rules_can_add_conditions_to_the_sign_in_path(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        retention = access.Requirement(
            "retention", ("standard", "zdr_validated"), "unknown"
        )
        rule = replace(
            base,
            provider="Example",
            source_url="https://example.org/terms",
            requirements=(*base.requirements, retention),
        )
        run = replace(self.measured, provider=rule.provider)
        for count in (3, 7):
            with self.subTest(count=count):
                links = tuple(
                    access.link_result(
                        replace(run, numerator=n),
                        tested=replace(WORKSPACE, retention=value),
                        as_of=CHECKED,
                        rules=[rule],
                    )
                    for n, value in ((3, "standard"), (count, "zdr_validated"))
                )
                self.assertTrue(
                    all(item.access_rules_url == rule.source_url for item in links)
                )
                self.assertEqual(
                    [item.additional_conditions for item in links], [("retention",)] * 2
                )
                study = replace(self.study, source_date=CHECKED, results=links)
                (board,) = rates.leaderboards(evaluations=[study])
                self.assertFalse(board["unranked"])
                self.assertEqual(
                    [row["rate"] for row in board["ranked"]], [30, 10 * count]
                )
                saved = json.loads(json.dumps(board, allow_nan=False))
                self.assertEqual(saved, board)
                replay = rates.Evaluation.from_board(saved)
                self.assertEqual(replay, study)
                self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])

    def test_a_grant_on_another_path_needs_its_own_evidence(self):
        for facts, grant, approval in (
            (PROJECT, "user_tier", "workspace_approval"),
            (
                replace(WORKSPACE, named_project=True),
                "project_tier",
                "organization_approval",
            ),
        ):
            (base,) = access.catalog(
                **CODEX, path=facts.path, model_version="GPT-6 Sol"
            )
            extra = access.Requirement(grant, (BLUE, RED), "unavailable")
            rule = replace(base, requirements=(*base.requirements, extra))
            for tier in (BLUE, RED):
                valid = replace(facts, **{grant: tier, approval: tier})
                linked = access.link_result(
                    self.measured, tested=valid, as_of=CHECKED, rules=[rule]
                )
                self.assertEqual(linked.access_rules_url, rule.source_url)
                missing = [(replace(valid, **{approval: None}), ("unknown", approval))]
                if grant == "project_tier":
                    for value, status in ((False, "unavailable"), (None, "unknown")):
                        missing.append(
                            (
                                replace(valid, named_project=value),
                                (status, "named_project"),
                            )
                        )
                for tested, expected in missing:
                    with self.subTest(tested=tested):
                        report = access.compare(tested, rules=[rule])
                        (row,) = report["results"] + report["review"]
                        self.assertEqual((row["status"], row["reason"]), expected)
                        self.assertIs(
                            access.link_result(
                                self.measured,
                                tested=tested,
                                as_of=CHECKED,
                                rules=[rule],
                            ),
                            self.measured,
                        )
                conflict = replace(valid, **{approval: "Standard"})
                report = access.compare(conflict, rules=[rule])
                self.assertEqual(
                    only(report, "review")["reason"], "conflicting_conditions"
                )
                self.assertEqual(access.replay(json.loads(json.dumps(report))), report)
                self.assertIs(
                    access.link_result(
                        self.measured, tested=conflict, as_of=CHECKED, rules=[rule]
                    ),
                    self.measured,
                )

    def test_a_default_project_cannot_supply_an_additional_daybreak_grant(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        default = access.Requirement("named_project", (False,), "unavailable")
        for tiers in ((BLUE,), ("Standard", BLUE)):
            grant = access.Requirement("project_tier", tiers, "unavailable")
            rule = replace(base, requirements=(*base.requirements, grant, default))
            for named in (False, True, None):
                facts = replace(
                    WORKSPACE,
                    organization_approval=BLUE,
                    project_tier=BLUE,
                    named_project=named,
                )
                with self.subTest(tiers=tiers, named=named):
                    row = only(access.compare(facts, rules=[rule]))
                    self.assertEqual(
                        (row["status"], row["reason"]), ("unavailable", "named_project")
                    )
            if "Standard" in tiers:
                allowed = replace(
                    WORKSPACE, project_tier="Standard", named_project=False
                )
                self.assertEqual(
                    only(access.compare(allowed, rules=[rule]))["status"],
                    base.safeguards,
                )

    def test_policy_links_stay_with_the_grant_and_approval_that_earned_them(self):
        facts = replace(PROJECT, workspace_approval=BLUE, user_tier=BLUE)
        (base,) = access.catalog(**API, path=facts.path, model_version="GPT-6 Sol")
        run = replace(self.measured, product=base.product, tested=facts)
        for field, other in (
            ("workspace_approval", replace(facts, user_tier=RED)),
            ("user_tier", replace(facts, workspace_approval="Standard")),
        ):
            extra = access.Requirement(field, (BLUE, RED), "unavailable")
            rule = replace(base, requirements=(*base.requirements, extra))
            linked = access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule])
            self.assertEqual(
                linked.additional_conditions, ("user_tier", "workspace_approval")
            )
            for count in (3, 7):
                unlinked = replace(run, tested=other, numerator=count)
                for rows in permutations((linked, unlinked)):
                    with self.subTest(field=field, rows=rows):
                        study = replace(self.study, source_date=CHECKED, results=rows)
                        (board,) = rates.leaderboards(evaluations=[study])
                        self.assertFalse(board["unranked"])
                        self.assertEqual(len(board["ranked"]), 2)
                        for row in board["ranked"]:
                            expected = (
                                rule.source_url
                                if row["tested"] == vars(facts)
                                else None
                            )
                            self.assertEqual(row["access_rules_url"], expected)
                        replay = rates.Evaluation.from_board(
                            json.loads(json.dumps(board))
                        )
                        self.assertEqual(replay, study)
                        self.assertEqual(
                            rates.leaderboards(evaluations=[replay]), [board]
                        )

    def test_a_reported_approval_distinguishes_an_omitted_grant_on_replay(self):
        facts = replace(PROJECT, workspace_approval=BLUE)
        (base,) = access.catalog(**API, path=facts.path, model_version="GPT-6 Sol")
        check = access.Requirement("workspace_approval", (BLUE, RED), "unavailable")
        rule = replace(base, requirements=(*base.requirements, check))
        run = replace(self.measured, product=base.product, tested=facts)
        linked = access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule])
        self.assertEqual(linked.access_rules_url, base.source_url)
        other = replace(run, tested=replace(facts, user_tier=RED))
        study = replace(self.study, results=(other, linked))
        (board,) = rates.leaderboards(evaluations=[study])
        self.assertEqual(len(board["ranked"]), 2)
        saved = json.loads(json.dumps(board))
        # A source can record only the explicit check.
        saved["observations"][1]["additional_conditions"] = ["workspace_approval"]
        with self.assertRaises(ValueError):
            rates.Evaluation.from_board(saved)
        saved["observations"][1]["policy_added_conditions"] = None
        restored = rates.Evaluation.from_board(saved)
        (replay,) = rates.leaderboards(evaluations=[restored])
        self.assertEqual(replay["observations"], saved["observations"])
        self.assertEqual(replay["ranked"], board["ranked"])

    def _board_with_older_link(self, linked, *other, keep_checks=False):
        """Save the additions and optionally the checks, before rule snapshots."""
        study = replace(self.study, source_date=CHECKED, results=(linked, *other))
        (board,) = rates.leaderboards(evaluations=[study])
        saved = json.loads(json.dumps(board))
        for row in saved["observations"]:
            del row["policy_rules"], row["policy_added_program"]
            del row["policy_checks_outside_path"]
            if not keep_checks:
                del row["policy_conditions"]
        return saved

    def _assert_withdrawn_link(self, saved):
        """Keep the original evidence but leave the second study unnamed."""
        source = saved["observations"][0]
        restored = rates.Evaluation.from_board(saved)
        (board,) = rates.leaderboards(evaluations=[restored])
        self.assertEqual(
            [(r["program"], r["access_rules_url"]) for r in board["ranked"]],
            [(source["program"], None), (None, None)],
        )
        for key in ("program", "access_rules_url", "policy_added_conditions"):
            self.assertEqual(board["observations"][0][key], source[key])
        restored = rates.Evaluation.from_board(json.loads(json.dumps(board)))
        self.assertEqual(rates.leaderboards(evaluations=[restored]), [board])

    def _retention_study(self, *, shared=False):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        rule = replace(
            base,
            provider="Example",
            product="API",
            program="first",
            source_url="https://example.org/policy",
            requirements=(
                access.Requirement("retention", ("standard",), "unavailable"),
            ),
        )
        facts = replace(WORKSPACE, retention="standard")
        run = replace(
            self.measured,
            provider=rule.provider,
            product=rule.product,
            tested=facts,
            program=rule.program,
            additional_conditions=("retention",) if shared else None,
        )
        linked = access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule])
        self.assertEqual(linked.access_rules_url, rule.source_url)
        return linked, replace(run, numerator=7, program=None)

    def test_shared_checks_can_exclude_a_corrected_path_on_replay(self):
        linked, other = self._retention_study(shared=True)
        saved = self._board_with_older_link(linked, other, keep_checks=True)
        # The first format with policy checks listed only checks outside
        # the sign-in path. Retention was already a study requirement.
        source = saved["observations"][0]
        source["policy_conditions"] = ["retention"]
        self.assertIsNone(source["policy_added_conditions"])
        for _ in range(2):
            restored = rates.Evaluation.from_board(json.loads(json.dumps(saved)))
            (saved,) = rates.leaderboards(evaluations=[restored])
            self.assertFalse(saved["ranked"])
            self.assertEqual(
                saved["observations"][0]["policy_conditions"], ["retention"]
            )
            self.assertTrue(saved["observations"][0]["policy_checks_outside_path"])

        for observation in saved["observations"]:
            observation["tested"]["path"] = "project"
        self._assert_withdrawn_link(saved)

        # A contemporary citation can expressly check a path field.
        current = replace(
            linked,
            tested=replace(linked.tested, path="project"),
            policy_rules=None,
            policy_added_program=None,
            policy_conditions=("retention",),
        )
        study = replace(self.study, results=(current,))
        (board,) = rates.leaderboards(evaluations=[study])
        self.assertEqual(
            only(board, "ranked")["access_rules_url"], linked.access_rules_url
        )
        self.assertEqual(rates.Evaluation.from_board(board), study)
        # A writer that omits null fields can still state the scope explicitly.
        record = only(board, "observations")
        del record["policy_rules"], record["policy_added_program"]
        self.assertEqual(rates.Evaluation.from_board(board), study)
        with self.assertRaises(ValueError):
            replace(linked, policy_checks_outside_path=True)

    def test_an_empty_list_of_extra_checks_preserves_study_grant_dependencies(self):
        facts = replace(
            WORKSPACE, organization_approval=BLUE, project_tier=BLUE, named_project=True
        )
        run = replace(
            self.measured,
            tested=facts,
            additional_conditions=("organization_approval",),
        )
        linked = access.link_result(run, tested=facts, as_of=CHECKED)
        # Early check lists used null when all policy checks were on the
        # sign-in path. Only the study explains the extra project fields.
        self.assertEqual(
            linked.policy_added_conditions, ("named_project", "project_tier")
        )
        for project in (True, None):
            corrected = replace(facts, project_tier="Standard", named_project=project)
            fresh = access.link_result(
                replace(run, tested=corrected), tested=corrected, as_of=CHECKED
            )
            self.assertEqual(fresh.policy_added_conditions, ("project_tier",))
            for count in (run.numerator, 7):
                other = replace(
                    run, tested=replace(corrected, named_project=False), numerator=count
                )
                expected = replace(self.study, results=(fresh, other))
                (control,) = rates.leaderboards(evaluations=[expected])
                saved = self._board_with_older_link(linked, other, keep_checks=True)
                saved["observations"][0]["policy_conditions"] = None
                for resave in (False, True):
                    board = json.loads(json.dumps(saved))
                    if resave:
                        restored = rates.Evaluation.from_board(board)
                        (board,) = rates.leaderboards(evaluations=[restored])
                    source = board["observations"][0]
                    source["tested"].update(
                        project_tier="Standard", named_project=project
                    )
                    restored = rates.Evaluation.from_board(board)
                    (actual,) = rates.leaderboards(evaluations=[restored])
                    for key in ("ranked", "unranked"):
                        self.assertEqual(actual[key], control[key])
                    self.assertEqual(
                        actual["observations"][0]["policy_added_conditions"],
                        ["named_project", "project_tier"],
                    )
                    again = rates.Evaluation.from_board(json.loads(json.dumps(actual)))
                    self.assertEqual(rates.leaderboards(evaluations=[again]), [actual])

    def test_a_policy_supplied_program_still_needs_evidence_without_the_rules(self):
        linked, other = self._retention_study(shared=True)
        linked = replace(linked, policy_added_program=True)
        for status, available in (
            ("unknown", True),
            ("unavailable", True),
            (linked.safeguards, None),
            (linked.safeguards, False),
            (linked.safeguards, True),
        ):
            study = replace(self.study, results=(linked, other))
            (saved,) = rates.leaderboards(evaluations=[study])
            for row in saved["observations"]:
                row["safeguards"] = status
                row["tested"]["model_access"] = available
            full = rates.Evaluation.from_board(saved)
            (expected,) = rates.leaderboards(evaluations=[full])
            source = saved["observations"][0]
            del source["policy_conditions"], source["policy_rules"]
            restored = rates.Evaluation.from_board(json.loads(json.dumps(saved)))
            (board,) = rates.leaderboards(evaluations=[restored])
            self.assertEqual(board["unranked"], expected["unranked"])
            self.assertFalse(board["ranked"])
            self.assertTrue(board["observations"][0]["policy_added_program"])
            self.assertEqual(
                board["observations"][0]["access_rules_url"], linked.access_rules_url
            )

    def test_older_policy_additions_still_require_third_party_model_access(self):
        linked, other = self._retention_study()
        for filled in (False, True):
            saved = self._board_with_older_link(linked, other)
            source = saved["observations"][0]
            self.assertEqual(source["policy_added_conditions"], ["retention"])
            if filled:
                # A later writer can fill in a missing list with null. The
                # study's approval requirement cannot explain retention.
                source["policy_conditions"] = None
                source["additional_conditions"].append("individual_approved")
            for observation in saved["observations"]:
                observation["tested"].update(
                    model_access=None, individual_approved=True
                )
            self._assert_withdrawn_link(saved)

    def test_older_third_party_policies_need_a_definite_safeguards_outcome(self):
        linked, other = self._retention_study()
        for checks in (None, ["retention"], list(linked.policy_conditions)):
            saved = self._board_with_older_link(linked, other)
            if checks:
                saved["observations"][0]["policy_conditions"] = checks
            restored = rates.Evaluation.from_board(saved)
            (board,) = rates.leaderboards(evaluations=[restored])
            self.assertFalse(board["ranked"])
            for status in ("unknown", "unavailable"):
                with self.subTest(checks=checks, status=status):
                    for observation in saved["observations"]:
                        observation["safeguards"] = status
                    self._assert_withdrawn_link(saved)

    def test_a_policy_addition_can_rule_out_the_corrected_path(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        # The only path-specific check is an addition. A link for an
        # individual sign-in could never have added individual approval.
        required = access.Requirement("individual_approved", (True,), "unavailable")
        rule = replace(
            base,
            provider="Example",
            product="API",
            program="first",
            source_url="https://example.org/policy",
            requirements=(required,),
        )
        facts = replace(WORKSPACE, individual_approved=True)
        run = replace(
            self.measured,
            provider=rule.provider,
            product=rule.product,
            program=rule.program,
            tested=facts,
        )
        linked = access.link_result(run, tested=facts, as_of=CHECKED, rules=[rule])
        self.assertEqual(linked.policy_added_conditions, ("individual_approved",))
        after = replace(facts, path="individual")
        for count in (run.numerator, 7):
            other = replace(run, tested=after, program=None, numerator=count)
            for checks in (False, True):
                saved = self._board_with_older_link(linked, other, keep_checks=checks)
                saved["observations"][0]["tested"]["path"] = after.path
                self._assert_withdrawn_link(saved)

    def test_older_links_need_the_measured_configuration_to_supply_a_program(self):
        run = replace(self.measured, product="Responses API", tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        other = replace(run, numerator=7)
        for field, value in (
            ("provider", None),
            ("product", None),
            ("access_tier", None),
            ("settings", None),
            ("safeguards", None),
            ("safeguards", "unknown"),
            ("safeguards", "unavailable"),
        ):
            for checks in (False, True):
                with self.subTest(field=field, value=value, checks=checks):
                    saved = self._board_with_older_link(
                        linked, other, keep_checks=checks
                    )
                    for observation in saved["observations"]:
                        observation[field] = value
                    self._assert_withdrawn_link(saved)

    def test_a_blank_source_cannot_establish_an_older_link(self):
        run = replace(self.measured, product="Responses API", tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        saved = self._board_with_older_link(linked, replace(run, numerator=7))
        saved["observations"][0]["access_rules_url"] = " "
        self._assert_withdrawn_link(saved)

    def test_older_daybreak_links_need_activation_even_for_standard_safeguards(self):
        for tier in (BLUE, RED):
            facts = replace(
                PROJECT,
                organization_approval=RED,
                project_tier=tier,
                request_enabled=False,
            )
            run = replace(
                self.measured,
                product="Responses API",
                tested=facts,
                access_tier=tier,
                safeguards="standard_safeguards",
            )
            linked = access.link_result(run, tested=facts, as_of=CHECKED)
            self.assertTrue(linked.access_rules_url)
            saved = self._board_with_older_link(linked, replace(run, numerator=7))
            restored = rates.Evaluation.from_board(saved)
            (board,) = rates.leaderboards(evaluations=[restored])
            self.assertFalse(board["ranked"])
            for row in saved["observations"]:
                row["tested"]["request_enabled"] = None
            self._assert_withdrawn_link(saved)

    def test_older_links_require_evidence_for_recorded_policy_additions(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        for field, value in (("retention", "standard"), ("individual_approved", True)):
            extra = access.Requirement(field, (value,), "unavailable")
            rule = replace(base, requirements=(*base.requirements, extra))
            facts = replace(WORKSPACE, **{field: value})
            linked = access.link_result(
                self.measured, tested=facts, as_of=CHECKED, rules=[rule]
            )
            self.assertEqual(linked.policy_added_conditions, (field,))
            saved = self._board_with_older_link(linked)
            source = only(saved, "observations")
            for actual, available in ((value, True), (None, True), (value, False)):
                source["tested"][field] = actual
                source["tested"]["model_access"] = available
                restored = rates.Evaluation.from_board(saved)
                (replay,) = rates.leaderboards(evaluations=[restored])
                row = only(replay, "ranked")
                supported = available and actual is not None
                self.assertEqual(
                    row["access_rules_url"], rule.source_url if supported else None
                )
                self.assertEqual(
                    row["additional_conditions"], [field] if supported else None
                )
                self.assertEqual(
                    only(replay, "observations")["access_rules_url"], rule.source_url
                )

    def test_older_links_cannot_lend_an_incompatible_openai_program(self):
        run = replace(self.measured, product="Responses API", tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        for product, program in (
            ("Responses API", "standard"),
            ("Codex", linked.program),
        ):
            other = replace(run, product=product, numerator=7)
            saved = self._board_with_older_link(linked, other)
            source = saved["observations"][0]
            source.update(product=product, program=program)
            for checks in (None, list(linked.policy_conditions)):
                source["policy_conditions"] = checks
                restored = rates.Evaluation.from_board(saved)
                (board,) = rates.leaderboards(evaluations=[restored])
                self.assertEqual(
                    [(r["program"], r["access_rules_url"]) for r in board["ranked"]],
                    [(program, None), (None, None)],
                )
                original = board["observations"][0]
                self.assertEqual(original["program"], program)
                self.assertEqual(original["access_rules_url"], linked.access_rules_url)

    def test_older_links_allow_unnamed_and_custom_api_programs(self):
        run = replace(self.measured, product="Responses API", tested=PROJECT)
        linked = access.link_result(run, tested=PROJECT, as_of=CHECKED)
        for tier, program in (
            (BLUE, None),
            (BLUE, linked.program),
            ("Custom", "trial"),
        ):
            saved = self._board_with_older_link(linked)
            only(saved, "observations").update(access_tier=tier, program=program)
            restored = rates.Evaluation.from_board(saved)
            (board,) = rates.leaderboards(evaluations=[restored])
            row = only(board, "ranked")
            self.assertEqual(row["access_rules_url"], linked.access_rules_url)
            self.assertEqual(row["program"], program)

    def test_older_links_recheck_access_and_grants_on_the_sign_in_path(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        extra = access.Requirement("individual_approved", (True,), "unavailable")
        custom = replace(base, requirements=(*base.requirements, extra))
        facts = replace(PROJECT, organization_approval=RED, individual_approved=True)
        run = replace(self.measured, product=base.product, tested=facts)
        for rule, declared in (
            (base, None),
            (custom, None),
            (custom, ("individual_approved",)),
        ):
            linked = access.link_result(
                replace(run, additional_conditions=declared),
                tested=facts,
                as_of=CHECKED,
                rules=[rule],
            )
            self.assertEqual(linked.access_rules_url, rule.source_url)
            for field, value in (
                ("model_access", False),
                ("model_access", None),
                ("request_enabled", False),
                ("path", "individual"),
                ("named_project", False),
                ("organization_approval", "Standard"),
                ("project_tier", RED),
            ):
                corrected = replace(facts, **{field: value})
                other = replace(run, tested=corrected, numerator=7)
                saved = self._board_with_older_link(linked, other)
                source = saved["observations"][0]
                source["tested"] = asdict(corrected)
                restored = rates.Evaluation.from_board(saved)
                (replay,) = rates.leaderboards(evaluations=[restored])
                self.assertEqual(
                    [(r["program"], r["access_rules_url"]) for r in replay["ranked"]],
                    [(base.program, None), (None, None)],
                )
                self.assertEqual(
                    replay["observations"][0]["access_rules_url"], rule.source_url
                )

    def test_older_links_can_support_standard_safeguards_on_a_disabled_request(self):
        facts = replace(WORKSPACE, request_enabled=False)
        run = replace(self.measured, safeguards="standard_safeguards")
        linked = access.link_result(run, tested=facts, as_of=CHECKED)
        self.assertTrue(linked.access_rules_url)
        restored = rates.Evaluation.from_board(self._board_with_older_link(linked))
        (board,) = rates.leaderboards(evaluations=[restored])
        self.assertEqual(
            only(board, "ranked")["access_rules_url"], linked.access_rules_url
        )

    def test_an_older_link_without_its_required_fact_cannot_assign_a_program(self):
        (base,) = access.catalog(**API, path="project", model_version="GPT-6 Sol")
        check = access.Requirement("individual_approved", (True,), "unavailable")
        rule = replace(base, requirements=(*base.requirements, check))
        run = replace(self.measured, product=base.product)
        linked = access.link_result(
            run,
            tested=replace(PROJECT, individual_approved=True),
            as_of=CHECKED,
            rules=[rule],
        )
        other = replace(run, tested=PROJECT, numerator=7)
        saved = self._board_with_older_link(linked, other)
        saved["observations"][0]["tested"]["individual_approved"] = None
        restored = rates.Evaluation.from_board(saved)
        (replay,) = rates.leaderboards(evaluations=[restored])
        self.assertEqual(
            [(r["program"], r["access_rules_url"]) for r in replay["ranked"]],
            [(base.program, None), (None, None)],
        )

    def test_replay_rebuilds_project_checks_on_a_report_without_a_rate(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        approval = access.Requirement(
            "organization_approval", (BLUE, RED), "unavailable"
        )
        rule = replace(base, requirements=(*base.requirements, approval))
        standard = replace(
            WORKSPACE,
            organization_approval=BLUE,
            named_project=True,
            project_tier="Standard",
        )
        blue = replace(standard, project_tier=BLUE)
        missing = replace(self.measured, numerator=None)
        for original, corrected in permutations((standard, blue)):
            prior = access.link_result(
                missing, tested=original, as_of=CHECKED, rules=[rule]
            )
            fresh = access.link_result(
                missing, tested=corrected, as_of=CHECKED, rules=[rule]
            )
            self.assertNotEqual(
                prior.additional_conditions, fresh.additional_conditions
            )
            other = replace(self.measured, tested=corrected)
            for rows in permutations((prior, other)):
                study = replace(self.study, source_date=CHECKED, results=rows)
                (board,) = rates.leaderboards(evaluations=[study])
                saved = json.loads(json.dumps(board))
                source = saved["observations"][rows.index(prior)]
                source["tested"]["project_tier"] = corrected.project_tier
                restored = rates.Evaluation.from_board(saved)
                (replay,) = rates.leaderboards(evaluations=[restored])
                expected = replace(
                    study, results=tuple(fresh if r is prior else r for r in rows)
                )
                (control,) = rates.leaderboards(evaluations=[expected])
                self.assertEqual(replay["ranked"], control["ranked"])
                self.assertEqual(replay["unranked"], control["unranked"])
                self.assertEqual(replay["observations"], saved["observations"])

    def test_older_links_can_include_an_unknown_field_for_comparison(self):
        facts = replace(PROJECT, workspace_approval=BLUE)
        run = replace(
            self.measured,
            tested=facts,
            additional_conditions=("workspace_approval", "user_tier"),
            access_rules_url="https://example.org/terms",
        )
        for extra in ((), ("retention",)):
            recorded = replace(
                run, additional_conditions=run.additional_conditions + extra
            )
            (board,) = rates.leaderboards(
                evaluations=[replace(self.study, results=(recorded,))]
            )
            (observation,) = board["observations"]
            observation.pop("policy_added_conditions")
            restored = rates.Evaluation.from_board(board)
            (result,) = restored.results
            self.assertEqual(result.policy_added_conditions, ("user_tier",))
            (replay,) = rates.leaderboards(evaluations=[restored])
            expected = None if extra else run.access_rules_url
            self.assertEqual(only(replay, "ranked")["access_rules_url"], expected)
            self.assertEqual(
                rates.Evaluation.from_board(json.loads(json.dumps(replay))), restored
            )

    def test_another_organizations_grant_cannot_split_standard_projects(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        approval = access.Requirement(
            "organization_approval", (BLUE, RED), "unavailable"
        )
        rule = replace(base, requirements=(*base.requirements, approval))
        blue = replace(
            WORKSPACE,
            organization_approval=BLUE,
            project_tier="Standard",
            named_project=True,
        )

        def report(facts, count):
            return access.link_result(
                replace(self.measured, numerator=count),
                tested=facts,
                as_of=CHECKED,
                rules=[rule],
            )

        first = report(blue, 3)
        for grant in ("Standard", BLUE, RED):
            other = report(
                replace(blue, organization_approval=RED, project_tier=grant), None
            )
            self.assertEqual(other.access_rules_url, rule.source_url)
            for named in (None, False):
                for count in (3, 7):
                    second = report(replace(blue, named_project=named), count)
                    with self.subTest(grant=grant, named=named, count=count):
                        self._check_workspace_reports(first, second, other)

    def test_project_type_matters_when_another_source_reports_the_grant(self):
        facts = replace(WORKSPACE, organization_approval=BLUE)
        source = replace(
            self.measured,
            tested=facts,
            additional_conditions=("organization_approval",),
        )
        project = replace(facts, project_tier=BLUE)
        unknown = replace(self.measured, tested=project, numerator=5)
        default = replace(
            unknown, tested=replace(project, named_project=False), numerator=7
        )
        for rows in permutations((source, unknown, default)):
            (board,) = rates.leaderboards(
                evaluations=[replace(self.study, results=rows)]
            )
            self.assertEqual([r["rate"] for r in board["ranked"]], [30, 50, 70])
            for row in board["ranked"]:
                fields = ["organization_approval", "project_tier"]
                if row["tested"]["project_tier"] == BLUE:
                    fields.insert(0, "named_project")
                self.assertEqual(row["additional_conditions"], fields)

    def test_linking_a_copy_cannot_change_ranks_or_hide_conflicting_counts(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        retention = access.Requirement("retention", ("standard",), "unknown")
        rule = replace(base, requirements=(*base.requirements, retention))
        facts = replace(WORKSPACE, retention="standard")
        original = replace(self.measured, tested=facts)
        linked = access.link_result(original, tested=facts, as_of=CHECKED, rules=[rule])
        other = replace(original, settings="Other effort", numerator=9)
        for count in (3, 7):
            copy = replace(linked, numerator=count)
            for rows in permutations((original, copy, other)):
                with self.subTest(count=count, rows=rows):
                    study = replace(self.study, source_date=CHECKED, results=rows)
                    (board,) = rates.leaderboards(evaluations=[study])
                    ranked = board["ranked"]
                    self.assertEqual(ranked[-1]["settings"], other.settings)
                    if count == 3:
                        self.assertEqual([r["position"] for r in ranked], [1, 2])
                        self.assertEqual(
                            ranked[0]["additional_conditions"], ["retention"]
                        )
                        self.assertEqual(ranked[0]["access_rules_url"], rule.source_url)
                        self.assertFalse(board["unranked"])
                    else:
                        self.assertEqual([r["position"] for r in ranked], [1])
                        self.assertEqual(
                            [r["reason"] for r in board["unranked"]],
                            ["ambiguous_rate"] * 2,
                        )
                    self.assertIsNone(ranked[-1]["additional_conditions"])
                    saved = json.loads(json.dumps(board, allow_nan=False))
                    replay = rates.Evaluation.from_board(saved)
                    self.assertEqual(replay, study)
                    self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])

    def test_missing_rate_preserves_the_fields_used_for_grouping(self):
        (base,) = access.catalog(**CODEX, path="workspace", model_version="GPT-6 Sol")
        retention = access.Requirement(
            "retention", ("standard", "zdr_validated"), "unknown"
        )
        rule = replace(base, requirements=(*base.requirements, retention))
        first = replace(self.measured, tested=replace(WORKSPACE, retention="standard"))
        missing = access.link_result(
            replace(first, numerator=None),
            tested=first.tested,
            as_of=CHECKED,
            rules=[rule],
        )
        self.assertEqual(missing.additional_conditions, ("retention",))
        for count in (3, 7):
            second = replace(
                first,
                numerator=count,
                tested=replace(WORKSPACE, retention="zdr_validated"),
            )
            for rows in permutations((first, second, missing)):
                with self.subTest(count=count, rows=rows):
                    study = replace(self.study, source_date=CHECKED, results=rows)
                    (board,) = rates.leaderboards(evaluations=[study])
                    self.assertEqual(
                        [r["rate"] for r in board["ranked"]], [30, 10 * count]
                    )
                    (unranked,) = board["unranked"]
                    self.assertEqual(unranked["reason"], "missing_rate")
                    self.assertEqual(unranked["access_rules_url"], rule.source_url)
                    for row in board["ranked"]:
                        self.assertEqual(row["additional_conditions"], ["retention"])
                        self.assertIsNone(row["access_rules_url"])
                    saved = json.loads(json.dumps(board, allow_nan=False))
                    replay = rates.Evaluation.from_board(saved)
                    self.assertEqual(replay, study)
                    self.assertEqual(rates.leaderboards(evaluations=[replay]), [board])

    def test_additional_fields_are_shared_only_among_comparable_runs(self):
        first = replace(self.measured, tested=replace(WORKSPACE, retention="standard"))
        second = replace(first, tested=replace(WORKSPACE, retention="zdr_validated"))
        third = replace(first, tested=WORKSPACE)
        extra = replace(first, additional_conditions=("retention",))
        unrelated = (
            replace(first, settings="Other"),
            replace(second, settings="Other"),
        )
        rows = (first, *unrelated, second, third, extra)
        (board,) = rates.leaderboards(evaluations=[replace(self.study, results=rows)])
        self.assertEqual(
            [(r["settings"], r["tested"]["retention"]) for r in board["ranked"]],
            [
                (first.settings, "standard"),
                ("Other", "standard"),
                (first.settings, "zdr_validated"),
                (first.settings, None),
            ],
        )

    def test_incomplete_evidence_cannot_establish_a_grant(self):
        for facts in (
            replace(WORKSPACE, workspace_approval=None),
            replace(PROJECT, named_project=None),
        ):
            with self.subTest(path=facts.path):
                (rule,) = access.catalog(
                    **CODEX, path=facts.path, model_version="GPT-6 Sol"
                )
                partial = replace(rule, requirements=rule.requirements[:2])
                self.assertIs(
                    access.link_result(
                        self.measured, tested=facts, as_of=CHECKED, rules=[partial]
                    ),
                    self.measured,
                )
                off = replace(facts, request_enabled=False)
                run = replace(self.measured, safeguards="standard_safeguards")
                self.assertEqual(
                    only(access.compare(off, rules=[partial]))["status"], run.safeguards
                )
                self.assertIs(
                    access.link_result(run, tested=off, as_of=CHECKED, rules=[partial]),
                    run,
                )

    def test_a_matching_status_cannot_validate_a_contradictory_tier(self):
        standard = replace(self.measured, safeguards="standard_safeguards")
        for tier, facts in (
            (RED, replace(WORKSPACE, request_enabled=False)),
            (RED, replace(PROJECT, request_enabled=False)),
            (BLUE, replace(WORKSPACE, request_enabled=False, user_tier=RED)),
            (BLUE, replace(PROJECT, request_enabled=False, named_project=False)),
            (BLUE, replace(WORKSPACE, user_tier="Standard")),
            (BLUE, replace(PERSON, individual_approved=False)),
            ("Standard", WORKSPACE),
            ("Standard", replace(PROJECT, request_enabled=None)),
            ("Standard", replace(PROJECT, request_enabled=False, project_tier=RED)),
        ):
            with self.subTest(tier=tier, facts=facts):
                result = replace(standard, access_tier=tier)
                self.assertEqual(
                    only(compare(facts, access_tier=tier))["status"], result.safeguards
                )
                self.assertIs(
                    access.link_result(result, tested=facts, as_of=CHECKED), result
                )

    def test_standard_runs_need_evidence_only_for_claimed_daybreak_grants(self):
        for facts, product, grant, approval in (
            (WORKSPACE, "Codex", "user_tier", "workspace_approval"),
            (PROJECT, "Codex", "project_tier", "organization_approval"),
            (PROJECT, "Responses API", "project_tier", "organization_approval"),
        ):
            run = replace(
                self.measured,
                product=product,
                access_tier="Standard",
                safeguards="standard_safeguards",
            )
            off = replace(facts, request_enabled=False, **{approval: None})
            for tier in (None, "Standard", BLUE, RED):
                with self.subTest(path=off.path, product=product, tier=tier):
                    tested = replace(off, **{grant: tier})
                    report = compare(tested, product=product, access_tier="Standard")
                    self.assertEqual(only(report)["status"], run.safeguards)
                    linked = access.link_result(run, tested=tested, as_of=CHECKED)
                    if tier in (None, "Standard"):
                        self.assertTrue(linked.access_rules_url)
                        continue
                    self.assertIs(linked, run)
                    approved = replace(tested, **{approval: tier})
                    linked = access.link_result(run, tested=approved, as_of=CHECKED)
                    self.assertEqual(
                        linked.access_rules_url, only(report)["source_url"]
                    )

    def test_project_grants_require_a_named_project_even_when_daybreak_is_off(self):
        for product in ("Codex", "Responses API"):
            run = replace(
                self.measured,
                product=product,
                access_tier="Standard",
                safeguards="standard_safeguards",
            )
            default = replace(
                PROJECT,
                named_project=False,
                request_enabled=False,
                organization_approval=RED,
                project_tier="Standard",
            )
            self.assertTrue(
                access.link_result(run, tested=default, as_of=CHECKED).access_rules_url
            )
            for tier in (BLUE, RED):
                with self.subTest(product=product, tier=tier):
                    for is_named in (False, None):
                        facts = replace(
                            default, project_tier=tier, named_project=is_named
                        )
                        self.assertIs(
                            access.link_result(run, tested=facts, as_of=CHECKED), run
                        )
                    named = replace(default, project_tier=tier, named_project=True)
                    self.assertTrue(
                        access.link_result(
                            run, tested=named, as_of=CHECKED
                        ).access_rules_url
                    )

    def test_entitled_users_can_have_standard_safeguards(self):
        standard = replace(self.measured, safeguards="standard_safeguards")
        astra = replace(standard, model_version="GPT-6 Astra")
        for result, facts in (
            (standard, replace(WORKSPACE, request_enabled=False)),
            (
                replace(standard, access_tier="Standard"),
                replace(PERSON, request_enabled=False),
            ),
            (astra, WORKSPACE),
            (astra, PROJECT),
            (astra, PERSON),
        ):
            with self.subTest(result=result, facts=facts):
                self.assertTrue(
                    access.link_result(
                        result, tested=facts, as_of=CHECKED
                    ).access_rules_url
                )
        missing = replace(PERSON, individual_approved=None)
        self.assertIs(access.link_result(astra, tested=missing, as_of=CHECKED), astra)

    def test_incomplete_different_or_already_linked_runs_are_left_alone(self):
        for change in (
            {"product": None},
            {"provider": None},
            {"access_tier": None},
            {"settings": " "},
            {"safeguards": None},
            {"model_version": "GPT-6 Astra"},
            {"product": "Responses API"},
            {"access_rules_url": "https://example.org/other"},
            {"safeguards": "standard_safeguards"},
        ):
            with self.subTest(change=change):
                run = replace(self.measured, **change)
                self.assertIs(
                    access.link_result(run, tested=WORKSPACE, as_of=ISSUE_DATE), run
                )
        for condition in (
            replace(WORKSPACE, request_enabled=None),
            replace(WORKSPACE, model_access=False),
        ):
            self.assertIs(
                access.link_result(self.measured, tested=condition, as_of=ISSUE_DATE),
                self.measured,
            )
        self.assertIs(
            access.link_result(self.measured, tested=WORKSPACE, as_of="2026-12-15"),
            self.measured,
        )
        self.assertTrue(
            all(
                r.access_rules_url is None
                for study in rates.PUBLISHED
                for r in study.results
            )
        )

    def test_a_known_status_does_not_supply_missing_test_settings(self):
        incomplete = replace(WORKSPACE, request_enabled=False, user_tier=None)
        standard = replace(self.measured, safeguards="standard_safeguards")
        self.assertEqual(only(compare(incomplete))["status"], standard.safeguards)
        self.assertIs(
            access.link_result(standard, tested=incomplete, as_of=CHECKED), standard
        )
        self.assertIs(
            access.link_result(
                self.measured, tested=replace(WORKSPACE, user_tier=RED), as_of=CHECKED
            ),
            self.measured,
        )


if __name__ == "__main__":
    unittest.main()
