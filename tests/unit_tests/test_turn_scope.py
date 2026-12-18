"""Turn-local Stop admission: a per-turn baseline narrows, anything unproven doesn't."""

import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/lite"))
sys.path.insert(0, str(ROOT / "scripts/runtime"))

BASELINES = Path(".daiharness/runtime/turn-scopes")


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


@pytest.fixture
def project(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Scope Test")
    git(tmp_path, "config", "core.autocrlf", "false")
    (tmp_path / "old.py").write_text("value = 1\n")
    git(tmp_path, "add", "old.py")
    git(tmp_path, "commit", "-qm", "baseline")
    (tmp_path / "old.py").write_text("value = 2\n")
    return tmp_path


def prompt(root, platform="CODEX", **payload):
    payload = payload or {"session_id": "scope-session", "turn_id": "status-turn"}
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/lite/rule-context-hook.py"),
            "--workspace",
            str(root),
            "--platform",
            platform,
            "--event",
            "UserPromptSubmit",
        ],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return result


def capture(root, turn="status-turn"):
    return prompt(root, session_id="scope-session", turn_id=turn)


def stop(root, platform="CODEX", **payload):
    payload = {
        "hook_event_name": "Stop",
        "session_id": "scope-session",
        "turn_id": "status-turn",
        "last_assistant_message": "Current status only.",
        **payload,
    }
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/lite/stop_gate.py"),
            "--platform",
            platform,
            "--typed-stop-decision",
        ],
        cwd=root,
        env={**os.environ, "DAIHARNESS_WORKSPACE": str(root)},
        input=json.dumps({k: v for k, v in payload.items() if v is not None}),
        text=True,
        capture_output=True,
        timeout=60,
    )


def decision(result):
    return json.loads(result.stdout)


def blocked(result):
    return decision(result).get("decision") == "block"


def files_to_check(root, **payload):
    module = importlib.import_module("stop_gate")
    return module._files_to_check(
        root, payload or {"session_id": "scope-session", "turn_id": "status-turn"}
    )


def test_status_with_preexisting_dirty_code_does_not_require_evidence(project):
    capture(project)
    result = stop(project)
    assert result.returncode == 0, result.stderr
    assert not blocked(result), result.stdout
    assert decision(result)["dai-harness"]["reason_code"] == "no_code_changes"
    assert (project / "old.py").read_text() == "value = 2\n"


def test_claude_session_scoped_baseline_ignores_old_dirty_and_gates_new_edits(
    project,
):
    prompt(project, "CLAUDE", session_id="claude-session-1")
    clean = stop(
        project,
        "CLAUDE",
        session_id="claude-session-1",
        turn_id=None,
        last_assistant_message="Answered the question.",
    )
    assert clean.returncode == 0, clean.stderr
    assert "No code changes detected" in clean.stdout

    (project / "old.py").write_text("value = 3\n")
    edited = stop(
        project,
        "CLAUDE",
        session_id="claude-session-1",
        turn_id=None,
        last_assistant_message="Edited old.py without evidence.",
    )
    assert edited.returncode == 2


def test_new_turn_edits_still_require_evidence(project):
    capture(project)
    (project / "old.py").write_text("value = 3\n")
    assert blocked(stop(project))


def test_turn_scope_excludes_old_dirty_paths_and_includes_new_edits(project):
    capture(project)
    (project / "new.py").write_text("value = 3\n")
    assert files_to_check(project) == ["new.py"]


@pytest.mark.parametrize("case", ["missing", "other_turn", "claim"])
def test_unproven_scope_and_explicit_claims_remain_gated(project, case):
    if case != "missing":
        capture(project)
    result = stop(
        project,
        turn_id="other-turn" if case == "other_turn" else "status-turn",
        **({"last_assistant_message": "VERIFY: PASS"} if case == "claim" else {}),
    )
    assert blocked(result), result.stderr


def test_committed_edit_during_turn_remains_in_scope(project):
    capture(project)
    (project / "new.py").write_text("value = 3\n")
    git(project, "add", "new.py")
    git(project, "commit", "-qm", "new edit")
    assert files_to_check(project) == ["new.py"]


