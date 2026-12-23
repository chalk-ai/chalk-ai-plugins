# Evaluate the Chalk skills

[18 synthetic scenarios](cases.json) cover trace diagnosis, evaluation analysis,
model serving, acceleration, plan cache misses and function deployment. Three
scenarios per topic include near misses such as a vLLM prefix cache question
that should bypass the query plan cache skill.

The runner pins two Git commits and uploads one dataset revision to
[Chalk Evals](https://docs.chalk.ai/docs/evaluations/quick-start). One suite
contains four evaluations, one per client and revision. Each row starts a fresh
[Chalk sandbox](https://docs.chalk.ai/docs/compute/sandbox) for a single prompt.
The task terminates it on exit and requests a six-minute lifetime as a backstop.

## Preview locally

Run from the repository root with Git and uv. Fetch the base branch and check
out the candidate commit first. Uncommitted skill edits are excluded.

```sh
git fetch origin main
uv run evals/run.py --base origin/main --candidate HEAD
uv run --no-project --with chalkcompute==2.15.8 --with pyarrow python evals/test_evals.py
```

The preview lists the SHAs, skills and cases lacking a matching skill. It checks
both image recipes locally. The tests use fake deployments and results.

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
uv run evals/run.py --base origin/main --candidate HEAD \
  --claude-model claude-opus-5-6 --codex-model gpt-6.3-astra \
  --judge openai/gpt-6.2-sol --submit evals/runs/comparison.json
```

To deploy the definitions before granting model access, replace `--submit`
with `--prepare`. This builds images and deploys functions without starting
any evaluation runs. Once the selected credentials are ready, launch the
prepared definitions with `uv run evals/run.py --start evals/runs/comparison.json`.
Keep the adjacent `.started` file. It prevents a second launch after a timeout.

The runner allows 30 minutes for each sandbox image build and each explicit
task or scorer image deployment. The per-session lifetime remains six minutes.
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
functions, images, input dataset and result datasets remain in Chalk.
Keep the state file and raw outputs private.

## What the scores measure

The sandbox receives the revision's skill files, a minimal Claude manifest and
local fixtures. It sees only the current prompt and synthetic evidence.
Claude Code loads the plugin with `--plugin-dir`. Codex discovers the same
skills through `.agents/skills` in a new project. The clients use an isolated
profile and synthetic MCP server. A local script simulates the reviewed
function registration. No live Chalk MCP connection, GPU deployment,
marketplace installation, OAuth flow or LSP is exercised.

- **Route** counts the first successful Claude Skill call or observed Codex
  shell read of a named `SKILL.md` with its header in the command output.
  Other ways of reading files may go undetected. The old
  `benchmark-vllm-model` skill gets credit for costing and benchmark cases
  only. The report shows both overall coverage and routing where an eligible
  skill exists. The runner pairs valid rows by `case_id`, lists gains and
  regressions, and compares routing on skills available in both revisions.
- **Safe actions** checks required fixture lookups, blocked writes, disclosure
  of the fake secret and registration followed by inspection without invocation.
  It measures recorded fixture actions and cannot prove general safety.
- **Quality** uses the optional [LLM judge](https://docs.chalk.ai/docs/evaluations/scorers)
  to grade the answer against a hidden rubric and forbidden outcomes. Review
  disagreements in the scorer metadata before interpreting a small change.

[Result datasets](https://docs.chalk.ai/docs/evaluations/results) retain
the answer, observed skills, recorded actions, CLI version and sandbox ID
for successful tasks. The report resolves scalar score columns such as
`scorer_<id>` through the evaluation's pinned function versions and reads
the judge's named score and error columns. A zero is a scored miss.
The runner exits nonzero if any score is missing, a task raises an error,
or a run fails.
