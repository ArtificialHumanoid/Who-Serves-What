"""Exercise plan selection from dated public documentation and fictional offers."""

import json
import unittest
from dataclasses import replace

from who_serves_what import plans, refresh

AA = "Artificial Analysis"
HEADLINES = "/api/v2/language/models/free"
CODING = "/api/v2/language/agents/coding"
FLASH = "gemini-3.1-flash-lite"
DAY = "2026-12-27"


def catalog(**filters):
    return plans.catalog(as_of=DAY, **filters)


def names(report):
    return {p: [row["name"] for row in rows] for p, rows in report["providers"].items()}


class PublishedPlansTests(unittest.TestCase):
    def test_each_provider_appears_once_with_the_matching_plans(self):
        report = catalog()
        self.assertEqual(
            names(report),
            {AA: ["Free", "Pro", "Commercial"], "Google": ["Free", "Paid"]},
        )
        self.assertEqual(
            names(catalog(access="free")), {AA: ["Free"], "Google": ["Free"]}
        )
        self.assertEqual(
            names(catalog(access="paid")),
            {AA: ["Pro", "Commercial"], "Google": ["Paid"]},
        )
        self.assertEqual(report["review"], [])
        self.assertEqual(json.loads(json.dumps(report)), report)
        for rows in report["providers"].values():
            for row in rows:
                self.assertTrue(row["eligibility"])
                self.assertTrue(row["reset"])
                self.assertTrue(row["at_limit"])
                (evidence,) = row["evidence"]
                self.assertEqual(evidence["checked_on"], DAY)
                self.assertTrue(evidence["source_url"].startswith("https://"))
                self.assertTrue(evidence["references"])
        report["providers"][AA][0]["offers"][0]["features"].clear()
        self.assertTrue(catalog()["providers"][AA][0]["offers"][0]["features"])

    def test_access_to_a_price_list_is_separate_from_the_prices_it_reports(self):
        report = catalog(product="Data API", access="free", features="token_prices")
        self.assertEqual(names(report), {AA: ["Free"]})
        (free,) = report["providers"][AA]
        self.assertEqual(free["offers"][0]["endpoint"], HEADLINES)
        self.assertIn("key", free["eligibility"])
        self.assertEqual(names(catalog(endpoint=CODING, access="free")), {})
        self.assertEqual(names(catalog(endpoint=CODING)), {AA: ["Pro", "Commercial"]})
        for plan in catalog(endpoint=CODING)["providers"][AA]:
            self.assertEqual([row["endpoint"] for row in plan["offers"]], [CODING])
        # A paid key can also call the limited endpoint.
        self.assertEqual(
            names(catalog(endpoint=HEADLINES)), {AA: ["Free", "Pro", "Commercial"]}
        )
        self.assertEqual(names(catalog(provider=AA, model_version=FLASH)), {})

    def test_the_same_model_supports_different_features_by_plan(self):
        query = {"model_version": FLASH, "product": "Gemini API"}
        both = ("text_input", "text_output")
        self.assertEqual(
            names(catalog(**query, features=both)), {"Google": ["Free", "Paid"]}
        )
        cached = dict(query, features=(*both, "context_caching"))
        self.assertEqual(names(catalog(**cached)), {"Google": ["Paid"]})
        self.assertEqual(names(catalog(**cached, access="free")), {})
        self.assertEqual(names(catalog(model_version="gemini-3.1-flash")), {})
        self.assertEqual(names(catalog(model_version=FLASH, endpoint=CODING)), {})
        self.assertEqual(names(catalog(product="Data API", model_version=FLASH)), {})

    def test_a_query_cannot_join_features_across_endpoints_on_one_plan(self):
        self.assertEqual(
            names(catalog(endpoint=HEADLINES, features="coding_agent_index")), {}
        )
        self.assertEqual(
            names(catalog(features=("coding_agent_index", "intelligence_index"))), {}
        )

    def test_the_last_free_request_fits_and_the_next_does_not_upgrade(self):
        query = {"endpoint": HEADLINES, "access": "free"}
        self.assertEqual(names(catalog(**query, requests=100)), {AA: ["Free"]})
        over = catalog(**query, requests=101)
        self.assertEqual(names(over), {})
        (excluded,) = over["excluded"]
        self.assertEqual(excluded["name"], "Free")
        self.assertEqual(excluded["reason"], "limit_exceeded")
        self.assertEqual(excluded["request_limit"], 100)
        self.assertEqual(excluded["at_limit"], "blocked")
        self.assertEqual(
            names(catalog(endpoint=HEADLINES, requests=101)), {AA: ["Pro"]}
        )

    def test_a_variable_quota_does_not_guarantee_any_particular_volume(self):
        report = catalog(model_version=FLASH, access="free", requests=1)
        self.assertEqual(names(report), {})
        (unknown,) = report["review"]
        self.assertEqual(unknown["reason"], "unknown_limit")
        self.assertIn("project", unknown["quota_note"])
        report = catalog(endpoint=CODING, requests=500)
        self.assertEqual(names(report), {AA: ["Pro"]})
        self.assertEqual(report["review"][0]["name"], "Commercial")
        self.assertEqual(names(catalog(endpoint=CODING, requests=501)), {})

    def test_inventory_tracks_each_manual_reading_separately_from_the_live_board(self):
        manual = {
            row["url"]: row
            for row in refresh.inventory()
            if "plans" in (row["covers"] or {})
        }
        self.assertEqual(set(manual), {p.source_url for p in plans.PUBLISHED})
        summary = refresh.summary(refresh.run(sources=(), replay=[])["report"])
        for url, row in manual.items():
            records = [p for p in plans.PUBLISHED if p.source_url == url]
            self.assertEqual(row["refreshed"], "by_hand")
            self.assertEqual(row["confirmed_at"], DAY)
            (snapshot,) = row["covers"]["plans"]
            self.assertEqual(snapshot["plans"], len(records))
            self.assertEqual(snapshot["checked_on"], DAY)
            self.assertEqual(
                set(snapshot["references"]), {r for p in records for r in p.references}
            )
            self.assertIn(
                f"{len(records)} plans in 1 snapshot",
                summary,
            )


