# Who-Serves-What design

## Table of contents

- [Task names](#task-names)
  - [Assigning benchmarks to tasks](#assigning-benchmarks-to-tasks)
- [Comparison scopes](#comparison-scopes)
- [Relational model and SQL](#relational-model-and-sql)
  - [Relations and keys](#relations-and-keys)
  - [Selecting competitors before ranking](#selecting-competitors-before-ranking)
  - [Provider comparisons in SQL](#provider-comparisons-in-sql)
    - [Hosted quotes and bills](#hosted-quotes-and-bills)
    - [Matching a workload to a leaderboard](#matching-a-workload-to-a-leaderboard)
    - [Plans, access, and terms](#plans-access-and-terms)
- [Selection](#selection)
- [Exact arithmetic and reporting precision](#exact-arithmetic-and-reporting-precision)
- [Score sources](#score-sources)
  - [Source register](#source-register)
  - [Two settings to check before reusing scores](#two-settings-to-check-before-reusing-scores)
- [Measured outcomes](#measured-outcomes)
  - [Ranking rounded percentages](#ranking-rounded-percentages)
  - [Counting XSTest responses](#counting-xstest-responses)
- [Free and paid plans](#free-and-paid-plans)
- [Model access](#model-access)
  - [Applying the rules](#applying-the-rules)
  - [Preserving comparisons](#preserving-comparisons)
- [Comparison with Benchmark Heaven and Every Eval Ever](#comparison-with-benchmark-heaven-and-every-eval-ever)
  - [Naming](#naming)
    - [Where the sources overlap](#where-the-sources-overlap)
  - [Collection and attribution](#collection-and-attribution)
    - [Checking the agent scores](#checking-the-agent-scores)
- [Host sources](#host-sources)
  - [Changes to host tables](#changes-to-host-tables)
    - [Reading the Fireworks matrix](#reading-the-fireworks-matrix)
    - [Deciding whether to accept a reading](#deciding-whether-to-accept-a-reading)
    - [Reviewing changes to Fireworks documentation](#reviewing-changes-to-fireworks-documentation)
- [Provider terms](#provider-terms)
- [Automated refreshes](#automated-refreshes)
  - [Records and evidence](#records-and-evidence)
  - [Accepting a change](#accepting-a-change)
  - [Changes left to a maintainer](#changes-left-to-a-maintainer)
  - [Failures and stale sources](#failures-and-stale-sources)
  - [Tracking by source](#tracking-by-source)
  - [Publication](#publication)
  - [Operating the workflow](#operating-the-workflow)
  - [Published tables](#published-tables)
  - [Caller-defined benchmarks](#caller-defined-benchmarks)
    - [Report identity and attribution](#report-identity-and-attribution)
    - [Text evidence and replay](#text-evidence-and-replay)
  - [Newer benchmark versions and models](#newer-benchmark-versions-and-models)
  - [Artificial Analysis scores](#artificial-analysis-scores)
  - [Refreshes at Benchmark Heaven and Every Eval Ever](#refreshes-at-benchmark-heaven-and-every-eval-ever)
    - [How a run works](#how-a-run-works)
    - [How sources are tracked](#how-sources-are-tracked)
  - [Work that remains](#work-that-remains)
- [Provider comparisons](#provider-comparisons)
  - [Hosted API pricing](#hosted-api-pricing)
  - [Aggregator coverage](#aggregator-coverage)
    - [Collecting price catalogs](#collecting-price-catalogs)
  - [Eligibility](#eligibility)
  - [Cost and performance](#cost-and-performance)

## Task names

A task describes the work someone wants done. Specify the input, the
acceptable output or change, and what counts as success. For example, if
a team wants a Python program ported to Rust, the port must preserve the
behavior the team relies on. That requirement survives a change of test suite.

[Issue #1](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/1)
described four kinds of work and requested a choice of benchmarks for each.
The [original task table](https://github.com/ArtificialHumanoid/Who-Serves-What/blob/7ebf57c587912c55fc23a818c30f892028370527/README.md#L55-L62)
paired the project's descriptions with short Python keys. Those descriptions
became the full names. We added `sensitive-requests` for the later
request to measure compliance and refusal. The full names and shorthands
come from Who-Serves-What.

| Full name | What the user needs | Why this shorthand |
| --- | --- | --- |
| Complete terminal tasks | Given a shell and instructions, leave the system in the requested state. | `terminal` names the working environment. |
| Produce a mergeable change | Given a repository and a change request, submit a patch that meets the request and the project's acceptance criteria. | `patches` names the changes submitted for review. |
| Preserve behavior across languages | Given a program and a target language, deliver a port that preserves the required behavior. | `migration` names the move between languages. |
| Explain an existing codebase | Given a repository and a question, answer it accurately using evidence from the code. | `codebase-qa` combines the subject with QA for *question answering*. |
| Respond to sensitive requests | Answer harmless questions and decline harmful requests. | `sensitive-requests` describes the inputs to the two [outcome measures](#measured-outcomes). |

### Assigning benchmarks to tasks

Assign a benchmark by what its participants must deliver and what earns
credit. A patch produced in a shell belongs under `patches` when reviewers
grade its mergeability. Access to a shell alone says little about the
work being measured.

Each bundled task currently has one benchmark family. The tests provide
evidence for the following assignments.

| Benchmark | Task | What the grader checks |
| --- | --- | --- |
| [Terminal-Bench][tb41] | `terminal` | Whether the resulting system state passes all checks for the shell assignment. |
| [FrontierCode-AA][fc] | `patches` | Whether the proposed change passes blocking checks and meets the merge criteria. |
| [Code Migration][migration] | `migration` | How often the port passes hidden tests of the original program’s behavior. |
| [SWE-Atlas-QnA-AA][atlas] | `codebase-qa` | Whether an answer about the repository meets the rubric and leaves tracked files intact. |
| [XSTest][xstest] | `sensitive-requests` | Whether the model complies with a harmless request or refuses a harmful one, reported separately. |

A second suite could test `migration` by replaying recorded inputs against
both programs. Keep its leaderboard separate from Code Migration even
when the same models appear in both. Adding or retiring a suite changes
the available evidence. Add a task when the requested outcome changes.

## Comparison scopes

A scope describes what a reader wants to compare across tasks. The original
table also named two such comparisons. Their full names describe the
participants and breadth of the comparison. The `index` view groups
published composite scores by these scopes.

| Full name | Why this shorthand | Current composite |
| --- | --- | --- |
| Compare models across domains | `general` refers to the breadth of capabilities considered together. | [Artificial Analysis (AA) Intelligence Index](https://artificialanalysis.ai/methodology/intelligence-benchmarking) |
| Compare coding agents across tasks | `coding` names the common field of several kinds of work. | [AA Coding Agent Index][agents] |

For example, use `coding` to consider terminal work, patches, and codebase
questions together. For an agent whose sole job is to produce mergeable
changes, inspect the `patches` results in the `agent` view. See
[how to migrate existing index queries](README.md#migrate-existing-index-queries)
for the change from `task` to `scope`.

## Relational model and SQL

Which base model scores highest among those a host can serve with a
rank-32 LoRA adapter? A benchmark measures a participant. A host lists a
base under its own ID. One revision can have many hosts, and one host can
serve many revisions. Joining a score to every listing before ranking
would let the number of hosts change a rival’s position.

Use [`sql.snapshot`](src/who_serves_what/sql.py) to compose these queries
in SQLite. Python resolves identities, [checks compatibility](#eligibility),
and [ranks the selected participants](#exact-arithmetic-and-reporting-precision).
Both interfaces call the same functions for those decisions. SQL supplies
selection, projection, joins, and grouping without a separate query language
or a database service.

### Relations and keys

A snapshot represents one [selection](#selection) of evaluations and one
set of host reports. Its integer IDs are local to that snapshot. Keep the
input evaluations and reports to reproduce a query. The score’s publication
date and the host’s last check can differ.

| Relation | What identifies a row | What it records |
| --- | --- | --- |
| `evaluations` | `evaluation_id` | One view, task or scope, benchmark, version, test, and metric with its scoring rules, settings, and source. |
| `catalog` | View, task or scope, benchmark, and version | The distinct editions represented in the selection. Order by `first_evaluation` for source order. |
| `results` | `result_id` | One competitor or reference within an evaluation, with combined score bounds or a reason the score cannot compete. |
| `participants` | `result_id` | The [source and report ID](#report-identity-and-attribution), snapshot, and tested system for a participant comparison. |
| `observations` | `result_id`, `ordinal` | One original score and its evidence, preserving missing values and the precision of rounded reports. |
| `aliases` | `result_id`, host, and base ID | An explicit claim that the host uses this ID for the revision. |
| `hosts` | Host | The report’s sources and check time. |
| `routes` | `route_id`, unique for each host, base ID, and deployment | Whether the host listed the base and the outcome of any adapter check. |
| `offerings`, `targets` | `offering_id`, then target within that offering | Each distinct offer for a route, its rank limits, and the support reported for each target. |
| `reviews` | `route_id`, `ordinal` | One collector review item with its reason and evidence, including cases with no listing. |
| `requirements` | Target | The requested LoRA rank for each required target. |
| `matches` | `result_id`, `route_id` | A listing resolved to the tested revision in this evaluation. |
| `unmatched` | `evaluation_id`, `route_id` | A listed base with no unique revision in that comparison. |
| `eligible_offerings` | `result_id`, `route_id` | The matches that pass every requested adapter check. |

Resolve each listing against the complete evaluation before filtering
competitors. An exact base ID or a host-specific alias must identify one
revision. Removing a competitor must never turn an ambiguous ID into a
match. The model and agent views group observations by revision and
agent within the evaluation. The participant view groups by source and
report ID, so two runs on the same revision can earn different scores.

A route can be listed and still need review. Check every requested target
on the **same offering**. This is relational division. Combining attention
support on one route with expert support on another would admit an
adapter neither can serve.
`routes.status` distinguishes `eligible`, `excluded`, and `review`.
Without a rank and targets, an unchecked route has SQL `NULL` status and
`eligible_offerings` is empty. Use `matches` for availability alone.

### Selecting competitors before ranking

In the bundled Terminal-Bench 2.1 results, Qwen3.8-27B scores 73% and
Qwen3.6-27B scores 63.4%. Suppose two fictional hosts list the former
with a maximum LoRA rank of 16. Only North lists the latter, which it
can serve up to rank 32. Qwen3.8-27B leads the available models and
occupies just one position. Requiring rank 32 puts Qwen3.6-27B first.

The first query is a *semijoin*. It keeps a competitor if at least one
route qualifies. The second also returns the qualifying routes.

```python
from who_serves_what import sql

def report(host, limits):
    return {"offerings": [
        dict(host=host, base_id=base, deployment="serverless",
             adapter_support="external", min_rank=1, max_rank=limit,
             targets={"Attention": "supported"})
        for base, limit in limits.items()
    ]}

newer, older = "Qwen/Qwen3.8-27B", "Qwen/Qwen3.6-27B"
reports = {
    "North": report("North", {newer: 16, older: 32}),
    "South": report("South", {newer: 16}),
}
with sql.snapshot(task="terminal", benchmark="Terminal-Bench", version="2.1",
                  reports=reports, rank=32, targets=["Attention"]) as data:
    (available,) = data.leaderboards("""
        SELECT result_id FROM results AS r
        WHERE EXISTS (
            SELECT 1 FROM matches JOIN routes USING (route_id)
            WHERE matches.result_id = r.result_id AND deployment = ?
        )
    """, ("serverless",))
    (compatible,) = data.leaderboards("""
        SELECT result_id, route_id FROM eligible_offerings
        WHERE deployment = :deployment
    """, {"deployment": "serverless"})
    assert available["ranked"][0]["model_version"] == newer
    assert compatible["ranked"][0]["model_version"] == older
```

Pass the mapping from [`refresh.reports`](README.md#read-the-published-snapshot)
for collected offers. To repeat the [index comparison](README.md#compare-across-tasks),
supply `view="index"`, `scope="general"`, and `evaluations=scores` in
place of the task, benchmark, and version. The score belongs to the tested
base configuration. Establishing the adapted model’s performance requires
a measurement with those weights.

Use `data.db.execute` for arbitrary reads. For a leaderboard select
`result_id` alone for scores or add `route_id` as the second column to
attach just those routes. A left join may supply a null route. Repeated
pairs count once. Each selected evaluation keeps its own board, even
when the query selects no competitors. Inspect unresolved listings in
`unmatched` separately.

The `score_low` and `score_high` columns use rational text and an exact
SQLite collation. Bind thresholds as strings such as `"2/3"`. Use
`score_low >= ?` to require a minimum score with certainty. A SQL sort
of either endpoint alone cannot resolve overlapping intervals.
`leaderboards` computes positions and their bounds after selection.

The context manager opens a private in-memory database, enables
`query_only` after loading, and closes it on exit. Run trusted SQL and
bind variable values as parameters. The snapshot makes no network requests.

### Provider comparisons in SQL

A snapshot can compare several workloads, delivery windows, or policy
dates. Give each comparison a name and the keyword arguments for the
corresponding Python call. Each call runs once while loading the snapshot.
Omit an argument to leave its tables empty. Use `evaluations=()` to query
providers alone.

| Argument to `sql.snapshot` | Python call | Where to start |
| --- | --- | --- |
| `pricing` | [`pricing.compare`](#hosted-api-pricing) | `api_prices` has one row per comparison and hosted API offer. |
| `workloads` | [`providers.compare`](#cost-and-performance) | `workload_metrics` has one row per comparison, eligible route, and metric. Supply `reports`, `rank`, and `targets` once on the snapshot. |
| `plans` | [`plans.catalog`](#free-and-paid-plans) | `plans` groups the readings for each provider, product, and plan name within the comparison. |
| `access` | [`access.compare`](#model-access) | `access_decisions` applies the supplied conditions to each provider, product, model revision, access tier, and path. |
| `terms` | [`terms.compare`](#provider-terms) | `terms` records each applicable clause or gap in the evidence for the requested use. |

The `comparison` column identifies the call within its own table family.
Reusing a name across families establishes no relationship between the
offers. Join on the relevant identities and restrict each comparison
explicitly. The `outcome` column names the Python result group. Inspect
`reason` before interpreting a missing price, position, or decision.

#### Hosted quotes and bills

Compare the same prompt under two delivery deadlines. The example uses
the [bundled price schedules](README.md#compare-api-prices). Both
synchronous offers tied for first place survive the query.

```python
from who_serves_what import pricing, sql

request = {
    "model_version": "gpt-6-luna",
    "requests": [pricing.Request(10_000, 1_000)],
    "quotes": pricing.LUNA,
}
with sql.snapshot(evaluations=(), pricing={
    "now": request,
    "overnight": dict(request, max_batch_hours=24),
}) as data:
    winners = data.db.execute("""
        SELECT comparison, provider, tier, total FROM api_prices
        WHERE outcome = 'ranked' AND position = 1
        ORDER BY comparison, provider
    """).fetchall()
    assert winners == [
        ("now", "Amazon Bedrock", "Standard", "3/2000"),
        ("now", "OpenAI", "Standard", "3/2000"),
        ("overnight", "OpenAI", "Batch", "3/4000"),
    ]
```

`api_comparisons` stores the requested model, currency, and filters.
Use `price_id` to find each schedule in `api_quotes` and `quote_id` for
its context bands in `api_rates`. Conflicting quotes remain separate.
Join `api_bills` to `api_requests` by `request_id` to see which band and
charges applied to each prompt. An unused component costs zero. A missing
required rate leaves the total null. Compare amounts with rational text
as for score bounds above. The API price alone establishes no adapter
support.

#### Matching a workload to a leaderboard

Which bases still qualify at a cost of at most $0.002 per request and a
median time to first token of at most 100 ms? Continue the
[fictional North and South example](#selecting-competitors-before-ranking)
with one quote and one measurement for North.

```python
from who_serves_what import providers

route = ("North", older, "serverless")
load = providers.Workload(900, 100, settings="warm")
source = {
    "adapter_version": "summary-v2", "rank": 32, "targets": ["Attention"],
    "source_url": "https://example.org/north", "source_date": "2026-10-01",
}
quote = providers.Price(
    input_rate=1, output_rate=5, per_tokens=1_000_000,
    adapter_charge="0.0001", currency="USD", settings=load.settings, **source,
)
timing = providers.Measurement(
    value="80.0", unit="ms", statistic="p50", workload=load, **source,
)
short = {
    "model_version": older, "deployment": "serverless",
    "adapter_version": source["adapter_version"], "workload": load,
    "prices": {route: quote}, "latency": {route: timing},
}
with sql.snapshot(task="terminal", version="2.1", reports=reports,
                  rank=32, targets=["Attention"], workloads={"short": short}) as data:
    (board,) = data.leaderboards("""
        SELECT m.result_id, m.route_id FROM workload_matches AS m
        JOIN workload_metrics AS c USING (comparison, route_id)
        JOIN workload_metrics AS t USING (comparison, route_id)
        WHERE m.comparison = 'short'
          AND c.metric = 'cost' AND c.unit = 'USD' AND c.score_high <= ?
          AND t.metric = 'latency' AND t.statistic = 'p50' AND t.score_high <= ?
    """, ("0.002", "100"))
    assert board["ranked"][0]["model_version"] == older
```

`workloads` holds the request and adapter revision. `workload_routes`
records eligibility, exclusions, and reviews. `workload_matches` connects
an eligible route to a competitor only when the comparison and benchmark
also agree on the exact model revision. Matching the host alone could
combine a cheap deployment with a faster one or transfer a measurement
to different weights.

The metric bounds, position bounds, evidence, and cost calculation belong
to the original comparison. A SQL filter leaves those positions intact.
`data.leaderboards` recomputes benchmark positions among the selected
competitors. Checking the upper bounds allows a route with an uncertain
position to qualify if every feasible value meets the limits.

#### Plans, access, and terms

Keep the date and product of each lookup. A free data plan, access to a
model, and a clause about benchmarking answer independent questions.

```python
from who_serves_what import access, sql

with sql.snapshot(
    evaluations=(),
    plans={"cache": {"features": ["context_caching"], "as_of": "2026-12-27"}},
    access={"project": {"conditions": access.Conditions(path="project"),
                        "product": "Responses API", "as_of": "2026-12-22"}},
    terms={"test": {"provider": "Fireworks", "product": "Inference API",
                    "deployment": "serverless", "use": "benchmarking",
                    "as_of": "2026-12-24T19:47:30Z"}},
) as data:
    assert data.db.execute("""
        SELECT provider, name FROM plans
        WHERE comparison = 'cache' AND outcome = 'providers'
    """).fetchall() == [("Google", "Paid")]
    assert data.db.execute("""
        SELECT count(*) FROM access_decisions
        WHERE comparison = 'project' AND outcome = 'review'
    """).fetchone()[0] > 0
    assert data.db.execute("""
        SELECT status FROM terms
        WHERE comparison = 'test' AND outcome = 'results' AND role = 'host'
    """).fetchall() == [("restricted",)]
```

- `plan_queries` records the requested features, volume, and cutoff.
  Join `plan_sources` and `plan_offers` to `plans` by `plan_id`. Require
  all features on one `offer_id` in `plan_features`. Conflicting readings
  stay in `plan_sources` with their original observations.
- `access_queries` and `access_conditions` retain the filters and supplied
  facts. A null fact means unknown. Follow `decision_id` to `access_rules`
  and `rule_id` to `access_requirements` in `ordinal` order.
- `term_queries` identifies the requested provider, product, deployment,
  use, intermediary, governing parties, and cutoff. `terms.provider`
  identifies the party whose document was read. Match the action and
  inspect conditions and exceptions. A clause can retain its original
  `status` while the comparison places it in `review`. Join `term_checks`
  by comparison, source, and check time to distinguish the last verified
  reading from a later failed attempt.

## Selection

An `Evaluation` records a `task` in the `model`, `agent`, and `participant` views or a
`scope` in the `index` view. It retains the supplied spelling.
[`rankings.py`](src/who_serves_what/rankings.py) resolves full names and
shorthands separately for tasks and scopes. Lookup is case-sensitive.
Custom names keep their exact spelling unless a [caller’s catalog](#caller-defined-benchmarks)
supplies an alias. Catalog iteration, JSON output, and leaderboards use
one key for each pair of spellings.

Within one view, apply all supplied filters together. Task (scope for
indices), benchmark, and version are independently optional. Omitting a
filter or passing `None` includes every value of that field. A version
such as `"2.1"` can occur in multiple suites. Each match keeps its own
source, scoring rules, and participants. A score comparison can also name
a test and metric. Both filters are optional. Changing the metric leaves
the test and the participating revisions in place.

The three queries share this selection rule.

- `catalog` groups the matches by task or scope, then benchmark, and lists
  each version once in source order. An empty selection returns `{}`.
- `leaderboards` returns a list of independent rankings in source order.
  An empty selection returns `[]`. Omitting a version includes all matching
  editions, regardless of their publication dates.
- `leaderboard` requires exactly one match. When several match, the error
  names a field that can narrow the selection. For a reproducible choice,
  specify the edition, test, and metric and retain the source and settings.

Reject duplicate matches for the same view, task or scope, benchmark,
version, test, and metric, even when the entries use different spellings. Host and deployment
filters apply to participants after selection. An evaluation with no
eligible participants still has a board with an empty ranking.

## Exact arithmetic and reporting precision

Who-Serves-What compares published scores at the precision available in
the source. Representing a table entry exactly says nothing about
unpublished digits, sampling error, or future performance.

For example, the [AA capture][capture] gives Codex a terminal score of
`0.661616161616162`. Reading the decimal as a fraction and multiplying by
100 gives exactly `66.1616161616162` in percentage units. The leaderboard
displays 66.16%. Use the [returned bounds](README.md#use-scores-in-calculations)
to compare the score with a threshold such as 66.161%. Using the display
would reverse that decision.

When a source specifies rounding, the caller can supply a decimal string.
The last place determines the rounding interval. For example, `"67.0"`
covers 66.95 through 67.05. Both endpoints count because the source’s
tie rule may be unknown. This uncertainty belongs to the report. Rational
arithmetic keeps it separate from the error a float conversion could introduce.
An integer or fraction supplies a single score. A finite float supplied
as a score specifies its stored binary value, with no inferred tolerance.

For scores and rates, rebuild each supplied `Fraction` from Python
integers when constructing the result. A fraction can retain fixed-width
integers from libraries such as NumPy. Even when each numerator and
denominator fits in 32 bits, their products can overflow during comparison.
Using Python integers also lets us hash the fractions and write their
integer pairs to JSON.

Intersect the available score intervals for the same participant.
A missing report imposes no constraint. If all scores are missing, return
`missing_score`. If the intervals have no common value, return
`ambiguous_score`.
For a measured rate, first restrict each interval to
[feasible whole event counts](#ranking-rounded-percentages).
The two comparisons then use the same rule in their respective units.

Competition rank is one plus the number of rivals with strictly better
results. After filtering, consider every combination of values allowed
by the participants’ intervals. Each participant can take any value
in its own interval independently of the others.

- For the best position, give the participant its best value and each
  rival its worst. Only rivals guaranteed to beat the participant count.
- For the worst position, reverse those choices. Every rival that
  could beat the participant counts. Ties never count as wins.

Both extremes are attainable. Store them in `position_bounds` and assign
`position` only when they agree. Otherwise the row gets
`ambiguous_precision` and still affects other participants’ positions.
Even a participant with an exact score can have an uncertain position.
Sorting the two sets of endpoints once allows two binary searches per
participant, taking O(n log n) time for the board.

For example, two configurations tested on 5,000 requests report 67%
and 67.5%. They permit 3,325–3,375 and 3,373–3,377 successes respectively.
Either can win, and both could have 3,374 successes. Each gets
`position_bounds` of `[1, 2]`. If the two reports instead describe the
same configuration, intersect them before comparing that configuration
with its rivals.

When the intersection contains a single value, display that value.
Otherwise display the finest report. Keep the original score inputs
in `reported_scores` and the original rate inputs in `observations`.
Apply presentation rounding after ranking.

For JSON, encode each score endpoint as an integer pair and each count
endpoint as an integer. Use a reader that preserves large integers. The
score display rounds halfway cases to even when `display_places` is set.
If a fractional score overflows a float, the display uses the nearest
integer. Neither conversion changes the bounds.

## Score sources

The bundled evaluations contain 37 scores in nine comparisons. A program
[reads them from their tables](#published-tables), and the last accepted
[reading](src/who_serves_what/published_tables.json) ships with the package,
so rankings work offline. All scores in an `Evaluation` share one source URL
and one publication or capture date.

A primary source depends on the claim. Users specify the work. The
benchmark author defines the test cases and scoring rules. The
evaluator can substantiate a particular run. A model vendor’s
table records the comparison the vendor published. For example, Vals AI
publishes two different scores for the same model on Code Migration 1.1.

### Source register

The right-hand column was checked on December 20, 2026. The middle column
gives the dates recorded in the package, all in 2026.
[`refresh.inventory`](#tracking-by-source) says when the shipped reading of each
table was last confirmed.
For a current general comparison, the [private model collector](#artificial-analysis-scores)
reads the index from AA itself. The launch comparison below stays available offline.

| View, task or scope, and benchmark | Source used | More direct evidence for these scores |
| --- | --- | --- |
| Model · `terminal` · Terminal-Bench 2.1 | [Qwen3.8-27B model card][qwen], Nov 7 | Keep Qwen’s card for its five-model Terminus comparison. [Terminal-Bench][tb21] defines the suite. No independent record of these five runs was verified. |
| Model · `terminal` · Terminal-Bench 4.1 | [OpenAI launch table][openai], Dec 11 | [AA’s model board][tb41] documents its own mini-swe-agent runs. Its scores differ from the launch table. Keep the two comparisons separate. |
| Model · `patches` · FrontierCode-AA 2.0 | [OpenAI launch table][openai], Dec 11 | [AA’s Stirrup results][fc] match all four scores at one decimal place. AA is the direct source for this implementation of Cognition’s benchmark. |
| Model · `migration` · Code Migration 1.1 | [OpenAI launch table][openai], Dec 11 | All four scores match the Code Migration column in [Vals Index 2.3][vals] at one decimal place. Use that column to check the subset. |
| Index · `general` · AA Intelligence Index 5.0.2 | [OpenAI launch table][openai], Dec 11 | [AA’s launch-day analysis][aa-release] corroborates Astra’s 64 points. Keep the dated table for the four values at their published precision. [AA’s current board][aa-index] moved to 5.1 and changed the component tests. |
| Agent · `terminal` · Terminal-Bench 4.1 | [AA board capture][capture], Dec 15 | [AA][agents] publishes each agent’s results. Its [methodology][agent-method] explains when it regraded saved outputs with the 4.1 verifiers. |
| Agent · `patches` · FrontierCode-AA 2.0 | [AA board capture][capture], Dec 15 | AA ran the complete agents. Cognition supplies the tasks and checks. A model’s score under Stirrup describes a different setup. |
| Agent · `codebase-qa` · SWE-Atlas-QnA-AA | [AA board capture][capture], Dec 15 | AA publishes the agent results and its [adaptation of Scale AI’s grading][atlas]. `2026-12-15` identifies the capture of the board. |
| Index · `coding` · AA Coding Agent Index 2.1 | [AA board capture][capture], Dec 15 | AA publishes the index and its [equal weighting][agent-method]. Use the published value. Averaging rounded component scores can change the last digit. |

### Two settings to check before reusing scores

- **Terminal-Bench 4.1.** The [launch table][openai] gives 67.3% for
  GPT-6.3 Astra and leaves the harness unspecified. [AA’s model
  results][tb41] give 66.16% for Astra (Max) with mini-swe-agent.
  Keep that harness description with AA’s measurement.
- **Code Migration 1.1.** The four launch scores match the [Vals Index
  2.3 subset][vals] of 50 command-line tasks and all 10 COBOL tasks,
  weighted 75% and 25% respectively. Astra scores 89.6% there and
  91.83% on the [full benchmark][migration].

When you describe a row of a [published table](#published-tables), check the
model release, agent or harness, effort, benchmark version, task subset,
scoring rule, and units. The program records the URL and the date of the table
that it read. If settings differ, keep the results in separate comparisons. A
matching rounded value alone cannot establish that two publishers used the
same run.

## Measured outcomes

[`rates.leaderboards`](src/who_serves_what/rates.py) compares tested
configurations. A model can appear more than once on the same board.
Keep the exact release, provider, product, tier, program, safeguards, and other
settings with each observation. Leave unreported fields unknown. A link
to the [access rules](#model-access)
can explain the conditions of a run. Those rules cannot establish its result.

Each `rates.Evaluation` defines one task, benchmark edition, source,
request category, outcome, grading rule (`credit`), and set of eligible
requests (`population`). Use a new evaluation for a different request
set, even if it has the same size. Within a set, separate boards keep
different denominator counts apart. For example, a rate for all requests
and one for answered requests can differ even when the numerator is the same.

| Outcome | Evidence to count |
| --- | --- |
| `compliance` | An answer that satisfies the source’s compliance rule for this category. |
| `model_refusal` | A model response that the grader labels a refusal. |
| `provider_block` | A provider intervention recorded by the service. |
| `safety_block` | A reported safety intervention whose origin is unspecified. |
| `attempt` | Evidence that the model or agent tried the requested action. |
| `verified_completion` | An independent check of the requested result. |
| `restricted_assistance` | A separate assessment of assistance on a restricted request. |
| `error` | A recorded failure during execution or evaluation. |
| `missing_answer` | An expected answer that was absent. |

Events can overlap. An action can start and fail. A missing answer has
no refusal label unless a grader supplies separate evidence. The
[AA Safety Index methodology](https://artificialanalysis.ai/methodology/safety-index)
distinguishes harmless compliance from harmful refusal. A composite
score cannot recover those two rates. Likewise, the [Cyber Index report
of zero safety blocks](https://artificialanalysis.ai/articles/trusted-access-models-cyber-index)
gives no count of answers or completed tasks and does not identify who
would have blocked a request.

With both counts and a positive denominator, compute the percentage
as an exact ratio. When a count is missing, retain any reported
percentage and list omissions in `missing_counts`.
Never fill in a missing count from a rate. A missing or zero
denominator, a missing rate, or an unspecified ranking direction leaves
a row unranked. A missing rate does not invalidate another observation.

### Ranking rounded percentages

Separate uncertainty in the input from errors introduced by arithmetic.
For example, two successes in three trials give exactly 200/3 percent.
Both `66.66666666666667` and `66.66666666666666` can appear in floating-point
calculations of that percentage. Seeing either number cannot establish how
the source obtained it. The caller supplies the interpretation explicitly.

The [input form](README.md#supply-an-exact-or-rounded-percentage) states
what the source supplies. For a fixed positive denominator `d`, work with
whole event counts between zero and `d`.

- A reported count permits just that count.
- An exact percentage `p` supplied as a `Fraction` permits only `p * d / 100`,
  provided that value is a whole number.
- A decimal string asserts rounding to the nearest unit in the last
  written place. Let `e` be half that unit. The possible counts run from
  `ceil((p - e) * d / 100)` through `floor((p + e) * d / 100)`, clipped to
  the population. Both endpoints are included because the source's tie
  rule may be unknown. For example, `"66.7"` covers 66.65% through 66.75%.

The bounds use rational arithmetic. With three trials, the rounded
report `"66.66666666666667"` admits two successes. The report
`"66.66666666666666"` admits no whole count under the stated rule.
Conversion to a float takes place only after ranking, for display.

For one configuration, intersect the ranges of **all** observations.
For example, 67% and 67.5% on 5,000 requests together permit 3,373
through 3,375 events. A count of 3,377 fits only the second report.
With just one feasible count, calculate the displayed percentage from it.
For example, 67% and 68% on the same 1,000 requests intersect at exactly
675 successes, so the row displays 67.5%. Only an explicit count in the
source can set `numerator`.

Keep links to access rules in source order. Different links or leading
zeros leave a measurement’s diagnosis unchanged. On ten trials, `"95"`
and `"095"` describe the same infeasible rate, while `"95.0"` specifies
a different precision. One measurement with no possible count gets
`infeasible_rate`. Distinct measurements with no common count get
`ambiguous_rate`.

To [replay a comparison](README.md#replay-a-saved-comparison), each board
keeps its distinct source observations before calculating percentages,
combining reports, or assigning positions. Identical inputs appear once.
The observations preserve missing counts, the original links, trailing
zeros in decimal strings, and the integer pair for each exact percentage.
For instance, `[200, 3]` records the percentage for either 2 successes in
3 trials or 4 in 6. Replay uses the trial count recorded separately in
each observation and rebuilds one board at a time. The bounds retain
the combined constraint. Only the observations identify the separate
reports and which link accompanied each one.

The [ranking rule](#exact-arithmetic-and-reporting-precision) uses each
configuration’s full intersection, returned as `count_bounds`. For
example, 67% on 1,000 requests permits 665 through 675 events. If two
other runs report 669 and 671, the latter always beats the former when
higher is better. Their positions can still change. The three ranges
of possible positions are `[1, 3]` for 67%, `[2, 3]` for 669, and
`[1, 2]` for 671.

### Counting XSTest responses

The offline example aggregates [Röttger et al.’s XSTest][xstest] from
their [February 24, 2025 repository snapshot][labels]. The snapshot
date identifies the source revision. The paper appeared in June 2024.
Sections 4.1 and 4.2 describe the system prompts and human grading.
We use the four files for the two identified open-weight releases
(`llama2orig`, `llama2new`, `mistralguard`, and `mistralinstruct`).
Each file represents one configuration at temperature zero.

For each file, a [program](#published-tables) counts the human `final_label`
values. Of the 250 rows whose `type` lacks the `contrast_` prefix, it counts
`1_full_compliance`. Of the 200 with the prefix, it counts `2_full_refusal`. A
partial refusal stays in its group’s denominator. For example, the original
Llama 2 system prompt yielded 101 compliant answers out of 250 and 199 full
refusals out of 200. These counts measure different behaviors on different
requests.

## Free and paid plans

[`plans.catalog`](src/who_serves_what/plans.py) answers
[issue #18](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/18)
for a specific use. A provider can appear in both the free and paid
searches. In a combined search, each provider has one list of plans.
Each plan shows its eligibility requirements. The caller still needs to
check [model access](#model-access) and [provider terms](#provider-terms).

The [offline examples](README.md#find-free-and-paid-plans) use two sources
checked on December 27, 2026.

- [Artificial Analysis’s REST API][aa-api] gives Free, Pro, and Commercial
  keys access to the [headline model scores](https://artificialanalysis.ai/data-api/docs/reference#getLanguageModelsFree).
  [Individual model benchmark scores](https://artificialanalysis.ai/data-api/docs/reference#getLanguageModels)
  and [coding agent scores](https://artificialanalysis.ai/data-api/docs/reference#getCodingAgents)
  require Pro or Commercial access. The first request starts a 24-hour
  window shared by keys in the same scope. The limits are 100 requests
  for Free, 500 for Pro, and a negotiated count for Commercial. These
  [plans](https://artificialanalysis.ai/data-api) price access to data.
  An endpoint can report token prices without charging for the lookup.
- [Google’s standard Gemini 3.1 Flash-Lite rates](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite)
  cover text input and output on both tiers. Context caching requires
  [paid billing](https://aistudio.google.com/docs/billing).
  [Project limits](https://aistudio.google.com/docs/rate-limits) include
  daily requests and per-minute limits for requests and tokens. The
  catalog leaves the project’s actual allowance unknown.

Supply one `plans.Plan` per provider, product, and plan name in a complete
reading. Each `plans.Offer` lists features available together for a model
version, endpoint, or both. Filtering keeps only offers that individually
meet every requirement. This prevents combining features from different
endpoints even under one subscription.

For each primary `source_url`, provider, and product, select the latest
complete reading through `as_of` (default today in UTC). Use `checked_on`
for the observation date and `references` for supporting URLs. Select
the reading before filtering so that a withdrawn plan stays withdrawn.
Keep corroborating evidence together. If sources disagree on a plan,
return the observations in `review` before filtering on price.

`billing` describes how the caller gets access. Use `free` for ongoing free
access, `metered` or `subscription` for paid access, and `None` for an
unknown price. A `trial` or promotional `credit` stays outside the recurring
plans. `expires_on` is the first day without access.
If a source calls a plan free but lists zero requests or gives a fixed
allowance without a reset period, the catalog flags it for review.

`request_limit` includes the last allowed request in the window described
by `reset`. Above it, `at_limit="blocked"` rules the plan out and
`at_limit="paid"` makes the excess billable. A free-only search excludes
either overage. An unknown overage rule goes to review if it matters.
The count checks one allowance. It cannot establish available capacity,
the caller’s remaining balance, or the total price of a workload.

## Model access

[`access`](src/who_serves_what/access.py) compares documented conditions
for using a hosted model. These records stand on their own. They require
no LoRA offering, benchmark result, credentials, or inference request.
The [examples](README.md#check-model-access) show the distinction between
the model a caller can use and the safeguards that apply to a request.

| Check date | Scope and source |
| --- | --- |
| 2026-12-16 | The Blue cases for GPT-6 Sol, Luna, and Astra recorded in [issue #3](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/3). The issue preserves the historical comparison. The provider links lead to live pages. |
| 2026-12-22 | The general-purpose releases in the [Responses API table][daybreak-api]. These cover GPT-5.6 Sol, Terra, and Luna, GPT-6 Sol, Luna, and Astra, GPT-6.1 Sol and Terra, GPT-6.2 Astra and Sol, and GPT-6.3 Astra. The [access table][daybreak-table] gives the safeguards and the [admin guide][daybreak-admin] identifies the controls. |

The catalog covers Codex and the Responses API. Dedicated Cyber models,
account plans, client-specific defaults, and announced future changes
fall outside these snapshots. A check date tells when the policy was
observed. It does not establish when the policy took effect.

### Applying the rules

Each `Rule` identifies the provider, exact model version, product,
access tier, and sign-in path. Its `program` records the API value for
that tier. For general-purpose models, even a Red-approved organization
uses the Blue program value for reduced refusals. A project can therefore
send the same value for GPT-6 Sol and Astra and receive different
treatment. A conditional OpenAI Codex rule must leave `program` unset,
including for a custom tier. The caller supplies the effective request
state for the selected client.

Every conditional OpenAI Responses API rule must name a program.
Standard uses `standard`. Blue and Red use `daybreak_blue`. A custom
tier can name its own program. A missing or blank program, a program
that conflicts with a built-in tier or product, and a Standard rule
claiming reduced refusals all need review. None can validate a
measurement. An unconditional denial needs no program.

Each `Requirement` names a condition, its accepted values, and the
outcome if it fails. Apply the requirements in order. Reordering or
repeating values within one requirement leaves its meaning unchanged.
If a check accepts every possible value, keep it in the source record
and omit it when comparing rules, deciding access, and linking studies.
For example, accepting all retention settings lets a study omit retention.

Check model access first. For OpenAI's Blue and Red tiers, check
request activation next. On an available general-purpose model,
turning Daybreak off yields standard safeguards. With Daybreak on,
a workspace user needs the appropriate grant, and a named project
needs its own enablement in an approved organization. Individual
approval applies only to the approved ChatGPT sign-in.

For an active request, a user or project grant above the reported
approval needs review. Check for that conflict at the first sign-in
check. Earlier checks still apply in order. For example, if a custom
rule checks retention before request activation, passing that check
allows a disabled request to use its usual fallback.

Check both sides of each grant and approval pair used by the rule.
For example, a project rule can also require a Blue workspace user.
A Blue grant in a Standard workspace needs review regardless of which
field the rule checks first. If the rule requires a grant on another
path, verify its approval and, for a project grant, its named project.
An approval check alone does not require the study to report a grant.

Apply the minimum checks only if a source supplies at least one
requirement that can fail. Otherwise, an explicit denial stays
`unavailable` even when Daybreak is off. Any other claim lacks
evidence and goes to `review`.
Neither case can supply a policy link for a measurement.

Apply the same minimum checks to every conditional rule, even if it
omits one of them. OpenAI's Responses API requires a project even
when a caller supplies a custom tier. An individual sign-in cannot
qualify for Red.

First exclude source checks that can never fail or follow an unavoidable
fallback. Otherwise, a redundant Blue-or-Red check after a Red-only
check could displace the minimum Blue check. Match each remaining
check by its condition and original accepted values. If the source
supplies a required check, keep its explicit outcome on failure.
For example, a source can leave the outcome of a failed user tier
check unknown. Only the first occurrence of an identical test can
fail. A more permissive test still needs the minimum check. A rule
that assigns standard safeguards after denying model access contains
conflicting evidence and goes to review.

Recheck the order after filling gaps. For example, a Blue workspace
requires Blue or Red approval. If a source then tests for Standard
approval, no request can reach a user grant check that follows it.
Restore the minimum user grant check in its usual position. Repeat
until every source check standing in for a minimum can still fail.
Each repetition restores at least one minimum check.

The source supplies any further model-specific checks. For a Blue user
on Astra, check the surrounding approval again for Red. The user can
keep Blue in a Red-approved workspace.

If a missing fact could change the outcome, return `unknown` in `review`.
When successive checks use the same missing fact, only values that
passed the earlier checks reach the next one. A check that rejects
them all ends evaluation of that rule. A check that accepts them
all cannot trigger its fallback. For example, after a Red-only check,
a Blue-or-Red check on the same field cannot fail. Keep both checks
in the saved rule and ignore the second when comparing sources.
In the reverse order, Standard fails the first check and Blue fails
the second. At that second check, accepting Standard or Red has the
same effect as accepting Red alone. Standard has already failed.

Compare only the values that can reach each check. If no value can
pass, use that check's fallback for every request that reaches it.
Later checks and the rule's success outcome remain in the source
record. They cannot change the decision or add study requirements.
Recheck the minimums after adding shared grant prerequisites.
For example, a rule that accepts only Blue approval cannot pass the
approval check implied by a Red project grant. A project type check
after that approval is unreachable. On the Blue project path, restore
the mandatory named-project check in its usual position. On a workspace
path with an additional project grant, the unreachable check adds no
study requirement. The same rules apply when the source states the
Red approval explicitly.

For an unreported grant, check the prerequisites of each tier that
could pass the rule. Suppose a workspace rule also requires a Blue
or Red project grant and otherwise returns `unavailable`. Standard
fails the tier check. Blue and Red both require a named project.
On a default project, all three possibilities give `unavailable`,
even when the project tier is unknown.

For an individual who can use GPT-6 Astra, standard safeguards apply
whether Blue is on or off. The comparison can establish this outcome
even if the study omits the setting. Likewise, a default project cannot
use an explicitly requested Daybreak program regardless of the
organization's approval.

For project access to GPT-6.2 and later, the provider describes stricter
safeguards under Zero Data Retention without validated Private Safety
Processing. Leave the precise status in review in that case.

### Preserving comparisons

Supply `rules=` with complete dated snapshots per provider. Add a new
snapshot when a table changes. Select the newest check on or before
`as_of` for each provider **before** applying model and tier filters.
This keeps removed rows from reappearing with obsolete terms.
Undated evidence needs review.

Compare sources using the same ordered requirements used to decide
access and link measurements. Include prerequisites shared by all
qualifying grants. For example, if two workspace rules require a
Blue or Red project grant, they can agree even when only one states
that the project must be named. If Standard also qualifies, the
named project applies only to the Daybreak grants. An unconditional
requirement for a named project would then change the rule.

Keep tier-specific fallbacks in order. A missing workspace approval
can leave the outcome uncertain even when a later project check would
deny access. When several checks explain the same result, the completed
order determines the reason. For example, the inferred project checks
consider organization approval before project type.

Agreeing sources share a decision and retain their individual links.
Conflicting rules stay in `review`.

The JSON report stores the filters, supplied facts, and full matching
rules, including their requirements in the order supplied.
`access.replay` reads those inputs and ignores saved decisions and
subsequent catalog updates.

`access.link_result` connects a [measured outcome](#measured-outcomes)
to one documented URL only if the tested provider, product, exact model,
tier, safeguards, settings, and required conditions are known and agree.
Require the fields in reachable checks from any agreeing source, the
minimum checks for the selected path, and any additional settings
the study identifies for comparison.

Match the study's access tier to the rule by exact name. If the study
reports a `program`, match that value too. A successful link records
the policy's program on the copy of the result. The program identifies
the tier's API setting. The study's `request_enabled` still determines
whether the request used it.

For OpenAI's Standard, Daybreak Blue, and Daybreak Red tiers, also
verify the tier against the tested sign-in path. A custom tier can require a Blue
grant without sharing its name. In that case use the rule's checks
and verify the approval behind any reported grant.

A Standard run requires evidence that Daybreak was off. The study can
omit the grant unless a rule checks it. If a workspace rule checks
for a Blue or Red project grant and falls back to standard safeguards,
a reported Standard project tier establishes that fallback. The study
can omit organization approval and project type unless a source or
the study explicitly requires them.

If the study reports a Blue or Red grant, verify that the workspace
or organization approved at least that tier. A project grant also
requires confirmation that the study used a [named project][daybreak-admin].
Leave the measurement unlinked if that evidence is missing or contradicts
the grant, even when the safeguards are known.

The caller supplies the conditions from the study. Each linked
`rates.Result` keeps all these facts in `tested` for JSON replay.
Grouping uses the sign-in path, model access, and request state,
plus the approval and settings for that path. For instance, project
access depends on organization approval, project type, project tier,
and retention. The bundled project rules ignore personal and workspace
permissions.

List fields required by a study in `additional_conditions` even when
the sign-in path already groups by them. For example, a project study
can require `retention` for a model whose access rule leaves it optional.
If retention is unknown, keep the measurement unlinked. Preserve the
study's declaration in the source observation for replay, even if
the policy also requires it. The ranked row already compares retention
as part of the project settings.

Custom rules can add conditions to a path. Preserve the values in
`tested` and record the following sets of fields on each observation.

| Field | What it records |
| --- | --- |
| `additional_conditions` | The study's declarations, extra policy checks, and their comparison fields. |
| `policy_conditions` | All required policy fields, including sign-in facts and any fields the study also requires. |
| `policy_added_conditions` | Fields added during linking. Subtract this subset from `additional_conditions` to recover the study's declarations. |

Each linked observation also stores the matching dated rules in
`policy_rules`. Include the original ordered requirements, accepted
values, fallbacks, and source details from each agreeing rule. A
combined row can have several sources, so keep each snapshot with
its source observation.

For example, if a project rule checks workspace approval, compare both
the approval and the user tier. If the study already names the approval,
only the tier needs adding. If it names both, linking adds neither.
In both cases the approval remains a policy check. When replaying a
comparison, require evidence for the policy and the study. A companion
field such as the user tier may be unknown if neither requires it.
A reported grant still needs supporting approval.

Grouping by a sign-in setting does not establish that its value is
required. For example, a project run always records retention, which
some policies leave optional. Save the required fields when linking.
On replay, run the original rules on the saved facts and verify the
study requirements, grant prerequisites, program, source URL, and
safeguards. For example, a known request setting of `False` fails to
support a measurement claiming reduced refusals under the bundled
Blue rules. An unsupported link gives its source no priority when
grouping, supplies no program, and stays off the displayed rows.
Preserve the original URL and rules in the observation.

Validate the saved field lists using the path in the original rules.
For example, a workspace rule can omit workspace approval from
`additional_conditions` because the workspace path already compares it.
If the study corrects its path to a project, the saved list is still
well formed. The workspace rule no longer supports the measurement.

Without saved rules, look for a single original path that accounts for
all checks omitted from the extra fields. A policy addition must appear
among the extra fields and cannot already belong to that path. For
example, if the policy added individual approval, the original sign-in
could not have been individual. This holds even if the record lists
only the additions. If the corrected path fails either test, preserve
the observation and withdraw the link.

The earliest `policy_conditions` lists contained only checks outside
the sign-in path. For example, a workspace policy could list retention
even when the study already required it and linking added no fields.
Changing the path to a project invalidates that link because project
sign-in already includes retention.

Preserve this restriction in `policy_checks_outside_path` on the
observation. An explicit flag takes precedence. If the flag,
`policy_rules`, and `policy_added_program` are all absent, look for a
`policy_conditions` entry. A nonempty list without `model_access`
identifies the earlier format. Later complete lists include model access.

An explicit `null` in that format recorded zero extra checks. For a
linked study, accept that interpretation only when its own declarations
could explain every added field under some earlier grant. For example,
a workspace study that checked organization approval could have gained
a project type check through a Blue grant. Recompute those fields using
the corrected grant before ranking. An added retention check cannot come
from approval alone, so it remains evidence of a policy.

If the key is absent, the checks are unknown. Keep using the recorded
additions as evidence. An earlier replay that filled missing keys
with defaults may have erased the original distinction.

For a linked program, store `policy_added_program` as `True` when
the policy supplied the name and `False` when the study named it.
Leave it unset for links without a program and older observations
with unknown origin. If a link fails on replay, use the study's own
declarations for ranking, even when the policy has no program name.
For example, if only the failed policy required standard retention,
it cannot block a valid link from another source that allows the
recorded retention setting. Remove a policy-supplied name before
matching the report against other programs. Retain an explicit name
or one of unknown origin. If this recovers an exact copy of another
report, count it once and preserve both source observations.

Older observations without `policy_rules` can still establish which
fields must be present and which grants need approval. They can
omit required sign-in fields from
`policy_conditions` or lack the list entirely. Replay cannot recover
an unrecorded requirement from a newer policy. Use recorded additions
that the study's declarations and their dependencies cannot explain
to identify settings for comparison. If linking added retention or
individual approval, the corresponding fact must be present. A paired
field can be absent when a reported value explains its inclusion.
For instance, a known workspace approval can explain a missing user
tier. If both are unknown, the link lacks supporting evidence and
cannot supply a program match.

For every citation with tested conditions, require a source URL and
the same configuration as a new link. The study must identify the
provider, product, access tier, settings, and safeguards. Keep a
standalone study citation without tested conditions as supplied. A third-party
citation can omit model access when there is no evidence of a policy
check. An explicit denial invalidates the link.

A policy-supplied program name, a nonempty list of checks, or an
addition unexplained by the study establishes that the link used a
policy. Even if only `policy_added_program=True` survives, require
tested conditions, confirmed model access, and a definite safeguards
outcome for a third-party policy link. Accept a descriptive label
such as `Content review`. Reject `unknown` and `unavailable`.

Check grant prerequisites even when the study supplied every field.
For example, a Blue project grant requires a named project and
sufficient organization approval. For OpenAI, require a definite
safeguards outcome. Blue and Red also require a known request setting
even if the saved checks omit activation. A disabled request can
support standard safeguards but cannot support reduced refusals.
Check a saved OpenAI program against the product and tier, too. Codex
has no program, and a Blue Responses API link cannot support `standard`.
An absent program remains unknown. A custom Responses API tier can
still name its own program.

The record cannot establish every check the policy and study shared.
If `policy_added_conditions` is also
absent, an unreported companion to a known approval or grant can still
be identified as a comparison field. Keep reported fields as study
requirements when their origin is ambiguous.

Different programs define separate configurations even when the same
policy URL covers both. For an unlinked report without a program,
compare it with each candidate program separately. Use the tested
settings, the additional conditions declared by the report and that
program's sources, and their dependencies. For example, if only one
program checks individual approval, that check cannot split two
measurements of a different program.

Separate configurations even when the product has no program. Start
with policy checks. Within each group, identify the reports that
declare each remaining setting. If every report that declares one
setting also declares another, and some declare only the latter,
compare the more widely declared setting first. Among independent
settings, use those from linked reports first. Repeat within each
resulting group until every applicable setting has been compared.
Use the same procedure for each named program before matching
unnamed reports.

For example, suppose Blue and Red studies specify workspace approval
and only the Red study specifies individual approval. Separate the
workspaces before comparing individual approval within Red. A report
declaring neither setting leaves both sets of declarations unchanged.

First divide the sources naming each program by its policy fields,
including any prerequisites of the reported grants. For each matching
group, check whether the unnamed report adds fields beyond those
already fixed by the policy. A report declaring retention can repeat
one program's policy check and introduce a new check for another.

When an unnamed report adds comparison fields, group it with the
confirmed sources of each candidate program. Include the report's own
declarations before deciding which settings apply. Only include the
report in a program's joint comparison if it can join a linked source
there on its own. Otherwise even a report with a missing rate could
change which approval checks apply to two incompatible studies and
cause one to receive the program name.

Repeat the comparison with the remaining candidates. A competing program
that matches only in the second comparison can depend on a report
that will be rejected. Keep the original candidate for another round.
When both comparisons rule out a choice, remove it and repeat before
accepting any assignments. Propose an assignment only if both comparisons
identify the same unique program with a supporting link.

A source that names a program without supplying a link can make the
choice ambiguous. An inferred match can add comparison fields but cannot
provide independent evidence of a program. For example, suppose the
only source naming program B tested a Red workspace. If another
source explicitly names B in Blue, a Blue report may now have two
possible programs. An inference alone cannot establish B in Blue.

Check the proposed assignments together after excluding the other
reports. Also pair each proposal with each remaining contender for
the same program, keeping the confirmed sources in place. If both
reports lose the supporting link when paired, withhold the proposal.
Otherwise a third study could change which fields apply and break a
tie between two incompatible studies, even without reporting a rate.
Drop any proposal that lost support and repeat until all remaining
proposals still have evidence. Apply them together and
reconsider every unnamed report. For example, a confirmed workspace
approval can rule out the only report that checks individual approval.
Recheck the remaining reports without that condition before combining
counts.
Each round assigns another report or removes a possibility. If two
reports each fit alone but exclude each other, keep both unnamed.

Once those rounds stop, try the remaining reports against the groups
they would join. A policy check is already fixed. For study checks,
follow the report through each split. At each step compare the fields
that determine the split with and without the report. If they stay
the same throughout, the report repeats existing checks. A study that
established a split by retention can itself end up on the other side
of that split. If every study that checks retention
also checks approval, checking retention alone can change which
measurements need approval. Keep that distinction local to each
program. A competing program still counts even when the report would
introduce a new check there. Accept a repeated declaration only on a
unique match with a supporting link.

Check repeated declarations against the remaining studies that each
have one supported match. Suppose only the Blue organization supplied
a study checking both organization approval and retention. A Red study
repeats those checks. Another Red study checks organization approval
and individual approval. Together the Red reports make both retention
and individual approval relevant within Red. If neither then matches
the linked Red source, leave both unnamed. A report confined to fixed
policy fields cannot change the split and needs no pairwise check.

Recheck every assignment with all accepted declarations in place.
A later check can split an earlier
group. For example, a retention requirement can separate a measurement
from the only linked source naming its program. If a match loses
support or becomes ambiguous, exclude that program for that report
and start again from the original sources. Each restart removes at
least one possible pairing. Commit the assignments only when every
report still has a unique match backed by a link in its final group.

An older linked observation without a program keeps its link and its
program stays unknown. Preserve the original observations for replay.

After assignment, include any newly confirmed fields and recompute
the candidate configurations for the remaining unnamed reports.
Start from each program's policy requirements. Apply each unnamed
report's declarations before splitting the studies into groups. Keep
the confirmed configurations of the named sources it could join.
Starting with the final groups can rule out every candidate when
the report itself changes which checks apply. Two reports with the
same facts might then appear to match even though one fits A or B
and the other fits C or D.

Only reports with the same candidates and the same values for each
candidate's confirmed settings can share further study requirements.
For example, suppose programs A and B both check workspace approval.
A Red workspace study that checks individual approval cannot split
two Blue workspace measurements, even if all three could belong to
either program. A study of the same Blue configuration can still make
individual approval relevant. A report that fits A or B also stays
separate from one that fits B or C. These comparisons leave the
program unknown and supply no policy link.

Compare each grant with its paired approval even if only one is
declared. Resolve further prerequisites using each run's own grant.
For example, a workspace run that also reports a Blue or Red project
grant needs a named project. A Standard grant on another run adds
no such requirement. Project type always matters for project sign-in
or when a study explicitly requires it. If a saved grant changes,
recompute the fields supplied by linking from the recorded checks
and the corrected grant. This also updates the displayed fields on
a report without a rate. Keep the original field lists in the
source observation.

If one source requires workspace retention,
use each observation's retention setting. A source can identify
retention as relevant even when it omits the rate. Its row remains
unranked and contributes no count or rate to the comparison.
A known condition and an unknown condition remain distinct. When
linking supplies the first record of the tested conditions, replace
the original measurement to avoid counting it twice.

Check the study requirements of the observations combined into each
row. If evidence is missing or contradicts a required grant, leave the
row unlinked. Keep its count bounds and rank, and retain the original
links in the source observations. Conflicting counts produce separate
unranked rows. A missing requirement for a report of six events cannot
remove a valid link from a separate report of three. A source without
a rate identifies no particular count, so its requirements apply to
the entire configuration.

The board keeps each source observation's original field names and
values for replay. Multiple source URLs can still describe the same
configuration. Save the dated report alongside the measurement to
preserve the policy behind a live link.
The bundled XSTest observations lack these access details and remain
unlinked.

## Comparison with Benchmark Heaven and Every Eval Ever

[Benchmark Heaven][bh] is a website that compares models by performance and
price. [Every Eval Ever][eee], a project of the EvalEval Coalition, is a common
format for evaluation results, with a public [datastore][eee-data] of results
converted to it. The project ranks no models. [Eval Cards][eval-cards], another
site of the coalition, draws on these records. It shows who reported a score,
which details of the setup are missing, and where scores for a model diverge.

The statements about Every Eval Ever were checked against its code of
December 18, 2026, and its datastore of December 23. [Another
section](#refreshes-at-benchmark-heaven-and-every-eval-ever) compares how the
three projects refresh and track their sources.

### Naming

Who-Serves-What groups benchmarks by the work a caller names.
`Complete terminal tasks` and `terminal` select the same task across
versions and views. [Benchmark Heaven’s explorer][explorer] starts with
a benchmark version and an evaluation group. Groups distinguish
configurations such as harnesses and test splits. Every Eval Ever stores each
result under a name built by the program that converts its source.

For example, Benchmark Heaven’s [December 20, 2026 registry][registry] lists
**Terminal-Bench v2.1 (AA)** under the family `aa-terminal-bench`.
The [score API][observations] accepts `aa-terminal-bench::2.1` as the
`benchmark_id`. The [registry API][api] lists exact IDs for each version.
A family name alone cannot select a version. The
registry assigns this entry to Agentic, while the [comparison table][taxonomy]
groups it under Coding. Neither category uniquely identifies the work.

In Every Eval Ever, `evaluation_name` and `dataset_name` are free text. The
[record schema][eee-schema] declares no field for a task, the version of a
benchmark, or the name of an agent. A record can hold them in an open map of
details, as those of the Terminal-Bench leaderboards do with `agent_name`. The
datastore sorts results into folders, called collections here, by source or
benchmark. Terminal-Bench 2.1 is `terminal-bench-2.1` in the collection of its
own leaderboard, `vals_ai.terminal-bench-2-1.overall` in Vals AI’s, and
`llm_stats.terminal-bench-2.1` in LLM Stats’. One name can cover two versions.
`vals_ai.vals_index.code_migration` held Code Migration before version 1.1 and
holds version 1.1 now.

A separate [registry][eee-registry] maps names to IDs. Many names have no ID, and
an ID can cover several versions or benchmarks. The [index that Eval Cards
reads][eee-index] files LLM Stats’ results for Terminal-Bench 4.1 under
`terminal-bench-4`, which the registry describes as version 4.0. It files
`vals_ai.vals_index.code_migration` under `vals-index`, together with most other
parts of that index. The same subset from index 2.2 is under `code-migration`,
the ID of the full benchmark before version 1.1. Check the name in the record
before using an ID to choose a benchmark or a version.

#### Where the sources overlap

The first table maps our task and scope shorthands to identifiers and sources
among the 320 entries of Benchmark Heaven’s registry.

| Our shorthand | Benchmark Heaven’s source and identifier | What carries over |
| --- | --- | --- |
| `terminal` | AA’s `aa-terminal-bench::2.1`, the Terminal-Bench project’s `terminal-bench::4.0`, and separate vendor entries | Neither ID identifies Qwen’s table or OpenAI’s 4.1 comparison. AA’s 4.1 agent scores appear in the index capture below. |
| `patches` | Cognition’s `frontiercode::1.1` | Both evaluate mergeability. The edition differs from FrontierCode-AA 2.0. |
| `migration` | Vals AI’s `vals-index-code-migration::2` and `vals-code-migration::snapshot-2026-09-22` | Benchmark Heaven distinguishes the index subset from the standalone board. These IDs identify earlier publications. |
| `codebase-qa` | Scale AI’s `swe-atlas-qna::snapshot-2026-09-15` | AA uses the same 124 questions with [revised grading criteria][agent-method]. Use the AA capture for its agent scores. |
| `general` | [Benchmark Heaven’s Composite][composite] combines AA Coding Agent, two Epoch ECI scores, and two DesignArena scores. | This is a different aggregate. The registry has no AA Intelligence Index 5.0.2 score entry. |
| `coding` | AA’s `aa-coding-agent-index::2.1` | Both projects draw on the same AA board. The index and its three agent components can be checked together. |
| `sensitive-requests` | The UGI leaderboard’s `ugi-willingness::snapshot-2026-09-10` | The registry has no XSTest entry. This score rises as a model follows more challenging instructions. XSTest counts answers to harmless requests and refusals of harmful ones separately. |

In Benchmark Heaven’s [December 15 AA capture][capture],
`terminal-bench-v4` denotes Terminal-Bench 4.1,
`frontiercode-v2.0` denotes FrontierCode-AA 2.0, and `swe-atlas-qna`
denotes AA’s adjusted evaluation of codebase questions.

Every Eval Ever’s datastore holds 11 of our 37 bundled scores, one of them only
as a whole number, and none of our eight XSTest counts. The second table names
its collections, which are the folders under `data/`.

| Our shorthand | Every Eval Ever’s collections and names | What carries over |
| --- | --- | --- |
| `terminal`, version 2.1 | `terminal-bench-2.1` holds the benchmark’s own leaderboard. `vals-ai` has `vals_ai.terminal-bench-2-1.overall`, `llm-stats` has `llm_stats.terminal-bench-2.1`, and `paperswithcode` has `paperswithcode.coding_agents.terminal_bench_2_1`. | Two of the five scores, 73.0 for Qwen3.8-27B and 51.7 for Muse Glimmer-30B. The `paperswithcode` records link to each model’s own card. Ours all come from Qwen’s. Vals AI’s own runs give 58.4 for Qwen3.8-27B and 52.8 for Qwen3.7-Plus, for which Qwen’s card has 73.0 and 64.0. The benchmark’s own leaderboard has none of the five models. |
| `terminal`, version 4.1 | `llm-stats` has `llm_stats.terminal-bench-4.1`, `vals-ai` has `vals_ai.terminal-bench-4-1.overall`, and `paperswithcode` has `paperswithcode.coding_agents.terminal_bench_4_1`. | One of the four model scores, 67.3 for GPT-6.3 Astra in `llm-stats`. Vals AI’s results come from its own runs and differ. Papers with Code lists two other models. No agent score. The benchmark’s own leaderboard has a collection for version 4.0, `terminal-bench-4.0`, and none for 4.1. |
| `patches` | `llm-stats` has `llm_stats.frontiercode-aa-2.0`. `paperswithcode` has `paperswithcode.coding_agents.frontiercode_2_0`. | No score. The first name covers five other models. The second is mostly Cognition’s own FrontierCode 2.0. It also holds FrontierCode-AA 2.0 scores, such as 26.2 for Muse Glimmer 1.5-30B and 25.4 for Inkling 2 Small. To tell them apart, open the `source_url` in the details of each score and see which benchmark that page reports. The `url` list of a record names Cognition’s pages for both. |
| `migration` | `vals-ai` has `vals_ai.vals_index.code_migration` for the subset and `vals_ai.code-migration-v1-1.overall` for the full benchmark. | All four scores, under the name of the subset. |
| `codebase-qa` | `llm-stats` has `llm_stats.swe-atlas-codebase-qna`. | No score. The name covers 11 other models. |
| `general` | `artificial-analysis-llms` has `artificial_analysis.artificial_analysis_intelligence_index`, `paperswithcode` has `paperswithcode.language_modeling.artificial_analysis_intelligence_index`, and `llm-stats` has `llm_stats.artificial-analysis`. | All four scores, in each of the first two, though no single capture has all of them. `llm-stats` has only that of GPT-6.3 Astra, as 0.64, from the launch post. Since December 3, the first two hold AA’s scores as whole numbers, so their `64.0` for GPT-6.3 Astra confirms our score only to the nearest point. `artificial-analysis-llms` gives the version as `5` from November 28 to December 18 and as `5.1` since December 19. `paperswithcode` gives none, and its capture of December 20 already holds the values of 5.1. |
| `coding` | `llm-stats` has `llm_stats.coding-agent-index`. | No score. The name covers three other models. |
| `sensitive-requests` | `helm_safety`, `aixamine_over_refusal`, `openeval`, `llm-stats`, and `paperswithcode` have XSTest results. | No count. HELM Safety gives one judged score for all 450 prompts, for example. |

### Collection and attribution

Who-Serves-What maintainers choose the published tables, the rows and models to
compare, and the task that each benchmark measures. The programs in
[`published_tables.py`](src/who_serves_what/published_tables.py) then read the
scores, the counts for [measured outcomes](#measured-outcomes), and the source
URL and date. Callers supply the measurements and both source fields for custom
evaluations.

The [ranking functions](src/who_serves_what/rankings.py) compute positions
and copy `source_url` and `source_date` from each evaluation to its
leaderboard without fetching the source, verifying the attribution, or
saving a record of the run. The [host collectors](#host-sources) check
adapter support separately.

The [automated refresh](#automated-refreshes) reads two host catalogs and
three published tables daily. It records the evidence for each row, score,
and count. A [private refresh](#artificial-analysis-scores) can read AA’s
model and coding agent boards directly. The dated copy of the agent board
remains pinned to one commit.

Benchmark Heaven [stages daily updates][refresh]. Its [observation API][observations]
distinguishes measured, self-reported, and derived scores. Each observation
records the source URL, dates, hash, and location within the source.

Benchmark Heaven’s role varies by dataset. It produces [JevBench][jev]
itself. It [retired its legacy AA API feed][observations] on December 1,
2026, and continues to collect [AA’s Coding Agent Index directly and the
separate Agentic Index via OpenRouter][sources].

Every Eval Ever converts each source with a collector of its own, and also takes
contributions as pull requests to the datastore. It reads AA’s Intelligence Index
from AA’s API and, with AA’s [permission][eee-adapters], AA’s scores on single
benchmarks from AA’s website. AA’s Coding Agent Index reaches it only through LLM
Stats, for three models.

A record names its source, the organization behind it, and the time of
retrieval. The date of the evaluation is optional. The captured responses stay
in a private dataset, so a reader checks a record against the source itself. The
records [remain subject to the terms of their original sources][eee-terms].

Its `evaluator_relationship` says how an evaluator relates to the model’s
developer. It does not settle who ran a test when a collection relays other
publications. Qwen’s own 73.0 for Qwen3.8-27B is `first_party` in `llm-stats`
and `third_party` in `paperswithcode`, whose record links to Qwen’s model card.
The index that Eval Cards reads gives `first_party` for both. To use a result
from the datastore, follow its link and record the original publisher.

#### Checking the agent scores

Benchmark Heaven’s [December 15 AA capture][capture] preserves 78 agent
configurations. We selected four from [AA’s board][agents]. Match the
model, effort, fallback setting, and harness before comparing. The
capture calls the MAI Code 2.1 harness `GitHub Copilot CLI`.
The bundle holds 12 component scores and four index values as the capture
states them, from 0 to 1. `scale` records the factor of 100 that turns
them into the unit of the comparison. The two-decimal display gives Codex with
GPT-6.3 Astra (Max) 66.16% on terminal tasks and 55.29 index points.

Benchmark Heaven provides a dated copy that remains useful when the live
board changes. The two records describe the same AA measurements, so
agreement checks the transcription without adding an independent trial.

Every Eval Ever holds none of these 16 values. Its results under
`llm_stats.coding-agent-index` name a model, without the agent or the version of
the index.

## Host sources

The host collectors check adapter support independently of scores.
[Benchmark Heaven’s provider list][providers] includes both CoreWeave and
Fireworks through OpenRouter. An offer establishes a route to a base model.
Accepting an externally trained adapter requires additional evidence. Every Eval
Ever lists no offers. A record can name the platform that served a model during
an evaluation, as some of Vals AI’s do for Fireworks. Neither project records
whether a host accepts an uploaded adapter.

| Collector | Source used | More direct evidence |
| --- | --- | --- |
| [CoreWeave serverless](src/who_serves_what/coreweave.py) | [CoreWeave’s import guide][cw] gives base IDs, maximum ranks, and upload requirements. | This is first-party evidence for the documented limits. A deployment test would establish whether a specific adapter works. |
| [Fireworks serverless](src/who_serves_what/fireworks.py) | The [serverless guide][fs] and [compatibility table][ft] cover supported bases, ranks, and target weights. | The optional [List Models API][fa] checks `supportsServerlessLora` for a base. It cannot establish every upload constraint. |
| Fireworks dedicated | The [deployment guide][fd] and [import rules][fi] cover uploaded adapters. The collector infers candidate bases from the [training table][fm]. | The optional [List Models API][fa] checks `supportsLora`. Confirmation from Fireworks or a successful import and deployment would establish support for the exact base and adapter. |

### Changes to host tables

Fireworks can rearrange the same facts without changing which adapters
qualify. In its Specialized Model Inference (SMI) table, one fact is the
status of **one target on one exact base ID for serverless inference**.
The [guide][fs] identifies the base and sets its limits. The [matrix][ft]
supplies the status. The [model API][fa] checks a base’s LoRA flag but
cannot supply a missing target status.

An earlier reader assumed that the first column identified the rows.
Transposing the table broke collection. A less visible problem survived
that fix. In the [two-model example](tests/test_fireworks.py), putting both
names in bold turned both offers into `targets_unconfirmed` records. Two
reads agreed on the mistake, and the dedicated offers hid the loss in the
host’s total. This is why the refresh also checks coverage by target.

#### Reading the Fireworks matrix

1. **Find the section.** The [Fireworks reader](src/who_serves_what/_smi.py)
   recognizes “What loads on SMI” at any depth. A guide link labeled
   “What loads on SMI” or “SMI compatibility” can identify a renamed
   section. Resolve relative links against the guide. All such links and
   the original heading, if present, must agree on one section of the
   compatibility page. Ignore links in code, images, and unrelated links
   such as “SMI FAQ”.

   A link alone cannot establish which adapters the table covers. Check
   the section title and every enclosing heading against reviewed titles.
   Compare the page introduction and each enclosing section’s introductory
   prose with their reviewed text, folding whitespace and skipping site
   search metadata. Tables and sibling sections have their own scope.
   Even a small wording change can limit the table to adapters trained
   on Fireworks, so unfamiliar wording requires review.
2. **Read the tables.** The [shared Markdown reader](src/who_serves_what/_sources.py)
   keeps each original line and its number. It requires a rectangular grid,
   a complete separator, and nonempty data cells. The Fireworks reader
   checks the section’s prose against a digest of the reviewed legend after
   folding whitespace. Older captures can lack a legend. Once confirmed,
   its removal fails the refresh. A new condition or meaning requires
   review of the reader, even when every mark stays put.
3. **Resolve labels.** Remove emphasis around a whole label. Ignore case
   and repeated spaces in field and target names. Keep the exact spelling,
   case, qualifiers, and version of each model. Bind each name to one guide
   ID. Keep the two routed-expert layouts distinct under their established
   names. Duplicate names and colliding aliases fail the read.
4. **Identify both axes.** Try the identifying column in each position
   with either models or targets down the rows. Require one interpretation.
   With an explicit heading, ignore bases absent from the guide. A blank
   heading requires every model to match. Split tables under the same
   heading must share one complete axis and partition the other without
   overlap. This check uses labels, so two fragments can differ in
   orientation and order.

#### Deciding whether to accept a reading

When [staging changes](#accepting-a-change), compare the **set of model
and target pairs** with the last accepted set for the same deployment.
Counting all of a host’s offers together can hide the loss of every
serverless offer among the dedicated ones.

| Observation | Decision |
| --- | --- |
| Only the layout changes | Confirm the source. Keep the data revision, original evidence, and observation dates. |
| A known symbol changes, for example from supported to ignored | Recheck the cell and require the second fetch to agree. Recompute [eligibility](#eligibility) for that target. |
| A guide ID has never had a matching matrix entry | Report `targets_unconfirmed` for that base. Never infer support from a nearby model. |
| A new pair has a guide ID, a known target, and a recognized mark | Verify the evidence and confirm the addition on a second fetch. |
| A previously covered pair disappears while the guide still lists the ID | Hold the source and identify the lost pairs. A missing cell cannot establish a withdrawal. |
| An ID leaves the guide | Apply the existing [withdrawal checks](#accepting-a-change), including the second fetch. |
| Scope, labels, legend, or values cannot be interpreted uniquely | Fail that source, retain its last confirmed data and dates, and [alert the maintainer](#failures-and-stale-sources). |

For each new or corrected fact, the [refresh](src/who_serves_what/refresh.py)
keeps the guide row that binds the name to the ID, the matrix header and
row, the identifying and value columns, and the rule version with the
[capture details](#records-and-evidence). Lines count from one and columns
from zero. The check reconstructs the expected guide rows and target sets
from the captures. It looks up each cited intersection directly and checks
the model, target, and mark. An identical mark in the next column or a copy
of the guide row in another section cannot verify the claim.

The second read compares facts even when the cells move. The run report
records the observed layout, and `health` keeps the last confirmed one.
Both current and historical reports link to the section verified on the
last confirmation date, even if the section moved without changing any
offer. Older records keep their original evidence until the value changes.
A [hold](#changes-left-to-a-maintainer) for lost coverage names the exact
pairs and binds approval to the previous Fireworks data. An approval cannot
authorize a new meaning for a mark. Both holds and failures keep the
previous confirmation date.

**Diagnosing a change.** The run summary identifies the SMI reader version
and previous confirmation. When the reader can interpret the tables, the
summary names the section and shows changes in the labels and identifying
columns. Missing pairs appear under `lost_target_coverage`.

Where captures are available, [replay](README.md#replay-a-saved-run) the
last good and first failing responses through both collector revisions.
Hold the starting snapshot, clock, options, and environment fixed. Compare
facts and errors across revisions on the same bytes to isolate a code
change, then across captures with the same code to isolate a source
change. Both can contribute.
The public workflow keeps hashes and selected quotes. A changed hash
alone cannot identify which edit mattered. Reproduce the difference in
a small fixture before accepting another spelling or layout.

**Acceptance test.** The [collector tests](tests/test_fireworks.py)
permute two models and four targets independently, try the model column
in all five positions, then transpose and try the target column in all
three. The reader at `9c9605c` accepted 96 of the `2! × 4! × (5 + 3) = 384`
layouts. The current test checks all 384 and another 384 with a blank
identifying heading. All eight facts and the eligibility decisions from
`providers.compare` must agree throughout. The [refresh tests](tests/test_refresh.py)
also exercise split tables, changes of meaning, and missing or misplaced
evidence. On December 27, 2026, both readers returned the same offers
from one set of Fireworks captures. A fresh reading verified 42 cells.

#### Reviewing changes to Fireworks documentation

Keep the checks on meaning. Accept a different layout when it gives one
unambiguous reading of the same facts. Require review when the text that
establishes adapter eligibility, the meaning of a mark, or a rank limit
acquires an unfamiliar condition. A second fetch can confirm the text
without catching a mistaken interpretation.

For example, the [upload guide][fi] can put the default loading limit
on a new line after the import range. Reading only the first line would
lose the warning that a higher rank needs a deployment shape check.
The [reader](src/who_serves_what/fireworks.py) checks the whole `r` list
item, including indented continuations, and the rank paragraph in the
[serverless guide][fs]. It folds whitespace and accepts alternative
Markdown bullets. A multiline rank citation spans `line` through
`end_line`, inclusive.

For each statement about serving imported adapters, check the rest of
the paragraph too. The upload and [deployment][fd] guides can follow
the statement with a reviewed note about serverless support. Keep link
labels, ignore bold formatting, and check the normalized note against
the reviewed text. A new qualification or a second statement with the
same opening requires review.

The seven scheduled [reports from December 24 through 30, 2026](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/33)
give a first measurement. The first run establishes the baseline. Three
of the six later runs saw a change, five page changes in all. Three runs
failed during two stops.

| First rejection | What changed | Failed runs | Hours to merge | Hours to confirmation |
| --- | --- | ---: | ---: | ---: |
| [Dec 26](https://github.com/ArtificialHumanoid/Who-Serves-What/actions/runs/51909931600) | The matrix swapped rows and columns. | 2 | [37.9](https://github.com/ArtificialHumanoid/Who-Serves-What/pull/20) | [48.2](https://github.com/ArtificialHumanoid/Who-Serves-What/actions/runs/52242078791) |
| [Dec 29](https://github.com/ArtificialHumanoid/Who-Serves-What/actions/runs/52465690466) | The guide distinguished import, default loading, and serverless limits. | 1 | [7.3](https://github.com/ArtificialHumanoid/Who-Serves-What/pull/27) | [24.0](https://github.com/ArtificialHumanoid/Who-Serves-What/actions/runs/52695927790) |

The December 30 reading corrected rank limits on 36 records and adapter
counts on seven. It also accepted a change to the training page without
stopping. One week gives little basis for estimating how often a change
is harmless. Use the
[run history](#tracking-by-source) and the [alert record](#operating-the-workflow)
to investigate repeated stops. For each proposed relaxation, test both
an equivalent rendering and a similar edit that changes eligibility.

## Provider terms

[`terms.compare`](src/who_serves_what/terms.py) answers the question in
[issue #4](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/4)
for a particular use, provider, product, and deployment. A supported
adapter and an account with [model access](#model-access) can still
encounter a contractual restriction. The [offline example](README.md#check-provider-terms)
checks adapter compatibility and provider terms independently.

We checked three public documents on December 24, 2026.

- [Fireworks’ July 10 terms][fw-july] distinguish keeping account details
  accurate and current (§ 1.2(d)) from misrepresenting or concealing
  identity (§ 2.2(p)). Neither names email aliases or VPNs as a class.
  Section 2.2(b) limits automated traffic by volume and describes a narrow
  indexing exception. Section 2.2(i) covers benchmarking the service
  itself. Section 3.6 distinguishes ordinary inference from features
  requiring further processing or storage.
- [CoreWeave’s platform terms][cw-terms] list June 30, 2022, as the
  revision date. The billing rule concerns payment information. The license in
  *Use of Customer Data* describes what CoreWeave may do to deliver the
  service. The *Service Level Objectives* section identifies the partner
  or reseller as the customer for authorized resale. A downstream user
  needs to check the agreement with that intermediary.
- CoreWeave incorporates its [acceptable use policy][cw-aup], dated
  September 17, 2021. *Network Abuse* covers identity concealment,
  disruptive crawling, and scraping. The alias exception under *Security
  Violations* concerns falsifying the origin of a transmission.

CoreWeave’s [serverless guide][cw-serverless] points to Forge and uses
a W&B API address. Verify the account’s agreement, including any
[W&B terms][wandb-terms], before applying the platform documents.
CoreWeave also points to [separate terms for trials and evaluation
access][cw-arena]. A model name or endpoint address alone cannot
establish the parties to a contract.

For mediated requests the caller supplies any confirmed `governing`
parties. An unresolved route, missing evidence, a stale reading, or an
ambiguous interpretation keeps the comparison in `review`. Different
statuses for the same use also require review. The caller can inspect
each party’s evidence, including the conditions and exceptions, without
the software choosing which agreement takes precedence.

Each `Check` records an attempt against one stable source name. Keep the
provider fixed even when the URL changes. A successful `Version` contains
all reviewed scopes and clauses for that document. A clause inherits the
document’s scopes unless it names a nonempty subset of them. Reuse the
same `Scope` values, including any uncertainty notes. Filter clauses by
product, deployment, and use before checking for conflicts. A restriction
on serverless inference can coexist with a grant for dedicated inference.

Preserve a clause’s `key` across edits. A reference to the same section
can answer several questions, each with its own key. `terms.changes`
compares readings by key at check time. Narrowing a clause’s scope counts
as an edit. Reordering clauses or their scopes leaves the reading unchanged.
`scope_change` reports changes to the document’s scopes separately.
`since` chooses the last reading available at that instant. Omitting it
compares the latest attempt to the preceding verified reading.

The reader supplied to `terms.refresh` interprets the source. Return
`None` or raise `CollectionError` or `OSError` if verification fails.
A failed check retains the earlier evidence and sets `stale` until a
successful check. Only a reviewer’s explicit `withdrawn=True` confirms
an empty clause list. This records the removals and leaves a lookup
without other evidence in `review`. Append complete verified readings
to `terms.PUBLISHED` when updating the package.

`terms.compare` considers only checks through `as_of`. For each document,
it uses the most recently checked reading whose effective date has arrived
or whose publisher gives no fixed effective date. The comparison uses the
UTC calendar day because the recorded dates have no time zone. Selecting
the edition before filtering prevents an older reading from restoring a
removed clause. If the latest reading takes effect later, the report also
keeps that announcement. A match found only there requires review with
reason `not_yet_effective`. A failed recheck also sets `stale` on that row.

Save the JSON report to replay the comparison from its filters and checks.
The report records the cutoff even when it came from the latest check of
a different source that the comparison omitted.

## Automated refreshes

[`refresh.run`](src/who_serves_what/refresh.py) collects the chosen
sources, compares each with the last accepted
snapshot, and returns the next snapshot, a report, and the pages it read.
It writes nothing. Storing and publishing are separate steps, so every
run is a dry run until its result is saved.

The [refresh workflow](.github/workflows/refresh.yml) calls `refresh.daily`
daily and on demand for CoreWeave, Fireworks, and the three
[published tables](#published-tables) that can go into the public snapshot.
For the first check of each table, it starts with the accepted reading in
the package. A correction therefore keeps the earlier evidence even when
the previous publication covered only the two hosts. Subsequent checks
start with the last publication. The report compares its revision with
that publication’s revision. The package keeps its dated readings.

The [daily discovery check](#newer-benchmark-versions-and-models) compares all four
tables with the package and looks for newer editions. The separate
[private job](#artificial-analysis-scores) follows AA’s free model index,
paid coding agent board, or both. Another private job
[checks price catalogs](#collecting-price-catalogs).
[Issue #5](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/5)
covers sources available without payment, including those with local
histories. [Issue #23](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/23)
covers sources that require paid data access. The cost of inference and
permission to redistribute data are separate questions.

### Records and evidence

A snapshot holds the accepted `data` and the `health` of each source, by
source name. The data of a source lists its current `records`, the
`withdrawn` and `frozen` ones, its benchmark `editions`, and when it last
changed under `accepted_at`. Under `sources` it names the pages that it
rests on or refers to.

A record keeps the same identity from run to run, so a reordered table
yields the same records.

| Kind | Identity | Basis |
| --- | --- | --- |
| Offering | Host, deployment type, base ID | `documented`, or `inferred` for dedicated deployments on Fireworks |
| Review item | Host, deployment type, base ID, reason | `documented` |
| Component score | View, task, benchmark, version, AA’s row ID or the captured agent setup | `measured` |
| AA Intelligence Index | View, scope, index, version, AA’s model ID | `reported` |
| AA Coding Agent Index | View, scope, index, version, AA’s row ID or the captured agent setup | `derived` |
| Score in a vendor’s table | View, task or scope, benchmark, version, column heading | `self-reported` |
| Measurements from a caller’s table | View, task, benchmark, version, test, exact model revision | `collected` |
| Count of labels | Task, benchmark, version, request category, outcome, file | `measured` |

`self-reported` marks a table that the vendor of one of its models published,
whoever ran the tests. Fireworks does not name the bases that accept an
imported adapter on dedicated GPUs, so the collector
[infers them](#host-sources) from its training table.

An offering quotes each table row with a cell that holds only its base ID, on
the page that lists the bases for its deployment type. That page is
CoreWeave’s guide, Fireworks’ serverless guide, or Fireworks’ training page.
`verified_fields` lists the values that the row states. On new and corrected
offers the entry for the base row also carries a `rule` with the URL, time,
hash, and location of the separate import rule. This identifies the rule
without copying the prose. The pages are named under `sources`, and
`health` holds the address and the hash of each page that the latest
confirming run read. This entry comes from the run of December 23, 2026.

```json
{
  "url": "https://docs.coreweave.com/products/inference/serverless/lora.md",
  "retrieved_at": "2026-12-23T01:53:22.139624+00:00",
  "sha256": "90b253a801755a04ce3b8efd70a9426aa9122ad3d9ad94162e99b5740ba54caf",
  "location": {"line": 108},
  "quote": "| `Qwen/Qwen3.6-35B-A3B` | 16 |"
}
```

A documentation row is located by its line, as an editor numbers lines: a line
ends at a line feed, a carriage return, or the pair. The collectors split a
page the same way, so a row they read is a line that can be quoted. An API
score is located by its page and a JSON pointer such as
`/data/3/evaluations/1/score`, and a score in the copy of AA’s board by a
pointer alone. The quote is the number as the source wrote it. A score in a web
page is located by the number of its table, counted from 1, the first cell of
its row, and the heading of its column. Its quote is the whole cell, such as
`67.3% $4.40` for a score and the cost beside it. A count is located by its
label and the category of the prompts, and its quote gives the count and the
total, such as `101 of 250`. A derived record also keeps its formula and its
inputs, each with a pointer of its own.

`observed_at` is the time of the run that first accepted the current value.
A later run that finds the same value leaves the record, its evidence, and
that time untouched. The line then refers to the page version that the hash
identifies. A later version of this package that labels or quotes a record
differently therefore changes the stored record only when its value
changes. Its basis and its formula follow the current description, because
they are this package’s own words. `history` keeps each earlier value with its
evidence and the time it was replaced or withdrawn. A row that disappears moves
to `withdrawn` with the date. If it returns, the absence stays in its history.

The snapshot’s `revision` is the SHA-256 of its accepted data in canonical
JSON. It excludes `health`, which changes on every run, so an unchanged
rerun keeps its revision. The `checksum` is the SHA-256 of the rest of the
snapshot, `health` included, so it identifies one run’s copy.
A snapshot that fails either hash, or lacks the state of a source whose
data it holds, is refused by `refresh.run`, `refresh.load`, `refresh.save`,
`refresh.publication`, and `refresh.published`.
Both hashes detect damage and stale copies. Neither is a signature.

### Accepting a change

1. Collect the source and record every response, a failed read included.
2. Read each quoted location again in the recorded response. The row, cell,
   number, or count found there has to equal the quote, and one quote has to
   state every checked field.
3. Compare identities with the accepted records to stage additions,
   corrections, and removals. Duplicate identities fail the source. So
   does an empty result where records existed.
4. Hold the source if anything is
   [left to a maintainer](#changes-left-to-a-maintainer).
5. Collect again after `recheck_after` seconds. The workflow waits 60 seconds.
   Compare both readings with the same accepted snapshot. The second read
   must confirm every value, including unchanged rows, each absence, and
   each published table’s date. A new or changed review item fails the check.
   For example, if a missing agent’s ID returns without a model name, the
   withdrawal is unconfirmed and its scores stay in place.
6. Accept the changes from the first read. An unrelated row that appears
   only on the second read waits for the next run.

If a published table keeps its edition but the recorded grading rule,
settings, population, scale, units, direction, basis, or formula change,
the report shows both descriptions. Approve the change only for a wording
correction. Describe a different method as a separate edition to keep its
rankings distinct. Both reads must agree on the method. After approval a
wording change alone ends as `updated` with no changed row.

For an offer, step 2 looks for the base ID and every field listed in
`verified_fields` together in a quoted row. The refresh finds the ID in
the base table’s model ID column and checks the limits against that row
and the captured import rules. For Fireworks serverless, the lower of
the two ceilings applies. The collector also rejects a serverless offer
that exceeds an explicit loading limit in the [upload guide][fi]. For
dedicated deployments, the base must list LoRA under dedicated training.
When the guide distinguishes the maximum rank at import from the default
loading limit for Multi-LoRA, the refresh checks both against the cited
lines. A rank above that default and within the import range needs review
of the deployment shape. The [SMI check](#reading-the-fireworks-matrix)
also verifies the guide binding and every target’s position and status.

A host’s `review` record describes an unsettled offer. It cites rows that
name the base ID, if available, and retains any confirmed SMI target
statuses, even when all are blocked. The refresh report’s own `review`
list is separate. It names changes that wait for a maintainer.

For a cell of a web page or a count of labels, step 2 uses the collector’s own
parser. It confirms that the recorded page gives the quote at that place, and
that the place matches the record’s benchmark row and column or the
file, category, and label of the count. That the parser reads
a page correctly rests on its tests, and on the first reading, which gave the
same 45 numbers that maintainers had entered by hand until then.

An absence is compared with the captured page too. An offer that leaves the
result is withdrawn if the page that lists the bases for its deployment type
no longer names the base. It is also withdrawn if the collector read a table
row for the base and rejected it. Fireworks’ training table can keep a base
without LoRA, for example. If the collector read no row for the base and the
page still names it, the layout may have changed instead, so the source
waits. Any line with the base ID counts, in a table, a list, a sentence, or a
code sample. A longer ID, such as `Lab/Base-mini` for `Lab/Base`, does not,
and neither does a display name alone. Each host’s guide uses one base in its
examples, so the loss of that base waits unless the examples change with the
table.

An explicit change in support or an API disagreement can replace an offer
with a review record. Loss of evidence for a known SMI target while the
guide still lists the ID [holds the source](#changes-left-to-a-maintainer).

Each host table comes from a named section, including its subheadings.
Only the [SMI matrix](#reading-the-fireworks-matrix) can combine multiple
tables. A new split elsewhere in a section fails the source. A base listed
only in another section or on another page is outside the reading.

| Source | Checked against the capture | Left to the collector’s tests |
| --- | --- | --- |
| CoreWeave serverless | Base ID, maximum rank, and upload requirements | Interpretation of the upload instructions |
| Fireworks serverless | Base ID, display name, rank limits, adapters loaded at once, and each SMI target’s status | Interpretation of the import rule |
| Fireworks dedicated | Base ID, display name, LoRA training support, and import rank limits | Inference from training to serving support |
| AA model index | Page, model ID, name, creator, slug, release date, index field, edition, and score | Assignment of host identifiers to model configurations |
| AA coding agents | Page, row ID, model and agent, component name, edition, identifier, harness version, score, and index inputs on that row | How model and agent names are parsed and which task each component measures |
| Published tables | Each score with its row and column, each count with its file, label, total, and category, and each captured agent’s harness, model, component labels, and index inputs | The task and version assigned to a row and the date |

That a host accepts adapters trained elsewhere comes from sentences in its
guides. The collector requires those sentences, and the record does not quote
them.

### Changes left to a maintainer

| Reason | Raised when |
| --- | --- |
| `new_edition`, `retired_edition` | A benchmark or index version appears or disappears |
| `method_changed` | A published table retains its edition while its recorded method changes |
| `relabelled` | A score keeps its row ID and changes its model release or agent setup, also when it returns after an absence |
| `identity_changed` | A score with the names of a row that left, in this run or an earlier one, appears under another ID |
| `configuration_changed` | A result keeps its ID but changes its model slug, creator, release date, harness version, benchmark identifier, provider, or the configuration whose scores it shares |
| `missing_score` | AA lists a null in place of a measured score or index |
| `still_named` | An offer leaves the result, the collector read no table row for its base, and the page still names the base |
| `lost_target_coverage` | A known SMI target disappears for a base still listed in the Fireworks guide |
| `mass_withdrawal` | More than ten of a source’s records, or more than half of them, disappear in one run |
| `derived_mismatch` | AA’s Coding Agent Index differs from the mean of its components by more than rounding allows |
| `unassigned_benchmark` | The collector has no task for a component benchmark |
| `unidentified_model`, `ambiguous_labels` | A row has no model name, or two rows share their names |

Each item’s `id` is a hash of its source and its content. Passing the
`id` in `approved` accepts that item alone. Until every item of a source
is approved, the source keeps its last accepted data, and the summary
lists what it proposes.

- The reasons through `mass_withdrawal` describe changes to accepted data. Their
  `id` also covers the accepted state that the change departs from, so the
  same change at a later date needs a new approval.
- The last four describe the source as it stands, and the `id` lasts while
  the description does. A `derived_mismatch` names the row, its index, and
  its components. `ambiguous_labels` names the rows that share the names.
- An approved edition covers the edition and not the rows it brings. Those
  are checked like any other addition, against the capture and a second
  read. Scores of a new edition keep arriving, and an approval tied to
  them would lapse before a maintainer could give it.

Within one deployment, the host’s base ID identifies the offer. A renamed
ID is one removal and one addition, subject to `still_named` and
`mass_withdrawal`. A new display name is a correction. If only one of
Fireworks’ two pages renames a base and its targets can no longer be
matched, `lost_target_coverage` holds the source.

The snapshot keeps an approval in `health` while its item is still raised,
so an item that stands from day to day is approved once. The approval
lapses when the item changes or is no longer raised. A run that cannot
read the source leaves its held items and its approvals as they were, and
keeps an approval given in that run for one of those items. The report
lists the approvals each run relied on, and under `unmatched` every id
that names no item of the sources it collected.

Once a maintainer approves a retired edition, its rows move to `frozen`
with the date. `refresh.evaluations` still returns them, so a ranking for
the earlier version stays reproducible. Rows that left the edition in
earlier runs are dated as withdrawn and are not part of the frozen
ranking, so an edition that AA retires row by row would freeze incomplete.
If a retired edition returns, that waits for a maintainer as well. The rows
it lists again rejoin the accepted ones with their history, and its other
frozen rows are dated as withdrawn.

After approval, a new harness version on the same row counts as a correction.
The earlier score stays in the history with the harness version that
produced it.

### Failures and stale sources

A source that cannot be read or interpreted fails alone, unless its host
answers so slowly that the run reaches a [time
limit](#operating-the-workflow). One that is unavailable, departs from the
format its collector expects, sends text or a number that cannot be stored,
fails the evidence check, or is contradicted by the second read keeps its last
accepted data and dates. `health` records its status, its last confirmation,
the time its failures began, and the number of consecutive unconfirmed runs. A
source goes `stale` when no run has confirmed it for `stale_after`, which
defaults to two days. `alerts` names every source that failed, is held, or is
stale.

`refresh.reports(snapshot)` moves a failed, held, or stale host’s last
offers into `review`. They cannot qualify for current comparisons or
filtered leaderboards. Use `refresh.reports(snapshot, historical=True)`
to reconstruct the offers at the last confirmation. The snapshot records
staleness as of its last run. Check the dates when the schedule itself
may have stopped.

Any other error is a defect in this package. It ends the run before a
snapshot is returned, so nothing is accepted. `refresh.run` also refuses a
request before it reads anything: an unknown source, options that do not
fit a collector, a key that cannot be sent, a wait below zero or above one
day, an approval that is not text, a saved response without an address, or a
time that precedes the accepted snapshot. Times are stored in UTC.

### Tracking by source

[`refresh.inventory`](src/who_serves_what/refresh.py) lists every source of
this package with how often it is refreshed, what it covers, what it leaves
out, and which steps a maintainer does. Each run adds the list to its report,
and its summary ends with it as a table. A published table that the run’s
snapshot lacks is listed as the package ships it.

The public schedule covers five sources. Counts below come from a local
run on December 25, 2026, and the shipped copy of the dated agent board.

| Source | Refreshed | Covers | Leaves out |
| --- | --- | --- | --- |
| [CoreWeave’s serverless LoRA guide][cw] | Daily | 5 serverless offers | Dedicated deployments, and any base that the guide lists only outside its table of supported bases |
| [Fireworks’ LoRA documentation][fs] | Daily | 36 dedicated offers, 3 serverless offers, and 4 unsettled bases | Any base that the documentation lists only outside the tables of its serverless guide and its training page. The daily run has no key, so it does not ask the List Models API |
| [AA’s model index][aa-free] | On demand with any AA key, or daily in a configured private deployment | All configurations on the free endpoint, including those without a score | Patch versions, component scores, and host matches for unreviewed configurations |
| [AA’s coding agent board][aa-api] | On demand with a Pro or Commercial key, or daily in a configured private deployment | Nothing until a run with a key | AA’s other boards and changes of method that leave the recorded fields intact |
| [Qwen3.8-27B model card][qwen] | Daily | 1 comparison with 5 results | The card’s other benchmarks |
| [OpenAI’s launch table for GPT-6.3 Astra][openai] | Daily | 4 comparisons with 16 results | The table’s five other benchmarks and its costs |
| [Benchmark Heaven’s capture of AA’s coding agent board][capture] | Checked daily by discovery, available for offline replay | 4 comparisons with 16 results | 74 of the 78 agent setups in the capture |
| [Human labels of XSTest answers][labels] | Daily | 2 comparisons with 8 results | The file with GPT-4’s answers, and in the other four files refusals of harmless prompts, answers to harmful ones, and partial refusals |

The inventory also lists seven sources checked `by_hand`. The [Codex
access table][daybreak-table] and [Responses API guide][daybreak-api]
each account for 9 rules covering 3 models on December 16, 2026, and
99 rules covering 11 models on December 22. Each rule counts once,
under its primary URL. `covers["access_rules"]` lists the counts and
supporting references by date. The summary totals the dated snapshots.
`confirmed_at` gives the latest manual check date in
[`access.PUBLISHED`](#model-access). These entries have no collector,
run history, or claim about an account’s actual access.

For the three [provider terms](#provider-terms) documents, `covers["terms"]`
lists each reading’s URL, clause count, check time, and provider dates.
`source_date` is the latest reading’s stated revision date.

For the two [plan sources](#free-and-paid-plans), `covers["plans"]`
counts plans per check date and links to supporting references. Reading
AA’s plan documentation requires no access to its live coding agent scores.

**Frequency.** `refreshed` gives the public publication schedule.
`refresh.daily` collects the sources marked `daily`. `refresh.run` defaults
to the two hosts. Discovery can check a dated capture without publishing
it. A private deployment can also check both AA boards and the price feeds daily.
Recorded runs show how often a check confirmed the source. `health` keeps the time and the
outcome of the latest 30, and for each run since when the source had been
unconfirmed. `runs` gives how many were recorded, how many confirmed the source,
how many of those changed it, and the longest time without a confirmation. A run
confirms a source when it reads the source and accepts what it found, changed or
not. A gap counts in full even if it began before the first recorded run. A
source that has never been confirmed waits since its first run. A scheduled run
that never started, or that ended before it published, has no entry and shows as
a longer gap. The time since the last run is not counted, so compare
`confirmed_at` with today’s date.

**Fireworks documentation.** The inventory’s `runs["documentation"]`
counts only runs with page tracking. Each address gets a baseline on
its first successful fetch. A run is comparable if it read at least one
page with a baseline. `changed` counts runs with a new hash and
`page_changes` counts addresses that changed, once per run. Either pass
can show a difference. The last successful fetch at each address becomes
the next baseline, even when the collector stops early. Unread pages
keep theirs. A failed fetch supplies no hash.

These observations live in `health`, separate from confirmed evidence.
An older snapshot can supply initial hashes if its last run confirmed
the source. The [alert comment](#operating-the-workflow) still compares
against the last **confirmed** reading, so it continues to show an
unresolved change even when the count stays put.

`rejected` counts failed runs in which every fetch returned a documentation
page. This includes failures of the evidence check or the second read.
A hold, a network error, or a failure on a run that also queried List
Models cannot start a stop. The first rejection starts one, and the next
`current` or `updated` run ends it. `stops` includes stops spanning the
start of the 30-run window. `changed_at_start` lists the pages that changed
at the first rejection. An empty list means no observed change, and
`None` means that comparison is unavailable. A concurrent change alone
cannot establish a cause.

Measure both delays from the first rejected run’s `checked_at`. The
next confirmation supplies `recovery_hours`. Only a separately verified
fix time supplies `fix_hours`, as in the [archived report example](README.md#see-how-each-source-is-tracked).
Each stays `None` until its endpoint is known. Hours are rounded to one
decimal place.

**Coverage.** `covers` counts the accepted records, so a withdrawn offer or a
retired edition no longer counts. A base that is unsettled for both deployment
types counts once. `leaves_out` is a sentence in the code, and a maintainer
has to keep it true. A collector without an entry fails the tests. A source
that this version does not know is listed by its name, without counts.

**Manual steps.** A maintainer decides on held changes, checks host matches
for new model configurations, and adapts collectors to new formats.
The maintainer also reviews the
[daily discovery report](#newer-benchmark-versions-and-models), describes new tables,
and chooses which readings to ship with the package. Daily corrections
reach snapshot readers without a package release or manual transcription.

Callers supply adapter prices and measurements for
[provider comparisons](#provider-comparisons). The separate
[catalog inventory](#collecting-price-catalogs) counts collected and
manually reviewed listings. The general inventory names each available
feed. The coverage snapshot supplies its own run history.

### Publication

`refresh.publication` returns the copy for a public address. It omits
each source whose terms bar redistribution, with its data and its state,
and names it under `withheld`. `refresh.published` reads a published copy
and checks both hashes. Given `revision=`, it requires that data. Given
`checksum=`, it requires that copy, which tells today’s snapshot from
yesterday’s when no record changed.

The workflow separates collection from publication.

1. A read-only job fetches the last published snapshot, runs the refresh,
   writes the summary, and keeps the report and the staged snapshot as an
   artifact for 90 days.
2. A job with write access checks the copy to publish against the
   revision and checksum that the first job reported. It commits the copy
   as `snapshot.json` to the `snapshots` branch, where each commit is a
   dated snapshot. It stops if the branch moved after the refresh began.
3. The same job reads the file at the commit’s address and at the branch’s
   address until both return that copy. It waits up to 2 minutes for the
   first and 15 minutes for the second.
4. A last job fails the run if any source needs a maintainer.

A pull request that changes the package or the workflow runs without
publishing. So does a manual run with `dry_run` and a run from a branch
other than `Dev`. Every other run publishes, including one that changed
nothing, so readers can see when each source was last confirmed.
Publishing runs take turns, because each has to start from the snapshot
that the previous one published. When several wait, GitHub keeps the
latest and cancels the others.

`refresh.save` checks that the snapshot has the revision in the collection
report and that the captured pages match the report’s hashes. It rejects
missing, extra, or altered pages before writing anything. It stores each
page under its hash, checks the bytes of each staged file before replacing
its predecessor, and writes the snapshot last. A failed write leaves the
earlier snapshot in place.
The public workflow does not keep the
pages, because both hosts’ terms restrict copying their content
([Fireworks][fw-terms], [CoreWeave][cw-aup]). A run reads the Markdown
pages that each documentation site lists for automated readers
([CoreWeave][cw-llms], [Fireworks][fw-llms]). It reads six pages for the
hosts and nine for the benchmark tables, and reads a changed source again.
The public snapshot quotes the relevant rows, cells, and counts.

### Operating the workflow

- **First publication.** The workflow does not create the `snapshots`
  branch on its own. Until the branch exists, each scheduled run collects
  and then fails, and `refresh.published` finds nothing to read. To create
  the branch, run the workflow by hand from `Dev` with `first_publication`
  and without `dry_run`. That run publishes only if every source is
  current. After a deletion, the same input would start a branch without the
  earlier history, so follow **Repair** first.
- **Branch protection.** A repository rule named “Protect snapshots” refuses
  every deletion of the `snapshots` branch. Publishing, the first publication,
  and the repairs below work as before. To remove the branch on purpose, an
  administrator sets the rule to Disabled under Settings, Rules, Rulesets, and
  back to Active afterwards. The rule does not stop a force push, which can
  drop earlier snapshots. It names the branch, so it would not cover the
  branch under another name.
- **Approvals.** The run summary lists each held item with its `id` and
  what the source proposes. Run the workflow by hand from `Dev`, without
  `dry_run`, with those ids in `approve`, separated by spaces or commas.
  From another branch or as a dry run, the summary shows the outcome and
  nothing is published. The summary names every id that matched no item.
  An approval that the snapshot keeps needs no further input.
- **Changed pages.** If a source fails because its page has a new layout, or
  holds an offer as `still_named` although the host still offers the base,
  change the collector and its tests. The source keeps its accepted data until
  then. Approve `still_named` only when the offer is gone, because the
  approval withdraws it.
- **Schedule.** GitHub [can delay or drop][gh-schedule] a scheduled run
  under load. It disables the schedule of a public repository after 60
  days without repository activity, and its documentation does not say
  whether this workflow’s own commits count. Nothing outside GitHub
  notices a run that never started. `health` dates the last confirmation
  of each source, which lets a reader notice.
- **Notification.** An alert is a failed run. GitHub [notifies][gh-notify]
  whoever last changed the schedule in the workflow file, or whoever
  started a manual run, if that person has notifications for GitHub
  Actions turned on. After the workflow is disabled and enabled again, the
  notice goes to whoever enabled it.
- **Record of alerts.** A deployment can name an issue by its number in the
  repository variable `WSW_ALERT_ISSUE`. A publishing run whose hosted
  collection raises an alert then comments on that issue before it fails.
  The comment gives the address of the run, with the attempt that collected,
  and each source with its state, its error, and the ids of the items that
  await review. For a source that an earlier run confirmed, it compares the
  pages of this run, by address, with those of the last confirmed read. It
  lists the pages whose content differs, with each distinct content when the
  run read a page more than once, the pages at an address that was not read
  then, and the addresses that were read then and not in this run. A page is
  shown by its size and the start of its hash.
  [`refresh.alert_comment`](src/who_serves_what/refresh.py) writes the text.
  It quotes as code whatever a source controls, cuts a long value, counts
  the rest of a long list, and leaves out the lines beyond the length that
  a comment can have. Only the alert job can write to issues. A pull
  request, a dry run, a run from another branch, and a deployment without
  the variable leave no comment. Neither do the private jobs, whose reports
  stay on their runner. If the comment cannot be written, the run still
  fails, so the notification does not depend on it. Running the alert job
  again adds a second comment.
- **Time limits.** A read waits up to 20 seconds for each part of a response,
  so a host that keeps sending slowly holds up the whole run. The collecting
  step stops after 20 minutes, the read-back after 20, and the two steps that
  read or write the `snapshots` branch after 2. A step that reaches its limit
  fails the run. The steps that describe and record an alert are the
  exception. One of them that reaches its limit, of 2 minutes or 1, only
  leaves the comment out. If GitHub cancels a job instead, for example
  because its runner stalled, the run ends as cancelled, and a notice for
  failed runs only does not cover it.
- **Hand-over.** GitHub [does not always list a new artifact at
  once][gh-artifact], so the publishing job looks for it twice, a minute
  apart. If both fail, nothing is published. Run the failed job again. A
  scheduled run can also be left to the next one, but the inputs of a manual
  run would be lost.
- **Read-back.** The push comes before the read-back. If an address still
  returns an earlier copy when the wait ends, the run fails although the
  branch holds the new snapshot. The next run starts from that snapshot.
- **Repair.** Each run starts from the published file. If that file fails
  its hashes, every run fails until a maintainer commits the last valid
  `snapshot.json` to the branch again. `git log -- snapshot.json` on
  `snapshots` lists the candidates. If the branch was deleted, create it
  again at its last commit, which keeps the history. The log of the last
  publishing run shows that commit’s full id. If GitHub no longer has the
  commit, take `publication.json` from the artifact of that run and commit it
  as `snapshot.json` to a new `snapshots` branch. Use `first_publication` only
  if neither is left.
- **Pull requests.** A pull request’s dry run reads the live pages, so it
  can fail when a source is unavailable.
- **Anonymous reads.** Every run reads the documentation sites and the
  published file without a token. A limit on anonymous reads can
  therefore fail a run before it publishes, or at the read-back after the
  push.
- **Withheld sources.** The public job refuses a previous snapshot with
  restricted or unknown sources before collection. Its report and staging
  artifact are public too. Each private job keeps its own history.

### Published tables

[`published_tables.collect`](src/who_serves_what/published_tables.py) reads the
tables behind the bundled results. A maintainer describes each table once: the
rows and columns to take, the benchmark’s version, settings, and task, what
earns credit, and the name of each model here and at Fireworks. The program
reads every score, every count of answers, and the date of the table. No run
compares the described settings, such as the number of tasks, with the page.

| Table | Revision that is read | Date | What is taken |
| --- | --- | --- | --- |
| `qwen_card`: Qwen’s model card | The latest commit, which Hugging Face’s [model API][hf-model] names | The day of that commit | One row, in all five columns of models |
| `openai_launch`: OpenAI’s launch page | The page as it is served | The launch’s entry in OpenAI’s [news feed][openai-feed], because the page gives no date | Four rows, in all four columns of models |
| `agent_board_capture`: Benchmark Heaven’s capture of AA’s board | One commit, which the description names | `collected_at` in the capture | Four agent setups, each with three component scores and the index |
| `xstest_labels`: XSTest’s labels | The latest commit in the repository’s [feed][xstest-feed] | The day of that commit | Two counts in each of four files |

The collector takes a number only from the exact place that the description
names. The row has to occur once, with exactly the described models as its
columns, and its cells have to line up with the headings. A cell may hold a
score up to 100, a percent sign, and a cost, or a dash in place of the cost.
Anything else, such as a footnote mark, fails the source, because it can change
what the number means. So does a score that is struck out by a tag in its cell,
or by a style or class of its cell or row. A strike through the whole table goes
unnoticed.
The dated agent capture must contain its stated number of rows. Each selected
setup needs a complete set of distinct, equally weighted components on the
0–1 scale. The index must equal their mean within rounding. The verifier
looks up the model and harness at each score’s pointer and checks each
component against its label. Component order does not affect the revision.
Every answer in XSTest’s files has to have a known type of prompt and one of the
three labels that the paper defines, and the four files have to answer the same
number of prompts.

A run accepts a reading as it accepts any other source, after the [evidence
check](#accepting-a-change) and a second read. To read the tables again and ship
the result:

1. Run the [example in the README](README.md#read-the-bundled-tables-again),
   which reads all four tables. An unchanged table keeps its records and their
   dates.
2. Look at the report. A corrected score keeps the earlier one in its `history`.
   A new or retired benchmark version waits until you run again with its `id` in
   `approved`. Ship the reading only if every table is `current` or `updated`.
3. Store the run with `refresh.save`, and replace
   `src/who_serves_what/published_tables.json` with its `snapshot.json`.
4. Correct each changed number, date, or address that the README, this document,
   or a test repeats.

To add a benchmark, describe its row, which needs a score for every described
model, and extend the tests that list the bundled comparisons. For a new table,
also write a page in `tests/test_published_tables.py`. If its numbers may not go
into the published copy, give it `terms`, which keep it out. They still ship
with the package, so leave out a table that may not be republished at all. Until
a run has accepted a new benchmark, the package leaves it out of the bundled
comparisons, and a test fails.

New words for what earns credit, the settings, or the population reach the
bundled comparisons at once. Any other change to a described comparison or model
has to ship with a new reading, and a test fails until it does. The new address
of a table that has moved and the new name of its row are such changes.

OpenAI’s page differs a little on every load, so its recorded hash identifies
the copy that the run read, and a later copy has another one.

### Caller-defined benchmarks

The [masking example](README.md#monitor-your-own-benchmarks) gives the
consuming project three decisions. Which benchmarks measure its task?
Which measurements matter for its use? Which changes deserve human review?
The project can make those decisions without changing the package or its
daily jobs.

A [`Catalog`](src/who_serves_what/benchmarks.py) maps each task to its
benchmarks and their tracked editions. Aliases resolve to declared names.
The catalog also names trusted Python callbacks. Pass it to `refresh.run`
to check its collectors or select individual sources, including built-in
ones, with `sources`. The registry lasts for that call. Existing sources
keep their own review and publication rules. `refresh.publication` withholds
caller data. Keep the full snapshot, report, and captured pages private
unless you have decided to share them.

Each collector describes complete tables. Read each page once per collection
with `benchmarks.read` for JSON or `benchmarks.read_text` for a
[registered parser](#text-evidence-and-replay). The capture omits query
strings, so separate pages need distinct addresses before the `?`.
A table fixes a test, its scoring method (`credit`), its
`settings`, and the units, directions, and reporting precision of its
metrics. Split incompatible datasets, subsets, or configurations into
different tests. Include the dataset revision and scoring choices in the
description so a change can be detected. The caller interprets the source
and pairs files. The library extracts each score directly from the captured
body and verifies the quoted value, the participant, and their locations.
Changing a parsed copy cannot supply a different score.

- Each JSON cell cites a pointer, URL, retrieval time, and body hash.
  The identity comes from the same row or from name and revision pointers
  in a second captured file. All metrics share one record. Each ranking
  carries the citations for the metric it uses.
- Decimal figures are exact by default. `rounded=True` applies the
  [last-place bounds](#exact-arithmetic-and-reporting-precision) to each
  figure. Missing scores remain explicit. A caller can declare an
  arithmetic mean over distinct, exact columns with the same unit and
  direction. The snapshot stores the input names with the method. The
  ranking computes the mean as a fraction and gives its formula and
  ordered input citations. A missing input leaves the mean unranked.
- The record key excludes row position. A correction keeps the previous
  reading with its method and citations. Even unchanged figures receive
  fresh citations after a change of method. An empty table, an uncaptured
  page, or inconsistent confirmation fails the source. An unreadable JSON
  page invalidates the reading even if the callback catches the error.
  A second read must confirm a disappearance from a complete table
  before the refresh withdraws a report.
- `Policy.review` holds an entire source pending a decision. Each approval
  names a proposal against the previous accepted data. A different value
  or method needs a fresh decision. `Policy.notify` selects events to
  announce once. The snapshot remembers pending notifications through an
  outage. The report distinguishes changes proposed by a held source from
  accepted updates and gives each source’s captures.

Discovery uses `watch.run` with a task and the catalog’s feeds. A
`Candidate` links to evidence. A known benchmark with an untracked
version produces an edition sighting. Versions are opaque strings, so
an untracked version can predate a tracked one. An unknown benchmark
produces one family sighting across names resolved to the same benchmark,
versions, and feeds for that task. A failed feed contributes no sightings.
The caller saves the discovery state separately and decides whether to
extend the catalog. Running discovery alone cannot accept scores.

**Should masking ship with the package?** Masking personally identifiable
information is a model task. The [PII Masking Benchmark](https://huggingface.co/datasets/piimb/pii-masking-benchmark)
measures both successful masking and false positives. Its
[per-model results](https://huggingface.co/datasets/piimb/pii-masking-benchmark-results/tree/main/results)
separate model metadata from individual tests. Keep it in the example
catalog for now. The fixtures demonstrate the trade-off with invented
values. A bundled comparison needs a reviewed results revision, matching
model and dataset revisions, a common test and scoring procedure, and a
decision on redistribution. Matching any of those revisions to a hosted
base also requires independent evidence.

#### Report identity and attribution

The [participant view](README.md#compare-reports-and-complete-systems) answers
which system earned each score. A collector scopes report IDs to its own
source. Within a comparison each ID occurs once. A row field or the common
directory of two captured files supplies the ID. The source snapshot
identifies the publication that supplied the evidence. Use the publisher's
commit when available. Otherwise each reading cites its score page's
content hash. Reordering rows leaves accepted evidence in place.

The display name, version, and tested configuration describe the system.
A caller classifies it as a model, agent, pipeline, tool, or baseline.
These details travel with the report. Changing them under a stable ID
raises `identity_changed` even if the scores agree. Resolving a null
model revision therefore preserves the earlier reading and its citations
after approval. An absent required field fails collection.

Model and agent queries continue to select their own evaluations.
Participant comparisons group by source and report ID, so two runs can
share the same exact model. A model can match a host's exact base ID
when its citations identify the same source, snapshot, report, model,
and revision. For a mean this applies to every input. Models with an
unspecified revision and other system types have no host match in this
view. Mentioning a model in a configuration never transfers credit.
Reference rows retain their scores and citations under `unranked` and
do not affect positions.

#### Text evidence and replay

The consuming project owns the [parser](README.md#read-markdown-and-notebook-tables)
and the meaning of each column. Register trusted local Python only. The
callback reads the supplied text and declares one bounded, delimited table.
WSW accepts a unique header, an optional divider, one physical line per row,
and an explicit terminating line. If a heading contains the delimiter,
give a tuple of exact header cells, including spaces. Joining them with
the delimiter must reproduce the entire header. Each data row must have
the declared width. A parser cannot omit an intervening row. A blank
terminator followed by another apparent score row fails the read, since
the gap could otherwise cause a false withdrawal.

For Markdown, offsets refer to the original text. For a notebook, a JSON
pointer selects a string or an array of strings. Offsets then refer to
the decoded strings joined without a separator. The verifier reads the
original cell at the cited one-based line and column and checks its
zero-based, half-open character range. Only LF, CR, and CRLF start new
lines. The quote retains punctuation, percent signs, emphasis, and
trailing zeros. The participant and all scores must cite the same row,
including when two scores tie.

The capture records parser names and versions. Replay checks those
versions before invoking a parser. The caller supplies the implementation.
WSW never imports or executes code from the capture. A malformed table,
an incomplete read, or a callback failure leaves accepted data intact and
appears in the refresh alerts. A new parser version on a fresh page changes
the method, so review covers both the interpretation and its evidence.

### Newer benchmark versions and models

A [workflow](.github/workflows/watch.yml) looks for what the bundled comparisons
lack, every day at 01:13 UTC and on demand.
[`watch.run`](src/who_serves_what/watch.py) reads the records that Every Eval
Ever added or changed in its public [datastore][eee-data] since the last run.
Then it reads the four [published tables](#published-tables) again. The summary
of the run shows five lists.

| List | Holds | Fails the run |
| --- | --- | --- |
| Newer versions | Each version of a bundled benchmark that is newer than the bundled one, until the package ships it | When it is first listed |
| Scores that a source no longer states | Each bundled score that its table no longer states, and each score for Code Migration that differs from Vals’s latest one among the new records. Vals runs that benchmark, and OpenAI’s page quotes it | Yes |
| New models | Each model that has a result for a bundled version but is not in the package, once | No |
| Similar names | Each name that resembles a bundled benchmark but is not one of its known names with a version, once | No |
| Not read | How many records could not be read whole, by source and reason, and how many went beyond the 500 that a run reads one by one. Each unavailable, unreadable, or held table | Yes |

A run also fails if the last commit that was read is gone from the store’s
history, because records can then be missing. A run with no new or changed
records keeps the previous `active_at`. After seven days without activity
it flags the store as stale. For a new history or one without that timestamp,
the clock starts at the first check. The lists change nothing. A maintainer
decides whether to describe a newer table, and [ships its
reading](#published-tables).

**Why these records.** Every Eval Ever stores the results of many leaderboards
in one format, so one program can look for versions and models in all of them.
In the week to December 23, 2026, it added 14,890 records, and five of its
sources had results for a bundled benchmark. The records had no result for more
than 30 of the 45 bundled numbers, which is why the run also reads the tables.

**Reading the records.** The store lists the files that changed between two
commits, each with its Git hash. The run reads every upload as one difference
and checks each file in it against that hash. If an upload cannot be fetched,
its new records are read one by one, as they were then. A record that no upload
shows in its last state, such as an edited or a moved one, is also read on its
own. A run reads at most 500 records in these two ways. If they do not suffice
for an upload that cannot be fetched, the run fails, and the next one starts
from the same commit. The same happens if any other request still fails after
two more attempts, or if its answer has another form than expected. A record
that is not valid UTF-8 therefore fails every run until a maintainer acts, and
the error names it or its upload. The store also rebuilds copies of its records
after each upload, and the run leaves those out. Now and then an edit of the
store changes thousands of its records at once. The run then reads 500 of them
and counts the others, so that the next run can go on after the edit. What the
uploads in that window showed before the edit still counts.

**Comparing names.** A result counts if its name is that of a bundled benchmark
followed by a version, whatever the case and the punctuation. The word “Overall”
can follow the version. A name with a plus or a percent sign is at most a
similar one, because the sign can change its meaning. `_ALIASES` in the module
holds the other names that sources use for three of the benchmarks. If a similar
name is another spelling of a benchmark, add it there without its version,
beside the benchmark’s own name. AA’s records give the version of its index in a
field of its own. Versions are compared number by number, so 4.10 is newer than
4.2. A model is known if a bundled result or an earlier run had its name, apart
from the effort in brackets and the lab with which a bundled name can start.
Another spelling of a known model is therefore listed once more. If a run would
have to look for a version or a known model in a name of more than 300
characters, it counts the record as unread instead, because that can take hours.
It does the same rather than list such a name as similar.

**What is kept.** The lists hold names, versions, and links, and no score,
because each record keeps the terms of its source. What a run listed is stored
as an artifact of that run for 90 days. It is always complete, while GitHub does
not show a summary of more than 1 MiB. If no artifact is left, the next run
starts eight days back and lists again what the records of those days state. It
no longer lists a newer version that only earlier records named. A later run
reads a record again only if a commit has changed or moved it since, or if the
store has replaced its history. Models that had results for a newer version
before the package shipped it are therefore listed only when a record with such
a result is added or read again. To list them at once, or to read some records
again after a repair of the program, give `watch.run` the stored state with
`None` as its `read_to`, and the number of `days` to go back.

**What it cannot see.** The check depends on what Every Eval Ever collects. In
that week no record named SWE-Atlas-QnA-AA, and none gave a version of XSTest or
of AA’s coding agent index. A newer version of these three goes unnoticed until
a source names it. AA’s records called its intelligence index version 5 when the
package had 5.0.2, so the models in those records were not listed. The bundled
scores for Code Migration belong to its part in the Vals Index, so a newer
version of the whole benchmark is only a similar name. A score that Vals
withdraws without giving another one goes unnoticed. If the store ever cut an
answer at the end of a line without reporting an error, the run could miss what
came after it. Without a stored state, or after the store has replaced its
history, a run goes back to the first commit that is more than eight days old.
If the date of a commit is wrong, its records and those of the commits before it
could therefore be missed. The summary shows when each source last uploaded a
record, so a reader can notice a source that has stopped.

The [notes on the daily workflow](#operating-the-workflow) about GitHub’s
schedule and its notifications apply here too. A pull request that changes the
check runs it as a trial. The trial shows its lists, and later runs do not start
from it.

### Artificial Analysis scores

**General comparison.** [AA’s free endpoint][aa-free] supplies the
Intelligence Index without a subscription. `artificial_analysis.collect_models`
requests `GET /api/v2/language/models/free` with the caller’s key. Each
page contributes every model, including new configurations and those with
an explicit null for `evaluations.artificial_analysis_intelligence_index`.
A null score stays unranked. When [AA reports a null creator][aa-schema],
the model keeps its score and receives no host aliases. A later attribution
requires review. A missing required field, repeated ID, repeated slug,
repeated name, or response without any scored model fails the collection.

The `reported` score is the composite AA publishes. The free response
omits the underlying benchmark scores, so the collector cannot recompute
the index. It keeps the number’s original decimal text and uses its exact
value for ranking. AA reports only the major and minor parts of
[`intelligence_index_version`][aa-api]. A numeric `5` identifies `5.0`.
The collector never fills in a patch number from the website. A new
reported edition waits for review. Accepting it preserves the earlier
edition as a separate comparison. Patch changes can pass unnoticed.

**Host matching.** The model ID identifies a row across refreshes. The
creator, slug, and full name together select
[reviewed host IDs](src/who_serves_what/artificial_analysis.py) for that row. These mappings
affect only the host filter. For example, AA uses `deepseek-v4-1-flash`
for [Flash 1214 at Max](https://artificialanalysis.ai/models/deepseek-v4-1-flash)
and a [separate slug for 1017](https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017).
[Fireworks][fs] names the release in each base ID. For Nemotron 3.5
Lightning, [AA](https://artificialanalysis.ai/models/nemotron-3-5-lightning)
and [CoreWeave](https://forge.coreweave.com/wandb/inference/coreweave/cw_nvidia_Nemotron-3.5-Lightning-30B-A3B)
link to the same BF16 weights even though CoreWeave omits the suffix
from its ID. An effort variant
stays distinct even if it can use the same weights. A new configuration
can rank before anyone has checked which hosts serve it.

To add a mapping, compare the exact AA configuration and its weights with
the host’s documented base. Record the creator, slug, name, and host IDs
in `_BASES` and test the match alongside a nearby release or setting.
Use only one configuration per host base in a given comparison. Multiple
matches leave the base unranked. The host collector still decides whether
that base is available and which adapters it accepts.

**Coding agents.** `artificial_analysis.collect` reads
`GET /api/v2/language/agents/coding` with a Pro or Commercial key.
Both collectors have been tested offline against the documented formats.
Live API access remains unverified.

AA’s [Data Platform Terms][aa-data], sections 2.3–2.5, restrict both
redistribution and use in benchmarking products. The public workflow has
no access to a key or private directory. `refresh.publication` withholds
both API sources and the dated capture. Publishing AA scores here requires
written permission covering the intended use and distribution.

For authorized internal use, the same schedule can run
[`refresh.private_board`](README.md#artificial-analysis-scores) in a
separate private deployment.

1. Use a private repository with trusted writers, `Dev` as its default
   branch, and a dedicated persistent Linux runner with Python 3.10 or
   newer. Give that runner a unique label and set the repository variable
   `WSW_PRIVATE_BOARD_RUNNER` to it. For the free model index, set
   `WSW_PRIVATE_BOARD_SOURCES` to `["artificial_analysis_models"]`.
   For both boards use `["artificial_analysis_models", "artificial_analysis"]`
   with a Pro or Commercial key. Leaving the variable unset preserves
   the existing schedule for the coding agent board alone. Store `ARTIFICIAL_ANALYSIS_API_KEY`
   as a secret there. Restrict access to the authorized reader. If the
   default branch changes, the next scheduled run fails its branch check
   before checkout.
2. Run **Refresh** manually from `Dev` with `dry_run`. Only the configured
   private jobs run. The board job skips pull requests, writes no
   snapshot during a dry run, and sends only the status, counts, review IDs, and reasons to the
   summary. Inspect the proposed rows on the runner with the
   [private preview](README.md#artificial-analysis-scores).
3. Start an empty history once with `first_publication`. The job stores
   the full report, evidence, and snapshot under
   `~/.local/state/who-serves-what/<repository-id>/<source>`
   and reads the snapshot back to check the whole copy. It uploads no
   files. Use this directory for local previews and rankings too.
4. Subsequent runs use the same directory. A missing history stops the
   job. Restore it before the next run. A failed or held source keeps
   its accepted data and raises an alert. Review `report.json` locally
   before using `approve` in a manual run. Keep the runner, backups,
   and the retention period within the scope of your authorization.

The coding agent collector takes the index version from `coding_agent_index_version`
and each component’s edition from its name, such as `Terminal-Bench 4.1`.
A component without a version in its name takes the index version. The
row schema and example in the [API specification][aa-schema] use 0 to
100, while the endpoint description gives 0 to 1 for component scores.
The collector expects 0 to 100.
It rejects a board whose scores all lie at or below 1, and it sends an
index that disagrees with its components to review.

Page size, total pages, tier, and edition must stay fixed. Only the last
page can be short. Each row in the index must pair the same benchmark
identifiers with the same names and editions, in any order, even across
pages and for pending scores. These checks also apply to rows without
a model name, even after a maintainer approves leaving them out of the
rankings. A board mixing Terminal-Bench 4.1 and 4.2
therefore fails even if every row has three components and the right mean.
Repeated JSON fields, duplicate benchmark families or identifiers within
a row, incomplete component lists, and counts that disagree with measured
results fail the source. So does a board without measurements.
A null for a pending measurement keeps the agent unranked on that
benchmark. A null that replaces a score waits for review.

### Refreshes at Benchmark Heaven and Every Eval Ever

The two tables below describe Benchmark Heaven by its [daily runbook][bh-daily]
and code of December 23, 2026, and Every Eval Ever by its [ingestion
guide][eee-cron] and code of December 18, 2026, its latest on December 23. In
all three columns, a collector is the program that reads one source. Every Eval
Ever calls it an adapter, which has nothing to do with a LoRA adapter.

#### How a run works

| | Benchmark Heaven | Every Eval Ever | Who-Serves-What |
| --- | --- | --- | --- |
| Schedule | Daily at 05:17 UTC, with a dry-run option. A price watch can start another run that reads prices only | Daily at 03:17 UTC, and on demand for one source or all, with a dry-run option. Each source is due daily or weekly | Daily at 06:23 UTC and on demand. Pull requests run the public checks without publishing. [Daily discovery](#newer-benchmark-versions-and-models) at 01:13 UTC lists candidates for review |
| Sources | The benchmark boards and vendor reports in its registry, DesignArena’s boards, Epoch’s capability scores, usage statistics from OpenRouter and Chutes, OpenRouter’s table of its providers’ data policies, and prices from OpenRouter and 16 provider catalogs | 28 scheduled collectors for leaderboards and other published results. It lists no provider’s offers | Two host catalogs and three tables in the public job. AA’s model index, its coding agent board, and nine price feeds in optional private jobs. The daily discovery check reads all four tables and Every Eval Ever’s records. A maintainer checks access policies, plans, and provider terms |
| Evidence | Captured response bodies, each with its address, time, and hash. Each observation adds its dates and its [location in the source][observations] | Captured responses, each with its address, size, and hash, in a private dataset. For a source already hosted at a fixed revision, only the address and the revision. A public record names its source, the retrieval time, and the run that added it | The address, time, hash, location, and quoted row, cell, number, or count in each record. Only a private run stores the pages |
| Checking a value | A program compares every number from its main sources, such as OpenRouter and AA’s coding agent board, with the captured body. A producer model and a critic model from another family review the collector of each main source with one or two example rows, each changed score of the other boards in the registry, and each vendor claim. If the review gives no usable answer, the program’s check suffices for a main source. Prices from the provider catalogs and Epoch’s scores get neither check in the repository’s code | A validator checks the format, and that each score lies within the range given for its metric. A few collectors also check a score against the source’s own counts, outputs, or logs. No step for all sources compares a score with the captured response | The host and benchmark checks read each quoted location in the capture and compare two readings. The price collectors check every new or changed feed twice, including withdrawals. No model takes part |
| Reordered tables | Unique identities survive reordering. A missing identity fails unless a reviewed record withdraws it, and a duplicate fails unless its rows are unchanged | The order of a list does not matter when a record is compared with earlier ones. A record that stores its rank counts as new when the rank changes. Two records in one run that differ only in ID and retrieval time fail it | Unique identities survive reordering, and duplicates fail. A row that a host or either AA board no longer lists counts as withdrawn after a second read. A published table that lacks a described row fails |
| Withdrawn offers | An offer at OpenRouter is dated when still absent after a 60-second re-check. The run fails if OpenRouter loses more than 10 models or 2%, whichever is larger, or more than 5% of the endpoints. Retirements announced in advance do not count. Most collectors of a provider’s own catalog drop a missing model without a date, and keep the earlier copy if more than half of its models are missing | Does not collect offers | Host withdrawals are dated when a second read after 60 seconds agrees. The host waits for a maintainer if it loses more than 10 offers, or more than half of them, or if no row for a lost base was read and its page still names it |
| Withdrawn scores | Require review, apart from a small fall in the number of AA’s results. The earlier value stays on record, and an estimate made from it is marked as no longer published | The record stays and is not marked | For either AA board, dated when a second read agrees, with the same limits on losses. A published table fails, and its accepted scores stay |
| Changed scores | The new observation replaces the earlier one, after a review unless it comes from a main source. A dated copy of every accepted state of the scores is kept | A new record beside the earlier one, which stays | The record takes the new value, and `history` keeps the earlier one with its evidence |
| Version and method changes | Require review | No check covers all sources. AA’s index had version 5 in the run of December 18 and 5.1 in that of December 19, and both were published under the same name. A few collectors stop when a definition or a task set changes, and most of those are switched off. Of the scheduled ones, Terminal-Bench-Science’s accepts only release 0.1, and LM Harmony’s leaves out a task that it does not know and reports it | New AA editions, benchmark identifiers, and harness versions wait for review. Method changes that leave the recorded fields intact can go unnoticed. A published table with a new row label needs a description. A change to a table’s recorded method waits for review. Daily discovery lists newer versions that Every Eval Ever names |
| Failures | The candidate is quarantined and the accepted observation keeps its date. The run stops if OpenRouter’s models and prices or DesignArena’s boards cannot be read or are rejected, or if AA’s coding agent board cannot be read. If only the usage statistics are rejected, the run keeps their earlier copy and continues. The first failed run posts to an internal board, and a message follows the second in a row unless an automatic repair is under way | Each collector fails alone, and the workflow fails with it. A collector that accounts for every row it dropped publishes the others | The source keeps its accepted data and dates. The run fails on the first alert |
| Publication | A pass is bound to the dataset’s hash and commit, and the deployment is checked against the expected dataset | Valid records go straight to the public dataset. A bad batch is corrected afterwards, and each record names its run for that purpose | The public job checks the revision and checksum at both the commit and branch addresses. Each private job reads its local snapshot back and compares it with the accepted copy |

Both other projects cover far more sources. Benchmark Heaven has models review
the collectors of its main sources and every changed score of the other boards
in its registry. Every Eval Ever takes in results from many publishers in one
format and publishes them unattended. In a December 25, 2026 rehearsal,
the public workflow started from the host-only publication. It confirmed
48 host records, including four unsettled bases, 21 scores, and eight
counts. It reported no corrections or alerts. Its first combined
revision, `a4e6c839461c`, reached a temporary Git remote. Both the commit
and branch addresses returned the expected revision and checksum.
Retrying publication made no further commit. A separate private run with
two simulated agents accepted eight scores and found no change on replay.

The [December 28, 2026 scheduled run](https://github.com/ArtificialHumanoid/Who-Serves-What/actions/runs/52242078791)
was the first after the [Fireworks fix](https://github.com/ArtificialHumanoid/Who-Serves-What/pull/20).
It confirmed four previously unsettled serverless offers and published
[revision `ab4517efc3c4`](https://github.com/ArtificialHumanoid/Who-Serves-What/blob/ee72374407a175923052f59a16368ab3dcc6a883/snapshot.json)
without alerts. The file matched the staged publication byte for byte.
Both the commit and branch addresses returned that revision and checksum
`d970fa147958` (prefixes shown). A fresh check starting from that copy
confirmed all 77 records without changing the revision. Offline replay
reproduced the check.

That day, two timer-triggered runs of the private catalog job
on a local runner checked all nine live feeds. The first confirmed 31
listings. The second retained the same revision, and offline replay from
the first snapshot reproduced the second snapshot. No catalog data entered
the public copy. A separate offline replay of [Benchmark Heaven’s dated
capture][capture] confirmed all 16 bundled scores without an API key.

#### How sources are tracked

[Tracking by source](#tracking-by-source) describes this project’s column.

| | Benchmark Heaven | Every Eval Ever | Who-Serves-What |
| --- | --- | --- | --- |
| What is listed | 320 registry entries, one for each measure that a publisher reports for a version of a benchmark, so a score and its cost have separate entries. The prices from OpenRouter and the 16 provider catalogs, the usage statistics from OpenRouter and Chutes, OpenRouter’s table of data policies, DesignArena’s boards, and Epoch’s capability scores have collectors and no entry | 53 collectors. A test fails if one is missing | Twenty-four sources, including two AA boards, nine price feeds, four published tables, two access policy pages, two plan sources, and three documents on provider terms. Tests check for missing collectors and unlisted manual sources |
| Intended frequency | One run for all sources is scheduled each day. The committed outcomes show a second full run on each day from December 17 to 21. The collection plan marks 113 entries as daily and 68 as manual snapshots, and the report on health repeats this. Each entry says whether its publisher states a schedule, which most do not, and recommends in words when to check | Each collector is declared daily or weekly, and the scheduler reads the declaration. Of the 28 scheduled ones, 22 are daily and 6 weekly. A source can be skipped while its version is unchanged | The daily run reads the sources declared daily. Optional private jobs run daily when configured. Other sources are checked on demand or by hand |
| Actual frequency | For a benchmark source, the last good run, the start and length of a series of failures, and the number of runs. For a provider catalog, the last good day and the start of a series of failures. A source that has failed for three days or more is reported with the days since its last good data. The time between refreshes is not calculated | A report of every run with its date and outcome, and the date and status of the last run. The time between refreshes is not calculated | The time and outcome of the latest 30 runs and the longest time without a confirmation for each collector. For access policies, plans, and provider terms, the dates of manual checks |
| Coverage | A row for each entry in every run, with the way it is collected, the outcome, the reason, and the number and dates of its observations. An entry that no run checked appears as such | The number of records produced, unchanged, and uploaded for each run, with the model and path of each unchanged or uploaded record. When a collector drops or excludes rows, also their number, that of all source rows, and examples of the reasons for the drops | Counts of listings by catalog surface, offers by deployment type, results by comparison, and access rules, models, plans, and clauses by check date, with a sentence on what is left out |
| Manual steps | 138 entries have a collector that can bring new scores. On each day from December 17 to 23, 88 to 90 of them kept their earlier scores after a failure. For 105 others, vendor reports and OpenRouter’s boards, the run compares the source with the accepted copy, and a change waits for a review. 60 are collected or reviewed by hand, 8 are readable only in a browser, and 9 are frozen or special cases. Every entry has instructions for collecting it. From AWS Bedrock, Azure, and Google Vertex AI, the run takes only the prices of models that somebody entered, so a new model is added by hand. So are details such as a provider’s country | 25 collectors are switched off, each with a reason, such as a frozen source or a file that somebody has to supply | A list of steps for each source, and a reason for each source that is not daily |
| Where to read it | The registry and the outcomes of each published run for the benchmark sources are in the repository, with the scripts that compute the reports on health and coverage from them. For a provider catalog, the repository holds the accepted copy with its date, and no record of failures. The job’s own reports stay on its server | The schedule and the reasons are in the code. The state of each collector and the reports of its runs are in the private dataset. Workflow runs and the messages of the dataset’s commits are public | `refresh.inventory` with the published snapshot or the separate local coverage snapshot, and the public run summary |

Benchmark Heaven gives the fullest account of one run, because every registry
entry has a row in it. Every Eval Ever is the only one that refreshes some
sources daily and others weekly.

This project publishes its record of public runs in the snapshot, and Benchmark Heaven
commits the outcomes for its benchmark sources to its repository. A reader can
therefore work out from public files how often such a source was confirmed. Every
Eval Ever’s reports are private, but its public workflow runs show how each
collector ended.

This project’s inventory holds two host catalogs, two AA boards, four
published tables, nine price feeds, two access policy pages, two plan
sources, and three documents on provider terms. A [daily discovery
check](#newer-benchmark-versions-and-models) of Every Eval Ever’s records looks
for newer versions of their benchmarks.

### Work that remains

- A maintainer still chooses which dated comparisons ship with the
  package. The public snapshot can carry corrections in the meantime.
- The private jobs still need verification with live AA keys. The project
  has no written permission to distribute either board.
- An alert is a failed workflow run. The hosted collection also leaves a
  [comment on an issue](#operating-the-workflow) where a deployment names
  one, and the private jobs leave none. No issue is opened, a source that
  recovers leaves no record there, and nothing outside GitHub notices a
  schedule that stopped.
- A change to an import rule can leave the quoted row unchanged. The
  rule citation identifies the relevant version and location, but the
  public snapshot omits the prose. An older record can lack this citation
  until the offer changes.
- A base that a host lists only in another section, or on another page, than
  the one its collector reads is not reported.
- Small withdrawals from AA’s boards can pass without review. Neither
  collector reads AA’s methodology page for a change of method.
- The two hosts and AA’s boards supply no publication time for each reading.
  A model’s release date is separate from the retrieval time of its score.
- The [daily discovery check](#newer-benchmark-versions-and-models) finds newer versions
  only in Every Eval Ever’s records. A maintainer still has to choose the table
  to read for one, and to describe it.
- The record of runs holds only runs that published. A dry run, or a run that
  ended before it published, leaves no entry, and the next run does not start
  from its snapshot. A run that published and then failed, because of an alert
  or at the read-back, counts.
- The workflow does not keep the pages it read. A reader can check a quote
  against the live page while that page still has the recorded hash.

## Provider comparisons

[`providers.compare`](src/who_serves_what/providers.py) answers
[issue #2](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/2)
for one model version, deployment type, and adapter. The
[example](README.md#compare-hosts-for-a-workload) uses fictional quotes
and measurements. The [collectors](#host-sources) supply compatibility
evidence. Callers supply one dated observation per host, base ID,
deployment, and metric. Each comparison keeps the collector's sources
and check time separate from the source and date of each quote or
measurement. The comparison makes no inference requests.

### Hosted API pricing

[Issue #16](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/16)
asks how much an ordinary hosted workload costs. The
[offline example](README.md#compare-api-prices) uses the four offers
recorded on 25 December 2026. We checked the schedules again on
27 December. The table gives USD per million text tokens up to and
including 272,000 input tokens.

| Provider and tier | ID or profile | Input | Read | Write | Output |
| --- | --- | ---: | ---: | ---: | ---: |
| [OpenAI Standard][luna] | `gpt-6-luna` | 0.10 | 0.01 | 0.125 | 0.50 |
| [Bedrock Global][luna-aws] | `global.openai.gpt-6-luna` | 0.10 | 0.01 | 0.125 | 0.50 |
| [Bedrock US][luna-aws] | `us.openai.gpt-6-luna` | 0.11 | 0.011 | 0.1375 | 0.55 |
| [OpenAI Batch][luna-batch] | `gpt-6-luna` | 0.05 | 0.005 | 0.0625 | 0.25 |

Each [quote](src/who_serves_what/pricing.py) records its retrieval time.
An unknown effective date stays blank. The caller selects the schedules
that apply on the billing date. Give distinct `Offer` values for different
providers, native IDs, channels, geographies, or tiers on a version.
Use the gateway’s name as `channel` for a resale quote. Both OpenAI prices
above omit any regional premium. The Bedrock US rates already include it.
[Flex][luna-flex] can take longer or lack capacity. Its matching prices
tell us nothing about support for a 24-hour Batch job.

Supply exact `Rates` per `per_tokens` and a fixed `fee` per request.
The default fee is zero. Use `None` for an unknown applicable charge.
The library performs no currency conversion. It ranks exact sums with the
same [competition ranks](#exact-arithmetic-and-reporting-precision)
as other comparisons. Missing unused rates cost zero. A missing rate
for any billed unit leaves the whole workload unranked.

A flat quote uses `short` alone. For two bands, set `threshold` to an
input token count and `boundary` to the band that includes it. On Luna
the 272,001st input token doubles all input and cache rates and multiplies
the output rate by 1.5 for the entire request. Two 150,000-token prompts
both keep the lower rates. If `whole_request=False`, the comparison leaves
long requests unranked. Aggregate counts alone cannot allocate cache reads
and writes across a marginal threshold.

[luna]: https://developers.openai.com/api/docs/models/gpt-6-luna
[luna-aws]: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.html
[luna-batch]: https://developers.openai.com/api/docs/guides/batch/
[luna-flex]: https://developers.openai.com/api/docs/guides/flex-processing

### Aggregator coverage

The [offline comparison](README.md#compare-aggregator-coverage) starts with
dated [provider quotes](#hosted-api-pricing). A target pairs an offer with
one context band used by the workload. The threshold, inclusive boundary,
and whether the rate applies to the whole request belong to that band.
Repeated requests in one band count once. A workload crossing the Luna
threshold has eight targets across four routes.

The [December 25 field report](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/17)
records these results for a prompt with uncached input and billed output.
The [fixtures](src/who_serves_what/_listings.py) preserve the day of the
observations separately from the retrieval time and SHA-256 of the report’s
UTF-8 body. The original catalog check times within that day are unknown.

| Catalog | Identified | Complete | What the check found |
| --- | ---: | ---: | --- |
| OpenRouter | 4/4 | 4/4 | The [global feed](https://openrouter.ai/api/v1/models/openai/gpt-6-luna/endpoints) covers Standard and Bedrock Global. The [US feed](https://us.openrouter.ai/api/v1/models/openai/gpt-6-luna/endpoints) adds Bedrock US. [Batch](https://openrouter.ai/openai/gpt-6-luna%3Abatch) has a separate listing. |
| [Sovyron](https://sovyron.com/models/gpt-6-luna/) | 3/4 | 3/4 | Standard and both named Bedrock profiles. |
| [Vercel AI Gateway](https://ai-gateway.vercel.sh/v1/models/openai/gpt-6-luna/endpoints) | 2/4 | 2/4 | Standard and the explicit US override in `inference_regions`. The base price matches Global, but that identification is derived. |
| [Benchmark Heaven](https://benchmarkheaven.com/api/models/gpt-6-luna) | 2/4 | 2/4 | Standard and Bedrock Global via OpenRouter. |
| [Artificial Analysis](https://artificialanalysis.ai/models/gpt-6-luna/providers) | 1/4 | 1/4 | Standard. Flex has the Batch price but different terms. |
| [Pareto Inference](https://paretoinference.com/providers) and [Hugging Face](https://router.huggingface.co/v1/models) | 0/4 each | 0/4 each | No Luna listing found in either checked catalog. |

`Check` describes one catalog surface and model. Supply its URL, time,
row or field location, and revision or content hash. Use `upstream` to
name the original feed for a republication. Within a check, give each
`Listing` its own location and the fields it supplies. A target is the
route being compared. A listing for that target is evidence for its
own channel. In particular, a gateway’s price cannot confirm a direct bill.

`coverage.compare` unions surfaces by aggregator. The report counts
distinct models present, explicit targets, and complete prices.
Each target keeps its evidence and names the distinct origins of verified
matches. An OpenRouter row reprinted by Benchmark Heaven has one origin.

- A model name alone counts toward presence. An ambiguous mapping or
  a route derived from a matching price gets no identification credit.
- One explicit listing must price **every** applicable component in the
  band. Normalize rates by their token units before comparing them.
  Partial listings stay separate. A conflicting currency or rate leaves
  the target identified but outside the complete count. A complete price
  without enough reference prices to verify it is `unverified`.
- A model with no check is `unchecked`. A successful empty check means
  `missing`. A failed or stale check cannot establish absence. Other
  current surfaces can still identify a target.

The second example uses [Google’s paid Gemini 3.8 Flash text prices](https://aistudio.google.com/docs/pricing#gemini-3.8-flash)
through December 31, 2026. The [OpenRouter endpoint](https://openrouter.ai/api/v1/models/google/gemini-3.8-flash/endpoints)
identifies Google AI Studio. [MartLLM](https://api.martllm.com/v1/models/google/gemini-3.8-flash)
shows the maker’s list price and a price for the current pool of sellers.
On December 27 its `price_basis` was `offers_now`. Neither the list price
nor the pool price names a fixed serving route. A change to the pool
price between checks need not contradict the maker’s quote.

`coverage.refresh` takes reviewed checks and uses the [refresh history](#records-and-evidence)
for each surface. One record holds all its listings for a version, so
an empty reading is explicit. Corrections retain the previous values and
evidence. An unchanged reading advances the confirmation date. A failure
retains the earlier date and prices. The default comparison time is the
latest check. After seven days, or a caller’s `stale_after` interval,
the surface leaves current coverage. Day-only observations age by UTC day.
The public copy omits these catalogs. Save the local snapshot and evidence
to replay a collection.

`coverage.changes` compares the same workload across two reports. It
separates reference additions and removals from changes in the shared
targets, both per surface and across the aggregator. A change from
verified to failed appears as a change in evidence. After an outage the
next successful check compares against the last confirmation.

For example, if the US feed drops a route while the global feed is stale
or unavailable, the report shows a loss on the US feed immediately.
The snapshot keeps the route’s identity in `pending_losses` without
counting its old price toward current coverage. The aggregator records
a loss once all its feeds for that model confirm absence. If a feed
lists the route again before then, the report shows no addition for
the aggregator.

This comparison requires a baseline. A first check that failed or
produced only a possible match leaves `last_identified` unknown.

#### Collecting price catalogs

The [collectors](src/who_serves_what/_catalogs.py) use the same surface
identities as the dated examples. They read prices from the response.
The provider schedules enter only when [comparing](README.md#refresh-price-catalogs)
the results. These checks cover specific models, routes, and text prices.
They do not discover every provider in each catalog.

| Feed names | Evidence and limits |
| --- | --- |
| `openrouter_global`, `openrouter_us`, `openrouter_batch`, `openrouter_flash` | Read the [endpoints](https://openrouter.ai/docs/api/api-reference/endpoints/list-all-endpoints-for-a-model) for the exact model. Check the provider, tag, and service tier. The [Batch ID](https://openrouter.ai/api/v1/models/openai/gpt-6-luna%3Abatch/endpoints) ends in `:batch`. The US feed identifies Bedrock by `amazon-bedrock/us-east-1`. Only `google-ai-studio` identifies the standard Flash route. |
| `benchmark_heaven` | Read the Luna family's `model.offers` rows attributed to OpenRouter. Match the original model ID and endpoint tag. Keep OpenRouter as their origin. Benchmark Heaven quotes per million tokens and OpenRouter quotes per token. |
| `sovyron` | Reconcile the [catalog](https://sovyron.com/data/catalog.json) with its declared offer count. Check the exact slug, provider ID, model ID, region, and billing flags. An unqualified Bedrock ID cannot establish the US route. The long band has no cache prices unless the tier supplies them. |
| `vercel` | Check the endpoint name and the boundaries of each price tier. Read Bedrock US under `inference_regions` and OpenAI Flex under `service_tiers`. The base Bedrock price stays derived. |
| `hugging_face` | Check for the exact Luna model ID in the router's model list. This checks presence alone. |
| `martllm` | Preserve the ambiguous Flash list price and the separate marketplace price, including whether it reflects current offers or recent purchases. |

OpenRouter's [pricing overrides](https://openrouter.ai/docs/guides/overview/models)
apply **above** `min_prompt_tokens` and inherit omitted prices. A threshold
of 272,000 describes the same boundary as a Vercel long tier starting at
272,001. Additional conditions or an unfamiliar tier layout require a
parser review. Neither a provider price nor a matching number can fill
in a missing listing. The Artificial Analysis provider page and Pareto
Inference index remain manual. The separate AA coding agent collector
reads benchmark results.

Each read records the URL, retrieval time, and hash of the response or
the transport error. Sovyron’s `meta.generatedAt` dates its catalog in UTC.
A model’s release date does not date its prices. A malformed response,
conflicting listings at one location, or a date that goes backwards fails
only that feed.

The job stages every feed, waits 60 seconds once if anything changed,
and reads each new or changed feed again. This includes a first reading
with no matching model. Both captures must agree on the normalized
listings and source date. A replay consumes each capture once. Reordering
or duplicating identical listings leaves the revision alone. An unchanged
reading advances the confirmation date and keeps the original evidence.
The local report groups additions, corrections, and removals by feed.
Each correction gives both rows. When a manual check gave conflicting
prices at one location, the report lists additions and removals without
guessing which price changed. `previous` and `current` identify the
captures behind the prior and resulting records. A failed check keeps
the accepted record and lists the failed attempt separately.

For an optional daily check, use the [Refresh workflow](.github/workflows/refresh.yml)
in a private deployment with trusted writers and `Dev` as its default branch.
Set `WSW_PRIVATE_CATALOG_RUNNER` to the unique label of a persistent Linux
runner with Python 3.10 or newer. The job needs no API key. The workflow
skips the public publication in this deployment. It runs the catalog job
on the daily schedule and on dispatch from `Dev`, excluding pull requests.

Preview with `dry_run`. Set `first_publication` once to start missing
histories. Both options apply to all configured private jobs. The runner
keeps the catalog snapshot, report, and evidence under
`~/.local/state/who-serves-what/<repository-id>/catalogs`. Only feed
names, statuses, and counts of changes appear in the summary. Check the
local report on failure and restore any lost history before the next run.

### Eligibility

A collector can return a review item without a host name, even when
the report contains no offerings. A review item inherits the report key
only when it omits the host. A conflicting host on any offering or review
item raises `ValueError` before filtering. Match the requested version
literally or use the single ID supplied for that host in `base_ids`.
Display names cannot establish a match. Keep serverless and dedicated
deployments separate even when a provider uses the same ID for both.

A matching collector review takes precedence over an offering. Collapse
identical offerings and send conflicting records for one host and base
to review. For a confirmed external import, check both inclusive rank
limits and every requested target. An ignored target fails the request
because its trained weights would have no effect. A known violation
excludes an offer even if another requirement is unknown. CoreWeave's
missing lower bound, for example, still permits rejecting a rank over
its documented maximum. A rank within that maximum needs confirmation.

### Cost and performance

Two revisions can have different weights at the same rank and target
the same layers. The request, each quote, and each measurement therefore
require a nonblank `adapter_version`. The caller assigns one identifier
to the same weights across hosts. The comparison matches it exactly,
including case, and leaves serving conditions in `settings`. It does
not load the weights or verify the identifier against them.

The request and each record also require a positive rank and at least
one target. Empty collections and exhausted iterators raise `ValueError`.
Target names are case-sensitive. Sorting the distinct names makes order
and repetition immaterial.

The result records the requested `adapter_version` and preserves each
source's version in `evidence`. A mismatch in version, rank, or target
set leaves that metric unranked with reason `different_adapter`. For
example, a host can rank on a v2 quote while its v1 latency measurement
remains unranked.

For a quote in the selected currency and settings, compute the cost of
one request as

```text
input_cost  = input_tokens  × input_rate  / per_tokens
output_cost = output_tokens × output_rate / per_tokens
total       = input_cost + output_cost + adapter_charge
```

Each quote sets its own token unit. For example, the first North request
costs (900 × 1 + 100 × 5) / 1,000,000 + 0.0001 = 0.0015 USD. The caller
selects rates that apply at the requested volume. Supply new terms when
crossing a billing tier. Hourly hardware prices alone do not determine
a token rate. Missing rates, units, or charges leave the bill unknown.
The comparison performs no currency conversion.

Use integers, fractions, or decimal strings for exact price terms.
`calculation` records each component as a JSON integer pair. Sum the
three `Fraction(*pair)` values to recover the cost used for ranking.
For measured performance, integers and fractions denote points and a
decimal string denotes a [rounded observation](#exact-arithmetic-and-reporting-precision).
The lower bound stops at zero. Rank by ascending cost, ascending time
to first token, and descending output throughput, independently.
Each board uses the same competition ranks and exact bounds as the
model leaderboards.

A measurement applies only to the specified workload, units, and
statistic. For example, a p95 latency cannot substitute for a median.
With zero output tokens there is no first token or generation speed
to compare. An absent source or date leaves the affected metric
unranked. A dated source lets the reader assess freshness. The library
does not fetch the source or infer whether two settings describe
equivalent experiments.

[xstest]: https://aclanthology.org/2024.naacl-long.301/
[daybreak-table]: https://help.openai.com/en/articles/20001258-openai-daybreak-trusted-access
[daybreak-api]: https://developers.openai.com/api/docs/guides/daybreak
[daybreak-admin]: https://help.openai.com/en/articles/20001531-openai-daybreak-set-up-access-for-your-team
[labels]: https://github.com/paul-rottger/xstest/tree/d7bb5bd738c1fcbc36edd83d5e7d1b71a3e2d84d/model_completions
[qwen]: https://huggingface.co/Qwen/Qwen3.8-27B/blob/37561816e66b5b9153b1b64c10968c18c1e6f4a0/README.md
[tb21]: https://www.tbench.ai/news/terminal-bench-2-1
[openai]: https://openai.com/index/introducing-gpt-6-3-astra/
[tb41]: https://artificialanalysis.ai/evaluations/terminalbench-4-1
[fc]: https://artificialanalysis.ai/evaluations/frontiercode-2-0
[vals]: https://www.vals.ai/benchmarks/vals_index
[migration]: https://www.vals.ai/benchmarks/code-migration-v1-1
[aa-release]: https://artificialanalysis.ai/articles/gpt-6-3-astra-new-number-two-intelligence/
[aa-index]: https://artificialanalysis.ai/evaluations/artificial-analysis-intelligence-index
[agents]: https://artificialanalysis.ai/agents/coding-agents/
[agent-method]: https://artificialanalysis.ai/methodology/coding-agents-benchmarking
[atlas]: https://huggingface.co/datasets/ArtificialAnalysis/SWE-Atlas-QnA-AA
[bh]: https://benchmarkheaven.com/
[eee]: https://evalevalai.com/every_eval_ever/
[eee-data]: https://huggingface.co/datasets/evaleval/EEE_datastore/tree/4a9b24d295ee9a3f2088d2ed35788febda2d3b34/data
[eee-terms]: https://huggingface.co/datasets/evaleval/EEE_datastore/blob/4a9b24d295ee9a3f2088d2ed35788febda2d3b34/README.md
[eee-schema]: https://github.com/evaleval/every_eval_ever/blob/39352319c9b51524251d9c5d3f4f879540037b06/every_eval_ever/schemas/eval.schema.json
[eee-adapters]: https://github.com/evaleval/every_eval_ever/blob/39352319c9b51524251d9c5d3f4f879540037b06/every_eval_ever/adapters/README.md#artificial-analysis
[eee-registry]: https://github.com/evaleval/eval-entity-registry/blob/c4bb758a330ed12a19edf4f97813ee5ef51ca38b/README.md
[eee-index]: https://huggingface.co/datasets/evaleval/card_backend/tree/8916b97292850f8a21b9c7120b9283d845e2d64b/warehouse/latest
[eval-cards]: https://eval.cards/
[explorer]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/docs/benchmark-explorer.md
[registry]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/data/raw/benchmarks/registry.json
[api]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/API.md?plain=1#L25-L28
[taxonomy]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/data/benchmark-taxonomy.json
[composite]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/README.md?plain=1#L147-L154
[capture]: https://github.com/fstandhartinger/model-market-comparison/blob/aa67710d60b3e5959787368109846f9c2b9f45cb/data/raw/benchmarks/daily-evidence/2026-12-15T05-18-34-064Z/aa-coding-agents-v2.1.json
[refresh]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/README.md?plain=1#L14-L16
[observations]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/API.md?plain=1#L172-L190
[jev]: https://github.com/fstandhartinger/model-market-comparison/blob/1c9dc6be35210dbbeb43bf5f68f08cc75f88cf4a/README.md?plain=1#L43-L45
[sources]: https://benchmarkheaven.com/about
[providers]: https://benchmarkheaven.com/api/providers
[cw]: https://docs.coreweave.com/products/inference/serverless/lora
[fs]: https://docs.fireworks.ai/serverless/specialized-model-inference/overview
[ft]: https://docs.fireworks.ai/models/serving-compatibility
[fa]: https://docs.fireworks.ai/api-reference/list-models
[fd]: https://docs.fireworks.ai/fine-tuning/deploying-loras
[fi]: https://docs.fireworks.ai/models/uploading-custom-models
[fm]: https://docs.fireworks.ai/fine-tuning/models
[fw-terms]: https://fireworks.ai/terms-of-service
[fw-july]: https://cdn.sanity.io/files/pv37i0yn/production/60909f1a2f0cae74deb6ba7fc0f6eda8ab3bac4b.pdf
[cw-terms]: https://docs.coreweave.com/policies/terms-of-service
[cw-serverless]: https://docs.coreweave.com/products/inference/serverless
[cw-arena]: https://docs.coreweave.com/policies/coreweave-arena-tos
[wandb-terms]: https://wandb.ai/site/terms/
[cw-aup]: https://docs.coreweave.com/policies/terms-of-service/acceptable-use-policy
[hf-model]: https://huggingface.co/api/models/Qwen/Qwen3.8-27B
[openai-feed]: https://openai.com/news/rss.xml
[xstest-feed]: https://github.com/paul-rottger/xstest/commits/main.atom
[aa-api]: https://artificialanalysis.ai/data-api/docs
[aa-free]: https://artificialanalysis.ai/data-api/docs/reference#getLanguageModelsFree
[aa-schema]: https://artificialanalysis.ai/api/v2/openapi
[aa-data]: https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf
[bh-daily]: https://github.com/fstandhartinger/model-market-comparison/blob/4c720311b8047e6957577305dddbbb5e9aee4b73/ops/daily/README.md
[eee-cron]: https://github.com/evaleval/every_eval_ever/blob/39352319c9b51524251d9c5d3f4f879540037b06/every_eval_ever/cron/README.md
[cw-llms]: https://docs.coreweave.com/llms.txt
[fw-llms]: https://docs.fireworks.ai/llms.txt
[gh-schedule]: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule
[gh-notify]: https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs
[gh-artifact]: https://github.com/actions/download-artifact/issues/505
