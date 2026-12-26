## 1. Observer

- [x] 1.1 Sync `.daiharness/instincts/`, add `observer.mjs` and `scripts/ci/verify-observer.mjs`
- [x] 1.2 Take upstream's instinct hook (opt-in, bounded, trusted observer path)
- [x] 1.3 Take upstream's corrected `instinct-system` skill text
- [x] 1.4 Pass `npm run check:observer` and `test_instinct_observer.py`

## 2. MCP runtime and Learning Foundry

- [x] 2.1 Three-way merge the upstream MCP tree
- [x] 2.2 Keep DAI's trajectory ledger; add upstream's as `durable-trajectory-ledger.ts`
- [x] 2.3 Keep legacy tool-name normalisation, Codex thread id, Windows rename retry, Windows process facts and DAI's transition gate
- [x] 2.4 `npm ci`, typecheck and the MCP suite pass

## 3. Context protocols

- [x] 3.1 Add `context_packets.py`, `research_decision.py`, `resumable_handoff.py` and their tests
- [x] 3.2 Pass the context-packet tests (recurrence stays DAI's; one git-magic path case is baselined: ':' is not a legal Windows file name)

## 4. Close

- [x] 4.1 Update `docs/project-state.json`
- [x] 4.2 `openspec validate adopt-upstream-learning-loop --strict`
- [x] 4.3 Commit through the gate
