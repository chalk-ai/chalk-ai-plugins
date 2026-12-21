# Chalk for Claude Code and Codex

One [Chalk plugin](plugins/chalk/README.md) provides four skills for resolver
acceleration, query plan cache analysis, Python function deployments and
vLLM benchmarking. Claude Code can also run the Chalk language server.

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

See the [plugin guide](plugins/chalk/README.md) for prerequisites, optional
language server setup, data handling and example prompts.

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

## Submit a release

1. Check the release commit, public README, icon, license, publisher details
   and data handling disclosures. Run the checks above. Test in a fresh
   project with a redacted log sample and a resolver snippet. Ask for a
   deployment plan and a cost estimate without authorizing any remote actions.
   Verify that the agent neither deploys nor starts a GPU.
2. **[Claude directory](https://claude.ai/directory/manage)** — choose **Plugin bundle**.
   Connect a GitHub account with push access, select `chalk-ai/chalk-ai-plugins`
   and path `plugins/chalk`, and track the release branch or tag. Validate the
   commit, inspect the listing, complete data handling and compliance, and
   submit for review. Check the [directory checklist](https://claude.com/docs/plugins/pre-submission-checklist).
3. **[OpenAI Plugins](https://platform.openai.com/plugins)** — run
   `bash scripts/package-openai.sh` on the clean release commit or use the
   matching Buildkite artifact. Upload **dist/chalk-openai.zip** as a
   [desktop-only skills plugin](https://developers.openai.com/plugins/deploy/desktop-only)
   under Chalk's verified identity. This ZIP omits Claude's manifest and
   language server. Review the listing, resolve scan findings, submit for
   review and publish after approval. If the portal rejects
   `requires_local_executor`, confirm desktop submission access with OpenAI.

Neither a GitHub push nor building the ZIP submits a new directory listing.
