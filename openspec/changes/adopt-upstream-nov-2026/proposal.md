# Proposal: Adopt Upstream Harness Improvements (Nov 2026)

## Why
The upstream harness repository shipped 23 commits between 2026-11-07 and 2026-11-26 containing high-value verification hardening, rule-recurrence automation, secret/PII redaction, model role-tier routing, OpenSpec contract enforcement, MCP pipeline transition gating, and UI/motion design skills. DAI Harness previously synced up to 2026-11-01 (`919901c`) and subsequently hardened Windows-native runtime security and trajectory ledger support. Porting these net-new capabilities closes verification/hook edge cases and brings the workflow, routing, and design gates up to date while preserving DAI Harness identity and Windows compatibility.

## What Changes
- **Group A (Verification, Gates, Ledger, Redaction, Hooks)**:
  - Add `content_sha` (`worktree_fingerprints`) and uninitialized submodule `UNINIT:<gitlink>` handling to `evidence_common.py`, `run_check.py`, and `verify_gate.py`; exclude `.daiharness/reports/local-ci` from fingerprints and ignored/runtime diffs from `hard_signal()`.
  - Add `PROPOSE CHECK` recurring-violation grouping (`rule-ledger.sh recurring` + `rule-refresh.sh`).
  - Expand `memory_redaction.py` token/PII/Luhn-card patterns and add `memory_flow.py recent()` for compaction/resume restoration.
  - Repair the memory layer, which had returned `degraded` for every call since 2026-11-05: load the core from `mem0-v2.py`, add the continuity helpers it calls, and accept a validated `ttl_seconds` in `write_checkpoint`.
  - Add `scripts/memory/native_hook.py` and wire it into Claude Code and Codex hooks, so each turn's handoff is captured on Stop and restored after compaction or resume. Capture runs under a longer budget than reads because it fingerprints the worktree.
  - Add `FRAMEWORK_ROOT` policy fallback in `antigravity-pre-tool-gate.sh` and `gemini-before-tool-gate.sh`, `stop_hook_active` re-entry safety in `stop_gate.py`, hook deduping in `rule-context-hook.py`, and `kernel/` link repair in `sync-kernel.py`.
- **Group B (Routing, OpenSpec Contract, MCP Transition Gate, Eval Receipts)**:
  - Add `planner` and `reviewer` role tiers (`agents/daiharness-*.md`, `claude-subagent-routing.py`, enhanced `codex-subagent-routing.py`, `.production-grade.yaml`, `model-tier.md`) with HARD-signal capability floor.
  - Add `scripts/runtime/openspec_contract_adapter.py` enforcing read-only `tasks.md` projection, revision-bound independent verifier receipts before archive, and sanitized reviewer packets.
  - Add `PipelineTransitionGate` port, `ProcessPipelineTransitionGate` adapter, `scripts/lite/pipeline_transition_gate.py`, and lifecycle concurrency/cancellation hardening in `PipelineService.ts`, `PipelineState.ts`, `pipeline-manager.ts`, and `tools.ts`.
  - Add `scripts/runtime/skill_eval_receipt.py` standardized receipt/event schema with explicit `"unknown"` unobserved metrics and error-category separation.
- **Group C (UI/UX & Motion Skills)**:
  - Add `skills/unslop/` + `scripts/art-direction/unslop-snapshot.mjs` and `unslop-story.mjs` (promoted to mandatory UI gate in routing and docs).
  - Add `skills/motion-director/` + `scripts/runtime/verify_motion_drawer_artifact.mjs`.
  - Vendor `skills/ui-ux-pro-max/`, `skills/frontend-design/`, and `skills/emil-design-eng/` with DAI Harness `LITE.md` overlays and update `skills/skills-registry.yaml`, `product-manifest.json`, `kernel/INDEX.md`, and truth docs to 90 canonical skills.

## Impact
- **Affected subsystems**: `scripts/lite/`, `scripts/memory/`, `scripts/runtime/`, `scripts/art-direction/`, `mcp/src/`, `agents/`, `skills/`, `kernel/`, `docs/`, `product-manifest.json`, `package.json`, `tests/`.
- **Not ported**: the upstream verifier bundle exemption for HARD fix chains. DAI Harness has no fix-chain validation for it to relax.
- **Privacy**: captured handoffs stay in the workspace's own `.daiharness/` store, pass through `memory_redaction.py`, expire after 24 h, and are injected only as untrusted context. Capture is on by default; `DAIHARNESS_MEMORY_CAPTURE=0` or `DAIHARNESS_SKIP_MEM0=1` turns it off.
- **Non-goals**: Replacing DAI Harness's Windows-native security/process primitives (`windows_secure_io.py`, `secure_paths.py`, `process_census.py`) or `dai-memory-plugin` / `mem0-v2.py` / `trajectory-ledger.ts` architecture.
