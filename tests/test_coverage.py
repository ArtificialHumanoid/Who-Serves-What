"""Replay price coverage by listing, surface, and aggregator."""

import json
import unittest
from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from tempfile import TemporaryDirectory
from unittest.mock import patch

from who_serves_what import coverage, pricing, refresh

PROMPT = pricing.Request(10_000, 1_000)
LUNA = "gpt-6-luna"
DAY = "2026-12-28T00:00:00Z"
NEXT = "2026-12-29T00:00:00Z"


def surface(name):
    return next(c for c in coverage.LUNA if c.surface == name)


def read(checks, previous=None, **options):
    return coverage.refresh(checks, previous=previous, **options)["snapshot"]


def report(snapshot, references=pricing.LUNA, requests=(PROMPT,)):
    return coverage.compare(snapshot, requests, references=references)


def by_source(snapshot, name="OpenRouter", **kwargs):
    return report(snapshot, **kwargs)["aggregators"][name]


def find(group, quote, band="short"):
    return next(
        row
        for row in group["offers"]
        if row["target"]["offer"] == vars(quote.offer) and row["target"]["band"] == band
    )


def counts(group):
    return group["identified"], group["complete"], group["total"]


class CoverageTests(unittest.TestCase):
    def test_luna_reference_is_independent_of_the_feed(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
            snap = read(coverage.LUNA)
            result = report(snap)
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(len(result["references"]), 4)
        groups = result["aggregators"]
        expected = {
            "OpenRouter": 4,
            "Sovyron": 3,
            "Vercel AI Gateway": 2,
            "Benchmark Heaven": 2,
            "Artificial Analysis": 1,
            "Pareto Inference": 0,
            "Hugging Face": 0,
        }
        self.assertEqual(set(groups), set(expected))
        for name, matched in expected.items():
            with self.subTest(name=name):
                group = groups[name]
                self.assertEqual(counts(group), (matched, matched, 4))
                self.assertEqual(
                    group["models"][LUNA], "present" if matched else "missing"
                )
                self.assertEqual(
                    len([o for o in group["offers"] if not o["complete"]]), 4 - matched
                )
        vercel = groups["Vercel AI Gateway"]
        self.assertEqual(find(vercel, pricing.LUNA[1])["status"], "derived")
        self.assertEqual(find(vercel, pricing.LUNA[2])["status"], "verified")
        self.assertEqual(
            find(groups["Artificial Analysis"], pricing.LUNA[3])["status"], "missing"
        )
        self.assertEqual(
            counts(
                by_source(
                    snap,
                    "Artificial Analysis",
                    references=(*pricing.LUNA, pricing.FLEX),
                )
            ),
            (2, 2, 5),
        )

    def test_surface_evidence_and_syndication(self):
        result = report(read(coverage.LUNA))
        self.assertEqual(len(result["surfaces"]), len(coverage.LUNA))
        default = next(row for row in result["surfaces"] if row["surface"] == "global")
        self.assertEqual(counts(default), (2, 2, 4))
        for surface_row in result["surfaces"]:
            check = surface_row["last_confirmed"]
            self.assertTrue(check["source_url"].startswith("https://"))
            self.assertEqual(check["observed_on"], "2026-12-25")
            self.assertIn("T", check["retrieved_at"])
            self.assertIn("issues/17", check["evidence_url"])
            self.assertTrue(check["revision"])
            self.assertTrue(check["location"])
            self.assertTrue(all(row["location"] for row in check["listings"]))
        cited = find(result["aggregators"]["Benchmark Heaven"], pricing.LUNA[0])
        self.assertEqual(cited["origins"], ["OpenRouter"])
        origins = next(
            ref["origins"]
            for ref in result["references"]
            if ref["target"] == cited["target"]
        )
        self.assertIn("OpenRouter", origins)
        self.assertNotIn("Benchmark Heaven", origins)
        self.assertEqual(len(origins), len(set(origins)))

    def test_removing_a_surface_or_duplicating_a_row(self):
        for omitted, offer in (("us", pricing.LUNA[2]), ("batch", pricing.LUNA[3])):
            snap = read(c for c in coverage.LUNA if c.surface != omitted)
            self.assertEqual(counts(by_source(snap)), (3, 3, 4))
            self.assertEqual(find(by_source(snap), offer)["status"], "missing")
        default = surface("global")
        copies = replace(default, listings=default.listings * 2)
        self.assertEqual(read([default]), read([copies]))
        self.assertEqual(
            counts(by_source(read([default, replace(copies, surface="mirror")]))),
            (2, 2, 4),
        )

    def test_identification_is_distinct_from_pricing_for_this_request(self):
        snap = read(coverage.LUNA)
        group = by_source(snap, requests=(pricing.Request(200, 0, cache_read=150),))
        self.assertEqual(counts(group), (4, 0, 4))
        for match in group["offers"]:
            self.assertEqual(match["status"], "incomplete")
            self.assertEqual(match["missing"], ["cache_read"])
        mixed = by_source(snap, requests=(PROMPT, pricing.Request(272_001, 0)))
        self.assertEqual(counts(mixed), (4, 4, 8))
        self.assertEqual(find(mixed, pricing.LUNA[0], "long")["status"], "missing")
        changed = replace(pricing.LUNA[0], threshold=500_000)
        self.assertEqual(counts(by_source(snap, references=(changed,))), (0, 0, 1))

    def test_another_model_and_variable_marketplace_prices(self):
        snapshot = read(coverage.GEMINI)
        ref = (coverage.FLASH,)
        self.assertEqual(counts(by_source(snapshot, references=ref)), (1, 1, 1))
        market = by_source(snapshot, "MartLLM", references=ref)
        self.assertEqual(counts(market), (0, 0, 1))
        self.assertEqual(
            market["models"][coverage.FLASH.offer.model_version], "present"
        )
        self.assertEqual(market["offers"][0]["status"], "ambiguous")
        both = report(
            read((*coverage.LUNA, *coverage.GEMINI)), (*pricing.LUNA, coverage.FLASH)
        )
        self.assertEqual(counts(both["aggregators"]["OpenRouter"]), (5, 5, 5))
        self.assertEqual(both["aggregators"]["MartLLM"]["models"][LUNA], "unchecked")

    def test_one_contradictory_listing_survives_union_and_unit_conversion(self):
        us = surface("us")
        (row,) = us.listings
        per_token = replace(
            row,
            rates=pricing.Rates("0.00000011", Fraction(55, 100_000_000)),
            per_tokens=1,
        )
        snap = read([us, replace(us, surface="second", listings=(per_token,))])
        self.assertEqual(counts(by_source(snap)), (1, 1, 4))
        conflict = replace(per_token, rates=pricing.Rates(1, 2))
        snap = read([us, replace(us, surface="second", listings=(conflict,))])
        result = by_source(snap)
        self.assertEqual(counts(result), (1, 0, 4))
        record = find(result, pricing.LUNA[2])
        self.assertEqual(record["status"], "conflict")
        self.assertEqual(len(record["evidence"]), 2)
        self.assertEqual(record["conflicts"], ["output", "uncached"])

    def test_a_complete_quote_without_a_reference_price_is_not_verified(self):
        quote = replace(pricing.LUNA[2], long=None)
        request = pricing.Request(272_001, 1000)
        row = coverage.Listing(
            coverage.Target.for_request(quote, request),
            pricing.Rates("0.22", "0.825"),
            "long rates",
        )
        us = replace(surface("us"), listings=(row,))
        group = by_source(read([us]), references=[quote], requests=[request])
        self.assertEqual(group["offers"][0]["status"], "unverified")
        self.assertEqual(counts(group), (1, 1, 1))
        self.assertFalse(group["offers"][0]["origins"])
        # Even without a reference price two listings can disagree.
        other = replace(row, rates=pricing.Rates(1, 2))
        snap = read([replace(us, listings=(row, other))])
        group = by_source(snap, references=[quote], requests=[request])
        self.assertEqual(group["offers"][0]["status"], "conflict")
        quote = replace(pricing.LUNA[2], whole_request=False)
        row = replace(row, target=coverage.Target.for_request(quote, request))
        group = by_source(
            read([replace(us, listings=(row,))]), references=[quote], requests=[request]
        )
        self.assertEqual(group["offers"][0]["missing"], ["allocation"])

    def test_partial_rows_cannot_be_stitched_together(self):
        us = surface("us")
        (row,) = us.listings
        for listings, status in (
            ((replace(row, rates=None),), "incomplete"),
            ((replace(row, currency="EUR"),), "conflict"),
            (
                (
                    replace(row, rates=pricing.Rates("0.11", None)),
                    replace(row, rates=pricing.Rates(None, "0.55")),
                ),
                "incomplete",
            ),
        ):
            with self.subTest(status=status):
                snap = read([replace(us, listings=listings)])
                group = by_source(snap, requests=[PROMPT, PROMPT])
                self.assertEqual(find(group, pricing.LUNA[2])["status"], status)
                self.assertEqual(counts(group), (1, 0, 4))

    def test_validation_guards_exact_model_mapping_and_evidence(self):
        us = surface("us")
        (row,) = us.listings
        snapshot = read(coverage.LUNA)
        target = row.target
        for invalid in (
            lambda: replace(target, offer=None),
            lambda: replace(target, threshold=None),
            lambda: replace(target, band="unknown"),
            lambda: replace(target, whole_request=1),
            lambda: replace(row, target="US"),
            lambda: replace(row, rates="USD"),
            lambda: replace(row, match="guessed"),
            lambda: replace(us, observed_on="2027-01-01"),
            lambda: replace(us, listings=["wrong"]),
            lambda: replace(us, model_version="new"),
            lambda: replace(us, revision=None),
            lambda: replace(us, error="network"),
            lambda: read([us], snapshot),
            lambda: read(
                [replace(us, observed_on="2026-12-24", retrieved_at=DAY)], snapshot
            ),
            lambda: read([us], now="2026-12-24T01:00:00Z"),
            lambda: read([us], stale_after=timedelta(days=-1)),
            lambda: read([None]),
            lambda: read([]),
            lambda: report(snapshot, []),
            lambda: report(snapshot, [target]),
            lambda: report(
                snapshot, [pricing.LUNA[2], replace(pricing.LUNA[2], per_tokens=10)]
            ),
            lambda: report(refresh.bundled()),
        ):
            with (
                self.subTest(case=invalid.__code__.co_firstlineno),
                self.assertRaises((ValueError, TypeError)),
            ):
                invalid()
        self.assertFalse(report(snapshot, [coverage.FLASH])["aggregators"])


class HistoryTests(unittest.TestCase):
    def test_reference_for_a_new_model_has_no_effect_on_existing_targets(self):
        combined = read((*coverage.LUNA, *coverage.GEMINI))
        old = report(combined)
        new = report(combined, (*pricing.LUNA, coverage.FLASH))
        for before, after in ((old, new), (new, old)):
            delta = coverage.changes(before, after)
            for level in delta, delta["surfaces"]:
                for key in ("added", "lost", "changed", "models"):
                    self.assertEqual(level[key], [])

    def test_a_confirmed_loss_after_a_failed_read_uses_the_prior_confirmation(self):
        us = surface("us")
        unavailable = replace(
            us, retrieved_at=DAY, listings=(), error="no response", observed_on=None
        )
        future = replace(us, retrieved_at=NEXT, observed_on=None, listings=())
        interrupted = read([us, unavailable])
        withdrawn = read([future], interrupted)
        loss = coverage.changes(report(interrupted), report(withdrawn))
        self.assertEqual(len(loss["lost"]), 1)
        self.assertEqual(loss["lost"][0]["target"]["offer"]["geography"], "US")
        first_failure = read([unavailable])
        self.assertFalse(
            coverage.changes(report(first_failure), report(withdrawn))["lost"]
        )

    def test_recovery_only_adds_a_route_if_its_absence_was_confirmed(self):
        us = surface("us")
        unavailable = replace(
            us, retrieved_at=DAY, listings=(), error="no response", observed_on=None
        )
        future = replace(us, retrieved_at=NEXT, observed_on=None)
        for earlier, count in (([], 0), ([us], 0), ([replace(us, listings=())], 1)):
            interrupted = read([*earlier, unavailable])
            returned = read([future], interrupted)
            delta = coverage.changes(report(interrupted), report(returned))
            self.assertEqual(len(delta["added"]), count)

    def test_one_feed_withdraws_a_route_while_another_cannot_confirm_absence(self):
        us, other = surface("us"), surface("global")
        initial = read([us, other])
        empty = replace(us, retrieved_at=DAY, observed_on=None, listings=())
        failed = replace(other, retrieved_at=DAY, listings=(), error="offline")
        for failure in (True, False):
            with self.subTest(failure=failure):
                checks = [empty, failed] if failure else [empty]
                partial = read(checks, initial, stale_after=timedelta(days=1))
                interrupted = report(partial)
                delta = coverage.changes(report(initial), interrupted)
                self.assertFalse(delta["lost"])
                self.assertEqual(
                    [s["surface"] for s in delta["surfaces"]["lost"]], ["us"]
                )
                self.assertEqual(counts(by_source(partial)), (0, 0, 4))

                # An intervening refresh must not forget the pending withdrawal.
                later = read(
                    [], json.loads(json.dumps(partial)), stale_after=timedelta(days=1)
                )
                restored = replace(other, retrieved_at=NEXT, observed_on=None)
                gone = read([restored], later)
                loss = coverage.changes(report(later), report(gone))
                self.assertEqual(
                    [r["target"]["offer"]["geography"] for r in loss["lost"]], ["US"]
                )
                self.assertFalse(loss["surfaces"]["lost"])

                returned = replace(us, retrieved_at=NEXT, observed_on=None)
                back = read([restored, returned], later)
                recovery = coverage.changes(report(later), report(back))
                self.assertFalse(recovery["added"] or recovery["lost"])
                self.assertEqual(
                    [s["surface"] for s in recovery["surfaces"]["added"]], ["us"]
                )

                # Once a loss is confirmed, a subsequent return is a real gain.
                relisted = replace(returned, retrieved_at="2026-12-30T00:00:00Z")
                again = read([relisted], gone)
                added = coverage.changes(report(gone), report(again))["added"]
                self.assertEqual(
                    [r["target"] for r in added], [loss["lost"][0]["target"]]
                )

    def test_inventory_retains_the_latest_source_and_counts_failed_attempts(self):
        us = surface("us")
        failure = replace(
            us, retrieved_at=DAY, listings=(), error="timeout", revision=None
        )
        failed = read([us, failure])
        (entry,) = refresh.inventory(failed)
        self.assertEqual(entry["refreshed"], "by_hand")
        self.assertEqual(entry["runs"]["recorded"], 2)
        self.assertEqual(entry["runs"]["confirmed"], 1)
        self.assertEqual(entry["status"], "failed")
        self.assertEqual(entry["url"], us.source_url)
        self.assertEqual(entry["confirmed_at"], us.retrieved_at)
        self.assertEqual(entry["source_date"], us.observed_on)
        self.assertEqual(entry["covers"]["listings"], 1)
        self.assertIsNone(refresh.inventory(read([failure]))[0]["covers"])
        self.assertEqual(refresh.publication(failed)["data"], {})
        with self.assertRaises(ValueError):
            refresh.run(failed, sources=(), now=NEXT)

    def test_a_new_receipt_updates_the_confirmation_without_fabricating_a_change(self):
        us = surface("us")
        one = read([us])
        same = replace(us, revision="next", observed_on=None, retrieved_at=DAY)
        more = read([same], one)
        self.assertEqual(more["data"], one["data"])
        self.assertEqual(
            report(more)["surfaces"][0]["last_confirmed"]["revision"], "next"
        )
        changed = read([replace(same, upstream="Original", retrieved_at=NEXT)], more)
        diff = coverage.changes(report(more), report(changed))
        self.assertEqual(
            diff["changed"][0]["fields"]["origins"], [["OpenRouter"], ["Original"]]
        )

    def test_a_surface_can_lose_a_route_without_the_aggregator_losing_it(self):
        us = surface("us")
        mirror = replace(us, surface="mirror")
        one = read([us, mirror])
        two = read(
            [replace(mirror, listings=(), observed_on=None, retrieved_at=DAY)], one
        )
        diff = coverage.changes(report(one), report(two))
        self.assertFalse(diff["lost"] or diff["added"] or diff["changed"])
        self.assertEqual(diff["surfaces"]["lost"][0]["surface"], "mirror")
        self.assertEqual(diff["surfaces"]["models"][0]["after"], "missing")

    def test_detect_changed_price_fields_even_if_the_result_is_still_incomplete(self):
        us = surface("us")
        (row,) = us.listings
        one = read(
            [replace(us, listings=(replace(row, rates=pricing.Rates(None, "0.55")),))]
        )
        two = read(
            [
                replace(
                    us,
                    listings=(replace(row, rates=pricing.Rates("0.11", None)),),
                    observed_on=None,
                    retrieved_at=DAY,
                )
            ],
            one,
        )
        change = coverage.changes(report(one), report(two))["changed"][0]
        self.assertEqual(change["before"], "incomplete")
        self.assertEqual(change["after"], "incomplete")
        self.assertEqual(change["fields"]["missing"], [["uncached"], ["output"]])

    def test_new_model_only_row_is_a_presence_change(self):
        us = surface("us")
        prior = read([replace(us, listings=())])
        row = coverage.Listing(None, None, "catalog ID")
        after = read(
            [replace(us, listings=(row,), observed_on=None, retrieved_at=DAY)], prior
        )
        result = coverage.changes(report(prior), report(after))
        self.assertFalse(result["added"] or result["lost"])
        self.assertEqual(result["models"][0]["after"], "present")

    def test_removing_a_guess_does_not_lose_a_confirmed_route(self):
        us = surface("us")
        guess = replace(us.listings[0], match="derived")
        initial = read([replace(us, listings=(guess,))])
        gone = read(
            [replace(us, listings=(), retrieved_at=DAY, observed_on=None)], initial
        )
        result = coverage.changes(report(initial), report(gone))
        self.assertFalse(result["lost"])
        self.assertEqual(result["changed"][0]["before"], "derived")

    def test_confirmed_change_failure_and_recovery_round_trip(self):
        us = surface("us")
        one = read(coverage.LUNA)
        old = json.loads(json.dumps(one))
        (row,) = us.listings
        changed = replace(
            us,
            retrieved_at=DAY,
            observed_on=None,
            revision="2",
            listings=(replace(row, rates=pricing.Rates("0.12", "0.55")),),
        )
        saved = coverage.refresh([changed], previous=one)
        self.assertEqual(one, old)
        two = saved["snapshot"]
        self.assertEqual(counts(by_source(two)), (4, 3, 4))
        change = coverage.changes(report(one), report(two))
        self.assertEqual(len(change["changed"]), 1)
        self.assertEqual(change["changed"][0]["after"], "conflict")
        with TemporaryDirectory() as root:
            refresh.save(saved, root)
            self.assertEqual(refresh.load(root), two)
        part = next(s for s in two["data"].values() if s["records"][0]["history"])
        earlier = part["records"][0]["history"][0]
        self.assertEqual(earlier["evidence"][0]["revision"], us.revision)
        self.assertEqual(earlier["value"]["listings"][0]["rates"]["uncached"], "0.11")
        self.assertEqual(report(two), report(json.loads(json.dumps(two))))

    def test_failure_and_staleness_cannot_withdraw_a_listing(self):
        us = surface("us")
        initial = read(coverage.LUNA)
        failure = replace(
            us, retrieved_at=DAY, listings=(), error="timeout", revision=None
        )
        failed = read([failure], initial)
        self.assertEqual(initial["data"], failed["data"])
        self.assertEqual(counts(by_source(failed)), (3, 3, 4))
        old = next(x for x in report(failed)["surfaces"] if x["surface"] == "us")
        self.assertEqual(old["status"], "failed")
        self.assertEqual(old["last_confirmed"]["retrieved_at"], us.retrieved_at)
        self.assertEqual(old["error"], "timeout")
        diff = coverage.changes(report(initial), report(failed))
        self.assertFalse(diff["lost"])
        self.assertEqual(diff["changed"][0]["after"], "failed")
        stale = read([], initial, now=DAY, stale_after=timedelta(hours=1))
        self.assertEqual(counts(by_source(stale)), (0, 0, 4))
        self.assertEqual(by_source(stale)["models"][LUNA], "stale")
        self.assertFalse(coverage.changes(report(initial), report(stale))["lost"])
        self.assertEqual(by_source(read([failure]))["models"][LUNA], "failed")
        recovered = read([replace(us, retrieved_at=NEXT, observed_on=None)], failed)
        self.assertEqual(counts(by_source(recovered)), (4, 4, 4))

    def test_confirmed_absence_withdraws_only_that_surface_and_can_return(self):
        us = surface("us")
        one = read(coverage.LUNA)
        two = read(
            [
                replace(
                    us,
                    listings=(),
                    revision="empty",
                    retrieved_at=DAY,
                    observed_on=None,
                )
            ],
            one,
        )
        self.assertEqual(counts(by_source(two)), (3, 3, 4))
        changes = coverage.changes(report(one), report(two))
        self.assertEqual(len(changes["lost"]), 1)
        self.assertEqual(changes["lost"][0]["target"]["offer"]["geography"], "US")
        three = read([replace(us, retrieved_at=NEXT, observed_on=None)], two)
        self.assertEqual(len(coverage.changes(report(two), report(three))["added"]), 1)

    def test_a_new_reference_changes_the_denominator_without_inventing_a_gain(self):
        snapshot = read(coverage.LUNA)
        before = report(snapshot)
        after = report(snapshot, (*pricing.LUNA, pricing.FLEX))
        self.assertEqual(counts(after["aggregators"]["OpenRouter"]), (4, 4, 5))
        self.assertEqual(counts(after["aggregators"]["Artificial Analysis"]), (2, 2, 5))
        delta = coverage.changes(before, after)
        self.assertEqual(len(delta["reference_added"]), 1)
        self.assertFalse(delta["added"] or delta["lost"] or delta["changed"])
        self.assertEqual(
            coverage.changes(after, before)["reference_removed"],
            delta["reference_added"],
        )
        with self.assertRaises(ValueError):
            coverage.changes(
                before, report(snapshot, requests=(pricing.Request(9, 9),))
            )
