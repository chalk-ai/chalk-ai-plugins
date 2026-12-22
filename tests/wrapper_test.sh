#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
wrapper="$root/plugins/chalk/scripts/chalk-lsp.sh"
test -x "$wrapper"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
unset CHALK_LSP_BIN
export HOME="$tmp/home" PATH=/usr/bin:/bin
export CLAUDE_PROJECT_DIR="$tmp/chalk project"
mkdir -p "$CLAUDE_PROJECT_DIR" "$HOME/.local/bin"
cd "$tmp"

cat > "$HOME/.local/bin/chalk-lsp" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "$0" "$@" > "$HOME/invocation"
MOCK
chmod +x "$HOME/.local/bin/chalk-lsp"

# No server outside Chalk projects, even when one is installed.
"$wrapper"
test ! -e "$HOME/invocation"

touch "$CLAUDE_PROJECT_DIR/chalk.yaml"
"$wrapper" --example "two words"
printf '%s\n' "$HOME/.local/bin/chalk-lsp" --example "two words" | diff - "$HOME/invocation"

mv "$CLAUDE_PROJECT_DIR/chalk.yaml" "$CLAUDE_PROJECT_DIR/chalk.yml"
mv "$HOME/.local/bin/chalk-lsp" "$tmp/chalk-lsp"
PATH="$tmp:$PATH" "$wrapper" from-path
printf '%s\n' "$tmp/chalk-lsp" from-path | diff - "$HOME/invocation"

cp "$tmp/chalk-lsp" "$tmp/override"
cd "$CLAUDE_PROJECT_DIR"
unset CLAUDE_PROJECT_DIR
CHALK_LSP_BIN="$tmp/override" PATH="$tmp:$PATH" "$wrapper" from-override
printf '%s\n' "$tmp/override" from-override | diff - "$HOME/invocation"

# A missing optional installation is a no-op. A bad explicit override fails.
unset CHALK_LSP_BIN
"$wrapper"
code=0
CHALK_LSP_BIN="$tmp/missing" "$wrapper" 2>/dev/null || code=$?
test "$code" = 127
echo "Chalk LSP launcher checks passed."
