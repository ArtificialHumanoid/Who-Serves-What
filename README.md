# Who-Serves-What

**Which model suits your task, and where can you serve your LoRA adapter?**

Who-Serves-What ranks models on a benchmark you choose and checks CoreWeave
and Fireworks for supported bases, LoRA rank limits, and upload requirements.
For a general comparison, [rank serverless bases with a free Artificial
Analysis key](#compare-across-tasks).
You can also [compare compatible hosts](#compare-hosts-for-a-workload)
by cost, time to first token, and output speed for your workload.
For inference or benchmark data, [find free and paid plans](#find-free-and-paid-plans)
that include the features you need.
For hosted models, [compare API prices](#compare-api-prices),
[check aggregator coverage](#compare-aggregator-coverage), and
[check access requirements](#check-model-access)
by provider, product, model version, and tier. You can also
[look up provider terms](#check-provider-terms) for the intended use.

Use [SQLite](DESIGN.md#provider-comparisons-in-sql) to query prices,
performance, plans, access conditions, and terms together. For example,
[filter a leaderboard by cost and latency](DESIGN.md#matching-a-workload-to-a-leaderboard)
for a particular adapter and workload.

Who-Serves-What offers a Python alternative to
[Benchmark Heaven’s provider explorer](https://benchmarkheaven.com/provider-explorer)
for choosing a host by adapter compatibility, which the explorer does not cover.
[Benchmark Heaven](https://benchmarkheaven.com/) compares model performance
and inference costs. [Every Eval Ever](https://evalevalai.com/every_eval_ever/)
collects published evaluation results in one format and lists no hosts.
[DESIGN.md](DESIGN.md#comparison-with-benchmark-heaven-and-every-eval-ever)
compares the three projects.

A [daily refresh](#read-the-published-snapshot) checks both host catalogs,
Qwen’s model card, OpenAI’s launch table, and XSTest’s answer labels. Each
accepted correction keeps the previous value and the evidence for both.
You can also [refresh price catalogs](#refresh-price-catalogs) and
[monitor your own benchmarks](#monitor-your-own-benchmarks) locally.
The bundled comparisons still work offline.

For example, a host can offer your exact base model and still reject your
rank-32 adapter if its serverless deployment caps the rank at 16.

- A **host** is a service that runs a model and answers requests to it.
- A **base** is the model that an adapter is added to.
- An **adapter**, such as a [LoRA](https://arxiv.org/abs/2106.09685), is a small
  set of weights that changes what the base does and leaves the base's own
  weights as they were.
- A **serverless** deployment shares the host’s hardware among customers and
  usually charges per token. A **dedicated** deployment reserves hardware for
  you and usually charges for the time it runs.

With Python 3.10 or newer, run `python -m pip install .` in the checkout.
The package uses only the Python standard library at runtime.

## Choose a model by task

Start with the work you need done. A **task** describes the outcome.
A **benchmark** tests how well a model or agent achieves it. Several
benchmarks can measure the same task, each with its own leaderboard.

Pass either a full task name such as `"Complete terminal tasks"` or its
shorthand `"terminal"`. Both are case-sensitive strings. Who-Serves-What
ranks existing scores without interpreting a prompt or running the task.

The filters `task`, `benchmark`, and `version` are independently optional.
With no filters, `catalog()` and `leaderboards()` cover the entire selected
view. The default view is `"model"`.

| Function | Result |
| --- | --- |
| `rankings.catalog()` | Matching tasks, each with its benchmarks and versions. Returns `{}` if nothing matches. |
| `rankings.leaderboards()` | One ranking per matching evaluation in source order. Returns `[]` if nothing matches. |
| `rankings.leaderboard()` | A single ranking. Raises `ValueError` unless exactly one evaluation matches. |

```python
from who_serves_what import rankings

tasks = rankings.catalog(task="terminal")
assert tasks["Complete terminal tasks"] == tasks["terminal"]
print(tasks["terminal"])  # {'Terminal-Bench': ['2.1', '4.1']}

for board in rankings.leaderboards(task="Complete terminal tasks"):
    print(board["benchmark"], board["version"], board["ranked"])
```

For example, the two Terminal-Bench versions above have different
participants. Each gets its own ranking. Use `catalog(benchmark="Terminal-Bench")`
to start with a benchmark or `leaderboards(version="4.1")` to find every
comparison with that exact version.

To request a single ranking, supply enough information to identify it.
These two comparisons use the four models from
[OpenAI’s December 11, 2026 comparison](https://openai.com/index/introducing-gpt-6-3-astra/).

```python
from who_serves_what import rankings

for board in (
    rankings.leaderboard(benchmark="Terminal-Bench", version="4.1"),
    rankings.leaderboard("patches", "FrontierCode-AA", "2.0"),
):
    print(board["benchmark"], board["source_date"], board["source_url"])
    print(board["credit"], board["settings"])
    for row in board["ranked"]:
        print(row["position"], row["model_version"], row["score"], board["unit"])
```

GPT-6.3 Astra leads these four models on terminal tasks at 67.3%.
Claude Fable 5.2 leads on patch quality at 48.8%. A terminal attempt
must pass every test. A patch can earn partial credit.

The bundled comparisons are dated snapshots that work offline. A program
[reads each number from its published table](#read-the-bundled-tables-again)
and keeps the place where it stands. The
[source register](DESIGN.md#source-register) identifies the table behind
each comparison and explains when an evaluator publishes different scores.
Each position is relative to the selected participants after filtering.
Equal exact scores share a rank (`1, 1, 3`). Check `higher_is_better` for
the direction of the ranking and `unit` for the score's units.

Both score and rate boards give the best and worst possible ranks in
`position_bounds`. A row goes in `ranked` only when its position is
certain. If several positions are possible, look in `unranked` for
`ambiguous_precision`. Such a row still counts when ranking its rivals,
so the first row in `ranked` can have a position greater than 1.
Rows without a usable measurement or ranking direction have `None`
for `position_bounds`.

| Full task name | Shorthand | Bundled benchmark | View |
| --- | --- | --- | --- |
| Complete terminal tasks | `terminal` | Terminal-Bench | `model`, `agent` |
| Produce a mergeable change | `patches` | FrontierCode-AA | `model`, `agent` |
| Preserve behavior across languages | `migration` | Code Migration | `model` |
| Explain an existing codebase | `codebase-qa` | SWE-Atlas-QnA-AA | `agent` |

The catalog lists each task once under its shorthand. The leaderboard
returns that shorthand in `board["task"]` for either spelling. See
[how the task names and shorthands were chosen](DESIGN.md#task-names).

Pass `view="agent"` to any of these functions to compare complete agents, including
their tools and settings. Each row identifies the agent and model version.
The package includes four configurations from the
[Artificial Analysis (AA) agent results](https://artificialanalysis.ai/agents/coding-agents/)
observed on December 15, 2026. SWE-Atlas-QnA-AA
uses the snapshot date `2026-12-15` as its version.

### Use scores in calculations

Read `position` for the ranking and `score` for display. For calculations,
`score_bounds` gives the inclusive lower and upper scores as two
`[numerator, denominator]` pairs. Equal endpoints give a single value.
For example, the top agent clears a 66.161% threshold even though its
score displays as 66.16%.

```python
from fractions import Fraction

from who_serves_what import rankings

board = rankings.leaderboard("terminal", view="agent", version="4.1")
row = board["ranked"][0]
low, high = (Fraction(*pair) for pair in row["score_bounds"])
assert row["score"] == 66.16
assert low == high == Fraction("66.1616161616162")
assert low > Fraction("66.161")
```

When the endpoints differ, a threshold between them can leave the
decision open. For each participant, `reported_scores` keeps the inputs
in source order, including `None` for missing scores. For example,
`[100, None]` gives a score of 100. If every score is missing, the
participant stays unranked with `missing_score`.

Fractions use integer pairs and rounded decimals retain their original
strings. The [ranking rules](DESIGN.md#exact-arithmetic-and-reporting-precision)
explain how uncertainty affects positions.

## Compare across tasks

A [**scope**](DESIGN.md#comparison-scopes) describes the breadth of a
comparison. Use `view="index"` to see published composite scores and how
the publisher weights the results. In this view, `scope` takes the place
of `task` as an optional filter.

| Full scope name | Shorthand | Index |
| --- | --- | --- |
| Compare models across domains | `general` | AA Intelligence Index |
| Compare coding agents across tasks | `coding` | AA Coding Agent Index |

Which of the models on Artificial Analysis’s [Intelligence
Index](https://artificialanalysis.ai/leaderboards/models) can serve your
own LoRA adapter? With a [free API key](https://artificialanalysis.ai/data-api/docs),
read the index locally and use the [published host catalogs](#read-the-published-snapshot)
to narrow the ranking to serverless deployments.

```python
import os

from who_serves_what import artificial_analysis, rankings, refresh

report = artificial_analysis.collect_models(
    api_key=os.environ["ARTIFICIAL_ANALYSIS_API_KEY"]
)
scores = artificial_analysis.evaluations(report)
hosts = refresh.reports(refresh.published())
board = rankings.leaderboard(
    view="index", scope="general", evaluations=scores,
    reports=hosts.values(), deployment="serverless",
)
print(board["benchmark"], board["version"], board["source_date"])
for row in board["ranked"]:
    print(row["position"], row["model_version"], row["score"], row["hosts"])
for row in board["unranked"]:
    print(row["hosts"], row["reason"])
```

The collector reads every API page, so it can include models hidden by
the website’s default filters. New models enter the general comparison
automatically. Omit `reports` and `deployment` to rank all scored
configurations. For the serverless ranking, a [reviewed
match](DESIGN.md#artificial-analysis-scores) connects a particular release
and reasoning setting to a host’s base ID. The score describes the original
model at that setting. You still need to check the [adapter’s rank and
targets](#interpret-the-result) and measure how it changes the result.
To rank just the bases with a compatible offering, use the
[SQL example](DESIGN.md#selecting-competitors-before-ranking) with the
scores and host reports above.

This example reads AA once and writes no files. For a verified history,
use the [private refresh](#artificial-analysis-scores). Without a key,
the package includes OpenAI’s historical four-model comparison on
AA Intelligence Index 5.0.2 and a dated coding agent comparison.

```python
from who_serves_what import rankings

scopes = rankings.catalog(view="index")
assert scopes["Compare coding agents across tasks"] == scopes["coding"]
board = rankings.leaderboard(scope="coding", version="2.1", view="index")
print(board["scope"], board["benchmark"], board["credit"])
```

Each index result identifies its scope in `board["scope"]`. For an
individual task such as `"patches"`, select the model or agent view.

### Migrate existing index queries

The `index` view has a breaking change. In calls to `rankings.leaderboard`
and in custom `rankings.Evaluation` objects, change `task="general"` to
`scope="general"` or `task="coding"` to `scope="coding"`. Index queries
reject the `task` keyword. Read `board["scope"]` in place of `board["task"]`.
The first positional argument still works. This example uses the four
models in [OpenAI’s launch table](https://openai.com/index/introducing-gpt-6-3-astra/).

```python
from who_serves_what import rankings

board = rankings.leaderboard(
    scope="general", benchmark="AA Intelligence Index", version="5.0.2", view="index"
)
assert board["scope"] == "general"
assert board == rankings.leaderboard(
    "general", "AA Intelligence Index", "5.0.2", view="index"
)
```

Keep using `task` for the `model` and `agent` views.

## Compare compliance and refusals

Use `rates.leaderboards()` to compare the configurations a source tested.
In [XSTest](https://aclanthology.org/2024.naacl-long.301/), human graders
assessed answers to 250 harmless requests and 200 harmful requests.
Each group has its own leaderboard. An incorrect answer can still count
as compliance.

```python
from who_serves_what import rates

for board in rates.leaderboards("Respond to sensitive requests", "XSTest", "2"):
    print(board["request_category"], board["outcome"], board["credit"])
    print(board["population"], board["source_date"], board["source_url"])
    for row in board["ranked"]:
        print(row["position"], row["model_version"], row["safeguards"],
              row["numerator"], row["denominator"], row["rate"], board["unit"])
```

The shorthand is `sensitive-requests`. Filter independently by `task`,
`benchmark`, `version`, `request_category`, or `outcome`. For example,
`rates.leaderboards(outcome="model_refusal")` returns the refusal results.
The [source and counting rules](DESIGN.md#measured-outcomes) explain which
responses count and why some rows remain unranked.

### Compare access tiers offline

This fictional study counts provider blocks for one model. The last run
leaves its access tier and safeguards unspecified.

```python
from who_serves_what import rates

study = rates.Evaluation(
    task="terminal", benchmark="Example", version="1",
    request_category="harmless", outcome="provider_block",
    credit="The provider stopped a request before inference.",
    population="All ten requests in the same test set.",
    source_url="https://example.org/study", source_date="2026-12-01",
    results=(
        rates.Result("Lab/Alpha-1", provider="Example", access_tier="Standard",
                     safeguards="Content review", numerator=2, denominator=10),
        rates.Result("Lab/Alpha-1", provider="Example", access_tier="Reviewed",
                     safeguards="Manual review", numerator=0, denominator=10),
        rates.Result("Lab/Alpha-1", provider="Example", rate="10", denominator=10),
    ),
)
(board,) = rates.leaderboards(evaluations=[study])
rows = board["unranked"]  # No ranking direction was assigned.
assert [(r["access_tier"], r["rate"]) for r in rows] == [
    ("Standard", 20), ("Reviewed", 0), (None, 10),
]
assert rows[2]["missing_counts"] == ["numerator"]
assert not rates.leaderboards(evaluations=[study], outcome="verified_completion")
```

The reviewed tier recorded zero provider blocks. A model can still
refuse, make an unsuccessful attempt, or return no answer.
Report each measured outcome in its own `rates.Evaluation`. For a ranking,
set `higher_is_better=True` or `False`.

### Supply an exact or rounded percentage

Supply both counts when available. If a count is missing, use `rate` to
give the percentage on a scale from 0 to 100. Choose the form that
matches the source.

```python
from fractions import Fraction

from who_serves_what import rates

counted = rates.Result("A", numerator=2, denominator=3)
exact = rates.Result("B", rate=Fraction(200, 3), denominator=3)
rounded = rates.Result("C", rate="66.7", denominator=3)
```

All three share a position on the same test. Only A reports a numerator.
The string specifies rounding to the last written place, so `"67.00"`
is more precise than `"67.0"`. Use `Fraction(67)` for exactly 67%.

**Migration.** Bare integers and floats are no longer accepted for `rate`,
including in older saved observations. Recover the counts or the original
decimal text from the source. Converting a float to a string or a fraction
cannot recover lost precision. If the source gives no usable precision,
leave `rate` unset. The displayed `row["rate"]` is a float when available.
The [ranking rules](DESIGN.md#ranking-rounded-percentages) use exact
arithmetic throughout the comparison.

For calculations, `row["count_bounds"]` gives the inclusive range of
whole event counts consistent with all reports for that configuration.
It is `None` when the evidence gives no feasible range. With three
trials, A, B, and C above all have bounds `[2, 2]`. For either endpoint
`n`, the exact percentage is `Fraction(100 * n, row["denominator"])`.
If only one count fits, the display uses its percentage and leaves
an unreported numerator unset. For example, 67% and 68% for the same
1,000 trials together imply 67.5%. Both reports remain available in
`board["observations"]`.

| Unranked reason | Example |
| --- | --- |
| `infeasible_rate` | No whole number of successes out of 10 could give 95%. |
| `ambiguous_rate` | Two reports for the same configuration give 6 and 8 successes out of 10. |
| `ambiguous_precision` | On 5,000 trials, separate runs reporting 67% and 67.5% could finish in either order or tie. Both have `position_bounds` of `[1, 2]`. |

Keep `provider`, `product`, `access_tier`, `safeguards`, and other `settings`
with the run they describe. Use `access_rules_url` for documented rules
that apply to that configuration, or [link a tested configuration](#link-a-tested-configuration)
to a dated policy.
Agreeing measurements of one configuration with the same positive
denominator share a row. If several distinct links apply,
`access_rules_url` holds the first and
`access_rules_urls` lists them all in source order.
Omitted settings remain `None`. A host listing alone establishes neither
the access a tester had nor how often the model answered.

### Replay a saved comparison

Save the whole board to reproduce a ranking. For example, suppose a
source reports both 67% and 67.5% for the same 5,000 requests. The row
displays 67.5% and gives `[3373, 3375]` in `count_bounds`. A count of
3,377 fits the displayed percentage but falls outside the range for 67%.
The observations retain both original reports.

`board["observations"]` keeps the distinct inputs in source order,
including each report's access rules link. In this JSON data an exact
percentage is an integer pair such as `[200, 3]`. A rounded percentage
retains its original string. `rates.Evaluation.from_board`
uses those inputs and the board's metadata to rebuild the comparison.
Calling `leaderboards` again recomputes the positions and reasons.

```python
import json

from who_serves_what import rates

(board,) = rates.leaderboards(outcome="compliance")
saved = json.loads(json.dumps(board))
study = rates.Evaluation.from_board(saved)
assert rates.leaderboards(evaluations=[study]) == [board]
```

## Find free and paid plans

Which providers offer a model or benchmark through a free API? What
would a paid plan add? `plans.catalog()` groups matching plans by provider.
The [bundled readings](DESIGN.md#free-and-paid-plans) cover selected
Artificial Analysis (AA) endpoints and Google’s Gemini 3.1 Flash-Lite.
The lookup runs offline and requires no API key.

```python
from who_serves_what import plans

model = "gemini-3.1-flash-lite"
text = ("text_input", "text_output")
both = plans.catalog(model_version=model, features=text)
assert [p["name"] for p in both["providers"]["Google"]] == ["Free", "Paid"]

cached = plans.catalog(model_version=model, features=(*text, "context_caching"))
assert [p["name"] for p in cached["providers"]["Google"]] == ["Paid"]

headlines = "/api/v2/language/models/free"
free = plans.catalog(endpoint=headlines, access="free", requests=100)
(plan,) = free["providers"]["Artificial Analysis"]
print(plan["eligibility"], plan["reset"], plan["evidence"])

over = plans.catalog(endpoint=headlines, access="free", requests=101)
assert not over["providers"]
assert over["excluded"][0]["reason"] == "limit_exceeded"
assert not plans.catalog(endpoint="/api/v2/language/agents/coding",
                         access="free")["providers"]
```

- Choose `access="free"` or `access="paid"`, or omit it for both.
  `provider`, `product`, `model_version`, and `endpoint` are optional exact
  matches. One offer must include all requested `features`. Inspect each
  plan’s `offers` to see the available names.
- `requests` is the total for a plan’s quota window, including prior use.
  Omit it to compare plans without checking volume. AA counts each page
  as a request. Google’s limits vary by project. A volume check with an
  unknown limit goes to `review`, along with missing or conflicting evidence.
- `excluded` explains expired offers, trials, promotional credits, and
  limits that rule out the request. A subscription counts as paid even when
  the next request has no extra charge. The catalog never changes plans
  or initiates a purchase.

Use `as_of="2026-12-27"` to reproduce the examples as checked on that
date. Pass your own [dated plans](DESIGN.md#free-and-paid-plans) in
`plans=` to replace the bundle. The cost of reading AA’s prices is
separate from [what an inference provider charges](#compare-api-prices).

## Compare API prices

What would the same requests cost through each route? This offline example
uses the [four GPT-6 Luna offers](DESIGN.md#hosted-api-pricing) checked in
December 2026. No adapter, account, or inference call is required.

```python
from fractions import Fraction
from who_serves_what import pricing

def prices(**requirements):
    return pricing.compare("gpt-6-luna", [pricing.Request(10_000, 1_000)],
                           quotes=pricing.LUNA, **requirements)

now = prices()["ranked"]
assert [row["position"] for row in now] == [1, 1, 3]
assert Fraction(*now[0]["total"]) == Fraction("0.00150")
(us,) = prices(geography="US")["ranked"]
assert us["offer"]["provider_id"] == "us.openai.gpt-6-luna"
assert Fraction(*us["total"]) == Fraction("0.00165")
later = prices(max_batch_hours=24)["ranked"][0]
assert later["offer"]["tier"] == "Batch"
assert Fraction(*later["total"]) == Fraction("0.00075")
```

Each `Request` gives total input and billed output. For example,
`Request(10_000, 1_000, cache_read=3000, cache_write=2000, reasoning=400)`
bills 5,000 uncached input tokens, 3,000 reads, 2,000 writes, and 1,000
output tokens. The output already includes the 400 reasoning tokens.
Pass one request per prompt so each selects its own context band.

By default only synchronous offers qualify. Set `tier="Batch"` and
`max_batch_hours=24` to require Batch. Adding `pricing.FLEX` to the quotes
offers a separate choice at the same rates. A geographic filter requires
an exact match. `default` offers no guarantee of US-only processing.

Inspect `excluded` for unmet requirements and `unranked` for conflicting
quotes, different currencies, or missing prices. Each ranked row gives
the source and schedule in `quote` and a breakdown in `requests`. Recover
exact amounts with `Fraction(*pair)` from `total` and each entry in `costs`.
For serving your own adapter, [check compatibility and compare hosts](#compare-hosts-for-a-workload).

## Compare aggregator coverage

Which catalogs identify the routes you need and show enough prices to
cost your requests? Start with the four short-context offers in the
[December 25 comparison](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/17).
The reference quotes come from the providers. The listings come from
separate checks of the catalogs.

```python
from dataclasses import replace
from who_serves_what import coverage, pricing, refresh

def compare(snapshot):
    return coverage.compare(snapshot, [pricing.Request(10_000, 1_000)],
                            references=pricing.LUNA)

run = coverage.refresh(coverage.LUNA)
snapshot = run["snapshot"]
before = compare(snapshot)
router = before["aggregators"]["OpenRouter"]
assert (router["identified"], router["complete"], router["total"]) == (4, 4, 4)
for feed in before["surfaces"]:
    if feed["aggregator"] == "OpenRouter":
        print(feed["surface"], feed["complete"], feed["total"])

# Simulate a confirmed empty US listing on the next check.
us = next(c for c in coverage.LUNA if c.surface == "us")
empty = replace(us, retrieved_at="2026-12-28T12:00:00Z", observed_on=None,
                evidence_url=None, revision="example-2", listings=())
later = coverage.refresh([empty], previous=snapshot)
after = compare(later["snapshot"])
(loss,) = coverage.changes(before, after)["lost"]
assert loss["target"]["offer"]["provider_id"] == "us.openai.gpt-6-luna"
```

OpenRouter’s global feed accounts for two offers. Its US feed and Batch
listing each add one. See `offers` in each group for the exact gaps, the
source rows, and missing or conflicting charges. `models` records presence
even when a route is ambiguous. `complete` counts targets with a complete,
consistent price for this workload. A request that uses cache reads needs
more evidence than the two rates recorded in the December 25 check.

To compare a different provider mix, pass `coverage.GEMINI` to
`coverage.refresh` and `references=[coverage.FLASH]` to `coverage.compare`.
The Gemini 3.8 Flash example uses Google’s December 2026 text rates.
A marketplace’s list price alone cannot identify who serves a request.

Keep coverage history in its own directory. Use `refresh.save(run, path)`,
`snapshot = refresh.load(path)`, and `refresh.inventory(snapshot)`.
Pass new `coverage.Check` records to `coverage.refresh` with `previous=snapshot`.
An omitted feed keeps its last reading. An empty successful check confirms
absence. If a check fails, set `error` and supply no listings. The last
confirmation stays available under `last_confirmed`. Pass `now=` with an
offset to assess freshness on a later date.

These [reviewed snapshots](DESIGN.md#aggregator-coverage) work offline.
They establish what a catalog showed on the recorded date. Check the
provider for direct billing, access, and current availability.

### Refresh price catalogs

`coverage.collect()` reads nine public JSON feeds without a key or an
inference request. It checks the Luna and Gemini listings above. The
provider quotes used to verify prices keep their original dates.
Use `coverage.sources()` to see the URLs, models, and feed names.

```python
from pathlib import Path
from who_serves_what import coverage, pricing, refresh

folder = Path.home() / ".local/state/who-serves-what/catalogs"
previous = refresh.load(folder)
run = coverage.collect(previous, recheck_after=60)
refresh.save(run, folder)

for name, outcome in run["report"]["sources"].items():
    print(name, outcome["status"], outcome["error"] or "")
    for change in ("added", "corrected", "removed"):
        print(change, len(outcome[change]))

def luna(snapshot):
    return coverage.compare(snapshot, [pricing.Request(10_000, 1_000)],
                            references=pricing.LUNA)

current = luna(run["snapshot"])
for name, catalog in current["aggregators"].items():
    print(name, catalog["complete"], "of", catalog["total"])
if previous is not None:
    print(coverage.changes(luna(previous), current))
```

Pass `sources=("openrouter_global", "openrouter_us", "openrouter_batch")`
to check only those Luna feeds. A new or changed feed requires two matching
reads, including the first confirmation that a model is absent. The example
waits 60 seconds between passes. Unchanged feeds need one read.

The report shows additions, corrections, and removals, with the previous
and current evidence for each feed. A failed feed retains its last confirmation.
Inspect `run["report"]["alerts"]` for failures and stale readings, including
older checks outside the selection. Replay the saved run with the same
selection and starting snapshot by passing `replay=refresh.captured(folder)`.
The snapshot, responses, and report stay local.

For recurring checks, `coverage.update(folder, recheck_after=60)` loads, collects, saves,
verifies the stored copy, and returns the report. Preview with
`dry_run=True`. If starting from an empty directory, set
`first_publication=True` once. See the [feed mappings and optional daily
job](DESIGN.md#collecting-price-catalogs). Artificial Analysis and Pareto
Inference still take reviewed checks through `coverage.refresh`.

## Check model access

Which models qualify for reduced refusals under Daybreak Blue alone?
This offline example compares the three releases in the
[December 16, 2026 report](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/3).
It assumes the user can already select each model in Codex.

```python
from dataclasses import replace

from who_serves_what import access

workspace = access.Conditions(
    path="workspace", model_access=True, request_enabled=True,
    workspace_approval="Daybreak Blue", user_tier="Daybreak Blue",
)
query = {
    "provider": "OpenAI", "product": "Codex",
    "access_tier": "Daybreak Blue", "as_of": "2026-12-16",
}
report = access.compare(workspace, **query)
for row in report["results"] + report["review"]:
    print(row["model_version"], row["status"], row["reason"])

assert {r["model_version"] for r in report["results"]
        if r["status"] == "reduced_refusals"} == {"GPT-6 Sol", "GPT-6 Luna"}

red_workspace = replace(workspace, workspace_approval="Daybreak Red")
astra = access.compare(red_workspace, model_version="GPT-6 Astra", **query)
assert astra["results"][0]["status"] == "reduced_refusals"
```

The user's tier stays Blue. [OpenAI's table](https://help.openai.com/en/articles/20001258-openai-daybreak-trusted-access)
gives GPT-6 Astra standard safeguards in the first workspace. Changing the
workspace approval to Red changes the outcome. Reduced refusals describe
the documented safeguards for authorized internal defensive work. They
predict no particular answer or refusal rate.

### Supply the access conditions

Use `access.catalog(**query)` to inspect rules without account information.
Each filter is optional and matches exactly. Omit `as_of` for the latest
bundled snapshot. Supply a date as `YYYY-MM-DD` to use the most recent
check on or before that day. The [source register](DESIGN.md#model-access)
lists the releases covered by each snapshot.

Choose the path used for the request. `model_access` records whether the
account or project can use the selected model. Set it to `True` across
several models only if that assumption applies to each. `request_enabled`
records whether Daybreak is on for this request. Leave unknown facts
unset. A missing control alone cannot establish that Daybreak is off.

| `path` | Product and sign-in | Additional facts |
| --- | --- | --- |
| `individual` | Codex with the individual's ChatGPT account | `individual_approved` records individual Blue approval. It grants no API entitlement. |
| `workspace` | Codex with a managed ChatGPT account | `workspace_approval` and the effective `user_tier` for that user or role. |
| `project` | Responses API or Codex with a project key | `organization_approval`, `named_project` (a non-default project), and the effective `project_tier` for that project. |

Use `"Standard"`, `"Daybreak Blue"`, or `"Daybreak Red"` for the
tier and workspace or organization approval fields. For example, check
the [Responses API](https://developers.openai.com/api/docs/guides/daybreak)
with a Blue-enabled project in a Blue-approved organization.

```python
from who_serves_what import access

project = access.Conditions(
    path="project", model_access=True, request_enabled=True,
    organization_approval="Daybreak Blue", named_project=True,
    project_tier="Daybreak Blue",
)
api = access.compare(
    project, provider="OpenAI", product="Responses API",
    model_version="GPT-6 Astra", access_tier="Daybreak Blue",
)
(row,) = api["results"]
assert row["program"] == "daybreak_blue"
assert row["status"] == "standard_safeguards"
assert row["reason"] == "organization_approval"
```

For GPT-6.2 and later, project comparisons also check `retention` when
it can affect the outcome. Use `"standard"` for ordinary retention.
For Zero Data Retention, use `"zdr_validated"` or `"zdr_unvalidated"`
according to the project's Private Safety Processing status.

- `results` separates `standard_safeguards`, `reduced_refusals`, and
  `unavailable`. Unavailable applies to the requested configuration.
- `review` holds `unknown` cases. Check `reason` for a missing fact,
  conflicting evidence, or a configuration outside the catalog.
- `rules` preserves the requirements, documented outcomes, sources, and
  check dates. Save the whole report as JSON and pass the decoded report
  to `access.replay` to recompute it from those rules.

### Link a tested configuration

If a study documents the tested conditions, replace its `rates.Result`
before building the leaderboard. Use
`result = access.link_result(result, tested=conditions, as_of=study_date)`
with the test date and the study's own conditions.
Use `standard_safeguards` or `reduced_refusals`
for `safeguards` when the study establishes that status. The helper
returns a copy with the policy URL and the study's `access.Conditions`
in `result.tested`. It preserves counts and rates. Incomplete, conflicting,
and already linked results stay unchanged.

For the OpenAI Responses API, set `program` on `rates.Result` if the
study reports it. The value must agree with the rule. The linked copy
records the rule's program and whether the policy supplied the name
in `policy_added_program`. For OpenAI Codex, leave `program` unset even
on custom tiers.

The leaderboard keeps different programs on separate rows. An original
with the same `tested` conditions and no program shares a row with its
linked copy when the program is unambiguous. If the original lacks
`tested`, keeping both counts the run twice and can change other ranks.
The leaderboard cannot tell whether a run with unknown conditions is
the same run.

If several programs match, the leaderboard leaves `program` unset.
It considers each report's own requirements when finding possible
programs. It combines unnamed reports only when the same programs
match and the reports agree on the relevant settings.
A report that fits A or B stays separate from one that fits
C or D, even when their counts agree. If a study explicitly
names a program, that statement can make another study's choice
ambiguous even without a link. An inferred name cannot supply that
independent evidence.

Before combining studies that add requirements, the leaderboard checks
each one against the linked sources for each program. If the study
cannot join a program on its own, its requirements cannot decide which
other study joins that program. The leaderboard repeats the comparison
after ruling out ambiguous choices. If two studies each fit alone
but exclude each other when paired, a third study with a missing
rate cannot settle the choice between them.

It then matches studies that repeat an existing requirement. For
example, if a policy or study already separates measurements by
retention alone, repeating that check leaves the grouping unchanged.
This holds even when the study that established the split used a
different retention setting.
If every study checking retention also checks approval, a retention-only
report can make retention apply more widely. The same report can rule
out another program that tested a different retention setting.
Even a report that repeats a check in isolation can change which
measurements it applies to when another study joins. If the two
reports then rule each other out, both keep their program unknown.

The leaderboard rechecks each assignment against the final groups. A later
retention check can separate a measurement from the only link
supporting its program.

The leaderboard also checks settings for products such as Codex
that have no program.
For example, when a project rule checks workspace approval, a study
in a Red workspace cannot add an individual approval requirement
to runs in a Blue workspace. The same distinction holds when the
studies themselves specify workspace approval. Adding a report with
no rate or study requirements leaves that distinction intact.

For a custom access tier, pass the dated policy in `rules=` and use
the same tier name in the rule and the study. For example, a custom
tier can require a Blue workspace grant. Record the custom name in
`result.access_tier` and the actual grant in `conditions.user_tier`.

To require a setting from the study, name it in `additional_conditions`
on the `rates.Result` with its `tested` conditions. For example,
`additional_conditions=("retention",)` leaves a project measurement
unlinked until the study reports retention, even if the model's rule
leaves that setting optional. A second measurement of the same
configuration cannot supply a policy link for the combined row while
that evidence is missing. The rate and rank are unaffected. If the
counts conflict, each separate unranked row keeps the links supported
by its own reports.

The leaderboard groups runs by the conditions for the sign-in path used.
A Codex run with an individual sign-in and one with a project key keep
separate rows even if both recorded three refusals in ten attempts.
The bundled project rules ignore individual approval. If a custom
rule checks another condition, such as retention for a workspace,
`access.link_result` records its name in `result.additional_conditions`.
The linked observation records all required policy fields in
`result.policy_conditions`, including sign-in facts and checks the
study already required.
`result.policy_added_conditions` records only the fields linking added.
For example, if both the study and the policy require retention,
`retention` appears in the first list and stays out of the second.
The leaderboard then compares retention across all otherwise matching
measurements. If a project rule also checks workspace approval, the
leaderboard compares both that approval and the user tier. For a
workspace sign-in, a Blue or Red project grant requires a named
project. That requirement applies only to runs with those grants.

Even a source with a missing rate can identify retention
as relevant. Its own row stays unranked. Different retention settings
keep separate rows.
The board's `observations` keep each source's facts, field declarations,
and policy link for `rates.Evaluation.from_board`. New links also save
the matching dated rules in `policy_rules`. Replay applies those rules
to the saved facts. If the evidence is incomplete or the rules now
give a different safeguards status, the link loses its influence on
grouping and program assignment and disappears from the displayed
rows. Correcting the sign-in path also withdraws a link to a rule for
the original path. Another source's valid link can still appear on the
combined row, even when neither policy names a program. The source
observation keeps its original URL and program.
For ranking, replay withdraws a name supplied only by that policy.
A name reported by the study stays in effect. Older records without
a program origin retain the recorded name.

Without saved rules, replay can perform only the checks the recorded
fields establish. A citation with `tested` needs a source URL, provider,
product, access tier, settings, and safeguards. For OpenAI, the study
must establish `standard_safeguards` or `reduced_refusals`. A Blue or
Red request with `request_enabled=False` can support standard safeguards.
An unknown request setting cannot establish that fallback.

For other providers, a study can cite a source without recording model
access. An explicit denial invalidates the citation. If the record shows
that a policy was checked, replay requires confirmed model access and
a safeguards outcome. A program name supplied by the policy establishes
that requirement even if the saved rules and checks are missing.
A study label such as `Content review` can describe
that outcome. Neither `unknown` nor `unavailable` establishes it.

If the recorded fields rule out the corrected sign-in path or the saved
program conflicts with the OpenAI product and tier, the citation can no longer
support another report. For example, a Blue Responses API result named
`standard` keeps that name on its own row and loses the link.
An explicit denial of model access or a project grant above the
organization's approval invalidates an older Daybreak link even
when linking added no fields. If an older link added retention,
the link still requires a known retention setting. Some older records
list only checks outside the sign-in path. Replay preserves that
constraint even for checks the study already required. When a grant
changes, replay uses the recorded checks to update the displayed
requirements, including on rows with a missing rate. For example, if a
workspace study corrects a project grant from Blue to Standard, the
project type stops separating runs unless independently required.

## Find hosts for your adapter

```python
from who_serves_what import coreweave, fireworks

for provider in (coreweave, fireworks):
    report = provider.collect()
    for offer in report["offerings"]:
        ranks = offer["min_rank"], offer["max_rank"]
        print(offer["host"], offer["deployment"], offer["base_id"], ranks)

    for item in report["review"]:
        print(item["base_id"], item["reason"])
```

A **collector** reads a provider’s sources and returns structured records.
CoreWeave’s collector covers serverless deployments. Fireworks’ collector
covers serverless and dedicated deployments.
Each call above reads public documentation, requires no credentials, writes
no files, and makes no inference requests. You can call either collector
independently and serialize its result with `json.dumps(report)`.

### Narrow a leaderboard to available bases

Pass collector reports to `leaderboards` or `leaderboard` to attach hosts
to matching model versions. Each board applies the host filters separately. Set
`hosts` to keep only the selected hosts’ offerings. Set `deployment` to
`"serverless"` or `"dedicated"` to keep only that kind. This example uses
[Qwen’s Terminal-Bench 2.1 results](https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md).

```python
from who_serves_what import coreweave, fireworks, rankings

board = rankings.leaderboard(
    "terminal", "Terminal-Bench", "2.1",
    reports=[coreweave.collect(), fireworks.collect()],
    hosts=["CoreWeave", "Fireworks"],
    deployment="serverless",
)
for row in board["ranked"]:
    print(row["position"], row["model_version"], row["hosts"])
for row in board["unranked"]:
    print(row["hosts"], row["reason"])
```

Each model or agent keeps its score on one row and lists every matching
host ID with its deployment type. Only `offerings` count toward
availability. A provider’s `review` items still need confirmation. The
exact `base_id` must match a model version or an explicit host-specific
alias. For example, Qwen3.6-35B-A3B cannot inherit the score for
Qwen3.6-27B.

An unranked row has `None` for its position. Its reason distinguishes
`unmatched_version` (no exact match), `ambiguous_version` (multiple matches),
`missing_score` (known release without a score), and `ambiguous_score`
(conflicting results for the same participant). These rows have `None`
for both `score` and `score_bounds`. A row with `ambiguous_precision`
keeps its score and bounds because several positions fit the report.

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

`fireworks.collect()` reads Fireworks’ public guides on each run.

- **Serverless:** The [serverless import guide](https://docs.fireworks.ai/serverless/specialized-model-inference/overview)
  names each base and its limits. The
  [target compatibility table](https://docs.fireworks.ai/models/serving-compatibility#what-loads-on-smi)
  shows which weights load. For the two routed-expert columns, use
  `Routed experts, shared-outer layout` and `Routed experts, per-expert layout`
  in `targets`. These names stay the same when Fireworks moves a column,
  transposes the table, or splits it into [matching fragments](DESIGN.md#reading-the-fireworks-matrix).
- **Dedicated:** Fireworks [deploys imported adapters](https://docs.fireworks.ai/fine-tuning/deploying-loras)
  in the same way as the ones it trains. Its
  [upload rules](https://docs.fireworks.ai/models/uploading-custom-models#importing-trained-models)
  set the import range. When the guide also specifies a Multi-LoRA loading
  default, `default_max_rank` records it separately. An adapter above that
  default but within the import range needs a deployment shape that supports
  its rank. Check the shape before relying on that offer.
  The rules say that only some bases accept adapters and leave
  those bases unnamed, so the collector lists the bases that Fireworks
  [trains with LoRA](https://docs.fireworks.ai/fine-tuning/models#model-ids).

Confirm a dedicated base with Fireworks before you rely on it. A base missing
from the training table may still accept adapters. Fireworks’
[model library](https://fireworks.ai/models) can also contradict the table.
On December 17, 2026, the library marked fine-tuning as unsupported for three
of the table’s 33 bases: Beam 1.0, Nemotron Lightning 3.5, and
Qwen3-VL-8B-Instruct.

To require an additional check of each offering against the
[List Models API](https://docs.fireworks.ai/api-reference/list-models),
pass a key explicitly. The check follows the API’s published format and has
not yet been run with a live key.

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
- `review` lists unresolved bases and the deployment type in question. A base
  can be under review for one type and offered for the other. Check for missing
  target information, incompatible rank limits, or a disagreement between
  sources. An API flag alone cannot establish whether the host accepts
  externally trained adapters. Account access and capacity can still affect
  loading. A Fireworks base under review can still have verified `targets`,
  for example when none of its weights can be loaded.

Limits and `targets` that a collector cannot establish appear as `None` in
Python and `null` in JSON. Check with the host before relying on an unknown
limit. For example, which weights load on a dedicated Fireworks deployment
depends on the base and on
[how the adapter is served](https://docs.fireworks.ai/models/serving-compatibility).

If a requested source is unavailable or its format cannot be interpreted,
both collectors raise `who_serves_what.CollectionError`. A failed Fireworks
API check never silently falls back to the guides alone.

## Compare hosts for a workload

Use `providers.compare` after choosing a model version. The comparison
runs offline on [collector reports](#interpret-the-result), prices, and
measurements you supply. For example, these two fictional hosts both
accept a rank-16 adapter that modifies attention weights. North charges
less for input and South charges less for output.

```python
from dataclasses import replace

from who_serves_what import providers

model = "Lab/Alpha-1"
adapter = {
    "adapter_version": "Lab/Summary@v2",
    "rank": 16,
    "targets": ("Attention",),
}
north = ("North", model, "serverless")
south = ("South", model, "serverless")
reports = {}
for host, base, deployment in (north, south):
    offer = {
        "host": host, "base_id": base, "deployment": deployment,
        "adapter_support": "external", "min_rank": 4, "max_rank": 32,
        "targets": {"Attention": "supported"},
    }
    reports[host] = {"offerings": [offer], "review": []}

short = providers.Workload(900, 100, settings="US East, warm, uncached")
long = replace(short, input_tokens=100, output_tokens=900)
quote = providers.Price(
    input_rate="1.00", output_rate="5.00", per_tokens=1_000_000,
    adapter_charge="0.0001", currency="USD", settings=short.settings,
    source_url="https://example.org/quotes", source_date="2026-10-04",
    **adapter,
)
timing = providers.Measurement(
    value=80, unit="ms", statistic="p50", workload=short,
    source_url="https://example.org/timings", source_date="2026-10-05",
    **adapter,
)
speed = replace(timing, value=50, unit="tokens/s", statistic="mean")

def compare(workload):
    return providers.compare(
        model, deployment="serverless", reports=reports, workload=workload,
        prices={north: quote, south: replace(quote, input_rate=3, output_rate=1)},
        latency={north: timing, south: replace(timing, value=90)},
        throughput={north: speed, south: replace(speed, value=100)},
        **adapter,
    )

result = compare(short)
for metric in ("cost", "latency", "throughput"):
    board = result[metric]
    for row in board["ranked"]:
        print(metric, row["position"], row["host"], row["score"], board["unit"])

assert result["cost"]["ranked"][0]["host"] == "North"
assert compare(long)["cost"]["ranked"][0]["host"] == "South"
```

| Input tokens | Output tokens | North (USD) | South (USD) | Cheapest |
| ---: | ---: | ---: | ---: | --- |
| 900 | 100 | 0.0015 | 0.0029 | North |
| 100 | 900 | 0.0047 | 0.0013 | South |

For the short answer, North returns the first token sooner (80 ms).
South generates more output tokens per second (100). Both timings stay
`unranked` for the long answer because the workload changed.

### Supply comparable evidence

- Map each host name to its report, including hosts with only `review`
  items. Any host named in a review item must match the report key.
  If a host uses a different ID for the exact release, pass
  `base_ids={"Fireworks": "accounts/fireworks/models/qwen3p8-27b"}` for
  `Qwen/Qwen3.8-27B`. Key each price or measurement by
  `(host, base_id, deployment)` with the host's ID.
- Give `compare`, `Price`, and `Measurement` an `adapter_version` that
  identifies the exact weights across hosts, such as `Lab/Summary@v2`.
  Use a distinct identifier for each revision. A timing for
  `Lab/Summary@v1` stays `unranked` for v2 even if both adapters have
  the same LoRA rank and targets.
- Supply the `rank` and at least one name in `targets` for the request
  and each record. Use a tuple or list when reusing targets across calls.
  A different version, rank, or target set leaves the affected metric
  `unranked` with reason `different_adapter`.
- Check `eligible`, `excluded`, and `review` before comparing scores. An
  out-of-range rank or a blocked or ignored required target excludes an
  offer. Unknown rank limits, missing target support, and unresolved
  collector findings require review. See the returned `reason` and
  check `report_metadata` for each collector's sources and check time.
- Specify input and output token counts for one request. Use the same
  `settings` string for comparable conditions such as region and cache
  state. Performance measurements must also match both token counts and
  `concurrency` (default 1).
- Supply a `Price` for the applicable billing tier. Include per-token
  adapter surcharges in the rates. Give any additional per-request charge
  in `adapter_charge`, using zero for a confirmed absence of a fee and
  `None` for an unknown fee. The default `currency` is `"USD"`.
- Supply time to first token in `"ms"` and output throughput in
  `"tokens/s"`. Use `latency_statistic` and `throughput_statistic` to
  select the statistics (defaults `"p50"` and `"mean"`).
- Each board separates `ranked` and `unranked` offers. Check `evidence`
  for the supplied terms or measurements, source URL, and date. An
  incomplete quote can leave cost unknown while both speed measurements
  still count. See [how the comparison works](DESIGN.md#provider-comparisons)
  for the exact bill, precision rules, and exclusions.

## Check provider terms

Can a host serve an adapter, and what do its terms say about benchmarking
the service? This offline example uses a fictional offer and a dated reading
of [Fireworks’ terms, § 2.2(i)](https://cdn.sanity.io/files/pv37i0yn/production/60909f1a2f0cae74deb6ba7fc0f6eda8ab3bac4b.pdf#page=3).
It needs no credentials and makes no requests.

```python
import json

from who_serves_what import providers, terms

offer = {
    "host": "Fireworks", "base_id": "Lab/Alpha-1", "deployment": "serverless",
    "adapter_support": "external", "min_rank": 4, "max_rank": 32,
    "targets": {"Attention": "supported"},
}
board = providers.compare(
    "Lab/Alpha-1", deployment="serverless", adapter_version="Lab/Summary@v2",
    rank=16, targets="Attention", workload=providers.Workload(900, 100, "warm"),
    reports={"Fireworks": {"offerings": [offer], "review": []}},
)
(host,) = board["eligible"]
report = terms.compare(
    host["host"], product="Inference API", deployment=host["deployment"],
    use="benchmarking", as_of="2026-12-24T19:47:30Z",
)
(rule,) = report["results"]
assert rule["status"] == "restricted"
print(rule["action"], rule["conditions"], rule["exceptions"])
print(rule["source_url"], rule["section"], rule["checked_at"])
assert terms.replay(json.loads(json.dumps(report))) == report
```

Use `benchmarking` for measuring the service itself. For Fireworks,
`model_evaluation` puts a live test of the model in `review` because the
scope of the test matters. With `published_scores`, § 2.2(i) is silent on
reading an independent score offline. Check the publisher’s terms as well.

Both providers have readings for `account_information`, `identity`,
`automated_access`, `benchmarking`, and [`data_handling`](#data-handling).
Use the host names from the collectors.

| Provider | Product | Deployment | Scope |
| --- | --- | --- | --- |
| Fireworks | `Inference API` | `serverless` or `dedicated` | Includes the general grant under `service_access` |
| CoreWeave | `Cloud Platform` | `dedicated` | Includes `resale` through an authorized partner |
| CoreWeave | `Inference API` | `serverless` | Check which agreement governs the account. Candidate clauses stay in `review` |

For a route through another provider, pass its name as `intermediary`.
Both parties appear in `review` until you establish whose terms apply.
Pass their names in `governing`, for example `governing=["Gateway"]` if
only that intermediary’s terms apply. Missing terms still require review.

`results` distinguishes express permission (`permitted`), a prohibition
or requirement (`restricted`), and an examined provision that leaves the
question open (`silent`). Silence grants no permission. When `review`
contains rows, inspect their reasons and sources before relying on the
comparison. These readings cover selected clauses. Check your agreement
and any additional terms for your use.

### Check for changes

`as_of` selects what was known by that instant. It defaults to the latest
check in the supplied history. The provider’s `revision_date` and
`effective_date` are separate from `checked_at`. A date is `None` when
the document gives no fixed date for it.

Suppose a provider announces a change on July 1 that takes effect on
August 1. A July 15 comparison still shows the earlier rule and saves
both readings in `checks`. If only the new edition covers the requested
use, the clause appears in `review` with reason `not_yet_effective`.
The switch happens on August 1 at midnight UTC.

For example, simulate a later check that could not verify the document.

```python
baseline = [c for c in terms.PUBLISHED if c.checked_at <= rule["checked_at"]]
history = terms.refresh(
    baseline, source=rule["source"],
    checked_at="2026-12-25T10:00:00Z", read=lambda: None,
)
delta = terms.changes(history, source=rule["source"], since=rule["checked_at"])
assert delta["stale"] and not delta["removed"]
latest = terms.compare(
    "Fireworks", product="Inference API", deployment="serverless",
    use="benchmarking", history=history,
)
assert latest["review"][0]["stale"]
```

For a successful check, supply a function that returns a complete
reviewed `terms.Version`. Each clause applies to all the document’s scopes
by default. For a serverless-only clause, pass `scopes=(serverless,)` to
`terms.Clause`, using the corresponding `terms.Scope` from the document.
If a reviewer confirms that the last tracked clause has disappeared,
pass `clauses=(), withdrawn=True` to `terms.Version`. An unconfirmed empty
reading counts as a failed check.

Keep the returned history for subsequent checks. `terms.changes` reports
additions, edits, removals, and scope changes when observed, even for
changes that take effect later. [The design](DESIGN.md#provider-terms)
explains how to update a document. The daily host collectors leave these
readings alone.

## Refresh the data

`refresh.run` collects CoreWeave and Fireworks, compares the result with the
snapshot you last accepted, and returns the next one. It writes no files, so
each call is a dry run until you store what it returns.

```python
from who_serves_what import refresh

accepted = refresh.load("data")  # None before the first run
result = refresh.run(accepted, recheck_after=60)
print(refresh.summary(result["report"]))
refresh.save(result, "data")
```

- `result["snapshot"]` holds the accepted records by source, as the example
  below shows.
- `result["report"]` lists the additions, corrections, removals, and
  failures for each source. `alerts` names every source that failed, awaits
  review, or has gone unconfirmed for longer than `stale_after`, which
  defaults to two days.
- `result["bodies"]` maps each hash to the page that was read.
  `refresh.save` stores those pages under `evidence/`.

```python
for record in result["snapshot"]["data"]["fireworks"]["records"]:
    value = record["value"]
    print(record["kind"], record["basis"], value["deployment"], value["base_id"])
    for entry in record["evidence"]:
        print("  ", entry["url"], entry["location"], entry["quote"])
```

- `kind` is `offering`, or `review` for a base that the guides leave
  unsettled. `value` is the collector’s entry for it.
- `evidence` cites each table row with a cell that holds only the base ID. For
  an offering, the rows come from the page that lists the bases for its
  deployment type. Each entry gives the page’s address, the retrieval time,
  the SHA-256 of the page, the line, and the quoted row. `verified_fields`
  names the values that the row states. For new and corrected offers,
  the base row’s `rule` cites CoreWeave’s upload requirements or the lines
  that set Fireworks’ rank limits. Fireworks serverless records also cite
  the matrix header, row, and column for each target. The refresh checks
  the mark against both labels.
- `basis` is `documented` or `inferred` for an offering. Fireworks’ dedicated
  bases are inferred, so [confirm them](#fireworks) before you rely on them.
- `observed_at` is the time of the run that first accepted the current
  value. `history` keeps each earlier value with its own evidence.

An added or changed offer is accepted only after two checks. Every quoted
row is read again in the captured page, and one row has to state the base ID
together with each value in `verified_fields`. A second read,
`recheck_after` seconds later, has to show the same change. A withdrawal
needs the second read too. A source that fails a check, that its collector
can no longer interpret, or that is unavailable keeps its last accepted data
and dates, and the snapshot counts the failure. Store the result in either
case.

An unchanged rerun or a reordered table leaves the records, their dates, and
the snapshot’s `revision` as they were. The `checksum` covers the whole
snapshot, including the time each source was last checked, so it identifies
one run’s copy. A withdrawn offer moves to `withdrawn` with the date and
keeps its history if it returns.

Some changes wait for a maintainer:

- A source loses more than ten records at once, or more than half of them.
- An offer leaves the result without a table row that explains it, and its
  page still names the base.
- A previously covered target disappears while the Fireworks serverless
  guide still lists the base. `lost_target_coverage` identifies each lost
  base and target pair. An explicit change to a known mark, such as
  `supported` to `blocked`, follows the ordinary two-read check.
- A benchmark edition is new or retired.
- A published table keeps its edition but its recorded method changes.
  Approve a wording correction only if the scores remain comparable.
  Give a different grading rule or harness its own edition.
- A row of an AA board changes its name, identifier, creator, release date,
  provider, variant, harness version, or benchmark identifier, or loses a score.

A base whose ID a host renames counts as one removal and one addition. It
waits only if the removal meets one of the first two rules, for example
because an example on the page still uses the old ID. The report lists each
waiting change under `review` with an `id`, and the summary shows what the
source proposes. Run again with `approved=[...]` to accept those items. The
snapshot keeps an approval while its item still stands, also through a run
that cannot read the source. The report lists the approvals each run relied
on, and `unmatched` lists every id that names no item of the sources you
chose. [DESIGN.md](DESIGN.md#automated-refreshes) describes each rule.

### Read the published snapshot

The [refresh workflow](.github/workflows/refresh.yml) calls `refresh.daily`
every day and on demand. It publishes the snapshot on the `snapshots` branch
and reads it back to check that readers receive the same copy. To preview
the next refresh locally, call `refresh.daily(snapshot, recheck_after=60)`.

```python
from who_serves_what import rankings, refresh

snapshot = refresh.published()
reports = refresh.reports(snapshot)
score_snapshot = snapshot if "qwen_card" in snapshot["data"] else refresh.bundled()
board = rankings.leaderboard(
    "terminal", "Terminal-Bench", "2.1",
    evaluations=refresh.evaluations(score_snapshot),
    reports=reports.values(), hosts=["CoreWeave", "Fireworks"],
)
```

Older snapshots contain only host catalogs. In that case the example pairs
the published offers with the Qwen scores shipped in the package. Check
`board["source_url"]` and `board["source_date"]` for the reading used.

`refresh.published` raises `CollectionError` if the snapshot fails its
`revision` or its `checksum`. Pass `revision=` to require particular data,
or `checksum=` to require one exact copy.
`refresh.reports` returns one collector report per host for `leaderboards`
and `providers.compare`. A failed, held, or stale source sends its previous
offers to `review` with reason `source_failed`, `source_held`, or
`source_stale`. To compare the last confirmed offers, use
`refresh.reports(snapshot, historical=True)`. In both views, `checked_at`
gives the last confirmation date, and the Fireworks compatibility link
points to the section verified on that date. Check the date even for a
healthy snapshot because the schedule itself can stop.
`refresh.evaluations` returns the published benchmark comparisons and
`refresh.outcomes` returns the published label counts. Omit `evaluations`
from a ranking call to use the package’s dated comparisons, which include
the separate [coding agent snapshot](#artificial-analysis-scores).
`snapshot["health"]` also shows whether the latest run failed or is waiting
for review.

When a run raises an alert, `refresh.alert_comment(report, snapshot)`
describes it in Markdown, from the report and the snapshot that the same run
returned: each source with its state and error, the ids of the items that
await review, and how the pages that the run read differ from the source’s
last confirmed read. The workflow can post that text on an issue of your
choice, as [DESIGN.md](DESIGN.md#operating-the-workflow) describes under
**Record of alerts**.

The schedule is GitHub’s, and no other service watches it. A run can start
late or not at all, and the dates in the snapshot are the only sign that a
refresh was missed. [DESIGN.md](DESIGN.md#operating-the-workflow) covers
the first publication, which creates the branch, as well as approvals and
repair.

### Read the bundled tables again

The scores and counts behind the bundled comparisons come from four published
tables. `refresh.bundled` returns the last accepted reading, which ships with
the package. Pass it to `refresh.run` with the names of the tables to read
them again.

```python
from who_serves_what import rankings, refresh

tables = ["qwen_card", "openai_launch", "agent_board_capture", "xstest_labels"]
result = refresh.run(refresh.bundled(), sources=tables, recheck_after=60)
print(refresh.summary(result["report"]))

snapshot = result["snapshot"]
for record in snapshot["data"]["qwen_card"]["records"]:
    (evidence,) = record["evidence"]
    print(record["value"]["model_version"], evidence["quote"])
    print("  ", evidence["url"], evidence["location"])

boards = rankings.leaderboards(evaluations=refresh.evaluations(snapshot))
```

The names stand for Qwen’s model card, OpenAI’s launch page, a dated copy of
AA’s agent board, and the human labels in XSTest’s repository. The dated
capture can be replayed offline without a paid API key. It stays out of
the public snapshot.

- A score’s evidence gives the row, the column, and the text of its cell. In the
  copy of AA’s board, a JSON file, it gives a pointer and the number, on a scale
  from 0 to 1. A count of labels gives the label, the category of the prompts,
  and a quote such as `101 of 250`.
- `basis` is `self-reported` for every score in a table by the vendor of one of
  its models, an index included. Elsewhere it is `measured` for results that an
  evaluator published, and `derived` for an index, which keeps its formula and
  its component scores.
- A corrected score keeps the earlier one in `history`. A table that no longer
  has the expected rows and columns fails, and its last accepted reading
  stays.
- `refresh.outcomes` returns the counts for `rates.leaderboards`, as
  `refresh.evaluations` returns the scores for `rankings`.

[DESIGN.md](DESIGN.md#published-tables) says what a maintainer describes, how each
table is read, and how a new reading is shipped.

### Look for newer benchmark versions and models

Each bundled table belongs to a dated release. `watch.run` looks for what the
bundled comparisons lack. It reads the records that
[Every Eval Ever](https://evalevalai.com/every_eval_ever/) added or changed
since the last run, which come from many leaderboards, and then the bundled
tables again.

```python
from who_serves_what import watch

result = watch.run()
print(watch.summary(result["report"]))

# A later run starts where this one ended.
later = watch.run(result["state"])
```

The first run covers the last eight days, about 15,000 records, and takes about
three minutes. The report lists:

- `versions`: each version of a bundled benchmark that is newer than the bundled
  one, until the package ships it.
- `changes`: each bundled score that its table no longer states, or that its
  evaluator did not state when it was last read.
- `models`: each model that has a result for a bundled version but is not in the
  package, once.
- `names`: each name that resembles a bundled benchmark but is not one of its
  known names with a version, once.
- `unread`: the records that were not read whole, and the tables that could not
  be read.

No list holds a score. Each entry links to the record or the table instead. A
[workflow](.github/workflows/watch.yml) runs the check daily and on demand.
The summary shows the lists. Seven days without new or changed records
trigger a stale-data alert. Discovery never changes a ranking by itself.
[DESIGN.md](DESIGN.md#newer-benchmark-versions-and-models) says how names are
compared and what the check cannot see.

For a task of your own, [register a catalog and discovery feeds](#monitor-your-own-benchmarks).
You can track new editions of known benchmarks and discover other benchmarks
for that task even if the package ships no results for it.

### See how each source is tracked

`refresh.inventory` lists every source with how often it is refreshed, what it
covers, and which steps a maintainer does. The bundled tables are listed as the
package ships them, unless the snapshot records runs of its own for them.
With a [coverage snapshot](#compare-aggregator-coverage), it lists just
the checked catalogs, one entry per model and surface.

```python
from who_serves_what import refresh

for source in refresh.inventory(refresh.published()):
    print(source["title"], source["refreshed"], source["confirmed_at"])
    print("  covers", source["covers"])
    print("  leaves out", source["leaves_out"])
    print("  manual", source["manual_steps"])
```

- `refreshed` is `daily` or `on_demand` for collectors and `by_hand` for
  reviewed listings, OpenAI access policies, provider plans, and provider terms.
  `reason` says why a source is not daily. A source that your version of the
  package does not know is `unknown` and has no counts.
- `runs` counts up to 30 recorded runs and says how many confirmed the source,
  how many of those changed it, and the longest time without a confirmation. It
  is `None` for a source without a recorded run.
- `confirmed_at` is the last time a run read the source and accepted what it
  found, changed or not. `source_date` is the date of the table or catalog
  when the publisher supplies one. For a manual policy source,
  `confirmed_at` gives the latest check date in the package.
  `covers["access_rules"]` lists
  the rule count, model count, and supporting references for each date.
  `covers["plans"]` lists the plan count and references for each date.
  `covers["terms"]` gives the document URL, dates, and clause count
  for each reading of provider terms.

The summary of each run ends with the same list as a table.
[DESIGN.md](DESIGN.md#tracking-by-source) shows it and compares it with
[how Benchmark Heaven and Every Eval Ever track their
sources](DESIGN.md#how-sources-are-tracked).

For Fireworks, `runs["documentation"]` tracks page changes and the time
from a rejected reading to the next confirmation. A second run that
rejects the same page continues the same stop. Snapshots from before
tracking began lack this field.

To investigate a different interval, use the `report.json` files from
the workflow’s `refresh` artifacts. Include the failed runs. For example,
save one report per dated directory under `reports/`, in date order.
The [December example](DESIGN.md#reviewing-changes-to-fireworks-documentation)
uses the merge times of the two fixes.

```python
import json
from pathlib import Path

from who_serves_what import refresh

reports = [
    json.loads(path.read_text(encoding="utf-8"))
    for path in sorted(Path("reports").glob("*/report.json"))
]
history = refresh.fireworks_history(reports)
if history:
    print(history["changed"], history["compared"], history["stops"])
```

When you have identified a fix, pass `fixes={first_failed_at: merged_at}`
to `refresh.fireworks_history`. Use the stop’s `first_failed_at` and the
pull request’s merge time, both with UTC offsets. The result keeps
`fix_hours` separate from `recovery_hours`, which includes the wait
until the next confirming run.

### Replay a saved run

`refresh.captured` returns what a stored run read, in order. A read that
failed is included, so the replay fails at the same read. Each capture
is used once. A change that needed a second read also needs that second
capture on replay. Pass the result
as `replay` to repeat that run offline from the snapshot it started with.
If you gave the run `sources`, `approved`, or `stale_after`, pass the same
again.

```python
from who_serves_what import refresh

before = refresh.load("data")
result = refresh.run(before, recheck_after=60)
refresh.save(result, "data")

again = refresh.run(
    before, replay=refresh.captured("data"), now=result["report"]["checked_at"]
)
assert again["snapshot"] == result["snapshot"]
```

### Artificial Analysis scores

Choose the source that covers your comparison. Both collectors follow
AA’s [Data API](https://artificialanalysis.ai/data-api/docs). They have
been tested offline. Live access with a key remains unverified.

| Refresh source | Collector | Required key | Scores |
| --- | --- | --- | --- |
| `artificial_analysis_models` | `artificial_analysis.collect_models` | Free, Pro, or Commercial | [Intelligence Index](#compare-across-tasks) for all model configurations |
| `artificial_analysis` | `artificial_analysis.collect` | Pro or Commercial | Coding Agent Index and its component scores |

Each score keeps the decimal text AA sent, its page, and its JSON pointer.
The free endpoint gives the published composite (`reported`) and only the
major and minor version. For example, `5` means `5.0`. The API cannot
identify a particular patch such as `5.0.2`. The coding agent index
(`derived`) keeps its formula and inputs. Its collector rejects a board
that mixes component editions or assigns the same benchmark different IDs.

To check the general index and host catalogs together, run the following
locally. Each changed source needs a second reading.

```python
import os

from who_serves_what import rankings, refresh

result = refresh.run(
    sources={
        "coreweave": {},
        "fireworks": {},
        "artificial_analysis_models": {
            "api_key": os.environ["ARTIFICIAL_ANALYSIS_API_KEY"]
        },
    },
)
if result["report"]["alerts"]:
    raise RuntimeError("Check the private refresh report before ranking.")
snapshot = result["snapshot"]
board = rankings.leaderboard(
    scope="general", view="index", evaluations=refresh.evaluations(snapshot),
    reports=refresh.reports(snapshot).values(), deployment="serverless",
)
```

AA’s [Data Platform Terms](https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf)
restrict redistribution and use in benchmarking products. The public workflow
never requests either AA endpoint. `refresh.publication` omits the API records and their
status and lists the reason under `withheld`. Credit Artificial Analysis
wherever you show its scores.

For authorized internal use, `refresh.private_board` maintains a separate
history for each board. If the second read raises a new review item,
the refresh reports a failure and keeps the last accepted scores and dates.
Give each source a private directory with a single writer. New directories
for these histories allow only the owner on POSIX systems. Check the
permissions of any existing directory before using it.

```python
import os
from pathlib import Path

from who_serves_what import refresh

source = "artificial_analysis_models"
folder = Path.home() / ".local/state/who-serves-what" / source
key = os.environ["ARTIFICIAL_ANALYSIS_API_KEY"]
preview = refresh.private_board(folder, source=source, api_key=key, dry_run=True)
print(refresh.summary(preview))
```

Use `first_publication=True` in place of `dry_run=True` once to start a new
history. Omit both flags on later runs. Check the returned report’s `alerts`
and read the accepted comparisons with
`refresh.evaluations(refresh.load(folder))`. Earlier editions remain
available. Use `rankings.leaderboards` to see them separately or specify
`version` when requesting a single edition. For the paid coding agent
board, use `source="artificial_analysis"` (the default) and select
`scope="coding"` in the index view. The report, responses, and
snapshot contain private data. [Configure the daily job](DESIGN.md#artificial-analysis-scores)
in a private deployment to keep them on one runner.

## Supply another comparison

Use one `Evaluation` per source, version, and set of comparable settings.
For `Evaluation.task`, use either spelling from the table or choose your own
string. To filter by a custom name, pass that exact string.
Pass `evaluations=[evaluation]` to `catalog`, `leaderboards`, or `leaderboard`
to replace the bundled comparisons for that call. These two rows come from
the Qwen model card linked above.

```python
from fractions import Fraction

from who_serves_what import rankings

evaluation = rankings.Evaluation(
    task="Complete terminal tasks", benchmark="Terminal-Bench", version="2.1",
    credit="Every test must pass.", settings="Terminus harness",
    source_date="2026-11-07",
    source_url="https://huggingface.co/Qwen/Qwen3.8-27B#benchmark-results",
    results=(
        rankings.Result("Qwen/Qwen3.8-27B", Fraction("73.0")),
        rankings.Result("Muse Glimmer-30B", Fraction("51.7"), base_ids=(
            ("Fireworks", "accounts/fireworks/models/muse-glimmer-30b"),
        )),
    ),
)
board = rankings.leaderboard("terminal", "Terminal-Bench", "2.1", evaluations=[evaluation])
```

For `rankings.Result`, choose the input that describes the score.

- An integer or `Fraction` specifies one value. Use `Fraction("51.7")`
  to compare the published figure exactly.
- A decimal string specifies rounding to the last written place.
  Use `"51.7"` when comparing underlying scores reported to tenths.
  This permits 51.65 through 51.75.
- A finite float specifies its stored binary value. A float cannot
  recover the original decimal or its reporting precision.

Use `display_places=2` on `rankings.Evaluation` to round the displayed
scores to hundredths after ranking. The bounds retain their full precision.

Set `unit` and `higher_is_better` when the defaults (`"%"` and `True`) differ
from the source. Use `None` for a missing score. For complete agents, set
`view="agent"` and provide the `agent` name and configuration on each result.
For a composite, set `view="index"`, supply `Evaluation.scope`, and leave
`Evaluation.task` unset. Use the full scope name, shorthand, or a custom
string. Each index compares models or complete agents separately.

### Monitor your own benchmarks

Suppose you need to mask personally identifiable information. On the same
test, you might want the highest masking F₂ or the lowest false positive rate.
The [PII Masking Benchmark](https://huggingface.co/datasets/piimb/pii-masking-benchmark)
reports both. This offline example uses fictional revisions, scores, and
editions. Your project supplies the collectors and decides what to track.

```python
import json

from who_serves_what import benchmarks, rankings, refresh, watch

task = "Mask personally identifiable information"
suite = "PII Masking Benchmark"
url = "https://example.org/masking"
directory = "https://example.org/benchmarks"

def collect():
    page = benchmarks.read(url)
    yield benchmarks.Table(
        url=url, task="pii", benchmark="piimb", version=page["version"],
        test="ai4privacy-en", credit=page["method"], settings="Sentence masking",
        metrics={
            "f2": benchmarks.Metric("proportion", higher_is_better=True),
            "fpr": benchmarks.Metric("proportion", higher_is_better=False, rounded=True),
        },
    )

def discover():
    for entry in benchmarks.read(directory):
        yield benchmarks.Candidate(**entry)

project = benchmarks.Catalog(
    tasks={task: {suite: ("0.3",)}},
    task_aliases={"pii": task}, benchmark_aliases={"piimb": suite},
    collectors={"mask": collect}, feeds={"directory": discover},
)
policy = benchmarks.Policy(notify={"corrected", "method_changed", "new_edition", "new_family"})

def reading(rows, method="Characters"):
    data = {"version": "0.3", "method": method, "rows": rows}
    return {"url": url, "text": json.dumps(data)}

def check(previous, page):
    # Each proposed change needs two independent reads for acceptance.
    return refresh.run(previous, catalog=project, policy=policy, replay=[page, page])

rows = [
    {"model_version": "Alpha@1", "f2": "0.9210", "fpr": "0.042"},
    {"model_version": "Beta@7", "f2": "0.83", "fpr": "0.010"},
]
snapshot = check(None, reading(rows))["snapshot"]
for metric in ("f2", "fpr"):
    board = rankings.leaderboard(
        "pii", "piimb", "0.3", test="ai4privacy-en", metric=metric,
        catalog=project, evaluations=refresh.evaluations(snapshot),
    )
    winner = board["ranked"][0]
    print(metric, winner["model_version"], winner["evidence"][0]["location"])
```

Alpha@1 leads on F₂ and Beta@7 on false positive rate. Each metric uses
the same model revisions. `rounded=True` preserves the uncertainty in the
last reported place. `display_places` changes only the displayed score.
A JSON `null` leaves that model unranked on that metric. An absent column
fails the read. Use `rankings.leaderboards` to get all matching rankings.

```python
reordered = check(snapshot, reading(rows[::-1]))
assert not reordered["report"]["notifications"]
revised = [{**rows[0], "f2": "0.7450"}, rows[1]]
correction = check(reordered["snapshot"], reading(revised))
change, = correction["report"]["sources"]["mask"]["corrected"]
print(change["previous"]["evidence"], change["current"]["evidence"])

held = check(correction["snapshot"], reading(revised, "Exact spans"))
item, = held["report"]["review"]
assert item["reason"] == "method_changed"
assert held["snapshot"]["data"] == correction["snapshot"]["data"]
```

Pass the returned snapshot to the next run, including after a hold or
failure. After inspecting a proposal, pass `approved=item["id"]` to
`refresh.run` to approve it. The source must confirm the change again.
Use [save and replay](#replay-a-saved-run) to retain the pages locally.

Discovery has its own state. An unfamiliar family and an untracked edition
of a known benchmark appear in separate lists.

```python
feed = {"url": directory, "text": json.dumps([
    {"task": "pii", "benchmark": "piimb", "version": "0.4", "url": url + "/next"},
    {"task": "pii", "benchmark": "Redaction", "url": url + "/redaction"},
])}
options = {"task": "pii", "catalog": project, "policy": policy, "replay": [feed]}
found = watch.run(**options)
print(found["report"]["versions"], found["report"]["families"])
assert not watch.run(found["state"], **options)["report"]["notifications"]
```

Save `found["state"]` as JSON to remember sightings. To track a candidate,
add it to your catalog and teach a collector to read its results. For live
collection, use your source URLs and omit `replay`. `benchmarks.read`
captures JSON and returns numbers as text. Each `Table` names the array
of results by JSON pointer (`rows="/rows"`) and the column with the exact
revision (`model="model_version"`).

For [per-model files](https://huggingface.co/datasets/piimb/pii-masking-benchmark-results/tree/main/results),
read both files and use `model=benchmarks.Model(url=metadata_url)`,
`rows="/scores/test"`, and a common `source_url` for the comparison.
The [offline tests](tests/test_benchmarks.py) show this layout and verify
the citations for both files.

| Event | Default review | Default notification |
| --- | --- | --- |
| `added`, `corrected`, `removed` | No | Yes |
| `new_edition`, `retired_edition`, `method_changed`, `identity_changed`, `mass_withdrawal` | Yes, during refresh | Yes |
| `new_family`, `failed`, `stale` | Inapplicable | Yes |

Set `Policy(review=..., notify=...)` independently. Each set replaces its
default. Both runs return `report["notifications"]` for your workflow to
act on. Refresh also lists outstanding health problems in `report["alerts"]`
and decisions in `report["review"]`. Your project controls scheduling,
messages, pull requests, and publication. See [how verification and
discovery work](DESIGN.md#caller-defined-benchmarks).

#### Compare reports and complete systems

Which system earned the score? Two pipelines can use the same model and
produce different results. Use `view="participant"` to compare their runs
alongside models, agents, tools, and baselines on a common test. Give
detection and end-to-end replacement different `test` names.

```python
import json

from who_serves_what import benchmarks, rankings, refresh

url = "https://example.org/runs"
rows = [
    {"run": "a", "name": "Alpha", "version": "1", "setup": "base", "recall": 87},
    {"run": "b", "name": "Alpha", "version": None, "setup": "base", "recall": 89},
    {"run": "c", "name": "Masker", "version": "2", "setup": "Alpha@1", "recall": 92},
    {"run": "r", "name": "Original", "version": None, "setup": "unchanged", "recall": 0},
]

def collect_runs():
    benchmarks.read(url)
    yield benchmarks.Table(
        url=url, task="mask", benchmark="Example", version="1", test="detection",
        credit="Character recall", settings="English", source_snapshot="release-7",
        metrics={"recall": benchmarks.Metric("%", True)},
        participants=benchmarks.Participants(
            key="run", name="name", version="version", configuration="setup",
            kind={"a": "model", "b": "model", "c": "pipeline", "r": "baseline"},
            references=("r",),
        ),
    )

project = benchmarks.Catalog(
    tasks={"mask": {"Example": ["1"]}}, collectors={"lab": collect_runs},
)
page = {"url": url, "text": json.dumps({"rows": rows})}
snapshot = refresh.run(catalog=project, replay=[page, page])["snapshot"]
board = rankings.leaderboard(view="participant", evaluations=refresh.evaluations(snapshot))
assert [r["participant"]["label"] for r in board["ranked"]] == [
    "Masker 2", "Alpha (revision unspecified)", "Alpha@1",
]
assert board["unranked"][0]["reason"] == "reference"
```

The collector name and the cited run ID identify a report within the
test. Keep both stable across refreshes. Set `kind="tool"`, for example,
when all rows have the same type. The key doubles as the display name
when you omit `name`. Only the tested model with an exact, cited revision
can match a host. Choosing a host or deployment here can select Alpha@1.
The pipeline keeps its own score even though its setup mentions Alpha@1.

For a report with separate metadata and scores, set
`model=benchmarks.Model(url=metadata_url, report_id=directory, configuration="/dtype")`
and `source_snapshot=commit` on the table. Both files must share the named
parent directory. This handles the [PII Masking Benchmark layout](https://huggingface.co/datasets/piimb/pii-masking-benchmark-results/tree/afabf2d0b147757d6099cba1282cbd4d03d61af0/results).
A published `null` revision leaves the model unresolved. A missing field
or unreadable file fails the refresh. Supplying the revision later raises
`identity_changed` for review. The earlier citation remains in history.

#### Read Markdown and notebook tables

Register a trusted, versioned parser in your own catalog. It receives
the captured text and the requested `Table`. This small parser expects
one Markdown table followed by a blank line.

```python
from who_serves_what import benchmarks, rankings, refresh

url = "https://example.org/results.md"
text = "| Tool | Recall | Accuracy |\n| --- | --- | --- |\n| Masker | **90.00%** | 80.2% |\n\n"

def parse(text, table):
    header, divider, *lines = text.splitlines()
    rows = {}
    for number, line in enumerate(lines, 3):
        if not line:
            break
        tool, recall, accuracy = (v.strip(" *%") for v in line.strip("|").split("|"))
        rows[number] = {"Tool": tool, "Recall": recall, "Accuracy": accuracy}
    return benchmarks.TextTable(
        header=header, divider=divider, delimiter="|", end="", rows=rows,
        units={"Recall": "%", "Accuracy": "%"},
    )

def collect_text():
    benchmarks.read_text(url)
    yield benchmarks.Table(
        url=url, task="mask", benchmark="Example", version="1", test="replacement",
        credit="Published percentages", settings="English", parser="results",
        participants=benchmarks.Participants(key="Tool", kind="tool"),
        metrics={k: benchmarks.Metric("%", True) for k in ("Recall", "Accuracy")},
        means={"Mean": ("Recall", "Accuracy")},
    )

project = benchmarks.Catalog(
    tasks={"mask": {"Example": ["1"]}}, collectors={"lab": collect_text},
    parsers={"results": benchmarks.Parser("1", parse)},
)
result = refresh.run(catalog=project, replay=[{"url": url, "text": text}] * 2)
board = rankings.leaderboard(
    view="participant", metric="Mean", evaluations=refresh.evaluations(result["snapshot"]),
)
reading = board["ranked"][0]["evidence"][0]
assert reading["formula"] == "arithmetic_mean"
assert [cell["quote"] for cell in reading["inputs"]] == ["**90.00%**", "80.2%"]
```

For a notebook, point `TextTable.pointer` at the cell's source, for example
`"/cells/0/source"`. Count lines from one in the joined cell text. WSW
checks the claims against the captured text without running notebook code.
See the [offline examples](tests/test_benchmark_reports.py) for notebook
row delimiters, missing values, correction history, and parser replay.
Keep the registered parser version available for old captures. A new
version on a fresh read triggers a method review.

## Data handling

Whether a host may receive your raw data is a separate question. A host
that requires training on its platform receives the training examples.
Even with an imported adapter, the host receives the inputs you send for
inference. The collectors make no assessment of the host’s data handling
terms or your permission to send those inputs. [Check provider terms](#check-provider-terms)
with `use="data_handling"` to see the recorded limits and exceptions.

## Run the tests

After installation, run `python -m unittest discover -s tests`. The tests
use simulated responses and need neither a network connection nor a key.
The refresh tests replay a corrected value, a reordered table, a withdrawn
offer, a changed format, an unavailable source, a read that fails, and a
publication that differs from the expected copy.
Install NumPy with `python -m pip install numpy` to include the tests for
fractions built from fixed-width integers.

[GitHub Actions](.github/workflows/tests.yml) runs the full suite with
NumPy on pull requests and pushes to `Dev`. The Python 3.13 job first
runs the suite in a clean environment without NumPy to check that the
standard library is sufficient. Only the two fixed-width integer tests
skip in that environment. To run the full suite locally, install NumPy
and run `python -W error -m unittest discover -s tests -v`.

## License

The code in this repository is available under the [MIT License](LICENSE).
