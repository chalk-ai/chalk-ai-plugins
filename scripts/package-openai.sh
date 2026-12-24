#!/usr/bin/env bash
# Keep the existing release command for CI and local builds.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 scripts/package.py openai
