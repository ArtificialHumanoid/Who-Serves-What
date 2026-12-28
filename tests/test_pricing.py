"""Check prices against the dated examples in issue #16 without calling a model."""

import json
import unittest
from dataclasses import replace
from fractions import Fraction
from unittest.mock import patch

from who_serves_what import pricing
from who_serves_what.pricing import Rates, Request

STANDARD, GLOBAL, US, BATCH = pricing.LUNA
LUNA = "gpt-6-luna"
PROMPT = Request(10_000, 1_000)


def compare(*requests, quotes=pricing.LUNA, **filters):
    return pricing.compare(LUNA, requests or [PROMPT], quotes=quotes, **filters)


def amount(row):
    return Fraction(*row["total"])


class PricingTests(unittest.TestCase):
    def test_offline_tie_and_delivery(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
            result = compare()
        self.assertEqual(result, json.loads(json.dumps(result)))
        self.assertEqual([r["position"] for r in result["ranked"]], [1, 1, 3])
        self.assertEqual(
            list(map(amount, result["ranked"])),
            [Fraction("0.00150"), Fraction("0.00150"), Fraction("0.00165")],
        )
        self.assertEqual(result["excluded"][0]["reason"], "delivery_window")
        self.assertEqual(len(compare(max_batch_hours=23)["ranked"]), 3)
        batch = compare(max_batch_hours=24)["ranked"][0]
        self.assertEqual(batch["offer"]["tier"], "Batch")
        self.assertEqual(amount(batch), Fraction("0.00075"))
        self.assertEqual(batch["quote"]["batch_hours"], 24)
        self.assertTrue(batch["quote"]["source_url"].startswith("https://"))
        self.assertIn("T", batch["quote"]["retrieved_at"])
        self.assertIsNone(batch["quote"]["effective_on"])

    def test_us_only_excludes_the_cheaper_routes_even_with_time_for_batch(self):
        result = compare(geography="US", max_batch_hours=24)
        (row,) = result["ranked"]
        self.assertEqual(row["offer"]["provider_id"], "us.openai.gpt-6-luna")
        self.assertEqual(amount(row), Fraction("0.00165"))
        self.assertEqual([r["reason"] for r in result["excluded"]], ["geography"] * 3)

    def test_equal_prices_do_not_substitute_for_another_tier_or_channel(self):
        gateway = replace(STANDARD, offer=replace(STANDARD.offer, channel="Gateway"))
        earlier = replace(STANDARD, offer=replace(STANDARD.offer, model_version="old"))
        result = compare(quotes=[STANDARD, gateway, earlier, STANDARD])
        self.assertEqual(
            {row["offer"]["channel"] for row in result["ranked"]}, {"direct", "Gateway"}
        )
        self.assertEqual(result["excluded"][0]["reason"], "different_version")
        result = compare(quotes=[pricing.FLEX, BATCH], max_batch_hours=24)
        self.assertEqual([row["position"] for row in result["ranked"]], [1, 1])
        result = compare(quotes=[pricing.FLEX], max_batch_hours=24, tier="Batch")
        self.assertFalse(result["ranked"])
        self.assertEqual(result["excluded"][0]["reason"], "tier")

    def test_each_prompt_selects_its_own_band_and_prices_the_entire_request(self):
        short, long = Request(272_000, 1000), Request(272_001, 1000)
        for quote, expected in (
            (STANDARD, ("0.0277", "0.0551502")),
            (GLOBAL, ("0.0277", "0.0551502")),
            (US, ("0.03047", "0.06066522")),
            (BATCH, ("0.01385", "0.0275751")),
        ):
            with self.subTest(offer=quote.offer):
                (row,) = compare(short, long, quotes=[quote], max_batch_hours=24)[
                    "ranked"
                ]
                self.assertEqual(
                    [r["band"] for r in row["requests"]], ["short", "long"]
                )
                self.assertEqual(
                    list(map(amount, row["requests"])), list(map(Fraction, expected))
                )
                self.assertEqual(amount(row), sum(map(Fraction, expected)))
        twin = Request(150_000, 0)
        (row,) = compare(twin, twin, quotes=[STANDARD])["ranked"]
        self.assertEqual(amount(row), Fraction("0.03"))
        inclusive = replace(STANDARD, boundary="long")
        self.assertEqual(
            amount(compare(short, quotes=[inclusive])["ranked"][0]), Fraction("0.05515")
        )

    def test_cached_and_reasoning_tokens_are_subsets_and_fees_are_per_request(self):
        request = Request(
            10_000, 1000, cache_read=3000, cache_write=2000, reasoning=400
        )
        quote = replace(STANDARD, short=replace(STANDARD.short, fee="0.0001"))
        (row,) = compare(request, request, quotes=[quote])["ranked"]
        part = row["requests"][0]
        self.assertEqual(
            part["units"],
            {
                "uncached": 5000,
                "cache_read": 3000,
                "cache_write": 2000,
                "output": 1000,
                "fee": 1,
            },
        )
        self.assertEqual(
            {k: Fraction(*v) for k, v in part["costs"].items()},
            {
                "uncached": Fraction("0.0005"),
                "cache_read": Fraction("0.00003"),
                "cache_write": Fraction("0.00025"),
                "output": Fraction("0.0005"),
                "fee": Fraction("0.0001"),
            },
        )
        self.assertEqual(amount(row), Fraction("0.00276"))
        mixed = Request(272_001, 0, cache_read=200_000, cache_write=72_001)
        (row,) = compare(mixed, quotes=[STANDARD])["ranked"]
        self.assertEqual(amount(row), Fraction("0.02200025"))

    def test_only_missing_applicable_rates_prevent_a_total(self):
        quote = replace(STANDARD, short=Rates("0.1", "0.5"))
        self.assertEqual(
            amount(compare(quotes=[quote])["ranked"][0]), Fraction("0.0015")
        )
        request = Request(20, 0, cache_read=10, cache_write=5)
        result = compare(PROMPT, request, quotes=[quote])
        (pending,) = result["unranked"]
        self.assertFalse(result["ranked"])
        self.assertIsNone(pending["total"])
        self.assertEqual(pending["reason"], "missing_rate")
        self.assertEqual(
            pending["requests"][1]["missing"], ["cache_read", "cache_write"]
        )
        self.assertIsNone(pending["requests"][1]["costs"]["cache_write"])
        self.assertEqual(amount(pending["requests"][0]), Fraction("0.0015"))
        missing_fee = replace(quote, short=Rates(0, 0, fee=None))
        self.assertEqual(
            compare(quotes=[missing_fee])["unranked"][0]["requests"][0]["missing"],
            ["fee"],
        )
        for q, why in (
            (replace(quote, long=None), "missing_band"),
            (replace(quote, whole_request=False), "marginal_rates"),
            (replace(quote, currency="EUR"), "different_currency"),
        ):
            result = compare(Request(272_001, 0), quotes=[q])
            self.assertEqual(result["unranked"][0]["reason"], why)
            self.assertFalse(result["ranked"])

    def test_units_and_ties_beyond_float_precision(self):
        low = replace(STANDARD, per_tokens=1, short=Rates(Fraction(1, 3), 0))
        high = replace(US, per_tokens=3, short=Rates("1.00000000000000000000001", 0))
        result = compare(Request(1, 0), quotes=(q for q in (high, low)))
        self.assertEqual([r["position"] for r in result["ranked"]], [1, 2])
        self.assertEqual(result["ranked"][0]["total"], [1, 3])
        self.assertGreater(amount(result["ranked"][1]), Fraction(1, 3))
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_conflicting_schedules_never_double_count_a_single_route(self):
        result = compare(quotes=[STANDARD, replace(STANDARD, short=Rates(0, 0)), US])
        self.assertEqual(len(result["ranked"]), 1)
        self.assertEqual(result["unranked"][0]["reason"], "conflicting_quotes")
        self.assertEqual(len(result["unranked"][0]["quotes"]), 2)

    def test_flat_schedule_keeps_the_whole_workload_in_one_band(self):
        quote = replace(STANDARD, threshold=None, long=None, effective_on="2026-12-01")
        (row,) = compare(Request(300_000, 10_000), quotes=[quote])["ranked"]
        self.assertEqual(amount(row), Fraction("0.035"))
        self.assertEqual(row["requests"][0]["band"], "flat")
        self.assertEqual(row["quote"]["effective_on"], "2026-12-01")

    def test_invalid_data_cannot_be_ranked(self):
        for make in (
            lambda: Request(-1, 3),
            lambda: Request(1, True),
            lambda: Request(2, 1, cache_read=2, cache_write=1),
            lambda: Request(2, 1, reasoning=2),
            lambda: Rates(0.1, 0),
            lambda: Rates("-2", 0),
            lambda: Rates(1, -1),
            lambda: replace(STANDARD, per_tokens=0),
            lambda: replace(STANDARD, threshold=True),
            lambda: replace(STANDARD, boundary="both"),
            lambda: replace(STANDARD, whole_request=0),
            lambda: replace(STANDARD, batch_hours=-1),
            lambda: replace(BATCH, batch_hours=None),
            lambda: replace(STANDARD, short=None),
            lambda: replace(STANDARD, long="unknown"),
            lambda: replace(STANDARD, threshold=None),
            lambda: replace(STANDARD, source_url="missing"),
            lambda: replace(STANDARD, retrieved_at="2026-12-25"),
            lambda: replace(STANDARD, effective_on="invalid"),
            lambda: replace(STANDARD, currency=" "),
            lambda: replace(US.offer, provider_id=""),
            lambda: compare(max_batch_hours=True),
            lambda: compare(tier=""),
            lambda: pricing.compare(LUNA, [], quotes=[]),
            lambda: compare("invalid"),
            lambda: compare(quotes=["invalid"]),
        ):
            with self.subTest(make=make), self.assertRaises((ValueError, TypeError)):
                make()
