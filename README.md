# Chalk for Claude Code, ChatGPT and Codex

Use the [Chalk plugin](plugins/chalk/README.md) to debug AI traces, evaluate agents
on a test set and serve open-weight models with vLLM. Its six skills also cover
resolver acceleration, query plan cache analysis and Python function deployment.
The plugin requests read and write access to Chalk over MCP. Claude Code can
also run the Chalk language server.

## Install from GitHub

Run this command in Claude Code.

```text
/plugin install chalk --marketplace chalk-ai/chalk-ai-plugins
```

Run these commands in a terminal for Codex.

```sh
codex plugin marketplace add chalk-ai/chalk-ai-plugins
codex plugin add chalk@chalk-ai
```

To install just the skills with the GitHub CLI, use
`gh skill install chalk-ai/chalk-ai-plugins`.

[Connect your Chalk account](plugins/chalk/README.md#connect-to-chalk) using
OAuth. The plugin includes the remote server configuration. Check for an
existing connection before installing it. The [plugin guide](plugins/chalk/README.md)
covers optional language support, data handling and example prompts.

### Upgrading from 1.1

Reconnect to approve `mcp:read` and `mcp:write` before using write tools.
Update saved references to `benchmark-vllm-model` to use
`serve-model`. The same benchmark script ships under the new name.

### Upgrading from individual plugins

Remove any installed `chalk-accelerate`, `chalk-plan-cache`, `chalk-deploy-function`,
`chalk-benchmark-model`, `chalk-lsp` or `chalk-hello` plugins before installing
`chalk@chalk-ai`. The new name is a separate installation. The demo skill
has been retired. Refresh the marketplace if it still shows the old names.

The diagnostics helper requires an explicit `--host`. For protected accelerator
or benchmark endpoints, use an authenticated local proxy. The helpers no
longer read `CHALK_ACCELERATOR_TOKEN` or accept a benchmark key on the command
line. Run the Python scripts in an environment with their dependencies installed.

## Develop and verify

Edit shared skills and their bundled scripts under `plugins/chalk/skills/`.
Keep the two plugin versions in sync and bump both for each release.
The Claude manifest alone registers the optional launcher in `scripts/`.
The two marketplace catalogs point at the same source directory.

```sh
claude plugin validate . --strict
claude plugin validate ./plugins/chalk --profile directory --strict
node tests/lint_plugins.mjs
bash tests/wrapper_test.sh
shellcheck plugins/chalk/scripts/chalk-lsp.sh tests/*.sh scripts/package-openai.sh .buildkite/setup-node.sh
bash scripts/package-openai.sh
bash tests/openai_package_test.sh
```

See [skill evaluations](evals/README.md) to compare skill revisions or an MCP-only
baseline in Claude Code and Codex using 18 fixed workflows in Chalk sandboxes.

## Submit a release

Follow the [submission guide](SUBMISSION.md) for the Claude connector and
plugin bundle, the OpenAI ZIP, review cases and release checks.

## License

The plugin is available under the [MIT License](LICENSE). Use of the hosted
Chalk service is governed by the [Chalk terms](https://chalk.ai/legal/terms-of-use).
