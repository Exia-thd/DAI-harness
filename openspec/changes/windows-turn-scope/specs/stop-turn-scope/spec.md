# Stop Turn Scope Specification

## ADDED Requirements

### Requirement: Turn Baseline Narrows Stop Admission
The prompt hook SHALL record a baseline of dirty paths when a host turn begins, and the Stop gate SHALL require completion evidence only for code paths that changed since that baseline.

#### Scenario: Read-only turn in a dirty worktree
- **WHEN** a code file was already modified before the turn began and the turn changes nothing
- **THEN** the Stop gate allows the stop with `no_code_changes` and requires no evidence

#### Scenario: Edit made during the turn
- **WHEN** the turn modifies a code file, including one that was already dirty, deletes it, stages it, or commits a change to it
- **THEN** that path is in scope and the Stop gate requires completion evidence

#### Scenario: Claude Code session without a turn id
- **WHEN** the prompt and Stop payloads carry `session_id` and no `turn_id`
- **THEN** the baseline is keyed by the session and replaced on each prompt, and narrowing applies

### Requirement: Unproven Scope Stays Conservative
`files_changed_this_turn()` SHALL return `None`, and the Stop gate SHALL use the whole-worktree scope, whenever the baseline cannot be trusted.

#### Scenario: Missing, foreign, expired or corrupt baseline
- **WHEN** no baseline exists for the exact session and turn, or it belongs to another session or workspace, is older than 2 hours, or does not parse
- **THEN** the whole worktree is in scope

#### Scenario: Git failure
- **WHEN** any git command fails while computing the scope
- **THEN** the result is `None`, never an empty change list

#### Scenario: Explicit completion claim
- **WHEN** the reply contains a `VERIFY` marker
- **THEN** the Stop gate validates evidence regardless of the narrowed scope

### Requirement: Redirection-Safe Baseline Storage on Windows and POSIX
Baseline reads and writes SHALL go through `secure_paths.SecureDir`, refusing any symlink or reparse point in the baseline directory chain or in place of the baseline file.

#### Scenario: Redirected baseline directory
- **WHEN** `.daiharness/runtime/turn-scopes` is a symlink, or a junction on Windows
- **THEN** no baseline is written or read through it and the Stop gate uses the whole-worktree scope

#### Scenario: Linked baseline file
- **WHEN** the baseline file has been replaced by a link
- **THEN** it is not read and the whole worktree is in scope

#### Scenario: Windows directory outside the user profile
- **WHEN** the workspace lies outside the current user's profile on Windows
- **THEN** no baseline is used, because its privacy cannot be verified there
