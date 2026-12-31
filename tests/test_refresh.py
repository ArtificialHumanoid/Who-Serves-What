"""Replay saved responses to stage, check, accept, and publish refreshes offline."""

import io
import json
import os
import pkgutil
import re
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import partial
from importlib import import_module
from pathlib import Path
from types import MappingProxyType
from unittest.mock import patch
from urllib.error import URLError

import test_artificial_analysis as aa
import test_coreweave as cw
import test_fireworks as fw
import test_published_tables as tables

import who_serves_what
from who_serves_what import (
    CollectionError,
    _smi,
    _sources,
    access,
    artificial_analysis,
    coreweave,
    coverage,
    fireworks,
    providers,
    published_tables,
    rankings,
    rates,
    refresh,
    terms,
)

DAY = [f"2026-12-2{n}T06:00:00+00:00" for n in range(6)]
HOSTS = {
    cw.GUIDE: cw.GUIDE_TEXT,
    fw.GUIDE: fw.GUIDE_TEXT,
    fw.MATRIX: fw.MATRIX_TEXT,
    fw.IMPORT: fw.IMPORT_TEXT,
    fw.DEPLOYMENT: fw.DEPLOYMENT_TEXT,
    fw.TRAINING: fw.TRAINING_TEXT,
}
KEY = {"artificial_analysis": {"api_key": "test-key"}}
MODELS = "artificial_analysis_models"
RAISED = "| `Lab/Base-v2.1` | 16 |"
NEW = "| New/Model | 48 |"
HEADER = "| Model ID (for API usage) | Maximum LoRA Rank |\n| - | - |\n"
# The second row in a section of its own, where the collector does not look.
MOVED = cw.GUIDE_TEXT.replace(cw.SECOND, f"\n## Preview models\n\n{HEADER}{cw.SECOND}")


def pages(changed=None, later=()):
    """Serve two readings per guide, with explicit overrides on the second pass."""
    first = {**HOSTS, **(changed or {})}
    docs = [*first.items(), *(first | dict(later)).items()]
    return [{"url": url + ".md", "text": text} for url, text in docs]


def scores(*boards):
    return [{"url": aa.API, "text": json.dumps(board)} for board in boards] * 2


def line(text, row):
    return text.splitlines().index(row) + 1


def keys(rows):
    return [row["key"][-1] for row in rows]


def route(offer):
    return offer["deployment"], offer["base_id"]


def resealed(snapshot, **parts):
    """Replace entries of a snapshot's data or health and seal it again."""
    changed = {name: {**snapshot[name], **entries} for name, entries in parts.items()}
    changed = {**snapshot, **changed}
    changed["revision"] = refresh._revision(changed["data"])
    return refresh._sealed(changed)


def statuses(result):
    return {
        name: outcome["status"] for name, outcome in result["report"]["sources"].items()
    }


def told(report):
    """List what a summary says about one run, before its table of every source."""
    text, _, table = refresh.summary(report).partition("\n\n### Sources\n\n")
    assert table, "The summary has to end with the table of sources"
    return text.splitlines()