class SuppliedPlansTests(unittest.TestCase):
    def setUp(self):
        self.base = plans.Plan(
            provider="Example",
            product="Inference",
            name="Starter",
            offers=(
                plans.Offer(model_version="Example 1", features=("input", "output")),
            ),
            eligibility="An API key",
            billing="free",
            request_limit=10,
            reset="Each day",
            at_limit="blocked",
            checked_on="2026-12-01",
            source_url="https://example.org/plans",
        )

    def test_a_subscription_with_included_requests_is_paid_from_the_first_request(self):
        plan = replace(self.base, billing="subscription")
        query = {"plans": [plan], "requests": 1}
        self.assertEqual(names(catalog(**query, access="free")), {})
        self.assertEqual(
            names(catalog(**query, access="paid")), {"Example": ["Starter"]}
        )

    def test_paid_overage_never_appears_as_free(self):
        plan = replace(self.base, at_limit="paid")
        self.assertEqual(
            names(catalog(plans=[plan], requests=10, access="free")),
            {"Example": ["Starter"]},
        )
        self.assertEqual(names(catalog(plans=[plan], requests=10, access="paid")), {})
        report = catalog(plans=[plan], requests=11, access="free")
        self.assertEqual(names(report), {})
        self.assertEqual(report["excluded"][0]["reason"], "paid_overage")
        for access in (None, "paid"):
            report = catalog(plans=[plan], requests=11, access=access)
            (overage,) = report["providers"]["Example"]
            self.assertEqual(overage["access"], "paid")
            self.assertEqual(overage["billing"], "free")
        unknown = catalog(plans=[replace(plan, at_limit=None)], requests=11)
        self.assertEqual(unknown["review"][0]["reason"], "unknown_overage")

    def test_a_paid_query_ignores_a_free_plan_that_blocks_excess_traffic(self):
        paid = catalog(model_version=FLASH, requests=10, access="paid")
        self.assertEqual([row["name"] for row in paid["review"]], ["Paid"])

    def test_a_free_claim_needs_a_usable_recurring_allowance(self):
        for plan, reason in (
            (replace(self.base, request_limit=0), "zero_allowance"),
            (replace(self.base, reset=None), "unknown_reset"),
        ):
            with self.subTest(reason=reason):
                report = catalog(plans=[plan], access="free")
                self.assertEqual(names(report), {})
                self.assertEqual(report["review"][0]["reason"], reason)

    def test_trials_and_promotional_credits_never_count_as_recurring_free_access(self):
        for billing in ("trial", "credit"):
            plan = replace(self.base, billing=billing, expires_on=DAY)
            active = plans.catalog(plans=[plan], as_of="2026-12-26", access="free")
            self.assertEqual(names(active), {})
            self.assertEqual(active["excluded"][0]["reason"], billing)
            expired = catalog(plans=[plan])
            self.assertEqual(names(expired), {})
            self.assertEqual(expired["excluded"][0]["reason"], "expired")

    def test_unknown_pricing_or_missing_evidence_stays_in_review(self):
        for field, reason in (
            ("billing", "unknown_billing"),
            ("source_url", "missing_evidence"),
            ("checked_on", "missing_evidence"),
        ):
            plan = replace(self.base, **{field: None})
            report = catalog(plans=[plan], access="free")
            self.assertEqual(names(report), {})
            self.assertEqual(report["review"][0]["reason"], reason)

    def test_conflicting_observations_survive_the_filter_for_review(self):
        other = replace(
            self.base,
            billing="metered",
            source_url="https://example.org/billing",
            checked_on=DAY,
        )
        for access in (None, "free", "paid"):
            report = catalog(plans=[other, self.base], access=access)
            self.assertEqual(names(report), {})
            (conflict,) = report["review"]
            self.assertEqual(conflict["reason"], "conflict")
            self.assertEqual(
                {o["billing"] for o in conflict["observations"]}, {"free", "metered"}
            )
        same = replace(other, billing="free")
        report = catalog(plans=iter([self.base, same, same]))
        self.assertEqual(names(report), {"Example": ["Starter"]})
        self.assertEqual(len(report["providers"]["Example"][0]["evidence"]), 2)

    def test_a_new_reading_replaces_the_old_one_before_any_filter(self):
        revised = replace(self.base, billing="subscription", checked_on=DAY)
        query = {"plans": [revised, self.base], "access": "free"}
        self.assertEqual(names(plans.catalog(**query, as_of="2026-11-30")), {})
        self.assertEqual(
            names(plans.catalog(**query, as_of="2026-12-01")), {"Example": ["Starter"]}
        )
        self.assertEqual(names(catalog(**query)), {})
        self.assertEqual(
            names(catalog(plans=[replace(revised, name="New"), self.base])),
            {"Example": ["New"]},
        )

    def test_reordering_offers_does_not_create_conflicting_evidence(self):
        extra = plans.Offer(endpoint="/other")
        first = replace(self.base, offers=(*self.base.offers, extra))
        second = replace(
            first, source_url="https://example.org/other", offers=first.offers[::-1]
        )
        result = catalog(plans=[first, second], endpoint="/other")
        self.assertEqual(names(result), {"Example": ["Starter"]})
        (plan,) = result["providers"]["Example"]
        self.assertEqual(len(plan["offers"]), 1)
        self.assertEqual(len(plan["evidence"]), 2)

    def test_missing_dates_cannot_be_hidden_by_reordering_identical_readings(self):
        undated = replace(self.base, checked_on=None)
        for records in ([undated, self.base], [self.base, undated]):
            report = catalog(plans=records)
            self.assertEqual(names(report), {})
            self.assertEqual(report["review"][0]["reason"], "missing_evidence")

    def test_invalid_queries_fail_instead_of_silently_loosening_the_filter(self):
        for bad in (
            {"requests": True},
            {"requests": -1},
            {"requests": 1.5},
            {"features": ""},
            {"features": ["", "input"]},
            {"provider": " "},
            {"access": "all"},
            {"as_of": "2026-02-30"},
            {"as_of": "20261227"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plans.catalog(**bad)
        with self.assertRaises(TypeError):
            plans.catalog(plans=[{}])

    def test_invalid_plan_definitions(self):
        for bad in (
            {"billing": "cheap"},
            {"request_limit": -1},
            {"request_limit": False},
            {"at_limit": "maybe"},
            {"offers": []},
            {"offers": ["x"]},
            {"source_url": "example.org"},
            {"references": ["bad"]},
            {"checked_on": "2026-00-23"},
            {"eligibility": ""},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replace(self.base, **bad)
        with self.assertRaises(ValueError):
            plans.Offer(features=("text",))


if __name__ == "__main__":
    unittest.main()
