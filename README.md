# Who-Serves-What

Which hosts can serve a LoRA adapter you trained elsewhere, and on which
base models? Who-Serves-What currently answers this for Fireworks serverless
inference.

- A **host** is a service that runs a model and answers requests to it.
- A **base** is the model that an adapter is added to.
- An **adapter**, such as a [LoRA](https://arxiv.org/abs/2106.09685), is a small
  set of weights that changes what the base does and leaves the base's own
  weights as they were.

## Check Fireworks

With Python 3.10 or newer, run `python -m pip install .` in the checkout.
The package uses only the Python standard library at runtime.

```python
from who_serves_what import fireworks

report = fireworks.collect()
for offering in report["offerings"]:
    print(offering["base_id"], offering["min_rank"], offering["max_rank"])

for item in report["review"]:
    print(item["base_id"], item["reason"])
```

A **collector** reads a provider’s sources and returns structured records.
This call reads the [serverless import guide](https://docs.fireworks.ai/serverless/specialized-model-inference/overview)
and [target compatibility table](https://docs.fireworks.ai/models/serving-compatibility#what-loads-on-smi)
on each run. It needs no credentials, writes no files, and makes no inference
requests. Use `json.dumps(report)` to serialize the result.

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

If a requested source is unavailable or its format cannot be interpreted,
the collector raises `fireworks.CollectionError`. A failed API check never
silently falls back to the guides alone.

## Data handling

Whether a host may receive your raw data is a separate question. A host
that requires training on its platform receives the training examples.
Even with an imported adapter, the host receives the inputs you send for
inference. The collector makes no assessment of the host’s data handling
terms or your permission to send those inputs.

## Run the tests

After installation, run `python -m unittest discover -s tests`. The tests
use simulated responses and need neither a network connection nor a key.
