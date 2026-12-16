# Who-Serves-What

**Which model suits your task, and where can you serve your LoRA adapter?**

Who-Serves-What ranks models on a benchmark you choose and checks CoreWeave
and Fireworks for supported bases, LoRA rank limits, and upload requirements.
It offers a Python alternative to
[Benchmark Heaven’s provider explorer](https://benchmarkheaven.com/provider-explorer)
for choosing a host based on adapter compatibility.
[Benchmark Heaven](https://benchmarkheaven.com/) compares model performance
and inference costs.

For example, a host can offer your exact base model and still reject your
rank-32 adapter if its serverless deployment caps the rank at 16.

- A **host** is a service that runs a model and answers requests to it.
- A **base** is the model that an adapter is added to.
- An **adapter**, such as a [LoRA](https://arxiv.org/abs/2106.09685), is a small
  set of weights that changes what the base does and leaves the base's own
  weights as they were.

With Python 3.10 or newer, run `python -m pip install .` in the checkout.
The package uses only the Python standard library at runtime.

## Choose a model by task

Start with `rankings.catalog()` to see the tasks, benchmarks and versions in
the model view. This example uses the four models from
[OpenAI’s December 11, 2026 comparison](https://openai.com/index/introducing-gpt-6-3-astra/).

```python
from who_serves_what import rankings

print(rankings.catalog()["terminal"])  # {'Terminal-Bench': ['2.1', '4.1']}
for task, benchmark, version in (
    ("terminal", "Terminal-Bench", "4.1"),
    ("patches", "FrontierCode-AA", "2.0"),
):
    board = rankings.leaderboard(task, benchmark, version)
    print(benchmark, board["source_date"], board["source_url"])
    print(board["credit"], board["settings"])
    for row in board["ranked"]:
        print(row["position"], row["model_version"], row["score"], board["unit"])
```

GPT-6.3 Astra leads these four models on terminal tasks at 67.3%.
Claude Fable 5.2 leads on patch quality at 48.8%. A terminal attempt
must pass every test. A patch can earn partial credit.

The bundled comparisons are dated snapshots that work offline. Each
position is relative to the selected participants after filtering.
Equal scores share a position (`1, 1, 3`). Check `higher_is_better` for
the direction of the ranking and `unit` for the score's units.

| Work being evaluated | Task | Benchmark | View |
| --- | --- | --- | --- |
| Complete terminal tasks | `terminal` | Terminal-Bench | `model`, `agent` |
| Produce a mergeable change | `patches` | FrontierCode-AA | `model`, `agent` |
| Preserve behavior across languages | `migration` | Code Migration | `model` |
| Explain an existing codebase | `codebase-qa` | SWE-Atlas-QnA-AA | `agent` |
| Compare models across domains | `general` | AA Intelligence Index | `index` |
| Compare coding agents across tasks | `coding` | AA Coding Agent Index | `index` |

Pass `view="agent"` to both functions to compare complete agents, including
their tools and settings. Each row identifies the agent and model version.
The package includes four configurations from the
[Artificial Analysis (AA) agent results](https://artificialanalysis.ai/agents/coding-agents/)
observed on December 15, 2026. SWE-Atlas-QnA-AA
uses the snapshot date `2026-12-15` as its version. Use `view="index"` for
published composite scores and their weighting rules.

## Check serverless offerings

```python
from who_serves_what import coreweave, fireworks

for provider in (coreweave, fireworks):
    report = provider.collect()
    for offer in report["offerings"]:
        print(offer["host"], offer["base_id"], offer["min_rank"], offer["max_rank"])

    for item in report["review"]:
        print(item["base_id"], item["reason"])
```

A **collector** reads a provider’s sources and returns structured records.
Each call above reads public documentation, requires no credentials, writes
no files, and makes no inference requests. You can call either collector
independently and serialize its result with `json.dumps(report)`.

### Narrow a leaderboard to available bases

Pass collector reports to attach hosts to matching model versions. Set
`hosts` to keep only the selected hosts’ offerings. This example uses
[Qwen’s Terminal-Bench 2.1 results](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md).

```python
from who_serves_what import coreweave, fireworks, rankings

board = rankings.leaderboard(
    "terminal", "Terminal-Bench", "2.1",
    reports=[coreweave.collect(), fireworks.collect()],
    hosts=["CoreWeave", "Fireworks"],
)
for row in board["ranked"]:
    print(row["position"], row["model_version"], row["hosts"])
for row in board["unranked"]:
    print(row["hosts"], row["reason"])
```

Each model or agent keeps its score and lists all matching host IDs on
one row. Only `offerings` count toward availability. A provider’s `review`
items still need confirmation. The exact `base_id` must match a model
version or an explicit host-specific alias. For example, Qwen3.6-35B-A3B
cannot inherit the score for Qwen3.6-27B.

An unranked row has `None` for position and score. Its reason distinguishes
`unmatched_version` (no exact match), `ambiguous_version` (multiple matches),
`missing_score` (known release without a score) and `ambiguous_score`
(conflicting results for the same participant).

### CoreWeave

`coreweave.collect()` reads the [serverless adapter guide](https://docs.coreweave.com/products/inference/serverless/lora).
It uses each base’s maximum rank for adapters trained elsewhere. CoreWeave’s
own training services have separate rank settings.

Each offering includes `upload_requirements` for the adapter’s file format,
artifact type, storage region, base model metadata field, and explicit
version. Preserve the case of `base_id` when setting that metadata field.
The guide leaves the minimum rank, simultaneous adapter limit, and target
compatibility unspecified.

### Fireworks

`fireworks.collect()` reads the [serverless import guide](https://docs.fireworks.ai/serverless/specialized-model-inference/overview)
and [target compatibility table](https://docs.fireworks.ai/models/serving-compatibility#what-loads-on-smi)
on each run.

To require an additional check against the
[List Models API](https://docs.fireworks.ai/api-reference/list-models),
pass a key explicitly.

```python
import os

from who_serves_what import fireworks

report = fireworks.collect(api_key=os.environ["FIREWORKS_API_KEY"])
```

## Interpret the result

- `checked_at` gives the UTC check time. `sources` identifies the evidence
  used for this run.
- `offerings` lists the host, deployment type, and exact base model for each
  documented way to serve an **externally trained** adapter.
  - Use `base_id` for the exact provider identifier. CoreWeave’s `base_name`
    is the part after the slash. Fireworks supplies a display name.
  - `min_rank` and `max_rank` bound the adapter’s LoRA rank, inclusive.
    `max_loaded_adapters` limits how many adapters an account can load
    simultaneously on that base.
  - `targets` describes each kind of weight in the compatibility table.
    A `supported` target can be adapted. A `blocked` target prevents loading.
    An `ignored` target loads without applying those weights.
    `unspecified` means the table shows a dash.
- `review` lists unresolved bases. Check for missing target information,
  incompatible rank limits, or a disagreement between sources. An API flag
  alone cannot establish whether the host accepts externally trained adapters.
  Account access and capacity can still affect loading.

CoreWeave’s undocumented limits and `targets` appear as `None` in Python
and `null` in JSON. Check with the host before relying on an unknown limit.

If a requested source is unavailable or its format cannot be interpreted,
both collectors raise `who_serves_what.CollectionError`. A failed Fireworks
API check never silently falls back to the guides alone.

## Supply another comparison

Use one `Evaluation` per source, version and set of comparable settings.
Pass `evaluations=[evaluation]` to `catalog` and `leaderboard` to use your
own results. For example, these two rows come from the Qwen model card
linked above.

```python
from who_serves_what import rankings

evaluation = rankings.Evaluation(
    task="terminal", benchmark="Terminal-Bench", version="2.1",
    credit="Every test must pass.", settings="Terminus harness",
    source_date="2026-11-07",
    source_url="https://huggingface.co/Qwen/Qwen3.8-27B#benchmark-results",
    results=(
        rankings.Result("Qwen/Qwen3.8-27B", 73.0),
        rankings.Result("Muse Glimmer-30B", 51.7, base_ids=(
            ("Fireworks", "accounts/fireworks/models/muse-glimmer-30b"),
        )),
    ),
)
board = rankings.leaderboard("terminal", "Terminal-Bench", "2.1", evaluations=[evaluation])
```

Set `unit` and `higher_is_better` when the defaults (`"%"` and `True`) differ
from the source. Use `None` for a missing score. For complete agents, set
`view="agent"` and provide the `agent` name and configuration on each result.

## Data handling

Whether a host may receive your raw data is a separate question. A host
that requires training on its platform receives the training examples.
Even with an imported adapter, the host receives the inputs you send for
inference. The collectors make no assessment of the host’s data handling
terms or your permission to send those inputs.

## Run the tests

After installation, run `python -m unittest discover -s tests`. The tests
use simulated responses and need neither a network connection nor a key.

## License

The code in this repository is available under the [MIT License](LICENSE).
