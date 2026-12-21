# Chalk

Use Chalk to speed up Python resolvers, explain query plan cache misses,
deploy Python functions and benchmark models served by vLLM. Start in a
trusted Chalk project. You can also ask about pasted code or redacted logs
without running any tools.

## Try it

| Ask | What happens |
| --- | --- |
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

The skills use local tools. In sessions without terminal access, use the
instructions with code snippets or redacted results from your own machine.
For live workflows, configure the [Chalk CLI](https://chalk.ai/docs/getting-started)
for the intended project and environment. Install only the Python packages
needed for your task in your project environment. Keep credentials in your
existing local configuration and out of chat.

## What runs and what leaves your machine

- **Resolver checks** use your project's Python interpreter and `chalkpy`.
  Exporting a project imports its code. With your approval, the diagnostic
  script sends the complete graph, including captured global values, to
  the accelerator service you specify. There is no default destination.
  Review sensitive globals first. You can also provide diagnostics for
  offline analysis.
- **Plan cache analysis** uses `chalk logs` to read engine logs from the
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
files to provide diagnostics. The skills work without the server.

On macOS or Linux, download and review [Chalk's installer](https://api.chalk.ai/lsp/install.sh)
and run it once with Bash. It downloads and verifies the server, then installs
it in `~/.local/bin`. Verify `~/.local/bin/chalk-lsp server --help` works, then
restart Claude Code. The launcher checks `CHALK_LSP_BIN` first, then your PATH, then `~/.local/bin/chalk-lsp`.
The plugin never downloads an executable at startup.

[Documentation](https://chalk.ai/docs) · [Privacy](https://chalk.ai/legal/privacy) · [Support](https://github.com/chalk-ai/chalk-ai-plugins/issues)