class HostRefreshTests(unittest.TestCase):
    def run_hosts(self, accepted=None, day=0, saved=None, **options):
        saved = pages() if saved is None else saved
        return refresh.run(accepted, replay=saved, now=DAY[day], **options)

    def first(self):
        return self.run_hosts()["snapshot"]

    def test_the_first_run_accepts_each_offer_with_its_evidence(self):
        result = self.run_hosts()
        snapshot, report = result["snapshot"], result["report"]
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(
            statuses(result), {"coreweave": "updated", "fireworks": "updated"}
        )
        self.assertTrue(report["changed"])
        self.assertIsNone(report["previous_revision"])
        self.assertEqual(report["revision"], snapshot["revision"])
        self.assertRegex(snapshot["revision"], r"\A[0-9a-f]{64}\Z")
        self.assertRegex(snapshot["checksum"], r"\A[0-9a-f]{64}\Z")
        self.assertEqual(
            sorted(snapshot), ["checksum", "data", "format", "health", "revision"]
        )
        self.assertEqual((report["alerts"], report["review"]), ([], []))

        first, second = snapshot["data"]["coreweave"]["records"]
        self.assertEqual(
            first["key"], ["offering", "CoreWeave", "serverless", "Lab/Base-v2.1"]
        )
        self.assertEqual(first["value"]["max_rank"], 12)
        self.assertEqual(
            first["evidence"],
            [
                {
                    "url": cw.GUIDE + ".md",
                    "retrieved_at": first["evidence"][0]["retrieved_at"],
                    "sha256": _sources.digest(cw.GUIDE_TEXT),
                    "location": {"line": line(cw.GUIDE_TEXT, cw.FIRST)},
                    "quote": cw.FIRST,
                    "rule": {
                        "url": cw.GUIDE + ".md",
                        "retrieved_at": first["evidence"][0]["retrieved_at"],
                        "sha256": _sources.digest(cw.GUIDE_TEXT),
                        "bytes": len(cw.GUIDE_TEXT.encode()),
                        "location": {
                            "sections": [
                                "## LoRA requirements",
                                "### Pin an artifact version",
                            ]
                        },
                    },
                }
            ],
        )
        retrieved = datetime.fromisoformat(first["evidence"][0]["retrieved_at"])
        self.assertEqual(retrieved.tzinfo, timezone.utc)
        self.assertEqual(first["basis"], "documented")
        # Fireworks names no base for imported adapters on dedicated GPUs. The
        # collector takes the bases that Fireworks trains.
        self.assertEqual(
            {
                (r["key"][2], r["basis"])
                for r in snapshot["data"]["fireworks"]["records"]
            },
            {("serverless", "documented"), ("dedicated", "inferred")},
        )
        self.assertEqual(first["verified_fields"], ["base_id", "max_rank"])
        self.assertEqual((first["observed_at"], first["history"]), (DAY[0], []))
        self.assertEqual(second["evidence"][0]["quote"], cw.SECOND)
        self.assertEqual(
            result["bodies"][_sources.digest(cw.GUIDE_TEXT)], cw.GUIDE_TEXT
        )

        # A change is read twice, so the log lists the guide twice.
        receipts = report["sources"]["coreweave"]["captures"]
        self.assertEqual([r["url"] for r in receipts], [cw.GUIDE + ".md"] * 2)
        self.assertEqual(receipts[0]["bytes"], len(cw.GUIDE_TEXT.encode()))
        # A receipt names a page by its hash. The page itself stays in `bodies`.
        self.assertEqual(
            sorted(receipts[0]), ["bytes", "retrieved_at", "sha256", "url"]
        )
        state = snapshot["health"]["coreweave"]
        self.assertEqual(
            (state["status"], state["confirmed_at"], state["failures"], state["stale"]),
            ("current", DAY[0], 0, False),
        )
        self.assertEqual(state["captures"], receipts[:1])
        self.assertEqual((state["approved"], report["approved"]), ([], []))

        beta = snapshot["data"]["fireworks"]["records"][-1]
        self.assertEqual(beta["key"][2:], ["serverless", fw.BASE + "beta"])
        self.assertEqual(
            beta["verified_fields"], ["base_id", "base_name", "max_loaded_adapters"]
        )
        self.assertEqual(
            beta["evidence"][0]["quote"],
            "| Beta | `accounts/fireworks/models/beta` | 128 | 2 |",
        )
        self.assertEqual(beta["evidence"][0]["url"], fw.GUIDE + ".md")
        delta = snapshot["data"]["fireworks"]["records"][1]
        self.assertEqual(delta["key"][2:], ["dedicated", fw.BASE + "delta"])
        self.assertEqual(delta["evidence"][0]["url"], fw.TRAINING + ".md")
        self.assertEqual(delta["verified_fields"], ["base_id", "base_name"])

    def test_a_rank_change_links_both_rules_even_when_the_base_row_is_unchanged(self):
        accepted = self.first()
        page = fw.IMPORT_TEXT.replace("8 and 48", "8 and 40")
        changed = self.run_hosts(accepted, 1, pages({fw.IMPORT: page}))
        outcome = changed["report"]["sources"]["fireworks"]
        self.assertEqual(len(outcome["corrected"]), 2)
        for change in outcome["corrected"]:
            self.assertEqual(change["changed"], {"max_rank": [48, 40]})
            prior = change["previous"]["evidence"][0]
            after = change["current"]["evidence"][0]
            self.assertEqual(prior["quote"], after["quote"])
            for evidence, text in ((prior, fw.IMPORT_TEXT), (after, page)):
                rule = evidence["rule"]
                self.assertEqual(rule["url"], fw.IMPORT + ".md")
                self.assertEqual(rule["sha256"], _sources.digest(text))
                self.assertTrue(rule["retrieved_at"])
                cited = text.splitlines()[rule["location"]["line"] - 1]
                self.assertIn("an integer between", cited)
        old = accepted["data"]["fireworks"]["records"][1]
        new = changed["snapshot"]["data"]["fireworks"]["records"][1]
        self.assertEqual(new["history"][0]["evidence"], old["evidence"])

    def test_a_dedicated_loading_default_must_be_confirmed_and_cited(self):
        accepted = self.first()
        revised = {fw.IMPORT: fw.IMPORT_WITH_LIMITS}
        result = self.run_hosts(accepted, 1, pages(revised))
        self.assertEqual(statuses(result)["fireworks"], "updated")
        changes = result["report"]["sources"]["fireworks"]["corrected"]
        self.assertEqual(len(changes), 2)
        for change in changes:
            self.assertEqual(
                change["changed"],
                {
                    "max_rank": [48, 96],
                    "default_max_rank": [None, 32],
                },
            )
            rule = change["current"]["evidence"][0]["rule"]
            self.assertEqual(rule["sha256"], _sources.digest(fw.IMPORT_WITH_LIMITS))
            cited = fw.IMPORT_WITH_LIMITS.splitlines()[rule["location"]["line"] - 1]
            self.assertIn("rank 32 by default", cited)
        different = {fw.IMPORT: fw.IMPORT_WITH_LIMITS.replace("rank 32", "rank 48")}
        failed = self.run_hosts(accepted, 1, pages(revised, different))
        self.assertEqual(statuses(failed)["fireworks"], "failed")
        self.assertEqual(failed["snapshot"]["data"], accepted["data"])

    def test_wrapped_rank_citations_cover_the_entire_rule(self):
        wrapped = fw.IMPORT_WITH_LIMITS.replace("inclusive. ", "inclusive.\n  ")
        guide = fw.GUIDE_TEXT.replace("The rank", "\n> The rank")
        changed = {fw.IMPORT: wrapped, fw.GUIDE: guide}
        for ending in ("\n", "\r\n", "\r"):
            with self.subTest(ending=ending):
                saved = pages({u: t.replace("\n", ending) for u, t in changed.items()})
                result = self.run_hosts(saved=saved, sources="fireworks")
                self.assertEqual(statuses(result), {"fireworks": "updated"})
                for record in result["snapshot"]["data"]["fireworks"]["records"]:
                    rule = record["evidence"][0]["rule"]
                    text = result["bodies"][rule["sha256"]]
                    if record["value"]["deployment"] == "dedicated":
                        prefix = "* `r`"
                        self.assertEqual(record["value"]["default_max_rank"], 32)
                    else:
                        prefix = "> If you trained"
                    start = next(
                        i
                        for i, s in enumerate(text.split(ending), 1)
                        if s.startswith(prefix)
                    )
                    self.assertEqual(
                        rule["location"], {"line": start, "end_line": start + 1}
                    )
                    self.assertIn("rank", text.split(ending)[start])
        bad = wrapped.replace("Multi-LoRA", "Only on Beta. Multi-LoRA")
        failed = self.run_hosts(
            result["snapshot"], 1, pages({fw.IMPORT: bad}), sources="fireworks"
        )
        self.assertEqual(statuses(failed)["fireworks"], "failed")
        self.assertEqual(failed["snapshot"]["data"], result["snapshot"]["data"])

    def test_offer_checks_use_the_captured_rules_and_the_correct_columns(self):
        def altered(source, deployment, base, values, report, captures):
            records, *rest = source.records(report, captures)
            record = next(
                r
                for r in records
                if r["value"]["deployment"] == deployment
                and r["value"].get("base_name") == base
            )
            record["value"].update(values)
            return records, *rest

        before = self.first()
        for name, deployment, base, values in (
            ("coreweave", "serverless", "Base-v2.1", {"upload_requirements": {}}),
            ("fireworks", "dedicated", "Delta", {"min_rank": 4}),
            ("fireworks", "dedicated", "Delta", {"default_max_rank": 32}),
            ("fireworks", "serverless", "Beta", {"max_rank": 128}),
            ("fireworks", "serverless", "Alpha", {"max_rank": 64}),
            ("fireworks", "serverless", "Alpha", {"max_loaded_adapters": 32}),
        ):
            source = refresh._SOURCES[name]
            records = partial(altered, source, deployment, base, values)
            with (
                self.subTest(source=name, base=base, values=values),
                patch.dict(refresh._SOURCES, {name: source._replace(records=records)}),
            ):
                checked = self.run_hosts(before, 1)
                self.assertEqual(statuses(checked)[name], "failed")
                self.assertEqual(checked["snapshot"]["data"], before["data"])

    def test_an_example_cannot_supply_the_import_rank_rule(self):
        before = self.first()
        sample = fw.IMPORT_TEXT.replace("* `r` -", "```md\n* `r` -") + "\n```"
        after = self.run_hosts(before, 1, pages({fw.IMPORT: sample}))
        self.assertEqual(statuses(after)["fireworks"], "failed")
        self.assertEqual(after["snapshot"]["data"], before["data"])

    def test_a_snapshot_rebuilds_the_collector_reports(self):
        snapshot = self.first()
        rebuilt = refresh.reports(snapshot)
        with _sources.capturing(_sources.saved_responses(pages())):
            direct = {
                "CoreWeave": coreweave.collect(),
                "Fireworks": fireworks.collect(),
            }
        self.assertEqual(set(rebuilt), set(direct))
        for host, report in direct.items():
            self.assertEqual(
                sorted(rebuilt[host]["offerings"], key=route),
                sorted(report["offerings"], key=route),
            )
            self.assertEqual(rebuilt[host]["review"], report["review"])
            self.assertEqual(rebuilt[host]["sources"], report["sources"])
            self.assertEqual(rebuilt[host]["checked_at"], DAY[0])
        rebuilt["CoreWeave"]["offerings"].clear()
        self.assertEqual(len(refresh.reports(snapshot)["CoreWeave"]["offerings"]), 2)

        # The rebuilt reports serve the existing comparisons without a request.
        evaluation = rankings.Evaluation(
            task="terminal",
            benchmark="Example",
            version="1",
            credit="Every test must pass.",
            settings="Synthetic",
            source_date="2026-12-01",
            source_url="https://example.org/scores",
            results=(rankings.Result("Lab/Base-v2.1", 70),),
        )
        board = rankings.leaderboard(
            "terminal",
            evaluations=[evaluation],
            reports=refresh.reports(snapshot).values(),
            hosts="CoreWeave",
        )
        self.assertEqual(
            board["ranked"][0]["hosts"],
            [
                {
                    "host": "CoreWeave",
                    "base_id": "Lab/Base-v2.1",
                    "deployment": "serverless",
                }
            ],
        )
        result = providers.compare(
            "Lab/Base-v2.1",
            reports=refresh.reports(snapshot),
            deployment="serverless",
            adapter_version="Lab/Adapter@v1",
            rank=24,
            targets=("Attention",),
            workload=providers.Workload(10, 10, settings="Synthetic"),
        )
        self.assertEqual(
            [
                (offer["host"], offer["reason"])
                for offer in result["excluded"]
                if offer["base_id"] == "Lab/Base-v2.1"
            ],
            [("CoreWeave", "rank_out_of_range")],
        )
        self.assertEqual(result["report_metadata"]["CoreWeave"]["checked_at"], DAY[0])

    def test_an_offer_the_guides_leave_unsettled_is_kept_for_review(self):
        alpha = fw.BASE + "alpha"
        matrix = fw.MATRIX_TEXT.replace("Alpha", "Alpha Pro")
        result = self.run_hosts(saved=pages({fw.MATRIX: matrix}))
        source = result["snapshot"]["data"]["fireworks"]
        (unsettled,) = [r for r in source["records"] if r["kind"] == "review"]
        self.assertEqual(
            unsettled["key"],
            ["review", "Fireworks", "serverless", alpha, "targets_unconfirmed"],
        )
        self.assertEqual(
            unsettled["value"],
            {
                "base_id": alpha,
                "deployment": "serverless",
                "reason": "targets_unconfirmed",
            },
        )
        self.assertEqual(
            sorted(entry["url"] for entry in unsettled["evidence"]),
            sorted([fw.GUIDE + ".md", fw.TRAINING + ".md"]),
        )
        rebuilt = refresh.reports(result["snapshot"])["Fireworks"]
        self.assertEqual(rebuilt["review"], [unsettled["value"]])
        self.assertEqual(
            sorted(map(route, rebuilt["offerings"])),
            [
                ("dedicated", alpha),
                ("dedicated", fw.BASE + "delta"),
                ("serverless", fw.BASE + "beta"),
            ],
        )

        # Once the guides settle it, the offer replaces the review item.
        settled = self.run_hosts(result["snapshot"], 1)
        outcome = settled["report"]["sources"]["fireworks"]
        self.assertEqual(outcome["status"], "updated")
        self.assertEqual([r["key"][0] for r in outcome["added"]], ["offering"])
        self.assertEqual([r["key"][0] for r in outcome["removed"]], ["review"])
        self.assertEqual(
            refresh.reports(settled["snapshot"])["Fireworks"]["review"], []
        )

    def test_transposing_the_fireworks_table_preserves_offers_and_clears_failure(self):
        # Saved responses list the targets down the rows and use the longer names.
        old = """
### What loads on SMI
| LoRA target | Alpha | Beta |
| - | - | - |
| Attention | ✅ | ✅ |
| Attention indexer | Ignored | — |
| Routed experts, shared-outer layout | ❌ | ✅ |
| Routed experts, per-expert layout | ❌ | ❌ |
"""
        before = self.run_hosts(saved=pages({fw.MATRIX: old}))["snapshot"]
        self.assertEqual(before["health"]["fireworks"]["status"], "current")
        broken = fw.MATRIX_TEXT.replace("Base model", "Deployment")
        failed = self.run_hosts(before, 1, pages({fw.MATRIX: broken}))
        self.assertEqual(statuses(failed)["fireworks"], "failed")
        self.assertEqual(failed["snapshot"]["data"], before["data"])

        recovered = self.run_hosts(failed["snapshot"], 2)
        self.assertEqual(statuses(recovered)["fireworks"], "current")
        self.assertEqual(recovered["snapshot"]["data"], before["data"])
        self.assertEqual(recovered["report"]["alerts"], [])
        self.assertEqual(recovered["snapshot"]["health"]["fireworks"]["failures"], 0)

    def test_an_unchanged_rerun_or_reordered_table_keeps_scores_and_dates(self):
        accepted = self.first()
        before = deepcopy(accepted)
        swapped = cw.GUIDE_TEXT.replace(
            cw.FIRST + "\n" + cw.SECOND, cw.SECOND + "\n" + cw.FIRST
        )
        alpha, delta = (
            row
            for row in fw.TRAINING_TEXT.splitlines()
            if row.startswith(("| Alpha |", "| Delta |"))
        )
        reordered = fw.TRAINING_TEXT.replace(alpha + "\n" + delta, delta + "\n" + alpha)
        self.assertNotEqual(swapped, cw.GUIDE_TEXT)
        self.assertNotEqual(reordered, fw.TRAINING_TEXT)
        for changed in ({}, {cw.GUIDE: swapped, fw.TRAINING: reordered}):
            with self.subTest(reordered=bool(changed)):
                result = self.run_hosts(accepted, 1, pages(changed))
                snapshot, report = result["snapshot"], result["report"]
                self.assertEqual(
                    statuses(result), {"coreweave": "current", "fireworks": "current"}
                )
                self.assertFalse(report["changed"])
                self.assertEqual(report["revision"], accepted["revision"])
                # The state of each source moved on, so the copy differs.
                self.assertNotEqual(snapshot["checksum"], accepted["checksum"])
                self.assertEqual(snapshot["data"], accepted["data"])
                counts = [
                    (*(len(o[kind]) for kind in refresh._CHANGES), o["unchanged"])
                    for o in report["sources"].values()
                ]
                self.assertEqual(counts, [(0, 0, 0, 0, 2), (0, 0, 0, 0, 4)])
                found = [
                    tuple(record["key"])
                    for source in snapshot["data"].values()
                    for record in source["records"]
                ]
                self.assertEqual(len(found), len(set(found)))
                state = snapshot["health"]["coreweave"]
                self.assertEqual(
                    (state["checked_at"], state["confirmed_at"]), (DAY[1], DAY[1])
                )
                # One read suffices when nothing changed.
                self.assertEqual(len(report["sources"]["coreweave"]["captures"]), 1)
                self.assertIn("(unchanged)", refresh.summary(report))
        self.assertEqual(accepted, before)

    def test_another_basis_for_an_unchanged_offer_is_stored(self):
        accepted = self.first()
        source = refresh._SOURCES["fireworks"]
        documented = partial(source.records, inferred=())
        with patch.dict(
            refresh._SOURCES, fireworks=source._replace(records=documented)
        ):
            result = self.run_hosts(accepted, day=1)
            again = self.run_hosts(result["snapshot"], day=2)
        self.assertEqual(
            statuses(result), {"coreweave": "current", "fireworks": "updated"}
        )
        old, new = (
            snapshot["data"]["fireworks"]["records"]
            for snapshot in (accepted, result["snapshot"])
        )
        self.assertNotEqual(old, new)
        self.assertEqual(new, [{**record, "basis": "documented"} for record in old])
        self.assertFalse(again["report"]["changed"])
        # The new words needed a second read of every page.
        twice, once = (
            len(run["report"]["sources"]["fireworks"]["captures"])
            for run in (result, again)
        )
        self.assertEqual(twice, 2 * once)

    def test_a_corrected_limit_links_the_evidence_for_both_revisions(self):
        accepted = self.first()
        corrected = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        result = self.run_hosts(accepted, 1, pages({cw.GUIDE: corrected}))
        snapshot, report = result["snapshot"], result["report"]
        outcome = report["sources"]["coreweave"]
        self.assertEqual(
            statuses(result), {"coreweave": "updated", "fireworks": "current"}
        )
        (change,) = outcome["corrected"]
        self.assertEqual(change["changed"], {"max_rank": [12, 16]})
        old, new = change["previous"]["evidence"][0], change["current"]["evidence"][0]
        self.assertEqual(old["sha256"], _sources.digest(cw.GUIDE_TEXT))
        self.assertEqual(new["sha256"], _sources.digest(corrected))
        self.assertEqual((old["quote"], new["quote"]), (cw.FIRST, RAISED))
        self.assertEqual(change["previous"]["observed_at"], DAY[0])
        self.assertEqual(
            (outcome["added"], outcome["removed"], outcome["unchanged"]), ([], [], 1)
        )

        was = accepted["data"]["coreweave"]["records"]
        first, second = snapshot["data"]["coreweave"]["records"]
        self.assertEqual(
            (first["value"]["max_rank"], first["observed_at"]), (16, DAY[1])
        )
        self.assertEqual(first["evidence"], [new])
        self.assertEqual(
            first["history"],
            [
                {
                    "value": was[0]["value"],
                    "evidence": [old],
                    "observed_at": DAY[0],
                    "replaced_at": DAY[1],
                }
            ],
        )
        self.assertEqual(second, was[1])
        self.assertEqual(snapshot["data"]["coreweave"]["accepted_at"], DAY[1])
        self.assertEqual(snapshot["data"]["fireworks"], accepted["data"]["fireworks"])
        self.assertNotEqual(snapshot["revision"], accepted["revision"])
        self.assertEqual(report["previous_revision"], accepted["revision"])
        offers = refresh.reports(snapshot)["CoreWeave"]["offerings"]
        self.assertEqual([offer["max_rank"] for offer in offers], [16, 24])
        self.assertEqual(result["bodies"][new["sha256"]], corrected)
        self.assertEqual(
            told(report),
            [
                f"## Refresh at {DAY[1]}",
                "",
                (
                    f"Revision `{snapshot['revision'][:12]}`, replacing "
                    f"`{accepted['revision'][:12]}`"
                ),
                "",
                "| Source | Status | Added | Corrected | Removed | Unchanged |",
                "| --- | --- | ---: | ---: | ---: | ---: |",
                "| coreweave | updated | 0 | 1 | 0 | 1 |",
                "| fireworks | current | 0 | 0 | 0 | 4 |",
                "",
                "### Changes and failures",
                "",
                (
                    "- coreweave corrected `CoreWeave · serverless · Lab/Base-v2.1`: "
                    "max_rank `12` → `16`"
                ),
            ],
        )

    def test_a_withdrawn_offer_is_dated_and_keeps_its_history_if_it_returns(self):
        accepted = self.first()
        without = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        result = self.run_hosts(accepted, 1, pages({cw.GUIDE: without}))
        snapshot, outcome = result["snapshot"], result["report"]["sources"]["coreweave"]
        self.assertEqual(keys(outcome["removed"]), ["test-org/Next_2B"])
        self.assertEqual(outcome["status"], "updated")
        source = snapshot["data"]["coreweave"]
        self.assertEqual(keys(source["records"]), ["Lab/Base-v2.1"])
        (gone,) = source["withdrawn"]
        self.assertEqual((gone["withdrawn_at"], gone["observed_at"]), (DAY[1], DAY[0]))
        self.assertEqual(gone["evidence"][0]["quote"], cw.SECOND)
        offers = refresh.reports(snapshot)["CoreWeave"]["offerings"]
        self.assertEqual([offer["base_id"] for offer in offers], ["Lab/Base-v2.1"])
        self.assertIn(
            "- coreweave removed `CoreWeave · serverless · test-org/Next_2B`",
            refresh.summary(result["report"]),
        )

        again = self.run_hosts(snapshot, 2)
        source = again["snapshot"]["data"]["coreweave"]
        outcome = again["report"]["sources"]["coreweave"]
        self.assertEqual(keys(outcome["added"]), ["test-org/Next_2B"])
        self.assertEqual(source["withdrawn"], [])
        returned = source["records"][1]
        self.assertEqual(returned["observed_at"], DAY[2])
        self.assertEqual(
            [
                (past["observed_at"], past["withdrawn_at"])
                for past in returned["history"]
            ],
            [(DAY[0], DAY[1])],
        )

    def test_an_offer_whose_page_still_names_its_base_waits(self):
        accepted = self.first()
        moved = pages({cw.GUIDE: MOVED})
        held = self.run_hosts(accepted, 1, moved)
        self.assertEqual(statuses(held)["coreweave"], "held")
        (item,) = held["report"]["review"]
        key = ["offering", "CoreWeave", "serverless", "test-org/Next_2B"]
        self.assertEqual(
            (item["reason"], item["named"]),
            ("still_named", [{"key": key, "lines": [cw.SECOND]}]),
        )
        self.assertEqual(held["snapshot"]["data"], accepted["data"])
        (alert,) = held["report"]["alerts"]
        self.assertEqual(
            (alert["source"], alert["review"]), ("coreweave", [item["id"]])
        )
        approved = self.run_hosts(held["snapshot"], 2, moved, approved=item["id"])
        self.assertEqual(statuses(approved)["coreweave"], "updated")
        source = approved["snapshot"]["data"]["coreweave"]
        self.assertEqual([gone["key"] for gone in source["withdrawn"]], [key])

    def test_any_line_with_its_id_still_names_a_base(self):
        accepted = self.first()
        for text in [
            f"> [accordion] Show preview models\n>\n> {cw.SECOND}",
            "| [`test-org/Next_2B`](https://example.org/next) | 24 |",
            "| [Next 2B](https://example.org/test-org/Next_2B.md) | 24 |",
            "| _test-org/Next_2B_ (preview) | 24 |\n| **test-org/Next_2B** | 24 |",
            "| test-org/Next_2B² | 24 |",
            "test-org/Next_2B | 24",
            "<tr><td>test-org/Next_2B</td><td>24</td></tr>",
            "* `test-org/Next_2B`, up to rank 24",
            "Until November, we serve test-org/Next_2B.",
            '```python\nbase = "test-org/Next_2B"\n```',
            f"1. ```bash\n   serve\n   ```\n\n{cw.SECOND}",
        ]:
            moved = cw.GUIDE_TEXT.replace(cw.SECOND, f"\n## Preview models\n\n{text}")
            with self.subTest(text=text):
                held = self.run_hosts(accepted, 1, pages({cw.GUIDE: moved}))
                (item,) = held["report"]["review"]
                self.assertEqual(item["reason"], "still_named")
                (named,) = item["named"]
                self.assertEqual(
                    named["lines"],
                    [row for row in text.splitlines() if "test-org/Next_2B" in row],
                )
        for text in [
            # A longer ID is another base, and a display name alone is no ID.
            "| test-org/Next_2B-mini | 24 |\n| test-org/Next_2B.1 | 24 |",
            "| test-org/Next_2B_fp8 | 24 |\n| test-org/Next_2B5 | 24 |",
            "| my-test-org/Next_2B | 24 |\n| latest-org/Next_2B | 24 |",
            "Until November, we serve Next 2B.",
        ]:
            gone = cw.GUIDE_TEXT.replace(cw.SECOND, f"\n## Preview models\n\n{text}")
            with self.subTest(text=text):
                result = self.run_hosts(accepted, 1, pages({cw.GUIDE: gone}))
                outcome = result["report"]["sources"]["coreweave"]
                self.assertEqual(
                    (outcome["status"], outcome["review"]), ("updated", [])
                )
                self.assertEqual(keys(outcome["removed"]), ["test-org/Next_2B"])

    def test_the_row_of_another_base_explains_no_absence(self):
        accepted = self.first()
        table = f"{HEADER}{cw.FIRST}\n{cw.SECOND}\n"
        self.assertIn(table, cw.GUIDE_TEXT)
        header = (
            "| Model ID (for API usage) | Maximum LoRA Rank | Notes |\n| - | - | - |"
        )
        elsewhere = f"\n## Preview models\n\n{HEADER}{cw.SECOND}\n"
        for cell in ["Replaces test-org/Next_2B", "`test-org/Next_2B`"]:
            row = f"| `Lab/Base-v2.1` | 12 | {cell} |"
            for rest, lines in [("", [row]), (elsewhere, [row, cw.SECOND])]:
                guide = cw.GUIDE_TEXT.replace(table, f"{header}\n{row}\n{rest}")
                with self.subTest(lines=lines):
                    held = self.run_hosts(accepted, 1, pages({cw.GUIDE: guide}))
                    self.assertEqual(statuses(held)["coreweave"], "held")
                    (item,) = held["report"]["review"]
                    (named,) = item["named"]
                    self.assertEqual(named["lines"], lines)

    def test_an_approval_covers_only_the_lines_that_a_maintainer_saw(self):
        accepted = self.first()
        held = self.run_hosts(accepted, 1, pages({cw.GUIDE: MOVED}))
        (item,) = held["report"]["review"]
        other = MOVED.replace("Next_2B` | 24 |", "Next_2B` | 32 |")
        changing = pages({cw.GUIDE: MOVED}, [(cw.GUIDE, other)])
        result = self.run_hosts(held["snapshot"], 2, changing, approved=item["id"])
        outcome = result["report"]["sources"]["coreweave"]
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("A second read still names", outcome["error"])
        self.assertEqual(result["snapshot"]["data"], accepted["data"])

    def test_a_table_under_a_sub_heading_keeps_the_last_accepted_data(self):
        accepted = self.first()
        # A comment in a sample is no heading, and a flag in code opens no sample.
        sample = "```bash\n# Use the exact model ID\nserve --lora adapter\n```\n"
        flag = "```--lora``` takes one of these models.\n"
        # A known row that moves below the sub-heading, and a new one listed there.
        for row, above in [
            (cw.SECOND, ""),
            (NEW, cw.SECOND + "\n"),
            (NEW, f"{cw.SECOND}\n\n{sample}"),
            (NEW, f"{cw.SECOND}\n\n{flag}"),
        ]:
            split = cw.GUIDE_TEXT.replace(
                cw.SECOND + "\n", f"{above}\n### More models\n\n{HEADER}{row}\n"
            )
            with self.subTest(row=row, above=above):
                result = self.run_hosts(accepted, 1, pages({cw.GUIDE: split}))
                outcome = result["report"]["sources"]["coreweave"]
                self.assertEqual(
                    (outcome["status"], outcome["error"]),
                    ("failed", "Expected one Model ID (for API usage) table"),
                )
                self.assertEqual(result["snapshot"]["data"], accepted["data"])

    def test_a_split_matrix_can_move_without_revising_the_facts(self):
        accepted = self.first()
        matrix = fw.SMI + fw.grid(targets=fw.TARGETS[:2], index=2)
        matrix += "\n" + fw.grid(targets=fw.TARGETS[2:], transpose=True, blank=True)
        guide = fw.GUIDE_TEXT.replace("| Alpha |", "| **Alpha** |").replace(
            "Max LoRA rank", "**Max  LoRA RANK**"
        )
        saved = pages({fw.GUIDE: guide, fw.MATRIX: matrix.replace("Beta", "*Beta*")})
        run = self.run_hosts(accepted, 1, saved)
        self.assertEqual(statuses(run)["fireworks"], "current")
        self.assertEqual(run["snapshot"]["data"], accepted["data"])
        state = run["snapshot"]["health"]["fireworks"]
        self.assertEqual(state["confirmed_at"], DAY[1])
        self.assertEqual(len(state["smi"]["tables"]), 2)
        self.assertEqual(run["report"]["sources"]["fireworks"]["smi"], state["smi"])
        self.assertIn("SMI", refresh.summary(run["report"]))
        self.assertIn("Beta", refresh.summary(run["report"]))

    def test_a_guide_link_can_move_the_section_without_changing_the_offers(self):
        accepted = self.first()
        guide = (
            fw.GUIDE_TEXT + f"\n[What loads on SMI]({fw.MATRIX}.md#adapter-support)\n"
        )
        matrix = fw.MATRIX_TEXT.replace("What loads on SMI", "Adapter support")
        run = self.run_hosts(accepted, 1, pages({fw.GUIDE: guide, fw.MATRIX: matrix}))
        self.assertEqual(statuses(run)["fireworks"], "current")
        self.assertFalse(run["report"]["changed"])
        self.assertIn("Adapter support", refresh.summary(run["report"]))
        reports = refresh.reports(run["snapshot"])
        self.assertEqual(
            reports["Fireworks"]["sources"]["compatibility"],
            fw.MATRIX + "#adapter-support",
        )
        self.assertEqual(run["snapshot"]["data"], accepted["data"])

        # A new section can be confirmed after these offers were first accepted.
        # Both views must point at the source for their common check date.
        self.assertEqual(refresh.reports(run["snapshot"], historical=True), reports)
        for changed, status in (
            (fw.MATRIX_TEXT.replace("Ignored", "?"), "failed"),
            (fw.MATRIX_TEXT.replace("Beta", "Beta 2"), "held"),
        ):
            with self.subTest(status=status):
                saved = pages({fw.MATRIX: changed})
                later = self.run_hosts(run["snapshot"], 2, saved)
                self.assertEqual(statuses(later)["fireworks"], status)
                past = refresh.reports(later["snapshot"], historical=True)["Fireworks"]
                self.assertEqual(past, reports["Fireworks"])
                self.assertEqual(past["checked_at"], DAY[1])

    def test_a_failed_read_does_not_invent_a_section_in_the_summary(self):
        saved = pages({fw.MATRIX: "### SMI examples\n" + fw.grid()})
        failed = self.run_hosts(self.first(), 1, saved)
        self.assertEqual(statuses(failed)["fireworks"], "failed")
        summary = refresh.summary(failed["report"])
        self.assertIn("SMI reader", summary)
        self.assertIn(f"Previously confirmed {DAY[0]}", summary)
        self.assertNotIn("What loads on SMI", summary)

    def test_new_prose_above_the_smi_heading_requires_review_even_on_the_second_read(
        self,
    ):
        title = "LoRA adapters with multi-LoRA and SMI"
        intro = "This section applies to imported adapters."
        original = f"## {title}\n{intro}\n" + fw.SMI + fw.grid()
        wrapped = original.replace("applies to", "applies\n  to")
        changed = wrapped.replace("imported", "locally trained")
        with patch.dict(_smi._PARENTS, {title.lower(): _sources.digest(intro)}):
            accepted = self.run_hosts(saved=pages({fw.MATRIX: original}))["snapshot"]
            again = self.run_hosts(accepted, 1, pages({fw.MATRIX: wrapped}))
            self.assertEqual(statuses(again)["fireworks"], "current")
            saved = pages(
                {fw.MATRIX: wrapped.replace("Ignored", "✅")},
                [(fw.MATRIX, changed.replace("Ignored", "✅"))],
            )
            failed = self.run_hosts(accepted, 1, saved)
            self.assertEqual(statuses(failed)["fireworks"], "failed")
            self.assertEqual(failed["snapshot"]["data"], accepted["data"])
            self.assertIn("introduction", refresh.summary(failed["report"]))

    def test_restricted_or_example_tables_cannot_confirm_an_external_route(self):
        accepted = self.first()
        for heading, link in (
            ("## Only adapters trained on Fireworks\n" + fw.SMI, ""),
            ("### SMI examples\n", f"\n[Examples]({fw.MATRIX}.md#smi-examples)"),
        ):
            with self.subTest(heading=heading):
                matrix = heading + fw.grid().replace("Ignored", "✅")
                saved = pages({fw.GUIDE: fw.GUIDE_TEXT + link, fw.MATRIX: matrix})
                run = self.run_hosts(accepted, 1, saved)
                self.assertEqual(statuses(run)["fireworks"], "failed")
                snapshot = run["snapshot"]
                self.assertEqual(snapshot["data"], accepted["data"])
                self.assertEqual(
                    snapshot["health"]["fireworks"]["confirmed_at"], DAY[0]
                )
                decision = providers.compare(
                    fw.BASE + "alpha",
                    reports=refresh.reports(snapshot),
                    deployment="serverless",
                    adapter_version="Lab/Adapter@v1",
                    rank=8,
                    targets=("Attention indexer",),
                    workload=providers.Workload(10, 10, settings="Synthetic"),
                )
                self.assertEqual(decision["eligible"], [])
                self.assertEqual(
                    [r["reason"] for r in decision["review"]], ["source_failed"]
                )

    def test_a_reviewed_legend_can_wrap_but_cannot_disappear_or_change(self):
        base = fw.SMI + fw.grid()
        legend = "Ignored means that these weights are skipped."
        original = base + "\n" + legend
        with patch.object(_smi, "_LEGEND", _sources.digest(legend)):
            accepted = self.run_hosts(saved=pages({fw.MATRIX: original}))["snapshot"]
            wrapped = original.replace("these weights", "these\n weights")
            run = self.run_hosts(accepted, 1, pages({fw.MATRIX: wrapped}))
            self.assertEqual(statuses(run)["fireworks"], "current")
            for changed in (base, original.replace("skipped", "loaded")):
                failed = self.run_hosts(accepted, 1, pages({fw.MATRIX: changed}))
                self.assertEqual(statuses(failed)["fireworks"], "failed")
                self.assertIn("legend", refresh.summary(failed["report"]))
                self.assertEqual(failed["snapshot"]["data"], accepted["data"])
                self.assertEqual(
                    failed["snapshot"]["health"]["fireworks"]["confirmed_at"], DAY[0]
                )
            first = original.replace("Ignored |", "✅ |")
            saved = pages(
                {fw.MATRIX: first}, [(fw.MATRIX, base.replace("Ignored |", "✅ |"))]
            )
            run = self.run_hosts(accepted, 1, saved)
            self.assertEqual(statuses(run)["fireworks"], "failed")
            self.assertIn("second read", run["report"]["sources"]["fireworks"]["error"])

    def test_a_corrected_cell_needs_agreement_on_the_fact_and_keeps_its_position(self):
        accepted = self.first()
        before = fw.SMI + fw.grid(index=2)
        after = before.replace("Ignored", "✅")
        transposed = fw.SMI + fw.grid(transpose=True, blank=True).replace(
            "Ignored", "✅"
        )
        for second, status in [(before, "failed"), (transposed, "updated")]:
            saved = pages({fw.MATRIX: after}, [(fw.MATRIX, second)])
            run = self.run_hosts(accepted, 1, saved)
            self.assertEqual(statuses(run)["fireworks"], status)
            if status == "failed":
                self.assertEqual(run["snapshot"]["data"], accepted["data"])
        (change,) = run["report"]["sources"]["fireworks"]["corrected"]
        record = change["current"]
        self.assertEqual(record["value"]["targets"]["Attention indexer"], "supported")
        (cell,) = [
            e
            for e in record["evidence"]
            if e["location"].get("target") == "Attention indexer"
        ]
        self.assertEqual(cell["url"], fw.MATRIX + ".md")
        self.assertEqual(cell["sha256"], _sources.digest(after))
        loc = cell["location"]
        self.assertEqual(
            (loc["header_line"], loc["line"], loc["index"], loc["column"]), (2, 4, 2, 1)
        )
        self.assertEqual(loc["header"], after.splitlines()[1])
        self.assertEqual(cell["quote"], after.splitlines()[3])
        self.assertTrue(loc["rule"])

    def test_a_neighboring_equal_mark_or_missing_citation_does_not_verify_a_target(
        self,
    ):
        source = refresh._SOURCES["fireworks"]

        def changed(report, captures):
            found, *rest = source.records(report, captures)
            beta = next(
                r for r in found if r["key"][2:] == ["serverless", fw.BASE + "beta"]
            )
            evidence = beta["evidence"]
            cell = next(
                e for e in evidence if e["location"].get("target") == "Attention"
            )
            if change == "omit":
                evidence.pop()
            elif change == "omit pair":
                place = evidence.pop()["location"]
                del beta["value"]["targets"][place["target"]]
            elif change == "wrong guide table":
                evidence.pop(0)
            elif change == "omit model":
                found.remove(beta)
            elif change == "extra review":
                item = {
                    "base_id": fw.BASE + "other",
                    "deployment": "serverless",
                    "reason": "targets_unconfirmed",
                }
                found.append(
                    {
                        "key": [
                            "review",
                            "Fireworks",
                            "serverless",
                            item["base_id"],
                            item["reason"],
                        ],
                        "kind": "review",
                        "value": item,
                        "evidence": [],
                        "verified_fields": [],
                    }
                )
            elif change == "status":
                beta["value"]["targets"]["Attention"] = "blocked"
            elif change == "url":
                cell["url"] = fw.GUIDE + ".md"
            else:
                # Beta supports both Attention and shared-outer experts.
                cell["location"].update(change)
            return found, *rest

        for change in (
            "omit",
            "omit pair",
            "wrong guide table",
            "omit model",
            "extra review",
            "status",
            "url",
            {"column": 3},
            {"column": -1},
            {"header_line": 3},
            {"index": 4},
            {"rule": "different"},
        ):
            with (
                self.subTest(change=change),
                patch.dict(
                    refresh._SOURCES, fireworks=source._replace(records=changed)
                ),
            ):
                # Another table can quote the same row word for word.
                guide = fw.GUIDE_TEXT + f"| Beta | `{fw.BASE}beta` | 128 | 2 |\n"
                run = self.run_hosts(saved=pages({fw.GUIDE: guide}))
                self.assertEqual(statuses(run)["fireworks"], "failed")
                self.assertNotIn("fireworks", run["snapshot"]["data"])

    def test_the_approval_names_the_missing_pairs_and_the_accepted_reading(self):
        accepted = self.first()
        shorter = fw.SMI + fw.grid(targets=fw.TARGETS[1:])
        changed = pages({fw.MATRIX: shorter})
        held = self.run_hosts(accepted, 1, changed)
        self.assertEqual(statuses(held)["fireworks"], "held")
        self.assertEqual(held["snapshot"]["data"], accepted["data"])
        (item,) = held["report"]["review"]
        self.assertEqual(item["reason"], "lost_target_coverage")
        self.assertEqual(
            item["pairs"], [[fw.BASE + m, "Attention"] for m in ("alpha", "beta")]
        )
        self.assertIn("Attention", refresh.summary(held["report"]))
        mark = item["id"]
        approved = self.run_hosts(held["snapshot"], 2, changed, approved=mark)
        self.assertEqual(statuses(approved)["fireworks"], "updated")
        restored = self.run_hosts(approved["snapshot"], 3)["snapshot"]
        other = pages({fw.MATRIX: fw.SMI + fw.grid(targets=fw.TARGETS[:-1])})
        # Two independent readings can have the same date and lose the same
        # pairs, even though one base had different support for those targets.
        different = fw.MATRIX_TEXT.replace("Beta | ✅", "Beta | ❌")
        same_time = self.run_hosts(saved=pages({fw.MATRIX: different}))["snapshot"]
        for snapshot, saved in (
            (restored, changed),
            (accepted, other),
            (same_time, changed),
        ):
            repeated = self.run_hosts(snapshot, 4, saved, approved=mark)
            self.assertEqual(statuses(repeated)["fireworks"], "held")
            self.assertEqual(repeated["report"]["unmatched"], [mark])
        for second in (
            shorter.replace("❌", "?"),
            shorter + "\n✅ only on dedicated GPUs.",
            fw.MATRIX_TEXT,
        ):
            saved = pages({fw.MATRIX: shorter}, [(fw.MATRIX, second)])
            failed = self.run_hosts(accepted, 2, saved, approved=mark)
            self.assertEqual(statuses(failed)["fireworks"], "failed")
            self.assertEqual(failed["snapshot"]["data"], accepted["data"])

    def test_review_keeps_known_blocked_targets_in_the_next_coverage_check(self):
        blocked = fw.MATRIX_TEXT.replace("✅", "❌")
        first = self.run_hosts(saved=pages({fw.MATRIX: blocked}))["snapshot"]
        self.assertEqual(len(refresh.reports(first)["Fireworks"]["review"]), 2)
        shorter = fw.SMI + fw.grid(targets=fw.TARGETS[:-1]).replace("✅", "❌")
        run = self.run_hosts(first, 1, pages({fw.MATRIX: shorter}))
        self.assertEqual(statuses(run)["fireworks"], "held")
        (item,) = run["report"]["review"]
        self.assertEqual(item["reason"], "lost_target_coverage")
        self.assertEqual(len(item["pairs"]), 2)
        self.assertEqual(run["snapshot"]["data"], first["data"])

    def test_an_unconfirmed_host_needs_review_except_in_a_historical_comparison(self):
        accepted = self.first()
        historical = refresh.reports(accepted)["Fireworks"]
        for reason, run in (
            (
                "source_held",
                self.run_hosts(
                    accepted, 1, pages({fw.MATRIX: fw.SMI + fw.grid(models=["Alpha"])})
                ),
            ),
            (
                "source_failed",
                self.run_hosts(
                    accepted,
                    1,
                    pages({fw.MATRIX: fw.MATRIX_TEXT.replace("Ignored", "?")}),
                ),
            ),
            ("source_stale", self.run_hosts(accepted, 3, sources="coreweave")),
        ):
            snapshot = run["snapshot"]
            current = refresh.reports(snapshot)
            self.assertEqual(current["Fireworks"]["offerings"], [])
            self.assertEqual(current["Fireworks"]["checked_at"], DAY[0])
            self.assertEqual(
                refresh.reports(snapshot, historical=True)["Fireworks"], historical
            )
            self.assertEqual(len(current["CoreWeave"]["offerings"]), 2)
            decision = providers.compare(
                fw.BASE + "alpha",
                reports=current,
                deployment="serverless",
                adapter_version="Lab/Adapter@v1",
                rank=8,
                targets=("Attention",),
                workload=providers.Workload(10, 10, settings="Synthetic"),
            )
            self.assertEqual(decision["eligible"], [])
            self.assertEqual([r["reason"] for r in decision["review"]], [reason])

    def test_an_offer_that_becomes_unsettled_is_no_longer_offered(self):
        accepted = self.first()
        beta = fw.BASE + "beta"
        row = f"| Beta | `{beta}` | 128 | 2 |"
        for changed in [
            {fw.MATRIX: fw.MATRIX_TEXT.replace("| Beta |", "| [Beta](/beta) |")},
            {fw.GUIDE: fw.GUIDE_TEXT.replace(row, row.replace("Beta", "Beta 2"))},
            {
                fw.MATRIX: fw.MATRIX_TEXT.replace(
                    "| Beta | ✅ | — | ✅ |", "| Beta | ❌ | — | ❌ |"
                )
            },
        ]:
            with self.subTest(changed=changed):
                result = self.run_hosts(accepted, 1, pages(changed))
                # Only an explicit loss of support explains the removal.
                if "❌ | — | ❌" not in changed.get(fw.MATRIX, ""):
                    self.assertEqual(statuses(result)["fireworks"], "held")
                    (item,) = result["report"]["review"]
                    self.assertEqual(item["reason"], "lost_target_coverage")
                    self.assertEqual([m for m, _ in item["pairs"]], [beta] * 4)
                    result = self.run_hosts(
                        accepted, 1, pages(changed), approved=item["id"]
                    )
                self.assertEqual(statuses(result)["fireworks"], "updated")
                (gone,) = result["snapshot"]["data"]["fireworks"]["withdrawn"]
                self.assertEqual(
                    (gone["key"][2:], gone["withdrawn_at"]),
                    (["serverless", beta], DAY[1]),
                )
                rebuilt = refresh.reports(result["snapshot"])["Fireworks"]
                self.assertNotIn(("serverless", beta), map(route, rebuilt["offerings"]))
                (unconfirmed,) = rebuilt["review"]
                self.assertEqual(route(unconfirmed), ("serverless", beta))
                self.assertEqual(unconfirmed["reason"], "targets_unconfirmed")

    def test_a_base_with_another_id_is_one_removal_and_one_addition(self):
        renamed = cw.GUIDE_TEXT.replace("test-org/Next_2B", "test-org/Next-2B")
        result = self.run_hosts(self.first(), 1, pages({cw.GUIDE: renamed}))
        outcome = result["report"]["sources"]["coreweave"]
        self.assertEqual((outcome["status"], outcome["review"]), ("updated", []))
        self.assertEqual(keys(outcome["added"]), ["test-org/Next-2B"])
        self.assertEqual(keys(outcome["removed"]), ["test-org/Next_2B"])

    def test_a_row_that_the_collector_read_and_rejected_is_withdrawn(self):
        accepted = self.first()
        delta = f"| Delta | `{fw.BASE}delta` | Yes | LoRA | LoRA |"
        # The guide to serverless adapters goes on offering this one.
        alpha = f"| Alpha | `{fw.BASE}alpha` | — | LoRA, full-parameter | — |"
        # Another table of the page may go on naming the base.
        prices = (
            "## Next steps\n| Model | Price |\n| - | - |\n"
            f"| `{fw.BASE}alpha` | $1 |\n| `{fw.BASE}delta` | $2 |\n"
        )
        training = fw.TRAINING_TEXT.replace("## Next steps\n", prices)
        for base, row, old, new, end in [
            ("delta", delta, "| Yes | LoRA |", "| Yes | — |", ""),
            ("delta", delta, "| Yes | LoRA |", "| Yes | full-parameter |", ""),
            ("delta", delta, "| Yes | LoRA |", "| Yes | — |", " "),
            ("alpha", alpha, "LoRA, full-parameter", "full-parameter", ""),
        ]:
            # The table still names this base, for training without an adapter.
            changed = {fw.TRAINING: training.replace(row, row.replace(old, new) + end)}
            with self.subTest(base=base, new=new, end=end):
                result = self.run_hosts(accepted, 1, pages(changed))
                self.assertEqual(statuses(result)["fireworks"], "updated")
                source = result["snapshot"]["data"]["fireworks"]
                self.assertEqual(
                    [gone["key"][2:] for gone in source["withdrawn"]],
                    [["dedicated", fw.BASE + base]],
                )

    def test_a_row_is_looked_for_on_the_pages_of_its_deployment_type(self):
        accepted = self.first()
        row = f"| Beta | `{fw.BASE}beta` | 128 | 2 |\n"
        # The page about training names the base in a table of its own, which
        # says nothing about serverless adapters.
        without = {
            fw.GUIDE: fw.GUIDE_TEXT.replace(row, ""),
            fw.TRAINING: fw.TRAINING_TEXT + "\n" + row,
        }
        result = self.run_hosts(accepted, 1, pages(without))
        self.assertEqual(statuses(result)["fireworks"], "updated")
        self.assertEqual(
            [
                gone["key"][2:]
                for gone in result["snapshot"]["data"]["fireworks"]["withdrawn"]
            ],
            [["serverless", fw.BASE + "beta"]],
        )

    def test_losing_most_of_a_source_at_once_waits_for_review(self):
        grown = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        accepted = self.run_hosts(saved=pages({cw.GUIDE: grown}))["snapshot"]
        cut = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        held = self.run_hosts(accepted, 1, pages({cw.GUIDE: cut}))
        outcome = held["report"]["sources"]["coreweave"]
        self.assertEqual(outcome["status"], "held")
        (item,) = outcome["review"]
        self.assertEqual((item["reason"], item["of"]), ("mass_withdrawal", 3))
        self.assertEqual(
            [key[-1] for key in item["removed"]], ["New/Model", "test-org/Next_2B"]
        )
        self.assertEqual(held["snapshot"]["data"], accepted["data"])
        # Nothing was accepted, so the summary states what an approval would do.
        text = told(held["report"])
        self.assertIn("| coreweave | held, counts proposed | 0 | 0 | 2 | 1 |", text)
        self.assertNotIn("### Changes and failures", text)
        shown = json.dumps({"of": 3, "removed": item["removed"]})
        self.assertEqual(
            text[text.index("### Awaiting review") :],
            [
                "### Awaiting review",
                "",
                f"- `{item['id']}` coreweave: mass_withdrawal `{shown}`",
                "",
                (
                    "After every item of a source is approved, its next run "
                    "accepts what the source states then. This run found:"
                ),
                "",
                "- coreweave would remove `CoreWeave · serverless · New/Model`",
                "- coreweave would remove `CoreWeave · serverless · test-org/Next_2B`",
                "",
                "### Needs a maintainer",
                "",
                f"- coreweave: held. Last confirmed {DAY[0]}, 1 unconfirmed runs.",
            ],
        )
        approved = self.run_hosts(
            held["snapshot"], 2, pages({cw.GUIDE: cut}), approved=item["id"]
        )
        source = approved["snapshot"]["data"]["coreweave"]
        self.assertEqual(statuses(approved)["coreweave"], "updated")
        self.assertEqual(keys(source["withdrawn"]), ["New/Model", "test-org/Next_2B"])
        # The approval covers these rows only.
        other = cw.GUIDE_TEXT.replace(cw.FIRST + "\n", "").replace(cw.SECOND, NEW)
        again = self.run_hosts(
            held["snapshot"], 2, pages({cw.GUIDE: other}), approved=item["id"]
        )
        self.assertEqual(statuses(again)["coreweave"], "held")

    def test_losing_more_than_ten_rows_at_once_waits_for_review(self):
        def guide(count):
            rows = "\n".join(f"| Test/Model-{n:02} | 16 |" for n in range(count))
            text = cw.GUIDE_TEXT.replace(f"{cw.FIRST}\n{cw.SECOND}", rows)
            return pages({cw.GUIDE: text})

        accepted = self.run_hosts(saved=guide(40))["snapshot"]
        for left, status, reasons in [
            (30, "updated", []),
            (29, "held", ["mass_withdrawal"]),
        ]:
            with self.subTest(left=left):
                result = self.run_hosts(accepted, 1, guide(left))
                outcome = result["report"]["sources"]["coreweave"]
                self.assertEqual(outcome["status"], status)
                self.assertEqual(
                    [item["reason"] for item in outcome["review"]], reasons
                )

    def test_an_approved_change_needs_a_new_approval_when_it_recurs(self):
        grown = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        cut = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        accepted = self.run_hosts(saved=pages({cw.GUIDE: grown}))["snapshot"]
        held = self.run_hosts(accepted, 1, pages({cw.GUIDE: cut}))
        (item,) = held["report"]["review"]
        self.assertEqual(held["report"]["approved"], [])
        approved = self.run_hosts(
            held["snapshot"], 2, pages({cw.GUIDE: cut}), approved=item["id"]
        )
        self.assertEqual(statuses(approved)["coreweave"], "updated")
        # The report and the snapshot record what was let through.
        self.assertEqual(approved["report"]["approved"], [item["id"]])
        outcome = approved["report"]["sources"]["coreweave"]
        self.assertEqual((outcome["approved"], outcome["review"]), ([item["id"]], []))
        state = approved["snapshot"]["health"]["coreweave"]
        self.assertEqual(state["approved"], [item["id"]])
        self.assertIn(
            f"- coreweave: `{item['id']}`",
            refresh.summary(approved["report"]).splitlines(),
        )

        restored = self.run_hosts(approved["snapshot"], 3, pages({cw.GUIDE: grown}))
        self.assertEqual(statuses(restored)["coreweave"], "updated")
        self.assertEqual(restored["snapshot"]["health"]["coreweave"]["approved"], [])
        again = self.run_hosts(
            restored["snapshot"], 4, pages({cw.GUIDE: cut}), approved=item["id"]
        )
        self.assertEqual(statuses(again)["coreweave"], "held")
        (recurred,) = again["report"]["review"]
        self.assertEqual(
            (recurred["removed"], recurred["of"]), (item["removed"], item["of"])
        )
        self.assertNotEqual(recurred["id"], item["id"])

    def test_an_approval_given_while_a_source_cannot_be_read_waits_for_it(self):
        grown = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        cut = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        accepted = self.run_hosts(saved=pages({cw.GUIDE: grown}))["snapshot"]
        held = self.run_hosts(accepted, 1, pages({cw.GUIDE: cut}))
        (item,) = held["report"]["review"]
        mark, unknown = item["id"], "0" * 16
        self.assertEqual(held["snapshot"]["health"]["coreweave"]["review"], [mark])
        self.assertEqual(held["report"]["unmatched"], [])
        unavailable = [page for page in pages() if page["url"] != cw.GUIDE + ".md"]

        # The item cannot be raised again today, so it stands as it was left.
        outage = self.run_hosts(held["snapshot"], 2, unavailable)
        state = outage["snapshot"]["health"]["coreweave"]
        self.assertEqual(
            (state["status"], state["review"], state["approved"]),
            ("failed", [mark], []),
        )
        (alert,) = outage["report"]["alerts"]
        self.assertEqual(alert["review"], [mark])
        self.assertIn(
            f"- coreweave: failed. Last confirmed {DAY[0]}, 2 unconfirmed runs. "
            f"Awaiting review since its last read: `{mark}`.",
            refresh.summary(outage["report"]).splitlines(),
        )

        # An approval given meanwhile is kept. One that names nothing is reported.
        approved = self.run_hosts(
            held["snapshot"], 2, unavailable, approved=[mark, unknown]
        )
        outcome = approved["report"]["sources"]["coreweave"]
        self.assertEqual((outcome["status"], outcome["approved"]), ("failed", [mark]))
        self.assertEqual(approved["report"]["approved"], [mark])
        self.assertEqual(approved["report"]["unmatched"], [unknown])
        state = approved["snapshot"]["health"]["coreweave"]
        self.assertEqual((state["review"], state["approved"]), ([], [mark]))
        text = refresh.summary(approved["report"]).splitlines()
        self.assertIn(f"- coreweave: `{mark}`", text)
        self.assertEqual(
            text[text.index("### Approvals that matched nothing") :][:3],
            ["### Approvals that matched nothing", "", f"- `{unknown}`"],
        )
        self.assertNotIn("Awaiting review since its last read", "\n".join(text))

        returned = self.run_hosts(approved["snapshot"], 3, pages({cw.GUIDE: cut}))
        self.assertEqual(statuses(returned)["coreweave"], "updated")
        self.assertEqual(
            keys(returned["snapshot"]["data"]["coreweave"]["withdrawn"]),
            ["New/Model", "test-org/Next_2B"],
        )
        # It lapses like any other approval if the source returns without the item.
        restored = self.run_hosts(approved["snapshot"], 3, pages({cw.GUIDE: grown}))
        state = restored["snapshot"]["health"]["coreweave"]
        self.assertEqual((state["status"], state["approved"]), ("current", []))

        # In a run that reads the source, an id that names nothing is reported too.
        mistyped = self.run_hosts(
            held["snapshot"], 2, pages({cw.GUIDE: cut}), approved=mark + ","
        )
        self.assertEqual(statuses(mistyped)["coreweave"], "held")
        self.assertEqual(mistyped["report"]["unmatched"], [mark + ","])

    def test_an_approval_outlasts_a_second_read_that_fails(self):
        grown = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        cut = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        accepted = self.run_hosts(saved=pages({cw.GUIDE: grown}))["snapshot"]
        held = self.run_hosts(accepted, 1, pages({cw.GUIDE: cut}))
        (item,) = held["report"]["review"]
        interrupted = [
            *pages({cw.GUIDE: cut})[: len(HOSTS)],
            {"url": cw.GUIDE + ".md", "error": "Could not read the guide"},
        ]
        result = self.run_hosts(held["snapshot"], 2, interrupted, approved=item["id"])
        state = result["snapshot"]["health"]["coreweave"]
        self.assertEqual(
            (state["status"], state["review"], state["approved"]),
            ("failed", [], [item["id"]]),
        )
        self.assertEqual(result["report"]["unmatched"], [])
        after = self.run_hosts(result["snapshot"], 3, pages({cw.GUIDE: cut}))
        self.assertEqual(statuses(after)["coreweave"], "updated")

    def test_an_approval_names_its_source(self):
        grown = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        cut = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        names = ["coreweave", "twin"]
        with patch.dict(refresh._SOURCES, {"twin": refresh._SOURCES["coreweave"]}):
            accepted = self.run_hosts(saved=pages({cw.GUIDE: grown}) * 2, sources=names)
            held = self.run_hosts(
                accepted["snapshot"], 1, pages({cw.GUIDE: cut}), sources=names
            )
            first, second = held["report"]["review"]
            self.assertEqual((first["source"], second["source"]), tuple(names))
            # Two sources raise the same item against the same accepted state.
            content = [
                {k: v for k, v in item.items() if k not in ("id", "source")}
                for item in (first, second)
            ]
            self.assertEqual(content[0], content[1])
            self.assertNotEqual(first["id"], second["id"])
            approved = self.run_hosts(
                held["snapshot"],
                2,
                pages({cw.GUIDE: cut}) * 2,
                sources=names,
                approved=first["id"],
            )
            self.assertEqual(
                statuses(approved), {"coreweave": "updated", "twin": "held"}
            )

    def test_a_changed_format_or_unavailable_source_keeps_the_last_accepted_data(self):
        accepted = self.first()
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        result = self.run_hosts(accepted, 1, pages({cw.GUIDE: renamed}))
        snapshot, report = result["snapshot"], result["report"]
        self.assertEqual(
            statuses(result), {"coreweave": "failed", "fireworks": "current"}
        )
        self.assertEqual(
            report["sources"]["coreweave"]["error"],
            "Invalid column headings for Model ID (for API usage)",
        )
        self.assertEqual(snapshot["data"], accepted["data"])
        self.assertEqual(snapshot["revision"], accepted["revision"])
        self.assertFalse(report["changed"])
        state = snapshot["health"]["coreweave"]
        self.assertEqual(
            [state[field] for field in ("status", "confirmed_at", "failing_since")],
            ["failed", DAY[0], DAY[1]],
        )
        self.assertEqual((state["failures"], state["stale"]), (1, False))
        self.assertEqual(state["captures"], accepted["health"]["coreweave"]["captures"])
        (alert,) = report["alerts"]
        self.assertEqual(
            (alert["source"], alert["status"], alert["stale"]),
            ("coreweave", "failed", False),
        )
        self.assertIn(
            "- coreweave failed: `Invalid column headings for Model ID (for API usage)`",
            refresh.summary(report).splitlines(),
        )
        # The page that failed is still returned for diagnosis.
        self.assertIn(_sources.digest(renamed), result["bodies"])

        unavailable = [page for page in pages() if page["url"] != cw.GUIDE + ".md"]
        result = self.run_hosts(snapshot, 3, unavailable)
        snapshot, report = result["snapshot"], result["report"]
        self.assertEqual(
            report["sources"]["coreweave"]["error"],
            f"No saved response for {cw.GUIDE}.md",
        )
        self.assertEqual(snapshot["data"], accepted["data"])
        state = snapshot["health"]["coreweave"]
        self.assertEqual(
            [state[field] for field in ("confirmed_at", "failing_since", "failures")],
            [DAY[0], DAY[1], 2],
        )
        self.assertTrue(state["stale"])
        (alert,) = report["alerts"]
        self.assertTrue(alert["stale"])
        self.assertIn(
            f"- coreweave: stale, failed. Last confirmed {DAY[0]}, 2 unconfirmed runs.",
            refresh.summary(report),
        )

        recovered = self.run_hosts(snapshot, 4)
        state = recovered["snapshot"]["health"]["coreweave"]
        self.assertEqual(
            [state[field] for field in ("status", "confirmed_at", "failing_since")],
            ["current", DAY[4], None],
        )
        self.assertEqual((state["failures"], state["stale"]), (0, False))
        self.assertEqual(recovered["snapshot"]["data"], accepted["data"])
        self.assertEqual(recovered["report"]["alerts"], [])

    def test_a_source_left_out_of_a_run_goes_stale(self):
        accepted = self.first()
        result = self.run_hosts(accepted, 1, sources=["fireworks"])
        self.assertEqual(result["report"]["alerts"], [])
        self.assertEqual(
            result["snapshot"]["health"]["coreweave"]["checked_at"], DAY[0]
        )
        result = self.run_hosts(result["snapshot"], 3, sources=["fireworks"])
        (alert,) = result["report"]["alerts"]
        self.assertEqual(
            (alert["source"], alert["status"], alert["stale"]),
            ("coreweave", "current", True),
        )
        self.assertEqual(list(result["report"]["sources"]), ["fireworks"])
        patient = self.run_hosts(
            accepted, 3, sources=["fireworks"], stale_after=timedelta(days=7)
        )
        self.assertEqual(patient["report"]["alerts"], [])

    def test_a_change_that_a_second_read_contradicts_is_not_accepted(self):
        accepted = self.first()
        partial = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        raised = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        added = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        for first_read, second_read, error in [
            (partial, cw.GUIDE_TEXT, "A second read still names"),
            (raised, cw.GUIDE_TEXT, "A second read did not confirm"),
            (added, cw.GUIDE_TEXT, "A second read did not confirm"),
            (raised, partial, "A second read did not confirm"),
            (partial, MOVED, "A second read still names"),
        ]:
            with self.subTest(error=error, first_read=first_read):
                saved = pages({cw.GUIDE: first_read}, [(cw.GUIDE, second_read)])
                result = self.run_hosts(accepted, 1, saved)
                outcome = result["report"]["sources"]["coreweave"]
                self.assertEqual(outcome["status"], "failed")
                self.assertIn(error, outcome["error"])
                self.assertEqual(
                    [outcome[kind] for kind in refresh._CHANGES], [[], [], [], []]
                )
                self.assertEqual(result["snapshot"]["data"], accepted["data"])
                self.assertEqual(result["snapshot"]["revision"], accepted["revision"])
                self.assertEqual(len(outcome["captures"]), 2)
        # Only what both reads state is accepted. The row that the second read
        # alone lists waits for the next run.
        both = raised.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        result = self.run_hosts(
            accepted, 1, pages({cw.GUIDE: raised}, [(cw.GUIDE, both)])
        )
        self.assertEqual(statuses(result)["coreweave"], "updated")
        records = result["snapshot"]["data"]["coreweave"]["records"]
        self.assertEqual(keys(records), ["Lab/Base-v2.1", "test-org/Next_2B"])
        self.assertEqual(records[0]["value"]["max_rank"], 16)

    def test_evidence_that_fails_to_state_a_value_blocks_the_update(self):
        accepted = self.first()
        honest = refresh._SOURCES["coreweave"]

        def altered(change):
            def records(report, captures):
                found, *rest = honest.records(report, captures)
                change(found)
                return found, *rest

            return {"coreweave": honest._replace(records=records)}

        def other_rank(found):
            found[0]["value"] = {**found[0]["value"], "max_rank": 24}

        def other_line(found):
            found[0]["evidence"][0]["location"] = {"line": 3}

        def other_page(found):
            found[0]["evidence"][0]["sha256"] = "0" * 64

        def other_quote(found):
            found[0]["evidence"][0]["quote"] = RAISED

        def no_row(found):
            found[0]["evidence"] = []

        def two_rows(found):
            # One row names the base and another states the rank.
            found[0]["value"] = {**found[0]["value"], "max_rank": 24}
            found[0]["evidence"] = [*found[0]["evidence"], *found[1]["evidence"]]

        def twice(found):
            found.append(found[0])

        def nothing(found):
            found.clear()

        for change, error in [
            (other_rank, "The captured evidence does not state max_rank of"),
            (other_line, "No captured evidence for"),
            (other_page, "No captured evidence for"),
            (other_quote, "No captured evidence for"),
            (no_row, "The captured evidence does not state base_id of"),
            (two_rows, "The captured evidence does not state max_rank of"),
            (twice, "Duplicate identity"),
            (nothing, "The source returned no records"),
        ]:
            with self.subTest(change=change.__name__):
                with patch.dict(refresh._SOURCES, altered(change)):
                    result = self.run_hosts(accepted, 1)
                outcome = result["report"]["sources"]["coreweave"]
                self.assertEqual(outcome["status"], "failed")
                self.assertIn(error, outcome["error"])
                self.assertEqual(result["snapshot"]["data"], accepted["data"])
        with patch.dict(refresh._SOURCES, altered(other_rank)):
            first = self.run_hosts()
        self.assertEqual(list(first["snapshot"]["data"]), ["fireworks"])
        self.assertIsNone(first["snapshot"]["health"]["coreweave"]["confirmed_at"])
        (alert,) = first["report"]["alerts"]
        self.assertEqual((alert["source"], alert["stale"]), ("coreweave", True))
        self.assertIn(
            "- coreweave: stale, failed. Last confirmed never, 1 unconfirmed runs.",
            refresh.summary(first["report"]),
        )

    def test_an_offer_cites_its_rows_in_an_accordion_and_none_in_a_sample(self):
        sample = f"```md\n{cw.FIRST}\n```\n\n> [accordion] Limits\n> {cw.FIRST}\n"
        guide = cw.GUIDE_TEXT.replace(
            "## Pricing\n", f"## Notes\n{sample}\n## Pricing\n"
        )
        snapshot = self.run_hosts(saved=pages({cw.GUIDE: guide}))["snapshot"]
        offer = snapshot["data"]["coreweave"]["records"][0]
        self.assertEqual(
            [
                (entry["location"]["line"], entry["quote"])
                for entry in offer["evidence"]
            ],
            [(line(guide, row), row) for row in (cw.FIRST, f"> {cw.FIRST}")],
        )

    def test_a_row_of_another_page_is_no_evidence(self):
        honest = refresh._SOURCES["fireworks"]

        def misplaced(**options):
            report = honest.collect(**options)
            (beta,) = [o for o in report["offerings"] if o["base_name"] == "Beta"]
            report["offerings"].append({**beta, "deployment": "dedicated"})
            return report

        # Only the guide to serverless bases names Beta.
        altered = {"fireworks": honest._replace(collect=misplaced)}
        with patch.dict(refresh._SOURCES, altered):
            outcome = self.run_hosts()["report"]["sources"]["fireworks"]
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("does not state base_id of", outcome["error"])

    def test_invalid_requests_are_rejected_before_any_source_is_read(self):
        accepted = self.first()
        altered = deepcopy(accepted)
        altered["data"]["coreweave"]["records"][0]["value"]["max_rank"] = 99
        for arguments in [
            {"accepted": altered},
            {"accepted": {**accepted, "format": 2}},
            {"accepted": {"data": {}}},
            {"accepted": {k: v for k, v in accepted.items() if k != "health"}},
            {"accepted": accepted, "sources": ["coreweave", "elsewhere"]},
            {"accepted": accepted, "now": "2026-12-21T06:00:00"},
            {"accepted": accepted, "now": "tomorrow"},
            {"accepted": {**accepted, "note": "added"}},
            {"accepted": refresh._sealed({**accepted, "health": {}})},
            {"accepted": refresh._sealed({**accepted, "revision": "0" * 64})},
            # A checksum that matches does not make these the format `run` writes.
            {"accepted": refresh._sealed({**accepted, "format": 2})},
            {"accepted": refresh._sealed({**accepted, "format": True})},
            {"accepted": refresh._sealed({**accepted, "format": 1.0})},
            {"accepted": resealed(accepted, health={"coreweave": {}})},
            {"accepted": resealed(accepted, health={"coreweave": None})},
            {
                "accepted": resealed(
                    accepted, health={"elsewhere": {"status": "current"}}
                )
            },
            {"accepted": resealed(accepted, data={"coreweave": {}})},
            {"accepted": resealed(accepted, data={"coreweave": ["accepted_at"]})},
            {"accepted": accepted, "replay": [{"text": "no address"}]},
            {"accepted": accepted, "replay": [{"url": cw.GUIDE + ".md"}]},
            {"accepted": accepted, "replay": ["text"]},
            {"accepted": accepted, "now": "2026-12-19T06:00:00+00:00"},
            {"accepted": accepted, "sources": ["artificial_analysis"]},
            {"accepted": accepted, "sources": {"coreweave": {"rank": 8}}},
        ]:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                refresh.run(**{"replay": [], **arguments})
        with self.assertRaises(TypeError):
            refresh.run(accepted, replay=[], stale_after=2)

    def test_nothing_is_written_until_a_run_is_saved_and_a_saved_run_replays(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertIsNone(refresh.load(root))
            first = self.run_hosts()
            self.assertEqual(list(root.iterdir()), [])
            refresh.save(first, root)
            self.assertEqual(
                sorted(path.name for path in root.iterdir()),
                ["evidence", "publication.json", "report.json", "snapshot.json"],
            )
            self.assertEqual(refresh.load(root), first["snapshot"])
            stored = {
                path.name: path.read_bytes() for path in (root / "evidence").iterdir()
            }
            self.assertEqual(
                stored, {sha: text.encode() for sha, text in first["bodies"].items()}
            )
            self.assertEqual(
                json.loads((root / "publication.json").read_text(encoding="utf-8")),
                refresh.publication(first["snapshot"]),
            )

            saved = refresh.captured(root)
            self.assertEqual([c["url"] for c in saved].count(cw.GUIDE + ".md"), 2)
            replayed = refresh.run(replay=saved, now=DAY[0])
            self.assertEqual(replayed["snapshot"], first["snapshot"])

            path = root / "snapshot.json"
            text = path.read_text(encoding="utf-8")
            self.assertIn('"max_rank": 12', text)
            path.write_text(text.replace('"max_rank": 12', '"max_rank": 13'), "utf-8")
            with self.assertRaises(ValueError):
                refresh.load(root)
            # A file can also be too deep to read, on any interpreter.
            path.write_text("[" * 100000, "utf-8")
            with self.assertRaises(ValueError):
                refresh.load(root)
            with (
                patch.object(refresh.json, "loads", side_effect=RecursionError),
                self.assertRaises(ValueError),
            ):
                refresh.load(root)

    def test_incomplete_evidence_cannot_replace_an_accepted_run(self):
        with tempfile.TemporaryDirectory() as folder:
            prior = self.run_hosts()
            refresh.save(prior, folder)
            before = refresh.captured(folder)
            pages_now = pages({cw.GUIDE: cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)})
            change = self.run_hosts(prior["snapshot"], 1, pages_now)
            key = next(iter(change["bodies"]))
            for fault in ("missing", "damaged", "wrong_report"):
                with self.subTest(fault=fault):
                    result = deepcopy(change)
                    if fault == "missing":
                        del result["bodies"][key]
                    elif fault == "damaged":
                        result["bodies"][key] += " "
                    else:
                        result["report"] = prior["report"]
                    with self.assertRaises(ValueError):
                        refresh.save(result, folder)
                    self.assertEqual(refresh.load(folder), prior["snapshot"])
                    self.assertEqual(refresh.captured(folder), before)

    def test_a_line_ending_survives_storage_so_the_hash_still_matches(self):
        windows = cw.GUIDE_TEXT.replace("\n", "\r\n")
        result = self.run_hosts(saved=pages({cw.GUIDE: windows}))
        self.assertEqual(statuses(result)["coreweave"], "updated")
        with tempfile.TemporaryDirectory() as folder:
            refresh.save(result, folder)
            texts = {c["sha256"]: c["text"] for c in refresh.captured(folder)}
        self.assertEqual(texts[_sources.digest(windows)], windows)

    def test_a_saved_response_that_fails_its_hash_is_refused(self):
        saved = pages()
        saved[0]["sha256"] = _sources.digest("another page")
        result = self.run_hosts(saved=saved)
        self.assertEqual(
            result["report"]["sources"]["coreweave"]["error"],
            f"The saved response for {cw.GUIDE}.md fails its hash",
        )

    def test_replay_cannot_confirm_a_correction_with_one_saved_read(self):
        prior = self.first()
        changed = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        saved = [{"url": cw.GUIDE + ".md", "text": changed}]
        result = self.run_hosts(prior, 1, saved, sources="coreweave")
        self.assertEqual(result["snapshot"]["data"], prior["data"])
        outcome = result["report"]["sources"]["coreweave"]
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("No saved response", outcome["error"])

    def test_a_replay_never_waits(self):
        with patch("time.sleep") as pause:
            result = self.run_hosts(recheck_after=60)
        pause.assert_not_called()
        self.assertEqual(statuses(result)["coreweave"], "updated")

    def test_a_line_is_the_one_an_editor_numbers_for_collector_and_evidence(self):
        # Python also splits lines at a form feed and at separators that an
        # editor and Markdown keep within one line.
        page = "Notes\u2028one\x0ctwo\rthree\r\nfour\n" + cw.GUIDE_TEXT
        within = cw.GUIDE_TEXT.split("\n").index(cw.FIRST) + 1
        self.assertEqual(line(page, cw.FIRST), within + 5)
        result = self.run_hosts(saved=pages({cw.GUIDE: page}))
        first = result["snapshot"]["data"]["coreweave"]["records"][0]
        self.assertEqual(first["evidence"][0]["location"], {"line": within + 3})
        self.assertEqual(first["evidence"][0]["quote"], cw.FIRST)
        for ending in ("\r\n", "\r"):
            with self.subTest(ending=ending):
                converted = cw.GUIDE_TEXT.replace("\n", ending)
                result = self.run_hosts(saved=pages({cw.GUIDE: converted}))
                self.assertEqual(statuses(result)["coreweave"], "updated")
                first = result["snapshot"]["data"]["coreweave"]["records"][0]
                self.assertEqual(first["evidence"][0]["location"], {"line": within})
                self.assertEqual(first["evidence"][0]["quote"], cw.FIRST)
        # Two rows that only such a separator divides are one line. Read as
        # two rows, one quotation would vouch for the values of both.
        for mark in ("\u2028", "\x0c", "\x85"):
            with self.subTest(mark=mark):
                merged = cw.GUIDE_TEXT.replace(cw.FIRST + "\n", cw.FIRST + mark)
                result = self.run_hosts(saved=pages({cw.GUIDE: merged}))
                outcome = result["report"]["sources"]["coreweave"]
                self.assertEqual(
                    (outcome["status"], outcome["error"]),
                    ("failed", "Invalid or duplicate Model ID (for API usage) row"),
                )

    def test_every_line_ending_gives_the_same_offers(self):
        def offers(result):
            found = refresh.reports(result["snapshot"])
            return {host: report["offerings"] for host, report in found.items()}

        expected = offers(self.run_hosts())
        rule = "import it as a PEFT folder. The rank must be between 4 and 64."
        self.assertIn(rule, fw.GUIDE_TEXT)
        # This range is for adapters trained on Fireworks, on a line of its own.
        other = fw.GUIDE_TEXT.replace(
            rule, "import it.\n\nOtherwise, the rank must be between 1 and 32."
        )
        for ending in ("\n", "\r\n", "\r"):
            with self.subTest(ending=ending):
                converted = {u: t.replace("\n", ending) for u, t in HOSTS.items()}
                result = self.run_hosts(saved=pages(converted))
                self.assertEqual(offers(result), expected)
                converted[fw.GUIDE] = other.replace("\n", ending)
                result = self.run_hosts(saved=pages(converted))
                self.assertEqual(
                    result["report"]["sources"]["fireworks"]["error"],
                    "Missing or ambiguous import rank limits",
                )

    def test_a_long_table_is_quoted_row_by_row(self):
        rows = [f"| `Org/Base-{n}` | {n % 64 + 1} |" for n in range(2000)]
        guide = cw.GUIDE_TEXT.replace(cw.FIRST + "\n" + cw.SECOND, "\n".join(rows))
        result = self.run_hosts(saved=pages({cw.GUIDE: guide}), sources="coreweave")
        records = result["snapshot"]["data"]["coreweave"]["records"]
        self.assertEqual(len(records), 2000)
        start = guide.split("\n").index(rows[0]) + 1
        by_base = {record["key"][-1]: record["evidence"] for record in records}
        for n in (0, 1, 999, 1999):
            (entry,) = by_base[f"Org/Base-{n}"]
            self.assertEqual(
                (entry["location"], entry["quote"]), ({"line": start + n}, rows[n])
            )

    def test_a_summary_quotes_whatever_a_page_controls(self):
        accepted = self.first()
        name = (
            "Alpha ![x](https://example.org/x.png) [docs](https://example.org) "
            "@someone `tick"
        )
        changed = {
            fw.GUIDE: fw.GUIDE_TEXT.replace("| Alpha |", f"| {name} |"),
            fw.MATRIX: fw.MATRIX_TEXT.replace("Alpha", name),
            fw.TRAINING: fw.TRAINING_TEXT.replace("| Alpha |", f"| {name} |"),
        }
        result = self.run_hosts(accepted, 1, pages(changed))
        self.assertEqual(statuses(result)["fireworks"], "updated")
        # The name sits in a code span whose delimiter is longer than any
        # run of backticks inside it, so none of its markup takes effect.
        quoted = f"``{json.dumps(name)}``"
        self.assertEqual(
            [
                row
                for row in refresh.summary(result["report"]).splitlines()
                if "example.org" in row
            ],
            [f'- SMI labels `["Alpha"]` → ``[{json.dumps(name)}]``']
            + [
                f"- fireworks corrected `Fireworks · {deployment} · {fw.BASE}alpha`: "
                f'base_name `"Alpha"` → {quoted}'
                for deployment in ("dedicated", "serverless")
            ],
        )
        for text, shown in [
            ("plain", "`plain`"),
            ("`edge`", "`` `edge` ``"),
            ("edge`", "`` edge` ``"),
            ("`edge", "`` `edge ``"),
            ("a ``` b ` c", "````a ``` b ` c````"),
            # Whatever a reader could not see or tell from a space is spelled out.
            ("two\nlines\t here", "`two\\nlines\\t here`"),
            ("Beta\u00a02", "`Beta\\u00a02`"),
            ("a\u2028b\u202ec\U000e0001", "`a\\u2028b\\u202ec\\U000e0001`"),
            ('say "hi" \\ there', '`say \\"hi\\" \\\\ there`'),
            (" padded ", "`  padded  `"),
            ("", "` `"),
            # GitHub reads no delimiter of more than 80 backticks. A text that
            # would need a longer one has its backticks spelled out instead.
            ("`" * 79, "`" * 80 + " " + "`" * 79 + " " + "`" * 80),
            ("`" * 80 + " @someone", "`" + "\\u0060" * 80 + " @someone`"),
            ("a`b " + "`" * 200, "`a\\u0060b " + "\\u0060" * 200 + "`"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(refresh._code(text), shown)
                self.assertLessEqual(len(shown) - len(shown.lstrip("`")), 80)
        # A label that differs only by a no-break space shows the difference.
        self.assertEqual(
            refresh._shown({"from": "Beta 2", "to": "Beta\u00a02"}),
            '`{"from": "Beta 2", "to": "Beta\\u00a02"}`',
        )

    def alert_comment(self, result):
        text = refresh.alert_comment(
            result["report"], result["snapshot"], run_url="https://example.org/runs/1"
        )
        when = result["report"]["checked_at"]
        self.assertEqual(
            text.splitlines()[:4],
            [
                f"### Refresh at {when} needs a maintainer",
                "",
                "Run: https://example.org/runs/1",
                "",
            ],
        )
        self.assertTrue(text.endswith("\n"))
        return text.splitlines()[4:]

    def test_an_alert_comment_names_the_error_and_the_pages_that_changed(self):
        accepted = self.first()
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        failed = self.run_hosts(accepted, 1, pages({cw.GUIDE: renamed}))
        (alert,) = failed["report"]["alerts"]
        self.assertEqual((alert["source"], alert["status"]), ("coreweave", "failed"))

        def read(text):
            return f"{len(text.encode())} bytes `{_sources.digest(text)[:12]}`"

        self.assertEqual(
            self.alert_comment(failed),
            [
                f"- coreweave: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                f"  - Error: {refresh._code(alert['error'])}",
                "  - Differ from the last confirmed read:",
                f"    - `{cw.GUIDE}.md`: {read(cw.GUIDE_TEXT)} → {read(renamed)}",
            ],
        )
        # Without the address of a run, the comment starts with the alerts.
        bare = refresh.alert_comment(failed["report"], failed["snapshot"])
        self.assertEqual(
            bare.splitlines()[:3],
            [
                f"### Refresh at {DAY[1]} needs a maintainer",
                "",
                f"- coreweave: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
            ],
        )
        # A run without an alert leaves nothing to record.
        current = self.run_hosts(accepted, 1)
        self.assertEqual(current["report"]["alerts"], [])
        self.assertEqual(
            refresh.alert_comment(current["report"], current["snapshot"]), ""
        )

    def test_an_alert_comment_tells_a_failed_read_from_a_page_not_read(self):
        accepted = self.first()
        guide, matrix = cw.GUIDE + ".md", fw.MATRIX + ".md"
        unread = [f"`{page}.md`" for page in (fw.IMPORT, fw.DEPLOYMENT, fw.TRAINING)]

        def read(text):
            return f"{len(text.encode())} bytes `{_sources.digest(text)[:12]}`"

        # The CoreWeave guide cannot be read, as when its host is down.
        unavailable = [page for page in pages() if page["url"] != guide]
        outage = self.run_hosts(accepted, 1, unavailable)
        error = refresh._code(outage["report"]["alerts"][0]["error"])
        self.assertEqual(
            self.alert_comment(outage),
            [
                f"- coreweave: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                f"  - Error: {error}",
                "  - Differ from the last confirmed read:",
                f"    - `{guide}`: {read(cw.GUIDE_TEXT)} → could not be read, {error}",
            ],
        )

        # The Fireworks reader stops at the matrix, before its other pages.
        emptied = "# Nothing here\n"
        stopped = self.run_hosts(accepted, 1, pages({fw.MATRIX: emptied}))
        error = refresh._code(stopped["report"]["alerts"][0]["error"])
        fireworks = [
            f"  - Error: {error}",
            "  - Differ from the last confirmed read:",
            f"    - `{matrix}`: {read(fw.MATRIX_TEXT)} → {read(emptied)}",
            "  - Read at the last confirmation, not in this run: " + ", ".join(unread),
        ]
        self.assertEqual(
            self.alert_comment(stopped),
            [
                f"- fireworks: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                *fireworks,
            ],
        )

        # When both hosts fail, the comment lists each with its own pages.
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        both = self.run_hosts(
            accepted, 1, pages({cw.GUIDE: renamed, fw.MATRIX: emptied})
        )
        first, second = both["report"]["alerts"]
        self.assertEqual(
            (first["source"], second["source"]), ("coreweave", "fireworks")
        )
        self.assertEqual(
            self.alert_comment(both),
            [
                f"- coreweave: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                f"  - Error: {refresh._code(first['error'])}",
                "  - Differ from the last confirmed read:",
                f"    - `{guide}`: {read(cw.GUIDE_TEXT)} → {read(renamed)}",
                f"- fireworks: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                *fireworks,
            ],
        )

        # A second failed run counts on, and still compares with the last confirmation.
        again = self.run_hosts(stopped["snapshot"], 2, pages({fw.MATRIX: emptied}))
        self.assertEqual(
            self.alert_comment(again)[0],
            f"- fireworks: failed. Last confirmed {DAY[0]}, 2 unconfirmed runs.",
        )
        self.assertEqual(self.alert_comment(again)[1:], self.alert_comment(stopped)[1:])

        # A run that collects only the other host repeats the alert without pages.
        elsewhere = self.run_hosts(stopped["snapshot"], 2, sources="coreweave")
        self.assertEqual(statuses(elsewhere), {"coreweave": "current"})
        self.assertEqual(
            self.alert_comment(elsewhere),
            [
                f"- fireworks: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                f"  - Error: {error}",
                "  - Not collected in this run.",
            ],
        )

    def test_an_alert_comment_shows_each_read_of_a_page_that_was_read_twice(self):
        accepted = self.first()
        guide = cw.GUIDE + ".md"
        changed = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        other = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED.replace("16", "32"))

        def read(text):
            return f"{len(text.encode())} bytes `{_sources.digest(text)[:12]}`"

        def compared(result):
            start, error, heading, *rows = self.alert_comment(result)
            self.assertEqual(
                (start, error, heading),
                (
                    f"- coreweave: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                    f"  - Error: {refresh._code(result['report']['alerts'][0]['error'])}",
                    "  - Differ from the last confirmed read:",
                ),
            )
            return rows

        # The second read returns the page of the last confirmation. The change
        # that the first read saw still shows.
        undone = self.run_hosts(
            accepted, 1, pages({cw.GUIDE: changed}, later={cw.GUIDE: cw.GUIDE_TEXT})
        )
        confirmed = read(cw.GUIDE_TEXT)
        self.assertEqual(
            compared(undone),
            [f"    - `{guide}`: {confirmed} → {read(changed)}, then {confirmed}"],
        )
        # The second read differs from both.
        moving = self.run_hosts(
            accepted, 1, pages({cw.GUIDE: changed}, later={cw.GUIDE: other})
        )
        self.assertEqual(
            compared(moving),
            [f"    - `{guide}`: {confirmed} → {read(changed)}, then {read(other)}"],
        )
        # The second read fails.
        once = pages({cw.GUIDE: changed})
        del once[[page["url"] for page in once].index(guide, 1)]
        lost = self.run_hosts(accepted, 1, once)
        (failure,) = [
            capture["error"]
            for capture in lost["report"]["sources"]["coreweave"]["captures"]
            if "error" in capture
        ]
        self.assertEqual(
            compared(lost),
            [
                (
                    f"    - `{guide}`: {confirmed} → {read(changed)}, "
                    f"then could not be read, {refresh._code(failure)}"
                )
            ],
        )
        # Two reads of the same page are described once.
        accepted_twice = self.run_hosts(accepted, 1, pages({cw.GUIDE: changed}))
        self.assertEqual(statuses(accepted_twice)["coreweave"], "updated")
        self.assertEqual(
            refresh._each(accepted_twice["report"]["sources"]["coreweave"]["captures"]),
            read(changed),
        )

    def test_an_alert_comment_lists_what_awaits_review(self):
        grown = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        cut = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        accepted = self.run_hosts(saved=pages({cw.GUIDE: grown}))["snapshot"]
        held = self.run_hosts(accepted, 1, pages({cw.GUIDE: cut}))
        (item,) = held["report"]["review"]

        def read(text):
            return f"{len(text.encode())} bytes `{_sources.digest(text)[:12]}`"

        changed = [
            f"  - Awaiting review: `{item['id']}`",
            "  - Differ from the last confirmed read:",
            f"    - `{cw.GUIDE}.md`: {read(grown)} → {read(cut)}",
        ]
        self.assertEqual(
            self.alert_comment(held),
            [
                f"- coreweave: held. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                *changed,
            ],
        )
        # Two days later the source is also stale.
        later = self.run_hosts(held["snapshot"], 4, pages({cw.GUIDE: cut}))
        self.assertEqual(
            self.alert_comment(later),
            [
                f"- coreweave: stale, held. Last confirmed {DAY[0]}, 2 unconfirmed runs.",
                *changed,
            ],
        )

    def test_an_alert_comment_says_when_no_page_changed(self):
        accepted = self.first()
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        failed = self.run_hosts(accepted, 1, pages({cw.GUIDE: renamed}))
        # The same pages as at the last confirmation, as after a change to a reader.
        report = deepcopy(failed["report"])
        report["sources"]["coreweave"]["captures"] = deepcopy(
            accepted["health"]["coreweave"]["captures"]
        )
        self.assertEqual(
            refresh.alert_comment(report, failed["snapshot"]).splitlines()[-1],
            "  - Every page that this run read matches the last confirmed read.",
        )
        # A run that read no page says nothing about the pages that it read.
        report["sources"]["coreweave"]["captures"] = []
        self.assertEqual(
            refresh.alert_comment(report, failed["snapshot"]).splitlines()[-2:],
            [
                f"  - Error: {refresh._code(report['alerts'][0]['error'])}",
                f"  - Read at the last confirmation, not in this run: `{cw.GUIDE}.md`",
            ],
        )
        # A source that no run has confirmed has nothing to compare with.
        first = self.run_hosts(saved=pages({cw.GUIDE: renamed}))
        self.assertEqual(
            self.alert_comment(first)[:2],
            [
                "- coreweave: stale, failed. Last confirmed never, 1 unconfirmed run.",
                f"  - Error: {refresh._code(first['report']['alerts'][0]['error'])}",
            ],
        )
        self.assertEqual(len(self.alert_comment(first)), 2)

    def comment_on(self, reads, confirmed, source="coreweave", **alert):
        """Describe one alert of a report that states only what the comment reads."""
        report = {
            "checked_at": DAY[1],
            "alerts": [
                {
                    "source": source,
                    "status": "failed",
                    "stale": False,
                    "confirmed_at": DAY[0],
                    "failing_since": DAY[1],
                    "failures": 1,
                    "error": "Changed",
                    "review": [],
                    **alert,
                }
            ],
            "sources": {source: {"captures": reads}},
        }
        snapshot = {"health": {source: {"captures": confirmed}}}
        lines = refresh.alert_comment(report, snapshot).splitlines()
        self.assertEqual(lines[:2], [f"### Refresh at {DAY[1]} needs a maintainer", ""])
        return lines[2:]

    def test_an_alert_comment_quotes_whatever_a_page_controls(self):
        markup = "`tick` [docs](https://example.org) ![x](https://example.org/x.png) @someone |\n# Heading"
        quoted = refresh._code(markup)
        self.assertEqual((quoted[:3], quoted[-3:]), ("`` ", " ``"))
        self.assertNotIn("\n", quoted)
        read, new, gone = (
            f"https://example.org/{place}/{markup}" for place in ("read", "new", "gone")
        )
        self.assertEqual(
            self.comment_on(
                [
                    {"url": read, "retrieved_at": DAY[1], "error": markup},
                    {
                        "url": new,
                        "retrieved_at": DAY[1],
                        "sha256": markup,
                        "bytes": markup,
                    },
                ],
                [
                    {
                        "url": read,
                        "retrieved_at": DAY[0],
                        "sha256": "0" * 64,
                        "bytes": 5,
                    },
                    {"url": gone, "retrieved_at": DAY[0], "sha256": markup, "bytes": 5},
                ],
                source=markup,
                error=markup,
                review=[markup],
            ),
            [
                f"- {quoted}: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                f"  - Error: {quoted}",
                f"  - Awaiting review: {quoted}",
                "  - Differ from the last confirmed read:",
                (
                    f"    - {refresh._code(read)}: 5 bytes `000000000000` → "
                    f"could not be read, {quoted}"
                ),
                "  - Not read at the last confirmation:",
                (
                    f"    - {refresh._code(new)}: {quoted} bytes "
                    f"{refresh._code(markup[:12])}, the content of "
                    f"{refresh._code(gone)} at the last confirmation"
                ),
                (
                    "  - Read at the last confirmation, not in this run: "
                    f"{refresh._code(gone)}"
                ),
            ],
        )
        # A run of backticks too long for any delimiter stays inside its span.
        fenced = "`" * 80 + " [docs](https://example.org) @someone"
        (_, error) = self.comment_on([], [], error=fenced)
        self.assertEqual(
            error,
            "  - Error: `" + "\\u0060" * 80 + " [docs](https://example.org) @someone`",
        )

    def test_an_alert_comment_tells_a_moved_page_from_a_changed_one(self):
        def receipt(revision, name, content):
            return {
                "url": f"https://example.org/{revision}/{name}",
                "retrieved_at": DAY[0],
                "sha256": content,
                "bytes": 7,
            }

        # Two hashes that start alike, as the comment shows them, still differ.
        same, old, new = "a" * 64, "b" * 64, "b" * 12 + "c" * 52
        # A source that names a revision in its addresses moves every page at once.
        (_, _, *lines) = self.comment_on(
            [receipt("r2", "kept.csv", same), receipt("r2", "edited.csv", new)],
            [
                receipt("r1", "kept.csv", same),
                receipt("r1", "edited.csv", old),
                receipt("r1", "last.csv", "d" * 64),
            ],
        )
        self.assertEqual(
            lines,
            [
                "  - Not read at the last confirmation:",
                (
                    "    - `https://example.org/r2/kept.csv`: 7 bytes `aaaaaaaaaaaa`, "
                    "the content of `https://example.org/r1/kept.csv` "
                    "at the last confirmation"
                ),
                "    - `https://example.org/r2/edited.csv`: 7 bytes `bbbbbbbbbbbb`",
                (
                    "  - Read at the last confirmation, not in this run: "
                    "`https://example.org/r1/kept.csv`, "
                    "`https://example.org/r1/edited.csv`, "
                    "`https://example.org/r1/last.csv`"
                ),
            ],
        )
        # At one address, the same two hashes are a page that changed.
        (_, _, *lines) = self.comment_on(
            [receipt("r1", "edited.csv", new)], [receipt("r1", "edited.csv", old)]
        )
        self.assertEqual(
            lines,
            [
                "  - Differ from the last confirmed read:",
                (
                    "    - `https://example.org/r1/edited.csv`: "
                    "7 bytes `bbbbbbbbbbbb` → 7 bytes `bbbbbbbbbbbb`"
                ),
            ],
        )
        # A page whose reads disagree has the content of no single earlier page.
        (_, _, *lines) = self.comment_on(
            [receipt("r2", "kept.csv", same), receipt("r2", "kept.csv", new)],
            [receipt("r1", "kept.csv", same)],
        )
        self.assertEqual(
            lines,
            [
                "  - Not read at the last confirmation:",
                (
                    "    - `https://example.org/r2/kept.csv`: "
                    "7 bytes `aaaaaaaaaaaa`, then 7 bytes `bbbbbbbbbbbb`"
                ),
                (
                    "  - Read at the last confirmation, not in this run: "
                    "`https://example.org/r1/kept.csv`"
                ),
            ],
        )

    def test_an_alert_comment_counts_what_is_beyond_its_limits(self):
        most, longest = refresh._MOST_LISTED, refresh._LONGEST_QUOTE

        def receipts(count, content, place=""):
            return [
                {
                    "url": f"https://example.org/{place}{n}",
                    "retrieved_at": DAY[0],
                    "sha256": content * 64,
                    "bytes": 1,
                }
                for n in range(count)
            ]

        def changed(count):
            return [
                f"    - `https://example.org/{n}`: 1 byte `aaaaaaaaaaaa` → "
                "1 byte `bbbbbbbbbbbb`"
                for n in range(count)
            ]

        gone = "  - Read at the last confirmation, not in this run: " + ", ".join(
            f"`https://example.org/gone/{n}`" for n in range(most)
        )
        # A list names as many entries as its limit, and then counts nothing.
        (_, _, *lines) = self.comment_on(
            receipts(most, "b"), receipts(most, "a") + receipts(most, "a", "gone/")
        )
        self.assertEqual(
            lines, ["  - Differ from the last confirmed read:", *changed(most), gone]
        )
        # Beyond the limit, each list counts the rest.
        (_, _, *lines) = self.comment_on(
            receipts(most + 3, "b"),
            receipts(most + 3, "a") + receipts(most + 2, "a", "gone/"),
        )
        self.assertEqual(
            lines,
            [
                "  - Differ from the last confirmed read:",
                *changed(most),
                "    - and 3 more",
                gone + ", and 2 more",
            ],
        )
        (_, _, *lines) = self.comment_on(
            receipts(most + 1, "b", "new/"), receipts(1, "a")
        )
        self.assertEqual(
            lines,
            [
                "  - Not read at the last confirmation:",
                *[
                    f"    - `https://example.org/new/{n}`: 1 byte `bbbbbbbbbbbb`"
                    for n in range(most)
                ],
                "    - and 1 more",
                "  - Read at the last confirmation, not in this run: `https://example.org/0`",
            ],
        )
        # The items that await review, and the reads of one address, likewise.
        marks = [f"mark-{n}" for n in range(most + 4)]
        (_, _, waiting) = self.comment_on([], [], review=marks)
        self.assertEqual(
            waiting,
            "  - Awaiting review: "
            + ", ".join(f"`{mark}`" for mark in marks[:most])
            + ", and 4 more",
        )
        (_, _, waiting) = self.comment_on([], [], review=marks[:most])
        self.assertEqual(
            waiting,
            "  - Awaiting review: " + ", ".join(f"`{mark}`" for mark in marks[:most]),
        )
        page = "https://example.org/page"
        reads = [
            {"url": page, "retrieved_at": DAY[1], "sha256": f"{n:02}" * 32, "bytes": n}
            for n in range(most + 2)
        ]
        (_, _, _, row) = self.comment_on(
            reads,
            [{"url": page, "retrieved_at": DAY[0], "sha256": "a" * 64, "bytes": 1}],
        )
        self.assertEqual(
            row,
            f"    - `{page}`: 1 byte `aaaaaaaaaaaa` → "
            + ", then ".join(
                f"{n} byte{'s' * (n != 1)} `{f'{n:02}' * 6}`" for n in range(most)
            )
            + ", and 2 more",
        )
        # A value keeps as many characters as its limit, and then counts the rest.
        (_, error) = self.comment_on([], [], error="x" * longest)
        self.assertEqual(error, f"  - Error: `{'x' * longest}`")
        (_, error) = self.comment_on([], [], error="x" * longest + "y" * 30)
        self.assertEqual(error, f"  - Error: `{'x' * longest}` and 30 more characters")
        (_, error) = self.comment_on([], [], error="x" * longest + "y")
        self.assertEqual(error, f"  - Error: `{'x' * longest}` and 1 more character")

    def test_an_alert_comment_leaves_out_the_lines_beyond_the_length_of_a_comment(self):
        def comment(count):
            alerts = [
                {
                    "source": f"source-{n}",
                    "status": "failed",
                    "stale": False,
                    "confirmed_at": DAY[0],
                    "failing_since": DAY[1],
                    "failures": 1,
                    "error": "é" * 100,
                    "review": [],
                }
                for n in range(count)
            ]
            report = {"checked_at": DAY[1], "alerts": alerts, "sources": {}}
            return refresh.alert_comment(report, {"health": {}})

        whole = comment(2)
        lines = whole.splitlines()
        self.assertEqual(
            lines[-3:],
            [
                f"- `source-1`: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                f"  - Error: `{'é' * 100}`",
                "  - Not collected in this run.",
            ],
        )
        # The length counts bytes, of which this text has more than characters.
        size = len(whole.encode())
        self.assertGreater(size, len(whole))
        with patch.object(refresh, "_LONGEST_COMMENT", size):
            self.assertEqual(comment(2), whole)
        with patch.object(refresh, "_LONGEST_COMMENT", size - 1):
            self.assertEqual(
                comment(2).splitlines(),
                [*lines[:-1], "", "1 more line did not fit this comment."],
            )
        with patch.object(refresh, "_LONGEST_COMMENT", len(whole)):
            self.assertEqual(
                comment(2).splitlines()[-1], "2 more lines did not fit this comment."
            )
        # A run with more alerts than a comment can hold keeps whole lines.
        with patch.object(refresh, "_LONGEST_COMMENT", 10**9):
            everything = comment(2000).splitlines()
        cut = comment(2000)
        self.assertLess(len(cut.encode()), 65_536)
        # The note comes on top of the limit, and both stay below GitHub's.
        self.assertLess(refresh._LONGEST_COMMENT + 100, 65_536)
        *kept, blank, note = cut.splitlines()
        self.assertEqual(kept, everything[: len(kept)])
        self.assertEqual(
            (blank, note),
            ("", f"{len(everything) - len(kept)} more lines did not fit this comment."),
        )
        self.assertGreater(len(kept), 100)

    def test_an_alert_comment_compares_every_read_on_both_sides(self):
        page = "https://example.org/page"

        def read(content, size, day=1):
            return {
                "url": page,
                "retrieved_at": DAY[day],
                "sha256": content * 64,
                "bytes": size,
            }

        match = "  - Every page that this run read matches the last confirmed read."
        # A first read that matches does not hide a later one that differs or fails.
        (_, _, _, row) = self.comment_on(
            [read("a", 5), read("b", 6)], [read("a", 5, 0)]
        )
        self.assertEqual(
            row,
            f"    - `{page}`: 5 bytes `aaaaaaaaaaaa` → 5 bytes `aaaaaaaaaaaa`, "
            "then 6 bytes `bbbbbbbbbbbb`",
        )
        lost = {"url": page, "retrieved_at": DAY[1], "error": "Lost"}
        (_, _, _, row) = self.comment_on([read("a", 5), lost], [read("a", 5, 0)])
        self.assertEqual(
            row,
            f"    - `{page}`: 5 bytes `aaaaaaaaaaaa` → 5 bytes `aaaaaaaaaaaa`, "
            "then could not be read, `Lost`",
        )
        # A source read in pages confirms several reads of one address. Each of
        # them counts, and a run that read fewer of them still matches.
        confirmed = [read("a", 5, 0), read("b", 6, 0)]
        for reads in ([read("a", 5), read("b", 6)], [read("a", 5)], [read("b", 6)]):
            with self.subTest(reads=len(reads)):
                self.assertEqual(self.comment_on(reads, confirmed)[2:], [match])
        (_, _, _, row) = self.comment_on([read("a", 5), read("c", 7)], confirmed)
        self.assertEqual(
            row,
            f"    - `{page}`: 5 bytes `aaaaaaaaaaaa`, then 6 bytes `bbbbbbbbbbbb` → "
            "5 bytes `aaaaaaaaaaaa`, then 7 bytes `cccccccccccc`",
        )
        # Two failures at one address are told apart by their errors.
        other = {"url": page, "retrieved_at": DAY[1], "error": "Lost again"}
        (_, _, _, row) = self.comment_on([lost, other], [read("a", 5, 0)])
        self.assertEqual(
            row,
            f"    - `{page}`: 5 bytes `aaaaaaaaaaaa` → could not be read, `Lost`, "
            "then could not be read, `Lost again`",
        )

    def test_an_alert_comment_names_an_earlier_address_only_when_it_is_certain(self):
        def receipt(revision, name, content):
            return {
                "url": f"https://example.org/{revision}/{name}",
                "retrieved_at": DAY[0],
                "sha256": content * 64,
                "bytes": 7,
            }

        moved = "    - `https://example.org/r2/kept.csv`: 7 bytes `aaaaaaaaaaaa`"
        there = ", the content of `https://example.org/r1/kept.csv` at the last confirmation"
        # Two reads that disagree name no earlier page, in either order.
        (_, _, _, row, _) = self.comment_on(
            [receipt("r2", "kept.csv", "b"), receipt("r2", "kept.csv", "a")],
            [receipt("r1", "kept.csv", "a")],
        )
        self.assertEqual(
            row,
            "    - `https://example.org/r2/kept.csv`: 7 bytes `bbbbbbbbbbbb`, "
            "then 7 bytes `aaaaaaaaaaaa`",
        )
        # Of two earlier pages with one content, the first one read is named.
        (_, _, _, row, _) = self.comment_on(
            [receipt("r2", "kept.csv", "a")],
            [receipt("r1", "kept.csv", "a"), receipt("r1", "copy.csv", "a")],
        )
        self.assertEqual(row, moved + there)
        # An earlier page that this run read again is compared at its own address.
        (*_, row) = self.comment_on(
            [receipt("r1", "kept.csv", "b"), receipt("r2", "kept.csv", "a")],
            [receipt("r1", "kept.csv", "a")],
        )
        self.assertEqual(row, moved)

    def test_an_alert_comment_cuts_every_long_value_alike(self):
        longest = refresh._LONGEST_QUOTE
        long = "p" * (longest + 5)
        cut = f"`{'p' * longest}` and 5 more characters"
        longer = f"`{'p' * longest}` and 9 more characters"
        self.assertEqual(
            self.comment_on(
                [
                    {"url": long, "retrieved_at": DAY[1], "error": long},
                    {
                        "url": long + "/new",
                        "retrieved_at": DAY[1],
                        "sha256": "a" * 64,
                        "bytes": 5,
                    },
                ],
                [
                    {
                        "url": long,
                        "retrieved_at": DAY[0],
                        "sha256": "b" * 64,
                        "bytes": 5,
                    },
                    {
                        "url": long + "/old",
                        "retrieved_at": DAY[0],
                        "sha256": "a" * 64,
                        "bytes": 5,
                    },
                ],
                source=long,
                review=[long],
            ),
            [
                f"- {cut}: failed. Last confirmed {DAY[0]}, 1 unconfirmed run.",
                "  - Error: `Changed`",
                f"  - Awaiting review: {cut}",
                "  - Differ from the last confirmed read:",
                f"    - {cut}: 5 bytes `bbbbbbbbbbbb` → could not be read, {cut}",
                "  - Not read at the last confirmation:",
                (
                    f"    - {longer}: 5 bytes `aaaaaaaaaaaa`, the content of {longer} "
                    "at the last confirmation"
                ),
                f"  - Read at the last confirmation, not in this run: {longer}",
            ],
        )
        # A value that is cut keeps the escapes of a JSON string.
        (_, error) = self.comment_on([], [], error='"' * (longest + 2))
        self.assertEqual(
            error, "  - Error: `" + '\\"' * longest + "` and 2 more characters"
        )

    def test_only_the_alert_job_writes_to_issues_and_it_still_fails_the_run(self):
        workflow = Path(__file__).parents[1] / ".github" / "workflows" / "refresh.yml"
        rows = workflow.read_text(encoding="utf-8").split("\n")
        # A comment explains a step and changes nothing that the step does, as
        # long as it stands exactly above the line it explains. Indented
        # otherwise, it can end a block of text or shift every line of it.
        for at, row in enumerate(rows):
            if row.lstrip(" ").startswith("#"):
                below = next(
                    (
                        line
                        for line in rows[at + 1 :]
                        if line.strip() and not line.lstrip(" ").startswith("#")
                    ),
                    row,
                )
                self.assertEqual(
                    row.index("#"), len(below) - len(below.lstrip(" ")), row
                )
        text = "\n".join(row for row in rows if not row.lstrip(" ").startswith("#"))
        public = text.split("\n  private-board:\n")[0]
        others, alert = public.split("\n  alert:\n")

        # Every permission is granted by name, in one of three places. Of
        # those that allow a write, publishing holds one and the alert the other.
        granted = re.findall(r"^ *permissions:(.*)$", text, re.MULTILINE)
        self.assertEqual(granted, [""] * 3)
        self.assertEqual(text.count("permissions"), 3)
        self.assertIn("\npermissions:\n  contents: read\n\nconcurrency:", text)
        self.assertEqual(
            re.findall(r"""^ *["']?([\w-]+)["']?: *write *$""", text, re.MULTILINE),
            ["contents", "issues"],
        )
        publish = others.split("\n  publish:\n")[1]
        self.assertIn("    permissions:\n      contents: write\n    env:", publish)
        self.assertNotIn("secrets", public.lower())
        self.assertEqual(public.count("GH_TOKEN: ${{ github.token }}"), 1)
        self.assertEqual(public.lower().count("token"), 2)
        self.assertEqual(text.count("gh issue comment"), 1)

        # The job runs whenever the collection raised an alert, whatever became
        # of the publication, and nothing lets it pass.
        header, download, comment, fail = alert.split("\n      - ")
        self.assertEqual(
            header.split("\n"),
            [
                "    name: Needs a maintainer",
                "    needs: [collect, publish]",
                "    if: always() && needs.collect.outputs.alerts == 'true'",
                "    runs-on: ubuntu-24.04",
                "    timeout-minutes: 5",
                "    permissions:",
                "      issues: write",
                "    steps:",
            ],
        )
        self.assertEqual(
            fail.rstrip("\n").split("\n"),
            [
                "name: Fail the run so that GitHub sends its notification",
                "        run: |",
                '          echo "::error::A source failed, went stale, or awaits review. See the run summary."',
                "          exit 1",
            ],
        )

        # Only a publishing run of a deployment that names an issue comments,
        # with the text of its own run. Neither step can keep the last one
        # from failing the run, or outlast the job.
        uses, *fetched = download.split("\n")
        self.assertRegex(
            uses, r"\Auses: actions/download-artifact@[0-9a-f]{40} # v[0-9.]+\Z"
        )
        self.assertEqual(publish.count(f"\n      - {uses}\n"), 2)
        self.assertEqual(
            fetched,
            [
                "        id: record",
                "        if: >-",
                "          vars.WSW_ALERT_ISSUE != '' &&",
                "          github.event_name != 'pull_request' && github.ref == 'refs/heads/Dev' && !inputs.dry_run",
                "        continue-on-error: true",
                "        timeout-minutes: 1",
                "        with:",
                "          name: refresh",
                "          path: refreshed",
            ],
        )
        self.assertEqual(
            comment.split("\n"),
            [
                "name: Record the alert on its issue",
                "        if: steps.record.outcome == 'success'",
                "        continue-on-error: true",
                "        timeout-minutes: 1",
                "        env:",
                "          GH_TOKEN: ${{ github.token }}",
                "          ISSUE: ${{ vars.WSW_ALERT_ISSUE }}",
                "        run: |",
                '          test "$GITHUB_REF" = refs/heads/Dev',
                '          case "$ISSUE" in',
                '            "" | *[!0-9]*)',
                '              echo "::warning::WSW_ALERT_ISSUE has to be the number of an issue."',
                "              exit 1",
                "              ;;",
                "          esac",
                "          test -s refreshed/alert.md",
                '          gh issue comment "$ISSUE" --repo "$GITHUB_REPOSITORY" --body-file refreshed/alert.md',
            ],
        )

        # The collecting job describes the alert after it has set its outputs,
        # in a step that can neither stop the publication nor change it.
        collect = others.split("\n  collect:\n")[1].split("\n  publish:\n")[0]
        staged, describe, upload = collect.split("\n      - name: ")[-3:]
        self.assertTrue(staged.startswith("Collect, check the evidence, and stage"))
        # The alert job learns of an alert from an output of this step.
        self.assertIn("      alerts: ${{ steps.refresh.outputs.alerts }}\n", collect)
        self.assertIn("\n        id: refresh\n", staged)
        self.assertTrue(
            staged.endswith(
                "          alerts=$(jq '.alerts != []' refreshed/report.json)\n"
                "          {\n"
                '            echo "revision=$revision"\n'
                '            echo "checksum=$checksum"\n'
                '            echo "alerts=$alerts"\n'
                '          } >> "$GITHUB_OUTPUT"'
            )
        )
        self.assertNotIn("alert", staged.replace("alerts", ""))
        self.assertEqual(
            describe.split("\n"),
            [
                "Describe the alert for its record",
                "        if: steps.refresh.outputs.alerts == 'true'",
                "        continue-on-error: true",
                "        timeout-minutes: 2",
                "        env:",
                "          PYTHONPATH: src",
                "          RUN_URL: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}/attempts/${{ github.run_attempt }}",
                "        run: |",
                "          python - <<'PY'",
                "          import json",
                "          import os",
                "          from pathlib import Path",
                "",
                "          from who_serves_what import refresh",
                "",
                '          report = json.loads(Path("refreshed/report.json").read_text(encoding="utf-8"))',
                "          text = refresh.alert_comment(",
                '              report, refresh.load("refreshed"), run_url=os.environ["RUN_URL"]',
                "          )",
                '          Path("refreshed/alert.md").write_text(text, encoding="utf-8")',
                "          PY",
            ],
        )
        # Every run keeps its artifact, with the text when there is one.
        named, kept, *stored = upload.rstrip("\n").split("\n")
        self.assertEqual(named, "Keep the report and the staged snapshot")
        self.assertRegex(
            kept, r"\A        uses: actions/upload-artifact@[0-9a-f]{40} # v[0-9.]+\Z"
        )
        self.assertEqual(
            stored,
            [
                "        with:",
                "          name: refresh",
                "          path: |",
                "            refreshed/report.json",
                "            refreshed/snapshot.json",
                "            refreshed/publication.json",
                "            refreshed/alert.md",
                "          if-no-files-found: error",
                "          retention-days: 90",
            ],
        )

    def test_an_edited_report_leaves_both_snapshots_as_they_were(self):
        accepted = self.first()
        changed = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED).replace(cw.SECOND, NEW)
        result = self.run_hosts(accepted, 1, pages({cw.GUIDE: changed}))
        before = deepcopy((accepted, result["snapshot"]))
        outcome = result["report"]["sources"]["coreweave"]
        (added,), (removed,) = outcome["added"], outcome["removed"]
        (corrected,) = outcome["corrected"]
        for row in (added, removed, corrected["previous"], corrected["current"]):
            row["value"].clear()
            row["evidence"].clear()
        added["key"].clear()
        corrected["changed"].clear()
        self.assertEqual((accepted, result["snapshot"]), before)

    def test_a_result_altered_after_its_run_is_neither_stored_nor_published(self):
        accepted = self.first()
        added = cw.GUIDE_TEXT.replace(cw.SECOND, cw.SECOND + "\n" + NEW)
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder) / "data"
            result = self.run_hosts(accepted, 1, pages({cw.GUIDE: added}))
            row = result["snapshot"]["data"]["coreweave"]["records"][0]
            del row["value"]["upload_requirements"]
            with self.assertRaises(ValueError):
                refresh.publication(result["snapshot"])
            with self.assertRaises(ValueError):
                refresh.save(result, store)
            self.assertFalse(store.exists())

    def test_a_write_that_fails_leaves_the_stored_snapshot_whole(self):
        corrected = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        first = self.run_hosts()
        second = self.run_hosts(first["snapshot"], 1, pages({cw.GUIDE: corrected}))
        write = Path.write_bytes
        for name in ("report.json", "publication.json", "snapshot.json"):

            def interrupted(path, content, name=name):
                if path.name.startswith(name):
                    write(path, content[: len(content) // 2])
                    raise OSError("No space left on device")
                return write(path, content)

            failing = patch.object(Path, "write_bytes", interrupted)
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                refresh.save(first, root)
                with failing, self.assertRaises(OSError):
                    refresh.save(second, root)
                # Whichever write fails, the snapshot is the one stored before.
                self.assertEqual(refresh.load(root), first["snapshot"])
                self.assertEqual(list(root.rglob("*.partial")), [])
                refresh.save(second, root)
                self.assertEqual(refresh.load(root), second["snapshot"])

    def test_a_time_is_stored_in_utc_and_a_run_cannot_predate_the_accepted_state(self):
        for now in [
            "2026-12-20T06:00:00Z",
            "2026-12-20T01:00:00-05:00",
            "2026-12-20T07:00:00.000000+01:00",
        ]:
            with self.subTest(now=now):
                # One source may be named alone.
                result = refresh.run(sources="coreweave", replay=pages(), now=now)
                self.assertEqual(statuses(result), {"coreweave": "updated"})
                self.assertEqual(result["report"]["checked_at"], DAY[0])
                source = result["snapshot"]["data"]["coreweave"]
                self.assertEqual(source["accepted_at"], DAY[0])
        with self.assertRaises(ValueError) as failure:
            refresh.run(result["snapshot"], replay=pages(), now="2026-12-20T05:59:59Z")
        self.assertEqual(
            str(failure.exception), "The run is dated before the accepted snapshot"
        )

    def test_a_response_nested_too_deeply_fails_its_source(self):
        deep = "The source sent a document nested too deeply"
        saved = [*pages(), {"url": fw.API, "text": "[" * 100000}]
        sources = {"coreweave": None, "fireworks": {"api_key": "key"}}
        result = self.run_hosts(saved=saved, sources=sources)
        self.assertEqual(
            statuses(result), {"coreweave": "updated", "fireworks": "failed"}
        )
        # Whether the parser gives up on the depth or reaches the end of the
        # text depends on the interpreter and the size of its stack.
        self.assertIn(
            result["report"]["sources"]["fireworks"]["error"],
            (deep, "Invalid JSON from Fireworks List Models"),
        )

        def exhausted(**options):
            raise RecursionError

        honest = refresh._SOURCES["fireworks"]
        altered = {"fireworks": honest._replace(collect=exhausted)}
        with patch.dict(refresh._SOURCES, altered):
            result = self.run_hosts(saved=saved, sources=sources)
        self.assertEqual(
            statuses(result), {"coreweave": "updated", "fireworks": "failed"}
        )
        self.assertEqual(result["report"]["sources"]["fireworks"]["error"], deep)
        # The evidence check reads the response again and can run out as well.
        with patch.object(refresh, "_found", side_effect=RecursionError):
            result = self.run_hosts()
        self.assertEqual(
            statuses(result), {"coreweave": "failed", "fireworks": "failed"}
        )
        self.assertEqual(result["report"]["sources"]["coreweave"]["error"], deep)
        self.assertEqual(result["snapshot"]["data"], {})

    def test_an_unexpected_error_ends_the_run_and_accepts_nothing(self):
        def defective():
            raise RuntimeError("A defect in a collector")

        honest = refresh._SOURCES["fireworks"]
        altered = {"fireworks": honest._replace(collect=defective)}
        with patch.dict(refresh._SOURCES, altered), self.assertRaises(RuntimeError):
            self.run_hosts()


class FireworksHistoryTests(unittest.TestCase):
    def series(self, *readings):
        snapshot = None
        reports = []
        for day, reading in enumerate(readings):
            result = refresh.run(
                snapshot, sources="fireworks", now=DAY[day], replay=reading
            )
            snapshot = result["snapshot"]
            reports.append(result["report"])
        return snapshot, reports

    def history(self, snapshot):
        sources = {entry["source"]: entry for entry in refresh.inventory(snapshot)}
        return sources["fireworks"]["runs"]["documentation"]

    def test_a_changed_page_can_stop_several_runs_before_a_fix(self):
        # Two reads stop at the matrix. The remaining pages are still compared
        # with the last time each was actually read, even after a partial run.
        broken = fw.MATRIX_TEXT.replace("Base model", "Deployment")
        stopped = pages({fw.MATRIX: broken})
        recovered = pages({fw.IMPORT: fw.IMPORT_WITH_LIMITS})
        snapshot, reports = self.series(pages(), stopped, stopped, recovered, recovered)
        history = self.history(snapshot)
        self.assertEqual(refresh.fireworks_history(iter(reports)), history)
        self.assertEqual(
            history,
            {
                "since": DAY[0],
                "recorded": 5,
                "compared": 4,
                "changed": 2,
                "page_changes": 3,
                "rejected": 2,
                "stops": [
                    {
                        "first_failed_at": DAY[1],
                        "changed_at_start": [fw.MATRIX + ".md"],
                        "confirmed_at": DAY[3],
                        "recovery_hours": 48.0,
                        "fixed_at": None,
                        "fix_hours": None,
                    }
                ],
            },
        )
        runs = snapshot["health"]["fireworks"]["runs"]
        self.assertEqual(
            [run["documentation"]["changed"] for run in runs],
            [[], [fw.MATRIX + ".md"], [], [fw.MATRIX + ".md", fw.IMPORT + ".md"], []],
        )
        self.assertIn("2 of 4 comparable runs", refresh.summary(reports[-1]))
        fix = "2026-12-21T09:30:00-04:00"
        fixes = {DAY[1].replace("+00:00", "Z"): fix}
        measured = refresh.fireworks_history(reports, fixes=fixes)
        (stop,) = measured["stops"]
        self.assertEqual(list(fixes.values()), [fix])
        self.assertEqual(stop["fixed_at"], "2026-12-21T13:30:00+00:00")
        self.assertEqual(stop["fix_hours"], 7.5)
        self.assertEqual(stop["recovery_hours"], 48.0)
        self.assertEqual(self.history(snapshot), history)
        for invalid in ({DAY[1]: DAY[0]}, {DAY[1]: DAY[4]}, {DAY[2]: fix}):
            with self.subTest(fixes=invalid), self.assertRaises(ValueError):
                refresh.fireworks_history(reports, fixes=invalid)
        with self.assertRaises(ValueError):
            refresh.fireworks_history(reversed(reports))
        with self.assertRaises(ValueError):
            refresh.fireworks_history(reports * 2)

    def test_rechecks_count_once_even_if_the_second_read_reverts(self):
        changed = pages({fw.IMPORT: fw.IMPORT_WITH_LIMITS}, {fw.IMPORT: fw.IMPORT_TEXT})
        snapshot, reports = self.series(pages(), changed, pages())
        history = self.history(snapshot)
        self.assertEqual((history["changed"], history["page_changes"]), (1, 1))
        self.assertEqual(history["rejected"], 1)
        self.assertEqual(history["stops"][0]["first_failed_at"], DAY[1])
        self.assertEqual(history, refresh.fireworks_history(reports))

    def test_outages_api_failures_and_holds_do_not_start_reading_stops(self):
        missed = [{"url": fw.GUIDE + ".md", "error": "unavailable"}]
        lost = pages({fw.MATRIX: fw.SMI + fw.grid(targets=fw.TARGETS[:-1])})
        snapshot, reports = self.series(pages(), missed, lost)
        self.assertEqual(
            [r["sources"]["fireworks"]["status"] for r in reports],
            ["updated", "failed", "held"],
        )
        api = refresh.run(
            snapshot,
            sources={"fireworks": {"api_key": "test-key"}},
            now=DAY[3],
            replay=pages() + [{"url": fw.API, "text": "{}"}],
        )
        self.assertEqual(statuses(api)["fireworks"], "failed")
        reports.append(api["report"])
        reports.append(refresh.run(sources="coreweave", replay=pages())["report"])
        history = self.history(api["snapshot"])
        self.assertEqual(history, refresh.fireworks_history(reports))
        self.assertEqual((history["recorded"], history["compared"]), (4, 2))
        self.assertEqual((history["changed"], history["page_changes"]), (2, 2))
        self.assertEqual((history["rejected"], history["stops"]), (0, []))
        self.assertIsNone(refresh.fireworks_history(reports[-1:]))

    def test_a_stop_spans_an_outage_and_the_start_of_the_record(self):
        broken = pages({fw.MATRIX: fw.MATRIX_TEXT + "\n" + fw.SMI})
        with patch.object(refresh, "_RUNS_RECORDED", 2):
            before, _ = self.series(pages(), broken, broken, [])
            after = refresh.run(before, sources="fireworks", replay=pages(), now=DAY[4])
        pending = self.history(before)
        self.assertEqual((pending["recorded"], pending["since"]), (2, DAY[2]))
        (stop,) = pending["stops"]
        self.assertEqual(stop["first_failed_at"], DAY[1])
        self.assertIsNone(stop["recovery_hours"])
        recovered = self.history(after["snapshot"])
        self.assertEqual(recovered["rejected"], 0)
        self.assertEqual(recovered["stops"][0]["recovery_hours"], 72.0)
        self.assertIsNone(recovered["stops"][0]["changed_at_start"])
        self.assertEqual(recovered["page_changes"], 1)

    def test_old_confirmed_captures_can_start_the_comparison(self):
        previous, _ = self.series(pages())
        old = deepcopy(previous["health"]["fireworks"])
        old.pop("observed")
        old["runs"][0].pop("documentation")
        previous = resealed(previous, health={"fireworks": old})
        original = deepcopy(previous)
        self.assertNotIn("documentation", refresh.inventory(previous)[1]["runs"])
        first = refresh.run(
            previous, sources="fireworks", replay=pages({fw.MATRIX: "?"}), now=DAY[1]
        )
        self.assertEqual(previous, original)
        failed = first["snapshot"]
        current = self.history(failed)
        self.assertEqual(current["since"], DAY[1])
        self.assertEqual((current["compared"], current["changed"]), (1, 1))
        self.assertEqual(failed["health"]["fireworks"]["captures"], old["captures"])
        self.assertEqual(failed["revision"], previous["revision"])
        # A partial read before tracking began left no hashes of its own.
        legacy = deepcopy(failed["health"]["fireworks"])
        legacy.pop("observed")
        legacy["runs"][-1].pop("documentation")
        retry = refresh.run(
            resealed(failed, health={"fireworks": legacy}),
            sources="fireworks",
            replay=pages({fw.MATRIX: "?"}),
            now=DAY[2],
        )
        unmeasured = self.history(retry["snapshot"])
        self.assertEqual((unmeasured["compared"], unmeasured["changed"]), (0, 0))
        self.assertNotIn("0 of 0", refresh.summary(retry["report"]))

    def test_more_than_one_stop_and_a_failure_without_a_page_change(self):
        broken = pages({fw.IMPORT: "?"})
        _, reports = self.series(pages(), broken, pages(), broken, pages())
        # A collector can reject the same page after a change to the reader.
        reports[3]["sources"]["fireworks"]["captures"] = reports[2]["sources"][
            "fireworks"
        ]["captures"]
        history = refresh.fireworks_history(reports, fixes={DAY[1]: DAY[2]})
        first, second = history["stops"]
        self.assertEqual(first["changed_at_start"], [fw.IMPORT + ".md"])
        self.assertEqual(first["fix_hours"], 24.0)
        self.assertEqual(second["changed_at_start"], [])
        self.assertEqual(second["first_failed_at"], DAY[3])
        self.assertIsNone(second["fix_hours"])
        self.assertEqual(second["recovery_hours"], 24.0)


class LiveRefreshTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.unavailable = set()
        stub = patch("urllib.request.OpenerDirector.open", side_effect=self.respond)
        stub.start()
        self.addCleanup(stub.stop)
        pause = patch("time.sleep")
        self.sleep = pause.start()
        self.addCleanup(pause.stop)

    def respond(self, request, *, timeout):
        self.requests.append(request.full_url)
        if len(self.requests) in self.unavailable:
            raise URLError("unavailable")
        text = HOSTS[request.full_url.removesuffix(".md")]
        response = io.BytesIO(text.encode())
        response.status = 200
        return response

    def test_a_change_is_read_again_after_the_wait_and_a_quiet_run_reads_once(self):
        first = refresh.run(sources=["coreweave"], recheck_after=60)
        self.sleep.assert_called_once_with(60)
        self.assertEqual(self.requests, [cw.GUIDE + ".md"] * 2)
        self.assertEqual(statuses(first), {"coreweave": "updated"})
        checked = datetime.fromisoformat(first["report"]["checked_at"])
        self.assertEqual(checked.tzinfo, timezone.utc)

        again = refresh.run(first["snapshot"], sources=["coreweave"], recheck_after=60)
        self.sleep.assert_called_once_with(60)
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(statuses(again), {"coreweave": "current"})
        self.assertEqual(again["snapshot"]["data"], first["snapshot"]["data"])
        self.assertFalse(again["report"]["changed"])

    def test_a_read_that_fails_is_saved_so_a_replay_fails_at_the_same_read(self):
        self.unavailable = {2}
        live = refresh.run(sources="coreweave", now=DAY[0])
        outcome = live["report"]["sources"]["coreweave"]
        error = f"Could not read {cw.GUIDE}.md"
        self.assertEqual((outcome["status"], outcome["error"]), ("failed", error))
        page, failure = outcome["captures"]
        self.assertEqual(page["sha256"], _sources.digest(cw.GUIDE_TEXT))
        self.assertEqual(
            failure,
            {
                "url": cw.GUIDE + ".md",
                "retrieved_at": failure["retrieved_at"],
                "error": error,
            },
        )
        self.assertEqual(live["snapshot"]["data"], {})
        self.assertEqual(live["snapshot"]["health"]["coreweave"]["captures"], [])
        with tempfile.TemporaryDirectory() as folder:
            refresh.save(live, folder)
            saved = refresh.captured(folder)
        self.assertEqual(
            [("text" in capture, "error" in capture) for capture in saved],
            [(True, False), (False, True)],
        )
        # Preserve the reason the second read failed.
        self.assertEqual(
            refresh.run(sources="coreweave", replay=saved, now=DAY[0]), live
        )
        self.assertEqual(len(self.requests), 2)

    def test_a_request_that_cannot_succeed_is_refused_before_any_read(self):
        spaced_key = {"api_key": "two words"}
        spaced = {"coreweave": None, "artificial_analysis": spaced_key}
        for arguments, error in [
            ({"sources": {"coreweave": {"api_key": "unexpected"}}}, ValueError),
            ({"sources": ["coreweave", "artificial_analysis"]}, ValueError),
            ({"sources": spaced}, ValueError),
            ({"sources": ["coreweave", "elsewhere"]}, ValueError),
            ({"stale_after": 2}, TypeError),
            ({"now": "today"}, ValueError),
            ({"sources": {"coreweave": None, "fireworks": spaced_key}}, ValueError),
            ({"recheck_after": -1}, ValueError),
            ({"recheck_after": float("nan")}, ValueError),
            ({"recheck_after": float("inf")}, ValueError),
            ({"recheck_after": 86401}, ValueError),
            ({"approved": [None, "0" * 16]}, TypeError),
            (
                {"sources": MappingProxyType({"coreweave": {"api_key": "unexpected"}})},
                ValueError,
            ),
            ({"recheck_after": "60"}, TypeError),
            ({"recheck_after": True}, TypeError),
            ({"now": "0001-01-01T00:00:00+23:59"}, ValueError),
            ({"now": "9999-12-31T23:59:59-23:59"}, ValueError),
        ]:
            with self.subTest(arguments=arguments):
                with self.assertRaises(error) as failure:
                    refresh.run(**arguments)
                # A message never repeats an option, which may be a key.
                self.assertNotIn("two words", str(failure.exception))
                self.assertNotIn("unexpected", str(failure.exception))
        self.assertEqual(self.requests, [])


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = refresh.run(replay=pages(), now=DAY[0])["snapshot"]
        self.body = json.dumps(refresh.publication(self.snapshot))
        self.url = refresh.PUBLISHED_URL
        self.earlier = []
        stub = patch("urllib.request.OpenerDirector.open", side_effect=self.respond)
        stub.start()
        self.addCleanup(stub.stop)

    def respond(self, request, *, timeout):
        self.assertEqual(request.full_url, self.url)
        self.assertFalse(request.has_header("Authorization"))
        body = self.earlier.pop(0) if self.earlier else self.body
        response = io.BytesIO(body.encode())
        response.status = 200
        return response

    def test_readers_receive_the_expected_revision(self):
        revision = self.snapshot["revision"]
        received = refresh.published(revision=revision)
        self.assertEqual(received, refresh.publication(self.snapshot))
        self.assertEqual(received["withheld"], {})
        self.assertEqual(refresh.published()["revision"], revision)
        self.assertEqual(refresh.reports(received), refresh.reports(self.snapshot))
        # A published snapshot is also the accepted state for the next run.
        result = refresh.run(received, replay=pages(), now=DAY[1])
        self.assertFalse(result["report"]["changed"])
        self.url = "https://example.org/pinned/snapshot.json"
        self.assertEqual(refresh.published(self.url, revision=revision), received)

    def test_a_cache_that_lags_is_given_time_to_catch_up(self):
        corrected = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        later = refresh.run(
            self.snapshot, replay=pages({cw.GUIDE: corrected}), now=DAY[1]
        )["snapshot"]
        stale, self.body = self.body, json.dumps(refresh.publication(later))
        clock = [100.0]

        def advance(seconds):
            clock[0] += seconds

        waiting = patch("time.sleep", side_effect=advance)
        with patch("time.monotonic", lambda: clock[0]), waiting as pause:
            self.earlier = [stale, stale]
            received = refresh.published(revision=later["revision"], wait=600)
            self.assertEqual(received["revision"], later["revision"])
            self.assertEqual([call.args for call in pause.call_args_list], [(30,)] * 2)

            # A copy that never arrives is reported once the wait is over.
            pause.reset_mock()
            self.earlier = [stale] * 5
            with self.assertRaises(CollectionError) as failure:
                refresh.published(revision=later["revision"], wait=45)
            self.assertEqual(
                [call.args for call in pause.call_args_list], [(30,), (15,)]
            )
            self.assertIn("Expected revision", str(failure.exception))
            self.assertEqual(len(self.earlier), 2)

            pause.reset_mock()
            self.earlier = [stale]
            with self.assertRaises(CollectionError):
                refresh.published(revision=later["revision"])
            pause.assert_not_called()

    def test_a_publication_mismatch_is_reported(self):
        revision = self.snapshot["revision"]
        with self.assertRaises(CollectionError) as failure:
            refresh.published(revision="0" * 64)
        self.assertEqual(
            str(failure.exception),
            f"Expected revision {'0' * 64} and received {revision}",
        )
        original = self.body
        self.assertIn('"max_rank": 12', original)
        self.assertIn('"failures": 0', original)
        document = json.loads(original)
        # NaN is not JSON, so a copy that holds one is refused with its hash intact.
        tainted = {k: v for k, v in document.items() if k != "checksum"}
        tainted["note"] = float("nan")
        canonical = json.dumps(
            tainted, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        not_a_number = json.dumps({**tainted, "checksum": _sources.digest(canonical)})
        for body in [
            # The state of a source, an added part, and a missing checksum
            # each make a different copy, whatever the data says.
            original.replace('"failures": 0', '"failures": 3'),
            json.dumps({**document, "note": "added"}),
            json.dumps({**document, "withheld": {"coreweave": "No reason."}}),
            json.dumps({k: v for k, v in document.items() if k != "checksum"}),
            original.replace('"max_rank": 12', '"max_rank": 13'),
            original.replace(revision, "0" * 64),
            original.replace('"format": 1', '"format": 2'),
            original[: len(original) // 2],
            json.dumps({"revision": revision}),
            json.dumps(
                {k: v for k, v in json.loads(original).items() if k != "health"}
            ),
            json.dumps([1, 2]),
            "[" * 100000,
            "[" * 100000 + "]" * 100000,
            "<html>Not found</html>",
            json.dumps(refresh._sealed({**document, "format": 2})),
            json.dumps(refresh._sealed({**document, "format": True})),
            not_a_number,
        ]:
            with self.subTest(body=body[:40]), self.assertRaises(CollectionError):
                self.body = body
                refresh.published(revision=revision)

    def test_a_copy_too_deep_to_check_is_refused_like_any_damaged_copy(self):
        document = json.loads(self.body)
        self.assertNotIn("note", document)
        marked = json.dumps({**document, "note": 0})
        # A copy can be shallow enough to parse and still too deep to hash.
        # Where that happens depends on the interpreter and its stack.
        for depth in range(900, 1000):
            with self.subTest(depth=depth), self.assertRaises(CollectionError):
                nested = "[" * depth + "]" * depth
                self.body = marked.replace('"note": 0', f'"note": {nested}')
                refresh.published()
        self.body = json.dumps(document)
        with patch.object(refresh, "_revision", side_effect=RecursionError):
            with self.assertRaises(CollectionError):
                refresh.published()
            with self.assertRaises(ValueError):
                refresh.run(self.snapshot, replay=[], now=DAY[1])

    def test_a_copy_with_the_same_data_and_an_earlier_state_fails_its_checksum(self):
        later = refresh.run(self.snapshot, replay=pages(), now=DAY[1])["snapshot"]
        expected, earlier = refresh.publication(later), json.loads(self.body)
        self.assertEqual(expected["revision"], earlier["revision"])
        self.assertNotEqual(expected["checksum"], earlier["checksum"])
        # The revision alone cannot tell yesterday's copy from today's.
        self.assertEqual(refresh.published(revision=expected["revision"]), earlier)
        with self.assertRaises(CollectionError) as failure:
            refresh.published(checksum=expected["checksum"])
        self.assertEqual(
            str(failure.exception),
            f"Expected checksum {expected['checksum']} "
            f"and received {earlier['checksum']}",
        )
        self.earlier, self.body = [self.body], json.dumps(expected)
        with patch("time.sleep") as pause:
            received = refresh.published(
                revision=expected["revision"], checksum=expected["checksum"], wait=60
            )
        pause.assert_called_once()
        self.assertEqual(received, expected)

    def test_sources_whose_terms_bar_redistribution_are_withheld(self):
        result = refresh.run(
            self.snapshot,
            sources=KEY,
            replay=scores(aa.board([aa.FORGE, aa.ANVIL])),
            now=DAY[1],
        )
        snapshot = result["snapshot"]
        self.assertEqual(
            set(snapshot["data"]), {"coreweave", "fireworks", "artificial_analysis"}
        )
        public = refresh.publication(snapshot)
        self.assertEqual(set(public["data"]), {"coreweave", "fireworks"})
        self.assertEqual(set(public["health"]), {"coreweave", "fireworks"})
        self.assertEqual(list(public["withheld"]), ["artificial_analysis"])
        self.assertIn("Data Platform Terms", public["withheld"]["artificial_analysis"])
        self.assertNotIn("Forge", json.dumps(public))
        self.assertEqual(public["revision"], self.snapshot["revision"])
        self.body = json.dumps(public)
        self.assertEqual(refresh.published(revision=public["revision"]), public)
        with tempfile.TemporaryDirectory() as folder:
            refresh.save(result, folder)
            stored = (Path(folder) / "publication.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(stored), public)
        # A withheld source that has only failed so far has a state and no data.
        failed = refresh.run(
            self.snapshot,
            sources=KEY,
            replay=scores({"error": "Rate limit exceeded"}),
            now=DAY[1],
        )["snapshot"]
        self.assertNotIn("artificial_analysis", failed["data"])
        self.assertEqual(failed["health"]["artificial_analysis"]["status"], "failed")
        public = refresh.publication(failed)
        self.assertEqual(set(public["health"]), {"coreweave", "fireworks"})
        self.assertEqual(list(public["withheld"]), ["artificial_analysis"])
        self.assertNotIn("coding agent board", json.dumps(public))
        # A snapshot from another version can hold a source this one does not know.
        unknown = resealed(
            snapshot,
            data={"elsewhere": snapshot["data"]["coreweave"]},
            health={"elsewhere": snapshot["health"]["coreweave"]},
        )
        self.assertEqual(
            refresh.publication(unknown)["withheld"]["elsewhere"], "Unknown source."
        )


# The bundled tables can be refreshed after the dates of the host fixtures.
_LAST_READING = max(
    datetime.fromisoformat(state["checked_at"])
    for state in refresh.bundled()["health"].values()
)
_FIRST_RUN = (_LAST_READING + timedelta(days=1)).isoformat()
_NEXT_RUN = (_LAST_READING + timedelta(days=2)).isoformat()


class DailyRefreshTests(unittest.TestCase):
    """Start with a host-only publication and replay a daily run offline."""

    def readings(self, card=None, *later):
        return [
            *pages(),
            *tables.saved(
                card or tables.card(), tables.launch(), tables.labels(), *later
            ),
        ]

    def test_published_snapshot_example_uses_the_card_when_it_is_available(self):
        readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
        section = readme.split("\n### Read the published snapshot\n", 1)[1]
        example = section.split("```python\n", 1)[1].split("```", 1)[0]
        hosts = refresh.run(now=_FIRST_RUN, replay=pages())["snapshot"]
        daily = refresh.daily(hosts, now=_NEXT_RUN, replay=self.readings())
        combined = daily["snapshot"]
        for snapshot, expected in [(hosts, refresh.bundled()), (combined, combined)]:
            with self.subTest(sources=list(snapshot["data"])):
                body = json.dumps(refresh.publication(snapshot))
                scope = {}
                with patch.object(refresh, "read", return_value=body):
                    exec(example, scope)  # noqa: S102 - test the checked-in example
                card = expected["data"]["qwen_card"]["editions"][0]
                self.assertEqual(scope["board"]["source_url"], card["source_url"])

    def test_upgrade_checks_the_shipped_reading_and_preserves_both_revisions(self):
        old = refresh.run(now=_FIRST_RUN, replay=pages())["snapshot"]
        previous = refresh.publication(old)
        shipped = refresh.bundled()
        result = refresh.daily(previous, now=_NEXT_RUN, replay=self.readings())
        self.assertEqual(
            statuses(result),
            {
                "coreweave": "current",
                "fireworks": "current",
                "qwen_card": "updated",
                "openai_launch": "updated",
                "xstest_labels": "updated",
            },
        )
        self.assertEqual(result["report"]["previous_revision"], previous["revision"])
        self.assertEqual(result["report"]["alerts"], [])
        self.assertEqual(previous, refresh.publication(old))
        self.assertEqual(refresh.bundled(), shipped)
        data = result["snapshot"]["data"]
        self.assertEqual(data["coreweave"], old["data"]["coreweave"])
        old_rows = shipped["data"]["qwen_card"]["records"]
        for before, after in zip(old_rows, data["qwen_card"]["records"], strict=True):
            self.assertEqual(after["key"], before["key"])
            self.assertEqual(after["history"][-1]["evidence"], before["evidence"])
            self.assertEqual(after["history"][-1]["value"], before["value"])
        self.assertEqual(len(refresh.outcomes(result["snapshot"])), 2)
        self.assertEqual(len(refresh.evaluations(result["snapshot"])), 5)
        self.assertEqual(set(data), set(statuses(result)))
        self.assertNotIn(aa.API, json.dumps(result))
        self.assertNotIn(
            tables.CAPTURE.replace("github.com", "raw.githubusercontent.com"),
            json.dumps(result),
        )

    def test_failed_first_check_retains_the_bundled_table_and_confirmation_date(self):
        shipped = refresh.bundled()
        result = refresh.daily(
            now=_NEXT_RUN, replay=self.readings(tables.card(text="moved"))
        )
        self.assertEqual(statuses(result)["qwen_card"], "failed")
        (alert,) = result["report"]["alerts"]
        self.assertEqual(
            alert["confirmed_at"], shipped["health"]["qwen_card"]["confirmed_at"]
        )
        self.assertEqual(
            result["snapshot"]["data"]["qwen_card"], shipped["data"]["qwen_card"]
        )
        self.assertIsNone(result["report"]["previous_revision"])

    def test_publish_and_read_back_a_correction_without_touching_the_bundle(self):
        first = refresh.daily(now=_FIRST_RUN, replay=self.readings())
        corrected = tables.card(["60.5", *tables.CARD_SCORES[1:]], commit=tables.LATER)
        saved = self.readings(corrected)
        before = refresh.publication(first["snapshot"])
        result = refresh.daily(before, now=_NEXT_RUN, replay=saved)
        self.assertTrue(result["report"]["changed"])
        (change,) = result["report"]["sources"]["qwen_card"]["corrected"]
        self.assertEqual(change["changed"], {"score": ["41.5", "60.5"]})
        with tempfile.TemporaryDirectory() as root:
            refresh.save(result, root)
            body = (Path(root) / "publication.json").read_text(encoding="utf-8")
            expected = refresh.publication(result["snapshot"])
            with patch.object(refresh, "read", return_value=body):
                after = refresh.published(
                    revision=expected["revision"], checksum=expected["checksum"]
                )
            replay = refresh.captured(root)
            self.assertEqual(
                refresh.daily(before, now=_NEXT_RUN, replay=replay), result
            )
        leaders = []
        for snapshot in (before, after):
            board = rankings.leaderboard(
                "terminal", version="2.1", evaluations=refresh.evaluations(snapshot)
            )
            leaders.append(board["ranked"][0]["model_version"])
        self.assertEqual(leaders, ["Muse Glimmer-30B", "Qwen/Qwen3.8-27B"])
        again = refresh.daily(after, now=_NEXT_RUN, replay=saved)
        self.assertFalse(again["report"]["changed"])
        self.assertEqual(again["snapshot"]["data"], after["data"])

    def test_second_read_cannot_contradict_an_unchanged_score(self):
        first = refresh.daily(now=_FIRST_RUN, replay=self.readings())["snapshot"]
        changed = ["60.5", *tables.CARD_SCORES[1:]]
        other = [*changed[:-1], "95"]
        result = refresh.daily(
            first,
            now=_NEXT_RUN,
            replay=self.readings(tables.card(changed), tables.card(other)),
        )
        self.assertEqual(statuses(result)["qwen_card"], "failed")
        self.assertEqual(first["data"], result["snapshot"]["data"])

    def test_no_private_data_or_damaged_snapshot_can_seed_a_public_run(self):
        snapshot = refresh.bundled()
        broken = {**snapshot, "checksum": "broken"}
        private = refresh.run(
            sources=KEY, now=DAY[4], replay=scores(aa.board([aa.FORGE]))
        )["snapshot"]
        with patch.object(_sources, "_fetch", side_effect=AssertionError):
            for state in (broken, private, snapshot):
                with (
                    self.subTest(names=state["health"].keys()),
                    self.assertRaises(ValueError),
                ):
                    refresh.daily(state)


class PrivateBoardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "board"

    def update(self, *boards, day=0, **options):
        return refresh.private_board(
            self.root,
            api_key="test-key",
            now=DAY[day],
            replay=scores(*boards),
            **options,
        )

    def test_a_private_run_reads_back_its_own_data_without_publishing_any_scores(self):
        board = aa.board([aa.FORGE, aa.ANVIL])
        with self.assertRaises(ValueError):
            self.update(board)
        dry = self.update(board, dry_run=True)
        self.assertFalse(self.root.exists())
        self.assertEqual(len(dry["sources"]["artificial_analysis"]["added"]), 8)
        report = self.update(board, first_publication=True)
        state = refresh.load(self.root)
        self.assertEqual(state["revision"], report["revision"])
        self.assertEqual(report["alerts"], [])
        self.assertEqual(list(state["data"]), ["artificial_analysis"])
        self.assertEqual(len(refresh.evaluations(state)), 4)
        self.assertEqual(len(refresh.captured(self.root)), 2)
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn("test-key", path.read_text(encoding="utf-8"))
        public = json.loads(
            (self.root / "publication.json").read_text(encoding="utf-8")
        )
        self.assertEqual(public["data"], {})
        self.assertEqual(public["health"], {})
        self.assertNotIn("Forge", json.dumps(public))
        newer = aa.board([aa.FORGE, aa.ANVIL], version="2.2")
        proposed = self.update(newer, day=1, dry_run=True)
        self.assertEqual(refresh.load(self.root), state)
        waiting = self.update(newer, day=1)
        self.assertEqual(waiting["review"], proposed["review"])
        self.assertEqual(refresh.load(self.root)["data"], state["data"])
        accepted = self.update(
            newer, day=2, approved=[item["id"] for item in waiting["review"]]
        )
        self.assertTrue(accepted["changed"])
        latest = refresh.load(self.root)
        failed = self.update({"error": "unavailable"}, day=5)
        self.assertTrue(failed["alerts"][0]["stale"])
        self.assertEqual(failed["alerts"][0]["confirmed_at"], DAY[2])
        self.assertEqual(refresh.load(self.root)["data"], latest["data"])

    def test_a_bad_first_read_or_another_sources_directory_cannot_start_the_board(self):
        with self.assertRaises(CollectionError):
            self.update({"error": "unavailable"}, first_publication=True)
        self.assertFalse(self.root.exists())
        other = refresh.run(now=DAY[0], replay=pages())
        refresh.save(other, self.root)
        with self.assertRaises(ValueError):
            self.update(aa.board([aa.FORGE]), first_publication=True)
        self.assertEqual(refresh.load(self.root), other["snapshot"])

    def test_a_corrupt_staged_copy_leaves_the_accepted_snapshot_whole(self):
        board = aa.board([aa.FORGE])
        self.update(board, first_publication=True)
        accepted = refresh.load(self.root)
        write = Path.write_bytes

        def damaged(path, data):
            return write(path, b"{}" if path.name == "snapshot.json.partial" else data)

        with patch.object(Path, "write_bytes", damaged), self.assertRaises(OSError):
            self.update(aa.board([aa.FORGE, aa.ANVIL]), day=1)
        self.assertEqual(refresh.load(self.root), accepted)

    def test_a_mixed_index_cannot_start_or_replace_a_private_snapshot(self):
        other = deepcopy(aa.ANVIL)
        other["evaluations"][1]["name"] = "Terminal-Bench 4.2"
        mixed = aa.board([aa.FORGE, other])
        with self.assertRaises(CollectionError):
            self.update(mixed, first_publication=True)
        self.assertFalse(self.root.exists())
        self.update(aa.board([aa.FORGE, aa.ANVIL]), first_publication=True)
        accepted = refresh.load(self.root)
        report = self.update(mixed, day=1)
        (alert,) = report["alerts"]
        self.assertEqual((alert["status"], alert["confirmed_at"]), ("failed", DAY[0]))
        self.assertEqual(refresh.load(self.root)["data"], accepted["data"])

    def test_the_readback_checks_the_whole_copy_even_when_the_scores_are_unchanged(
        self,
    ):
        board = aa.board([aa.FORGE])
        self.update(board, first_publication=True)
        accepted = refresh.load(self.root)
        with (
            patch.object(refresh, "load", return_value=accepted),
            self.assertRaises(CollectionError),
        ):
            self.update(board, day=1)

    def test_only_a_private_deployment_can_run_the_job_and_it_uploads_nothing(self):
        workflow = Path(__file__).parents[1] / ".github" / "workflows" / "refresh.yml"
        public, job = workflow.read_text(encoding="utf-8").split("\n  private-board:\n")
        self.assertNotIn("ARTIFICIAL_ANALYSIS_API_KEY", public)
        self.assertIn("github.event.repository.visibility == 'private'", job)
        self.assertIn("github.event_name != 'pull_request'", job)
        self.assertIn("github.ref == 'refs/heads/Dev'", job)
        self.assertIn("vars.WSW_PRIVATE_BOARD_RUNNER != ''", job)
        self.assertIn("vars.WSW_PRIVATE_BOARD_RUNNER == ''", public)
        self.assertIn("github.event.repository.visibility != 'private'", public)
        self.assertIn("${{ vars.WSW_PRIVATE_BOARD_RUNNER }}", job)
        self.assertIn("secrets.ARTIFICIAL_ANALYSIS_API_KEY", job)
        self.assertIn(
            "fromJSON(vars.WSW_PRIVATE_BOARD_SOURCES || '[\"artificial_analysis\"]')",
            job,
        )
        self.assertIn("AA_SOURCE: ${{ matrix.source }}", job)
        self.assertIn('source = os.environ["AA_SOURCE"]', job)
        self.assertIn("state / source,", job)
        self.assertIn("source=source,", job)
        self.assertIn('report["sources"][source]', job)
        self.assertIn("fail-fast: false", job)
        self.assertNotIn("refresh.summary(", job)
        self.assertIn("refresh.private_board(", job)
        self.assertNotIn("upload-artifact", job)
        self.assertNotIn("git push", job)

    def test_a_private_schedule_on_the_wrong_branch_reaches_the_hosted_check(self):
        workflow = Path(__file__).parents[1] / ".github" / "workflows" / "refresh.yml"
        collect = workflow.read_text(encoding="utf-8").split("\n  collect:\n")[1]
        condition, steps = collect.split("runs-on: ubuntu-24.04", 1)
        self.assertIn(
            "(github.event_name == 'schedule' && github.ref != 'refs/heads/Dev')",
            condition,
        )
        before_checkout = steps.split("uses: actions/checkout@", 1)[0]
        self.assertIn('if [ "$GITHUB_REF" != "refs/heads/Dev" ]', before_checkout)
        self.assertIn("exit 1", before_checkout)


class ModelRefreshTests(unittest.TestCase):
    def run_models(self, previous, *readings, **options):
        return refresh.run(
            previous,
            sources={MODELS: {"api_key": "test-key"}},
            replay=[{"url": aa.MODELS, "text": json.dumps(r)} for r in readings],
            **options,
        )

    def test_recheck_preserves_evidence_and_updates_the_leader_without_publication(
        self,
    ):
        first = aa.models([aa.FLASH], total=2)
        last = aa.models([aa.SMALL], page=2, total=2)
        result = self.run_models(None, first, last, first, last, now=DAY[0])
        snapshot = result["snapshot"]
        self.assertEqual(statuses(result), {MODELS: "updated"})
        self.assertNotIn("test-key", json.dumps(result))
        self.assertEqual(set(snapshot["data"]), {MODELS})
        rows = snapshot["data"][MODELS]["records"]
        entry = next(r for r in rows if r["key"][-1] == aa.SMALL["id"])
        (evidence,) = entry["evidence"]
        self.assertEqual(evidence["quote"], "41")
        self.assertEqual(
            evidence["location"],
            {"page": 2, "pointer": f"/data/0/evaluations/{aa.INDEX}"},
        )
        self.assertEqual(json.loads(result["bodies"][evidence["sha256"]]), last)
        self.assertEqual(entry["basis"], "reported")
        self.assertNotIn("derivation", entry)
        public = refresh.publication(snapshot)
        self.assertEqual(list(public["withheld"]), [MODELS])
        self.assertEqual((public["data"], public["health"]), ({}, {}))
        self.assertNotIn(aa.SMALL["name"], json.dumps(public))
        with self.assertRaises(ValueError):
            refresh.daily(snapshot, replay=[])

        moved = aa.models([aa.SMALL, aa.FLASH])
        check = self.run_models(snapshot, moved, now=DAY[1])
        self.assertEqual(statuses(check), {MODELS: "current"})
        self.assertEqual(check["snapshot"]["data"], snapshot["data"])
        new = dict(aa.SMALL, evaluations={aa.INDEX: 51})
        corrected = aa.models([new, aa.FLASH, aa.model("new", "New", "Lab", 49)])
        for readings in ((corrected,), (corrected, moved)):
            failure = self.run_models(snapshot, *readings, now=DAY[2])
            self.assertEqual(statuses(failure), {MODELS: "failed"})
            self.assertEqual(failure["snapshot"]["data"], snapshot["data"])
        update = self.run_models(snapshot, corrected, corrected, now=DAY[2])
        updated = update["snapshot"]
        self.assertEqual(statuses(update), {MODELS: "updated"})
        (change,) = update["report"]["sources"][MODELS]["corrected"]
        self.assertEqual(change["changed"], {"score": ["41", "51"]})
        self.assertEqual(change["previous"]["evidence"], [evidence])
        self.assertEqual(change["current"]["evidence"][0]["quote"], "51")
        (evaluation,) = refresh.evaluations(updated)
        self.assertEqual(len(evaluation.results), 3)
        best = rankings.leaderboard(
            view="index", scope="general", evaluations=[evaluation]
        )["ranked"][0]
        self.assertEqual((best["model_version"], best["score"]), (aa.SMALL["name"], 51))
        small = next(
            r for r in evaluation.results if r.model_version == aa.SMALL["name"]
        )
        self.assertEqual(
            small.base_ids,
            (("Fireworks", "accounts/fireworks/models/inkling-2-small"),),
        )

    def test_a_null_creator_can_be_verified_and_a_later_attribution_needs_review(self):
        unknown = aa.models([dict(aa.FLASH, model_creator=None)])
        first = self.run_models(None, unknown, unknown, now=DAY[0])
        self.assertEqual(statuses(first), {MODELS: "updated"})
        saved = first["snapshot"]
        (index,) = refresh.evaluations(saved)
        self.assertEqual(index.results[0].base_ids, ())
        known = aa.models([aa.FLASH])
        held = self.run_models(saved, known, now=DAY[1])
        self.assertEqual(statuses(held), {MODELS: "held"})
        (item,) = held["report"]["review"]
        self.assertEqual(item["reason"], "configuration_changed")
        self.assertEqual(held["snapshot"]["data"], saved["data"])
        approved = self.run_models(
            held["snapshot"], known, known, approved=[item["id"]], now=DAY[2]
        )
        self.assertEqual(statuses(approved), {MODELS: "updated"})
        (updated,) = refresh.evaluations(approved["snapshot"])
        self.assertEqual(
            updated.results[0].base_ids,
            (("Fireworks", "accounts/fireworks/models/deepseek-v4p1-flash-1214"),),
        )

    def test_missing_scores_identity_changes_and_new_editions_wait_for_review(self):
        board = aa.models([aa.FLASH, aa.SMALL])
        saved = self.run_models(None, board, board, now=DAY[0])["snapshot"]
        for fields, reason in (
            ({"id": "other"}, "identity_changed"),
            ({"name": "Another release"}, "relabelled"),
            ({"slug": "other"}, "configuration_changed"),
            ({"model_creator": aa.SMALL["model_creator"]}, "configuration_changed"),
            ({"model_creator": None}, "configuration_changed"),
            ({"release_date": "2026-12-15"}, "configuration_changed"),
            ({"evaluations": {aa.INDEX: None}}, "missing_score"),
        ):
            with self.subTest(fields=fields):
                changed = aa.models([{**aa.FLASH, **fields}, aa.SMALL])
                held = self.run_models(saved, changed, now=DAY[1])
                self.assertEqual(statuses(held), {MODELS: "held"})
                self.assertIn(reason, {r["reason"] for r in held["report"]["review"]})
                self.assertEqual(held["snapshot"]["data"], saved["data"])
        later = aa.models([aa.SMALL], version=6)
        held = self.run_models(saved, later, now=DAY[1])
        review = held["report"]["review"]
        self.assertEqual(
            {r["reason"] for r in review}, {"new_edition", "retired_edition"}
        )
        approved = self.run_models(
            saved, later, later, approved=[r["id"] for r in review], now=DAY[2]
        )
        data = refresh.evaluations(approved["snapshot"])
        self.assertEqual(
            {r.version: len(r.results) for r in data}, {"5.1": 2, "6.0": 1}
        )
        self.assertEqual(
            rankings.catalog(view="index", evaluations=data)["general"],
            {"AA Intelligence Index": ["5.1", "6.0"]},
        )

    def test_an_equal_value_from_another_metric_release_or_edition_fails(self):
        board = aa.models([aa.FLASH, dict(aa.SMALL, evaluations={aa.INDEX: 48})])
        source = refresh._SOURCES[MODELS]
        for wrong in ("edition", "metric", "name", "creator", "row", "page", "base"):

            def misread(wrong=wrong, **options):
                report = artificial_analysis.collect_models(**options)
                index = report["comparisons"][0]
                row = index["results"][0]
                place = row["evidence"]
                if wrong == "edition":
                    index["version"] = "5.1.1"
                elif wrong == "metric":
                    place["pointer"] = (
                        "/data/0/evaluations/artificial_analysis_coding_index"
                    )
                    row["score"] = "79"
                elif wrong == "name":
                    row["model_version"] = aa.SMALL["name"]
                elif wrong == "creator":
                    row["details"]["creator_id"] = "wrong"
                elif wrong == "row":
                    place["pointer"] = place["pointer"].replace("/0/", "/1/")
                elif wrong == "page":
                    place["page"] = 2
                else:
                    row["base_ids"] = []
                return report

            with (
                self.subTest(wrong=wrong),
                patch.dict(
                    refresh._SOURCES, {MODELS: source._replace(collect=misread)}
                ),
            ):
                result = self.run_models(None, board, board)
                self.assertEqual(statuses(result), {MODELS: "failed"})
                self.assertIn(
                    "No captured evidence", result["report"]["sources"][MODELS]["error"]
                )

    def test_private_histories_do_not_mix_free_and_paid_boards(self):
        with tempfile.TemporaryDirectory() as parent:
            folder = Path(parent) / "models"
            board = aa.models([aa.FLASH])
            replay = [{"url": aa.MODELS, "text": json.dumps(board)}] * 2
            options = {"api_key": "test-key", "replay": replay, "source": MODELS}
            preview = refresh.private_board(folder, dry_run=True, **options)
            self.assertFalse(preview["alerts"])
            self.assertFalse(folder.exists())
            mask = os.umask(0o022)
            try:
                refresh.private_board(folder, first_publication=True, **options)
            finally:
                os.umask(mask)
            if os.name == "posix":
                self.assertEqual(folder.stat().st_mode & 0o077, 0)
            saved = refresh.load(folder)
            self.assertEqual(set(saved["data"]), {MODELS})
            self.assertNotIn("test-key", json.dumps(saved))
            for source in (
                "artificial_analysis",
                "fireworks",
                "openai_launch",
                "unknown",
            ):
                with self.subTest(source=source), self.assertRaises(ValueError):
                    refresh.private_board(
                        folder, api_key="test-key", source=source, replay=[]
                    )
            self.assertEqual(refresh.load(folder), saved)


class ScoreRefreshTests(unittest.TestCase):
    def run_scores(self, accepted, day, *boards, **options):
        return refresh.run(
            accepted, sources=KEY, replay=scores(*boards), now=DAY[day], **options
        )

    def first(self):
        return self.run_scores(None, 0, aa.board([aa.FORGE, aa.ANVIL]))["snapshot"]

    def outcome(self, result):
        return result["report"]["sources"]["artificial_analysis"]

    def ranking(self, snapshot, **filters):
        board = rankings.leaderboard(
            view=filters.pop("view", "index"),
            evaluations=refresh.evaluations(snapshot),
            **filters,
        )
        rows = [
            (row["position"], row["agent"], row["score"]) for row in board["ranked"]
        ]
        return rows, board

    def test_a_board_without_a_named_model_has_nothing_to_accept(self):
        nameless = aa.board([{**aa.FORGE, "model": None, "model_label": None}])
        report = self.run_scores(None, 0, nameless)["report"]
        (item,) = report["review"]
        self.assertEqual(item["reason"], "unidentified_model")
        self.assertIn("unidentified_model", refresh.summary(report))
        result = self.run_scores(None, 0, nameless, approved=item["id"])
        self.assertEqual(self.outcome(result)["status"], "current")
        self.assertEqual(result["snapshot"]["data"], {})

    def test_each_score_keeps_its_location_basis_and_inputs(self):
        result = self.run_scores(None, 0, aa.board([aa.FORGE, aa.ANVIL]))
        snapshot = result["snapshot"]
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertNotIn("test-key", json.dumps(result))
        source = snapshot["data"]["artificial_analysis"]
        self.assertEqual(
            [edition["key"] for edition in source["editions"]],
            [
                [
                    "agent",
                    "codebase-qa",
                    "SWE-Atlas-QnA-AA",
                    "AA Coding Agent Index 2.1",
                ],
                ["agent", "patches", "FrontierCode-AA", "2.0"],
                ["agent", "terminal", "Terminal-Bench", "4.1"],
                ["index", "coding", "AA Coding Agent Index", "2.1"],
            ],
        )
        body = json.dumps(aa.board([aa.FORGE, aa.ANVIL]))
        records = {tuple(r["key"][1:]): r for r in source["records"]}
        measured = records["agent", "terminal", "Terminal-Bench", "4.1", "b2"]
        self.assertEqual(measured["basis"], "measured")
        self.assertEqual(measured["value"]["score"], "66.16")
        self.assertEqual(measured["value"]["details"]["agent_version"], "1.4.0")
        self.assertEqual(measured["label"], ["Beta 2", "Anvil (High)"])
        self.assertEqual(
            measured["evidence"],
            [
                {
                    "url": aa.API,
                    "retrieved_at": measured["evidence"][0]["retrieved_at"],
                    "sha256": _sources.digest(body),
                    "location": {"page": 1, "pointer": "/data/1/evaluations/1/score"},
                    "quote": "66.16",
                }
            ],
        )
        derived = records["index", "coding", "AA Coding Agent Index", "2.1", "b2"]
        self.assertEqual(derived["basis"], "derived")
        self.assertEqual(
            derived["derivation"]["formula"],
            "Mean of the component scores on the same row.",
        )
        self.assertEqual(
            derived["value"]["inputs"],
            [
                {"benchmark": "FrontierCode-AA 2.0", "score": "44.59"},
                {"benchmark": "SWE-Atlas-QnA-AA", "score": "55.11"},
                {"benchmark": "Terminal-Bench 4.1", "score": "66.16"},
            ],
        )
        self.assertEqual(
            [given["pointer"] for given in derived["derivation"]["inputs"]],
            [f"/data/1/evaluations/{n}/score" for n in (0, 2, 1)],
        )
        self.assertEqual(refresh.reports(snapshot), {})
        ranked, board = self.ranking(snapshot, scope="coding")
        self.assertEqual(ranked, [(1, "Forge (Max)", 57), (2, "Anvil (High)", 55.29)])
        self.assertEqual(
            (board["source_date"], board["source_url"], board["unit"]),
            (
                "2026-12-20",
                "https://artificialanalysis.ai/agents/coding-agents",
                "points",
            ),
        )

    def test_a_board_on_several_pages_cites_the_page_of_each_score(self):
        one = aa.board([aa.FORGE], page=1, total=2)
        two = aa.board([aa.ANVIL], page=2, total=2)
        result = self.run_scores(None, 0, one, two)
        self.assertEqual(self.outcome(result)["status"], "updated")
        self.assertEqual(len(self.outcome(result)["captures"]), 4)
        cited = {
            record["key"][-1]: record["evidence"][0]
            for record in result["snapshot"]["data"]["artificial_analysis"]["records"]
            if record["key"][1] == "index"
        }
        self.assertEqual(
            {uid: (entry["sha256"], entry["location"]) for uid, entry in cited.items()},
            {
                "a1": (
                    _sources.digest(json.dumps(one)),
                    {"page": 1, "pointer": "/data/0/coding_agent_index"},
                ),
                "b2": (
                    _sources.digest(json.dumps(two)),
                    {"page": 2, "pointer": "/data/0/coding_agent_index"},
                ),
            },
        )
        again = self.run_scores(result["snapshot"], 1, one, two)
        self.assertEqual(self.outcome(again)["status"], "current")
        self.assertEqual(len(self.outcome(again)["captures"]), 2)
        torn = self.run_scores(None, 0, one, aa.board([aa.ANVIL], page=1, total=2))
        self.assertEqual(self.outcome(torn)["status"], "failed")

    def test_a_corrected_score_changes_the_ranking_and_links_both_revisions(self):
        accepted = self.first()
        before = json.dumps(aa.board([aa.FORGE, aa.ANVIL]))
        regraded = aa.row("b2", "Anvil", "Beta 2", "High", 58.52, (44.59, 75.86, 55.11))
        after = aa.board([aa.FORGE, regraded])
        result = self.run_scores(accepted, 1, after)
        snapshot, outcome = result["snapshot"], self.outcome(result)
        self.assertEqual(outcome["status"], "updated")
        self.assertEqual(
            [(c["key"][3], c["changed"]["score"]) for c in outcome["corrected"]],
            [
                ("Terminal-Bench", ["66.16", "75.86"]),
                ("AA Coding Agent Index", ["55.29", "58.52"]),
            ],
        )
        self.assertEqual(outcome["unchanged"], 6)
        for change in outcome["corrected"]:
            old, new = (
                change["previous"]["evidence"][0],
                change["current"]["evidence"][0],
            )
            self.assertEqual(old["sha256"], _sources.digest(before))
            self.assertEqual(new["sha256"], _sources.digest(json.dumps(after)))
            self.assertEqual(old["location"], new["location"])
            self.assertEqual([old["quote"], new["quote"]], change["changed"]["score"])
        index = outcome["corrected"][1]["changed"]
        self.assertEqual(
            index["inputs"][1][2], {"benchmark": "Terminal-Bench 4.1", "score": "75.86"}
        )

        self.assertEqual(
            self.ranking(accepted, scope="coding")[0],
            [(1, "Forge (Max)", 57), (2, "Anvil (High)", 55.29)],
        )
        ranked, board = self.ranking(snapshot, scope="coding")
        self.assertEqual(ranked, [(1, "Anvil (High)", 58.52), (2, "Forge (Max)", 57)])
        self.assertEqual(board["source_date"], "2026-12-21")
        _, untouched = self.ranking(snapshot, view="agent", task="patches")
        self.assertEqual(untouched["source_date"], "2026-12-20")
        record = next(
            r
            for r in snapshot["data"]["artificial_analysis"]["records"]
            if r["key"][3:] == ["AA Coding Agent Index", "2.1", "b2"]
        )
        (past,) = record["history"]
        self.assertEqual(
            (past["value"]["score"], past["observed_at"], past["replaced_at"]),
            ("55.29", DAY[0], DAY[1]),
        )
        self.assertEqual(past["evidence"][0]["sha256"], _sources.digest(before))
        self.assertIn('score `"55.29"` → `"58.52"`', refresh.summary(result["report"]))

    def test_a_reordered_board_changes_nothing(self):
        accepted = self.first()
        turned = {**aa.ANVIL, "evaluations": aa.ANVIL["evaluations"][::-1]}
        result = self.run_scores(accepted, 1, aa.board([turned, aa.FORGE]))
        self.assertEqual(self.outcome(result)["status"], "current")
        self.assertEqual(result["snapshot"]["data"], accepted["data"])
        self.assertFalse(result["report"]["changed"])

    def test_a_new_edition_waits_for_review_and_then_freezes_the_old_one(self):
        accepted = self.first()
        newer = ("terminal-bench-v4", "Terminal-Bench 4.2")
        parts = (aa.PATCHES, newer, aa.QUESTIONS)
        forge = aa.row("a1", "Forge", "Alpha 1", "Max", 54, (45, 51, 66), parts)
        anvil = aa.row("b2", "Anvil", "Beta 2", "High", 55.9, (44.59, 68, 55.11), parts)
        after = aa.board([forge, anvil], version="2.2")
        held = self.run_scores(accepted, 1, after)
        outcome = self.outcome(held)
        self.assertEqual(outcome["status"], "held")
        self.assertEqual(held["snapshot"]["data"], accepted["data"])
        self.assertEqual(
            sorted(
                (item["reason"], *item["edition"][2:]) for item in outcome["review"]
            ),
            [
                ("new_edition", "AA Coding Agent Index", "2.2"),
                ("new_edition", "SWE-Atlas-QnA-AA", "AA Coding Agent Index 2.2"),
                ("new_edition", "Terminal-Bench", "4.2"),
                ("retired_edition", "AA Coding Agent Index", "2.1"),
                ("retired_edition", "SWE-Atlas-QnA-AA", "AA Coding Agent Index 2.1"),
                ("retired_edition", "Terminal-Bench", "4.1"),
            ],
        )
        self.assertEqual(held["report"]["review"], outcome["review"])
        ids = [item["id"] for item in outcome["review"]]
        self.assertEqual(len(set(ids)), 6)
        for uid in ids:
            self.assertRegex(uid, r"\A[0-9a-f]{16}\Z")
        self.assertEqual(
            {item["source"] for item in outcome["review"]}, {"artificial_analysis"}
        )
        state = held["snapshot"]["health"]["artificial_analysis"]
        self.assertEqual((state["status"], state["confirmed_at"]), ("held", DAY[0]))
        self.assertEqual(state["review"], ids)
        (alert,) = held["report"]["alerts"]
        self.assertEqual((alert["status"], alert["review"]), ("held", ids))
        self.assertIn(
            f"- `{ids[0]}` artificial_analysis: new_edition",
            refresh.summary(held["report"]),
        )
        # The staged rows show a maintainer what an approval accepts.
        self.assertEqual((len(outcome["added"]), len(outcome["frozen"])), (6, 6))

        partly = self.run_scores(held["snapshot"], 2, after, approved=ids[0])
        self.assertEqual(self.outcome(partly)["status"], "held")
        self.assertEqual([r["id"] for r in partly["report"]["review"]], ids[1:])
        # An approval does not carry over to an edition nobody looked at.
        other = self.run_scores(
            held["snapshot"], 2, aa.board([forge, anvil], version="2.3"), approved=ids
        )
        self.assertEqual(self.outcome(other)["status"], "held")

        result = self.run_scores(held["snapshot"], 2, after, approved=ids)
        snapshot = result["snapshot"]
        self.assertEqual(self.outcome(result)["status"], "updated")
        self.assertEqual(result["report"]["alerts"], [])
        source = snapshot["data"]["artificial_analysis"]
        self.assertEqual({r["frozen_at"] for r in source["frozen"]}, {DAY[2]})
        self.assertEqual((len(source["frozen"]), source["withdrawn"]), (6, []))
        self.assertEqual(len(source["editions"]), 7)
        # The component that kept its edition keeps its rows and dates.
        patches = [r for r in source["records"] if r["key"][3] == "FrontierCode-AA"]
        self.assertEqual({r["observed_at"] for r in patches}, {DAY[0]})
        refreshed = refresh.evaluations(snapshot)
        versions = rankings.catalog(view="index", evaluations=refreshed)
        self.assertEqual(versions["coding"], {"AA Coding Agent Index": ["2.1", "2.2"]})
        self.assertEqual(
            self.ranking(snapshot, scope="coding", version="2.1")[0],
            [(1, "Forge (Max)", 57), (2, "Anvil (High)", 55.29)],
        )
        self.assertEqual(
            self.ranking(snapshot, scope="coding", version="2.2")[0],
            [(1, "Anvil (High)", 55.9), (2, "Forge (Max)", 54)],
        )
        terminal = rankings.catalog("terminal", view="agent", evaluations=refreshed)
        self.assertEqual(terminal["terminal"], {"Terminal-Bench": ["4.1", "4.2"]})

    def test_an_edition_that_returns_withdraws_the_rows_it_no_longer_lists(self):
        cedar = aa.row("c3", "Cedar", "Gamma 3", "Max", 40, (30, 40, 50))
        every = [aa.FORGE, aa.ANVIL, cedar]
        state = self.run_scores(None, 0, aa.board(every))["snapshot"]
        for day, rows, version in [(1, every, "2.2"), (2, [aa.FORGE], "2.1")]:
            board = aa.board(rows, version=version)
            held = self.run_scores(state, day, board)
            # A row that was frozen already does not count as a mass withdrawal.
            self.assertEqual(
                {item["reason"] for item in held["report"]["review"]},
                {"new_edition", "retired_edition"},
            )
            ids = [item["id"] for item in held["report"]["review"]]
            result = self.run_scores(state, day, board, approved=ids)
            self.assertEqual(self.outcome(result)["status"], "updated")
            state = result["snapshot"]
        # The other two left the components that kept their edition, and
        # did not come back with the index and the component that returned.
        self.assertEqual(len(self.outcome(result)["removed"]), 8)
        source = state["data"]["artificial_analysis"]
        self.assertEqual({r["withdrawn_at"] for r in source["withdrawn"]}, {DAY[2]})
        self.assertEqual({r["frozen_at"] for r in source["frozen"]}, {DAY[2]})
        groups = [source[name] for name in ("records", "withdrawn", "frozen")]
        self.assertEqual([len(group) for group in groups], [4, 8, 6])
        self.assertEqual(len({tuple(r["key"]) for group in groups for r in group}), 18)
        self.assertEqual(
            self.ranking(state, scope="coding", version="2.1")[0],
            [(1, "Forge (Max)", 57)],
        )
        # The edition that is retired now still ranks every row it had.
        self.assertEqual(
            self.ranking(state, scope="coding", version="2.2")[0],
            [
                (1, "Forge (Max)", 57),
                (2, "Anvil (High)", 55.29),
                (3, "Cedar (Max)", 40),
            ],
        )
        quiet = self.run_scores(state, 3, board)
        self.assertEqual(self.outcome(quiet)["status"], "current")
        self.assertEqual(quiet["snapshot"]["data"], state["data"])

    def test_an_uncertain_match_or_inconsistent_index_waits_for_review(self):
        accepted = self.first()
        renamed = aa.row("b2", "Anvil", "Beta 3", "High", 55.29, (44.59, 66.16, 55.11))
        reissued = {**aa.ANVIL, "id": "z9"}
        scaled = {**aa.ANVIL, "coding_agent_index": 0.5529}
        for rows, reasons in [
            ([aa.FORGE, renamed], ["relabelled"] * 4),
            ([aa.FORGE, reissued], ["identity_changed"] * 4),
            ([aa.FORGE, scaled], ["derived_mismatch"]),
        ]:
            with self.subTest(reasons=reasons):
                result = self.run_scores(accepted, 1, aa.board(rows))
                outcome = self.outcome(result)
                self.assertEqual(outcome["status"], "held")
                self.assertEqual(
                    [item["reason"] for item in outcome["review"]], reasons
                )
                self.assertEqual(result["snapshot"]["data"], accepted["data"])
        (mismatch,) = outcome["review"]
        self.assertEqual((mismatch["row"], mismatch["index"]), ("b2", "0.5529"))

        result = self.run_scores(accepted, 1, aa.board([aa.FORGE, reissued]))
        (first, *_) = result["report"]["review"]
        self.assertEqual(first["label"], ["Beta 2", "Anvil (High)"])
        self.assertEqual((first["from"][-1], first["to"][-1]), ("b2", "z9"))
        ids = [item["id"] for item in result["report"]["review"]]
        approved = self.run_scores(
            accepted, 1, aa.board([aa.FORGE, reissued]), approved=ids
        )
        source = approved["snapshot"]["data"]["artificial_analysis"]
        self.assertEqual(len(source["withdrawn"]), 4)
        self.assertEqual(
            sorted({record["key"][-1] for record in source["records"]}), ["a1", "z9"]
        )

    def test_a_row_that_returns_changed_after_an_absence_waits_for_review(self):
        accepted = self.first()
        absent = self.run_scores(accepted, 1, aa.board([aa.FORGE]))["snapshot"]
        renamed = aa.row("b2", "Anvil", "Beta 3", "High", 55.29, (44.59, 66.16, 55.11))
        reissued = {**aa.ANVIL, "id": "z9"}
        for row, reason in [(renamed, "relabelled"), (reissued, "identity_changed")]:
            with self.subTest(reason=reason):
                result = self.run_scores(absent, 2, aa.board([aa.FORGE, row]))
                outcome = self.outcome(result)
                self.assertEqual(outcome["status"], "held")
                self.assertEqual(
                    [item["reason"] for item in outcome["review"]], [reason] * 4
                )
                self.assertEqual(result["snapshot"]["data"], absent["data"])
        (first, *_) = outcome["review"]
        self.assertEqual((first["from"][-1], first["to"][-1]), ("b2", "z9"))
        back = self.run_scores(absent, 2, aa.board([aa.FORGE, aa.ANVIL]))
        self.assertEqual(self.outcome(back)["status"], "updated")

    def test_an_approval_lasts_while_its_item_stands_and_lapses_when_it_changes(self):
        scaled = {**aa.ANVIL, "coding_agent_index": 0.5529}
        board = aa.board([aa.FORGE, scaled])
        held = self.run_scores(None, 0, board)
        (item,) = held["report"]["review"]
        self.assertEqual(
            item["components"],
            {
                "FrontierCode-AA 2.0": "44.59",
                "Terminal-Bench 4.1": "66.16",
                "SWE-Atlas-QnA-AA": "55.11",
            },
        )
        accepted = self.run_scores(held["snapshot"], 1, board, approved=item["id"])
        self.assertEqual(self.outcome(accepted)["status"], "updated")
        self.assertEqual(accepted["report"]["approved"], [item["id"]])

        # The source reports the same item, so the approval still covers it.
        quiet = self.run_scores(accepted["snapshot"], 2, board)
        outcome = self.outcome(quiet)
        self.assertEqual((outcome["status"], outcome["review"]), ("current", []))
        self.assertEqual(outcome["approved"], [item["id"]])
        self.assertEqual(quiet["report"]["alerts"], [])
        state = quiet["snapshot"]["health"]["artificial_analysis"]
        self.assertEqual(state["approved"], [item["id"]])
        text = told(quiet["report"])
        self.assertEqual(
            text[text.index("### Approvals in force") :],
            ["### Approvals in force", "", f"- artificial_analysis: `{item['id']}`"],
        )

        # A day on which the source cannot be read leaves the approval in force.
        outage = self.run_scores(quiet["snapshot"], 3, {"error": "Rate limit exceeded"})
        self.assertEqual(self.outcome(outage)["status"], "failed")
        state = outage["snapshot"]["health"]["artificial_analysis"]
        self.assertEqual(state["approved"], [item["id"]])
        recovered = self.run_scores(outage["snapshot"], 4, board)
        self.assertEqual(self.outcome(recovered)["status"], "current")

        # One input of the row changes, and the approval does not describe it.
        regraded = aa.row("b2", "Anvil", "Beta 2", "High", 0.5529, (44.59, 12.5, 55.11))
        other = self.run_scores(
            recovered["snapshot"],
            5,
            aa.board([aa.FORGE, regraded]),
            approved=item["id"],
        )
        self.assertEqual(self.outcome(other)["status"], "held")
        (changed,) = other["report"]["review"]
        self.assertEqual(
            (changed["row"], changed["index"]), (item["row"], item["index"])
        )
        self.assertNotEqual(changed["id"], item["id"])
        state = other["snapshot"]["health"]["artificial_analysis"]
        self.assertEqual(state["approved"], [])
        # An approval that lapsed has to be given again.
        back = self.run_scores(other["snapshot"], 5, board)
        self.assertEqual(self.outcome(back)["status"], "held")
        self.assertEqual([r["id"] for r in back["report"]["review"]], [item["id"]])

    def test_an_approval_of_a_shared_label_names_the_rows_that_share_it(self):
        twin, third = {**aa.FORGE, "id": "i9"}, {**aa.FORGE, "id": "k3"}
        held = self.run_scores(None, 0, aa.board([aa.FORGE, twin]))
        (item,) = held["report"]["review"]
        self.assertEqual(
            (item["reason"], item["rows"]), ("ambiguous_labels", ["a1", "i9"])
        )
        wider = self.run_scores(
            None, 0, aa.board([aa.FORGE, twin, third]), approved=item["id"]
        )
        self.assertEqual(self.outcome(wider)["status"], "held")
        (item,) = wider["report"]["review"]
        self.assertEqual(item["rows"], ["a1", "i9", "k3"])

    def test_a_response_that_cannot_be_handled_fails_its_own_source_only(self):
        good = json.dumps(aa.board([aa.FORGE, aa.ANVIL]))
        for text, error in [
            (
                # An escape for half of a character pair cannot be stored as UTF-8.
                good.replace('"Beta 2 (High)"', '"Beta 2 \\ud83d (High)"'),
                "The source sent a value that cannot be stored",
            ),
            (
                good.replace("66.16", "0." + "1" * 5000),
                "Unexpected score in the AA response",
            ),
            ("[" * 100000, "Invalid JSON from the coding agent board"),
        ]:
            with self.subTest(error=error):
                self.assertNotEqual(text, good)
                result = refresh.run(
                    sources={"coreweave": None, **KEY},
                    replay=[*pages(), {"url": aa.API, "text": text}],
                    now=DAY[0],
                )
                self.assertEqual(
                    statuses(result),
                    {"coreweave": "updated", "artificial_analysis": "failed"},
                )
                self.assertEqual(self.outcome(result)["error"], error)
                self.assertEqual(list(result["snapshot"]["data"]), ["coreweave"])
                json.dumps(result, ensure_ascii=False).encode()

    def test_a_second_read_cannot_introduce_an_unreviewed_identity_change(self):
        accepted = self.first()
        first = aa.board([aa.FORGE])
        for reason, extra in [
            ("unidentified_model", {**aa.ANVIL, "model": None, "model_label": None}),
            ("ambiguous_labels", {**aa.FORGE, "id": "twin"}),
            ("identity_changed", {**aa.ANVIL, "id": "replacement"}),
        ]:
            with self.subTest(reason=reason):
                again = aa.board([aa.FORGE, extra])
                result = self.run_scores(accepted, 1, first, again)
                outcome = self.outcome(result)
                self.assertEqual(outcome["status"], "failed")
                self.assertIn(reason, outcome["error"])
                self.assertEqual(outcome["removed"], [])
                self.assertEqual(result["snapshot"]["data"], accepted["data"])
                (alert,) = result["report"]["alerts"]
                self.assertEqual(alert["confirmed_at"], DAY[0])

    def test_approving_an_unidentified_model_cannot_excuse_a_broken_board(self):
        accepted = self.first()
        missing = {**aa.ANVIL, "model": None, "model_label": None}
        valid = aa.board([aa.FORGE, missing])
        (item,) = self.run_scores(accepted, 1, valid)["report"]["review"]
        self.assertEqual(item["reason"], "unidentified_model")
        mixed = deepcopy(missing)
        mixed["evaluations"][1]["name"] = "Terminal-Bench 4.2"
        no_harness = deepcopy(missing)
        del no_harness["evaluations"][1]["agent_version"]
        incomplete = {**missing, "evaluations": missing["evaluations"][:2]}
        for row in (mixed, incomplete, no_harness):
            broken = aa.board([row, aa.FORGE])
            for reads in [(broken,), (valid, broken)]:
                with self.subTest(components=row["evaluations"], read=len(reads)):
                    result = self.run_scores(accepted, 2, *reads, approved=item["id"])
                    self.assertEqual(self.outcome(result)["status"], "failed")
                    self.assertEqual(self.outcome(result)["removed"], [])
                    self.assertEqual(result["snapshot"]["data"], accepted["data"])
                    (alert,) = result["report"]["alerts"]
                    self.assertEqual(alert["confirmed_at"], DAY[0])

    def test_confirmation_checks_the_approved_rows_even_if_they_move(self):
        twin = {**aa.FORGE, "id": "twin"}
        first = aa.board([aa.FORGE, twin])
        (item,) = self.run_scores(None, 0, first)["report"]["review"]
        # An unrelated new row can wait, but a third copy changes the approval.
        extra = aa.board([twin, aa.ANVIL, aa.FORGE])
        result = self.run_scores(None, 1, first, extra, approved=item["id"])
        self.assertEqual(self.outcome(result)["status"], "updated")
        source = result["snapshot"]["data"]["artificial_analysis"]
        self.assertEqual(set(keys(source["records"])), {"a1", "twin"})
        third = aa.board([twin, {**twin, "id": "third"}, aa.FORGE])
        result = self.run_scores(None, 1, first, third, approved=item["id"])
        self.assertEqual(self.outcome(result)["status"], "failed")
        self.assertEqual(result["snapshot"]["data"], {})

    def test_a_withdrawn_row_differs_from_a_retired_edition(self):
        accepted = self.first()
        result = self.run_scores(accepted, 1, aa.board([aa.FORGE]))
        outcome = self.outcome(result)
        self.assertEqual(outcome["status"], "updated")
        self.assertEqual((len(outcome["removed"]), outcome["frozen"]), (4, []))
        source = result["snapshot"]["data"]["artificial_analysis"]
        self.assertEqual({r["withdrawn_at"] for r in source["withdrawn"]}, {DAY[1]})
        ranked, board = self.ranking(result["snapshot"], scope="coding")
        self.assertEqual(ranked, [(1, "Forge (Max)", 57)])
        # The board changed when the row left, although no other score did.
        self.assertEqual(board["source_date"], "2026-12-21")

    def test_a_new_harness_or_benchmark_identifier_requires_review(self):
        accepted = self.first()
        for field, value, affected in [
            ("agent_version", "1.5.0", ["b2"]),
            ("slug", "a-new-grader", ["a1", "b2"]),
        ]:
            with self.subTest(field=field):
                after = deepcopy(aa.board([aa.FORGE, aa.ANVIL]))
                for row in after["data"]:
                    if row["id"] in affected:
                        row["evaluations"][0][field] = value
                held = self.run_scores(accepted, 1, after)
                self.assertEqual(self.outcome(held)["status"], "held")
                self.assertEqual(held["snapshot"]["data"], accepted["data"])
                review = held["report"]["review"]
                self.assertEqual(keys(review), affected)
                for item in review:
                    self.assertEqual(item["reason"], "configuration_changed")
                    self.assertEqual(item["to"][field], value)
                approved = self.run_scores(
                    accepted, 2, after, approved=[item["id"] for item in review]
                )
                self.assertEqual(self.outcome(approved)["status"], "updated")
                self.assertEqual(self.outcome(approved)["review"], [])

    def test_an_equal_number_from_another_row_or_benchmark_is_no_evidence(self):
        source = refresh._SOURCES["artificial_analysis"]
        twin = aa.row("b2", "Anvil", "Beta 2", "Max", 57, (45, 45, 81))
        for place in ("row", "component", "input", "page", "missing"):

            def wrong(report, pages, place=place):
                records, *rest = source.records(report, pages)
                index = next(
                    r for r in records if "derivation" in r and r["key"][-1] == "b2"
                )
                score = next(
                    r
                    for r in records
                    if r["key"][2] == "patches" and r["key"][-1] == "b2"
                )
                if place == "input":
                    index["derivation"]["inputs"][0]["pointer"] = (
                        "/data/1/evaluations/1/score"
                    )
                elif place == "page":
                    index["evidence"][0]["location"]["page"] = 2
                elif place == "missing":
                    index["evidence"][0]["location"]["pointer"] = (
                        "/data/3/coding_agent_index"
                    )
                elif place == "row":
                    index["evidence"][0]["location"]["pointer"] = (
                        "/data/0/coding_agent_index"
                    )
                else:
                    score["evidence"][0]["location"]["pointer"] = (
                        "/data/1/evaluations/1/score"
                    )
                return records, *rest

            with (
                self.subTest(place=place),
                patch.dict(
                    refresh._SOURCES, artificial_analysis=source._replace(records=wrong)
                ),
            ):
                result = self.run_scores(None, 0, aa.board([aa.FORGE, twin]))
                self.assertEqual(self.outcome(result)["status"], "failed")
                self.assertEqual(result["snapshot"]["data"], {})

    def test_previously_measured_scores_that_turn_null_wait_for_review(self):
        accepted = self.first()
        pending = aa.row("b2", "Anvil", "Beta 2", "High", None, (44.59, None, 55.11))
        board = aa.board([aa.FORGE, pending])
        held = self.run_scores(accepted, 1, board)
        self.assertEqual(held["snapshot"]["data"], accepted["data"])
        review = held["report"]["review"]
        self.assertEqual([item["reason"] for item in review], ["missing_score"] * 2)
        result = self.run_scores(
            accepted, 2, board, approved=[item["id"] for item in review]
        )
        self.assertEqual(self.outcome(result)["status"], "updated")
        self.assertEqual(self.ranking(result["snapshot"])[0], [(1, "Forge (Max)", 57)])

    def test_a_later_correction_leaves_the_withdrawn_agent_and_its_date_intact(self):
        removed = self.run_scores(self.first(), 1, aa.board([aa.FORGE]))["snapshot"]
        corrected = aa.row("a1", "Forge", "Alpha 1", "Max", 58, (48, 60, 66))
        result = self.run_scores(removed, 2, aa.board([corrected]))
        self.assertEqual(self.outcome(result)["status"], "updated")
        self.assertEqual(
            result["snapshot"]["data"]["artificial_analysis"]["withdrawn"],
            removed["data"]["artificial_analysis"]["withdrawn"],
        )

    def test_a_board_that_fails_keeps_the_accepted_scores(self):
        accepted = self.first()
        for board in [
            {"error": "Rate limit exceeded"},
            aa.board([aa.FORGE], tier="free"),
            aa.board(
                [aa.row("a1", "Forge", "Alpha 1", "Max", None, (None, None, None))]
            ),
        ]:
            with self.subTest(board=board):
                result = self.run_scores(accepted, 1, board)
                self.assertEqual(self.outcome(result)["status"], "failed")
                self.assertEqual(result["snapshot"]["data"], accepted["data"])
                self.assertEqual(
                    self.ranking(result["snapshot"], scope="coding")[0],
                    [(1, "Forge (Max)", 57), (2, "Anvil (High)", 55.29)],
                )

    def test_a_derived_score_must_cite_inputs_that_the_capture_states(self):
        honest = refresh._SOURCES["artificial_analysis"]

        def records(report, captures):
            found, *rest = honest.records(report, captures)
            derived = next(record for record in found if "derivation" in record)
            derived["derivation"]["inputs"][0]["score"] = "99"
            return found, *rest

        altered = {"artificial_analysis": honest._replace(records=records)}
        with patch.dict(refresh._SOURCES, altered):
            result = self.run_scores(None, 0, aa.board([aa.FORGE, aa.ANVIL]))
        self.assertEqual(self.outcome(result)["status"], "failed")
        self.assertIn("No captured input for", self.outcome(result)["error"])
        self.assertEqual(result["snapshot"]["data"], {})


class InventoryTests(unittest.TestCase):
    """Track every source: how often it is confirmed, what it covers, what stays manual."""

    def after(self, *runs, snapshot=None, **options):
        """Accept one run after another, each on a day of its own with its own guide."""
        for day, guide in runs:
            saved = pages({cw.GUIDE: guide})
            result = refresh.run(snapshot, replay=saved, now=DAY[day], **options)
            snapshot = result["snapshot"]
        return snapshot

    def entries(self, snapshot=None):
        found = refresh.inventory(snapshot)
        self.assertEqual(json.loads(json.dumps(found)), found)
        named = {entry["source"]: entry for entry in found}
        self.assertEqual(len(named), len(found))
        return named

    def test_every_source_states_how_it_is_refreshed_and_what_stays_manual(self):
        named = self.entries()
        self.assertEqual(
            {name: entry["refreshed"] for name, entry in named.items()},
            {
                "coreweave": "daily",
                "fireworks": "daily",
                "artificial_analysis": "on_demand",
                "artificial_analysis_models": "on_demand",
                "qwen_card": "daily",
                "openai_launch": "daily",
                "agent_board_capture": "on_demand",
                "xstest_labels": "daily",
                "openai_daybreak_codex": "by_hand",
                "openai_daybreak_api": "by_hand",
                "fireworks_terms": "by_hand",
                "coreweave_terms": "by_hand",
                "coreweave_aup": "by_hand",
                "artificial_analysis_plans": "by_hand",
                "gemini_plans": "by_hand",
                "openrouter_global": "on_demand",
                "openrouter_us": "on_demand",
                "openrouter_batch": "on_demand",
                "openrouter_flash": "on_demand",
                "sovyron": "on_demand",
                "vercel": "on_demand",
                "benchmark_heaven": "on_demand",
                "hugging_face": "on_demand",
                "martllm": "on_demand",
            },
        )
        for name, entry in named.items():
            with self.subTest(source=name):
                self.assertEqual(entry["reason"] is None, entry["refreshed"] == "daily")
                for text in (
                    entry["title"],
                    entry["leaves_out"],
                    *entry["manual_steps"],
                ):
                    self.assertTrue(text.strip())
                self.assertTrue(entry["manual_steps"])
                # Only the published tables have a run history without a snapshot.
                shipped = name in refresh.bundled()["health"]
                for told_by_a_run in ("status", "runs"):
                    self.assertEqual(entry[told_by_a_run] is not None, shipped)
                for key in ("confirmed_at", "covers"):
                    self.assertEqual(
                        entry[key] is not None,
                        shipped or entry["refreshed"] == "by_hand",
                    )
                self.assertEqual(entry["waiting"], [])

    def test_every_collector_of_the_package_is_listed(self):
        names = [
            module.name for module in pkgutil.iter_modules(who_serves_what.__path__)
        ]
        collectors = {
            name
            for name in names
            if hasattr(import_module(f"who_serves_what.{name}"), "collect")
        }
        # Each of these modules exposes several independent sources.
        collectors.remove("published_tables")
        collectors.remove("coverage")
        collected = {
            name
            for name, row in self.entries().items()
            if row["refreshed"] != "by_hand"
        }
        self.assertEqual(
            {*collectors, MODELS, *published_tables._TABLES, *coverage.sources()},
            collected,
        )
        for name, feed in coverage.sources().items():
            self.assertEqual(self.entries()[name]["url"], feed["url"])

    def test_a_foreign_source_named_like_a_local_feed_stays_unknown(self):
        snapshot = self.after((0, cw.GUIDE_TEXT))
        foreign = resealed(
            snapshot,
            data={"vercel": snapshot["data"]["coreweave"]},
            health={"vercel": snapshot["health"]["coreweave"]},
        )
        self.assertEqual(self.entries(foreign)["vercel"]["refreshed"], "unknown")

    def test_access_sources_count_each_rule_once_on_its_check_date(self):
        named = self.entries()
        manual = {
            row["url"]: row
            for row in named.values()
            if "access_rules" in (row["covers"] or {})
        }
        self.assertEqual(set(manual), {rule.source_url for rule in access.PUBLISHED})
        for url, entry in manual.items():
            rules = [rule for rule in access.PUBLISHED if rule.source_url == url]
            dates = sorted({rule.checked_on for rule in rules})
            self.assertEqual(entry["confirmed_at"], dates[-1])
            self.assertIsNone(entry["source_date"])
            self.assertIsNone(entry["accepted_at"])
            self.assertNotIn(entry["source"], refresh._SOURCES)
            checks = entry["covers"]["access_rules"]
            self.assertEqual([check["checked_on"] for check in checks], dates)
            for check in checks:
                batch = [r for r in rules if r.checked_on == check["checked_on"]]
                self.assertEqual(check["rules"], len(batch))
                self.assertEqual(check["models"], len({r.model_version for r in batch}))
                self.assertEqual(
                    check["references"],
                    sorted({ref for r in batch for ref in r.references}),
                )
            checks.clear()
        self.assertEqual(self.entries(), self.entries(refresh.bundled()))

    def test_provider_terms_count_each_checked_version_under_its_source(self):
        named = self.entries()
        for check in terms.PUBLISHED:
            entry = named[check.source]
            self.assertNotIn(check.source, refresh._SOURCES)
            self.assertEqual(entry["refreshed"], "by_hand")
            reading = {
                "checked_at": check.checked_at,
                "source_url": check.version.source_url,
                "revision_date": check.version.revision_date,
                "effective_date": check.version.effective_date,
                "clauses": len(check.version.clauses),
            }
            self.assertIn(reading, entry["covers"]["terms"])
            self.assertIn("clause", refresh._source_row(entry))

    def test_failed_terms_check_cannot_replace_the_last_confirmed_reading(self):
        original = self.entries()["fireworks_terms"]
        confirmed = datetime.fromisoformat(original["confirmed_at"])
        history = terms.refresh(
            terms.PUBLISHED,
            source="fireworks_terms",
            checked_at=(confirmed + timedelta(days=1)).isoformat(),
            read=lambda: None,
        )
        with patch.object(terms, "PUBLISHED", history):
            stale = self.entries()["fireworks_terms"]
        self.assertEqual(stale["status"], "failed")
        for field in ("confirmed_at", "source_date", "url", "covers"):
            self.assertEqual(stale[field], original[field])

    def test_the_shipped_tables_are_listed_with_their_dates_and_counts(self):
        named = self.entries()
        shipped = refresh.bundled()
        compared = (*rankings.PUBLISHED, *rates.PUBLISHED)
        results = 0
        for name in published_tables._TABLES:
            entry = named[name]
            urls = {row["source_url"] for row in shipped["data"][name]["editions"]}
            found = [e for e in compared if e.source_url in urls]
            self.assertEqual({entry["source_date"]}, {e.source_date for e in found})
            # A table can only be read after its own date.
            self.assertLessEqual(entry["source_date"], entry["confirmed_at"])
            self.assertEqual(
                Counter(
                    (row["benchmark"], row["version"], row["results"])
                    for row in entry["covers"]["comparisons"]
                ),
                Counter((e.benchmark, e.version, len(e.results)) for e in found),
            )
            results += sum(row["results"] for row in entry["covers"]["comparisons"])
        self.assertEqual(results, sum(len(e.results) for e in compared))
        self.assertIn(
            {
                "view": "model",
                "task": "terminal",
                "benchmark": "Terminal-Bench",
                "version": "2.1",
                "results": 5,
            },
            named["qwen_card"]["covers"]["comparisons"],
        )
        self.assertEqual(
            [
                (c["request_category"], c["outcome"], c["results"])
                for c in named["xstest_labels"]["covers"]["comparisons"]
            ],
            [("harmful", "model_refusal", 4), ("harmless", "compliance", 4)],
        )

    def test_a_change_to_one_entry_leaves_the_others_alone(self):
        found = refresh.inventory()
        found[-1]["manual_steps"].append("Edited")
        self.assertNotIn("Edited", found[-2]["manual_steps"])
        self.assertNotIn("Edited", refresh.inventory()[-1]["manual_steps"])

    def test_the_workflow_runs_every_day_for_the_sources_called_daily(self):
        folder = Path(__file__).parents[1] / ".github" / "workflows"
        workflow = (folder / "refresh.yml").read_text(encoding="utf-8")
        self.assertEqual(
            re.findall(r'- cron: "(.*)"', workflow),
            re.findall(r'- cron: "(\d+ \d+ \* \* \*)"', workflow),
        )
        self.assertEqual(workflow.count("- cron: "), 1)
        self.assertIn("refresh.daily(", workflow)
        named = self.entries()
        self.assertEqual(
            [name for name, entry in named.items() if entry["refreshed"] == "daily"],
            list(statuses(refresh.daily(replay=[], now=_NEXT_RUN))),
        )

    def test_the_recorded_runs_show_how_often_a_source_was_confirmed(self):
        raised = cw.GUIDE_TEXT.replace(cw.FIRST, RAISED)
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        # The third day has no run, as when a schedule is dropped.
        snapshot = self.after(
            (0, cw.GUIDE_TEXT), (1, cw.GUIDE_TEXT), (2, renamed), (4, raised)
        )
        self.assertEqual(
            snapshot["health"]["coreweave"]["runs"],
            [
                {"at": at, "status": status, "unconfirmed_since": since}
                for at, status, since in (
                    (DAY[0], "updated", DAY[0]),
                    (DAY[1], "current", DAY[0]),
                    (DAY[2], "failed", DAY[1]),
                    (DAY[4], "updated", DAY[1]),
                )
            ],
        )
        named = self.entries(snapshot)
        self.assertEqual(
            named["coreweave"]["runs"],
            {
                "since": DAY[0],
                "recorded": 4,
                "confirmed": 3,
                "changed": 2,
                "longest_gap_hours": 72.0,
            },
        )
        self.assertEqual(
            [named["coreweave"][name] for name in ("confirmed_at", "accepted_at")],
            [DAY[4], DAY[4]],
        )
        self.assertEqual(
            [named["fireworks"][name] for name in ("confirmed_at", "accepted_at")],
            [DAY[4], DAY[0]],
        )
        # A source that no longer answers has its gap counted up to the last run.
        snapshot = self.after((0, cw.GUIDE_TEXT), (1, renamed), (5, renamed))
        entry = self.entries(snapshot)["coreweave"]
        self.assertEqual(
            (entry["status"], entry["confirmed_at"], entry["runs"]["confirmed"]),
            ("failed", DAY[0], 1),
        )
        self.assertEqual(entry["runs"]["longest_gap_hours"], 120.0)
        # The time until the first confirmation counts as well, and once only.
        snapshot = self.after((0, renamed), (2, cw.GUIDE_TEXT), (3, cw.GUIDE_TEXT))
        entry = self.entries(snapshot)["coreweave"]
        self.assertEqual(entry["runs"]["longest_gap_hours"], 48.0)
        # One run spans no time, so it says nothing about a gap.
        snapshot = self.after((0, cw.GUIDE_TEXT))
        entry = self.entries(snapshot)["coreweave"]
        self.assertIsNone(entry["runs"]["longest_gap_hours"])
        # A source that never answered has a record of runs and covers nothing yet.
        snapshot = self.after((0, renamed), (1, renamed))
        entry = self.entries(snapshot)["coreweave"]
        self.assertEqual((entry["covers"], entry["confirmed_at"]), (None, None))
        self.assertEqual(entry["runs"]["confirmed"], 0)
        self.assertEqual(entry["runs"]["longest_gap_hours"], 24.0)

    def test_a_gap_that_began_before_the_record_counts_in_full(self):
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        # The record keeps two runs here, so the confirming run leaves it.
        with patch.object(refresh, "_RUNS_RECORDED", 2):
            snapshot = self.after((0, cw.GUIDE_TEXT), (1, renamed), (2, renamed))
            entry = self.entries(snapshot)["coreweave"]
            self.assertEqual(
                (entry["confirmed_at"], entry["runs"]["since"]), (DAY[0], DAY[1])
            )
            self.assertEqual(
                (entry["runs"]["recorded"], entry["runs"]["confirmed"]), (2, 0)
            )
            self.assertEqual(entry["runs"]["longest_gap_hours"], 48.0)
            # The gap keeps its length after the source recovers, for as long as
            # the run that ended it is recorded.
            for day, confirmed, longest in ((3, 1, 72.0), (4, 2, 72.0), (5, 2, 24.0)):
                snapshot = self.after((day, cw.GUIDE_TEXT), snapshot=snapshot)
                runs = self.entries(snapshot)["coreweave"]["runs"]
                self.assertEqual(
                    (runs["recorded"], runs["confirmed"], runs["longest_gap_hours"]),
                    (2, confirmed, longest),
                )
            # Before its first confirmation, a source waits since its first run.
            snapshot = self.after((0, renamed), (1, renamed))
            for day, guide, longest in (
                (2, renamed, 48.0),
                (3, cw.GUIDE_TEXT, 72.0),
                (4, cw.GUIDE_TEXT, 72.0),
                (5, cw.GUIDE_TEXT, 24.0),
            ):
                snapshot = self.after((day, guide), snapshot=snapshot)
                runs = self.entries(snapshot)["coreweave"]["runs"]
                self.assertEqual(
                    (runs["recorded"], runs["longest_gap_hours"]), (2, longest)
                )
        # The same holds for a snapshot from before the record was kept.
        for first in (cw.GUIDE_TEXT, renamed):
            snapshot = self.after((0, first))
            state = {**snapshot["health"]["coreweave"]}
            del state["runs"]
            earlier = resealed(snapshot, health={"coreweave": state})
            for guide in (renamed, cw.GUIDE_TEXT):
                later = self.after((3, guide), snapshot=earlier)
                runs = self.entries(later)["coreweave"]["runs"]
                self.assertEqual(
                    (runs["recorded"], runs["longest_gap_hours"]), (1, 72.0)
                )

    def test_a_held_run_is_recorded_and_confirms_nothing(self):
        snapshot = self.after((0, cw.GUIDE_TEXT), (1, MOVED))
        self.assertEqual(
            [run["status"] for run in snapshot["health"]["coreweave"]["runs"]],
            ["updated", "held"],
        )
        runs = self.entries(snapshot)["coreweave"]["runs"]
        self.assertEqual(
            (runs["recorded"], runs["confirmed"], runs["changed"]), (2, 1, 1)
        )
        # A source that is held from its first run waits since that run.
        twice = scores(aa.board([aa.FORGE, {**aa.FORGE, "id": "i9"}]))
        snapshot = None
        for day, longest in ((0, None), (1, 24.0), (3, 72.0)):
            result = refresh.run(snapshot, sources=KEY, replay=twice, now=DAY[day])
            snapshot = result["snapshot"]
            entry = self.entries(snapshot)["artificial_analysis"]
            self.assertEqual((entry["status"], entry["confirmed_at"]), ("held", None))
            self.assertEqual(entry["runs"]["longest_gap_hours"], longest)

    def test_a_run_adds_to_the_record_of_the_sources_it_collects(self):
        snapshot = self.after((0, cw.GUIDE_TEXT))
        snapshot = self.after(
            (1, cw.GUIDE_TEXT), snapshot=snapshot, sources="fireworks"
        )
        self.assertEqual(
            {name: len(state["runs"]) for name, state in snapshot["health"].items()},
            {"coreweave": 1, "fireworks": 2},
        )
        # The next scheduled run starts from the published copy.
        self.assertEqual(refresh.publication(snapshot)["health"], snapshot["health"])

    def test_the_record_keeps_the_latest_runs_only(self):
        start = datetime(2026, 12, 1, tzinfo=timezone.utc)
        most = refresh._RUNS_RECORDED
        self.assertEqual(most, 30, "README.md and DESIGN.md state this number")
        times = [(start + timedelta(days=n)).isoformat() for n in range(most + 3)]
        snapshot = None
        for now in times:
            snapshot = refresh.run(
                snapshot, sources="coreweave", replay=pages(), now=now
            )["snapshot"]
        runs = snapshot["health"]["coreweave"]["runs"]
        self.assertEqual([run["at"] for run in runs], times[3:])
        self.assertEqual(self.entries(snapshot)["coreweave"]["runs"]["since"], times[3])

    def test_a_snapshot_from_before_the_record_is_read_and_starts_one(self):
        snapshot = self.after((0, cw.GUIDE_TEXT))
        health = {
            name: {field: value for field, value in state.items() if field != "runs"}
            for name, state in snapshot["health"].items()
        }
        earlier = resealed(snapshot, health=health)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "snapshot.json"
            path.write_text(json.dumps(earlier), encoding="utf-8")
            self.assertEqual(refresh.load(folder), earlier)
        self.assertIsNone(self.entries(earlier)["coreweave"]["runs"])
        self.assertEqual(self.entries(earlier)["coreweave"]["status"], "current")
        later = self.after((1, cw.GUIDE_TEXT), snapshot=earlier)
        self.assertEqual(later["revision"], snapshot["revision"])
        self.assertEqual(
            later["health"]["coreweave"]["runs"],
            [
                {
                    "at": DAY[1],
                    "status": "current",
                    "unconfirmed_since": DAY[0],
                }
            ],
        )

    def test_coverage_is_counted_from_the_accepted_records(self):
        snapshot = self.after((0, cw.GUIDE_TEXT))
        named = self.entries(snapshot)
        self.assertEqual(
            named["coreweave"]["covers"],
            {"offerings": {"serverless": 2}, "unsettled": 0, "comparisons": []},
        )
        self.assertEqual(
            named["fireworks"]["covers"]["offerings"], {"dedicated": 2, "serverless": 2}
        )
        # A base whose targets are unconfirmed is no offer and counts on its own.
        matrix = fw.MATRIX_TEXT.replace("Alpha", "Alpha Pro").replace(
            "Beta", "Beta Pro"
        )
        unsettled = refresh.run(replay=pages({fw.MATRIX: matrix}), now=DAY[0])
        (entry,) = [
            entry
            for entry in unsettled["report"]["inventory"]
            if entry["source"] == "fireworks"
        ]
        self.assertEqual(
            entry["covers"],
            {
                "offerings": {"dedicated": 2},
                "unsettled": 2,
                "comparisons": [],
            },
        )
        self.assertIn(
            "| 2 dedicated offers, 2 unsettled bases |",
            refresh.summary(unsettled["report"]),
        )
        # The API can deny a base for both deployment types. It counts once.
        models = [
            fw.model("alpha", serverless=False, lora=False),
            fw.model("beta"),
            fw.model("delta", serverless=False),
        ]
        api = {"url": fw.API, "text": json.dumps({"models": models})}
        denied = refresh.run(
            sources={"fireworks": {"api_key": "test-key"}},
            replay=[*pages(), api, api],
            now=DAY[0],
        )["snapshot"]
        self.assertEqual(
            [
                r["key"][2:4]
                for r in denied["data"]["fireworks"]["records"]
                if r["kind"] == "review"
            ],
            [["dedicated", fw.BASE + "alpha"], ["serverless", fw.BASE + "alpha"]],
        )
        self.assertEqual(self.entries(denied)["fireworks"]["covers"]["unsettled"], 1)
        # A withdrawn offer no longer counts.
        gone = cw.GUIDE_TEXT.replace(cw.SECOND + "\n", "")
        snapshot = self.after((1, gone), snapshot=snapshot)
        self.assertEqual(
            self.entries(snapshot)["coreweave"]["covers"]["offerings"],
            {"serverless": 1},
        )

    def test_a_board_counts_its_scores_by_edition(self):
        snapshot = refresh.run(
            sources=KEY, replay=scores(aa.board([aa.FORGE, aa.ANVIL])), now=DAY[0]
        )["snapshot"]
        entry = self.entries(snapshot)["artificial_analysis"]
        self.assertEqual(
            entry["covers"]["comparisons"][-1],
            {
                "view": "index",
                "scope": "coding",
                "benchmark": "AA Coding Agent Index",
                "version": "2.1",
                "results": 2,
            },
        )
        self.assertEqual(
            [row["results"] for row in entry["covers"]["comparisons"]], [2, 2, 2, 2]
        )
        self.assertNotIn("test-key", json.dumps(entry))
        # A retired edition stays in the snapshot for ranking and no longer counts.
        newer = scores(aa.board([aa.FORGE, aa.ANVIL], version="2.2"))
        held = refresh.run(snapshot, sources=KEY, replay=newer, now=DAY[1])
        moved = refresh.run(
            snapshot,
            sources=KEY,
            replay=newer,
            now=DAY[1],
            approved=[item["id"] for item in held["report"]["review"]],
        )["snapshot"]
        self.assertEqual(len(refresh.evaluations(moved)), 6)
        covers = self.entries(moved)["artificial_analysis"]["covers"]
        self.assertEqual(
            sorted((row["version"], row["results"]) for row in covers["comparisons"]),
            [("2.0", 2), ("2.2", 2), ("4.1", 2), ("AA Coding Agent Index 2.2", 2)],
        )

    def test_a_held_source_names_the_items_that_wait_for_a_maintainer(self):
        snapshot = self.after((0, cw.GUIDE_TEXT), (1, MOVED))
        entry = self.entries(snapshot)["coreweave"]
        self.assertEqual(entry["status"], "held")
        self.assertEqual(entry["waiting"], snapshot["health"]["coreweave"]["review"])
        self.assertEqual(len(entry["waiting"]), 1)
        entry["waiting"].clear()
        self.assertEqual(len(snapshot["health"]["coreweave"]["review"]), 1)
        # A later run that cannot read the guide leaves the item waiting.
        renamed = cw.GUIDE_TEXT.replace("Maximum LoRA Rank", "Training Rank")
        failed = self.entries(self.after((2, renamed), snapshot=snapshot))["coreweave"]
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["waiting"], snapshot["health"]["coreweave"]["review"])

    def test_a_source_of_another_version_is_listed_and_not_described(self):
        snapshot = self.after((0, cw.GUIDE_TEXT))
        unknown = resealed(
            snapshot,
            data={"elsewhere": snapshot["data"]["coreweave"]},
            health={"elsewhere": snapshot["health"]["coreweave"]},
        )
        entry = self.entries(unknown)["elsewhere"]
        self.assertEqual(entry["title"], "Unknown source: elsewhere")
        self.assertEqual((entry["refreshed"], entry["manual_steps"]), ("unknown", []))
        self.assertEqual((entry["confirmed_at"], entry["covers"]), (DAY[0], None))
        report = refresh.run(unknown, replay=pages(), now=DAY[1])["report"]
        self.assertIn(
            "| `Unknown source: elsewhere` | unknown | 2026-12-20 |  |  |  |  |",
            refresh.summary(report),
        )
        # Its records and runs can have a shape that this version does not know.
        foreign = {
            **snapshot["data"]["coreweave"],
            "records": [{"key": ["score", "x"], "kind": "score", "value": {}}],
            "editions": [{"key": ["x"]}],
        }
        for runs in (12, [DAY[0]], [{"when": DAY[0]}], [{"at": "2026-12-20"}]):
            with self.subTest(runs=runs):
                state = {**snapshot["health"]["coreweave"], "runs": runs}
                unknown = resealed(
                    unknown, data={"elsewhere": foreign}, health={"elsewhere": state}
                )
                entry = self.entries(unknown)["elsewhere"]
                self.assertEqual((entry["covers"], entry["runs"]), (None, None))
                result = refresh.run(unknown, replay=pages(), now=DAY[1])["snapshot"]
                self.assertEqual(result["data"]["elsewhere"], foreign)
                self.assertEqual(result["health"]["elsewhere"]["runs"], runs)
        # A name cannot break the summary either. No run collects this source,
        # so it turns stale.
        name = "[else|where](https://example.org)"
        named = resealed(unknown, health={name: snapshot["health"]["coreweave"]})
        text = refresh.summary(refresh.run(named, replay=pages(), now=DAY[3])["report"])
        quoted = name.replace("|", "\\|")
        self.assertIn(f"| `Unknown source: {quoted}` | unknown |", text)
        self.assertIn(
            f"\n- `{name}`: stale, current. Last confirmed {DAY[0]}, 0 ", text
        )

    def test_each_run_reports_and_summarizes_every_source(self):
        result = refresh.run(replay=pages(), now=DAY[0])
        report = result["report"]
        self.assertEqual(report["inventory"], refresh.inventory(result["snapshot"]))
        text = refresh.summary(report)
        table = text.partition("### Sources")[2].strip().splitlines()
        self.assertEqual(len(table), 2 + len(report["inventory"]))
        self.assertEqual({row.count("|") for row in table}, {8})
        for row, entry in zip(table[2:], report["inventory"]):
            for told_as in ("title", "reason", "leaves_out"):
                self.assertIn(entry[told_as] or "", row)
            self.assertTrue(row.endswith(f"| {' '.join(entry['manual_steps'])} |"))
        self.assertIn("| daily | 2026-12-20 | 1 of 1 | 2 serverless offers |", table[2])
        by_source = {
            entry["source"]: row for row, entry in zip(table[2:], report["inventory"])
        }
        self.assertIn("| on demand. The API needs a Free", by_source[MODELS])
        self.assertIn("Check new host matches", by_source[MODELS])
        self.assertIn(
            "| on demand. The API needs a Pro", by_source["artificial_analysis"]
        )
        self.assertIn(
            "published copy. | never |  |  | AA's other boards",
            by_source["artificial_analysis"],
        )
        day = refresh.bundled()["health"]["qwen_card"]["confirmed_at"][:10]
        runs = r"\d+ of \d+[^|]*"
        holds = r"\d+ comparisons?, \d+ results"
        self.assertRegex(by_source["qwen_card"], rf"\| {day} \| {runs}\| {holds} \|")
        for rule_url in {r.source_url for r in access.PUBLISHED}:
            (row,) = [line for line in table if f"]({rule_url})" in line]
            self.assertIn("| by hand. ", row)
            self.assertIn("| 2026-12-22 |  | 108 access rules in 2 snapshots |", row)
        # Later runs add how often a source was confirmed, and the longest gap.
        moved = refresh.run(
            result["snapshot"], replay=pages({cw.GUIDE: MOVED}), now=DAY[1]
        )
        moved = refresh.run(
            moved["snapshot"],
            replay=pages({cw.GUIDE: MOVED}),
            now="2026-12-24T08:20:00Z",
        )
        text = refresh.summary(moved["report"])
        self.assertIn(
            f"| [CoreWeave's serverless LoRA guide]({cw.GUIDE}) | daily | 2026-12-20 "
            "| 1 of 3, longest gap 98.3 h | 2 serverless offers |",
            text,
        )
        self.assertIn(
            "| daily | 2026-12-24 | 3 of 3, longest gap 74.3 h. Pages changed "
            "on 0 of 2 comparable runs, 0 rejections, 0 stops |",
            text,
        )
        self.assertIn("| 4 comparisons, 16 results |", text)
        # A report that an earlier version saved lists no sources.
        del report["inventory"]
        self.assertNotIn("### Sources", refresh.summary(report))


if __name__ == "__main__":
    unittest.main()
