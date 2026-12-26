#!/usr/bin/env python3
"""Provider-neutral local CI control plane for DAI Harness.

Hosted CI systems are optional adapters. This runner is the canonical execution
surface for quality, security, compatibility, review, indexing, and wiki gates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import collections
import threading
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / ".daiharness" / "reports" / "local-ci"
LOCAL_VENV = ROOT / ".daiharness" / "local-ci-venv"
MIN_NODE_MAJOR = 22
NODE_MATRIX = (22, 24)

# Repository-scoped variables git sets for hooks; they must not reach steps.
GIT_LOCAL_ENV_KEYS = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_WORK_TREE",
)


class GateFailure(RuntimeError):
    pass


@dataclass
class StepResult:
    name: str
    argv: list[str]
    cwd: str
    exit_code: int | None
    duration_ms: int
    status: str
    note: str = ""
    # A failing step used to record only its exit code, so the report said a
    # step failed and never which assertion did. Diagnosing one intermittent
    # failure then took six runs that each had to be watched live.
    output_tail: str = ""


MAX_STEP_TAIL_LINES = 60


def _pump(stream, tail) -> None:
    """Drain a step's output, and mirror it when the console can render it.

    Mirroring used to be a plain print(), which raises UnicodeEncodeError the
    moment a step emits a character the console codepage lacks - a vitest tick
    mark on cp1252 is enough. UnicodeEncodeError is a ValueError, so the
    handler below swallowed it and this thread died. Nothing drained the pipe
    after that: the step filled its 64KB buffer, blocked on write, and timed
    out ten minutes later having reported only its banner. Draining is the
    contract here; mirroring is best effort and must never end it.
    """
    if stream is None:
        return
    mirror = getattr(sys.stdout, "buffer", None)
    try:
        for raw in stream:
            line = raw.decode("utf-8", "replace").rstrip()
            tail.append(line)
            if mirror is None:
                continue
            try:
                mirror.write(line.encode("utf-8", "replace") + b"\n")
                mirror.flush()
            except (OSError, ValueError):
                mirror = None
    except (OSError, ValueError):
        pass


def _which(name: str) -> str | None:
    candidates = [name]
    if os.name == "nt" and not name.endswith(".exe"):
        candidates.extend([f"{name}.cmd", f"{name}.exe"])
    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.is_file()), None)


class LocalCI:
    def __init__(
        self, *, dry_run: bool, keep_going: bool, timeout: int, base_ref: str | None
    ):
        self.dry_run = dry_run
        self.keep_going = keep_going
        self.timeout = timeout
        self.base_ref = base_ref
        self.results: list[StepResult] = []
        self.started_at = time.monotonic()
        self.started_wall = datetime.now(timezone.utc)
        self.failed = False
        self.primary_node: str | None = None
        venv_python = LOCAL_VENV / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        self.python = str(venv_python) if venv_python.is_file() else sys.executable

    def run(
        self,
        name: str,
        argv: Sequence[str | Path],
        *,
        cwd: Path = ROOT,
        check: bool = True,
        timeout: int | None = None,
        env: dict[str, str] | None = None,
        scrub_git_env: bool = False,
    ) -> int:
        args = [str(item) for item in argv]
        print(f"\n==> local-ci: {name}")
        print("    " + " ".join(args))
        sys.stdout.flush()
        if self.dry_run:
            self.results.append(StepResult(name, args, str(cwd), None, 0, "dry-run"))
            return 0
        started = time.monotonic()
        step_env = self._effective_env(env)
        if scrub_git_env:
            # Git exports these while a hook runs, and they follow every child.
            # A test that builds a throwaway repository and shells out to git
            # would read *this* repository's index instead of its own fixture.
            # Only test steps scrub them: the staged-content gates must keep
            # reading the exact index git handed us.
            for key in GIT_LOCAL_ENV_KEYS:
                step_env.pop(key, None)
        process = subprocess.Popen(
            args,
            cwd=cwd,
            env=step_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            # Git hooks hand us a stdin that never reaches EOF; a step that reads
            # it would block until the step timeout instead of failing fast.
            stdin=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=(
                subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            ),
        )
        # Stream to the console as before, and keep a bounded tail so a failure
        # explains itself in the report without needing a live observer.
        tail: collections.deque[str] = collections.deque(maxlen=MAX_STEP_TAIL_LINES)
        reader = threading.Thread(
            target=_pump, args=(process.stdout, tail), daemon=True
        )
        reader.start()
        try:
            code = int(process.wait(timeout=timeout or self.timeout))
            note = ""
        except subprocess.TimeoutExpired:
            note = "timeout; process tree terminated"
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=3)
                except ProcessLookupError:
                    pass
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
            code = 124
        reader.join(timeout=5)
        duration_ms = int((time.monotonic() - started) * 1000)
        status = "pass" if code == 0 else "fail"
        # Only failures carry their tail: a passing step's output is noise in the
        # report, and a failing one is the whole reason to read it.
        output_tail = "" if code == 0 else chr(10).join(tail)
        self.results.append(
            StepResult(
                name, args, str(cwd), code, duration_ms, status, note, output_tail
            )
        )
        if check and code != 0:
            self.failed = True
            message = f"{name} failed with exit code {code}"
            if self.keep_going:
                print(f"[local-ci] WARN: {message}", file=sys.stderr)
            else:
                raise GateFailure(message)
        return code

    def _effective_env(self, overrides: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        path_parts: list[str] = []

        def add_path(path: str) -> None:
            if path not in path_parts:
                path_parts.append(path)

        python_dir = Path(self.python).resolve().parent
        add_path(str(python_dir))
        # pip puts console scripts (shellcheck, ruff, …) next to the interpreter
        # on POSIX but in a sibling Scripts/ directory on Windows. Without this
        # the runner reports a pip-installed tool as "not installed".
        scripts_dir = python_dir / "Scripts"
        if scripts_dir.is_dir():
            add_path(str(scripts_dir))
        if self.primary_node:
            node_dir = str(Path(self.primary_node).resolve().parent)
            add_path(node_dir)
            env["DAIHARNESS_EFFECTIVE_NODE_BIN"] = self.primary_node
        for component in ("root", "mcp", "cli"):
            for node_modules in self._node_modules_roots(component):
                bin_dir = node_modules / ".bin"
                if bin_dir.is_dir():
                    add_path(str(bin_dir))
        env["PATH"] = os.pathsep.join(path_parts + [env.get("PATH", "")])
        if overrides:
            env.update(overrides)
        return env

    def _resolve_tool(self, name: str) -> str | None:
        """Find a tool on the runner's effective PATH, not just the ambient one.

        `shutil.which` reads os.environ, so a tool that only exists in a
        directory this runner injects (pip's Scripts/, a node_modules/.bin)
        would be reported missing even though every step could execute it.
        """
        found = shutil.which(name, path=self._effective_env().get("PATH"))
        if found:
            return found
        return _which(name)

    def capture(
        self,
        argv: Sequence[str | Path],
        *,
        cwd: Path = ROOT,
        timeout: int = 30,
        effective_env: bool = True,
    ) -> str:
        completed = subprocess.run(
            [str(item) for item in argv],
            cwd=cwd,
            env=self._effective_env() if effective_env else os.environ.copy(),
            text=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if completed.returncode != 0:
            raise GateFailure(
                (completed.stderr or completed.stdout).strip() or "command failed"
            )
        return completed.stdout.strip()

    def _node_sibling_tool(self, name: str) -> str | None:
        if not self.primary_node:
            return None
        directory = Path(self.primary_node).resolve().parent
        candidates = [directory / name]
        if os.name == "nt":
            candidates = [
                directory / f"{name}.cmd",
                directory / f"{name}.exe",
                *candidates,
            ]
        return next((str(path) for path in candidates if path.exists()), None)

    @property
    def npm(self) -> str:
        return self._node_sibling_tool("npm") or _which("npm") or "npm"

    @property
    def npx(self) -> str:
        return self._node_sibling_tool("npx") or _which("npx") or "npx"

    @property
    def node(self) -> str:
        return self.primary_node or _which("node") or "node"

    def _node_modules_roots(self, component: str) -> list[Path]:
        env_names = {
            "root": "DAIHARNESS_ROOT_NODE_MODULES",
            "mcp": "DAIHARNESS_MCP_NODE_MODULES",
            "cli": "DAIHARNESS_CLI_NODE_MODULES",
        }
        configured = os.environ.get(env_names[component], "").strip()
        roots: list[Path] = []
        if configured:
            roots.append(Path(configured).expanduser().resolve())
        if component == "mcp":
            roots.append(ROOT / "mcp" / "node_modules")
        elif component == "cli":
            roots.append(ROOT / "src" / "cli" / "node_modules")
        roots.append(ROOT / "node_modules")
        return list(dict.fromkeys(roots))

    def _node_bin(self, component: str, name: str) -> str | None:
        suffixes = [name]
        if os.name == "nt":
            suffixes = [f"{name}.cmd", f"{name}.exe", name]
        for root in self._node_modules_roots(component):
            for suffix in suffixes:
                candidate = root / ".bin" / suffix
                if candidate.is_file():
                    return str(candidate)
        return None

    def _node_module_file(self, component: str, relative: str) -> Path | None:
        for root in self._node_modules_roots(component):
            candidate = root / relative
            if candidate.is_file():
                return candidate
        return None

    @property
    def bash(self) -> str:
        configured = os.environ.get("DAIHARNESS_BASH", "").strip()
        if configured:
            return configured
        found = _which("bash")
        if not found:
            raise GateFailure(
                "bash is required by current DAI Harness shell gates. On Windows use Git Bash/WSL "
                "or set DAIHARNESS_BASH to a compatible bash executable."
            )
        return found

    @property
    def dai_memory(self) -> list[str]:
        """The vendored memory layer's CLI, which answers the code questions.

        Installed outside the repository, one directory per pinned version, so
        the gate asks the module where it is rather than guessing a path.
        """
        sys.path.insert(0, str(ROOT / "scripts" / "lite"))
        try:
            import dai_memory  # noqa: PLC0415
        finally:
            sys.path.pop(0)
        if not dai_memory.installed():
            raise GateFailure(
                "the memory layer is not installed: run "
                f"`{dai_memory.INSTALL_HINT}` (it installs to {dai_memory.engine_dir()})"
            )
        return [self.node, str(dai_memory.memory_cli())]

    def _raw_node_major(self, binary: str) -> int:
        output = self.capture(
            [binary, "-p", "process.versions.node.split('.')[0]"],
            effective_env=False,
        )
        return int(output)

    def _candidate_node_paths(self, major: int) -> list[Path]:
        candidates = [
            Path(f"/opt/homebrew/opt/node@{major}/bin/node"),
            Path(f"/usr/local/opt/node@{major}/bin/node"),
        ]
        candidates.extend(
            sorted(
                (Path.home() / ".nvm" / "versions" / "node").glob(f"v{major}*/bin/node")
            )
        )
        candidates.extend(
            sorted(
                (Path.home() / ".local" / "share" / "fnm" / "node-versions").glob(
                    f"v{major}*/installation/bin/node"
                )
            )
        )
        candidates.extend(
            sorted(
                (Path.home() / ".volta" / "tools" / "image" / "node").glob(
                    f"{major}*/bin/node"
                )
            )
        )
        if os.name == "nt":
            appdata_raw = os.environ.get("APPDATA", "").strip()
            if appdata_raw:
                candidates.extend(
                    sorted(Path(appdata_raw).glob(f"nvm/v{major}*/node.exe"))
                )
        return candidates

    def _resolve_node_runtime(self, major: int) -> str:
        env_name = f"DAIHARNESS_NODE{major}_BIN"
        configured = os.environ.get(env_name, "").strip()
        if configured:
            path = Path(configured).expanduser().resolve()
            if path.is_file() and self._raw_node_major(str(path)) == major:
                return str(path)
            raise GateFailure(
                f"{env_name} must point to a Node {major} executable: {path}"
            )

        current = _which("node")
        if current and self._raw_node_major(current) == major:
            return current

        for candidate in self._candidate_node_paths(major):
            if not candidate.is_file():
                continue
            try:
                if self._raw_node_major(str(candidate)) == major:
                    return str(candidate.resolve())
            except GateFailure:
                continue

        npx = _which("npx")
        if not npx:
            raise GateFailure(
                f"Node {major} is unavailable. Install it locally or set {env_name}."
            )
        resolved = self.capture(
            [npx, "--yes", f"node@{major}", "-p", "process.execPath"],
            timeout=120,
            effective_env=False,
        )
        path = Path(resolved).expanduser().resolve()
        if not path.is_file() or self._raw_node_major(str(path)) != major:
            raise GateFailure(f"could not resolve a valid Node {major} runtime")
        return str(path)

    def _resolve_primary_node(self) -> str:
        configured = os.environ.get("DAIHARNESS_NODE_BIN", "").strip()
        if configured:
            path = Path(configured).expanduser().resolve()
            if not path.is_file():
                raise GateFailure(
                    f"DAIHARNESS_NODE_BIN points to a missing file: {path}"
                )
            if self._raw_node_major(str(path)) < MIN_NODE_MAJOR:
                raise GateFailure(
                    f"DAIHARNESS_NODE_BIN must be Node >= {MIN_NODE_MAJOR}"
                )
            return str(path)

        current = _which("node")
        if current:
            current_major = self._raw_node_major(current)
            if current_major in NODE_MATRIX:
                return current

        try:
            return self._resolve_node_runtime(24)
        except GateFailure:
            if current and self._raw_node_major(current) >= MIN_NODE_MAJOR:
                return current
            raise

    def preflight(self) -> None:
        if sys.version_info < (3, 11):
            raise GateFailure(
                f"Python >= 3.11 is required; found {platform.python_version()}"
            )
        for executable in ("git", "npm", "npx"):
            if not _which(executable):
                raise GateFailure(f"required executable is missing: {executable}")
        _ = self.bash
        self.primary_node = self._resolve_primary_node()
        effective_major = self._raw_node_major(self.primary_node)
        print(
            f"[local-ci] preflight PASS: node={effective_major} ({self.primary_node}), "
            f"python={platform.python_version()}, os={platform.system()}"
        )

    def bootstrap(self) -> None:
        self.run(
            "node-dependencies",
            [
                self.npm,
                "ci",
                "--prefer-offline",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
            ],
            timeout=1800,
        )
        venv_python = LOCAL_VENV / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        if not venv_python.is_file():
            self.run("python-venv", [sys.executable, "-m", "venv", str(LOCAL_VENV)])
        self.python = str(venv_python)
        self.run(
            "python-verification-dependencies",
            [
                self.python,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "-r",
                "requirements-ci.txt",
            ],
            timeout=900,
        )
        self.run("local-git-hooks", ["git", "config", "core.hooksPath", ".husky"])

    def _require_node_dependencies(self) -> None:
        if self.dry_run:
            return
        required = (
            ("mcp", "vitest"),
            ("mcp", "tsc"),
            ("mcp", "eslint"),
            ("mcp", "prettier"),
            ("cli", "vitest"),
            ("cli", "tsc"),
            ("cli", "prettier"),
        )
        missing = [
            f"{component}:{name}"
            for component, name in required
            if not self._node_bin(component, name)
        ]
        if missing:
            raise GateFailure(
                "local Node dependencies are missing "
                f"({', '.join(missing)}); run `npm run ci:bootstrap` first"
            )

    def _require_python_dependencies(self, *modules: str) -> None:
        if self.dry_run:
            return
        code = "import " + ", ".join(modules)
        try:
            self.capture([self.python, "-c", code], timeout=20)
        except GateFailure as error:
            raise GateFailure(
                "local Python verification dependencies are missing; run `npm run ci:bootstrap` first"
            ) from error

    def doctor(self) -> None:
        mcp_ready = bool(
            self._node_bin("mcp", "vitest") and self._node_bin("mcp", "tsc")
        )
        cli_ready = bool(
            self._node_bin("cli", "vitest") and self._node_bin("cli", "tsc")
        )
        try:
            self.capture([self.python, "-c", "import pytest,mcp,yaml"], timeout=20)
            python_ready = True
        except GateFailure:
            python_ready = False

        cache = ROOT / ".daiharness" / "cache"
        markers = [
            name
            for name in ("reindex-needed", "wiki-sync-needed", "mcp-sync-needed")
            if (cache / name).exists()
        ]
        try:
            hook_path = self.capture(["git", "config", "--get", "core.hooksPath"])
        except GateFailure:
            hook_path = ""
        hooks_ready = hook_path == ".husky"
        ready = all((mcp_ready, cli_ready, python_ready, hooks_ready))
        print(
            "[local-ci] tooling: "
            f"mcp={'ready' if mcp_ready else 'missing'} "
            f"cli={'ready' if cli_ready else 'missing'} "
            f"python={'ready' if python_ready else 'missing'} "
            f"hooks={'ready' if hooks_ready else 'misconfigured'}"
        )
        print(f"[local-ci] bootstrap_required={'no' if ready else 'yes'}")
        print(
            f"[local-ci] maintenance_markers={','.join(markers) if markers else 'none'}"
        )

    def quick(self) -> None:
        self.run("product-truth", [self.python, "scripts/ci/verify-product-truth.py"])
        self.run(
            "adversarial-weak-model-rails",
            [self.python, "evals/adversarial-weak-model/run-evals.py", "--self-test"],
        )
        self.run("lite-overlays", [self.python, "scripts/lite/validate-overlays.py"])
        self.run(
            "kernel-token-budget", [self.bash, "scripts/lite/test-kernel-tokens.sh"]
        )
        self.run("git-diff-check", ["git", "diff", "--check"])

    def _working_tree_fingerprint(self) -> str:
        hasher = hashlib.sha256()
        for argv in (
            ["git", "status", "--porcelain=v1", "-z"],
            ["git", "diff", "--binary", "HEAD"],
        ):
            completed = subprocess.run(
                argv,
                cwd=ROOT,
                env=self._effective_env(),
                capture_output=True,
                check=False,
            )
            if completed.returncode != 0:
                raise GateFailure(f"workspace fingerprint failed: {' '.join(argv)}")
            hasher.update(completed.stdout)
        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
            env=self._effective_env(),
            capture_output=True,
            check=False,
        )
        if untracked.returncode != 0:
            raise GateFailure(
                "workspace fingerprint failed while listing untracked files"
            )
        for raw in filter(None, untracked.stdout.split(b"\0")):
            path = ROOT / raw.decode("utf-8", errors="surrogateescape")
            hasher.update(raw)
            if path.is_file():
                with path.open("rb") as handle:
                    while chunk := handle.read(1024 * 1024):
                        hasher.update(chunk)
        return hasher.hexdigest()

    def full(self) -> None:
        self._require_node_dependencies()
        self._require_python_dependencies("pytest", "mcp", "yaml")
        before = self._working_tree_fingerprint() if not self.dry_run else "dry-run"
        self.run(
            "required-repository-checks",
            [self.bash, "scripts/ci/run-required-checks.sh"],
            timeout=1800,
        )
        self.run(
            "skill-contracts",
            [
                self.bash,
                "scripts/testing/test-runner.sh",
                "--all",
                "--contract-only",
                "--no-color",
            ],
            timeout=900,
        )
        self.run("lite-overlays", [self.python, "scripts/lite/validate-overlays.py"])
        self.run(
            "kernel-token-budget", [self.bash, "scripts/lite/test-kernel-tokens.sh"]
        )
        if not self.dry_run:
            after = self._working_tree_fingerprint()
            status = "pass" if after == before else "fail"
            self.results.append(
                StepResult(
                    "generated-drift",
                    ["workspace-fingerprint"],
                    str(ROOT),
                    0 if status == "pass" else 1,
                    0,
                    status,
                )
            )
            if after != before:
                self.failed = True
                raise GateFailure("verification generated unexpected workspace drift")

    def security(self) -> None:
        self.run(
            "root-production-audit",
            [
                self.npm,
                "audit",
                "--package-lock-only",
                "--omit=dev",
                "--audit-level=high",
            ],
        )
        self.run(
            "standalone-mcp-production-audit",
            [
                self.npm,
                "--prefix",
                "mcp",
                "audit",
                "--package-lock-only",
                "--omit=dev",
                "--workspaces=false",
                "--audit-level=high",
            ],
        )
        self.run(
            "local-automation-policy",
            [self.python, "scripts/ci/verify-local-automation-policy.py"],
        )
        staged = self.capture(["git", "diff", "--cached", "--name-only"])
        if staged:
            self.run(
                "staged-secret-and-commit-policy",
                [self.bash, "scripts/ci/validate-commit.sh", "--staged"],
            )

    def _node_runtime(self, major: int) -> str:
        if self.primary_node and self._raw_node_major(self.primary_node) == major:
            return self.primary_node
        return self._resolve_node_runtime(major)

    def compatibility(self) -> None:
        self._require_node_dependencies()
        self.run("mcp-build", [self.npm, "--prefix", "mcp", "run", "build"])
        self.run("cli-typecheck", [self.npm, "run", "typecheck:cli"])
        self.run("cli-build", [self.npm, "run", "build:cli"])
        if self.dry_run:
            mcp_vitest = ROOT / "mcp" / "node_modules" / "vitest" / "vitest.mjs"
            cli_vitest = ROOT / "src" / "cli" / "node_modules" / "vitest" / "vitest.mjs"
            cli_entry = ROOT / "src" / "cli" / "dist" / "index.js"
        else:
            mcp_vitest = self._node_module_file("mcp", "vitest/vitest.mjs")
            cli_vitest = self._node_module_file("cli", "vitest/vitest.mjs")
            cli_entry = ROOT / "src" / "cli" / "dist" / "index.js"
            if not mcp_vitest or not cli_vitest or not cli_entry.is_file():
                raise GateFailure(
                    "compatibility matrix requires installed dependencies and a built CLI artifact"
                )
        for major in NODE_MATRIX:
            runtime = f"<node-{major}>" if self.dry_run else self._node_runtime(major)
            self.run(
                f"node{major}-mcp-tests",
                [runtime, mcp_vitest, "run", "--reporter=basic"],
                cwd=ROOT / "mcp",
                scrub_git_env=True,
            )
            self.run(
                f"node{major}-cli-tests",
                [runtime, cli_vitest, "run"],
                cwd=ROOT / "src" / "cli",
                scrub_git_env=True,
            )
            self.run(f"node{major}-cli-smoke", [runtime, cli_entry, "--version"])

    def _has_worktree_changes(self) -> bool:
        return bool(self.capture(["git", "status", "--porcelain=v1"]))

    def review(self) -> None:
        staged = bool(self.capture(["git", "diff", "--cached", "--name-only"]))
        if staged:
            scope = "staged"
            extra: list[str] = []
        elif self._has_worktree_changes():
            # The layer calls this "working"; GitNexus called it "all".
            scope = "working"
            extra = []
        else:
            scope = "compare"
            base = self.base_ref or "HEAD~1"
            extra = ["--base", base]
        self.run(
            "change-impact",
            [
                *self.dai_memory,
                "detect-changes",
                "--scope",
                scope,
                *extra,
            ],
        )
        openapi_base = self.base_ref or (
            "HEAD" if scope in {"staged", "all"} else "HEAD~1"
        )
        self.run(
            "openapi-contract-check",
            [
                self.python,
                "scripts/ci/openapi-contract-check.py",
                "--base-ref",
                openapi_base,
            ],
        )
        self.run("git-diff-check", ["git", "diff", "--check"])
        if staged:
            self.run(
                "staged-change-policy",
                [self.bash, "scripts/ci/validate-commit.sh", "--staged"],
            )

    def reindex(self, *, force: bool) -> None:
        # `ingest` re-reads what changed and rebuilds the code graph; `init`
        # would also rebuild the store, which is not what a reindex means.
        argv = [*self.dai_memory, "ingest", "--quiet"]
        if force:
            argv.append("--force")
        self.run("local-index", argv, timeout=900)
        if not self.dry_run:
            (ROOT / ".daiharness" / "cache" / "reindex-needed").unlink(missing_ok=True)

    def wiki(self, *, reindex: bool, generate: bool = False) -> None:
        if reindex:
            self.reindex(force=False)
        sequence = ROOT / "scripts" / "utilities" / "generate-sequence.ts"
        if sequence.is_file():
            tsx = self._node_bin("mcp", "tsx")
            if not tsx:
                raise GateFailure("tsx is missing; run `npm run ci:bootstrap` first")
            self.run("sequence-docs", [tsx, str(sequence)])
        if generate:
            # No provider, no model, no network: the layer's wiki is derived
            # from the graph, the recorded memory and the source, and every
            # page says so. The old step called a language model and needed
            # DAIHARNESS_WIKI_PROVIDER and DAIHARNESS_WIKI_MODEL; nothing here does.
            self.run(
                "wiki-generate",
                [*self.dai_memory, "wiki"],
                timeout=600,
            )
        self.run(
            "wiki-drift",
            [self.bash, "scripts/ci/verify-wiki-drift.sh", "--threshold", "0.3"],
        )
        if not self.dry_run:
            (ROOT / ".daiharness" / "cache" / "wiki-sync-needed").unlink(
                missing_ok=True
            )

    def dependencies(self, *, fix: bool) -> None:
        if fix:
            self.run(
                "root-audit-fix",
                [
                    self.npm,
                    "audit",
                    "fix",
                    "--package-lock-only",
                    "--omit=dev",
                    "--ignore-scripts",
                    "--no-fund",
                ],
            )
            self.run(
                "standalone-mcp-audit-fix",
                [
                    self.npm,
                    "--prefix",
                    "mcp",
                    "audit",
                    "fix",
                    "--package-lock-only",
                    "--omit=dev",
                    "--workspaces=false",
                    "--ignore-scripts",
                    "--no-fund",
                ],
            )
        self.security()
        self.run("dependency-outdated-report", [self.npm, "outdated"], check=False)

    def _staged_files(self) -> list[Path]:
        raw = self.capture(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"]
        )
        return [
            ROOT / item for item in raw.split("\0") if item and (ROOT / item).is_file()
        ]

    def _format_staged(self) -> None:
        staged = self._staged_files()
        if not staged:
            return
        python_files = [path for path in staged if path.suffix == ".py"]
        mcp_ts = [
            path
            for path in staged
            if path.suffix == ".ts" and (ROOT / "mcp" / "src") in path.parents
        ]
        # dist/ is emitted by cli-build, which uses its own quote style. Letting
        # prettier rewrite and restage it makes every commit carry a spurious
        # dist diff that the next build immediately reverts.
        cli_ts = [
            path
            for path in staged
            if path.suffix == ".ts"
            and (ROOT / "src" / "cli") in path.parents
            and (ROOT / "src" / "cli" / "dist") not in path.parents
        ]
        shell_files = [
            path
            for path in staged
            if path.suffix == ".sh" and (ROOT / "scripts") in path.parents
        ]
        touched: list[Path] = []
        if python_files:
            self.run(
                "ruff-staged-check",
                [self.python, "-m", "ruff", "check", "--fix", *python_files],
            )
            self.run(
                "ruff-staged-format",
                [self.python, "-m", "ruff", "format", *python_files],
            )
            touched.extend(python_files)
        if mcp_ts:
            eslint = self._node_bin("mcp", "eslint")
            prettier = self._node_bin("mcp", "prettier")
            assert eslint and prettier
            self.run("mcp-eslint-staged", [eslint, "--fix", *mcp_ts])
            self.run("mcp-prettier-staged", [prettier, "--write", *mcp_ts])
            touched.extend(mcp_ts)
        if cli_ts:
            prettier = self._node_bin("cli", "prettier")
            assert prettier
            self.run("cli-prettier-staged", [prettier, "--write", *cli_ts])
            touched.extend(cli_ts)
        if shell_files:
            shellcheck = self._resolve_tool("shellcheck")
            if not shellcheck:
                raise GateFailure("shellcheck is required for staged shell scripts")
            excludes = (
                "SC2296,SC2034,SC2155,SC2329,SC2005,SC2206,SC2221,SC2222,SC2030,"
                "SC2031,SC2295,SC2148,SC1037,SC2012,SC2016,SC2001,SC2086,SC2115,"
                "SC2126,SC2064,SC2015,SC2162,SC2207,SC2129,SC2038,SC2116,SC2044,"
                "SC2059,SC2120,SC2119,SC2216,SC2320,SC2181,SC2178,SC2128,SC2164"
            )
            self.run("shellcheck-staged", [shellcheck, "-e", excludes, *shell_files])
        if touched:
            relative = [path.relative_to(ROOT) for path in dict.fromkeys(touched)]
            self.run("restage-formatted-files", ["git", "add", "--", *relative])
        self.run("staged-diff-check", ["git", "diff", "--cached", "--check"])

    def precommit(self) -> None:
        self._require_node_dependencies()
        self._require_python_dependencies("pytest", "mcp", "yaml", "ruff")
        self.run(
            "wiki-drift",
            [self.bash, "scripts/ci/verify-wiki-drift.sh", "--threshold", "0.3"],
        )
        self.review()
        self._format_staged()
        mcp_tsc = self._node_bin("mcp", "tsc")
        cli_tsc = self._node_bin("cli", "tsc")
        mcp_vitest = self._node_module_file("mcp", "vitest/vitest.mjs")
        cli_vitest = self._node_module_file("cli", "vitest/vitest.mjs")
        assert mcp_tsc and cli_tsc and mcp_vitest and cli_vitest
        self.run("mcp-typecheck", [mcp_tsc, "--noEmit"], cwd=ROOT / "mcp")
        # The MCP stdio and end-to-end tests run the emitted server, so the
        # build must exist and match the checked source before mcp-tests runs.
        self.run("mcp-emit", [mcp_tsc, "--noCheck"], cwd=ROOT / "mcp")
        self.run("cli-typecheck", [cli_tsc, "--noEmit"], cwd=ROOT / "src" / "cli")
        self.run("cli-build", [self.npm, "run", "build:cli"])
        self.run(
            "docs-continuity",
            [
                self.node,
                "src/cli/dist/index.js",
                "docs",
                "gate",
                ".",
                "--staged",
                "--json",
            ],
        )
        self.run(
            "mcp-tests",
            [self.node, mcp_vitest, "run", "--reporter=basic"],
            cwd=ROOT / "mcp",
            scrub_git_env=True,
        )
        self.run(
            "cli-tests",
            [self.node, cli_vitest, "run"],
            cwd=ROOT / "src" / "cli",
            scrub_git_env=True,
        )
        # The verification gate guards every turn, but its own suite lived outside
        # CI and rotted unnoticed. Baselined so inherited red stays pinned and a
        # new failure is reported.
        self.run(
            "python-gate-tests",
            [
                self.python,
                "scripts/ci/pytest_gate.py",
                "tests/lite/",
                "--baseline",
                "tests/lite_known_failures.txt",
            ],
            scrub_git_env=True,
            # Same under-budget mistake this file already fixed one step below.
            # Measured on a working machine, nothing else competing for it:
            # **1444s**, exit 0, no new failures. The 1200s budget reported that
            # as `timeout; process tree terminated` with no output at all,
            # because `pytest -q` prints nothing until it ends -- so a suite that
            # passes read as a suite that hangs.
            #
            # The cost is structural rather than incidental: every test in
            # tests/lite spawns verify_gate.py, which fingerprints the real
            # repository rather than the temp one the test hands it. That is 8.5s
            # a fingerprint here, twice per test, across 91 tests. Fixing the
            # fingerprint would be the better repair; until then the budget has
            # to cover what the suite actually costs.
            timeout=2700,
        )
        self.run(
            "python-unit-tests",
            [
                self.python,
                "scripts/ci/pytest_gate.py",
                "tests/unit_tests/",
                "--baseline",
                "tests/known_failures.txt",
            ],
            scrub_git_env=True,
            # Re-measured on 2026-11-12, because 2700s killed this step twice in
            # a row and reported a suite that passes as a suite that hangs --
            # the third time this file has been under-budget here.
            #
            # **2569s** (42m44s) for the whole suite with nothing else competing
            # for the box, exit 1 on baselined failures only. The old comment's
            # "414s idle" no longer describes anything: 2700s left 5% headroom
            # over the idle cost, and this step runs twelfth, after the machine
            # has already been working for twenty minutes. 3600s is 40% over the
            # measured idle cost.
            #
            # Two tests are 21% of that: test_roadmap_completion's
            # `..._contract_and_failure_path_are_executable` (290s) and
            # `..._replay_on_unchanged_tree` (252s). Both clone the worktree, and
            # the clone copies node_modules because it is in neither
            # SNAPSHOT_EXCLUDED_DIRS nor VERIFIER_VOLATILE_MOUNTS. Mounting it
            # instead -- recorded as `snapshot-mount-node-modules` -- is the
            # structural repair and would bring the suite back under 2700s on its
            # own. Until then the budget has to cover what the suite costs.
            #
            # 2026-12-20: the December upstream port took the suite to 1,866
            # tests. A sequential run with nothing else on the box cost
            # **3894s** once one hung WMI query was taken out, and 3600s
            # killed the gate run that followed. 5400s is 39% over that.
            timeout=5400,
        )

    def commit_message(self, message_file: str) -> None:
        commitlint = self._node_bin("mcp", "commitlint")
        if not commitlint:
            raise GateFailure("commitlint is missing; run `npm run ci:bootstrap` first")
        message_path = Path(message_file)
        if not message_path.is_absolute():
            message_path = (ROOT / message_path).resolve()
        self.run(
            "commit-message",
            [commitlint, "--edit", message_path],
            cwd=ROOT / "mcp",
        )

    def all(self) -> None:
        self.full()
        self.compatibility()
        self.review()
        self.wiki(reindex=False)

    def write_report(self, mode: str) -> Path:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        effective_node = ""
        if self.primary_node:
            try:
                effective_node = self.capture(
                    [self.primary_node, "-p", "process.versions.node"],
                    effective_env=False,
                )
            except GateFailure:
                effective_node = "unavailable"
        try:
            head = self.capture(["git", "rev-parse", "HEAD"])
            branch = self.capture(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        except GateFailure:
            head = ""
            branch = ""
        payload = {
            "schema": "dai-harness-local-ci/v1",
            "mode": mode,
            "status": "fail" if self.failed else "pass",
            "dryRun": self.dry_run,
            "startedAt": self.started_wall.isoformat(),
            "durationMs": int((time.monotonic() - self.started_at) * 1000),
            "host": {
                "os": platform.system(),
                "python": platform.python_version(),
                "node": effective_node,
                "nodeBinary": self.primary_node or "",
            },
            "repository": {"head": head, "branch": branch},
            "steps": [asdict(item) for item in self.results],
        }
        timestamped = REPORT_DIR / now.strftime("%Y%m%dT%H%M%SZ.json")
        timestamped.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        (REPORT_DIR / "latest.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
        return timestamped


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="DAI Harness provider-neutral local CI"
    )
    result.add_argument(
        "mode",
        choices=(
            "doctor",
            "bootstrap",
            "quick",
            "full",
            "security",
            "compat",
            "review",
            "reindex",
            "wiki",
            "deps",
            "precommit",
            "commitmsg",
            "all",
        ),
    )
    result.add_argument("--dry-run", action="store_true")
    result.add_argument(
        "--no-preflight",
        action="store_true",
        help="Testing/planning only; do not use for a real gate",
    )
    result.add_argument("--keep-going", action="store_true")
    result.add_argument("--timeout", type=int, default=600)
    result.add_argument("--base-ref")
    result.add_argument("--message-file")
    result.add_argument(
        "--force", action="store_true", help="Force reindex when mode=reindex"
    )
    result.add_argument(
        "--fix",
        action="store_true",
        help="Apply non-major audit lock fixes when mode=deps",
    )
    result.add_argument(
        "--generate-wiki",
        action="store_true",
        help="Generate the local code wiki (dai-memory wiki) when mode=wiki",
    )
    return result


def main() -> int:
    args = parser().parse_args()
    runner = LocalCI(
        dry_run=args.dry_run,
        keep_going=args.keep_going,
        timeout=args.timeout,
        base_ref=args.base_ref,
    )
    try:
        if not args.no_preflight:
            runner.preflight()
        if args.mode == "doctor":
            runner.doctor()
        elif args.mode == "bootstrap":
            runner.bootstrap()
        elif args.mode == "quick":
            runner.quick()
        elif args.mode == "full":
            runner.full()
        elif args.mode == "security":
            runner.security()
        elif args.mode == "compat":
            runner.compatibility()
        elif args.mode == "review":
            runner.review()
        elif args.mode == "reindex":
            runner.reindex(force=args.force)
        elif args.mode == "wiki":
            runner.wiki(reindex=True, generate=args.generate_wiki)
        elif args.mode == "deps":
            runner.dependencies(fix=args.fix)
        elif args.mode == "precommit":
            runner.precommit()
        elif args.mode == "commitmsg":
            if not args.message_file:
                raise GateFailure("commitmsg mode requires --message-file")
            runner.commit_message(args.message_file)
        elif args.mode == "all":
            runner.all()
    except (GateFailure, FileNotFoundError, ValueError) as error:
        runner.failed = True
        print(f"[local-ci] FAIL: {error}", file=sys.stderr)
    report = runner.write_report(args.mode)
    print(f"\n[local-ci] report: {report.relative_to(ROOT)}")
    return 1 if runner.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