@pytest.mark.parametrize("change", ["delete", "stage", "recapture"])
def test_baseline_cannot_hide_deletion_staging_or_reset(project, change):
    capture(project)
    if change == "delete":
        (project / "old.py").unlink()
    elif change == "stage":
        git(project, "add", "old.py")
    else:
        (project / "old.py").write_text("value = 3\n")
        capture(project)
    assert blocked(stop(project))


def _baseline(project):
    return next((project / BASELINES).glob("*.json"))


@pytest.mark.parametrize("damage", ["corrupt", "expired", "session", "workspace"])
def test_untrusted_baseline_retains_conservative_gate(project, damage):
    capture(project)
    baseline = _baseline(project)
    if damage == "corrupt":
        baseline.write_text("{")
    else:
        record = json.loads(baseline.read_text())
        if damage == "expired":
            record["created_at"] = 0
        elif damage == "session":
            record["identity"]["session"] = "other-session"
        else:
            record["workspace"] = str(project.parent)
        baseline.write_text(json.dumps(record))
    assert blocked(stop(project))


def test_linked_baseline_file_is_not_read(project):
    capture(project)
    baseline = _baseline(project)
    target = baseline.with_suffix(".saved")
    baseline.rename(target)
    try:
        baseline.symlink_to(target)
    except OSError:
        pytest.skip("creating a symlink needs privilege on this host")
    turn_scope = importlib.import_module("turn_scope")
    assert (
        turn_scope.files_changed_this_turn(
            project, {"session_id": "scope-session", "turn_id": "status-turn"}
        )
        is None
    )
    assert blocked(stop(project))


def _redirect_directory(link, target):
    if os.name == "nt":
        # A junction needs no privilege, and os.path.islink reports False for
        # one, which is exactly the redirect a symlink-only check walks through.
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
        )
    else:
        link.symlink_to(target, target_is_directory=True)


def test_redirected_baseline_directory_is_neither_written_nor_read(project, tmp_path):
    outside = tmp_path.parent / (tmp_path.name + "-outside")
    outside.mkdir()
    (project / ".daiharness/runtime").mkdir(parents=True)
    _redirect_directory(project / BASELINES, outside)
    result = capture(project)
    assert "TURN-SCOPE] unavailable" in result.stderr
    assert list(outside.iterdir()) == []
    turn_scope = importlib.import_module("turn_scope")
    assert (
        turn_scope.files_changed_this_turn(
            project, {"session_id": "scope-session", "turn_id": "status-turn"}
        )
        is None
    )
    # Unproven scope falls back to the whole worktree, old edits included.
    assert files_to_check(project) == ["old.py"]
    assert blocked(stop(project))


@pytest.mark.skipif(os.name != "nt", reason="the profile basis is the Windows guard")
def test_windows_baseline_outside_the_profile_is_not_trusted(project, monkeypatch):
    import posix_compat
    import turn_scope

    capture(project)
    assert files_to_check(project) == []
    monkeypatch.setattr(turn_scope, "private_root_is_verifiable", lambda path: False)
    assert (
        turn_scope.files_changed_this_turn(
            project, {"session_id": "scope-session", "turn_id": "status-turn"}
        )
        is None
    )
    assert posix_compat.private_root_is_verifiable(project / BASELINES)


def test_git_failure_does_not_prove_empty_turn_scope(project, monkeypatch):
    capture(project)
    module = importlib.import_module("turn_scope")

    def fail(*args):
        raise subprocess.CalledProcessError(128, ["git"])

    monkeypatch.setattr(module, "_git", fail)
    assert (
        module.files_changed_this_turn(
            project, {"session_id": "scope-session", "turn_id": "status-turn"}
        )
        is None
    )


def test_exact_turn_baseline_is_created_once(project):
    capture(project)
    first = _baseline(project).read_bytes()
    (project / "old.py").write_text("value = 3\n")
    retry = capture(project)
    assert "TURN-SCOPE] unavailable" in retry.stderr
    assert _baseline(project).read_bytes() == first
