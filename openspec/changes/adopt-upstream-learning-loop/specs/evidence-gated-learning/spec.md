# Evidence-Gated Learning Specification

## ADDED Requirements

### Requirement: Observation Is Opt-In And Bounded
The instinct hook SHALL record nothing unless `DAIHARNESS_INSTINCTS_ENABLED` is
`1` or `true`, and SHALL reject malformed, oversized or recursive events before
retaining anything.

#### Scenario: Default install observes nothing
- **WHEN** the hook runs `observe` with the variable unset
- **THEN** it exits without writing to the pattern store

#### Scenario: Observer bundle is present and current
- **WHEN** `npm run check:observer` runs
- **THEN** it confirms `.daiharness/instincts/observer.mjs` is the build of `observer.ts`

### Requirement: Candidate Intake Never Promotes
`dh_record_learning_candidate` SHALL create at most an unapproved candidate bound
to a finished task's verified evidence, and SHALL leave the active learning
registry unchanged.

#### Scenario: Intake from a finished task
- **WHEN** a task with a locked contract, matching tree and verifier output submits a candidate
- **THEN** the result reports `promoted: false` and the registry bytes are unchanged

### Requirement: Promotion Requires Replay, Review And Rollback
The Learning Foundry SHALL promote a candidate only after an offline replay
shows useful gain without protected regression and an independent review that is
not the candidate's author, and SHALL produce a rollback package for every
promotion.

#### Scenario: Self-review is refused
- **WHEN** the reviewer of a candidate is its author
- **THEN** promotion fails with `LEARNING_SELF_REVIEW`

### Requirement: DAI Ledger Is Not Replaced
The MCP runtime SHALL keep DAI Harness's `trajectory-ledger.ts` and expose
upstream's durable ledger under `durable-trajectory-ledger.ts`.

#### Scenario: Both ledgers keep their tests
- **WHEN** the MCP test suite runs
- **THEN** `trajectory-ledger.test.ts` and `durable-trajectory-ledger.test.ts` both pass
