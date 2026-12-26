#!/usr/bin/env bash
# Thin compatibility shim -> scripts/mcp/daiharness-mcp-launcher.sh
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "${SCRIPT_DIR}/mcp/daiharness-mcp-launcher.sh" "$@"
