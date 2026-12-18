# Tasks: Turn-Scoped Stop Admission

## 1. Baseline module
- [x] 1.1 Add `scripts/lite/turn_scope.py` with `capture_turn()` and `files_changed_this_turn()`, storing baselines through `secure_paths.SecureDir` on both platforms
- [x] 1.2 Refuse redirected directories and files, and on Windows a baseline directory outside the user profile

## 2. Hook wiring
- [x] 2.1 Capture the baseline on `UserPromptSubmit` in `scripts/lite/rule-context-hook.py`, failing open with a stderr notice
- [x] 2.2 Narrow `scripts/lite/stop_gate.py` file selection to the turn scope, computed from the raw host payload, with the whole-worktree fallback on `None`
- [x] 2.3 Register the `UserPromptSubmit` hook in `.claude/settings.json` and `.codex/config.toml`

## 3. Verification
- [x] 3.1 Add `tests/unit_tests/test_turn_scope.py`: narrowing, Claude session fallback, in-turn edit, deletion, staging, commit, recapture, missing, foreign, expired, corrupt and linked baselines, git failure, and an explicit claim
- [x] 3.2 Add Windows coverage: a junction in place of the baseline directory keeps the conservative scope
- [x] 3.3 Run the hook-schema, stop-gate and turn-scope suites and the commit gate
