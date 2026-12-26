#!/usr/bin/env bash
#────────────────────────────────────────────────────────────────────────────
# DAI Harness Instinct Hook Integration
#────────────────────────────────────────────────────────────────────────────
# Purpose: Hook that observes tool calls and learns patterns
# Install: Add to Claude Code hooks or call from MCP server
#
# Usage:
#   ./daiharness-instinct-hook.sh observe <tool> <args_json> [success]
#   ./daiharness-instinct-hook.sh promote [session_id]
#   ./daiharness-instinct-hook.sh status
#   ./daiharness-instinct-hook.sh health
#────────────────────────────────────────────────────────────────────────────

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DAIHARNESS_DIR="${DAIHARNESS_DIR:-$HOME/.daiharness}"
REPO_INSTINCTS_DIR="$(cd "${SCRIPT_DIR}/../../.daiharness/instincts" 2>/dev/null && pwd || echo "")"

WORKSPACE_ROOT="${DAIHARNESS_WORKSPACE:-$PWD}"
DAIHARNESS_INSTALL="${HOME}/.daiharness"

if [[ -d "${WORKSPACE_ROOT}/.daiharness/instincts" ]]; then
    INSTINCTS_DIR="${WORKSPACE_ROOT}/.daiharness/instincts"
elif [[ -d "${DAIHARNESS_INSTALL}/instincts" ]]; then
    INSTINCTS_DIR="${DAIHARNESS_INSTALL}/instincts"
else
    INSTINCTS_DIR="${WORKSPACE_ROOT}/.daiharness/instincts"
fi

# Security: resolve observer.mjs strictly from the trusted framework install
# or this hook's own repository directory — never execute an arbitrary workspace file.
OBSERVER_EXE=""
if [[ -f "${DAIHARNESS_INSTALL}/instincts/observer.mjs" && ! -L "${DAIHARNESS_INSTALL}/instincts/observer.mjs" ]]; then
    OBSERVER_EXE="${DAIHARNESS_INSTALL}/instincts/observer.mjs"
elif [[ -n "${REPO_INSTINCTS_DIR}" && -f "${REPO_INSTINCTS_DIR}/observer.mjs" && ! -L "${REPO_INSTINCTS_DIR}/observer.mjs" ]]; then
    OBSERVER_EXE="${REPO_INSTINCTS_DIR}/observer.mjs"
fi

STORE_PATH="${DAIHARNESS_INSTINCTS_STORE:-$INSTINCTS_DIR/store.json}"
NODE_PATH="${DAIHARNESS_DIR}/node_modules"

main() {
    local action="${1:-}"
    
    case "${action}" in
        observe)
            if [[ "${DAIHARNESS_INSTINCTS_ENABLED:-0}" != "1" && "${DAIHARNESS_INSTINCTS_ENABLED:-0}" != "true" ]]; then
                exit 0
            fi
            local tool="${2:-}"
            local args="${3:-}"
            if [[ -z "${args}" ]]; then
                args='{}'
            fi
            local success="${4:-}"
            local session_id="${DAIHARNESS_SESSION_ID:-default}"
            local project_root="${DAIHARNESS_WORKSPACE:-$PWD}"
            
            observe_tool_call "${tool}" "${args}" "${success}" "${session_id}" "${project_root}"
            ;;
        promote)
            promote_patterns
            ;;
        status)
            show_status
            ;;
        health)
            show_health
            ;;
        stats)
            show_stats
            ;;
        clear)
            clear_store
            ;;
        *)
            echo "Usage: $0 {observe|promote|status|health|stats|clear}"
            exit 1
            ;;
    esac
}

observe_tool_call() {
    local tool="$1"
    local args="$2"
    local success="$3"
    local session_id="$4"
    local project_root="$5"
    
    if [[ "${success}" != "true" ]]; then
        success="false"
    fi
    
    local node_cmd="node"
    if [[ -x "${NODE_PATH}/.bin/node" ]]; then
        node_cmd="${NODE_PATH}/.bin/node"
    fi

    if [[ -n "${OBSERVER_EXE}" ]] && command -v "${node_cmd}" &>/dev/null; then
        "${node_cmd}" "${OBSERVER_EXE}" observe-args "${tool}" "${args}" "${success}" "${session_id}" "${project_root}" || true
    else
        echo "[InstinctHook] Warning: observer executable or node unavailable (state: unsupported)" >&2
    fi
}

promote_patterns() {
    echo "Notice: Automatic frequency promotion is deprecated. Gated learning promotion is managed exclusively through Learning Foundry review gates."
}

show_status() {
    local project_root="${DAIHARNESS_WORKSPACE:-$PWD}"
    if [[ -n "${OBSERVER_EXE}" ]] && command -v node &>/dev/null; then
        node "${OBSERVER_EXE}" status "${project_root}"
    else
        show_status_fallback
    fi
}

show_status_fallback() {
    echo "═══ Instinct System Status ═══"
    echo ""
    echo "Hook State:   unsupported (missing observer.mjs or node)"
    echo "Enabled:      ${DAIHARNESS_INSTINCTS_ENABLED:-0}"
    echo "Store:        ${STORE_PATH}"
}

show_health() {
    local project_root="${DAIHARNESS_WORKSPACE:-$PWD}"
    if [[ -n "${OBSERVER_EXE}" ]] && command -v node &>/dev/null; then
        node "${OBSERVER_EXE}" health "${project_root}"
    else
        cat << EOF_HEALTH
{
  "hookId": "daiharness-instinct-hook",
  "version": "1.1.0",
  "state": "unsupported",
  "lastRun": null,
  "counters": { "observed": 0, "processed": 0, "failed": 0, "skipped": 0 },
  "lastSkipReason": "missing_executable",
  "lastError": "observer.mjs not found"
}
EOF_HEALTH
    fi
}

show_stats() {
    show_status
}

clear_store() {
    local project_root="${DAIHARNESS_WORKSPACE:-$PWD}"
    if [[ -n "${OBSERVER_EXE}" ]] && command -v node &>/dev/null; then
        node "${OBSERVER_EXE}" clear "${project_root}"
    fi
}

main "$@"
