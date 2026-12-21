#!/usr/bin/env bash
# Keep stdout reserved for the language server's JSON-RPC stream.
set -euo pipefail

project_dir="${CLAUDE_PROJECT_DIR:-$PWD}"
if [[ ! -f "$project_dir/chalk.yaml" && ! -f "$project_dir/chalk.yml" ]]; then
  exit 0
fi

# The public installer defaults to ~/.local/bin, which GUI sessions can omit.
if [[ -n "${CHALK_LSP_BIN:-}" ]]; then
  if ! command -v "$CHALK_LSP_BIN" >/dev/null 2>&1; then
    echo "Chalk language support could not start. Set CHALK_LSP_BIN to the installed chalk-lsp executable." >&2
    exit 127
  fi
  exec "$CHALK_LSP_BIN" "$@"
elif command -v chalk-lsp >/dev/null 2>&1; then
  exec chalk-lsp "$@"
elif [[ -x "$HOME/.local/bin/chalk-lsp" ]]; then
  exec "$HOME/.local/bin/chalk-lsp" "$@"
fi

# Language support is optional. The four skills work without the server.
exit 0
