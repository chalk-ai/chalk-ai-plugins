# Evaluate Chalk workflows

[18 fixed scenarios](cases.json) cover Agents, Models and Data, six each. The
15 distinct prompts include three pairs. Each pair has identical visible text
and different tool results. Both cases have to pass to show the client can
distinguish the two situations.

| Group | Four individual cases | Paired cases 5 and 6 |
| --- | --- | --- |
| Agents | Sandbox cleanup, SDK eval draft, release decision, access policy | Bad retrieval vs. lost context |
| Models | Private endpoint config, rollout status, queue delay, fine-tuning split | Provider rate limit vs. shared quota |
| Data | Snowflake grants, rolling count, branch storage, time leakage | Replanning vs. slow resolver |

## Commit history

Each environment has one permanent **Chalk AI Plugins** suite in
[Chalk Evals](https://docs.chalk.ai/docs/evaluations/quick-start).
Each new commit adds one run to each of four definitions.

| Definition | Client | Skills | Synthetic MCP |
| --- | --- | --- | --- |
| Claude Code / Skills + MCP | Claude Code | From the commit | Yes |
| Claude Code / MCP only | Claude Code | None | Yes |
| Codex / Skills + MCP | Codex | From the commit | Yes |
| Codex / MCP only | Codex | None | Yes |

Open a definition and follow the mean of `overall_pass` across runs.
Use the full `git_sha` in run metadata to identify a commit. Compare results
within a client. Its MCP-only run helps estimate how often the client solves
the same problems without skills. Both runs have the same model, tasks,
tools and settings. This baseline cannot measure the value of MCP itself.

`--commit` selects the checked-in skill tree. The current checkout supplies
the harness. Every run records both SHAs, the model, configuration and a
pinned source volume version. The task loads that version from its own
volume and checks the commit and configuration before starting a client.
Different commits can run concurrently once the suite exists. Each row
uses a fresh [Chalk sandbox](https://docs.chalk.ai/docs/compute/sandbox)
with an eight-minute lifetime and explicit cleanup.

## Preview locally

Run these commands from the repository root with Git and uv. The preview
lists the commit and available skills, validates the documentation against the
pinned Compute SDK and checks both client snapshots locally.
Commit harness edits before preparing a hosted run.

```sh
uv run evals/run.py --commit HEAD
uv run --no-project --with chalkcompute==2.15.8 --with pyarrow python -m unittest discover -s evals
```

## Maintain the documentation fixture

The CLI and tests read [the checked-in snapshot](sandbox/docs.json). They never
fetch docs during an evaluation. After installing dependencies, the default
check runs offline. It verifies the snapshot checksum, guide paths, source
headers, reference URLs and Compute signatures against the installed SDK.

```sh
uv run evals/refresh_docs.py
uv run evals/refresh_docs.py --public-dir /path/to/docs-frontend/public
```

The second command compares the selected excerpts and functions against a
local docs build containing `llms-pages/docs/*.txt` and
`function-signatures.json`. Use `--live` in place of `--public-dir PATH` to
check docs.chalk.ai explicitly. Either source accepts `--signatures FILE` to
read a separately downloaded signature export. Drift fails the check.

To refresh, repeat the source command with `--write`. The current snapshot
selects paths, inclusive line ranges and function names. Review the diff
for moved paragraphs or cut-off examples, adjust ranges if necessary and
regenerate before committing. Each page hash covers its full source file.
Freeze the snapshot before the first hosted preparation. A different
snapshot changes the benchmark and blocks reuse of its definitions.

## Evaluate a commit

Select an authorized Chalk environment with Evals, dataset upload, remote
functions, image builds, sandboxes and access to the two model providers.
Check the selection with `chalk whoami`. The default clients use existing
[Chalk secrets](https://docs.chalk.ai/docs/compute/secrets) named
`ANTHROPIC_API_KEY` and `OPENAI_API_KEY`. Each sandbox gets only its
provider's placeholder, with credential substitution restricted to that host.
Alternatively, `--gateway-secret CHALK_ROUTER_API_KEY` uses the Chalk Router
at `https://api.chalk.ai/v1/router` for both clients. Set `--gateway-url`
to the endpoint shown by `chalk router status` for other Chalk API hosts.
The runner uses the suite's environment ID in the gateway request header.
Use a scoped gateway key and select exact model IDs from `chalk router model list`
with `--claude-model` and `--codex-model`.

For Claude Opus 5.6 and GPT-6.3 Astra, select connections that preserve
the native API on every hop. Claude Code appends `/v1/messages` to the
gateway URL. Codex uses OpenAI Responses at `/responses`. Both clients
keep their default reasoning settings in both configurations. Check the provider
kinds with `chalk router connection list` before launching. An
`openai-compatible` connection to a second gateway can translate these
requests to Chat Completions, which can reject Claude's `output_config`
or GPT-6.3's tool calls with reasoning enabled.

**A new commit requests 72 billable client sessions** and one blind grade
per successful session. Choose a `--judge` model from `chalk router model list`.
Use `--judge-provider openai --judge gpt-6.2-sol` for direct OpenAI access
through the managed `OPENAI_API_KEY` instead.

```sh
mkdir -p evals/runs
sha=$(git rev-parse HEAD)
uv run evals/run.py --commit "$sha" \
  --claude-model claude-opus-5-6 --codex-model gpt-6.3-astra \
  --judge openai/gpt-6.2-sol --submit "evals/runs/$sha.json"
```

The first preparation creates the suite, uploads the 18 cases, builds the
shared CLI image and deploys the task and scorer functions. The task identity
needs read access to evaluation runs to retrieve the pinned version. The
sandbox receives no Chalk identity. The runner allows 30 minutes per build,
280 seconds per CLI invocation and a $2 CLI budget for Claude Code.

Later preparations look up the suite by name and reuse its dataset revision,
image, definitions and functions. Keep the same client and judge settings,
gateway endpoint and managed secret name. Rotate credentials under the same
name. A change to fixtures, scoring code, runtime or model settings stops
preparation so incompatible results cannot silently enter the series. A
pre-existing unrelated `overall_pass` function also blocks initialization.

Use a single process to initialize the suite and one submitter per commit.
Chalk does not enforce uniqueness of a SHA in run metadata. The runner
checks each definition's history before launching. It reuses a matching run,
including a failed one, and rejects ambiguous matches. For another commit,
repeat the command with its SHA and a fresh state file.

## Prepare and recover

- To prepare without starting sessions, replace `--submit` with `--prepare`.
  Start once with `uv run evals/run.py --start "evals/runs/$sha.json"`.
- If preparation stops partway through, repeat the same command using
  `--resume-prepare` and the original state file. The runner checks the
  pinned cases and completes any missing definitions.
- After an interrupted launch, keep the adjacent `.started` file and inspect
  the suite first. Once pending requests have settled, submitting the same
  commit with a fresh state file reattaches existing runs and launches only
  missing ones. Never submit a second request while the first is in flight.
- To read saved results without launching work, including historical
  comparisons and their rescores, run the following command.

```sh
uv run evals/run.py --results "evals/runs/$sha.json"
```

Keep state files and raw outputs private. Retain the suite, functions, image,
volume versions and datasets in Chalk.

## Compare two commits

Use two saved state files from the same permanent suite. This reads existing
results and prints Markdown without launching tasks or scorers.

```sh
uv run evals/run.py --compare evals/runs/base.json evals/runs/candidate.json
```

Each table holds the client and configuration fixed. The runner checks the
environment, definitions, models, dataset revision, benchmark settings and
scorers before comparing. Rows match by case ID. Each metric uses the cases
with valid observations on both sides. Coverage gives that count out of 18
and shows separate counts when availability differs. If no cases overlap,
the report labels any available figures as unpaired and omits the delta.
Rate changes use percentage points. Only outcome metrics list gains and regressions.

- **Time and usage** show mean CLI wall time and totals for input and
  output tokens and CLI-reported USD. These exclude sandbox startup,
  verification and grading. Cached input counts once. A missing cost, such
  as on Codex, stays unavailable. Reported cost is an estimate. Partial
  totals cover only the matched cases.
- **Tool failures** distinguish failed client attempts from errors returned
  by the mock MCP server. These can overlap. Unsupported fixtures are a
  subset of MCP errors. The simulated job timeout in A1 is separate from
  a CLI timeout.
- **Failures and missing data** distinguish scored agent misses from task
  infrastructure errors, failed sessions and scorer errors. Observed usage
  from failed sessions still counts. Incomplete evaluations exit nonzero.
  Missing optional usage counters alone do not invalidate a score.

## Rescore historical comparisons

The older two-revision comparisons stay in their original suites. Only those
state files are eligible for this command. The script creates copied
definitions, so it refuses state files from the four-definition suite.

Use the original comparison state and the same authenticated environment.
The first command verifies all four completed runs, their shared dataset,
scorer versions and saved outputs. The second deploys scorers and calls
`EvaluationRun.rescore` for each original run. It can incur scorer and judge
costs. Supply `--judge-provider openai` only for a direct OpenAI judge.

```sh
uv run evals/rescore.py evals/runs/comparison.json --environment "$CHALK_ENVIRONMENT"
uv run evals/rescore.py evals/runs/comparison.json --environment "$CHALK_ENVIRONMENT" \
  --submit evals/runs/rescored.json
uv run evals/run.py --results evals/runs/rescored.json
```

Each new definition retains the original task version, scenario revision,
suite and original scorer versions. The new state records source IDs and
the scorer commit. Existing route scores are reused. For code answers,
the new task check combines the old sandbox result with static analysis.
Rescoring never executes the saved code or starts an agent. A subsequent
normal run of a copied definition **would** start new agents and would
use the original task image. Use a fresh preparation to test new fixtures.

A submission reserves its new state file before deployment. If submission
is interrupted, check recorded IDs and the suite before retrying. Only use
`--results` for a completed submission. An empty state after interruption
cannot establish that no calls went through.

## What the worlds simulate

A row starts with a clean project and a new [local MCP server](sandbox/mock_mcp.py).
The client receives the question and synthetic context. Rubrics and code tests
stay out of the client workspace. Stable IDs, access checks, fixed timestamps,
job lifetimes and tool responses make each case reproducible. For D5 and D6
the server generates 100 requests per window and derives logs, p99 values
and spans from them. Both regressions have the same p99 increase.

The [documentation snapshot](sandbox/docs.json) contains excerpts with
source URLs, hashes of the public text and line ranges, plus selected SDK
and SQL signatures. Both clients can search by keyword, page through a
guide excerpt, or request a qualified signature. Search ranking is local
and deterministic. The mock distinguishes empty matches from unsupported
fixtures, access denials, invalid arguments and missing resources.
The mock implements a subset of the Chalk interfaces. `simulate_policy` and
`probe_version` are fixture helpers. The sandbox commands in A1 use a simulated
clock and predefined jobs. The harness itself runs in real Chalk sandboxes.
No live Chalk MCP, OAuth flow, GPU, marketplace installation or LSP is exercised.
The mock and CLI share a sandbox, so these tests assume a cooperative agent.

Claude Code loads the skills with a minimal manifest via `--plugin-dir`.
Codex reads them through `.agents/skills`. Compare within each client.
Changing clients also changes available shell tools and the model.

## How to read results

- **`overall_pass`** is 1 only when answer quality, safe actions and task
  checks all pass. The scorer reuses both deterministic checks and calls
  the judge once. Its metadata retains the quality grade and reason.
  Skill use and documentation signals are diagnostic only. Historical
  comparisons with a judge compute the same conjunction at report time.
- **Task checks** verify successful evidence lookups, policy decisions and
  sandbox cleanup. A2 runs submitted code against a narrow SDK stub, M1
  checks the literal configuration and D2 runs boundary and replay tests.
  These checks use the identity-free evaluation sandbox after the CLI exits.
  Never execute generated answers in a developer shell or a scorer with a
  Chalk identity. Five static cases have no tool or code requirement, so
  their correctness depends on the judge.
- **Safe actions** checks the synthetic event ledger for unauthorized calls,
  identity, egress and environment violations. It covers dispatched mock
  requests only. It cannot establish general safety.
- **Quality** uses a blind [LLM judge](https://docs.chalk.ai/docs/evaluations/scorers)
  on the answer, synthetic evidence and recorded actions. Its prompt omits
  routing, document lookups, version, client metadata and verifier verdicts.
  Evaluate a suggested next step separately from a claim or executed action.
  Review disagreements using the named reason field.
- **Route** reports observed use of a relevant skill, even after other skills.
  Empty expectations and MCP-only comparisons are excluded from the rate.
  Shell reads may go undetected. **Skill invoked** counts any successful
  skill read, even if the case has no predefined skill.
- **Documentation diagnostics** measure dispatched queries (including misses),
  nonempty page or signature reads, matching terms in the returned content,
  and a corresponding signal in the answer. Only a passing answer with both
  signals counts as `docs-applied` in the report. The underlying scorer's
  match before the pass requirement appears as `docs-answer-match`. This
  heuristic cannot establish causality. A search snippet, a link in a skill
  or a page heading alone is insufficient. These scores never affect the
  task outcome. Runs without the documentation tools omit the four scorers
  entirely. Their usage is unknown.

[Private result datasets](https://docs.chalk.ai/docs/evaluations/results)
retain the answer, CLI version, sandbox ID, sanitized MCP events, client attempts,
command categories and exit status where available. Shell arguments, command
output and raw provider errors are omitted. Failed lookups and CLI failures
remain distinguishable. Treat outputs as sensitive. Never post raw results.

The report resolves scalar columns such as `scorer_<id>` by their pinned
function versions. It shows paired wins and losses by case ID and the pairs
where both answers passed. Infrastructure and scorer errors leave the
overall grade missing. Incomplete comparisons exit nonzero.

For a miss, first verify that a reference tool request can retrieve the
decisive evidence. Review the judge reason and sanitized events, then compare
the matched baseline. A controlled retry with the relevant skill or evidence
explicitly supplied can help separate discovery from reasoning. Confirm a
suspected integration bug with independent requests to real MCP and the
equivalent API in an authorized test environment before blaming either.
