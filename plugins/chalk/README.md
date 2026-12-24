# Chalk

Chalk is the platform for production AI. Connect to your Chalk environment to
evaluate and debug agents, serve and benchmark models, and work with real-time data.
You can also ask about pasted code or redacted logs without connecting.

## Try it

| Area | Ask | What happens |
| --- | --- | --- |
| Agents | Which model request or tool call timed out in this trace? | [Trace the failure](skills/debug-ai-traces/SKILL.md) through logs, tool calls and sandbox diagnostics. |
| Agents | Write a Chalk evaluation for this test set. | [Prepare Python SDK code](skills/chalk-evaluations/SKILL.md) with the dataset revision, task and scorers. |
| Agents | Which cases got worse between these two runs? | Compare matched cases and separate score changes from task and scorer errors. |
| Agents | Prepare this Python function for deployment. | [Review the code and deployment steps](skills/deploy-chalk-function/SKILL.md) before uploading anything. |
| Models | How can I serve this model on Chalk? | [Plan an authenticated vLLM endpoint](skills/serve-model/SKILL.md) and check available GPUs and cost. |
| Models | What changed in this vLLM benchmark? | [Interpret throughput, prefix cache reuse and cost](skills/serve-model/SKILL.md) from the supplied counters. |
| Models | My deployment timed out. Should I retry? | [Check the existing scaling group](skills/serve-model/SKILL.md) for readiness, ongoing cost and when to check again. |
| Models | Estimate my cost per million tokens. | Use supplied measurements or run an approved benchmark against an isolated endpoint. |
| Data | Which dataset revision did we use? | Look up dataset metadata and check the evaluation definition with the SDK. |
| Data | Why does this resolver fail static acceleration? | [Diagnose the blocker and check that a rewrite preserves behavior](skills/accelerate-python-resolvers/SKILL.md). |
| Data | Why does my query keep missing the plan cache? | [Compare inputs and planner options](skills/debug-plan-cache-misses/SKILL.md) across two requests. |

## Install

Run this command in Claude Code.

```text
/plugin install chalk --marketplace chalk-ai/chalk-ai-plugins
```

Run these commands in a terminal for Codex.

```sh
codex plugin marketplace add chalk-ai/chalk-ai-plugins
codex plugin add chalk@chalk-ai
```

## Connect to Chalk

The plugin includes the hosted [Chalk MCP server](https://docs.chalk.ai/docs/mcp-server)
at `https://api.chalk.ai/v1/mcp/sse` over Streamable HTTP. You need a Chalk
account with access to the team and environment you want to use.

1. Check for an existing server named `chalk`, especially if you ran
   `chalk init`. Use one connection per client to avoid duplicate tools. If
   you need a custom host, keep your own configuration and install just the
   skills with `gh skill install chalk-ai/chalk-ai-plugins`.
2. In Claude Code, open `/mcp` and select the plugin's Chalk server to
   authenticate. In Codex, check `codex mcp list` and run
   `codex mcp login chalk --scopes mcp:read,mcp:write`. In ChatGPT, choose **Connect**
   on the Chalk plugin when available.
3. Sign in to Chalk in your browser. Confirm the team, environment and access
   requested before approving. This plugin requests `mcp:read` and `mcp:write`.
   Decline unexpected permissions. If upgrading with a read-only grant,
   reconnect and approve both scopes before using write tools.
4. Ask “Which user and environment is Chalk connected to?” Check the answer
   before asking for project data. If no environment is selected, ask for
   available environments and specify the one to use.

If your client doesn't load plugin servers, use the URL above in its remote
MCP settings and choose OAuth. For CLI-managed setup, use the
[Chalk configuration instructions](https://docs.chalk.ai/docs/mcp-server).
Keep client secrets, tokens and authorization codes out of chat and source
control. To revoke access, open **Global settings → Permissions → MCP Grants**
in Chalk and choose **Disconnect** for the client.

### Local tools

Running the Python helpers and deploying code requires a trusted project
and terminal access. Configure the [Chalk CLI](https://docs.chalk.ai/docs/setup-guide)
separately and check its environment before running commands. MCP sign-in
does not configure your shell. Install only the Python packages needed for
your task in your project environment.

## What runs and what leaves your machine

- **MCP** sends tool arguments to Chalk. Results such as identity, project
  metadata, source code or log entries can enter your conversation. Access
  depends on both the OAuth grant and your Chalk permissions. Connections
  with write access may modify resources or run billable workloads. Review
  the target and cost before approving such actions.
- **AI trace debugging** uses spans, logs and sandbox metadata. Redact
  sensitive payloads before sharing examples. Diagnosis requires no replay.
- **Evaluations** use the `chalkcompute` Python SDK. Reading results with
  `pyarrow` can load the full dataset into the execution environment. Use a
  trusted terminal or approve a temporary Chalk sandbox. A sandbox with
  Chalk identity can act with your permissions. Review its code, image and
  lifetime before starting it. Confirm cleanup afterward. Runs can call
  external services, incur charges and continue after sandbox termination.
- **Resolver checks** use your project's Python interpreter and `chalkpy`.
  Exporting a project imports its code. With your approval, the diagnostic
  script sends the complete graph, including captured global values, to
  the accelerator service you specify. There is no default destination.
  Review sensitive globals first. You can also provide diagnostics for
  offline analysis.
- **Plan cache analysis** uses MCP or `chalk logs` to read engine logs from the
  selected environment. Query metadata and log excerpts may enter the session.
- **Deployments** use `chalkcompute`. Importing a decorated module can
  build an image, upload code and register a remote function. Calling that
  function sends its arguments to Chalk. Both actions require your approval.
- **Model serving** uses `chalkcompute` to deploy a scaling group with an
  authenticated endpoint. It may fetch images and model weights. A running
  GPU replica continues to incur charges even without requests. Check the
  replica limits and plan how to stop the service before deploying.
- **Benchmarks** use Python 3.12+ and `httpx` to send synthetic prompts to
  an authorized vLLM endpoint and read its metrics. For protected endpoints,
  use an authenticated local proxy. The Chalk CLI can start and stop a
  temporary GPU container if requested. The container may fetch its image
  and model weights from their registries. Deployments and GPU use can incur charges.

## Optional language support in Claude Code

Claude Code can start the local `chalk-lsp` language server for Python files
when the project root contains `chalk.yaml` or `chalk.yml`. It reads project
files to provide diagnostics. MCP and all six skills work without the language server.

On macOS or Linux, download and review [Chalk's installer](https://api.chalk.ai/lsp/install.sh)
and run it once with Bash. It downloads and verifies the server, then installs
it in `~/.local/bin`. Verify `~/.local/bin/chalk-lsp server --help` works, then
restart Claude Code. The launcher checks `CHALK_LSP_BIN` first, then your PATH, then `~/.local/bin/chalk-lsp`.
The plugin never downloads an executable at startup.

[Documentation](https://chalk.ai/docs) · [Privacy](https://chalk.ai/legal/privacy) · [Support](https://github.com/chalk-ai/chalk-ai-plugins/issues) · [Terms](https://chalk.ai/legal/terms-of-use) · [MIT license](LICENSE)
