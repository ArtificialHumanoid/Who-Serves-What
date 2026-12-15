"""Exercise Fireworks discovery without contacting the provider."""

import io
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request

from who_serves_what import _sources, fireworks

GUIDE = "https://docs.fireworks.ai/serverless/specialized-model-inference/overview"
MATRIX = "https://docs.fireworks.ai/models/serving-compatibility"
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
| LoRA target | Beta | Alpha |
| - | - | - |
| Attention | ✅ | ✅ |
| Indexer | — | Ignored |
| Experts | ✅ | ❌ |

## Other methods
| Extra | Column |
| - | - |
| Irrelevant | ❌ |
"""


def model(name, flag=True, **overrides):
    return {
        "name": BASE + name,
        "public": True,
        "kind": "HF_BASE_MODEL",
        "supportsServerlessLora": flag,
        **overrides,
    }


class FireworksTests(unittest.TestCase):
    def setUp(self):
        self.guide = GUIDE_TEXT
        self.matrix = MATRIX_TEXT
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
        if url in (GUIDE + ".md", MATRIX + ".md"):
            self.assertFalse(request.has_header("Authorization"))
            text = self.guide if url == GUIDE + ".md" else self.matrix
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
        self.assertEqual(set(result["sources"]), {"guide", "compatibility"})
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(result["review"], [])
        alpha, beta = result["offerings"]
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
                    "Indexer": "ignored",
                    "Experts": "blocked",
                },
            },
        )
        self.assertEqual(beta["max_rank"], 64)
        self.assertEqual(beta["max_loaded_adapters"], 2)
        self.assertEqual(beta["targets"]["Indexer"], "unspecified")

    def test_new_and_withdrawn_models_follow_current_documents(self):
        self.guide = self.guide.replace("Alpha", "Gamma").replace("/alpha", "/gamma")
        self.matrix = self.matrix.replace("Alpha", "Gamma").replace("\n", "\r\n")
        self.assertCountEqual(
            [row["base_id"] for row in fireworks.collect()["offerings"]],
            [BASE + "gamma", BASE + "beta"],
        )
        self.guide = "\n".join(
            line for line in self.guide.splitlines() if "| Beta |" not in line
        )
        self.assertEqual(
            [r["base_id"] for r in fireworks.collect()["offerings"]], [BASE + "gamma"]
        )

    def test_missing_target_column_or_incompatible_rank_requires_review(self):
        for text, matrix in [
            (GUIDE_TEXT, MATRIX_TEXT.replace("Alpha", "Alpha Pro")),
            (GUIDE_TEXT.replace("32", "2"), MATRIX_TEXT),
        ]:
            with self.subTest(guide=text):
                self.guide, self.matrix = text, matrix
                result = fireworks.collect()
                self.assertEqual(
                    [r["base_id"] for r in result["offerings"]], [BASE + "beta"]
                )
                self.assertEqual(
                    [r["base_id"] for r in result["review"]], [BASE + "alpha"]
                )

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
                self.guide = bad
                fireworks.collect()
        self.guide = GUIDE_TEXT
        for bad in [
            "",
            MATRIX_TEXT.replace("❌", "?"),
            MATRIX_TEXT.replace("Beta", "Alpha"),
            MATRIX_TEXT.replace("Experts", "Attention"),
        ]:
            with self.subTest(matrix=bad), self.assertRaises(fireworks.CollectionError):
                self.matrix = bad
                fireworks.collect()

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
            token: {"models": [model("beta", False), model("new")]},
        }
        result = fireworks.collect(api_key="test-key")
        self.assertEqual(len(self.requests), 4)
        self.assertIn("model_api", result["sources"])
        self.assertNotIn(token, json.dumps(result))
        self.assertNotIn("test-key", json.dumps(result))
        self.assertEqual([r["base_id"] for r in result["offerings"]], [BASE + "alpha"])
        self.assertEqual(
            {r["base_id"]: r["reason"] for r in result["review"]},
            {BASE + "beta": "api_disagrees", BASE + "new": "import_unverified"},
        )

    def test_api_and_guide_agree_on_every_base(self):
        self.pages = {
            "": {"models": [model("alpha"), model("beta")], "nextPageToken": ""}
        }
        verified = fireworks.collect(api_key="test-key")
        self.assertEqual(verified["offerings"], fireworks.collect()["offerings"])
        self.assertEqual(verified["review"], [])

    def test_missing_api_confirmation_cannot_be_inferred(self):
        unknown = model("alpha")
        del unknown["supportsServerlessLora"]
        self.pages = {"": {"models": [unknown, model("another", False)]}}
        result = fireworks.collect(api_key="test-key")
        self.assertEqual(result["offerings"], [])
        self.assertEqual(
            [r["reason"] for r in result["review"]], ["api_unconfirmed"] * 2
        )

    def test_missing_api_field_across_all_bases_is_a_schema_failure(self):
        unknown = model("beta")
        del unknown["supportsServerlessLora"]
        self.pages = {"": {"models": [unknown]}}
        with self.assertRaises(fireworks.CollectionError):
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
            {"models": [model("beta")], "nextPageToken": "secret-token"},
            URLError("private test-key secret-token"),
        ]:
            self.pages = {"": first, "secret-token": invalid}
            with (
                self.subTest(page=invalid),
                self.assertRaises(fireworks.CollectionError) as failure,
            ):
                fireworks.collect(api_key="test-key")
            self.assertNotIn("test-key", str(failure.exception))
            self.assertNotIn("secret-token", str(failure.exception))


if __name__ == "__main__":
    unittest.main()
