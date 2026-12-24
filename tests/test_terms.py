"""Read and recheck provider terms offline, independently of adapter support."""

import json
import unittest
from dataclasses import replace
from unittest.mock import patch

import test_fireworks as fw

from who_serves_what import CollectionError, _sources, fireworks, providers, terms

FIRST = "2026-10-01T10:00:00Z"
SECOND = "2026-10-01T12:00:00Z"
THIRD = "2026-10-02T12:00:00Z"
API = "Inference API"


def lookup(provider="Fireworks", use="benchmarking", **options):
    args = {"product": API, "deployment": "serverless", "use": use}
    # Keep these readings reproducible when the package adds later checks.
    if "history" not in options:
        args["as_of"] = "2026-12-24T19:47:30Z"
    return terms.compare(provider, **{**args, **options})


class PublishedTests(unittest.TestCase):
    def test_compatible_adapter_does_not_decide_benchmarking_terms(self):
        pages = [
            {"url": getattr(fw, name) + ".md", "text": getattr(fw, name + "_TEXT")}
            for name in ("GUIDE", "MATRIX", "IMPORT", "DEPLOYMENT", "TRAINING")
        ]
        with _sources.capturing(_sources.saved_responses(pages)):
            report = fireworks.collect()
        board = providers.compare(
            fw.BASE + "alpha",
            reports={"Fireworks": report},
            adapter_version="example-v1",
            deployment="serverless",
            rank=16,
            targets="Attention",
            workload=providers.Workload(100, 10, "warm"),
        )
        (offer,) = board["eligible"]
        self.assertNotIn("terms", offer)
        result = lookup(offer["host"], deployment=offer["deployment"])
        (rule,) = result["results"]
        self.assertEqual(result["review"], [])
        self.assertEqual(rule["status"], "restricted")
        self.assertEqual(rule["section"], "§ 2.2(i)")
        self.assertIn("service", rule["action"])
        self.assertIn("law", rule["exceptions"])
        self.assertEqual(rule["revision_date"], "2026-07-10")
        self.assertIsNone(rule["effective_date"])
        self.assertGreater(rule["checked_at"][:10], rule["revision_date"])
        self.assertTrue(rule["source_url"].endswith(".pdf"))

    def test_permission_silence_ambiguity_and_absence_are_distinct(self):
        for use, status in (
            ("service_access", "permitted"),
            ("published_scores", "silent"),
        ):
            with self.subTest(use=use):
                (rule,) = lookup(use=use)["results"]
                self.assertEqual(rule["status"], status)
        report = lookup(use="model_evaluation")
        self.assertEqual(report["results"], [])
        self.assertEqual(report["review"][0]["reason"], "ambiguous")
        for args in (
            {"provider": "Other"},
            {"product": "Response API"},
            {"deployment": "local"},
            {"use": "unexamined"},
            {"as_of": FIRST},
        ):
            with self.subTest(args=args):
                report = lookup(**args)
                self.assertEqual(report["results"], [])
                self.assertEqual(report["review"][0]["reason"], "missing")

    def test_fireworks_rules_are_narrow_and_separately_cited(self):
        for use, section, phrase in (
            ("account_information", "§ 1.2(d)", "accurate"),
            ("identity", "§ 2.2(p)", "identity"),
            ("automated_access", "§ 2.2(b)", "human"),
            ("data_handling", "§ 3.6", "inference"),
        ):
            with self.subTest(use=use):
                (rule,) = lookup(use=use, deployment="dedicated")["results"]
                self.assertEqual(rule["section"], section)
                self.assertIn(phrase, rule["conditions"])
                self.assertNotRegex(rule["action"].lower(), "vpn|alias")
                self.assertTrue(rule["source_url"].startswith("https://"))
        self.assertIn(
            "search", lookup(use="automated_access")["results"][0]["exceptions"]
        )
        self.assertIn(
            "Response API", lookup(use="data_handling")["results"][0]["exceptions"]
        )

    def test_coreweave_preserves_the_scope_of_each_document(self):
        for use, source, status in (
            ("account_information", "coreweave_terms", "restricted"),
            ("identity", "coreweave_aup", "restricted"),
            ("automated_access", "coreweave_aup", "restricted"),
            ("benchmarking", "coreweave_terms", "silent"),
            ("data_handling", "coreweave_terms", "permitted"),
        ):
            with self.subTest(use=use):
                (row,) = lookup(
                    "CoreWeave", use, product="Cloud Platform", deployment="dedicated"
                )["results"]
                self.assertEqual((row["source"], row["status"]), (source, status))
                uncertain = lookup("CoreWeave", use)
                self.assertFalse(uncertain["results"])
                (row,) = uncertain["review"]
                self.assertEqual(row["reason"], "scope")
                self.assertIn("agreement", row["scope_note"])

    def test_intermediary_needs_an_explicit_contract_scope(self):
        unknown = lookup(intermediary="Gateway")
        self.assertFalse(unknown["results"])
        self.assertEqual(
            {(r["provider"], r["role"], r["reason"]) for r in unknown["review"]},
            {("Fireworks", "host", "scope"), ("Gateway", "intermediary", "missing")},
        )
        self.assertEqual(terms.replay(json.loads(json.dumps(unknown))), unknown)
        direct = lookup("Other", intermediary="Fireworks", governing="Fireworks")
        self.assertEqual(direct["review"], [])
        (rule,) = direct["results"]
        self.assertEqual(
            (rule["role"], rule["provider"]), ("intermediary", "Fireworks")
        )
        with self.assertRaises(ValueError):
            lookup(intermediary="Gateway", governing=["Unrelated"])
        with self.assertRaises(ValueError):
            lookup(intermediary="Fireworks")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.rule = terms.Clause(
            key="measure",
            use="benchmarking",
            action="Measure the service",
            status="restricted",
            section="§ 1",
            conditions="External reports",
            exceptions="With written consent",
        )
        self.other = replace(self.rule, key="data", use="data_handling")
        self.version = terms.Version(
            source_url="https://example.org/v1",
            revision_date="2026-08-11",
            effective_date="2026-09-01",
            scopes=(terms.Scope(API, "serverless"),),
            clauses=(self.rule, self.other),
        )
        self.check = terms.Check("policy", "Host", FIRST, self.version)
        self.history = (self.check,)

    def compare(self, history, **options):
        return lookup("Host", history=history, **options)

    def update(self, read, checked_at=SECOND, history=None):
        return terms.refresh(
            self.history if history is None else history,
            source="policy",
            checked_at=checked_at,
            read=read,
        )

    def test_added_changed_removed_and_unchanged_recheck(self):
        amended = replace(self.rule, exceptions="Only for internal tests")
        new = replace(self.other, key="contact", use="identity")
        edition = replace(
            self.version,
            source_url="https://example.org/v2",
            revision_date="2026-09-30",
            clauses=(new, amended),
        )
        history = self.update(lambda: edition)
        change = terms.changes(history, source="policy")
        self.assertEqual([r["key"] for r in change["added"]], ["contact"])
        self.assertEqual([r["key"] for r in change["removed"]], ["data"])
        (item,) = change["changed"]
        self.assertEqual(item["before"]["exceptions"], self.rule.exceptions)
        self.assertEqual(item["after"]["exceptions"], amended.exceptions)
        self.assertEqual(self.compare(history, use="data_handling")["results"], [])
        again = self.update(
            lambda: replace(edition, clauses=(amended, new)), THIRD, history
        )
        self.assertEqual(len(again), 3)
        delta = terms.changes(again, source="policy")
        for field in ("added", "changed", "removed"):
            self.assertEqual(delta[field], [])
        self.assertEqual(
            terms.changes(again, source="policy", since=FIRST)["changed"], [item]
        )
        self.assertEqual(
            self.compare(again)["results"][0]["checked_at"][:10], THIRD[:10]
        )

    def test_replay_uses_the_original_inputs_and_the_cutoff_uses_check_time(self):
        old = self.compare(self.history)
        checked = old["results"][0]
        self.assertEqual(checked["effective_date"], "2026-09-01")
        newer = self.update(lambda: replace(self.version, clauses=(self.other,)))
        self.assertFalse(self.compare(newer)["results"])
        past = self.compare(newer, as_of="2026-10-01T07:30:00-04:00")
        self.assertEqual(past["results"], old["results"])
        saved = json.loads(json.dumps(past))
        saved["results"].clear()
        with patch.object(terms, "PUBLISHED", ()):
            self.assertEqual(terms.replay(saved), past)

    def test_failed_refresh_preserves_evidence_until_a_successful_recheck(self):
        for error in (OSError, CollectionError):

            def unavailable(error=error):
                raise error("unavailable")

            with self.subTest(error=error):
                history = self.update(unavailable)
                report = self.compare(history)
                self.assertFalse(report["results"])
                (stale,) = report["review"]
                self.assertEqual(stale["reason"], "stale")
                self.assertTrue(stale["stale"])
                self.assertEqual(stale["checked_at"], self.check.checked_at)
                self.assertEqual(stale["attempted_at"], history[-1].checked_at)
                self.assertEqual(stale["section"], self.rule.section)
                self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)
                change = terms.changes(history, source="policy")
                self.assertTrue(change["stale"])
                self.assertEqual(change["removed"], [])
                latest = self.update(lambda: self.version, THIRD, history)
                self.assertFalse(self.compare(latest)["results"][0]["stale"])
                self.assertFalse(terms.changes(latest, source="policy")["changed"])
                self.assertEqual(
                    self.compare(latest, as_of=SECOND),
                    {**report, "filters": {**report["filters"], "as_of": SECOND}},
                )

    def test_conflicting_rules_do_not_get_a_winner(self):
        permission = replace(self.rule, key="grant", status="permitted")
        extra = replace(
            self.check,
            source="another",
            version=replace(self.version, clauses=(permission,)),
        )
        result = self.compare((self.check, extra))
        self.assertFalse(result["results"])
        self.assertEqual([r["reason"] for r in result["review"]], ["conflict"] * 2)

    def test_two_governing_parties_can_disagree(self):
        permission = replace(self.rule, status="permitted")
        gateway = terms.Check(
            "gateway", "Gateway", FIRST, replace(self.version, clauses=(permission,))
        )
        result = self.compare(
            (self.check, gateway),
            intermediary="Gateway",
            governing=["Host", "Gateway"],
        )
        self.assertFalse(result["results"])
        self.assertEqual([r["reason"] for r in result["review"]], ["conflict"] * 2)
        self.assertEqual(terms.replay(json.loads(json.dumps(result))), result)

    def test_latest_check_of_another_document_can_leave_a_gap(self):
        other = replace(self.check, source="addendum", version=None)
        report = self.compare((self.check, other))
        self.assertFalse(report["results"])
        self.assertEqual(
            {r["source"]: r["reason"] for r in report["review"]},
            {"policy": "incomplete", "addendum": "missing"},
        )
        earlier = replace(
            self.check,
            source="addendum",
            version=replace(self.version, clauses=(self.other,)),
        )
        history = terms.refresh(
            (earlier, self.check),
            source="addendum",
            checked_at=SECOND,
            read=lambda: None,
        )
        report = self.compare(history)
        self.assertFalse(report["results"])
        self.assertEqual(
            {r["source"]: r["reason"] for r in report["review"]},
            {"policy": "incomplete", "addendum": "stale"},
        )
        self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)

    def test_revised_scope_is_visible_even_when_clause_text_stays_the_same(self):
        moved = replace(self.version, scopes=(terms.Scope(API, "dedicated"),))
        history = self.update(lambda: moved)
        delta = terms.changes(history, source="policy")
        self.assertEqual(delta["changed"], [])
        self.assertEqual(delta["scope_change"]["before"][0]["deployment"], "serverless")
        self.assertEqual(delta["scope_change"]["after"][0]["deployment"], "dedicated")
        self.assertFalse(self.compare(history)["results"])
        self.assertTrue(self.compare(history, deployment="dedicated")["results"])

    def test_clauses_in_one_document_can_apply_to_different_routes(self):
        (serverless,) = self.version.scopes
        dedicated = terms.Scope(API, "dedicated")
        other = terms.Scope("Another API", "serverless")
        limit = replace(self.rule, scopes=(serverless,))
        grant = replace(self.rule, key="grant", scopes=(dedicated,), status="permitted")
        edition = replace(
            self.version,
            scopes=(serverless, dedicated, other),
            clauses=(limit, grant, self.other),
        )
        history = self.update(lambda: edition)
        for scope, expected in ((serverless, limit), (dedicated, grant), (other, None)):
            with self.subTest(scope=scope):
                route = {"product": scope.product, "deployment": scope.deployment}
                report = self.compare(history, **route)
                if expected:
                    (row,) = report["results"]
                    self.assertEqual(row["key"], expected.key)
                    self.assertEqual(row["status"], expected.status)
                    self.assertFalse(report["review"])
                else:
                    self.assertFalse(report["results"])
                    self.assertEqual(report["review"][0]["reason"], "missing")
                self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)
                shared = self.compare(history, use="data_handling", **route)
                self.assertEqual(shared["results"][0]["key"], self.other.key)

    def test_narrowing_a_clause_is_a_change_but_reordering_its_scopes_is_not(self):
        (one,) = self.version.scopes
        two = terms.Scope(API, "dedicated")
        three = terms.Scope("Another API", "dedicated")
        edition = replace(self.version, scopes=(one, two, three))
        first = replace(self.check, version=edition)
        narrow = replace(self.rule, scopes=(one, two))
        newer = replace(edition, clauses=(narrow, self.other))
        history = self.update(lambda: newer, history=(first,))
        delta = terms.changes(history, source="policy")
        self.assertIsNone(delta["scope_change"])
        (change,) = delta["changed"]
        self.assertEqual(change["after"]["key"], narrow.key)
        self.assertEqual(len(change["after"]["scopes"]), 2)
        self.assertEqual(json.loads(json.dumps(delta)), delta)
        reordered = replace(narrow, scopes=(two, one))
        again = self.update(
            lambda: replace(newer, clauses=(reordered, self.other)), THIRD, history
        )
        self.assertFalse(terms.changes(again, source="policy")["changed"])

    def test_invalid_clause_scopes_cannot_broaden_a_rule(self):
        (scope,) = self.version.scopes
        for scopes in ((), (scope, scope), ("all",), (terms.Scope(API, "other"),)):
            with self.subTest(scopes=scopes), self.assertRaises(ValueError):
                replace(self.version, clauses=(replace(self.rule, scopes=scopes),))

    def test_announcement_preserves_the_current_rule_until_it_takes_effect(self):
        grant = replace(self.rule, status="permitted")
        future = replace(self.version, effective_date="2026-11-01", clauses=(grant,))
        history = self.update(lambda: future)
        self.assertEqual(len(terms.changes(history, source="policy")["changed"]), 1)
        for cutoff in (None, "2026-11-01T00:59:59+01:00"):
            with self.subTest(as_of=cutoff):
                report = self.compare(history, as_of=cutoff)
                (rule,) = report["results"]
                self.assertEqual(rule["status"], "restricted")
                self.assertFalse(report["review"])
                self.assertEqual(
                    [c["checked_at"] for c in report["checks"]],
                    [c.checked_at for c in history],
                )
                self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)
        active = self.compare(history, as_of="2026-10-31T20:00:00-04:00")
        (rule,) = active["results"]
        self.assertEqual(rule["status"], "permitted")
        self.assertEqual(terms.replay(json.loads(json.dumps(active))), active)

    def test_future_only_reading_cannot_answer_a_current_question(self):
        future = replace(self.version, effective_date="2026-11-01")
        report = self.compare((replace(self.check, version=future),))
        self.assertFalse(report["results"])
        (pending,) = report["review"]
        self.assertEqual(pending["reason"], "not_yet_effective")
        self.assertEqual(pending["effective_date"], "2026-11-01")
        self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)

    def test_announcement_can_add_a_deployment_or_a_use(self):
        dedicated = terms.Scope(API, "dedicated")
        grant = replace(self.rule, key="report", use="reporting", status="permitted")
        future = replace(
            self.version,
            effective_date="2026-11-01",
            scopes=(*self.version.scopes, dedicated),
            clauses=(self.rule, grant),
        )
        history = self.update(lambda: future)
        for options in ({"deployment": "dedicated"}, {"use": "reporting"}):
            with self.subTest(**options):
                report = self.compare(history, **options)
                self.assertFalse(report["results"])
                (pending,) = report["review"]
                self.assertEqual(pending["reason"], "not_yet_effective")
                self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)

    def test_replay_preserves_the_default_cutoff_from_another_source(self):
        future = replace(
            self.version, effective_date="2026-11-01", clauses=(), withdrawn=True
        )
        history = self.update(lambda: future)
        self.assertEqual(self.compare(history)["results"][0]["status"], "restricted")
        later = terms.Check("another", "Other", "2026-11-02T00:00:00Z", None)
        report = self.compare((*history, later))
        self.assertFalse(report["results"])
        self.assertEqual(report["review"][0]["reason"], "missing")
        self.assertEqual(report["filters"]["as_of"], later.checked_at)
        self.assertEqual([c["source"] for c in report["checks"]], ["policy"])
        self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)

    def test_failed_recheck_after_announcement_keeps_current_rule_stale(self):
        future = replace(
            self.version, effective_date="2026-11-01", clauses=(self.other,)
        )
        history = self.update(lambda: future)
        failed = self.update(lambda: None, THIRD, history)
        report = self.compare(failed)
        self.assertFalse(report["results"])
        (stale,) = report["review"]
        self.assertEqual((stale["reason"], stale["key"]), ("stale", self.rule.key))
        self.assertEqual(stale["attempted_at"], failed[-1].checked_at)
        self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)
        (gap,) = self.compare(failed, use="unexamined")["review"]
        self.assertEqual(gap["checked_at"], self.check.checked_at)
        self.assertEqual(gap["reason"], "stale")
        self.assertNotIn("status", gap)

    def test_failed_check_does_not_hide_that_a_permission_is_still_pending(self):
        withdrawn = replace(self.version, clauses=(), withdrawn=True)
        grant = replace(self.rule, status="permitted")
        future = replace(self.version, effective_date="2026-11-01", clauses=(grant,))
        first = replace(self.check, version=withdrawn)
        history = self.update(lambda: future, history=(first,))
        failed = self.update(lambda: None, THIRD, history)
        report = self.compare(failed)
        self.assertFalse(report["results"])
        (pending,) = report["review"]
        self.assertEqual(pending["reason"], "not_yet_effective")
        self.assertTrue(pending["stale"])
        self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)

    def test_confirmed_withdrawal_removes_the_last_clause(self):
        single = replace(self.version, clauses=(self.rule,))
        first = replace(self.check, version=single)
        withdrawn = replace(single, clauses=(), withdrawn=True)
        history = self.update(lambda: withdrawn, history=(first,))
        delta = terms.changes(history, source="policy")
        self.assertFalse(delta["stale"])
        self.assertEqual([c["key"] for c in delta["removed"]], [self.rule.key])
        report = self.compare(history)
        self.assertFalse(report["results"])
        self.assertEqual(report["review"][0]["reason"], "missing")
        self.assertTrue(report["checks"][0]["version"]["withdrawn"])
        self.assertEqual(terms.replay(json.loads(json.dumps(report))), report)
        self.assertEqual(
            self.compare(history, as_of=FIRST), self.compare((first,), as_of=FIRST)
        )
        failed = self.update(lambda: None, THIRD, history)
        (stale,) = self.compare(failed)["review"]
        self.assertEqual(stale["reason"], "stale")
        self.assertNotIn("status", stale)
        self.assertFalse(terms.changes(failed, source="policy")["removed"])

    def test_unavailable_or_invalid_readings_never_erase_checked_clauses(self):
        for read in (
            lambda: None,
            lambda: replace(self.version, clauses=()),
            lambda: replace(self.version, revision_date=20260811),
            lambda: replace(self.version, scopes=None),
            lambda: replace(self.rule, exceptions=None),
            lambda: "uninterpreted text",
        ):
            with self.subTest(read=read):
                history = self.update(read)
                self.assertTrue(self.compare(history)["review"][0]["stale"])
                self.assertEqual(terms.changes(history, source="policy")["removed"], [])

    def test_invalid_versions_and_reordered_checks_cannot_rewrite_history(self):
        for fields in (
            {"clauses": ()},
            {"clauses": ("unreviewed",)},
            {"clauses": (), "withdrawn": "yes"},
            {"withdrawn": True},
            {"clauses": (self.rule, self.rule)},
            {"scopes": ()},
            {"source_url": ""},
            {"source_url": "relative"},
            {"scopes": self.version.scopes * 2},
            {"revision_date": "2026-02-29"},
            {"effective_date": "20261001"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(self.version, **fields)
        with self.assertRaises(ValueError):
            replace(self.rule, status="ok")
        with self.assertRaises(TypeError):
            replace(self.rule, exceptions=None)
        with self.assertRaises(TypeError):
            self.update(None)
        with self.assertRaises(ValueError):
            self.compare((self.check, replace(self.check, provider="Another")))
        with self.assertRaises(ValueError):
            terms.changes(self.history, source="missing")
        with self.assertRaises(ValueError):
            terms.changes(self.history, source="policy", since=THIRD)
        with self.assertRaises(ValueError):
            self.update(lambda: self.version, FIRST)
        with self.assertRaises(ValueError):
            self.compare((self.check, self.check))


if __name__ == "__main__":
    unittest.main()
