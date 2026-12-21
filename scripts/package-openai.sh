#!/usr/bin/env bash
# Only ship the shared skills, icon and Codex manifest. Claude loads its
# language server directly from GitHub.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -n "$(git status --porcelain -- plugins/chalk)" ]]; then
  echo "Commit the plugin changes before packaging. This command archives HEAD." >&2
  exit 1
fi

mkdir -p dist
git archive --format=zip --output=dist/chalk-openai.zip HEAD:plugins/chalk \
  .codex-plugin/plugin.json assets/icon.png skills
