"""Check price collection with small, independent catalog responses."""

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from who_serves_what import CollectionError, coverage, pricing, refresh

MODEL = "openai/gpt-6-luna"
GEMINI = "google/gemini-3.8-flash"
DAY = "2026-12-28T00:00:00Z"
NEXT = "2026-12-29T00:00:00Z"
SHORT = pricing.Request(272_000, 10, cache_read=1, cache_write=1)
LONG = pricing.Request(272_001, 10)


def endpoint(tag="openai", provider="OpenAI", model=MODEL, tier=None):
    return {
        "model_id": model,
        "tag": tag,
        "provider_name": provider,
        "service_tier": tier,
        "pricing": {
            "prompt": "0.0000001",
            "completion": "0.0000005",
            "input_cache_read": "0.00000001",
            "input_cache_write": "0.000000125",
            "overrides": [
                {
                    "min_prompt_tokens": 272000,
                    "prompt": "0.0000002",
                    "completion": "0.00000075",
                    "input_cache_read": "0.00000002",
                    "input_cache_write": "0.00000025",
                }
            ],
        },
    }


def endpoints(*rows, model=MODEL):
    return {"data": {"id": model, "endpoints": list(rows)}}


def replay(source, body, at=DAY):
    capture = {"url": coverage.sources()[source]["url"], "retrieved_at": at}
    if body is None:
        return dict(capture, error="offline")
    return dict(capture, text=body if isinstance(body, str) else json.dumps(body))


def run(feeds, at=DAY, **options):
    with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
        return coverage.collect(
            sources=tuple(feeds),
            replay=[replay(name, doc, at) for name, doc in feeds.items()] * 2,
            **options,
        )


def report(result, requests=(SHORT, LONG), references=pricing.LUNA):
    return coverage.compare(result["snapshot"], requests, references=references)


def group(result, name="OpenRouter", **options):
    return report(result, **options)["aggregators"][name]


def match(group, quote, band="short"):
    return next(
        o
        for o in group["offers"]
        if o["target"]["offer"] == vars(quote.offer) and o["target"]["band"] == band
    )


def discount(row):
    row["pricing"] = {
        "prompt": "0.00000005",
        "completion": "0.00000025",
        "input_cache_read": "0.000000005",
        "input_cache_write": "0.0000000625",
        "overrides": [
            {
                "min_prompt_tokens": 272000,
                "prompt": "0.0000001",
                "completion": "0.000000375",
                "input_cache_read": "0.00000001",
                "input_cache_write": "0.000000125",
            }
        ],
    }
    return row


def router():
    bedrock = endpoint("amazon-bedrock/global", "Amazon Bedrock")
    flex = discount(endpoint("openai/flex", tier="flex"))
    us = endpoint("amazon-bedrock/us-east-1", "Amazon Bedrock")
    us["pricing"] = {
        "prompt": "0.00000011",
        "completion": "0.00000055",
        "input_cache_read": "0.000000011",
        "input_cache_write": "0.0000001375",
        "overrides": [
            {
                "min_prompt_tokens": 272000,
                "prompt": "0.00000022",
                "completion": "0.000000825",
                "input_cache_read": "0.000000022",
                "input_cache_write": "0.000000275",
            }
        ],
    }
    batch = MODEL + ":batch"
    return {
        "openrouter_global": endpoints(flex, bedrock, endpoint(), endpoint()),
        "openrouter_us": endpoints(us),
        "openrouter_batch": endpoints(discount(endpoint(model=batch)), model=batch),
    }


