# Who-Serves-What

**Which serverless hosts can run a LoRA adapter you trained elsewhere?**

Who-Serves-What is a Python alternative to
[Benchmark Heaven’s provider explorer](https://benchmarkheaven.com/provider-explorer)
for choosing a host based on adapter compatibility.
[Benchmark Heaven](https://benchmarkheaven.com/) compares model performance
and inference costs. Who-Serves-What checks CoreWeave and Fireworks for
supported base models, LoRA rank limits, and upload requirements.

For example, a host can offer your exact base model and still reject your
rank-32 adapter if its serverless deployment caps the rank at 16.

- A **host** is a service that runs a model and answers requests to it.
- A **base** is the model that an adapter is added to.
- An **adapter**, such as a [LoRA](https://arxiv.org/abs/2106.09685), is a small
  set of weights that changes what the base does and leaves the base's own
  weights as they were.

## Check serverless offerings

With Python 3.10 or newer, run `python -m pip install .` in the checkout.
The package uses only the Python standard library at runtime.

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
