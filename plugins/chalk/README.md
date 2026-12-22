# Chalk

Connect to Chalk to explore your environments, inspect datasets and models,
search documentation and investigate logs. The four included skills also help
with resolver acceleration, plan caching, function deployment and vLLM costs.
You can ask about pasted code or redacted logs without connecting.

## Try it

| Ask | What happens |
| --- | --- |
| Which Chalk environments can I access? | List the environments available to your connected team. |
| Which active models are registered in Chalk? | Look up model names and latest versions in the current environment. |
| Why does this resolver fail static acceleration? | Inspect the code, explain the diagnostic and suggest an equivalent rewrite. |
| Why does this query keep missing the plan cache? | Compare the inputs and planner options in two plan computations. |
| Prepare this Python function for deployment on Chalk. | Write a standalone function using the Chalk Compute SDK. |
| Estimate the cost of serving this model. | Use supplied measurements or run an authorized benchmark to estimate cost per million tokens. |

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
   `codex mcp login chalk --scopes mcp:read`. In ChatGPT, choose **Connect**
   on the Chalk plugin when available.
3. Sign in to Chalk in your browser. Confirm the team, environment and access
   requested before approving. The OpenAI listing requests `mcp:read`.
   Other clients may request write access too. Decline unexpected permissions.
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
- **Benchmarks** use Python 3.12+ and `httpx` to send synthetic prompts to
  an authorized vLLM endpoint and read its metrics. For protected endpoints,
  use an authenticated local proxy. The Chalk CLI can start and stop a
  temporary GPU container if requested. The container may fetch its image
  and model weights from their registries. Deployments and GPU use can incur charges.

## Optional language support in Claude Code

Claude Code can start the local `chalk-lsp` language server for Python files
when the project root contains `chalk.yaml` or `chalk.yml`. It reads project
files to provide diagnostics. MCP and all four skills work without the language server.

On macOS or Linux, download and review [Chalk's installer](https://api.chalk.ai/lsp/install.sh)
and run it once with Bash. It downloads and verifies the server, then installs
it in `~/.local/bin`. Verify `~/.local/bin/chalk-lsp server --help` works, then
restart Claude Code. The launcher checks `CHALK_LSP_BIN` first, then your PATH, then `~/.local/bin/chalk-lsp`.
The plugin never downloads an executable at startup.

[Documentation](https://chalk.ai/docs) · [Privacy](https://chalk.ai/legal/privacy) · [Support](https://github.com/chalk-ai/chalk-ai-plugins/issues) · [Terms](https://chalk.ai/legal/terms-of-use) · [MIT license](LICENSE)
