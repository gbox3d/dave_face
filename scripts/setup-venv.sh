#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../apps/api"
uv sync --frozen --python 3.12 --extra tools
