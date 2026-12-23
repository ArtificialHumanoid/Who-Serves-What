"""Test CoreWeave discovery with synthetic documentation and no provider account."""

import io
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.error import URLError

from who_serves_what import CollectionError, coreweave, fireworks

GUIDE = "https://docs.coreweave.com/products/inference/serverless/lora"
FIRST = "| `Lab/Base-v2.1` | 12 |"
SECOND = "| `test-org/Next_2B` | 24 |"
GUIDE_TEXT = f"""
## Workflow
| Model | Training rank |
| - | - |
| Example | 4 |

## Supported base models

This is a limit for adapters you train elsewhere and upload.

| Model ID (for API usage) | Maximum LoRA Rank |
| - | - |
{FIRST}
{SECOND}

## LoRA requirements
* Saved in PEFT format as a `lora` type artifact.
* Stored in the `example-zone` storage region.
* Specify the base in the `example.base` metadata field.

## Add a LoRA
> [tab] Upload a LoRA you trained elsewhere
> Upload your own adapter.
> [tab] Train on this platform

### Pin an artifact version
Use a version number, and don't omit the version.

## Pricing
| Model | Rate |
| - | - |
| Unrelated | 100 |
"""


class CoreWeaveTests(unittest.TestCase):
    def setUp(self):
        self.guide = GUIDE_TEXT
        stub = patch("urllib.request.OpenerDirector.open", side_effect=self.respond)
        self.get = stub.start()
        self.addCleanup(stub.stop)

    def respond(self, request, *, timeout):
        self.assertGreater(timeout, 0)
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url, GUIDE + ".md")
        self.assertFalse(request.has_header("Authorization"))
        response = io.BytesIO(self.guide.encode())
        response.status = 200
        return response

    def test_external_import_limits_are_distinct_from_training_settings(self):
        report = coreweave.collect()
        self.get.assert_called_once()
        self.assertEqual(json.loads(json.dumps(report)), report)
        self.assertEqual(
            datetime.fromisoformat(report["checked_at"]).tzinfo, timezone.utc
        )
        self.assertEqual(report["sources"], {"guide": GUIDE})
        self.assertEqual(report["review"], [])
        first, second = report["offerings"]
        self.assertEqual(
            first,
            {
                "host": "CoreWeave",
                "deployment": "serverless",
                "base_id": "Lab/Base-v2.1",
                "base_name": "Base-v2.1",
                "adapter_support": "external",
                "min_rank": None,
                "max_rank": 12,
                "max_loaded_adapters": None,
                "targets": None,
                "upload_requirements": {
                    "format": "PEFT",
                    "artifact_type": "lora",
                    "storage_region": "example-zone",
                    "base_model_field": "example.base",
                    "explicit_version": True,
                },
            },
        )
        self.assertEqual(second["base_id"], "test-org/Next_2B")
        self.assertEqual(second["max_rank"], 24)
        self.assertEqual(second["upload_requirements"], first["upload_requirements"])

    def test_model_additions_withdrawals_and_updated_limits_follow_the_guide(self):
        self.guide = self.guide.replace(SECOND, "| New/Model | 48 |").replace(
            "example-zone", "other-zone"
        )
        self.guide = self.guide.replace("12 |", "16 |").replace("\n", "\r\n")
        first, new = coreweave.collect()["offerings"]
        self.assertEqual(first["base_id"], "Lab/Base-v2.1")
        self.assertEqual(first["max_rank"], 16)
        self.assertEqual(new["base_id"], "New/Model")
        self.assertEqual(new["max_rank"], 48)
        self.assertEqual(new["upload_requirements"]["storage_region"], "other-zone")
        self.guide = "\n".join(
            line for line in self.guide.splitlines() if "Lab/Base-v2.1" not in line
        )
        self.assertEqual(coreweave.collect()["offerings"], [new])

    def test_code_samples_are_neither_headings_nor_tables(self):
        expected = coreweave.collect()["offerings"]
        for sample in [
            "```bash\n# Use the exact model ID\n\nserve --list | jq .\n```",
            "~~~~\n| a | b |\n~~~\n| c | d |\n~~~~~",
            "````md\n```\n| a | b |\n```\n| c | d |\n````",
            "```text\n```bash\n| a | b |\n```",
            "> ```bash\n> serve --list | jq .\n> ```",
            "1. ```bash\n   serve --list | jq .\n   ```",
            "> * > ~~~\n>   > - ~~~\n>   > | a | b |\n>   > ~~~",
        ]:
            with self.subTest(sample=sample):
                self.guide = GUIDE_TEXT.replace(SECOND, f"{SECOND}\n\n{sample}")
                self.assertEqual(coreweave.collect()["offerings"], expected)

    def test_a_rule_counts_only_in_its_own_section(self):
        rule = "Use a version number, and don't omit the version.\n"
        self.assertIn(rule, GUIDE_TEXT)
        self.guide = GUIDE_TEXT.replace(rule, f"\n### Use another checkpoint\n{rule}")
        with self.assertRaisesRegex(CollectionError, "Explicit artifact version"):
            coreweave.collect()

    def test_malformed_or_conflicting_rows_never_return_a_partial_catalog(self):
        for row in [
            "| `Lab/Base-v2.1` | 24 |",
            "| Lab/Base-v2.1 | 24 |",
            "| `test-org/Next_2B` | 0 |",
            "| `test-org/Next_2B` | unknown |",
            "| `test-org/Next_2B` | |",
            "| test-org/Next_2B | 24",
            "test-org/Next_2B 24",
            "| `test-org/Next_2B | 24 |",
            "| ../Model | 24 |",
            "| test-org/Model/extra | 24 |",
        ]:
            with self.subTest(row=row), self.assertRaises(CollectionError):
                self.guide = GUIDE_TEXT.replace(SECOND, row)
                coreweave.collect()

    def test_unconfirmed_external_import_or_incomplete_requirements_fail(self):
        for old, replacement in [
            (FIRST + "\n" + SECOND, ""),
            ("train elsewhere and upload", "train on this platform"),
            ("This is a limit", "This is no longer a limit"),
            ("Upload a LoRA you trained elsewhere", "Train a new LoRA"),
            ("Maximum LoRA Rank", "Training Rank"),
            ("## Supported base models", "## Deprecated models"),
            ("PEFT format", "an undocumented format"),
            ("storage region", "other setting"),
            ("metadata field", "unrelated field"),
            ("don't omit the version", "omit the version"),
            ("## Add a LoRA", "* Stored in the `other` storage region.\n## Add a LoRA"),
            # A separator that Markdown keeps within a line does not start one.
            (
                "> [tab] Upload a LoRA you trained elsewhere",
                "> Train here\u2028> [tab] Upload a LoRA you trained elsewhere",
            ),
        ]:
            with self.subTest(old=old), self.assertRaises(CollectionError):
                self.guide = GUIDE_TEXT.replace(old, replacement)
                coreweave.collect()

    def test_providers_share_the_failure_contract(self):
        self.assertIs(coreweave.CollectionError, CollectionError)
        self.assertIs(fireworks.CollectionError, CollectionError)
        self.get.side_effect = URLError("unavailable")
        with self.assertRaises(CollectionError):
            coreweave.collect()


if __name__ == "__main__":
    unittest.main()
