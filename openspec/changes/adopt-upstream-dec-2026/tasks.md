# Tasks: Adopt Upstream Skill and Art-Pipeline Content (Dec 2026)

## 1. Skills
- [x] 1.1 Merge `skills/` file by file against the rendered upstream history (`design.md`)
- [x] 1.2 Restore DAI-owned files and drop the upstream alias skill
- [x] 1.3 Rewrite upstream code-graph references to the DAI memory code graph
- [x] 1.4 Keep DAI text for the 11 files that depend on unadopted upstream features
- [x] 1.5 Pass `test_product_name.py`, `test_markdown_fences.py` and the skill-content tests
- [x] 1.7 Align review wording with the DAI kernel (`review-2`, not upstream's keyless record)
- [x] 1.6 Keep DAI text where upstream pins its own models (`model-tier.md`, config template, `technical-reference.md`, `parallel-protocol.md`)

## 2. Art direction and slop check
- [x] 2.1 Sync `scripts/art-direction/` and add `scripts/ci/slop-check.py` without upstream names
- [x] 2.2 Port the schemas and tests the new scripts need; narrow tests that exercise unadopted upstream infrastructure
- [x] 2.3 Reject rooted `atlas_json` paths on Windows in `game_asset_import.py`
- [x] 2.4 Register the new protocols in `.daiharness/docs-manifest.json`
- [x] 2.5 Pass the ported test files

## 3. MCP guardrail
- [x] 3.1 Ignore an unexpanded `${...}` workspace variable in `ProcessPolicyEvaluator`
- [x] 3.2 Pass `guardrail.test.ts`, including the `${workspaceFolder}` case

## 4. Close
- [x] 4.1 Update `docs/project-state.json`
- [x] 4.2 `openspec validate adopt-upstream-dec-2026 --strict`
- [ ] 4.3 Commit through the local CI gate
