"""
Pytest configuration.
"""

import os
import sys
from pathlib import Path

import pytest

# Add scripts/ to sys.path
_project_root = Path(__file__).parent.parent.resolve()
_scripts = _project_root / "scripts"

if str(_scripts) not in sys.path:
    sys.path.insert(0, str(_scripts))


def pytest_configure(config):
    """Configure pytest markers."""
    config.addinivalue_line(
        "markers", "integration: mark test as integration test (requires services)"
    )
    config.addinivalue_line("markers", "unit: mark test as unit test")


def _is_missing_symlink_privilege(excinfo) -> bool:
    error = excinfo.value if excinfo is not None else None
    return isinstance(error, OSError) and getattr(error, "winerror", None) == 1314


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Skip, rather than fail, a test that could not create its symlink fixture.

    Windows refuses symlink creation without SeCreateSymbolicLinkPrivilege
    (WinError 1314, "A required privilege is not held by the client"). Several
    tests here build a symlink to prove that code refuses to follow one; on a
    host without the privilege the fixture cannot exist, so the behaviour is
    untested there, not broken. Same rule the per-test `_can_symlink` helpers
    apply; only this exact error is converted.
    """
    outcome = yield
    report = outcome.get_result()
    if (
        os.name == "nt"
        and report.failed
        and call.excinfo is not None
        and _is_missing_symlink_privilege(call.excinfo)
    ):
        report.outcome = "skipped"
        report.longrepr = (
            str(item.path),
            item.location[1] or 0,
            "Skipped: symlink fixture needs SeCreateSymbolicLinkPrivilege on Windows",
        )
