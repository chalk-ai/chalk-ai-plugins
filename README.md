# Chalk for Claude Code, ChatGPT and Codex

Chalk is the platform for production AI. Use the [Chalk plugin](plugins/chalk/README.md)
to evaluate and debug agents, serve and benchmark models, and work with real-time data.
Its six skills cover AI traces, evaluations, model serving, resolver acceleration,
query plan caching, and Python function deployment.

The plugin requests read and write access to Chalk over MCP. Claude Code
installs from this GitHub marketplace also include the optional Chalk language server.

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

Both GitHub catalogs install `plugins/chalk`. Edit skills and their helpers
there and bump both manifests together. Keep both scope declarations in
the source `.mcp.json`. Each directory receives only its supported settings.

Anthropic reads a folder from GitHub. After editing the plugin, stage any
new or removed skill files, run `python3 scripts/package.py anthropic` and
commit the generated `marketplaces/anthropic/chalk` folder with the source.
Only its listing README is edited directly. Remove obsolete generated files
if the check reports them. CI checks the file set, contents and executable bits.

Run the OpenAI build after committing the source. It writes
`dist/chalk-openai.zip` without modifying the GitHub plugin.

```sh
claude plugin validate . --strict
claude plugin validate ./plugins/chalk --strict
python3 scripts/package.py check-anthropic
claude plugin validate ./marketplaces/anthropic/chalk --profile directory --strict
node tests/lint_plugins.mjs
bash tests/wrapper_test.sh
shellcheck plugins/chalk/scripts/chalk-lsp.sh tests/*.sh scripts/package-openai.sh .buildkite/setup-node.sh
bash scripts/package-openai.sh
bash tests/openai_package_test.sh
```

Track [skill evaluations](evals/README.md) by commit in Chalk. Claude Code and
Codex each run 18 fixed workflows with skills and with MCP alone.

## Submit a release

Follow the [submission guide](SUBMISSION.md) for the Claude connector and
plugin bundle, the OpenAI ZIP, review cases and release checks.

## License

The plugin is available under the [MIT License](LICENSE). Use of the hosted
Chalk service is governed by the [Chalk terms](https://chalk.ai/legal/terms-of-use).
