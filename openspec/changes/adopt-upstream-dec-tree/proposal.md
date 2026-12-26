## Why

The December skill port covered `skills/` and the art pipeline. An inventory of
the rest of the upstream tree found about four hundred files DAI Harness never
received, plus several hundred that had moved on since the last port: the Pi
worker, the game-test runtime, the product factory and its benchmark CLI, the
ECC replay and routing modules, skill evaluation, a single-process policy gate,
CI verifiers and the documentation that describes them. DAI Harness is meant to
carry everything upstream has, so this change brings that tree across. It does
this in one pass, file by file, with a three-way merge against the last common
base. Where upstream's version cannot run on DAI Harness as written, it waits
for its own change instead of landing half-adapted.

## What Changes

- **Added from upstream** (renamed to DAI Harness throughout): the optional Pi
  worker (`integrations/pi/`, `src/cli/src/delegation/`, ADR), the game-test
  runtime (`scripts/runtime/game-test-*.mjs`, `playwright_chromium.mjs`,
  `game_product_eval.py`, `tests/game/`, `tests/runtime/`), the product factory
  (`product-factory/`, `scripts/product_factory/`, `src/cli/src/bench/`), ECC
  replay and routing (`agent_loop_replay.py`, `plan_runtime.py`,
  `jev_adapter.py`, `local_routing.py`, `verify-ecc-evidence.sh`, H2–H5
  verifiers), skill evaluation (`skill_eval_*.py`, `skill_metadata.py`,
  `tests/linux_skill_eval/`), the single-process policy gate (`policy_gate.py`
  and its hardening tests), upstream's Windows host modules as new files
  (`windows_*.py`, `host_admission_broker.py`) for the code that imports them,
  and the remaining CI verifiers.
- **Merged**: kernel, routing configuration (`.production-grade.yaml`, agent
  efforts), docs, workflows, schemas, CLI and MCP sources, and the tests that
  cover them. The kernel files `CLAUDE.md`, `AGENTS.md` and `GEMINI.md` are
  regenerated from the merged kernel.
- **Rename rules extended**: the upstream CLI is `forge`; DAI Harness ships it
  as `dai`. Command lines, CLI envelopes (`dai.*`), completion files, the
  `bin/` launcher and the legacy `fw_` tool prefix in the MCP guardrail and
  `production-grade` skill now map to DAI Harness names. Files whose upstream
  names carried the legacy prefixes are synced onto DAI's existing names.
- **Fixed while merging** (bugs the new tests exposed in DAI Harness): the
  stop gate and docs continuity check decoded subprocess text with the
  Windows code page, so Vietnamese text broke them; Node scripts and tests
  called `python3`, which is the Microsoft Store stub on Windows; the
  `pipeline` skill was never registered, so product-truth verification already
  failed on `main`; `pytest_receipts.py` read a receipt plugin that was not in
  the tree; the durable ledger now retries a Windows rename that a concurrent
  reader holds; the guardrail's Windows policy deadline is 15s, since one
  real check took 5.2s.
- **Kept as DAI Harness wrote it**: the evidence gate core (`verify_gate.py`,
  `stop_gate.py`, `evidence_common.py`, `review_attest.py`, `turn_scope.py`,
  `continuity_check.py`), the memory hooks, DAI's host-resource runtime and
  escalation, the hook installer family, `local-ci.py` (plus one new
  `mcp-emit` step), the READMEs, `verify-wiki-drift.sh` and the code-graph
  adapter names (`dai_memory`, never `gitnexus`).

### Deferred to their own changes

- **Auto-bootstrap and plugin distribution**: upstream's bootstrap manager
  installs and requires a GitNexus index. DAI Harness dropped GitNexus, so this
  has to be rebuilt on the DAI memory layer first; the plugin packages and the
  `daiharness` entry skill are built on it and wait with it.
- **Mobile studio and monetization template**: the runtime handles in-app
  purchase entitlements. Payment work is mandatory HARD/DEEP and gets its own
  change with independent review.
- **Gate model, memory hooks, host runtime, hook installer**: upstream moved
  each of these in a direction that differs from DAI's own design (keyless
  review, its own memory capture, a Windows job supervisor in place of DAI's
  Windows primitives, a renamed policy key). Each needs a design decision, not
  a merge.
- **Not ported by design**: mem0 and upstream's memory scripts, GitNexus
  guides and skills, the legacy Cursor code-graph launcher, the docs-site `.gitignore`
  (it would hide every new Markdown file under `docs/`), and upstream's
  `docs/archive` and `docs/plans` history.

## Capabilities

### New Capabilities
- `upstream-parity`: how DAI Harness takes upstream's tree and what it refuses
  to take unchanged.

### Modified Capabilities

## Impact

Most of the tree outside `skills/`. CLI binary and envelopes keep the `dai`
name; MCP tool names keep `dh_`. No change to the evidence gate, the stop gate
semantics or the memory layer.
