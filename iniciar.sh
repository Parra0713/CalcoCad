#!/usr/bin/env sh
# Calco a CAD - arranque en Linux / macOS.
set -e
cd "$(dirname "$0")"
if ! command -v uv >/dev/null 2>&1; then
  echo "Instalando uv (una sola vez)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  PATH="$HOME/.local/bin:$PATH"
fi
exec uv run --frozen calco "$@"
