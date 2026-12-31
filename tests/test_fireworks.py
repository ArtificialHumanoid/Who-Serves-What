"""Exercise Fireworks discovery without contacting the provider."""

import io
import json
import unittest
from datetime import datetime, timezone
from itertools import permutations, product
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

from who_serves_what import _sources, fireworks, providers

GUIDE = "https://docs.fireworks.ai/serverless/specialized-model-inference/overview"
MATRIX = "https://docs.fireworks.ai/models/serving-compatibility"
IMPORT = "https://docs.fireworks.ai/models/uploading-custom-models"
DEPLOYMENT = "https://docs.fireworks.ai/fine-tuning/deploying-loras"
TRAINING = "https://docs.fireworks.ai/fine-tuning/models"
API = "https://api.fireworks.ai/v1/accounts/fireworks/models"
BASE = "accounts/fireworks/models/"

# Synthetic models and different per-base limits catch hardcoded catalog rows.
GUIDE_TEXT = """
## Supported models and limits
| Base model | Model ID | Max LoRA rank | Max adapters loaded at a time |
| - | - | - | - |
| Alpha | `accounts/fireworks/models/alpha` | 32 | 3 |
| Beta | `accounts/fireworks/models/beta` | 128 | 2 |

You can load any compatible adapter, whether you trained it on Fireworks or elsewhere and [imported it](#import).

## Get started
> If you trained an adapter elsewhere, import it as a PEFT folder. The rank must be between 4 and 64.

## Pricing
| Model | Price |
| - | - |
| Other | $2 |
"""

MATRIX_TEXT = """
### Live merge
| LoRA target | Alpha |
| - | - |
| Experts | ✅ |

### What loads on SMI
| Base model | Attention | Attention indexer | Routed experts (shared-outer) | Routed experts (per-expert) |
| - | - | - | - | - |
| Beta | ✅ | — | ✅ | ❌ |
| Alpha | ✅ | Ignored | ❌ | ❌ |

## Other methods
| Extra | Column |
| - | - |
| Irrelevant | ❌ |
"""

# Dedicated ranks differ from the serverless ones, so neither can stand in.
IMPORT_TEXT = """
## Importing trained models
> Uploaded LoRA adapters can be deployed to on-demand (dedicated) deployments. Some can also be served on serverless.

### Requirements
* `r` - The number of LoRA ranks. Must be an integer between 8 and 48, inclusive
* `target_modules` - A list of target modules
"""

# The upload ceiling, the default on dedicated GPUs, and the serverless
# limit are three different facts, even when two of them happen to agree.
IMPORT_WITH_LIMITS = IMPORT_TEXT.replace(
    "48, inclusive",
    "96, inclusive. Multi-LoRA deployments load adapters up to rank 32 by default, "
    "and a deployment shape can set a different limit. "
    "Serverless loads adapters up to rank 64.",
)

DEPLOYMENT_TEXT = """
# Deploying trained models
> This page covers deploying trained LoRA models, whether created on the Fireworks platform or imported, to **on-demand (dedicated) deployments**. See the guide.
"""

TRAINING_TEXT = """
## Model IDs
Every base model you can train.

| Base model | Model ID | Serverless Training | Dedicated Training | Dedicated RL |
| - | - | - | - | - |
| Alpha | `accounts/fireworks/models/alpha` | — | LoRA, full-parameter | — |
| Delta | `accounts/fireworks/models/delta` | Yes | LoRA | LoRA |
| Epsilon | `accounts/fireworks/models/epsilon` | — | full-parameter | — |
| Zeta | `accounts/fireworks/models/zeta` | Yes | — | — |

## Next steps
"""


SMI = "### What loads on SMI\n"
MODELS = ("Alpha", "Beta")
TARGETS = (
    "Attention",
    "Attention indexer",
    "Routed experts (shared-outer)",
    "Routed experts (per-expert)",
)
MARKS = {"Alpha": ("✅", "Ignored", "❌", "❌"), "Beta": ("✅", "—", "✅", "❌")}


def grid(models=MODELS, targets=TARGETS, *, transpose=False, index=0, blank=False):
    """Lay out the same intersections in any row and column order."""
    labels, fields = (targets, models) if transpose else (models, targets)
    heading = "LoRA target" if transpose else "Base model"

    def row(label, cells):
        cells = list(cells)
        cells.insert(index, label)
        return "| " + " | ".join(cells) + " |\n"

    text = row("" if blank else heading, fields) + row("-", ["-"] * len(fields))
    for label in labels:
        cells = []
        for field in fields:
            name, target = (field, label) if transpose else (label, field)
            cells.append(MARKS[name][TARGETS.index(target)])
        text += row(label, cells)
    return text


