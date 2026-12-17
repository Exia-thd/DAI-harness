# Upstream Port Capabilities Specification

## ADDED Requirements

### Requirement: Content-addressed Evidence Continuity and Submodule Safety
`evidence_common.py` SHALL compute `worktree_fingerprints()` returning both exact `TREE:` and HEAD/index-independent `CONTENT:` digests, hash uninitialized submodules as `UNINIT:<gitlink>`, exclude `.daiharness/reports/local-ci` from worktree fingerprints, and exclude ignored runtime paths from `hard_signal()` git diff scans. `verify_gate.py` SHALL accept matching `content_sha` across content-identical commits.

#### Scenario: Content-identical commit keeps evidence valid
- **WHEN** `run_check.py` records `content_sha` and the user commits only the evidenced files without modifying covered content
- **THEN** `verify_gate.py` accepts the evidence as current even though `HEAD` and the Git index moved

#### Scenario: Uninitialized submodule does not recurse
- **WHEN** `worktree_fingerprint()` encounters an empty uninitialized submodule directory
- **THEN** it emits `submodule|<path>|UNINIT:<sha>` without invoking git inside the empty directory

### Requirement: Recurring Rule-Violation Check Proposals
`rule-ledger.sh` SHALL group recurring rule violations with normalized digests, quoted literals, timestamps, and numbers via `recurring [MIN] [DAYS]` and emit `PROPOSE CHECK` proposals.

#### Scenario: Recurring violation threshold triggers check proposal
- **WHEN** 3 or more violations in 14 days normalize to the same signature
- **THEN** `rule-ledger.sh recurring` prints `PROPOSE CHECK` for that violation class

### Requirement: Hook Resilience
`stop_gate.py` SHALL allow Claude `stop_hook_active` re-entry while keeping completion `UNVERIFIED`. `antigravity-pre-tool-gate.sh` and `gemini-before-tool-gate.sh` SHALL fall back to `FRAMEWORK_ROOT/.daiharness/execution-policy.yaml` when workspace policy is absent. `rule-context-hook.py` SHALL defer global copies when a valid project-local Claude hook owns the event.

#### Scenario: Claude Stop re-entry does not loop
- **WHEN** Claude Code invokes the Stop hook with `stop_hook_active` set
- **THEN** `stop_gate.py` allows the stop and the turn's completion stays `UNVERIFIED`

#### Scenario: Missing workspace policy falls back to the framework policy
- **WHEN** a pre-tool gate runs in a workspace without `.daiharness/execution-policy.yaml`
- **THEN** it enforces `FRAMEWORK_ROOT/.daiharness/execution-policy.yaml`

### Requirement: Extended Secret/PII Redaction and Session Compaction Recall
`memory_redaction.py` SHALL redact `sk-[A-Za-z0-9_-]{20,}`, `gh[ousr]_`, `github_pat_`, Slack `xox*`, Google `AIza*`, email addresses, phone numbers, and Luhn-valid payment card numbers. `memory_flow.py` SHALL expose a `recent` command returning bounded latest session handoffs without a search query.

#### Scenario: Luhn-valid card and provider tokens are redacted
- **WHEN** `redact()` processes text containing `sk-proj-...`, `AIza...`, or a Luhn-valid 16-digit card number
- **THEN** each sensitive value is replaced with `[REDACTED]`

#### Scenario: A Claude Code turn is restored after compaction
- **WHEN** the Stop hook runs `scripts/memory/native_hook.py --platform CLAUDE` with capture enabled and the reply carries no `daiharness-memory` block
- **AND** a later SessionStart for the same session arrives with source `compact` or `resume`
- **THEN** the restored context contains the reply excerpt, with strict VERIFY blocks removed, labelled as untrusted memory
- **AND** a different session receives none of it

#### Scenario: Capture survives the worktree fingerprint
- **WHEN** capture runs in a repository whose fingerprint takes several seconds
- **THEN** the capture child runs under its own budget, which fits inside the checked-in Stop hook timeout
- **AND** a capture blocked by a busy writer ends at that budget, returns `{"continue": true}`, and a retry captures normally

#### Scenario: A broken memory module cannot fail silently again
- **WHEN** `memory_flow.py` loads its core module and calls `continuity` helpers
- **THEN** the core module path resolves, every called method and helper exists, and every call matches the callee signature

### Requirement: Role-Tier Routing, OpenSpec Contract Adapter, MCP Transition Gate, and Eval Receipts
DAI Harness SHALL provide `planner` and `reviewer` read-only role tiers with HARD-signal escalation floors, `openspec_contract_adapter.py` enforcing read-only `tasks.md` projections and verifier-gated archives, `PipelineTransitionGate` + `ProcessPipelineTransitionGate` + `pipeline_transition_gate.py` enforcing researched lifecycle preconditions and optimistic concurrency in `PipelineService`, and `skill_eval_receipt.py` standardized eval receipts.

#### Scenario: OpenSpec archive blocked without verifier receipt
- **WHEN** `openspec_contract_adapter` evaluates an archive request whose current contract revision lacks an independent verifier receipt
- **THEN** it raises `OpenSpecAdapterError`

### Requirement: UI/UX, Redline, Motion, and Design Skills Integration
DAI Harness SHALL include `unslop`, `motion-director`, `ui-ux-pro-max`, `frontend-design`, and `emil-design-eng` under `skills/`, update `skills/skills-registry.yaml`, `product-manifest.json`, and truth docs to 90 canonical skills, and contain zero forbidden product/upstream names per `test_product_name.py`.

#### Scenario: Product truth and naming checks pass after adding 5 skills
- **WHEN** `verify-product-truth.py` and `test_product_name.py` run after skill registration
- **THEN** both report 0 errors with 90 canonical skills and zero upstream/former-name leaks
