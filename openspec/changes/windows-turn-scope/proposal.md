# Proposal: Turn-Scoped Stop Admission on Windows and POSIX

## Why
The Stop gate decides whether a turn must present completion evidence by asking which files are dirty. It asks about the whole worktree. A turn that only answers a question in a worktree that was already dirty therefore has to produce evidence for edits it did not make, or it is blocked. On a long-lived working copy that is most turns.

The upstream harness solved this on 2026-10-15 with a per-turn baseline: the prompt hook records the dirty paths and their content when the turn begins, and the Stop gate considers only what changed since. DAI Harness never adopted it. The upstream version also refuses to run on Windows, because it anchors the baseline directory with `O_NOFOLLOW` directory descriptors, which Windows does not have. On Windows it keeps the whole-worktree scope.

DAI Harness already has the Windows primitive that this needs. `secure_paths.SecureDir` verifies every path component, refuses any reparse point (junctions included), and pins the directory chain with handles that deny rename and delete while they are held.

## What Changes
- Add `scripts/lite/turn_scope.py`: `capture_turn()` writes a per-turn baseline under `.daiharness/runtime/turn-scopes`, and `files_changed_this_turn()` returns the paths changed since it, or `None` when the baseline is missing, unsafe, expired or mismatched, or git fails. All baseline I/O goes through `SecureDir`, so the same code runs on POSIX and Windows.
- `rule-context-hook.py` captures the baseline on `UserPromptSubmit`. Failure is reported on stderr and never blocks the prompt.
- `stop_gate.py` narrows its file list to `files_changed_this_turn()` when it returns a list, and keeps the whole-worktree scope when it returns `None`. The turn scope reads the raw host payload, before evidence discovery rewrites `turn`.
- `.claude/settings.json` and `.codex/config.toml` run the prompt hook on `UserPromptSubmit`.
- Tests cover narrowing, every conservative fallback, and Windows-specific redirection (a junction in place of the baseline directory).

## Impact
- **Affected files**: `scripts/lite/turn_scope.py` (new), `scripts/lite/rule-context-hook.py`, `scripts/lite/stop_gate.py`, `.claude/settings.json`, `.codex/config.toml`, `tests/unit_tests/test_turn_scope.py` (new), `docs/project-state.json`.
- **Security boundary**: the change can only narrow which files demand evidence, and only with a baseline that matches the exact host session and turn, is younger than 2 hours, and was read through a verified, non-redirected directory. Every other case keeps the current behaviour. A same-user process that can write the baseline directory can also edit the worktree directly, so the baseline does not widen what such a process can do.
- **Windows trust basis**: Windows has no permission bits for the private-mode check, so the baseline directory must lie inside the user's profile (`posix_compat.private_root_is_verifiable`), as for the other private runtime state on that platform. Outside the profile the gate keeps the whole-worktree scope.
- **Non-goals**: the upstream MCP maintenance fencing that shipped in the same upstream commit; changing what counts as a code path or what evidence is required.