class CatalogTests(unittest.TestCase):
    def test_every_change_needs_two_readings_but_a_confirmation_needs_one(self):
        source = "openrouter_global"
        first = endpoints(endpoint())
        cheaper = endpoints(discount(endpoint()))
        larger = endpoints(
            endpoint(), endpoint("amazon-bedrock/global", "Amazon Bedrock")
        )

        def check(previous, *readings, at=NEXT):
            return coverage.collect(
                previous,
                sources=source,
                replay=[replay(source, r, at) for r in readings],
            )

        before = check(None, first, first, at=DAY)["snapshot"]
        for previous, changed in ((None, first), (before, cheaper), (before, larger)):
            for other in ([], [None], [larger if changed == first else first]):
                with self.subTest(changed=changed, other=other):
                    result = check(previous, changed, *other)
                    self.assertTrue(result["report"]["alerts"])
                    self.assertEqual(
                        result["snapshot"]["data"], before["data"] if previous else {}
                    )
                    entry = refresh.inventory(result["snapshot"])[0]
                    self.assertEqual(entry["confirmed_at"], DAY if previous else None)
        unchanged = check(before, first)
        self.assertFalse(unchanged["report"]["alerts"])
        self.assertEqual(len(unchanged["report"]["sources"][source]["captures"]), 1)

    def test_change_report_keeps_both_prices_and_distinguishes_additions_and_losses(
        self,
    ):
        source = "openrouter_global"
        bedrock = endpoint("amazon-bedrock/global", "Amazon Bedrock")
        first = run({source: endpoints(endpoint(), bedrock)})
        flex = discount(endpoint("openai/flex", tier="flex"))
        changed = endpoints(discount(endpoint()), flex)
        again = endpoints(flex, discount(endpoint()), flex)
        previous = first["snapshot"]
        with patch("time.sleep", side_effect=AssertionError):
            result = coverage.collect(
                previous,
                sources=source,
                recheck_after=60,
                replay=[replay(source, page, NEXT) for page in (changed, again)],
            )
        report = result["report"]
        self.assertEqual(report["previous_revision"], previous["revision"])
        self.assertTrue(report["changed"])
        outcome = report["sources"][source]
        self.assertEqual(outcome["status"], "updated")
        self.assertEqual(len(outcome["captures"]), 2)
        self.assertEqual(
            [len(outcome[k]) for k in ("added", "corrected", "removed")], [2, 2, 2]
        )
        for change in outcome["corrected"]:
            self.assertEqual(change["previous"]["target"], change["current"]["target"])
            self.assertNotEqual(change["previous"]["rates"], change["current"]["rates"])
        self.assertEqual(outcome["previous"]["retrieved_at"], DAY)
        self.assertEqual(outcome["current"]["retrieved_at"], NEXT)
        self.assertEqual(
            outcome["current"]["revision"], outcome["captures"][-1]["sha256"]
        )
        self.assertNotEqual(
            outcome["current"]["revision"], outcome["previous"]["revision"]
        )
        with TemporaryDirectory() as path:
            refresh.save(result, path)
            self.assertEqual(
                coverage.collect(
                    previous, sources=source, replay=refresh.captured(path)
                ),
                result,
            )

    def test_live_confirmation_waits_once_for_the_changed_feeds(self):
        feeds = router()
        bodies = {
            coverage.sources()[name]["url"]: json.dumps(page)
            for name, page in feeds.items()
        }
        calls = []

        def fetch(url, *_):
            calls.append(url)
            return bodies[url], None

        with (
            patch("who_serves_what._sources._fetch", side_effect=fetch),
            patch("time.sleep", side_effect=calls.append),
        ):
            for wait in (-1, True, "60", float("nan"), 86401):
                with self.assertRaises((TypeError, ValueError)):
                    coverage.collect(sources=feeds, recheck_after=wait)
            result = coverage.collect(sources=feeds, recheck_after=60)
            self.assertFalse(result["report"]["alerts"])
            self.assertEqual(calls, [*bodies, 60, *bodies])
            calls.clear()
            again = coverage.collect(
                result["snapshot"], sources=feeds, recheck_after=60
            )
            self.assertEqual(calls, list(bodies))
            self.assertFalse(again["report"]["changed"])

    def test_catalog_date_survives_a_reread_and_a_bad_date_only_fails_its_feed(self):
        def catalog(stamp):
            return {
                "meta": {"rows": 1, "generatedAt": stamp},
                "models": [{"slug": "other", "offers": [{}]}],
            }

        page = catalog("2026-12-19T21:30:00-04:00")
        first = run({"sovyron": page})
        earlier = first["snapshot"]
        entry = refresh.inventory(earlier)[0]
        self.assertEqual(entry["source_date"], "2026-12-20")
        self.assertTrue(entry["stale"])
        for stamp in ("2026-12-19T10:00:00Z", "2030-01-01T00:00:00Z", "bad", None):
            feeds = {
                "sovyron": catalog(stamp),
                "openrouter_global": endpoints(endpoint()),
            }
            later = run(feeds, NEXT, previous=earlier)
            sources = later["report"]["sources"]
            self.assertEqual(sources["sovyron"]["status"], "failed")
            self.assertEqual(sources["openrouter_global"]["status"], "updated")
            self.assertEqual(
                report(later)["aggregators"]["Sovyron"]["models"]["gpt-6-luna"],
                "failed",
            )
        newer = run({"sovyron": catalog(NEXT)}, NEXT, previous=earlier)
        self.assertEqual(newer["snapshot"]["data"], earlier["data"])
        self.assertFalse(newer["report"]["alerts"])

    def test_separate_feeds_units_tiers_bands_and_locations(self):
        feeds = router()
        result = run(feeds)
        self.assertEqual(result["report"]["alerts"], [])
        self.assertEqual(len(result["bodies"]), 3)
        matches = group(result)
        self.assertEqual((matches["complete"], matches["total"]), (8, 8))
        self.assertEqual(len(match(matches, pricing.LUNA[0])["evidence"]), 1)
        for item in report(result)["surfaces"]:
            confirm = item["last_confirmed"]
            feed = "openrouter_" + item["surface"]
            self.assertEqual(confirm["retrieved_at"], DAY)
            self.assertEqual(confirm["source_url"], coverage.sources()[feed]["url"])
            digest = sha256(json.dumps(feeds[feed]).encode()).hexdigest()
            self.assertEqual(confirm["revision"], digest)
            self.assertTrue(all(r["location"] for r in confirm["listings"]))
        self.assertEqual(
            group(result, references=(*pricing.LUNA, pricing.FLEX))["complete"], 10
        )
        del feeds["openrouter_batch"]
        partial = group(run(feeds))
        self.assertEqual(partial["complete"], 6)
        self.assertEqual(match(partial, pricing.LUNA[3])["status"], "missing")

    def test_order_and_unrelated_rows_do_not_revise_a_price(self):
        old = run(router())
        feeds = router()
        rows = feeds["openrouter_global"]["data"]["endpoints"]
        rows.reverse()
        rows.append(endpoint("azure", "Azure"))
        new = run(feeds, NEXT, previous=old["snapshot"])
        self.assertEqual(old["snapshot"]["revision"], new["snapshot"]["revision"])
        self.assertEqual(
            new["report"]["sources"]["openrouter_global"]["status"], "current"
        )
        for entry in refresh.inventory(new["snapshot"]):
            self.assertEqual(entry["refreshed"], "on_demand")
            self.assertEqual(entry["confirmed_at"], NEXT)
            self.assertEqual(entry["runs"]["confirmed"], 2)

    def test_errors_and_partial_responses_cannot_withdraw_a_listing(self):
        source = "openrouter_global"
        before = run({source: endpoints(endpoint())})
        bad = [
            None,
            "bad json",
            '{"data":{},"data":{}}',
            "NaN",
            endpoints(endpoint(), model="openai/other"),
            endpoints(endpoint(model=MODEL + ":batch")),
            endpoints(endpoint(tier="flex")),
            endpoints(endpoint(provider="Amazon Bedrock")),
            endpoints(endpoint(), {}),
            endpoints(endpoint(), discount(endpoint())),
            endpoints(),
            {"data": {"id": MODEL}},
            dict(endpoints(endpoint()), has_more=True),
            dict(endpoints(endpoint()), pagination={"page": 1, "total_pages": 2}),
            dict(endpoints(endpoint()), partial=True),
            endpoints(dict(endpoint(), pricing={"prompt": 0.1})),
            endpoints(dict(endpoint(), pricing={"overrides": [{"min_unit_index": 1}]})),
        ]
        for body in bad:
            with self.subTest(body=body):
                after = run({source: body}, NEXT, previous=before["snapshot"])
                self.assertEqual(after["snapshot"]["data"], before["snapshot"]["data"])
                self.assertEqual(len(after["report"]["alerts"]), 1)
                self.assertEqual(report(after)["surfaces"][0]["status"], "failed")
                self.assertEqual(
                    refresh.inventory(after["snapshot"])[0]["confirmed_at"], DAY
                )
                self.assertFalse(
                    coverage.changes(report(before), report(after))["lost"]
                )

    def test_a_feed_can_supersede_a_dated_manual_observation(self):
        previous = coverage.refresh(coverage.LUNA)["snapshot"]
        feed = "openrouter_global"
        later = run({feed: endpoints(endpoint())}, previous=previous)
        outcome = later["report"]["sources"][feed]
        self.assertEqual(outcome["status"], "updated")
        self.assertEqual(outcome["previous"]["observed_on"], "2026-12-25")
        self.assertIsNone(outcome["current"]["observed_on"])
        self.assertEqual(outcome["current"]["collector"], feed)
        self.assertEqual(previous["revision"], later["report"]["previous_revision"])

    def test_conflicting_manual_prices_do_not_block_other_feeds_or_force_a_pairing(
        self,
    ):
        check = coverage.LUNA[0]
        row = replace(
            check.listings[0], location="data.endpoints / tag=openai / pricing"
        )
        other = replace(row, rates=pricing.Rates(1, 2))
        previous = coverage.refresh([replace(check, listings=(row, other))])["snapshot"]
        source = "openrouter_global"
        result = run({**router(), source: None}, previous=previous)
        outcomes = result["report"]["sources"]
        self.assertEqual(outcomes["openrouter_us"]["status"], "updated")
        self.assertEqual(outcomes[source]["status"], "failed")
        self.assertEqual(outcomes[source]["previous"], outcomes[source]["current"])
        self.assertFalse(outcomes[source]["removed"])

        later = run({source: endpoints(endpoint())}, NEXT, previous=result["snapshot"])
        outcome = later["report"]["sources"][source]
        self.assertEqual(len(outcome["removed"]), 2)
        self.assertEqual(len(outcome["added"]), 2)
        self.assertFalse(outcome["corrected"])

    def test_a_confirmation_cannot_come_from_an_earlier_capture(self):
        source = "openrouter_global"
        body = endpoints(endpoint())
        result = coverage.collect(
            sources=source,
            replay=[replay(source, body, at) for at in (NEXT, DAY)],
        )
        self.assertTrue(result["report"]["alerts"])
        self.assertFalse(result["snapshot"]["data"])

    def test_a_missing_generation_date_cannot_make_an_old_catalog_fresh(self):
        page = {
            "meta": {"rows": 1, "generatedAt": DAY},
            "models": [{"slug": "other", "offers": [{}]}],
        }
        first = run({"sovyron": page})["snapshot"]
        del page["meta"]["generatedAt"]
        after = run({"sovyron": page}, NEXT, previous=first)
        self.assertEqual(after["snapshot"]["data"], first["data"])
        self.assertEqual(after["report"]["sources"]["sovyron"]["status"], "failed")

    def test_preserve_exact_changes_and_missing_cache_rates(self):
        feed = endpoint()
        feed["pricing"]["prompt"] = "0.000000100000000000000001"
        del feed["pricing"]["input_cache_read"]
        result = run({"openrouter_global": endpoints(feed)})
        row = match(group(result), pricing.LUNA[0])
        self.assertEqual(row["status"], "conflict")
        self.assertEqual(row["conflicts"], ["uncached"])
        self.assertEqual(row["missing"], ["cache_read"])
        self.assertEqual(
            match(group(result), pricing.LUNA[0], "long")["status"], "verified"
        )

    def test_recognized_provider_with_an_unfamiliar_default_tag_needs_review(self):
        source = "openrouter_global"
        prior = run({source: endpoints(endpoint())})["snapshot"]
        renamed = endpoints(endpoint("openai/renamed"))
        result = coverage.collect(
            prior, sources=source, replay=[replay(source, renamed, NEXT)] * 2
        )
        self.assertTrue(result["report"]["alerts"])
        self.assertEqual(result["snapshot"]["data"], prior["data"])
        self.assertFalse(
            coverage.changes(report({"snapshot": prior}), report(result))["lost"]
        )

    def test_other_providers_show_model_presence_without_a_route_match(self):
        slug = "gpt-6-luna"
        model = {"slug": slug, "offers": [{"providerId": "azure", "modelId": slug}]}
        page = {"meta": {"rows": 1}, "models": [model]}
        feeds = {
            "openrouter_global": endpoints(endpoint("azure", "Azure")),
            "vercel": endpoints({"provider_name": "azure", "name": "azure | " + MODEL}),
            "sovyron": page,
            "benchmark_heaven": {
                "model": {
                    "family_key": slug,
                    "offers": [
                        {
                            "source": "OpenRouter",
                            "platform": "OpenRouter",
                            "unit": "per_1m_token",
                            "or_model_id": MODEL,
                            "provider": "Azure",
                            "endpoint_tag": "azure",
                        }
                    ],
                }
            },
        }
        before = run(feeds)
        self.assertFalse(before["report"]["alerts"])
        for item in report(before)["aggregators"].values():
            self.assertEqual(item["models"][slug], "present")
            self.assertEqual(item["identified"], 0)
        model["slug"] += "-other"
        after = group(run({"sovyron": page}), "Sovyron")
        self.assertEqual(after["models"][slug], "missing")

    def test_inherited_overrides_and_request_fees(self):
        row = endpoint()
        row["pricing"]["request"] = "0.001"
        del row["pricing"]["overrides"][0]["input_cache_read"]
        long = match(
            group(run({"openrouter_global": endpoints(row)})), pricing.LUNA[0], "long"
        )
        self.assertEqual(long["conflicts"], ["cache_read", "fee"])
        self.assertEqual(long["evidence"][0]["rates"]["cache_read"], "0.00000001")

    def test_replay_and_publication(self):
        feeds = router()
        feeds["openrouter_us"] = None
        result = run(feeds)
        self.assertEqual(len(result["report"]["alerts"]), 1)
        self.assertEqual(group(result)["complete"], 6)
        with TemporaryDirectory() as path:
            refresh.save(result, path)
            saved = refresh.captured(path)
            self.assertEqual(refresh.load(path), result["snapshot"])
            published = refresh.publication(result["snapshot"])
            self.assertEqual((published["data"], published["health"]), ({}, {}))
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
            again = coverage.collect(sources=feeds, replay=saved)
            self.assertEqual(again, result)
            for row in saved:
                if "text" in row:
                    row["text"] += " "
            damaged = coverage.collect(sources=feeds, replay=saved)
            self.assertEqual(len(damaged["report"]["alerts"]), 3)
            partial = coverage.collect(sources="openrouter_global", replay=[])
            self.assertEqual(len(partial["report"]["alerts"]), 1)
            for options in (
                {"sources": "other"},
                {"sources": ()},
                {"previous": refresh.bundled()},
                {"stale_after": 3},
            ):
                with self.assertRaises(ValueError):
                    coverage.collect(**options)

    def test_a_disappearing_route_requires_a_second_complete_read(self):
        source = "openrouter_global"
        first = endpoints(
            endpoint(), endpoint("amazon-bedrock/global", "Amazon Bedrock")
        )
        prior = run({source: first})["snapshot"]
        partial = endpoints(endpoint())
        incomplete = coverage.collect(
            prior, sources=source, replay=[replay(source, partial, NEXT)]
        )
        self.assertEqual(incomplete["snapshot"]["data"], prior["data"])
        self.assertTrue(incomplete["report"]["alerts"])
        for again in (None, first, partial):
            with self.subTest(again=again):
                saved = [replay(source, body, NEXT) for body in (partial, again)]
                result = coverage.collect(prior, sources=source, replay=saved)
                outcome = result["report"]["sources"][source]
                self.assertEqual(len(outcome["captures"]), 2)
                if again == partial:
                    self.assertEqual(outcome["status"], "updated")
                    self.assertEqual(group(result)["complete"], 2)
                else:
                    self.assertEqual(outcome["status"], "failed")
                    self.assertEqual(result["snapshot"]["data"], prior["data"])

    def test_sovyron_profiles_and_counts(self):
        offer = {
            "providerId": "amazon-bedrock",
            "modelId": "global.openai.gpt-6-luna",
            "region": "global",
            "input": 0.1,
            "output": 0.5,
            "free": False,
            "planBased": False,
            "cacheRead": 0.01,
            "cacheWrite": 0.125,
            "tiers": [{"contextOver": 272000, "input": 0.2, "output": 0.75}],
        }
        page = {
            "meta": {"rows": 2},
            "models": [
                {
                    "slug": "gpt-6-luna",
                    "offers": [
                        offer,
                        dict(offer, modelId="openai.gpt-6-luna", region=None),
                    ],
                }
            ],
        }
        result = run({"sovyron": page})
        self.assertEqual(group(result, "Sovyron")["complete"], 2)
        self.assertEqual(
            match(group(result, "Sovyron"), pricing.LUNA[2])["status"], "missing"
        )
        for bad in (dict(page, meta={"rows": 3}), dict(page, models=[{}])):
            self.assertTrue(run({"sovyron": bad})["report"]["alerts"])
        offer["region"] = "us"
        self.assertTrue(run({"sovyron": page})["report"]["alerts"])

    def test_benchmark_heaven_attribution_units_and_numeric_rates(self):
        row = {
            "source": "OpenRouter",
            "platform": "OpenRouter",
            "endpoint_tag": "openai",
            "provider": "OpenAI",
            "or_model_id": MODEL,
            "unit": "per_1m_token",
            "input_per_1m": 0.1,
            "output_per_1m": 0.5,
            "cache_read_per_1m": 0.01,
            "cache_write_per_1m": 0.125,
            "region": "global",
            "price_overrides": [
                {
                    "min_prompt_tokens": 272000,
                    "input_per_1m": 0.2,
                    "output_per_1m": 0.75,
                    "cache_read_per_1m": 0.02,
                    "cache_write_per_1m": 0.25,
                }
            ],
        }
        page = {
            "model": {"family_key": "gpt-6-luna", "offers": [row, {"source": "Other"}]}
        }
        feeds = {"benchmark_heaven": page, "openrouter_global": endpoints(endpoint())}
        result = run(feeds)
        bh = group(result, "Benchmark Heaven")
        self.assertEqual(bh["complete"], 2)
        self.assertEqual(match(bh, pricing.LUNA[0])["origins"], ["OpenRouter"])
        self.assertTrue(
            all(
                ref["origins"] in ([], ["OpenRouter"])
                for ref in report(result)["references"]
            )
        )
        exact = json.dumps(page).replace(
            '"input_per_1m": 0.1,', '"input_per_1m": 0.100000000000000001,'
        )
        other = group(run({"benchmark_heaven": exact}), "Benchmark Heaven")
        self.assertEqual(match(other, pricing.LUNA[0])["status"], "conflict")
        for key, value in (
            ("or_model_id", MODEL + ":batch"),
            ("unit", "other"),
            ("platform", "unknown"),
            ("provider", "Azure"),
        ):
            bad = deepcopy(page)
            bad["model"]["offers"][0][key] = value
            self.assertTrue(run({"benchmark_heaven": bad})["report"]["alerts"])

    def test_vercel_regions_keep_the_base_price_derived(self):
        rates = {
            "prompt": "0.00000011",
            "completion": "0.00000055",
            "prompt_tiers": [
                {"max": 272001, "cost": "0.00000011"},
                {"min": 272001, "cost": "0.00000022"},
            ],
            "completion_tiers": [
                {"min": 0, "max": 272001, "cost": "0.00000055"},
                {"min": 272001, "cost": "0.000000825"},
            ],
        }
        region = {"geo_region": "us", "scope": "zone", "pricing": rates}
        bedrock = {
            "provider_name": "bedrock",
            "name": "bedrock | " + MODEL,
            "pricing": rates,
            "inference_regions": [region],
        }
        source = "vercel"
        result = run({source: endpoints(bedrock)})
        requests = (pricing.Request(272_000, 10), LONG)
        vercel = group(result, "Vercel AI Gateway", requests=requests)
        self.assertEqual(vercel["complete"], 2)
        self.assertEqual(match(vercel, pricing.LUNA[1])["status"], "derived")
        self.assertEqual(match(vercel, pricing.LUNA[2])["status"], "verified")
        bedrock["inference_regions"].append(dict(region, geo_region="eu"))
        self.assertEqual(
            group(run({source: endpoints(bedrock)}), "Vercel AI Gateway")["identified"],
            2,
        )
        for invalid in (dict(region, scope="other"), {"scope": "zone"}):
            bad = dict(bedrock, inference_regions=[invalid])
            self.assertTrue(run({source: endpoints(bad)})["report"]["alerts"])
        rates["prompt_tiers"][1]["min"] = 272000
        self.assertTrue(run({source: endpoints(bedrock)})["report"]["alerts"])

    def test_vercel_flex_is_a_separate_schedule(self):
        flex = {
            "prompt": "0.00000005",
            "completion": "0.00000025",
            "long_context": {
                "threshold": 272001,
                "prompt": "0.0000001",
                "completion": "0.000000375",
            },
        }
        standard = {
            "prompt": "0.0000001",
            "completion": "0.0000005",
            "prompt_tiers": [
                {"max": 272001, "cost": "0.0000001"},
                {"min": 272001, "cost": "0.0000002"},
            ],
            "completion_tiers": [
                {"max": 272001, "cost": "0.0000005"},
                {"min": 272001, "cost": "0.00000075"},
            ],
            "service_tiers": {"flex": flex},
        }
        row = {
            "name": "openai | " + MODEL,
            "provider_name": "openai",
            "pricing": standard,
        }
        result = run({"vercel": endpoints(row)})
        vercel = group(
            result,
            "Vercel AI Gateway",
            requests=(pricing.Request(100, 5), LONG),
            references=(*pricing.LUNA, pricing.FLEX),
        )
        self.assertEqual(vercel["complete"], 4)
        self.assertEqual(match(vercel, pricing.FLEX, "long")["status"], "verified")
        self.assertEqual(match(vercel, pricing.LUNA[3])["status"], "missing")
        del standard["service_tiers"]
        self.assertEqual(
            group(run({"vercel": endpoints(row)}), "Vercel AI Gateway")["identified"], 2
        )

    def test_hugging_face_presence_without_provider_inference(self):
        row = {"id": MODEL, "object": "model"}
        other = dict(row, id=MODEL + "-other")
        for rows, presence in (([other], "missing"), ([other, row], "present")):
            result = run({"hugging_face": {"object": "list", "data": rows}})
            hf = group(result, "Hugging Face")
            self.assertEqual(hf["models"]["gpt-6-luna"], presence)
            self.assertEqual(hf["identified"], 0)
        for bad in ([], [{}], ["other"]):
            self.assertTrue(
                run({"hugging_face": {"object": "list", "data": bad}})["report"][
                    "alerts"
                ]
            )

    def test_gemini_marketplace_does_not_identify_google(self):
        market = {
            "id": GEMINI,
            "object": "model",
            "pricing": {
                "price_basis": "offers_now",
                "unit": "1M tokens",
                "input_usd": 0.075,
                "output_usd": 0.35,
                "list_input_usd": 0.75,
                "list_output_usd": 3.75,
            },
        }
        studio = endpoint("google-ai-studio", "Google AI Studio", GEMINI)
        studio["pricing"] = {"prompt": "0.00000075", "completion": "0.00000375"}
        result = run(
            {"openrouter_flash": endpoints(studio, model=GEMINI), "martllm": market}
        )
        gemini = report(result, [LONG], [coverage.FLASH])["aggregators"]
        self.assertEqual(gemini["OpenRouter"]["complete"], 1)
        self.assertEqual(gemini["MartLLM"]["offers"][0]["status"], "ambiguous")
        self.assertEqual(gemini["MartLLM"]["complete"], 0)
        market["pricing"]["price_basis"] = "paid_7d"
        self.assertFalse(run({"martllm": market})["report"]["alerts"])
        market["pricing"]["unit"] = "per token"
        self.assertTrue(run({"martllm": market})["report"]["alerts"])


