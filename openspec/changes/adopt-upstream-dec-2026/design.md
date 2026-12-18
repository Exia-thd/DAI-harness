# Design: December Upstream Content Port

## Merge method
Upstream patches no longer apply to DAI Harness: the trees diverged through
renames, the code-graph switch-over and DAI-only edits. Each upstream path is
instead merged file by file:

1. Render every historical upstream version of the file through the DAI Harness
   rename rules (runtime directory, environment prefix, product name, CLI name
   `dai`, repository URL and author handle).
2. **Base** = the newest rendered upstream version equal to the DAI file. When
   none is equal, the version with the fewest differing lines; the difference is
   then DAI's own edit.
3. DAI equals the upstream tip: nothing to do. DAI equals the base: take the tip.
   Otherwise `git merge-file` the three; conflicts take the upstream side, except
   in `middleware-chain.md`, `quality-dashboard.md` and `skills-registry.yaml`,
   where the DAI side holds DAI-specific wording or a deliberate omission.
4. Upstream deletions apply only when the DAI file equals a known upstream
   version, so a DAI-only edit is never lost.

## Ownership boundaries
DAI Harness replaced the upstream code graph with the DAI memory layer
(`vendor/dai-memory`). Files that describe that layer stay DAI-owned and are
restored after the merge. Elsewhere, upstream's code-graph references are
rewritten to the DAI tools. No tracked file names the old tool afterwards.

A skill may not point agents at a script or test that does not exist. After the
merge every repository path that the new text references was checked: the
December scripts are ported with the skills; the files that depend on older
upstream features keep their DAI text until those features are evaluated.

## Verification
- `tests/unit_tests/test_product_name.py`: no upstream name in tracked files.
- `tests/unit_tests/test_markdown_fences.py`: every Markdown fence pairs.
- The ported art-direction, schema and slop-check tests, plus the existing
  skill-content tests (`test_creative_direction_skills.py`, `test_art_pipeline.py`).
- `mcp/src/middleware/guardrail.test.ts`: workspace discovery with the variable
  unset and with an unexpanded `${workspaceFolder}`.
