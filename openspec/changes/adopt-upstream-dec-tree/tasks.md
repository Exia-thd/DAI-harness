## 1. Inventory and merge

- [x] 1.1 List every upstream path outside `skills/` and `evals/` and exclude the not-ported-by-design set
- [x] 1.2 Three-way merge the rest onto the learning-loop worktree; map legacy-prefixed upstream names onto DAI's existing files
- [x] 1.3 Resolve all 85 conflicted files; keep DAI's subsystems whole where it has its own design
- [x] 1.4 Extend the rename rules for the `dai` CLI, its envelopes and completions, the `bin/` launcher and the `dh_` guardrail prefix

## 2. Deferred families

- [x] 2.1 Take out auto-bootstrap and plugin distribution (GitNexus-bound), including CLI wiring and capability entries
- [x] 2.2 Take out the mobile studio and monetization template (payment, HARD/DEEP)
- [x] 2.3 Keep DAI's gate core, memory hooks, host runtime, escalation, hook installer, local CI and READMEs
- [x] 2.4 Keep DAI's routing configuration; add only the agent effort levels (upstream's owner model map and default-on Pi delegation are not taken)
- [x] 2.5 Stage the runtime-support helpers in DAI's MCP installer so the installed server runs without the checkout
- [x] 2.6 Map upstream schema and namespace IDs onto DAI's `dai-harness-*` spelling; restore the evals the full-tree pass skipped (ECC, routing replay, promptfoo)
- [x] 2.7 Drop upstream tests whose subject DAI keeps as its own (local CI, stop gate, evidence core, recurrence memory, hook installer, host runtime, plugin routing)
- [x] 2.8 Fix the DAI bugs the new tests exposed (UTF-8 transport, `python3` on Windows, unregistered `pipeline` skill, missing receipt plugin, ledger rename retry)
- [x] 2.9 Record the Windows-incompatible upstream tests in the baseline with their diagnosis; skip symlink fixtures only on WinError 1314

## 3. Verify

- [x] 3.1 Ruff, format and CLI/MCP typecheck pass
- [x] 3.2 MCP, CLI and Python unit suites show no new failures against the baseline; every remaining failure is fixed or tied to a deferred family
- [x] 3.3 Product-name guard passes; no new GitNexus reference

## 4. Close

- [x] 4.1 Update `docs/project-state.json`
- [x] 4.2 `openspec validate adopt-upstream-dec-tree --strict`
- [x] 4.3 Commit through the gate
