import collections
import importlib.util
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
LOCAL_CI = ROOT / "scripts" / "ci" / "local-ci.py"
HOOK = ROOT / ".husky" / "pre-commit"
REQUIRED_CHECKS = ROOT / "scripts" / "ci" / "run-required-checks.sh"
HARNESS_UPGRADE = ROOT / "scripts" / "ci" / "verify-harness-upgrade.sh"

H2_MCP_TEST_COMMAND = (
    "npm --prefix mcp test -- --reporter=basic --no-cache "
    "src/runtime/harness-adapter.test.ts "
    "src/runtime/lifecycle-lease.test.ts "
    "src/runtime/trajectory-ledger.test.ts "
    "src/runtime/lifecycle-coordinator.test.ts "
    "src/runtime/mcp-runtime-lifecycle.test.ts "
    "src/runtime/tool-execution-gateway.test.ts "
    "src/api/tools.gateway.test.ts"
)
H2_MCP_TEST_COMMAND_FOCUSED = """npm --prefix mcp test -- --reporter=basic --no-cache \\
  src/runtime/harness-adapter.test.ts \\
  src/runtime/lifecycle-lease.test.ts \\
  src/runtime/trajectory-ledger.test.ts \\
  src/runtime/lifecycle-coordinator.test.ts \\
  src/runtime/mcp-runtime-lifecycle.test.ts \\
  src/runtime/tool-execution-gateway.test.ts \\
  src/api/tools.gateway.test.ts"""


def test_ci_is_local_first_and_host_provider_neutral():
    text = LOCAL_CI.read_text(encoding="utf-8")
    assert "run-required-checks.sh" in text
    assert "test-runner.sh" in text
    assert "validate-overlays.py" in text
    assert "test-kernel-tokens.sh" in text
    assert "NODE_MATRIX = (22, 24)" in text
    assert "detect-changes" in text
    assert "openapi-contract-check.py" in text
    assert "verify-wiki-drift.sh" in text
    assert "--workspaces=false" in text
    assert not (ROOT / ".github" / "workflows").exists()
    assert not (ROOT / ".github" / "actions").exists()
    assert not (ROOT / ".gitlab-ci.yml").exists()


def test_precommit_is_only_a_thin_local_ci_adapter():
    text = HOOK.read_text(encoding="utf-8")
    assert "scripts/ci/local-ci.mjs precommit" in text
    assert "github" not in text.lower()
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["prepare"] == "git config core.hooksPath .husky"


def test_docs_continuity_is_in_docs_ci_and_required_release_checks():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    docs_ci = package["scripts"]["ci:docs"]
    assert "npm run build:cli" in docs_ci
    assert "docs gate . --worktree --json" in docs_ci
    assert "test_docs_project_state_schema.py" in docs_ci

    required = REQUIRED_CHECKS.read_text(encoding="utf-8")
    assert "run_required cli-build npm run build:cli" in required
    orchestration = (ROOT / "scripts/ci/verify-orchestration-efficiency.sh").read_text()
    selector = (ROOT / "scripts/ci/docs-continuity.sh").read_text()
    for aggregate in (required, orchestration):
        assert 'source "$root/scripts/ci/docs-continuity.sh"' in aggregate
    assert (
        "run_required docs-continuity run_docs_continuity node src/cli/dist/index.js"
        in required
    )
    assert "run_check docs-gate run_docs_continuity" in orchestration
    assert "DAIHARNESS_DOCS_BASE_REF" in selector
    assert "origin/main...HEAD" in selector
    assert 'docs gate . --base-ref "$base_ref" --json' in selector
    assert "docs gate . --worktree --json" in selector


def test_roadmap_evidence_verifier_is_in_required_release_checks():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert package["scripts"]["verify:roadmap"] == (
        "node scripts/ci/local-ci.mjs roadmap"
    )
    launcher = (ROOT / "scripts/ci/local-ci.mjs").read_text(encoding="utf-8")
    assert "roadmap: 'verify-roadmap-completion.py'" in launcher
    required = REQUIRED_CHECKS.read_text(encoding="utf-8")
    assert "run_required roadmap-completion-evidence npm run verify:roadmap" in required


def test_harness_upgrade_regressions_are_explicit_required_checks():
    required = REQUIRED_CHECKS.read_text(encoding="utf-8")
    focused = HARNESS_UPGRADE.read_text(encoding="utf-8")
    assert (
        "run_required stop-gate-regression python3 -m pytest -q tests/lite/test_gate.py"
        in required
    )
    assert (
        "run_required continuity-regression python3 -m pytest -q "
        "tests/unit_tests/test_continuity_checkpoint.py" in required
    )
    assert f"run_required harness-lifecycle-contract {H2_MCP_TEST_COMMAND}" in required
    assert H2_MCP_TEST_COMMAND_FOCUSED in focused
    assert "npm --prefix mcp run build" in focused
    assert "node tests/golden/runtime-smoke.test.mjs --skip-build" in focused
    assert "run_required h2-evidence bash scripts/ci/verify-h2-evidence.sh" in required
    assert (
        "run_required orchestration-efficiency "
        "bash scripts/ci/verify-orchestration-efficiency.sh" in required
    )
    assert (
        "run_required h3-containment bash scripts/ci/verify-h3-containment.sh"
        in required
    )
    assert (
        "run_required h4-record-replay bash scripts/ci/verify-h4-replay.sh" in required
    )
    assert (
        "run_required h5-measurement-ab bash scripts/ci/verify-h5-measurement.sh"
        in required
    )
    assert (
        "run_required python-unit-tests python3 -m pytest -p no:cacheprovider "
        "tests/unit_tests/" in required
    )
    assert (
        "run_required continuity-recovery "
        "bash scripts/ci/verify-continuity-recovery.sh" in required
    )


def _load_local_ci():
    spec = importlib.util.spec_from_file_location("local_ci_module", LOCAL_CI)
    module = importlib.util.module_from_spec(spec)
    # the module defines dataclasses, which look themselves up by __module__
    sys.modules["local_ci_module"] = module
    spec.loader.exec_module(module)
    return module


class _ConsoleThatCannotRender:
    """A cp1252 console handed a character it has no mapping for."""

    def write(self, data):
        raise UnicodeEncodeError(
            "charmap", "\u2713", 0, 1, "character maps to <undefined>"
        )

    def flush(self):
        pass


def test_pump_keeps_draining_after_the_console_refuses_a_line(monkeypatch):
    # A step that printed a tick mark used to kill this thread outright:
    # UnicodeEncodeError is a ValueError, the handler swallowed it, and nothing
    # drained the pipe afterwards. The step then filled its buffer, blocked on
    # write, and was reported ten minutes later as a timeout with no output.
    module = _load_local_ci()

    class _Stdout:
        buffer = _ConsoleThatCannotRender()

    monkeypatch.setattr(module.sys, "stdout", _Stdout())
    tail = collections.deque(maxlen=10)
    module._pump(iter([b"before\n", "tick \u2713\n".encode("utf-8"), b"after\n"]), tail)
    assert list(tail) == ["before", "tick \u2713", "after"]
