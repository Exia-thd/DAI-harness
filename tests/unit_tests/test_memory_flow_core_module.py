"""memory_flow.py must load, and be able to call, the modules it depends on.

Two skews broke every memory_flow subcommand (capture, context, recent) and
each one degraded silently instead of failing:

* a product rename rewrote the core module name into a path, so
  ``Path.with_name`` raised ValueError before any store was opened;
* the memory core was ported from upstream without the continuity helpers it
  calls, so the next step raised AttributeError.

These checks load modules and exercise helpers inside a temporary directory;
none of them opens the real memory store.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MEMORY_DIR = ROOT / "scripts" / "memory"
FLOW = MEMORY_DIR / "memory_flow.py"
CORE = MEMORY_DIR / "mem0-v2.py"
CONTINUITY = MEMORY_DIR / "continuity.py"
REQUIRED = ("add", "get_connection", "list_all", "memory_get", "search")


def _load_flow():
    # memory_flow imports its sibling modules, as it does when run as a script.
    if str(FLOW.parent) not in sys.path:
        sys.path.insert(0, str(FLOW.parent))
    spec = importlib.util.spec_from_file_location("memory_flow_under_test", FLOW)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_memory_core_module_resolves_beside_memory_flow() -> None:
    core = _load_flow().memory_module()
    assert Path(core.__file__).resolve().parent == FLOW.parent


def test_memory_core_provides_every_method_memory_flow_calls() -> None:
    core = _load_flow().memory_module()
    assert hasattr(core, "MemoryDB")
    missing = [
        name for name in REQUIRED if not callable(getattr(core.MemoryDB, name, None))
    ]
    assert missing == []


def _continuity():
    if str(MEMORY_DIR) not in sys.path:
        sys.path.insert(0, str(MEMORY_DIR))
    spec = importlib.util.spec_from_file_location("continuity_under_test", CONTINUITY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_continuity_provides_every_attribute_the_memory_layer_references() -> None:
    referenced = set()
    for source in (FLOW, CORE):
        referenced |= set(
            re.findall(r"\bcontinuity\.(\w+)", source.read_text(encoding="utf-8"))
        )
    module = _continuity()
    missing = sorted(name for name in referenced if not hasattr(module, name))
    assert missing == []


def _signatures(path: Path) -> dict[str, ast.arguments]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name: node.args for node in tree.body if isinstance(node, ast.FunctionDef)
    }


def test_every_continuity_call_matches_the_callee_signature() -> None:
    """A name existing is not enough: a third skew passed an unknown keyword."""
    signatures = _signatures(CONTINUITY)
    problems = []
    for source in (FLOW, CORE):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "continuity"
            ):
                continue
            args = signatures.get(node.func.attr)
            if args is None:
                continue  # aliases and constants are covered by the attribute test
            accepted = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
            positional = len(args.posonlyargs + args.args)
            where = f"{source.name}:{node.lineno} continuity.{node.func.attr}"
            for keyword in node.keywords:
                if keyword.arg and keyword.arg not in accepted and args.kwarg is None:
                    problems.append(f"{where} unknown keyword {keyword.arg!r}")
            if len(node.args) > positional and args.vararg is None:
                problems.append(f"{where} passes too many positional arguments")
    assert problems == []


def test_invalid_checkpoint_ttl_is_refused_before_any_state_is_written(
    tmp_path: Path,
) -> None:
    module = _continuity()
    payload = {field: [] for field in module.PAYLOAD_FIELDS}
    for ttl in (0, -1, module.MAX_TTL_SECONDS + 1, True, 3.5, "60"):
        try:
            module.write_checkpoint(
                tmp_path, "s1", "t1", "handoff", payload, ttl_seconds=ttl
            )
        except module.ContinuityError as error:
            assert str(error) == "checkpoint_ttl_invalid", ttl
        else:
            raise AssertionError(f"ttl_seconds={ttl!r} was accepted")
    assert list(tmp_path.iterdir()) == []


def test_symlink_check_accepts_an_ordinary_directory(tmp_path: Path) -> None:
    plain = tmp_path / "plain" / "child"
    plain.mkdir(parents=True)
    assert _continuity()._has_symlink_component(plain) is False


def test_writer_lock_opens_and_locks_inside_the_session_directory(
    tmp_path: Path,
) -> None:
    module = _continuity()
    lock_path = tmp_path / ".writer.lock"
    assert not lock_path.exists()
    with module._open_writer_lock(tmp_path) as writer:
        module._lock_exclusive(writer)
        assert lock_path.is_file()
        assert not writer.closed
    assert writer.closed
