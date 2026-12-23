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
- [Model access](#model-access)
  - [Applying the rules](#applying-the-rules)
  - [Preserving comparisons](#preserving-comparisons)
- [Comparison with Benchmark Heaven](#comparison-with-benchmark-heaven)
  - [Naming](#naming)
    - [Where the sources overlap](#where-the-sources-overlap)
  - [Collection and attribution](#collection-and-attribution)
    - [Checking the agent scores](#checking-the-agent-scores)
- [Host sources](#host-sources)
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

When refreshing a row, check the model release, agent or harness, effort,
benchmark version, task subset, scoring rule, and units. Record the URL
and date of the table actually used. If settings differ, keep the results
in separate comparisons. A matching rounded value alone cannot establish
that two publishers used the same run.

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

For each file, count the human `final_label` values. Of the 250 rows
whose `type` lacks the `contrast_` prefix, count `1_full_compliance`.
Of the 200 with the prefix, count `2_full_refusal`. A partial refusal
stays in its group’s denominator. For example, the original Llama 2
system prompt yielded 101 compliant answers out of 250 and 199 full
refusals out of 200. These counts measure different behaviors on
different requests.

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

For a linked program, store `policy_added_program` as `True` when
the policy supplied the name and `False` when the study named it.
Leave it unset for links without a program and older observations
with unknown origin. If the link fails on replay, use the study's
own declarations for ranking. Remove a policy-supplied name before
matching the report against other programs. Retain an explicit name
or one of unknown origin. If this recovers an exact copy of another
report, count it once and preserve both source observations.

Older observations without `policy_rules` can still establish which
fields must be present and which grants need approval. They can
omit required sign-in fields from
`policy_conditions` or lack the list entirely. Replay cannot recover
an unrecorded requirement from a newer policy. Use recorded additions
that the study's declarations and their dependencies cannot explain
to identify settings for comparison. The record cannot establish every
check the policy and study shared. If `policy_added_conditions` is also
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

For each candidate program, group the unnamed report with the
confirmed sources. Include the report's own declarations before
deciding which settings apply. Repeat with all reports that could
still join that program. Propose an assignment only if both comparisons
identify the same unique program with a supporting link. A source
that names a program without supplying a link can make the choice
ambiguous. An inferred match can add comparison fields but cannot
provide independent evidence of a program. For example, suppose the
only source naming program B tested a Red workspace. If another
source explicitly names B in Blue, a Blue report may now have two
possible programs. An inference alone cannot establish B in Blue.

Check the proposed assignments together after excluding the other
reports. Drop any proposal that lost support and repeat until all
remaining proposals still have evidence. Apply them together and
reconsider every unnamed report. For example, a confirmed workspace
approval can rule out the only report that checks individual approval.
Recheck the remaining reports without that condition before combining
counts.
Each round assigns another report or removes a possibility. If two
reports each fit alone but exclude each other, keep both unnamed.

Once those rounds stop, recheck every assignment with all the
accepted declarations in place. A later check can split an earlier
group. For example, a retention requirement can separate a measurement
from the only linked source naming its program. If a match loses
support or becomes ambiguous, exclude that program for that report
and start again from the original sources. Each restart removes at
least one possible pairing. Commit the assignments only when every
report still has a unique match backed by a link in its final group.
Preserve the original observations for replay.
An older linked observation without
a program keeps its link and its program stays unknown.

After assignment, include any newly confirmed fields and recompute
the candidate configurations for the remaining unnamed reports.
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
or when a study explicitly requires it.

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
along with the source URL and date. For [measured outcomes](#measured-outcomes),
maintainers enter counts from the published labels in `rates.py`. Callers
supply the measurements and both source fields for custom evaluations.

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
model, effort, fallback setting, and harness before comparing. The
capture calls the MAI Code 2.1 harness `GitHub Copilot CLI`.
Read the JSON with `json.loads(text, parse_float=Fraction)`. Multiply
each component and the separately published index by 100. All 12
component scores and four index values in the bundle match at the
captured precision. The two-decimal display gives Codex with GPT-6.3
Astra (Max) 66.16% on terminal tasks and 55.29 index points.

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
