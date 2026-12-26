# Upstream Parity Specification

## ADDED Requirements

### Requirement: Upstream Content Carries DAI Harness Names
Every file taken from upstream SHALL use DAI Harness names: the product name,
the `.daiharness` state directory, the `dai` CLI binary and `dai.*` envelopes,
and the `dh_` MCP tool prefix. No tracked file SHALL name the upstream project.

#### Scenario: Product-name guard passes on the merged tree
- **WHEN** `pytest tests/unit_tests/test_product_name.py` runs on the merged tree
- **THEN** it reports no tracked file or path naming the upstream project

#### Scenario: MCP state tools are not treated as shell commands
- **WHEN** the guardrail evaluates a `dh_*` MCP state tool whose arguments contain `rm -rf`
- **THEN** the policy check receives no shell subject and the call is not blocked as a shell deny match

### Requirement: Deferred Families Are Removed Whole
A subsystem that cannot run on DAI Harness as upstream wrote it SHALL be left
out entirely: its files, the references to it from merged files and its
manifest entries. The proposal SHALL name every deferred family.

#### Scenario: Removed bootstrap leaves no dangling reference
- **WHEN** the CLI is typechecked and built after the auto-bootstrap family is removed
- **THEN** both succeed and no merged source imports a removed module

#### Scenario: Capability evidence resolves
- **WHEN** `docs/capability-maturity.json` is read after the merge
- **THEN** every listed evidence path exists in the tree

### Requirement: DAI Subsystems Are Not Partially Merged
Where DAI Harness has its own design for a subsystem (evidence gate, memory
layer, host runtime, hook installer, local CI), the DAI file SHALL be kept
whole rather than combined hunk by hunk with upstream's.

#### Scenario: Gate core stays DAI's
- **WHEN** the merged tree is compared with the base for `scripts/lite/verify_gate.py`, `stop_gate.py`, `evidence_common.py`, `review_attest.py` and `continuity_check.py`
- **THEN** `verify_gate.py`, `evidence_common.py` and `review_attest.py` are unchanged, and `stop_gate.py` and `continuity_check.py` differ only by pinning their subprocess transport to UTF-8

### Requirement: No GitNexus Dependency Is Reintroduced
Merged files SHALL NOT add a GitNexus adapter, index requirement or test
expectation; code-graph references SHALL use the DAI memory layer.

#### Scenario: Docs manifest adapter
- **WHEN** `.daiharness/docs-manifest.json` is read
- **THEN** its adapters name `dai_memory` and not `gitnexus`

### Requirement: Upstream Tests Follow Their Subject
An upstream test SHALL be taken only when the code it exercises is in the
tree. A test of a module DAI Harness keeps as its own SHALL NOT be taken; a
taken test that cannot pass on the Windows host as written SHALL be recorded
in the baseline with its diagnosis, never skipped silently.

#### Scenario: Baselined failures carry a reason
- **WHEN** `tests/known_failures.txt` is read after the merge
- **THEN** every entry added by this change falls under a commented diagnosis in the file header

#### Scenario: Missing symlink privilege is a skip, not a failure
- **WHEN** a test fails only because creating its symlink fixture raised WinError 1314 on Windows
- **THEN** the test is reported as skipped with that reason, and any other error still fails it

### Requirement: Identifiers Use DAI Spelling
Schema and namespace identifiers taken from upstream SHALL use DAI Harness's
`dai-harness-<name>/vN` spelling wherever DAI already defines that identifier.

#### Scenario: Evaluation scenarios load
- **WHEN** the skill-quality loader reads a scenario file taken from upstream
- **THEN** its `schema` is `dai-harness-skill-eval-scenario/v1` and it is accepted
