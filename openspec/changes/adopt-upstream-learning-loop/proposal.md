## Why

DAI Harness inherited a learning layer that has never learned anything. The
instinct observer was never built (`observer.mjs` did not exist, and the hook
swallowed the failure), the skill documented a hook shape Claude Code rejects,
and there was no path from an observed pattern to a reviewed, reversible change.
Upstream has since rebuilt the layer end to end: a bounded, opt-in observer; an
intake that turns a finished task's verified evidence into a candidate; and a
Learning Foundry that is the only authority allowed to promote a candidate,
after offline replay and independent review, with a rollback package. The MCP
runtime it runs inside was hardened in the same period. DAI Harness should
have the same loop, and the same guarantees around it.

## What Changes

- **Observer**: bring `.daiharness/instincts/` to upstream, ship the built
  `observer.mjs` with `scripts/ci/verify-observer.mjs` (`npm run check:observer`),
  and take upstream's hook: observation is off unless
  `DAIHARNESS_INSTINCTS_ENABLED=1`, inputs are capped and hashed before they are
  kept, the observer is resolved only from the install or the hook's own
  repository, and `health` reports degraded persistence instead of hiding it.
- **Learning Foundry**: add `learning-foundry.ts` and its runtime (sanitised
  trajectory summaries → clusters → candidate lessons → offline replay →
  independent review → registry compare-and-swap promotion → rollback), the
  native learning adapter (`dh_record_learning_candidate`, which only ever
  writes an unapproved candidate) and `ExecutionContainment`, which admits the
  learning tool as a bounded proposal and nothing more.
- **MCP runtime**: take the rest of upstream's MCP tree that the foundry runs
  inside: the runtime lifecycle and coordinator, the policy-ready tool gateway,
  runtime checkpoints, product-intent tools, the containment and sandbox
  hardening (`security-utils.ts`, `tool-sandbox.ts`, context offload, quality
  gate, webhook publisher, model-call gateway) and the state-file hardening.
- **Context protocols**: add `context_packets.py`, `research_decision.py` and
  `resumable_handoff.py`, and the recurrence tests.
- **Kept as DAI Harness wrote it**: `mcp/src/runtime/trajectory-ledger.ts` is
  DAI's own in-memory ledger and lifecycle scope, unrelated to upstream's file of
  the same name; upstream's durable ledger is added as
  `durable-trajectory-ledger.ts` and the foundry imports it from there. The MCP
  tool-name normalisation for the legacy prefix, the Codex thread id fallback,
  the Windows rename retry in the state repository, DAI's Windows process facts
  in the lifecycle lease and DAI's pipeline transition gate (upstream's needs
  its Windows job supervisor, which DAI does not adopt) stay.

## Capabilities

### New Capabilities
- `evidence-gated-learning`: opt-in observation, outcome-bound candidate intake
  and reviewed, reversible promotion.

### Modified Capabilities

## Impact

`mcp/` (sources, tests, package manifest), `.daiharness/instincts/`,
`scripts/hooks/daiharness-instinct-hook.sh`, `scripts/runtime/` (three new
modules), `skills/instinct-system/`, new unit tests. No change to the kernel,
the stop gate or the commit gate.
