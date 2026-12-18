# December Upstream Port Specification

## ADDED Requirements

### Requirement: Skills Track Upstream Without Losing DAI Ownership
The skills tree SHALL carry the December upstream skill text, rendered through the
DAI Harness rename rules, while files that describe the DAI memory layer, the DAI
code graph or other DAI-owned systems SHALL keep their DAI Harness text.

#### Scenario: Upstream code-graph references become DAI tools
- **WHEN** a merged skill tells the agent to check a symbol's blast radius
- **THEN** it names the DAI memory code graph (`dai-memory impact` or `dai_memory_impact`) and no tracked skill names the replaced tool

#### Scenario: DAI-owned file survives the merge
- **WHEN** upstream rewrote `skills/memory-manager/SKILL.md` for its own memory store
- **THEN** DAI Harness keeps its own `memory-manager` skill text

### Requirement: Skills Reference Only Present Tooling
A ported skill SHALL NOT direct agents to a repository script, test or ADR that is
absent from DAI Harness; such files keep their prior DAI text until the feature
they depend on is adopted.

#### Scenario: Dependency on an unadopted feature
- **WHEN** the upstream text of a skill requires `scripts/runtime/skill_metadata.py`, which DAI Harness does not ship
- **THEN** that skill file keeps its previous DAI Harness text

### Requirement: Art Production Tooling
DAI Harness SHALL ship the art-direction scripts that the December skills invoke
(`asset-card.py`, `identity-drift.py`, `read-check.py`, `sprite-anim-qc.py`,
`postprocess-gen-asset.py`, `capture-motion-strip.mjs`, `validate-shaders.py`)
and the standalone `scripts/ci/slop-check.py`, each with unit tests.

#### Scenario: Skill-invoked script exists and is tested
- **WHEN** the art-director skill instructs an agent to run `scripts/art-direction/asset-card.py`
- **THEN** the script exists and `tests/unit_tests/test_asset_card.py` exercises it

### Requirement: Unexpanded Workspace Variable Is Ignored
`ProcessPolicyEvaluator` SHALL treat a `DAIHARNESS_WORKSPACE` value that still
contains an unexpanded `${...}` template as unset and discover the workspace from
its working directory.

#### Scenario: Host passes `${workspaceFolder}` through literally
- **WHEN** the MCP server starts with `DAIHARNESS_WORKSPACE='${workspaceFolder}'` from its `mcp` directory
- **THEN** the evaluator resolves the nearest ancestor that holds `.daiharness/execution-policy.yaml` and evaluates policy there
