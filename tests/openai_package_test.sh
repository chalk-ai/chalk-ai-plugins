#!/usr/bin/env bash
# Stage only the files going to the OpenAI portal, then install via our catalog.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
market="$tmp/market"
plugin="$market/plugins/chalk"
mkdir -p "$market/.agents/plugins" "$plugin"
cp .agents/plugins/marketplace.json "$market/.agents/plugins/"
python3 -m zipfile -e dist/chalk-openai.zip "$plugin"

# Check exact membership, including hidden files, before loading any plugin.
(cd "$plugin" && find . -type f | LC_ALL=C sort) > "$tmp/contents"
diff -u "$tmp/contents" - <<'FILES'
./.codex-plugin/plugin.json
./assets/icon.png
./skills/accelerate-python-resolvers/SKILL.md
./skills/accelerate-python-resolvers/scripts/accelerator-diagnostics.py
./skills/benchmark-vllm-model/SKILL.md
./skills/benchmark-vllm-model/scripts/bench.py
./skills/debug-plan-cache-misses/SKILL.md
./skills/deploy-chalk-function/SKILL.md
FILES

export CODEX_HOME="$tmp/codex"
mkdir -p "$CODEX_HOME"
codex plugin marketplace add "$market"
codex plugin add chalk@chalk-ai
codex plugin list --marketplace chalk-ai
