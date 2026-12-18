"""Host-turn baselines for Stop admission, separate from completion evidence.

A prompt hook records which paths were already dirty, and how, when the host
turn began. The Stop gate then asks only about paths that changed since, so a
read-only turn in a worktree that was dirty before it started does not demand
completion evidence for edits it did not make.

Only a matching baseline can narrow the scope. A missing, unsafe, expired or
mismatched one, or any failure while reading git, returns ``None`` and the Stop
gate keeps its conservative whole-worktree scope.

Both platforms keep the baseline in ``.daiharness/runtime/turn-scopes`` and
reach it through ``secure_paths.SecureDir``: descriptor-relative opens on POSIX,
and on Windows a verified, pinned handle chain that refuses any reparse point
(junctions included) and cannot be renamed underneath while it is held. Windows
has no permission bits to read, so there the directory must also sit inside the
user's profile (``posix_compat.private_root_is_verifiable``), the same basis
the other private runtime state on that platform uses.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from typing import Iterator

_RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
if str(_RUNTIME) not in sys.path:
    sys.path.insert(0, str(_RUNTIME))

from evidence_common import _ignored_verify_path, worktree_fingerprint  # noqa: E402
from posix_compat import (  # noqa: E402
    owner_is_current_user,
    private_mode_is_safe,
    private_root_is_verifiable,
)
from secure_paths import SecureDir, is_redirect  # noqa: E402

SCHEMA = "daiharness-turn-baseline/v1"
MAX_BYTES = 4 * 1024 * 1024
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_PATHS = 10_000
MAX_AGE_SECONDS = 7200
SESSION_FALLBACK_TURN = "__session_scope__"
DIRECTORY = (".daiharness", "runtime", "turn-scopes")
_BINARY = getattr(os, "O_BINARY", 0)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def _identity(payload: dict) -> dict[str, str]:
    session = payload.get("session_id")
    turn = payload.get("turn_id") or payload.get("turn")
    if (
        not turn
        and "turn_id" not in payload
        and "turn" not in payload
        and isinstance(session, str)
        and 0 < len(session) <= 256
    ):
        # Claude Code sends no turn id. Its prompt hook fires once per user
        # prompt, so one baseline per session, replaced each prompt, is the
        # same scope.
        turn = SESSION_FALLBACK_TURN
    if not all(
        isinstance(value, str) and 0 < len(value) <= 256 for value in (session, turn)
    ):
        raise ValueError("host turn identity missing")
    return {"session": session, "turn": turn}


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", *args], cwd=root, timeout=10, stderr=subprocess.DEVNULL
    )


def _dirty_paths(root: Path) -> list[str]:
    """Paths that differ from HEAD: unstaged, staged or untracked.

    One ``git status`` call rather than one per kind: on Windows each git
    process costs about 300 ms, and this runs inside the prompt hook. Failure
    must invalidate admission scope, never masquerade as a clean tree.
    """
    raw = _git(
        root,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--no-renames",
        "--ignore-submodules=none",
    )
    paths = set()
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        if len(entry) < 4 or entry[2:3] != b" ":
            raise ValueError("unexpected git status entry")
        paths.add(os.fsdecode(entry[3:]))
    return sorted(path for path in paths if not _ignored_verify_path(path))


@contextmanager
def _directory(root: Path, *, create: bool = False) -> Iterator[SecureDir]:
    target = root.joinpath(*DIRECTORY)
    if not private_root_is_verifiable(target):
        raise ValueError("turn baseline directory cannot be held private here")
    current = SecureDir.open(root)
    try:
        for name in DIRECTORY:
            following = current.child(name, create=create, pin=True)
            current.close()
            current = following
            info = current.stat()
            if not owner_is_current_user(info) or not private_mode_is_safe(info, 0o022):
                raise ValueError("unsafe turn baseline directory")
        yield current
    finally:
        current.close()


def _name(identity: dict[str, str]) -> str:
    return (
        hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        + ".json"
    )


def _read_regular(path: Path, info: os.stat_result) -> bytes:
    fd = os.open(path, os.O_RDONLY | _BINARY | _NOFOLLOW)
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError("scope file replaced before read")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != (
        after.st_dev,
        after.st_ino,
        after.st_size,
        after.st_mtime_ns,
    ) or len(data) > MAX_FILE_BYTES:
        raise ValueError("scope file changed during read")
    return data


def _records(root: Path, paths) -> dict[str, dict]:
    paths = sorted(set(paths))
    if len(paths) > MAX_PATHS:
        raise ValueError("turn scope exceeds path budget")
    staged = _git(root, "ls-files", "--stage", "-z", "--", *paths) if paths else b""
    index: dict[str, list[str]] = {}
    for item in staged.split(b"\0"):
        if item:
            value, name = item.split(b"\t", 1)
            index.setdefault(os.fsdecode(name), []).append(value.decode("ascii"))
    result = {}
    for relative in paths:
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError("unsafe scope path")
        path = root / relative
        try:
            info = path.lstat()
        except FileNotFoundError:
            content = "absent"
        else:
            if any(
                is_redirect(parent)
                for parent in path.parents
                if parent != root and root in parent.parents
            ):
                raise ValueError("redirected scope parent")
            if is_redirect(path, info=info):
                # Git paths can themselves be links. Hash the link, never its
                # target; a Windows junction is a link here too.
                content = "link:" + os.readlink(path)
            elif stat.S_ISDIR(info.st_mode):
                content = worktree_fingerprint(path)
                if not content.startswith("TREE:"):
                    raise ValueError("unproven submodule state")
            elif stat.S_ISREG(info.st_mode) and info.st_size <= MAX_FILE_BYTES:
                content = (
                    f"{stat.S_IMODE(info.st_mode)}:"
                    + hashlib.sha256(_read_regular(path, info)).hexdigest()
                )
            else:
                raise ValueError("unsupported scope file")
        result[relative] = {"content": content, "index": index.get(relative, [])}
    return result


def _write(directory: SecureDir, name: str, raw: bytes, flags: int) -> None:
    fd = directory.open_file(name, os.O_WRONLY | os.O_CREAT | _BINARY | flags, 0o600)
    try:
        with os.fdopen(fd, "wb", closefd=False) as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(fd)
    finally:
        os.close(fd)


def capture_turn(root: Path, payload: dict) -> None:
    root = root.resolve()
    identity = _identity(payload)
    head = _git(root, "rev-parse", "HEAD").decode().strip()
    record = {
        "schema": SCHEMA,
        "workspace": str(root),
        "identity": identity,
        "created_at": time.time(),
        "head": head,
        "records": _records(root, _dirty_paths(root)),
    }
    raw = json.dumps(record, sort_keys=True).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("turn baseline exceeds byte budget")
    with _directory(root, create=True) as directory:
        target = _name(identity)
        if identity["turn"] != SESSION_FALLBACK_TURN:
            # Create once per exact host turn: retries cannot reset its baseline.
            _write(directory, target, raw, os.O_EXCL)
            return
        temporary = f".{target}.{os.getpid()}.{time.time_ns()}.tmp"
        _write(directory, temporary, raw, os.O_EXCL)
        try:
            directory.replace(temporary, target)
        except BaseException:
            try:
                directory.unlink(temporary, missing_ok=True)
            except OSError:
                pass
            raise


def _load(root: Path, identity: dict[str, str]) -> dict:
    with _directory(root) as directory:
        fd = directory.open_file(_name(identity), os.O_RDONLY | _BINARY)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > MAX_BYTES
            ):
                raise ValueError("unsafe turn baseline")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                return json.loads(handle.read(MAX_BYTES + 1))
        finally:
            os.close(fd)


def files_changed_this_turn(root: Path, payload: dict) -> list[str] | None:
    try:
        root = root.resolve()
        identity = _identity(payload)
        record = _load(root, identity)
        if (
            record.get("schema") != SCHEMA
            or record.get("identity") != identity
            or record.get("workspace") != str(root)
            or not 0 <= time.time() - record["created_at"] <= MAX_AGE_SECONDS
            or not isinstance(record.get("records"), dict)
        ):
            raise ValueError("turn baseline mismatch")
        before = record["records"]
        paths = set(before) | set(_dirty_paths(root))
        committed = _git(
            root, "diff", "--name-only", "-z", record["head"], "HEAD", "--"
        )
        paths.update(os.fsdecode(path) for path in committed.split(b"\0") if path)
        after = _records(root, paths)
        # Paths clean at prompt time have no baseline entry. Current dirty or
        # committed changes are therefore included, as are deletions/staging.
        return sorted(
            path for path in paths if path not in before or before[path] != after[path]
        )
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return None