class ScheduledTests(unittest.TestCase):
    def test_preview_start_advance_and_preserve_local_history(self):
        feed = "openrouter_global"
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "catalogs"

            def update(body, at=DAY, **options):
                return coverage.update(
                    folder, sources=feed, replay=[replay(feed, body, at)] * 2, **options
                )

            with self.assertRaises(ValueError):
                update(endpoints(endpoint()))
            with self.assertRaises(CollectionError):
                update(None, first_publication=True)
            self.assertFalse(update(endpoints(endpoint()), dry_run=True)["alerts"])
            self.assertFalse(folder.exists())
            initial = update(endpoints(endpoint()), first_publication=True)
            saved = refresh.load(folder)
            self.assertEqual(saved["revision"], initial["revision"])
            self.assertTrue(update(None, NEXT)["alerts"])
            later = refresh.load(folder)
            self.assertEqual(saved["data"], later["data"])
            self.assertEqual(refresh.inventory(later)[0]["status"], "failed")
            with (
                patch.object(refresh, "load", return_value=saved),
                self.assertRaises(CollectionError),
            ):
                update(endpoints(endpoint()), NEXT)

    def test_catalog_job_is_isolated_from_public_snapshots_and_credentials(self):
        path = Path(__file__).parents[1] / ".github" / "workflows" / "refresh.yml"
        public, job = path.read_text(encoding="utf-8").split("\n  private-catalogs:\n")
        self.assertIn("vars.WSW_PRIVATE_CATALOG_RUNNER == ''", public)
        self.assertIn("github.event.repository.visibility == 'private'", job)
        self.assertIn("vars.WSW_PRIVATE_CATALOG_RUNNER != ''", job)
        self.assertIn("github.event_name != 'pull_request'", job)
        self.assertIn("github.ref == 'refs/heads/Dev'", job)
        self.assertIn('test "$GITHUB_REF" = refs/heads/Dev', job)
        self.assertIn("coverage.update(", job)
        self.assertIn("recheck_after=60", job)
        self.assertIn('("added", "corrected", "removed")', job)
        self.assertIn('state / "catalogs"', job)
        for text in ("secrets.", "upload-artifact", "git push"):
            self.assertNotIn(text, job)


if __name__ == "__main__":
    unittest.main()
