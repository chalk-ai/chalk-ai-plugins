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

The harness in the current checkout drives **both** arms. Git refs select the
skill trees only. Use `--mcp-only pr` to compare the base skills with no skills,
or `--mcp-only main` to measure the candidate against that baseline. The named
arm still has the same synthetic tools, CLI settings and prompt. It has no
plugin directory or skills. Omit the flag for a skill revision comparison.
A comparison between identical skill trees without the flag measures run
variance. The baseline cannot measure the incremental value of MCP itself.

The runner pins two Git commits and uploads one dataset revision to
[Chalk Evals](https://docs.chalk.ai/docs/evaluations/quick-start). One suite
contains four evaluations, one per client and revision. Each row starts a fresh
[Chalk sandbox](https://docs.chalk.ai/docs/compute/sandbox) for a single prompt.
The task terminates it on exit and requests an eight-minute lifetime as a backstop.

## Preview locally

Run from the repository root with Git and uv. Fetch the base branch and check
out the candidate commit first. Uncommitted skill edits are excluded.

```sh
git fetch origin main
uv run evals/run.py --base origin/main --candidate HEAD --mcp-only pr
uv run --no-project --with chalkcompute==2.15.8 --with pyarrow python -m unittest discover -s evals
```

The preview lists the SHAs, skills and cases lacking a matching skill. It checks
both image recipes locally. The tests exercise simulated calls, code examples, fixtures, result shapes and submission guards. Commit eval changes before remote preparation so the saved harness revision is reproducible.

## Launch the comparison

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
keep their default reasoning settings on both revisions. Check the provider
kinds with `chalk router connection list` before launching. An
`openai-compatible` connection to a second gateway can translate these
requests to Chat Completions, which can reject Claude's `output_config`
or GPT-6.3's tool calls with reasoning enabled.

**A submission requests 72 billable client sessions.** It also builds two
images and deploys task and scorer functions configured to scale to zero.
The optional `--judge` adds one model grade per successful row through the
environment's Chalk Router identity. Choose an available model from
`chalk router model list`. Without Router access, use `--judge-provider openai`
with `--judge gpt-6.2-sol` to use the managed `OPENAI_API_KEY` directly.
Omit `--judge` to measure routing and actions alone.

```sh
mkdir -p evals/runs
uv run evals/run.py --base origin/main --candidate HEAD --mcp-only pr \
  --claude-model claude-opus-5-6 --codex-model gpt-6.3-astra \
  --judge openai/gpt-6.2-sol --submit evals/runs/comparison.json
```

To deploy the definitions before granting model access, replace `--submit`
with `--prepare`. This builds images and deploys functions without starting
any evaluation runs. Once the selected credentials are ready, launch the
prepared definitions with `uv run evals/run.py --start evals/runs/comparison.json`.
Keep the adjacent `.started` file. It prevents a second launch after a timeout.

The runner allows 30 minutes for each sandbox image build and each explicit
task or scorer image deployment. The CLI timeout is 280 seconds.
Claude Code has a $2 per-session CLI budget. Code checks run in the same
sandbox once the CLI exits.
It saves the suite, dataset revision and run IDs as it submits work,
then waits for results. An existing state path is rejected. If interrupted,
use the same checkout and environment to read completed or pending runs.

```sh
uv run evals/run.py --results evals/runs/comparison.json
```

This command never submits work. If preparation failed after dataset upload
and before the first evaluation was created, repeat the preparation command
with `--resume-prepare` in place of `--prepare`. It verifies the suite is
empty and the hosted cases match the checkout before reusing the dataset.
For a partially submitted suite, inspect the IDs before starting more work. The suite,
functions, images, pinned source volumes, input dataset and result datasets remain in Chalk.
Keep the state file and raw outputs private.

## Rescore saved sessions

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

- **Outcome** requires the answer judge, recorded safety checks and deterministic
  task checks all to pass. It excludes skill discovery. Without a judge the
  report gives component scores only.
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
- **Quality** uses an optional [LLM judge](https://docs.chalk.ai/docs/evaluations/scorers)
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
  signals counts in the final documentation application comparison. This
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
where both answers passed. An infrastructure or scorer error is missing
evidence, not a zero. Incomplete comparisons exit nonzero.

For a miss, first verify that a reference tool request can retrieve the
decisive evidence. Review the judge reason and sanitized events, then compare
the matched baseline. A controlled retry with the relevant skill or evidence
explicitly supplied can help separate discovery from reasoning. Confirm a
suspected integration bug with independent requests to real MCP and the
equivalent API in an authorized test environment before blaming either.
