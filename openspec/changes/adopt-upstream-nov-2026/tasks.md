# Tasks: Adopt Upstream Harness Improvements (Nov 2026)

## 1. Group A — Verification, Ledger, Redaction, and Hooks
- [x] 1.1 Port `content_sha`, `UNINIT:<gitlink>`, `.daiharness/reports/local-ci` exclusion, and `hard_signal()` ignored-diff filtering into `scripts/lite/evidence_common.py`, `run_check.py`, and `verify_gate.py`
- [x] 1.2 Assess the upstream `verifier bundle exemption` for HARD fix chains: not applicable and not ported. DAI Harness has no fix-chain validation (`_validate_chain`, `_linked_record_errors`, bundle hashing); `verify_gate.py` uses `_hard_declaration_errors`, which never blocked fixes to verifier modules
- [x] 1.3 Port `stop_hook_active` Claude re-entry fix in `scripts/lite/stop_gate.py`, with its test update in `tests/lite/test_gate.py` (Claude sends `stop_hook_active=false` on the first Stop and `true` on the re-entry)
- [x] 1.4 Port `PROPOSE CHECK` recurring rule violation grouping in `scripts/lite/rule-ledger.sh` and `scripts/lite/rule-refresh.sh`
- [x] 1.5 Port extended redaction patterns in `scripts/memory/memory_redaction.py` and `recent()` in `scripts/memory/memory_flow.py`
- [x] 1.6 Port `FRAMEWORK_ROOT` policy fallback in `antigravity-pre-tool-gate.sh` & `gemini-before-tool-gate.sh`, `rule-context-hook.py` dedupe, and `sync-kernel.py` kernel link/token fixes

## 2. Group B — Routing Tiers, OpenSpec Adapter, MCP Transition Gate, Eval Receipts
- [x] 2.1 Add `agents/daiharness-{scout,builder,expert,planner,reviewer}.md`, `scripts/runtime/claude-subagent-routing.py`, and update `codex-subagent-routing.py`, `.production-grade.yaml`, `model-tier.md`
- [x] 2.2 Add `scripts/runtime/openspec_contract_adapter.py` adapted for `.daiharness` & DAI Harness schemas
- [x] 2.3 Port `PipelineTransitionGate`, `ProcessPipelineTransitionGate`, `scripts/lite/pipeline_transition_gate.py`, and update `PipelineState.ts`, `PipelineService.ts`, `pipeline-manager.ts`, `tools.ts`
- [x] 2.4 Add `scripts/runtime/skill_eval_receipt.py` adapted for DAI Harness

## 3. Group C — UI/UX & Motion Skills and Product Truth
- [x] 3.1 Port `skills/unslop/` and `scripts/art-direction/unslop-{snapshot,story}.mjs` and update `skill_routing.py`
- [x] 3.2 Port `skills/motion-director/` and `scripts/runtime/verify_motion_drawer_artifact.mjs`
- [x] 3.3 Vendor `skills/ui-ux-pro-max/`, `skills/frontend-design/`, and `skills/emil-design-eng/` (brand-scrubbed, `.gitattributes` updated)
- [x] 3.4 Register all 5 new skills in `skills-registry.yaml`, `product-manifest.json`, `kernel/`, `docs/`, `package.json`, `README.md`, and run `sync-kernel.py`

## 4. Verification
- [x] 4.1 Add unit and integration tests (`tests/unit_tests/test_upstream_nov2026_port.py`) and update `mcp/src/state/pipeline-manager.test.ts`
- [x] 4.2 Run `pytest`, `mcp` build + tests, name-leak scan, and OpenSpec validation

## 5. Memory Layer Repair and Native Memory Hook
- [x] 5.1 Load the memory core from `scripts/memory/mem0-v2.py` in `memory_flow.py`; the previous `with_name("scripts/lite/dai_memory.py")` raised `ValueError`, so every capture, context and recent call returned `degraded` since 2026-11-05
- [x] 5.2 Add the continuity helpers the memory core calls (`_lock_exclusive`, `_has_symlink_component`, `_open_writer_lock`) and a validated keyword-only `ttl_seconds` (1 s to 24 h) to `write_checkpoint`
- [x] 5.3 Pin the module wiring with `tests/unit_tests/test_memory_flow_core_module.py` (core module path, called methods, referenced continuity attributes, call signatures, TTL refusal before any write)
- [x] 5.4 Port `scripts/memory/native_hook.py`: Claude Code Stop captures an explicit `daiharness-memory` block or a bounded reply excerpt; SessionStart after `compact`/`resume` restores that session's latest handoffs
- [x] 5.5 Split the child budget by event: `recent` keeps 2 s, capture gets 15 s, because capture fingerprints the worktree (4.6-4.7 s measured on this repository) and a 1.5-2 s budget dropped every real handoff without a sign
- [x] 5.6 Wire the hook into `.claude/settings.json` and `.codex/config.toml` (SessionStart 3 s, Stop 20 s; capture on by default, opt out with `DAIHARNESS_MEMORY_CAPTURE=0`)
- [x] 5.7 Port `tests/unit_tests/test_memory_native_hook.py` and add budget tests; the round-trip test commits once because DAI Harness refuses to fingerprint a repository with no commit
