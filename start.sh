#!/usr/bin/env sh
# CalcoCad - start on Linux / macOS.
set -e
cd "$(dirname "$0")"
if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv (only once)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  PATH="$HOME/.local/bin:$PATH"
fi
exec uv run --frozen calco "$@"
