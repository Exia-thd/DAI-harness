# Design: Turn-Scoped Stop Admission

## Baseline record
One JSON file per host turn, named by the SHA-256 of `{session, turn}`:
`schema`, `workspace` (resolved root), `identity`, `created_at`, `head`, and `records`, which maps each path dirty at prompt time to its content digest and its index entries. A regular file's content is `mode:sha256`. A link or Windows reparse point is recorded as its link text and never followed. A directory, which in a git listing is a submodule, is recorded by `worktree_fingerprint` and must yield a `TREE:` digest.

`files_changed_this_turn()` recomputes the records for the union of the baseline paths, the currently dirty paths, and the paths changed between the baseline `head` and `HEAD`. It reports every path that is new or whose record differs. A file edited and committed during the turn is therefore still in scope, as is a deletion, a staging change, or an edit to a path that was already dirty.

## Identity
Codex sends `turn_id`, so a baseline is created once per turn with `O_EXCL`, and a retried prompt hook cannot reset it. Claude Code sends only `session_id`. Its prompt hook runs once per user prompt, so the baseline uses a fixed per-session turn name and is replaced on each prompt (write to a temporary file, then replace).

## Anchoring
`_directory()` opens the workspace root with `SecureDir.open`, then descends `.daiharness`, `runtime` and `turn-scopes` with `child(..., pin=True)`:
- POSIX: each step is an `O_NOFOLLOW | O_DIRECTORY` descriptor opened relative to its parent.
- Windows: each step is verified to be a directory and not a reparse point, then the chain is pinned with handles that share read only, so no component can be renamed, deleted or replaced while the baseline is read or written.

Each directory must belong to the current user and must not be group- or world-writable. On Windows those bits do not exist, so the directory must also lie inside the user's profile. Files inside are opened through `SecureDir.open_file`. That uses `O_NOFOLLOW` on POSIX; on Windows it compares the identity from `lstat` before the open with `fstat` after it.

## Failure policy
Every error (`OSError`, `ValueError`, `TypeError`, `KeyError`, `SubprocessError`) in `files_changed_this_turn()` returns `None`. A git failure is an error, never an empty change list. The Stop gate treats `None` as "scope unknown" and uses the whole worktree.

## Budget
The prompt hook runs under the host's prompt-hook timeout. Capture costs three `git` listings, one `ls-files --stage`, and one hash per dirty path; it fingerprints only dirty submodules. If capture times out or fails, the next Stop uses the whole-worktree scope.
