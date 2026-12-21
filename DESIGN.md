# Who-Serves-What design

## Table of contents

- [Task names](#task-names)
  - [Assigning benchmarks to tasks](#assigning-benchmarks-to-tasks)
- [Comparison scopes](#comparison-scopes)
- [Selection](#selection)
- [Score sources](#score-sources)
  - [Source register](#source-register)
  - [Two settings to check before reusing scores](#two-settings-to-check-before-reusing-scores)
- [Comparison with Benchmark Heaven](#comparison-with-benchmark-heaven)
  - [Naming](#naming)
    - [Where the sources overlap](#where-the-sources-overlap)
  - [Collection and attribution](#collection-and-attribution)
    - [Checking the agent scores](#checking-the-agent-scores)
- [Host sources](#host-sources)

## Task names

A task describes the work someone wants done. Specify the input, the
acceptable output or change, and what counts as success. For example, if
a team wants a Python program ported to Rust, the port must preserve the
behavior the team relies on. That requirement survives a change of test suite.

[Issue #1](https://github.com/ArtificialHumanoid/Who-Serves-What/issues/1)
described four kinds of work and requested a choice of benchmarks for each.
The [original task table](https://github.com/ArtificialHumanoid/Who-Serves-What/blob/7ebf57c587912c55fc23a818c30f892028370527/README.md#L55-L62)
paired the project's descriptions with short Python keys. Those descriptions
became the full names. Both spellings come from Who-Serves-What.

| Full name | What the user needs | Why this shorthand |
| --- | --- | --- |
| Complete terminal tasks | Given a shell and instructions, leave the system in the requested state. | `terminal` names the working environment. |
| Produce a mergeable change | Given a repository and a change request, submit a patch that meets the request and the project's acceptance criteria. | `patches` names the changes submitted for review. |
| Preserve behavior across languages | Given a program and a target language, deliver a port that preserves the required behavior. | `migration` names the move between languages. |
| Explain an existing codebase | Given a repository and a question, answer it accurately using evidence from the code. | `codebase-qa` combines the subject with QA for *question answering*. |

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
changes, inspect the `patches` results in the `agent` view.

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

## Score sources

The [bundled evaluations](src/who_serves_what/_benchmarks.py) contain
37 scores in nine comparisons. The package reads these snapshots offline.
All scores in an `Evaluation` share one source URL and one publication
or capture date.

A primary source depends on the claim. Users specify the work. The
benchmark author defines the test cases and scoring rules. The
evaluator can substantiate a particular run. A model vendor’s
table records the comparison the vendor published. For example, Vals AI
publishes two different scores for the same model on Code Migration 1.1.

### Source register

Checked December 20, 2026. The middle column gives the dates recorded
in the package, all in 2026.

| View, task or scope, and benchmark | Source used | More direct evidence for these scores |
| --- | --- | --- |
| Model · `terminal` · Terminal-Bench 2.1 | [Qwen3.8-27B model card][qwen], Nov 7 | Keep the pinned card for Qwen’s five-model Terminus comparison. [Terminal-Bench][tb21] defines the suite. No independent record of these five runs was verified. |
| Model · `terminal` · Terminal-Bench 4.1 | [OpenAI launch table][openai], Dec 11 | [AA’s model board][tb41] documents its own mini-swe-agent runs. Its scores differ from the launch table. Keep the two comparisons separate. |
| Model · `patches` · FrontierCode-AA 2.0 | [OpenAI launch table][openai], Dec 11 | [AA’s Stirrup results][fc] match all four scores at one decimal place. AA is the direct source for this implementation of Cognition’s benchmark. |
| Model · `migration` · Code Migration 1.1 | [OpenAI launch table][openai], Dec 11 | All four scores match the Code Migration column in [Vals Index 2.3][vals] at one decimal place. Use that column to check the subset. |
| Index · `general` · AA Intelligence Index 5.0.2 | [OpenAI launch table][openai], Dec 11 | [AA’s launch-day analysis][aa-release] corroborates Astra’s 64 points. Keep the dated table for the four values at their published precision. [AA’s current board][aa-index] moved to 5.1 and changed the component tests. |
| Agent · `terminal` · Terminal-Bench 4.1 | [AA coding agent results][agents], Dec 15 | AA publishes each agent’s results. Its [methodology][agent-method] explains when it regraded saved outputs with the 4.1 verifiers. |
| Agent · `patches` · FrontierCode-AA 2.0 | [AA coding agent results][agents], Dec 15 | AA ran the complete agents. Cognition supplies the tasks and checks. A model’s score under Stirrup describes a different setup. |
| Agent · `codebase-qa` · SWE-Atlas-QnA-AA | [AA coding agent results][agents], Dec 15 | AA publishes the agent results and its [adaptation of Scale AI’s grading][atlas]. `2026-12-15` identifies our capture of the board. |
| Index · `coding` · AA Coding Agent Index 2.1 | [AA coding agent results][agents], Dec 15 | AA publishes the index and its [equal weighting][agent-method]. Use the published value. Averaging rounded component scores can change the last digit. |

### Two settings to check before reusing scores

- **Terminal-Bench 4.1.** The package pairs OpenAI’s 67.3% for GPT-6.3 Astra
  with settings describing AA’s mini-swe-agent protocol. [AA’s model
  results][tb41] give 66.16% for Astra (Max). The [launch table][openai]
  alone cannot establish which harness produced the 67.3%.
- **Code Migration 1.1.** The package’s settings omit the subset.
  [Vals Index 2.3][vals] scores 50 of 120 command-line tasks and all 10
  COBOL tasks, weighted 75% and 25% respectively. Astra scores 89.6%
  there and 91.83% on the [full benchmark][migration].

When refreshing a row, check the model release, agent or harness, effort,
benchmark version, task subset, scoring rule, and units. Record the URL
and date of the table actually used. If settings differ, keep the results
in separate comparisons. A matching rounded value alone cannot establish
that two publishers used the same run.

## Comparison with Benchmark Heaven

### Naming

Who-Serves-What groups benchmarks by the work a caller names.
`Complete terminal tasks` and `terminal` select the same task across
versions and views. [Benchmark Heaven’s explorer][explorer] starts with
a benchmark version and an evaluation group. Groups distinguish
configurations such as harnesses and test splits.

For example, the [December 20, 2026 registry][registry] lists
**Terminal-Bench v2.1 (AA)** under the family `aa-terminal-bench`.
The [score API][observations] accepts `aa-terminal-bench::2.1` as the
`benchmark_id`. The [registry API][api] lists exact IDs for each version.
A family name alone cannot select a version. The
registry assigns this entry to Agentic, while the [comparison table][taxonomy]
groups it under Coding. Neither category uniquely identifies the work.

#### Where the sources overlap

The table maps our task and scope shorthands to identifiers and sources
among the registry’s 320 entries.

| Our shorthand | Benchmark Heaven’s source and identifier | What carries over |
| --- | --- | --- |
| `terminal` | AA’s `aa-terminal-bench::2.1`, the Terminal-Bench project’s `terminal-bench::4.0`, and separate vendor entries | Neither ID identifies Qwen’s table or OpenAI’s 4.1 comparison. AA’s 4.1 agent scores appear in the index capture below. |
| `patches` | Cognition’s `frontiercode::1.1` | Both evaluate mergeability. The edition differs from FrontierCode-AA 2.0. |
| `migration` | Vals AI’s `vals-index-code-migration::2` and `vals-code-migration::snapshot-2026-09-22` | Benchmark Heaven distinguishes the index subset from the standalone board. These IDs identify earlier publications. |
| `codebase-qa` | Scale AI’s `swe-atlas-qna::snapshot-2026-09-15` | AA uses the same 124 questions with [revised grading criteria][agent-method]. Use the AA capture for its agent scores. |
| `general` | [Benchmark Heaven’s Composite][composite] combines AA Coding Agent, two Epoch ECI scores, and two DesignArena scores. | This is a different aggregate. The registry has no AA Intelligence Index 5.0.2 score entry. |
| `coding` | AA’s `aa-coding-agent-index::2.1` | Both projects draw on the same AA board. The index and its three agent components can be checked together. |

In Benchmark Heaven’s [December 15 AA capture][capture],
`terminal-bench-v4` denotes Terminal-Bench 4.1,
`frontiercode-v2.0` denotes FrontierCode-AA 2.0, and `swe-atlas-qna`
denotes AA’s adjusted evaluation of codebase questions.

### Collection and attribution

Who-Serves-What maintainers manually select scores from published tables
and enter them in [`_benchmarks.py`](src/who_serves_what/_benchmarks.py)
along with the source URL and date. For custom evaluations, callers
supply the scores and both source fields.

The [ranking functions](src/who_serves_what/rankings.py) compute positions
and copy `source_url` and `source_date` from each evaluation to its
leaderboard without fetching the source, verifying the attribution, or
saving a record of the run. The [host collectors](#host-sources) check
adapter support separately.

Benchmark Heaven [stages daily updates][refresh]. Its [observation API][observations]
distinguishes measured, self-reported, and derived scores. Each observation
records the source URL, dates, hash, and location within the source.

Benchmark Heaven’s role varies by dataset. It produces [JevBench][jev]
itself. It [retired its legacy AA API feed][observations] on December 1,
2026, and continues to collect [AA’s Coding Agent Index directly and the
separate Agentic Index via OpenRouter][sources].

#### Checking the agent scores

Benchmark Heaven’s [December 15 AA capture][capture] preserves 78 agent
configurations. We selected four from [AA’s board][agents]. Match the
model, effort, fallback setting, and harness before comparing. Multiply
each fraction by 100 and round to two decimals. All 12 component scores
and four index values in our bundle match. For example, Codex with
GPT-6.3 Astra (Max) scores 66.16% on terminal tasks and 55.29 index points.

Benchmark Heaven provides a dated copy that remains useful when the live
board changes. The two records describe the same AA measurements, so
agreement checks the transcription without adding an independent trial.

## Host sources

The host collectors check adapter support independently of scores.
[Benchmark Heaven’s provider list][providers] includes both CoreWeave and
Fireworks through OpenRouter. An offer establishes a route to a base model.
Accepting an externally trained adapter requires additional evidence.

| Collector | Source used | More direct evidence |
| --- | --- | --- |
| [CoreWeave serverless](src/who_serves_what/coreweave.py) | [CoreWeave’s import guide][cw] gives base IDs, maximum ranks, and upload requirements. | This is first-party evidence for the documented limits. A deployment test would establish whether a specific adapter works. |
| [Fireworks serverless](src/who_serves_what/fireworks.py) | The [serverless guide][fs] and [compatibility table][ft] cover supported bases, ranks, and target weights. | The optional [List Models API][fa] checks `supportsServerlessLora` for a base. It cannot establish every upload constraint. |
| Fireworks dedicated | The [deployment guide][fd] and [import rules][fi] cover uploaded adapters. The collector infers candidate bases from the [training table][fm]. | The optional [List Models API][fa] checks `supportsLora`. Confirmation from Fireworks or a successful import and deployment would establish support for the exact base and adapter. |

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
