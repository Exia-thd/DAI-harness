# Proposal: Adopt Upstream Skill and Art-Pipeline Content (Dec 2026)

## Why
The upstream harness shipped 18 commits between 2026-11-27 and 2026-12-17 (about
60k changed lines). Most of it is content: a rewrite of every skill's
`SKILL.md`/`LITE.md` into trigger-only descriptions with scope, verifier and
guardrail contracts; game art production pipelines (per-asset cards, stage prompt
templates, in-context review, host-native image generation, 3D optimization
references); and the scripts and tests behind them. DAI Harness last synced at
2026-11-26. Its skills were written against that older text, so agents routed
through them miss the newer verification and scope rules.

## What Changes
- **Skills**: bring `skills/` up to upstream with a per-file three-way merge
  (`design.md`): 241 skill files change, 44 reference and template files are
  added, and 10 files upstream deleted are removed (old middleware numbering, the
  `_test` skill stub and seven `ui-designer/data` CSVs that nothing reads). Upstream's code-graph tool references are rewritten to the DAI memory
  code graph (`dai-memory impact`, `dai_memory_*`).
- **Art direction**: add `asset-card.py`, `capture-motion-strip.mjs`,
  `identity-drift.py`, `postprocess-gen-asset.py`, `read-check.py`,
  `sprite-anim-qc.py`, `validate-shaders.py`, `game-experience.py`,
  `ui_style_profile.py` and `visual_evidence.py`; update the existing
  art-direction scripts; update `test_asset_lifecycle.py` for the new `--visual-basis` requirement; add the schemas they validate against
  (`game-asset-card`, `game-motion-vfx-contract`, `ui-reference-registry`,
  `ui-style-profile`, `visual-basis`, `visual-evidence-card`, and updates to
  `art-direction-gates` and `concept-packet`); add their unit tests.
  `game_asset_import.py` now rejects any rooted `atlas_json` path: on Windows
  `/etc/passwd` has no drive, so `is_absolute()` let it through to a later check.
- **Docs Hub**: register `game-evaluation-rubric.md`,
  `game-art-production-pipeline.md` and `ux-ui-production-pipeline.md` in
  `.daiharness/docs-manifest.json`.
- **Slop check**: add `scripts/ci/slop-check.py` and its tests as a standalone
  tool that skills call. It is not wired into local CI, because its tracked-file
  policy would flag files DAI Harness tracks on purpose.
- **MCP guardrail**: `ProcessPolicyEvaluator` treats an unexpanded
  `${workspaceFolder}` in `DAIHARNESS_WORKSPACE` as unset and discovers the
  workspace instead (upstream `d2320a23`). `pipeline-manager.ts` already did.

## Impact
- **Affected**: `skills/`, `scripts/art-direction/`, `scripts/ci/slop-check.py`,
  `mcp/src/middleware/guardrail.ts`, `tests/unit_tests/`, `docs/project-state.json`.
- **Review wording follows the DAI kernel**: upstream's skills require a
  "keyless `review-2`" its gate enforces; DAI's `kernel/VERIFY.md` describes a
  signed `review-2` this build does not verify. The merged skills say `review-2`,
  and `quality-gate.md`, `verification.md` and the review clause of
  `pipeline-operating-contract.md` keep their DAI text.
- **Kept as DAI Harness wrote them**: `model-tier.md`, the
  `production-grade` config template and `technical-reference.md` (upstream's
  versions carry its owner's model assignments), `parallel-protocol.md` (its new
  section pins concrete model IDs, which the kernel forbids), the DAI memory layer and code graph
  (`code-intelligence.md`, `session-lifecycle.md`, `project-onboarding.md`,
  `memory-manager/`, `mcp-generator/`, `production-grade` memory lifecycle
  references), the retired `instinct-system/`, and `generated/hook-expert`.
- **Deferred**: 11 skill files whose new upstream text depends on upstream
  features DAI Harness never adopted (`game-test-session.mjs`, `skill_metadata.py`,
  local emulator runners, `memory-hygiene.sh`, the byte-cache contract, the
  Three.js lifecycle fixture, the Pi worker ADR) keep their DAI text:
  `guardrail.md`, `session-deduplication.md`, `game-test-protocol.md`,
  `strategic-compaction/`, `skill-maker/`, `mobile-tester/`,
  `threejs-engineer/SKILL.md`, `eval-engineer/SKILL.md`.
- **Not adopted**: the upstream plugin alias skill (it carries the upstream
  name); upstream's Windows host-runtime port (`2ae5ab09`), which replaces the
  Windows primitives DAI Harness owns (`windows_secure_io.py`, `secure_paths.py`,
  `process_census.py`).
- **Tests adapted**: the ported tests that exercise upstream infrastructure
  DAI Harness does not have were narrowed rather than the infrastructure
  imported: the animation-engineer routing cases (upstream's routing engine is
  three times the size of DAI's and is its own change), the product-factory
  inventory and protocol-catalog checks, and the newer
  `test_creative_direction_skills.py` (DAI's own version is kept). Symlink cases
  skip on hosts without the symlink privilege, as elsewhere in the suite.
- **Separate changes**: the runtime and security hardening (`8ba63525`
  `policy_gate.py`, `7d25ae5c`, and the non-skill half of `a5447892`) touches
  gate and escalation code with its own tests, and is ported on its own.