def model(name, serverless=True, lora=True, **overrides):
    return {
        "name": BASE + name,
        "public": True,
        "kind": "HF_BASE_MODEL",
        "supportsServerlessLora": serverless,
        "supportsLora": lora,
        **overrides,
    }


def bases(result, deployment="serverless"):
    return [
        row["base_id"].removeprefix(BASE)
        for row in result["offerings"]
        if row["deployment"] == deployment
    ]


def reasons(result):
    return {
        (row["base_id"].removeprefix(BASE), row["deployment"]): row["reason"]
        for row in result["review"]
    }


class FireworksTests(unittest.TestCase):
    def setUp(self):
        self.docs = {
            GUIDE: GUIDE_TEXT,
            MATRIX: MATRIX_TEXT,
            IMPORT: IMPORT_TEXT,
            DEPLOYMENT: DEPLOYMENT_TEXT,
            TRAINING: TRAINING_TEXT,
        }
        self.pages = {}
        self.requests = []
        stub = patch("urllib.request.OpenerDirector.open", side_effect=self.respond)
        stub.start()
        self.addCleanup(stub.stop)

    def respond(self, request, *, timeout):
        self.assertGreater(timeout, 0)
        url = request.full_url
        self.requests.append(url)
        self.assertEqual(request.get_method(), "GET")
        if url.removesuffix(".md") in self.docs:
            self.assertTrue(url.endswith(".md"))
            self.assertFalse(request.has_header("Authorization"))
            text = self.docs[url.removesuffix(".md")]
        else:
            self.assertEqual(url.partition("?")[0], API)
            self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["pageSize"], ["100"])
            page = self.pages[query.get("pageToken", [""])[0]]
            if isinstance(page, Exception):
                raise page
            text = page if isinstance(page, str) else json.dumps(page)
        response = io.BytesIO(text.encode())
        response.status = 200
        return response

    def test_public_guides_return_json_and_distinguish_ignored_from_blocked(self):
        result = fireworks.collect()
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(
            datetime.fromisoformat(result["checked_at"]).tzinfo, timezone.utc
        )
        self.assertEqual(
            {url.partition("#")[0] for url in result["sources"].values()},
            set(self.docs),
        )
        self.assertEqual(len(self.requests), 5)
        self.assertEqual(result["review"], [])
        alpha, beta = result["offerings"][:2]
        self.assertEqual(
            alpha,
            {
                "host": "Fireworks",
                "deployment": "serverless",
                "base_id": BASE + "alpha",
                "base_name": "Alpha",
                "adapter_support": "external",
                "min_rank": 4,
                "max_rank": 32,
                "max_loaded_adapters": 3,
                "targets": {
                    "Attention": "supported",
                    "Attention indexer": "ignored",
                    "Routed experts, shared-outer layout": "blocked",
                    "Routed experts, per-expert layout": "blocked",
                },
            },
        )
        self.assertEqual(beta["max_rank"], 64)
        self.assertEqual(beta["max_loaded_adapters"], 2)
        self.assertEqual(beta["targets"]["Attention indexer"], "unspecified")
        self.assertEqual(
            beta["targets"]["Routed experts, shared-outer layout"], "supported"
        )

    def test_every_axis_position_and_permutation_preserves_adapter_decisions(self):
        def decisions(report):
            return [
                providers.compare(
                    offer["base_id"],
                    reports={"Fireworks": report},
                    deployment="serverless",
                    adapter_version="Example/Adapter@v1",
                    rank=8,
                    targets=(target,),
                    workload=providers.Workload(10, 10, settings="Synthetic"),
                )["eligible"]
                for offer in report["offerings"][:2]
                for target in sorted(offer["targets"])
            ]

        expected = fireworks.collect()
        routes = decisions(expected)
        for transpose, width in ((False, len(TARGETS) + 1), (True, len(MODELS) + 1)):
            for models, targets, index, blank in product(
                permutations(MODELS), permutations(TARGETS), range(width), (False, True)
            ):
                text = grid(
                    models, targets, transpose=transpose, index=index, blank=blank
                )
                self.docs[MATRIX] = SMI + text
                actual = fireworks.collect()
                self.assertEqual(actual["offerings"], expected["offerings"], text)
                self.assertEqual(decisions(actual), routes, text)

    def test_only_a_unique_smi_section_can_establish_scope(self):
        link = f"[What loads on SMI]({MATRIX}.md#smi-compatibility)"
        self.docs[GUIDE] += "\n" + link + "\n" + link
        renamed = "#### SMI compatibility\n" + grid()
        sample = "```md\n" + SMI + grid() + "```\n"
        self.docs[MATRIX] = sample + renamed + "### Live merge\n" + grid()
        report = fireworks.collect()
        self.assertEqual(bases(report), ["alpha", "beta"])
        self.assertEqual(
            report["sources"]["compatibility"], MATRIX + "#smi-compatibility"
        )
        for text in (
            sample,
            renamed * 2,
            SMI + grid(),
            renamed + SMI + grid(),
            "## Dedicated deployments\n" + renamed,
            "#### SMI compatibility\n## Another method\n" + grid(),
        ):
            with self.subTest(text=text), self.assertRaises(fireworks.CollectionError):
                self.docs[MATRIX] = text
                fireworks.collect()
        self.docs[MATRIX] = renamed
        for replaced in (
            link.replace("docs.", "other."),
            link + link.replace("compatibility)", "limits)"),
        ):
            self.docs[GUIDE] = GUIDE_TEXT + replaced
            with (
                self.subTest(link=replaced),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect()

    def test_a_link_cannot_approve_a_condition_on_the_table_or_its_parents(self):
        parent = "## LoRA adapters with multi-LoRA and SMI\n"
        self.docs[MATRIX] = (
            "# Serving compatibility for custom models and LoRA adapters\n"
            + parent
            + SMI
            + grid()
        )
        self.assertEqual(bases(fireworks.collect()), ["alpha", "beta"])
        for title, path in (
            ("SMI for adapters trained on Fireworks only", ""),
            ("Adapters that do not load on SMI", ""),
            ("SMI examples", ""),
            ("What loads on SMI", "## Only adapters trained on Fireworks\n"),
            ("What loads on SMI", "# Examples\n" + parent),
        ):
            anchor = title.lower().replace(" ", "-")
            self.docs[GUIDE] = (
                GUIDE_TEXT + f"\n[What loads on SMI]({MATRIX}.md#{anchor})"
            )
            self.docs[MATRIX] = f"{path}### {title}\n" + grid()
            with (
                self.subTest(title=title, path=path),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect()

    def test_qualifications_in_the_introduction_apply_only_to_their_section(self):
        parent = "## LoRA adapters with multi-LoRA and SMI\n"
        condition = "Only adapters trained on Fireworks can use the following table.\n"
        for preface in (
            condition,
            condition + parent,
            condition + "### Live merge\n",
            parent + condition,
            parent + condition + "### Notes\n",
        ):
            with (
                self.subTest(preface=preface),
                self.assertRaises(fireworks.CollectionError),
            ):
                self.docs[MATRIX] = preface + SMI + grid()
                fireworks.collect()

        # Prose under a sibling and changes in a separate table do not qualify SMI.
        self.docs[MATRIX] = (
            parent + grid() + "\n### Live merge\n" + condition + SMI + grid()
        )
        self.assertEqual(bases(fireworks.collect()), ["alpha", "beta"])

    def test_site_metadata_does_not_hide_a_new_page_wide_condition(self):
        metadata = "---\nagent:\n  endpoint: /search\n---\n"
        self.docs[MATRIX] = metadata + MATRIX_TEXT
        self.assertEqual(bases(fireworks.collect()), ["alpha", "beta"])
        self.docs[MATRIX] = (
            metadata + "For locally trained adapters only.\n" + MATRIX_TEXT
        )
        with self.assertRaises(fireworks.CollectionError):
            fireworks.collect()

    def test_only_compatibility_links_can_identify_a_moved_section(self):
        unrelated = (
            f"\n[SMI FAQ]({MATRIX}#smi-faq)\n[Examples]({MATRIX}.md#smi-examples)\n"
        )
        self.docs[GUIDE] = GUIDE_TEXT + unrelated
        self.docs[MATRIX] = SMI + grid() + "\n### SMI FAQ\n### SMI examples\n" + grid()
        self.assertEqual(bases(fireworks.collect()), ["alpha", "beta"])
        for title in ("SMI examples", "SMI compatibility"):
            self.docs[GUIDE] = (
                GUIDE_TEXT + f"\n[Examples]({MATRIX}#{title.lower().replace(' ', '-')})"
            )
            self.docs[MATRIX] = f"### {title}\n" + grid()
            with (
                self.subTest(title=title),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect()

    def test_guide_examples_and_images_cannot_redirect_a_compatibility_link(self):
        example = f"[What loads on SMI]({MATRIX}#smi-examples)"
        self.docs[GUIDE] = GUIDE_TEXT + (
            f"\n```md\n{example}\n```\nUse `{example}`.\n!{example}\n"
            f"\n[What loads on SMI `FAQ`]({MATRIX}#smi-faq)\n"
            '[SMI compatibility](/models/serving-compatibility#smi-compatibility "details")\n'
        )
        self.docs[MATRIX] = "### SMI compatibility\n" + grid()
        self.assertEqual(bases(fireworks.collect()), ["alpha", "beta"])

    def test_relative_and_absolute_links_agree_or_fail_together(self):
        moved = "### Adapter support\n" + grid()
        absolute = f"[What loads on SMI]({MATRIX}.md#adapter-support)"
        for page in (
            MATRIX,
            "/models/serving-compatibility.md",
            "../../models/serving-compatibility",
        ):
            with self.subTest(page=page):
                link = f"[**What loads on SMI**]({page}#adapter-support)"
                self.docs[GUIDE] = GUIDE_TEXT + "\n" + link
                self.docs[MATRIX] = moved
                result = fireworks.collect()
                self.assertEqual(
                    result["sources"]["compatibility"], MATRIX + "#adapter-support"
                )
                self.docs[GUIDE] += "\n" + absolute
                self.assertEqual(fireworks.collect()["offerings"], result["offerings"])
                self.docs[GUIDE] = GUIDE_TEXT + "\n" + link
                self.docs[MATRIX] = SMI + grid().replace("Ignored", "✅") + "\n" + moved
                with self.assertRaises(fireworks.CollectionError):
                    fireworks.collect()

    def test_an_explicit_compatibility_link_must_point_to_the_known_page(self):
        self.docs[MATRIX] = SMI + grid()
        for destination in (
            MATRIX,
            "//other.example/models/serving-compatibility#what-loads-on-smi",
            "/another-page#what-loads-on-smi",
            "https://[invalid/models/serving-compatibility#what-loads-on-smi",
        ):
            self.docs[GUIDE] = GUIDE_TEXT + f"\n[What loads on SMI]({destination})"
            with (
                self.subTest(destination=destination),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect()

    def test_only_unambiguous_fragments_with_a_shared_axis_combine(self):
        expected = fireworks.collect()["offerings"]
        for pieces in (
            [grid(models=[m], index=3) for m in MODELS],
            [grid(targets=TARGETS[:2]), grid(targets=TARGETS[2:], transpose=True)],
        ):
            self.docs[MATRIX] = SMI + "\n".join(pieces)
            self.assertEqual(fireworks.collect()["offerings"], expected)
        for text in (
            grid() + "\n" + grid(),
            grid(targets=TARGETS[:2]) + "\n" + grid(targets=TARGETS[1:]),
            grid(models=["Alpha"], targets=TARGETS[:1]) + "\n" + grid(models=["Beta"]),
            grid(models=["Alpha"]) + "\n#### Dedicated\n" + grid(models=["Beta"]),
            grid() + "\nOnly for adapters trained on Fireworks.",
            grid() + "\n❌ means ignored.",
            grid().replace("Attention indexer", "Attention (beta)"),
            grid().replace("Attention indexer", "**ATTENTION**"),
            grid().replace("Alpha", "__Beta__"),
            grid().replace("Base model", "LoRA target"),
            grid(blank=True).replace("Beta", "beta"),
            grid(blank=True).replace("Attention indexer", ""),
            grid().replace("- | - |", "x | - |"),
            grid().replace("| ✅ |", "|  |"),
            grid().replace("| ✅ |", "| ✅* |"),
            grid()
            .replace("Attention indexer", "Dense MLP layers")
            .replace("Attention", "Shared expert")
            .replace("—", "Not applicable"),
            grid().replace(
                "Routed experts (per-expert)", "Routed experts, shared-outer layout"
            ),
        ):
            self.docs[MATRIX] = SMI + text
            with self.subTest(text=text), self.assertRaises(fireworks.CollectionError):
                fireworks.collect()

    def test_labels_keep_model_qualifiers_and_reject_guide_collisions(self):
        expected = fireworks.collect()["offerings"]
        self.docs[GUIDE] = GUIDE_TEXT.replace("| Alpha |", "| **Alpha** |")
        self.docs[MATRIX] = SMI.replace("###", "#####") + grid(index=2).replace(
            "Beta", "_Beta_"
        ).replace("Base model", "**MODEL name**").replace(
            "Attention indexer", "_ATTENTION   indexer_"
        )
        self.assertEqual(fireworks.collect()["offerings"], expected)
        for other in ("beta", "Beta (preview)", "Beta 2", "Beta*"):
            self.docs[MATRIX] = SMI + grid().replace("Beta", other)
            self.assertEqual(bases(fireworks.collect()), ["alpha"])
        self.docs[GUIDE] = GUIDE_TEXT.replace("| Alpha |", "| *Beta* |")
        self.docs[MATRIX] = MATRIX_TEXT
        with self.assertRaises(fireworks.CollectionError):
            fireworks.collect()

    def test_a_blank_axis_cannot_choose_between_identical_vocabularies(self):
        self.docs[GUIDE] = GUIDE_TEXT.replace("Alpha", "Attention").replace(
            "Beta", "Shared expert"
        )
        self.docs[MATRIX] = SMI + (
            "| | Attention | Shared expert |\n| - | - | - |\n"
            "| Shared expert | ❌ | ✅ |\n| Attention | ✅ | ❌ |"
        )
        with self.assertRaises(fireworks.CollectionError):
            fireworks.collect()

    def test_dedicated_offerings_need_a_base_that_takes_lora(self):
        result = fireworks.collect()
        self.assertEqual(bases(result, "dedicated"), ["alpha", "delta"])
        self.assertEqual(
            result["offerings"][-1],
            {
                "host": "Fireworks",
                "deployment": "dedicated",
                "base_id": BASE + "delta",
                "base_name": "Delta",
                "adapter_support": "external",
                "min_rank": 8,
                "max_rank": 48,
                "max_loaded_adapters": None,
                "targets": None,
            },
        )

    def test_import_rank_is_separate_from_the_default_and_serverless_limits(self):
        self.docs[IMPORT] = IMPORT_WITH_LIMITS
        result = fireworks.collect()
        for offer in result["offerings"]:
            if offer["deployment"] == "dedicated":
                self.assertEqual((offer["min_rank"], offer["max_rank"]), (8, 96))
                self.assertEqual(offer["default_max_rank"], 32)
            else:
                self.assertNotIn("default_max_rank", offer)
        self.assertEqual(result["offerings"][1]["max_rank"], 64)
        for invalid in (
            "96, inclusive. Only some models accept external imports.",
            "96, inclusive. The rank must also be below 16.",
            "96, inclusive. Multi-LoRA deployments may differ.",
        ):
            with (
                self.subTest(invalid=invalid),
                self.assertRaises(fireworks.CollectionError),
            ):
                self.docs[IMPORT] = IMPORT_TEXT.replace("48, inclusive", invalid)
                fireworks.collect()
        for old, new in (
            ("rank 32", "rank 128"),
            ("rank 64", "rank 16"),
            ("Must be an integer", "Must not be an integer"),
            (
                "Must be an integer",
                "Must be an integer between 1 and 8, inclusive. Must be an integer",
            ),
        ):
            with self.subTest(new=new), self.assertRaises(fireworks.CollectionError):
                self.docs[IMPORT] = IMPORT_WITH_LIMITS.replace(old, new)
                fireworks.collect()

    def test_wrapping_an_import_rule_cannot_hide_a_limit_or_a_condition(self):
        self.docs[IMPORT] = IMPORT_WITH_LIMITS
        expected = fireworks.collect()["offerings"]
        for marker in ("*", "-", "+"):
            with self.subTest(marker=marker):
                self.docs[IMPORT] = (
                    IMPORT_WITH_LIMITS.replace("* `r`", marker + "  `r`")
                    .replace("inclusive. Multi-", "inclusive.\n  Multi-")
                    .replace("Serverless loads", "Serverless\n  loads")
                )
                self.docs[GUIDE] = GUIDE_TEXT.replace("The rank", "\n> The   rank")
                self.assertEqual(fireworks.collect()["offerings"], expected)

        self.docs[GUIDE] = GUIDE_TEXT.replace("elsewhere and", "elsewhere\n and")
        for indent in ("", " ", "  ", "   "):
            with self.subTest(indent=indent):
                self.docs[IMPORT] = IMPORT_WITH_LIMITS.replace(
                    "\n* ", f"\n{indent}* "
                ).replace("inclusive. ", f"inclusive.\n\n{indent}  ")
                self.assertEqual(fireworks.collect()["offerings"], expected)

        self.docs.update({GUIDE: GUIDE_TEXT, IMPORT: IMPORT_TEXT})
        for url, rule in (
            (IMPORT, IMPORT_WITH_LIMITS.replace("* `r`", "    * `r`")),
            (IMPORT, IMPORT_TEXT.replace("inclusive", "inclusive.\n\n  In beta.")),
            (
                IMPORT,
                IMPORT_TEXT.replace("* `r`", "  * `r`").replace(
                    "inclusive", "inclusive.\n\n    Only on Alpha."
                ),
            ),
            (
                IMPORT,
                IMPORT_TEXT.replace("inclusive", "inclusive.\n  * Only on Alpha."),
            ),
            (
                IMPORT,
                IMPORT_TEXT.replace("* `r`", "*  `r`").replace(
                    "inclusive", "inclusive.\n  * Only on Alpha."
                ),
            ),
            (IMPORT, IMPORT_TEXT.replace("inclusive", "inclusive.\n  Only on Alpha.")),
            (IMPORT, IMPORT_WITH_LIMITS.replace("rank 64.", "rank 64.\n  In beta.")),
            (
                IMPORT,
                IMPORT_TEXT.replace("The number of LoRA ranks.", "For Beta only."),
            ),
            (
                IMPORT,
                IMPORT_TEXT.replace("inclusive", "inclusive.\n* `r` - See below."),
            ),
            (GUIDE, GUIDE_TEXT.replace("and 64.", "and 64. Only on Alpha.")),
            (GUIDE, GUIDE_TEXT.replace("and 64.", "and 64.\n> Except on Beta.")),
            (GUIDE, GUIDE_TEXT.replace("and 64.", "and 64.\n> * Except on Beta.")),
            (GUIDE, GUIDE_TEXT.replace("The rank", "For Alpha only, the rank")),
            (GUIDE, GUIDE_TEXT.replace("elsewhere and", "elsewhere only on Alpha and")),
            (
                GUIDE,
                GUIDE_TEXT.replace("elsewhere and", "elsewhere\n except on Beta and"),
            ),
        ):
            with (
                self.subTest(url=url, rule=rule),
                patch.dict(self.docs, {url: rule}),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect()

    def test_the_import_statements_can_wrap_but_cannot_restrict_which_bases_qualify(
        self,
    ):
        expected = fireworks.collect()["offerings"]
        self.docs[GUIDE] = GUIDE_TEXT.replace("[imported it](#import)", "imported it")
        self.docs[IMPORT] = IMPORT_TEXT.replace(
            "deployed to on-demand", "deployed to\n> on-demand"
        )
        self.docs[DEPLOYMENT] = DEPLOYMENT_TEXT.replace(
            "imported, to **on-demand (dedicated) deployments**. See the guide.",
            "imported, to on-demand (dedicated) deployments.\n> See the [guide](#guide).",
        )
        self.assertEqual(fireworks.collect()["offerings"], expected)
        for url, rule in (
            (IMPORT, IMPORT_TEXT.replace("Some can", "Only on Alpha. Some can")),
            (DEPLOYMENT, DEPLOYMENT_TEXT.replace("See", "\n> Except on Delta. See")),
            (DEPLOYMENT, DEPLOYMENT_TEXT * 2),
            (
                IMPORT,
                IMPORT_TEXT + "\n> Uploaded LoRA adapters cannot be deployed on Delta.",
            ),
            (
                GUIDE,
                GUIDE_TEXT.replace(
                    "## Get started",
                    "You can load any compatible adapter only if trained on Fireworks."
                    "\n\n## Get started",
                ),
            ),
        ):
            with (
                self.subTest(url=url, rule=rule),
                patch.dict(self.docs, {url: rule}),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect()

    def test_new_and_withdrawn_models_follow_current_documents(self):
        for url in (GUIDE, MATRIX, TRAINING):
            text = self.docs[url].replace("Alpha", "Gamma").replace("/alpha", "/gamma")
            self.docs[url] = text.replace("\n", "\r\n")
        self.docs[IMPORT] = IMPORT_TEXT.replace("\n", "\r\n")
        result = fireworks.collect()
        self.assertEqual(bases(result), ["gamma", "beta"])
        self.assertEqual(bases(result, "dedicated"), ["gamma", "delta"])
        for url, withdrawn in ((GUIDE, "| Beta |"), (TRAINING, "| Delta |")):
            self.docs[url] = "\n".join(
                line for line in self.docs[url].splitlines() if withdrawn not in line
            )
        result = fireworks.collect()
        self.assertEqual(bases(result), ["gamma"])
        self.assertEqual(bases(result, "dedicated"), ["gamma"])

    def test_missing_target_row_or_incompatible_rank_requires_review(self):
        for guide, matrix, reason in [
            (
                GUIDE_TEXT,
                MATRIX_TEXT.replace("Alpha", "Alpha Pro"),
                "targets_unconfirmed",
            ),
            (GUIDE_TEXT.replace("32", "2"), MATRIX_TEXT, "incompatible_rank"),
        ]:
            with self.subTest(reason=reason):
                self.docs |= {GUIDE: guide, MATRIX: matrix}
                result = fireworks.collect()
                self.assertEqual(bases(result), ["beta"])
                self.assertEqual(reasons(result), {("alpha", "serverless"): reason})
                # The serverless problem leaves the dedicated offering in place.
                self.assertEqual(bases(result, "dedicated"), ["alpha", "delta"])

    def test_document_changes_cannot_silently_confirm_support(self):
        for bad in [
            "",
            GUIDE_TEXT.replace("or elsewhere", "only"),
            GUIDE_TEXT * 2,
            GUIDE_TEXT.replace("4 and 64.", "4 and 64, depending on the adapter."),
            "\n".join(
                line for line in GUIDE_TEXT.splitlines() if not line.startswith("|")
            ),
            GUIDE_TEXT.replace("You can load", "You cannot load"),
            GUIDE_TEXT.replace("128 | 2 |", "128 | 2"),
            GUIDE_TEXT.replace("| Beta |", "Beta |"),
            GUIDE_TEXT.replace("/beta`", "/beta"),
            GUIDE_TEXT.replace("Model ID", "Other"),
            GUIDE_TEXT.replace("4 and 64", "64 and 4"),
            GUIDE_TEXT.replace("/beta", "/alpha"),
            GUIDE_TEXT.replace("32 | 3", "32"),
            GUIDE_TEXT.replace("32", "thirty"),
            GUIDE_TEXT.replace("/beta", "/../beta"),
        ]:
            with self.subTest(guide=bad), self.assertRaises(fireworks.CollectionError):
                self.docs[GUIDE] = bad
                fireworks.collect()
        self.docs[GUIDE] = GUIDE_TEXT
        for bad in [
            "",
            MATRIX_TEXT.replace("❌", "?"),
            MATRIX_TEXT.replace("Base model", "Deployment"),
            MATRIX_TEXT.replace("Beta", "Alpha"),
            MATRIX_TEXT.replace("Attention indexer", "Attention"),
            MATRIX_TEXT.replace(
                "Attention indexer", "Routed experts, shared-outer layout"
            ),
            MATRIX_TEXT.replace("| — |", "|"),
            "### What loads on SMI\n| Base model |\n| - |\n| Alpha |",
        ]:
            with self.subTest(matrix=bad), self.assertRaises(fireworks.CollectionError):
                self.docs[MATRIX] = bad
                fireworks.collect()

    def test_dedicated_document_changes_cannot_silently_confirm_support(self):
        for url, text, changes in [
            (
                IMPORT,
                IMPORT_TEXT,
                [
                    ("can be deployed", "cannot be deployed"),
                    ("(dedicated) deployments.", "(dedicated) deployments in beta."),
                    ("## Importing", "## Training"),
                    ("8 and 48", "48 and 8"),
                    ("inclusive", "inclusive, on some bases"),
                    ("* `r` -", "* `rank` -"),
                ],
            ),
            (
                DEPLOYMENT,
                DEPLOYMENT_TEXT,
                [(" or imported", ""), ("on-demand (dedicated)", "serverless")],
            ),
            (
                TRAINING,
                TRAINING_TEXT,
                [
                    ("## Model IDs", "## Models"),
                    ("Dedicated Training", "Training"),
                    ("| LoRA | LoRA |", "| QLoRA | LoRA |"),
                    ("LoRA, full-parameter", "LoRA, —"),
                    ("/delta`", "/alpha`"),
                    ("/delta`", "/../delta`"),
                ],
            ),
        ]:
            for old, new in changes:
                self.assertIn(old, text)
                self.docs[url] = text.replace(old, new)
                with (
                    self.subTest(url=url, new=new),
                    self.assertRaises(fireworks.CollectionError),
                ):
                    fireworks.collect()
            self.docs[url] = text

    def test_empty_key_and_malformed_key_never_make_a_request(self):
        for value in ("", " ", "foo\nbar", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                fireworks.collect(api_key=value)
        self.assertEqual(self.requests, [])

    def test_no_redirect_or_partial_response_is_accepted(self):
        self.assertIsNone(
            _sources._NoRedirect().redirect_request(
                Request(API), None, 302, "Moved", {}, "https://other.example/"
            )
        )
        with patch("urllib.request.OpenerDirector.open") as get:
            get.return_value = io.BytesIO(GUIDE_TEXT.encode())
            get.return_value.status = 206
            with self.assertRaises(fireworks.CollectionError):
                fireworks.collect()

    def test_paginated_api_uses_public_bases_and_sends_disagreements_to_review(self):
        token = "private/+&?= token"
        self.pages = {
            "": {
                "models": [
                    model("alpha"),
                    model("hidden", public=False),
                    model("addon", kind="HF_PEFT_ADDON"),
                ],
                "nextPageToken": token,
            },
            token: {
                "models": [
                    model("beta", False),
                    model("new"),
                    model("delta", False, False),
                ]
            },
        }
        result = fireworks.collect(api_key="test-key")
        self.assertEqual(len(self.requests), 7)
        self.assertIn("model_api", result["sources"])
        self.assertNotIn(token, json.dumps(result))
        self.assertNotIn("test-key", json.dumps(result))
        self.assertEqual(bases(result), ["alpha"])
        self.assertEqual(bases(result, "dedicated"), ["alpha"])
        self.assertEqual(
            reasons(result),
            {
                ("beta", "serverless"): "api_disagrees",
                ("delta", "dedicated"): "api_disagrees",
                ("new", "serverless"): "import_unverified",
            },
        )

    def test_api_and_guide_agree_on_every_base(self):
        models = [model("alpha"), model("beta"), model("delta", False)]
        self.pages = {"": {"models": models, "nextPageToken": ""}}
        verified = fireworks.collect(api_key="test-key")
        self.assertEqual(verified["offerings"], fireworks.collect()["offerings"])
        self.assertEqual(verified["review"], [])

        # A serverless flag on a dedicated base can't add a serverless offering.
        models[-1] = model("delta")
        flagged = fireworks.collect(api_key="test-key")
        self.assertEqual(flagged["offerings"], verified["offerings"])
        self.assertEqual(
            reasons(flagged), {("delta", "serverless"): "import_unverified"}
        )

    def test_missing_api_confirmation_cannot_be_inferred(self):
        unknown = model("alpha")
        del unknown["supportsServerlessLora"], unknown["supportsLora"]
        self.pages = {"": {"models": [unknown, model("another", False)]}}
        result = fireworks.collect(api_key="test-key")
        self.assertEqual(result["offerings"], [])
        self.assertEqual(
            reasons(result),
            {
                ("alpha", "serverless"): "api_unconfirmed",
                ("beta", "serverless"): "api_unconfirmed",
                ("alpha", "dedicated"): "api_unconfirmed",
                ("delta", "dedicated"): "api_unconfirmed",
            },
        )

    def test_missing_api_field_across_all_bases_is_a_schema_failure(self):
        for field in ("supportsServerlessLora", "supportsLora"):
            unknown = model("beta")
            del unknown[field]
            self.pages = {"": {"models": [unknown]}}
            with (
                self.subTest(field=field),
                self.assertRaises(fireworks.CollectionError),
            ):
                fireworks.collect(api_key="test-key")

    def test_api_failures_do_not_return_partially_checked_results(self):
        first = {"models": [model("alpha")], "nextPageToken": "secret-token"}
        for invalid in [
            "not json",
            [],
            {},
            {"models": []},
            {"models": [None]},
            {"models": [model("alpha")]},
            {"models": [model("../invalid")]},
            {"models": [model("beta") | {"name": None}]},
            {"models": [model("beta", "true")]},
            {"models": [model("beta", lora="true")]},
            {"models": [model("beta")], "nextPageToken": "secret-token"},
            {"models": [model("beta")], "nextPageToken": 5},
            URLError("private test-key secret-token"),
            # A number too long to convert, nesting too deep to follow, and
            # a token that cannot be sent are failures of the source as well.
            '{"models": [], "total": ' + "9" * 5000 + "}",
            "[" * 100000,
            {"models": [model("beta")], "nextPageToken": "\ud83d"},
        ]:
            self.pages = {"": first, "secret-token": invalid}
            with (
                self.subTest(page=str(invalid)[:60]),
                self.assertRaises(fireworks.CollectionError) as failure,
            ):
                fireworks.collect(api_key="test-key")
            self.assertNotIn("test-key", str(failure.exception))
            self.assertNotIn("secret-token", str(failure.exception))
        self.assertEqual(
            str(failure.exception), "Invalid or repeated Fireworks pagination token"
        )


if __name__ == "__main__":
    unittest.main()
