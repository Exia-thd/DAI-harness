# Design: Adopting Upstream Harness Improvements into DAI Harness

## Architectural Approach
1. **Preserve DAI Harness Runtime Identity**:
   - All runtime paths use `.daiharness/`, env vars use `DAIHARNESS_*`, MCP tools remain `dh_*` (with `fw_` legacy alias), and agent profiles live under `agents/daiharness-*.md`.
   - `test_product_name.py` forbids any tracked file or path from mentioning the upstream project name or the former product name; every ported script, skill wrapper, test, and doc is adapted cleanly to `DAI Harness`.
2. **Preserve Windows-Native Security & Memory Stack**:
   - Keep `windows_secure_io.py`, `secure_paths.py`, `process_census.py`, `dai-memory-plugin`, `mem0-v2.py`, and `trajectory-ledger.ts`.
   - Adapt `pipeline_transition_gate.py` and `skill_eval_receipt.py` to support `.daiharness` state paths and Windows `CREATE_NEW_PROCESS_GROUP` / Job Object or cross-platform subprocess handling cleanly.
   - Do not overwrite DAI Harness's `mcp/src/runtime/` Windows lease/trajectory work; integrate `PipelineTransitionGate` cleanly into `PipelineState.ts`, `PipelineService.ts`, `pipeline-manager.ts`, `tools.ts`, and `core/adapters/ProcessPipelineTransitionGate.ts`.
3. **Truth & Kernel Sync**:
   - Edit `kernel/` sources first (`ENTRY.md`, `SOLVE.md`, `VERIFY.md`, `INDEX.md`) and run `scripts/lite/sync-kernel.py` while preserving the `<!-- aifw-workflow:start -->...<!-- aifw-workflow:end -->` OpenSpec block in `AGENTS.md` / `CLAUDE.md`.
   - Update `product-manifest.json`, `package.json`, `README.md`, `docs/product-overview.md`, `docs/index.md`, `docs/skill-catalog.md`, and `skills/skills-registry.yaml` consistently for 90 canonical skills (`installedCount: 93`).
