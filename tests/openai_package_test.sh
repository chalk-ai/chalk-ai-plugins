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
./.mcp.json
./LICENSE
./assets/icon.png
./skills/accelerate-python-resolvers/SKILL.md
./skills/accelerate-python-resolvers/scripts/accelerator-diagnostics.py
./skills/chalk-evaluations/SKILL.md
./skills/chalk-evaluations/references/compare.md
./skills/chalk-evaluations/references/sandbox.md
./skills/debug-ai-traces/SKILL.md
./skills/debug-plan-cache-misses/SKILL.md
./skills/debug-plan-cache-misses/references/logs.md
./skills/deploy-chalk-function/SKILL.md
./skills/serve-model/SKILL.md
./skills/serve-model/references/benchmark.md
./skills/serve-model/references/deploy.md
./skills/serve-model/scripts/bench.py
FILES

# A local CLI install can succeed even when the upload schema rejects scopes.
python3 - "$plugin" <<'PYTHON'
import json
from pathlib import Path
import sys

source = Path("plugins/chalk")
package = Path(sys.argv[1])
expected = json.loads((source / ".mcp.json").read_text())
scopes = expected["mcpServers"]["chalk"].pop("scopes")
actual = json.loads((package / ".mcp.json").read_text())
server = actual["mcpServers"]["chalk"]
assert set(server) == {"type", "url", "extensions"}, "Unexpected OpenAI MCP settings"
auth = server["extensions"]["com.openai"]["auth"]
assert sorted(auth["baseScopes"]) == sorted(scopes) == ["mcp:read", "mcp:write"]
assert actual == expected, "OpenAI must retain the hosted server and OAuth settings"
for path in package.rglob("*"):
    if path.is_file() and path.name != ".mcp.json":
        assert path.read_bytes() == (source / path.relative_to(package)).read_bytes(), path
PYTHON

export CODEX_HOME="$tmp/codex"
mkdir -p "$CODEX_HOME"
codex plugin marketplace add "$market"
codex plugin add chalk@chalk-ai
codex plugin list --marketplace chalk-ai
codex mcp list --json > "$tmp/servers.json"
python3 - "$tmp/servers.json" <<'PYTHON'
import json
import sys

with open(sys.argv[1]) as f:
    [server] = json.load(f)
assert server["name"] == "chalk" and server["enabled"]
assert server["transport"]["type"] == "streamable_http"
assert server["transport"]["url"] == "https://api.chalk.ai/v1/mcp/sse"
PYTHON
