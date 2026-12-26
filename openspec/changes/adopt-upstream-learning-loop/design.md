## Context

Upstream rebuilt its learning layer between September and November 2026 and
hardened the MCP runtime it lives in. DAI Harness's MCP tree has few changes of
its own since the August import: the legacy tool-name prefix, the Codex thread
id, Windows process facts and rename retries, and its own trajectory ledger.

## Goals / Non-Goals

**Goals:** the full observer → intake → foundry loop with upstream's guarantees;
upstream's MCP runtime hardening; DAI's own MCP behaviour preserved.

**Non-Goals:** upstream's Windows job supervisor and host runtime, the product
factory release/outcome tooling beyond what the MCP tools import, Python-side
gate hardening (separate change).

## Decisions

- **Per-file three-way merge**, as for the skills: base is the newest upstream
  version equal to the DAI file, so DAI edits survive and upstream edits apply.
- **Two ledgers, two names.** A conflict whose two sides share no test names is
  two modules, not two edits; DAI's keeps the name it shipped with.
- **Tool-name normalisation stays at the dispatch boundary.** Upstream's new
  dispatch branches compare the canonical name, so a client using the legacy
  prefix reaches the learning and product-intent tools too.

## Risks / Trade-offs

- The MCP runtime changes are security-relevant (containment, sandbox, state
  files) → the full MCP suite and the commit gate run before commit; the
  containment tests come from upstream unchanged.
- `npm` dependency bumps (js-yaml, typescript, overrides) → lockfile from
  upstream, installed with `npm ci`.

## Verification

`npm run typecheck`, the MCP vitest suite, `npm run check:observer`,
`tests/unit_tests/test_instinct_observer.py`, `test_context_packets*.py`,
`test_recurrence*.py`, and the commit gate.
