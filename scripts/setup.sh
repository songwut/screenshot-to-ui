#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
command -v uv >/dev/null 2>&1 || {
  echo "uv is required. Install from https://docs.astral.sh/uv/"
  exit 1
}
uv python install 3.11
uv sync --extra dev
echo "Setup complete. Copy .env.example to .env and configure your model endpoint."
