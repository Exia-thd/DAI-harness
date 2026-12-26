"""Regression and integration tests for the Nov 2026 upstream improvements ported to DAI Harness."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LITE_DIR = ROOT / "scripts" / "lite"
RUNTIME_DIR = ROOT / "scripts" / "runtime"
MEMORY_DIR = ROOT / "scripts" / "memory"


def _load(name: str, path: Path):
    if str(path.parent) not in sys.path:
        sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _bash() -> str | None:
    return shutil.which("bash")


# ── Group A: Verification, Ledger, Redaction, Hooks ──────────────────────────


def test_evidence_content_sha_survives_content_identical_commit(tmp_path: Path) -> None:
    evidence_common = _load("evidence_common", LITE_DIR / "evidence_common.py")
    verify_gate = _load("verify_gate", LITE_DIR / "verify_gate.py")

    subprocess.run(
        ["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    (tmp_path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True
    )

    (tmp_path / "app.py").write_text("print('v2')\n", encoding="utf-8")
    tree_before, content_before = evidence_common.worktree_fingerprints(tmp_path)
    assert tree_before.startswith("TREE:")
    assert content_before and content_before.startswith("CONTENT:")

    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "v2"], cwd=tmp_path, check=True, capture_output=True
    )
    tree_after, content_after = evidence_common.worktree_fingerprints(tmp_path)
    assert tree_after != tree_before
    assert content_after == content_before

    ev = {"tree_sha": tree_before, "content_sha": content_before}
    assert verify_gate._current_tree_sha(tmp_path, ev) == tree_before

    # Malformed content_sha is rejected by schema_errors
    errs = evidence_common.schema_errors({"content_sha": "CONTENT:bad"})
    assert any("content_sha" in e for e in errs)


def test_uninitialized_submodule_hashes_by_gitlink_without_recursion(
    tmp_path: Path,
) -> None:
    evidence_common = _load("evidence_common", LITE_DIR / "evidence_common.py")
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    (tmp_path / "README.md").write_text("hi\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    fake_sha = "a" * 40
    subprocess.run(
        ["git", "update-index", "--add", "--cacheinfo", f"160000,{fake_sha},sub"],
        cwd=tmp_path,
        check=True,
    )
    subprocess.run(["git", "add", "README.md"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True
    )

    fp = evidence_common.worktree_fingerprint(tmp_path)
    assert fp.startswith("TREE:")


def test_local_ci_reports_and_runtime_diffs_excluded_from_fingerprint_and_hard_signal(
    tmp_path: Path,
) -> None:
    evidence_common = _load("evidence_common", LITE_DIR / "evidence_common.py")
    assert evidence_common._ignored_verify_path(".daiharness/reports/local-ci/run.json")

    subprocess.run(
        ["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True
    )
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    (tmp_path / ".daiharness" / "runtime").mkdir(parents=True)
    (tmp_path / ".daiharness" / "runtime" / "gate.log").write_text(
        "clean\n", encoding="utf-8"
    )
    (tmp_path / "notes.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True
    )

    # Modify tracked runtime log with a HARD keyword ("payment"): hard_signal must ignore it
    (tmp_path / ".daiharness" / "runtime" / "gate.log").write_text(
        "payment error\n", encoding="utf-8"
    )
    assert (
        evidence_common.hard_signal(tmp_path, [".daiharness/runtime/gate.log"]) is False
    )


def test_stop_gate_allows_claude_stop_hook_reentry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop_gate = _load("stop_gate", LITE_DIR / "stop_gate.py")
    payload_file = tmp_path / "payload.json"
    payload_file.write_text(json.dumps({"stop_hook_active": True}), encoding="utf-8")
    monkeypatch.setenv("DAIHARNESS_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(
        sys,
        "argv",
        ["stop_gate.py", "--platform", "CLAUDE", "--payload-file", str(payload_file)],
    )
    assert stop_gate.main() == 0


def test_memory_redaction_covers_extended_tokens_pii_and_luhn_cards() -> None:
    mr = _load("memory_redaction", MEMORY_DIR / "memory_redaction.py")
    sample = (
        "openai=sk-proj-abcDEF1234567890_xyz "
        "gh=gho_abcdefghijklmnopqrstuv "
        "pat=github_pat_1234567890abcdefghijkl "
        "slack=xoxb-1234567890-abcdef "
        "google=AIzaSyDaBcdEfGhIjKlMnOpQrStUvWxYz12345 "
        "mail=alice.smith@example.com "
        "phone=+1-415-555-0199 "
        "luhn=4532015112830366 "
        "nonluhn=4532015112830367"
    )
    out = mr.redact(sample)
    assert "sk-proj-" not in out
    assert "gho_" not in out
    assert "github_pat_" not in out
    assert "xoxb-" not in out
    assert "AIzaSy" not in out
    assert "alice.smith@example.com" not in out
    assert "+1-415-555-0199" not in out
    assert "4532015112830366" not in out
    assert "4532015112830367" in out


def test_rule_ledger_recurring_proposes_check(tmp_path: Path) -> None:
    bash = _bash()
    if not bash:
        pytest.skip("bash not available")
    ledger = tmp_path / "rule-ledger.jsonl"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entries = [
        {
            "ts": now,
            "rule": "NO_STUB",
            "outcome": "violation",
            "note": f"sha {i * 11111111} in 'a{i}.py'",
        }
        for i in range(1, 4)
    ]
    ledger.write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
    )
    env = dict(
        os.environ,
        DAIHARNESS_WORKSPACE=ROOT.as_posix(),
        DAIHARNESS_RULE_LEDGER=ledger.as_posix(),
    )
    res = subprocess.run(
        [bash, str(LITE_DIR / "rule-ledger.sh"), "recurring", "3", "14"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "PROPOSE CHECK" in res.stdout
    assert "NO_STUB x3" in res.stdout


def test_rule_context_hook_dedupe_and_sync_kernel_links(tmp_path: Path) -> None:
    rch = _load("rule_context_hook", LITE_DIR / "rule-context-hook.py")
    sk = _load("sync_kernel", LITE_DIR / "sync-kernel.py")

    # sync-kernel converts inlined LITE files (e.g. AUDIT.md, VERIFY.md) -> "<NAME> section"
    combined = sk._read_kernel()
    assert "AUDIT section" in combined
    assert "[AUDIT.md](AUDIT.md)" not in combined
    assert "[VERIFY.md](VERIFY.md)" not in combined

    # _project_claude_hook_owns defers when valid project Claude hook matches
    proj = tmp_path / "proj"
    proj.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=proj, check=True, capture_output=True
    )
    (proj / "scripts" / "lite").mkdir(parents=True)
    (proj / "scripts" / "lite" / "rule-context-hook.py").write_text(
        "# hook\n", encoding="utf-8"
    )
    (proj / ".claude").mkdir()
    cmd = rch.PROJECT_CLAUDE_CONTEXT_COMMAND.format(event="UserPromptSubmit")
    (proj / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "hooks": {
                    "UserPromptSubmit": [
                        {"matcher": "*", "hooks": [{"type": "command", "command": cmd}]}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    if shutil.which("python3"):
        assert (
            rch._project_claude_hook_owns(
                proj.resolve(), "CLAUDE", "UserPromptSubmit", {}
            )
            is True
        )


def test_hooks_fall_back_to_framework_policy_for_unbootstrapped_workspace(
    tmp_path: Path,
) -> None:
    bash = _bash()
    if not bash:
        pytest.skip("bash not available")
    empty_ws = tmp_path / "unbootstrapped"
    empty_ws.mkdir()
    agy_payload = json.dumps(
        {
            "toolCall": {"name": "Bash", "args": {"command": "echo ok"}},
            "workspacePaths": [str(empty_ws)],
        }
    )
    res_agy = subprocess.run(
        [bash, str(LITE_DIR / "antigravity-pre-tool-gate.sh")],
        input=agy_payload,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(res_agy.stdout)["decision"] == "allow"


# ── Group B: Routing Tiers, OpenSpec Adapter, Transition Gate, Receipts ──────


def test_claude_and_codex_role_tiers() -> None:
    claude_rt = _load(
        "claude_subagent_routing", RUNTIME_DIR / "claude-subagent-routing.py"
    )
    codex_rt = _load(
        "codex_subagent_routing", RUNTIME_DIR / "codex-subagent-routing.py"
    )

    config = yaml.safe_load(
        (ROOT / ".production-grade.yaml").read_text(encoding="utf-8")
    )
    caps = {
        "models": ["haiku", "sonnet", "opus", "fable"],
        "agent_types": [
            "daiharness-scout",
            "daiharness-builder",
            "daiharness-expert",
            "daiharness-planner",
            "daiharness-reviewer",
        ],
    }
    r_plan = claude_rt.resolve_routing(
        config, caps, tier="planner", risk_signals=["security auth"]
    )
    assert r_plan["tier"] == "planner"
    assert r_plan["agent_args"] == {
        "subagent_type": "daiharness-planner",
        "model": "fable",
    }

    # Fallback to expert when fable is NOT verified under HARD signal
    caps_no_fable = {
        "models": ["haiku", "sonnet", "opus"],
        "agent_types": ["daiharness-expert", "daiharness-reviewer"],
    }
    r_rev = claude_rt.resolve_routing(
        config, caps_no_fable, tier="reviewer", risk_signals=["payment checkout"]
    )
    assert r_rev["tier"] == "expert"
    assert r_rev["agent_args"]["model"] == "opus"
    assert r_rev["escalated"] is True

    # Codex: role tier outranks agent_type
    codex_cfg = {
        "subagents": {
            "codex": {
                "default": {"model": "gpt-6.1-sol", "reasoning_effort": "medium"},
                "tiers": {
                    "reviewer": {"model": "gpt-6-astra", "reasoning_effort": "high"}
                },
                "agent_types": {
                    "worker": {"model": "gpt-6.1-terra", "reasoning_effort": "low"}
                },
            }
        }
    }
    codex_caps = {
        "status": "available",
        "models": [
            {"id": "gpt-6-astra", "reasoning_efforts": ["high"]},
            {"id": "gpt-6.1-terra", "reasoning_efforts": ["low"]},
        ],
    }
    r_codex = codex_rt.resolve_routing(
        codex_cfg, codex_caps, tier="reviewer", agent_type="worker"
    )
    assert r_codex["spawn_agent_args"] == {
        "model": "gpt-6-astra",
        "reasoning_effort": "high",
    }


def test_openspec_contract_adapter_invariants() -> None:
    adapter = _load(
        "openspec_contract_adapter", RUNTIME_DIR / "openspec_contract_adapter.py"
    )
    c1 = adapter.compile_openspec_contract(
        change_id="feat-x",
        revision=1,
        proposal="Add feature X",
        spec_deltas=[
            {
                "id": "req-1",
                "operation": "ADDED",
                "requirement": "Must work",
                "acceptance": ["passes test"],
            }
        ],
        tasks=[
            {
                "id": "t1",
                "title": "Implement X",
                "target_paths": ["src/x.py"],
                "requirement_ids": ["req-1"],
            }
        ],
    )
    req_digest = c1["tasks"][0]["requirement_digest"]
    state = {
        "t1": {
            "status": "verified",
            "evidence_ref": "ev1",
            "revision": 1,
            "requirement_digest": req_digest,
        }
    }
    md = adapter.project_tasks_markdown(c1, state)
    assert "- [x] **t1**:" in md

    # Archive without independent verifier receipt fails
    ev_no_ver = adapter.evaluate_openspec_completion(
        c1, state, openspec_archived=True, verifier_receipt=None
    )
    assert ev_no_ver["accepted"] is False
    assert ev_no_ver["reason"] == "archive_never_substitutes_for_verifier"

    # Archive with matching independent verifier receipt passes
    good_receipt = {
        "terminal_outcome": "accepted",
        "verifier": {"passed": True, "independent": True},
        "config_digest": c1["contract_digest"],
    }
    assert (
        adapter.evaluate_openspec_completion(
            c1, state, openspec_archived=True, verifier_receipt=good_receipt
        )["accepted"]
        is True
    )

    # Reviewer packet rejects self-attestation
    with pytest.raises(adapter.OpenSpecAdapterError):
        adapter.build_superpowers_review_packet(
            contract=c1,
            base_sha="abc",
            head_sha="def",
            diff_text="diff",
            evidence_receipts=[{"self_attested_pass": True}],
        )


def test_pipeline_transition_gate_blocks_missing_research(tmp_path: Path) -> None:
    ptg = _load("pipeline_transition_gate", LITE_DIR / "pipeline_transition_gate.py")
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True
    )
    run_id = str(uuid.uuid4())
    reasons = ptg.evaluate(
        [
            "--workspace",
            str(tmp_path),
            "--run-id",
            run_id,
            "--phase",
            "1",
            "--kind",
            "new-project",
        ]
    )
    assert any("research:" in r for r in reasons)


def test_skill_eval_receipt_execution_and_unknown_usage(tmp_path: Path) -> None:
    ser = _load("skill_eval_receipt", RUNTIME_DIR / "skill_eval_receipt.py")
    assert ser.normalize_usage(None)["input_tokens"] == "unknown"

    spec = ser.EvalTaskSpec(
        task_id="t-1",
        arm="current",
        prompt="hello",
        command=(sys.executable, "-c", "import json; print(json.dumps({'ok': True}))"),
        verifier_command=(sys.executable, "-c", "raise SystemExit(0)"),
        expected_json_fields=("ok",),
        timeout_seconds=10.0,
    )
    receipt = ser.execute_eval_run(spec, output_dir=tmp_path / "run1")
    assert receipt["terminal_outcome"] == "accepted"
    assert receipt["usage"]["input_tokens"] == "unknown"


# ── Group C: UI/UX & Motion Skills & Routing ─────────────────────────────────


def test_skill_routing_unslop_and_motion_director_and_vendored_skills() -> None:
    sr = _load("skill_routing", RUNTIME_DIR / "skill_routing.py")
    assert sr.requests_unslop_design("len plan thiet ke ui cho dashboard") is True
    assert (
        sr.requests_motion_director("add motion design choreography and reduced motion")
        is True
    )
    assert (
        sr.excludes_motion_director("fix rest api sql database framer motion version")
        is True
    )

    res_design = sr.route_skills(
        # Negations ("without") make the local router abstain by design, so the
        # prompt states the intent positively.
        prompt="design a clean dashboard UI and remove the ai slop",
        project_root=ROOT,
    )
    assert res_design["status"] == "ok"
    names = [s["name"] for s in res_design["skills"]]
    assert "unslop" in names

    for skill in (
        "unslop",
        "motion-director",
        "ui-ux-pro-max",
        "frontend-design",
        "emil-design-eng",
    ):
        assert (ROOT / "skills" / skill / "SKILL.md").is_file()
        assert (ROOT / "skills" / skill / "LITE.md").is_file()

    # Offline lookup inside ui-ux-pro-max works
    out = subprocess.run(
        [
            sys.executable,
            str(ROOT / "skills" / "ui-ux-pro-max" / "scripts" / "search.py"),
            "game dashboard",
            "--domain",
            "style",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip()
