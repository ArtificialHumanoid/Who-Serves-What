# Who-Serves-What design

## Table of contents

- [Task names](#task-names)
  - [Assigning benchmarks to tasks](#assigning-benchmarks-to-tasks)
- [Comparison scopes](#comparison-scopes)
- [Selection](#selection)
- [Exact arithmetic and reporting precision](#exact-arithmetic-and-reporting-precision)
- [Score sources](#score-sources)
  - [Source register](#source-register)
  - [Two settings to check before reusing scores](#two-settings-to-check-before-reusing-scores)
- [Measured outcomes](#measured-outcomes)
  - [Ranking rounded percentages](#ranking-rounded-percentages)
  - [Counting XSTest responses](#counting-xstest-responses)
- [Comparison with Benchmark Heaven and Every Eval Ever](#comparison-with-benchmark-heaven-and-every-eval-ever)
  - [Naming](#naming)
    - [Where the sources overlap](#where-the-sources-overlap)
  - [Collection and attribution](#collection-and-attribution)
    - [Checking the agent scores](#checking-the-agent-scores)
- [Host sources](#host-sources)
- [Automated refreshes](#automated-refreshes)
  - [Records and evidence](#records-and-evidence)
  - [Accepting a change](#accepting-a-change)
  - [Changes left to a maintainer](#changes-left-to-a-maintainer)
  - [Failures and stale sources](#failures-and-stale-sources)
  - [Tracking by source](#tracking-by-source)
  - [Publication](#publication)
  - [Operating the workflow](#operating-the-workflow)
  - [Published tables](#published-tables)
  - [Newer benchmark versions and models](#newer-benchmark-versions-and-models)
  - [Artificial Analysis scores](#artificial-analysis-scores)
  - [Refreshes at Benchmark Heaven and Every Eval Ever](#refreshes-at-benchmark-heaven-and-every-eval-ever)
    - [How a run works](#how-a-run-works)
    - [How sources are tracked](#how-sources-are-tracked)
  - [Work that remains](#work-that-remains)
- [Provider comparisons](#provider-comparisons)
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

## Selection

An `Evaluation` records a `task` in the `model` and `agent` views or a
`scope` in the `index` view. It retains the supplied spelling.
[`rankings.py`](src/who_serves_what/rankings.py) resolves full names and
shorthands separately for tasks and scopes. Lookup is case-sensitive.
Custom names keep their exact spelling. Catalog iteration, JSON output,
and leaderboards use one key for each pair of spellings.

Within one view, apply all supplied filters together. Task (scope for
indices), benchmark, and version are independently optional. Omitting a
filter or passing `None` includes every value of that field. A version
such as `"2.1"` can occur in multiple suites. Each match keeps its own
source, scoring rules, and participants.

The three queries share this selection rule.

- `catalog` groups the matches by task or scope, then benchmark, and lists
  the versions in source order. An empty selection returns `{}`.
- `leaderboards` returns a list of independent rankings in source order.
  An empty selection returns `[]`. Omitting a version includes all matching
  editions, regardless of their publication dates.
- `leaderboard` requires exactly one match. When several match, the error
  names a field that can narrow the selection. For a reproducible choice,
  supply all three filters and retain the source and settings.

Reject duplicate matches for the same view, task or scope, benchmark, and
version, even when the entries use different spellings. Host and deployment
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
Keep the exact release, provider, product, tier, safeguards, and other
settings with each observation. Leave unreported fields unknown. A link
to the [access rules tracked in #3](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/3)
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

The [automated refresh](#automated-refreshes) reads the two host catalogs daily
and the published tables on demand. It records the evidence for each row, score,
and count.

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

## Automated refreshes

[`refresh.run`](src/who_serves_what/refresh.py) begins
[issue #5](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/5).
It collects the chosen sources, compares each with the last accepted
snapshot, and returns the next snapshot, a report, and the pages it read.
It writes nothing. Storing and publishing are separate steps, so every
run is a dry run until its result is saved.

The [refresh workflow](.github/workflows/refresh.yml) runs it daily and on
demand for the CoreWeave and Fireworks catalogs. A new reading of the [published
tables](#published-tables) behind the bundled results is accepted only when
somebody calls `refresh.run` with their names. The
[weekly check](#newer-benchmark-versions-and-models) reads the same tables and
compares them with the shipped reading. A collector for [AA’s coding
agent board](#artificial-analysis-scores) runs with the caller’s key and stays
out of the published copy.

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
| Index score | View, scope, index, version, AA’s row ID or the captured agent setup | `derived` |
| Score in a vendor’s table | View, task or scope, benchmark, version, column heading | `self-reported` |
| Count of labels | Task, benchmark, version, request category, outcome, file | `measured` |

`self-reported` marks a table that the vendor of one of its models published,
whoever ran the tests. Fireworks does not name the bases that accept an
imported adapter on dedicated GPUs, so the collector
[infers them](#host-sources) from its training table.

An offering quotes each table row with a cell that holds only its base ID, on
the page that lists the bases for its deployment type. That page is
CoreWeave’s guide, Fireworks’ serverless guide, or Fireworks’ training page.
`verified_fields` lists the values that the row states. What another passage
states has no quote, and [Accepting a change](#accepting-a-change) lists it by
source. The pages are named under `sources`, and `health` holds the address
and the hash of each page that the latest confirming run read. This entry
comes from the run of December 23, 2026.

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
5. Collect again after `recheck_after` seconds. The second read has to
   show the same additions, corrections, and absences, and the same date for
   each published table. The workflow waits 60 seconds.
6. Accept the staged changes. A row that only the second read shows waits
   for the next run.

If this package now describes a comparison differently, or gives a record
another basis or formula, the run stores the new words after a second read. It
ends as `updated` and lists no row. The new address of a source counts only for
a [published table](#published-tables).

For an offer, step 2 shares with the collector only the splitting of a page
into lines and the leaving out of code samples. It splits each quoted row into
cells and looks for the base ID and every checked value in one row, which
catches a value taken from another base’s row or from another page. It cannot
tell which column a value came from, or which table of the page a row belongs
to. Both rest on the collector and its tests. A review item has no checked
field. Its evidence is each row with its base ID in a cell, and a base that
only an API lists has none. Review items are published like offers, to tell
readers that an offer is unsettled. They do not hold their source or raise an
alert. The `review` list of a report is separate and names what waits for a
maintainer.

For a cell of a web page or a count of labels, step 2 uses the collector’s own
parser. It confirms that the recorded page gives the quote at that place, and
that the place is in the record’s own column or category. That the parser reads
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

An offer whose targets or API flag no longer settle it is withdrawn, and a
review item takes its place. If a host moves a row to another page, the offer
is recorded as withdrawn.

A collector reads its table from one named section, which includes the
sub-headings. If a host divides the table with one, or adds another table to
the section, the collector finds two tables where it expects one, and the
source fails. A base that is listed only in another section or on another
page is not reported.

| Source | Checked against the quoted row or number | Left to the collector’s tests |
| --- | --- | --- |
| CoreWeave serverless | Base ID, maximum rank | Upload requirements, which the guide states in prose |
| Fireworks serverless | Base ID, display name, adapters loaded at once | Rank limits, which combine the table with the import rule. Targets, which come from a second table |
| Fireworks dedicated | Base ID, display name | Rank limits, which the import rules state in prose |
| AA scores | Each score and each input of an index | AA’s row ID, the benchmark and its version, and the names of the model release and agent setup |
| Published tables | Each score and its column, each count with its total and its category, and each input of the captured index | The benchmark that a row measures and its version, the agent setup that a place in the capture belongs to, and the date |

That a host accepts adapters trained elsewhere comes from sentences in its
guides. The collector requires those sentences, and the record does not quote
them.

### Changes left to a maintainer

| Reason | Raised when |
| --- | --- |
| `new_edition`, `retired_edition` | A benchmark or index version appears or disappears |
| `relabelled` | A score keeps its row ID and changes its model release or agent setup, also when it returns after an absence |
| `identity_changed` | A score with the names of a row that left, in this run or an earlier one, appears under another ID |
| `still_named` | An offer leaves the result, the collector read no table row for its base, and the page still names the base |
| `mass_withdrawal` | More than ten of a source’s records, or more than half of them, disappear in one run |
| `derived_mismatch` | AA’s index differs from the mean of its components by more than rounding allows |
| `unassigned_benchmark` | The collector has no task for a component benchmark |
| `unidentified_model`, `ambiguous_labels` | A row has no model name, or two rows share their names |

Each item’s `id` is a hash of its source and its content. Passing the
`id` in `approved` accepts that item alone. Until every item of a source
is approved, the source keeps its last accepted data, and the summary
lists what it proposes.

- The first six reasons describe a change to the accepted data. Their
  `id` also covers the accepted state that the change departs from, so the
  same change at a later date needs a new approval.
- The last four describe the source as it stands, and the `id` lasts while
  the description does. A `derived_mismatch` names the row, its index, and
  its components. `ambiguous_labels` names the rows that share the names.
- An approved edition covers the edition and not the rows it brings. Those
  are checked like any other addition, against the capture and a second
  read. Scores of a new edition keep arriving, and an approval tied to
  them would lapse before a maintainer could give it.

A host’s base ID is what a caller sends to it, so the ID alone identifies
an offer. A renamed ID is one removal and one addition, and a new display
name is a correction. The exception is a serverless offer on Fireworks, whose
targets are found by that name in a second table. A name that changes on only
one of the two pages withdraws the offer, and a review item takes its place
until the pages agree. None of these changes waits by itself. The old ID of a
renamed base counts as a loss, so the limits on losses and `still_named` apply
to it.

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

A harness version that changes on the same row counts as a correction.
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

A run on December 23, 2026, gave this list, with the counts of the shipped
reading for the last four.

| Source | Refreshed | Covers | Leaves out |
| --- | --- | --- | --- |
| [CoreWeave’s serverless LoRA guide][cw] | Daily | 5 serverless offers | Dedicated deployments, and any base that the guide lists only outside its table of supported bases |
| [Fireworks’ LoRA documentation][fs] | Daily | 36 dedicated offers, 3 serverless offers, and 4 unsettled bases | Any base that the documentation lists only outside the tables of its serverless guide and its training page. The daily run has no key, so it does not ask the List Models API |
| [AA’s coding agent board][aa-api] | On demand, because the API needs a key and AA’s terms keep its scores out of the published copy | Nothing until a run with a key | AA’s other boards, and any change of method that keeps the version name |
| [Qwen3.8-27B model card][qwen] | On demand, because the table belongs to a dated release and its last reading ships with the package. This also holds for the next three | 1 comparison with 5 results | The card’s other benchmarks |
| [OpenAI’s launch table for GPT-6.3 Astra][openai] | On demand | 4 comparisons with 16 results | The table’s five other benchmarks and its costs |
| [Benchmark Heaven’s capture of AA’s coding agent board][capture] | On demand | 4 comparisons with 16 results | 74 of the 78 agent setups in the capture |
| [Human labels of XSTest answers][labels] | On demand | 2 comparisons with 8 results | The file with GPT-4’s answers, and in the other four files refusals of harmless prompts, answers to harmful ones, and partial refusals |

**Frequency.** `refreshed` is the intended frequency. Unless a caller names
sources, `refresh.run` collects those called `daily`. The workflow names none,
so this declaration decides what the scheduled run reads. How often a source
was confirmed in fact comes from its runs. `health` keeps the time and the
outcome of the latest 30, and for each run since when the source had been
unconfirmed. `runs` gives how many were recorded, how many confirmed the source,
how many of those changed it, and the longest time without a confirmation. A run
confirms a source when it reads the source and accepts what it found, changed or
not. A gap counts in full even if it began before the first recorded run. A
source that has never been confirmed waits since its first run. A scheduled run
that never started, or that ended before it published, has no entry and shows as
a longer gap. The time since the last run is not counted, so compare
`confirmed_at` with today’s date.

**Coverage.** `covers` counts the accepted records, so a withdrawn offer or a
retired edition no longer counts. A base that is unsettled for both deployment
types counts once. `leaves_out` is a sentence in the code, and a maintainer
has to keep it true. A collector without an entry fails the tests. A source
that this version does not know is listed by its name, without counts.

**Manual steps.** A daily source leaves two: decide on the changes that a run
holds, and adapt the collector when the source changes its format. A run of AA’s
board also has to be started with a key. For a published table, a maintainer
also reads what the [weekly check](#newer-benchmark-versions-and-models) lists,
chooses what to take from a newer table, starts each run, and commits the
reading that it accepts. Nobody types a score or a count.

Prices and measurements for [provider comparisons](#provider-comparisons) come
from the caller and have no entry.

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

`refresh.save` stores the pages a run read under their hashes. It replaces
each file in one step and writes the snapshot last, so a write that fails
leaves the earlier snapshot in place. The workflow does not keep the
pages, because both hosts’ terms restrict copying their content
([Fireworks][fw-terms], [CoreWeave][cw-aup]). A run reads the Markdown
pages that each documentation site lists for automated readers
([CoreWeave][cw-llms], [Fireworks][fw-llms]). It reads six pages, and it
reads a source’s pages once more when that source changed. The published
snapshot quotes only the rows that name a base and links to their pages.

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
- **Time limits.** A read waits up to 20 seconds for each part of a response,
  so a host that keeps sending slowly holds up the whole run. The collecting
  step stops after 12 minutes, the read-back after 20, and the two steps that
  read or write the `snapshots` branch after 2. A step that reaches its limit
  fails the run. If GitHub cancels a job instead, for example because its
  runner stalled, the run ends as cancelled, and a notice for failed runs only
  does not cover it.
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
- **Withheld sources.** The published copy is the next run’s accepted
  state. A withheld source would start over in every scheduled run, so
  the workflow collects none.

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
The captured index has to equal the mean of its components within rounding.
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

### Newer benchmark versions and models

A [workflow](.github/workflows/watch.yml) looks for what the bundled comparisons
lack, every Monday at 01:13 UTC and on demand.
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
| Not read | How many records could not be read whole, by source and reason, and how many went beyond the 500 that a run reads one by one. Each table that could not be read | Yes, except for a table whose page or date could not be fetched |

A run also fails if the last commit that was read is gone from the store’s
history, because records can then be missing. A scheduled run fails if no record
was added or changed since the last run. The lists change nothing. A maintainer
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
uploads of that week showed before the edit still counts.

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

AA documents an [API][aa-api] for its coding agent board. The collector
reads `GET /api/v2/language/agents/coding` with the caller’s own key, which
has to be a Pro or Commercial key. The project has no key, so the collector
has run only against simulated responses in the documented format.

AA’s [Data Platform Terms][aa-data], version 1.1 of August 19, 2026,
license the API’s data for internal use and restrict republishing it.
`refresh.publication` therefore withholds these records, and the workflow
does not collect them. Publishing them from this project requires AA’s
written consent.

The collector takes the index version from `coding_agent_index_version`
and each component’s edition from its name, such as `Terminal-Bench 4.1`.
A component without a version in its name takes the index version. The
row schema documents scores from 0 to 100, while the endpoint’s
description mentions a scale from 0 to 1. The collector expects 0 to 100.
It rejects a board whose scores all lie at or below 1, and it sends an
index that disagrees with its components to review.

### Refreshes at Benchmark Heaven and Every Eval Ever

The two tables below describe Benchmark Heaven by its [daily runbook][bh-daily]
and code of December 23, 2026, and Every Eval Ever by its [ingestion
guide][eee-cron] and code of December 18, 2026, its latest on December 23. In
all three columns, a collector is the program that reads one source. Every Eval
Ever calls it an adapter, which has nothing to do with a LoRA adapter.

#### How a run works

| | Benchmark Heaven | Every Eval Ever | Who-Serves-What |
| --- | --- | --- | --- |
| Schedule | Daily at 05:17 UTC, with a dry-run option. A price watch can start another run that reads prices only | Daily at 03:17 UTC, and on demand for one source or all, with a dry-run option. Each source is due daily or weekly | Daily at 06:23 UTC and on demand. Pull requests and library calls are dry runs. A [weekly check](#newer-benchmark-versions-and-models) publishes nothing |
| Sources | The benchmark boards and vendor reports in its registry, DesignArena’s boards, Epoch’s capability scores, usage statistics from OpenRouter and Chutes, OpenRouter’s table of its providers’ data policies, and prices from OpenRouter and 16 provider catalogs | 28 scheduled collectors for leaderboards and other published results. It lists no provider’s offers | The LoRA documentation of two hosts. A library call can also read four published tables, and AA’s board with a key. The weekly check reads those tables and Every Eval Ever’s records |
| Evidence | Captured response bodies, each with its address, time, and hash. Each observation adds its dates and its [location in the source][observations] | Captured responses, each with its address, size, and hash, in a private dataset. For a source already hosted at a fixed revision, only the address and the revision. A public record names its source, the retrieval time, and the run that added it | The address, time, hash, location, and quoted row, cell, number, or count in each record. Only a private run stores the pages |
| Checking a value | A program compares every number from its main sources, such as OpenRouter and AA’s coding agent board, with the captured body. A producer model and a critic model from another family review the collector of each main source with one or two example rows, each changed score of the other boards in the registry, and each vendor claim. If the review gives no usable answer, the program’s check suffices for a main source. Prices from the provider catalogs and Epoch’s scores get neither check in the repository’s code | A validator checks the format, and that each score lies within the range given for its metric. A few collectors also check a score against the source’s own counts, outputs, or logs. No step for all sources compares a score with the captured response | Every quoted location is read again in the captured page, and a second read has to agree. No model takes part |
| Reordered tables | Unique identities survive reordering. A missing identity fails unless a reviewed record withdraws it, and a duplicate fails unless its rows are unchanged | The order of a list does not matter when a record is compared with earlier ones. A record that stores its rank counts as new when the rank changes. Two records in one run that differ only in ID and retrieval time fail it | Unique identities survive reordering, and duplicates fail. A row that a host or AA’s board no longer lists counts as withdrawn after a second read. A published table that lacks a described row fails |
| Withdrawn offers | An offer at OpenRouter is dated when still absent after a 60-second re-check. The run fails if OpenRouter loses more than 10 models or 2%, whichever is larger, or more than 5% of the endpoints. Retirements announced in advance do not count. Most collectors of a provider’s own catalog drop a missing model without a date, and keep the earlier copy if more than half of its models are missing | Does not collect offers | Dated when a second read after 60 seconds agrees. The source waits for a maintainer if it loses more than 10 offers, or more than half of them, or if no row for a lost base was read and its page still names it |
| Withdrawn scores | Require review, apart from a small fall in the number of AA’s results. The earlier value stays on record, and an estimate made from it is marked as no longer published | The record stays and is not marked | For AA’s board, dated when a second read agrees, with the same limits on losses. A published table fails, and its accepted scores stay |
| Changed scores | The new observation replaces the earlier one, after a review unless it comes from a main source. A dated copy of every accepted state of the scores is kept | A new record beside the earlier one, which stays | The record takes the new value, and `history` keeps the earlier one with its evidence |
| Version and method changes | Require review | No check covers all sources. AA’s index had version 5 in the run of December 18 and 5.1 in that of December 19, and both were published under the same name. A few collectors stop when a definition or a task set changes, and most of those are switched off. Of the scheduled ones, Terminal-Bench-Science’s accepts only release 0.1, and LM Harmony’s leaves out a task that it does not know and reports it | A new version on AA’s board waits for a maintainer’s approval, which names the edition and the accepted state it replaces. A published table whose row names another version fails until a maintainer describes it. The weekly check lists newer versions that Every Eval Ever’s records name. A change of method that keeps the version name goes unnoticed |
| Failures | The candidate is quarantined and the accepted observation keeps its date. The run stops if OpenRouter’s models and prices or DesignArena’s boards cannot be read or are rejected, or if AA’s coding agent board cannot be read. If only the usage statistics are rejected, the run keeps their earlier copy and continues. The first failed run posts to an internal board, and a message follows the second in a row unless an automatic repair is under way | Each collector fails alone, and the workflow fails with it. A collector that accounts for every row it dropped publishes the others | The source keeps its accepted data and dates. The run fails on the first alert |
| Publication | A pass is bound to the dataset’s hash and commit, and the deployment is checked against the expected dataset | Valid records go straight to the public dataset. A bad batch is corrected afterwards, and each record names its run for that purpose | The revision is the hash of the data, and the checksum identifies the copy. The workflow reads the published file back at two addresses and requires both |

Both other projects cover far more sources. Benchmark Heaven has models review
the collectors of its main sources and every changed score of the other boards
in its registry. Every Eval Ever takes in results from many publishers in one
format and publishes them unattended. This project covers two hosts with checks
that need no model, and its published snapshot quotes the table row behind every
offer.

#### How sources are tracked

[Tracking by source](#tracking-by-source) describes this project’s column.

| | Benchmark Heaven | Every Eval Ever | Who-Serves-What |
| --- | --- | --- | --- |
| What is listed | 320 registry entries, one for each measure that a publisher reports for a version of a benchmark, so a score and its cost have separate entries. The prices from OpenRouter and the 16 provider catalogs, the usage statistics from OpenRouter and Chutes, OpenRouter’s table of data policies, DesignArena’s boards, and Epoch’s capability scores have collectors and no entry | 53 collectors. A test fails if one is missing | Seven sources, four of them published tables. A test fails if a collector is missing |
| Intended frequency | One run for all sources is scheduled each day. The committed outcomes show a second full run on each day from December 17 to 21. The collection plan marks 113 entries as daily and 68 as manual snapshots, and the report on health repeats this. Each entry says whether its publisher states a schedule, which most do not, and recommends in words when to check | Each collector is declared daily or weekly, and the scheduler reads the declaration. Of the 28 scheduled ones, 22 are daily and 6 weekly. A source can be skipped while its version is unchanged | Each source is declared daily or on demand, and the daily run reads the declaration |
| Actual frequency | For a benchmark source, the last good run, the start and length of a series of failures, and the number of runs. For a provider catalog, the last good day and the start of a series of failures. A source that has failed for three days or more is reported with the days since its last good data. The time between refreshes is not calculated | A report of every run with its date and outcome, and the date and status of the last run. The time between refreshes is not calculated | The time and outcome of the latest 30 runs, and the longest time without a confirmation |
| Coverage | A row for each entry in every run, with the way it is collected, the outcome, the reason, and the number and dates of its observations. An entry that no run checked appears as such | The number of records produced, unchanged, and uploaded for each run, with the model and path of each unchanged or uploaded record. When a collector drops or excludes rows, also their number, that of all source rows, and examples of the reasons for the drops | The number of offers by deployment type and of results by comparison, with a sentence on what is left out |
| Manual steps | 138 entries have a collector that can bring new scores. On each day from December 17 to 23, 88 to 90 of them kept their earlier scores after a failure. For 105 others, vendor reports and OpenRouter’s boards, the run compares the source with the accepted copy, and a change waits for a review. 60 are collected or reviewed by hand, 8 are readable only in a browser, and 9 are frozen or special cases. Every entry has instructions for collecting it. From AWS Bedrock, Azure, and Google Vertex AI, the run takes only the prices of models that somebody entered, so a new model is added by hand. So are details such as a provider’s country | 25 collectors are switched off, each with a reason, such as a frozen source or a file that somebody has to supply | A list of steps for each source, and a reason for each source that is not daily |
| Where to read it | The registry and the outcomes of each published run for the benchmark sources are in the repository, with the scripts that compute the reports on health and coverage from them. For a provider catalog, the repository holds the accepted copy with its date, and no record of failures. The job’s own reports stay on its server | The schedule and the reasons are in the code. The state of each collector and the reports of its runs are in the private dataset. Workflow runs and the messages of the dataset’s commits are public | `refresh.inventory` with the published snapshot, and the summary of each run |

Benchmark Heaven gives the fullest account of one run, because every registry
entry has a row in it. Every Eval Ever is the only one that refreshes some
sources daily and others weekly.

This project publishes its record of runs in the snapshot, and Benchmark Heaven
commits the outcomes for its benchmark sources to its repository. A reader can
therefore work out from public files how often such a source was confirmed. Every
Eval Ever’s reports are private, but its public workflow runs show how each
collector ended.

This project’s inventory is short. It holds two daily sources, AA’s board, whose
record stays out of the published snapshot, and four published tables. A [weekly
check](#newer-benchmark-versions-and-models) of Every Eval Ever’s records looks
for newer versions of their benchmarks.

### Work that remains

- The [weekly check](#newer-benchmark-versions-and-models) compares the
  [published tables](#published-tables) with the shipped reading and ships
  nothing. A maintainer calls `refresh.run` with their names and commits the
  result. AA’s board needs a key and AA’s consent before any automated
  publication.
- The collector for AA’s board has not run against the live API.
- An alert is a failed workflow run. No issue or message is opened, and
  nothing outside GitHub notices a schedule that stopped.
- The evidence check does not establish which table of a page a quoted
  row belongs to. For a score, it compares the number and not the row ID or
  the benchmark beside it.
- Rank rules, Fireworks’ targets, CoreWeave’s upload requirements, and the
  sentences by which a host accepts adapters trained elsewhere have no quote
  and are not compared with the captured page. When only such a rule changes,
  both revisions of an offer quote the same row.
- A base that a host lists only in another section, or on another page, than
  the one its collector reads is not reported.
- A row that leaves AA’s board is withdrawn without review, and the collector
  does not read AA’s methodology page for a change of method.
- The two hosts and AA’s board state no date for their page or data, so their
  records carry only the retrieval time.
- The [weekly check](#newer-benchmark-versions-and-models) finds newer versions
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
[cw-aup]: https://docs.coreweave.com/policies/terms-of-service/acceptable-use-policy
[hf-model]: https://huggingface.co/api/models/Qwen/Qwen3.8-27B
[openai-feed]: https://openai.com/news/rss.xml
[xstest-feed]: https://github.com/paul-rottger/xstest/commits/main.atom
[aa-api]: https://artificialanalysis.ai/data-api/docs
[aa-data]: https://artificialanalysiscdn.com/legal/ProDataPlatformTerms.pdf
[bh-daily]: https://github.com/fstandhartinger/model-market-comparison/blob/4c720311b8047e6957577305dddbbb5e9aee4b73/ops/daily/README.md
[eee-cron]: https://github.com/evaleval/every_eval_ever/blob/39352319c9b51524251d9c5d3f4f879540037b06/every_eval_ever/cron/README.md
[cw-llms]: https://docs.coreweave.com/llms.txt
[fw-llms]: https://docs.fireworks.ai/llms.txt
[gh-schedule]: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule
[gh-notify]: https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs
[gh-artifact]: https://github.com/actions/download-artifact/issues/505
