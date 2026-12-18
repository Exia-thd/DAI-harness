"""Windows census rows: a recycled parent pid must not adopt an older process."""

from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/runtime"))
import host_job_runner  # noqa: E402
import process_census  # noqa: E402


def test_parent_born_after_the_child_is_a_recycled_pid_not_a_parent():
    rows = process_census._windows_rows(
        [
            (100, 200, 50),  # long-lived; its real parent (once pid 200) exited
            (200, 9, 300),  # a newer process that was given pid 200 again
        ]
    )
    assert rows[100][0] == 0
    assert rows[200][0] == 9


def test_genuine_and_orphaned_parent_links_are_kept():
    rows = process_census._windows_rows(
        [(10, 1, 100), (11, 10, 150), (12, 77, 160), (13, 10, 100)]
    )
    assert rows[11][0] == 10  # parent alive and older
    assert rows[12][0] == 77  # parent exited: nothing in this snapshot reuses it
    assert rows[13][0] == 10  # same creation tick is not proof of reuse


def test_exited_parent_still_held_open_is_checked_too():
    entries = [(100, 200, 50), (101, 200, 400)]
    rows = process_census._windows_rows(entries, {200: 300})
    assert rows[100][0] == 0  # older than the exited holder of pid 200
    assert rows[101][0] == 200  # born after it: a genuine orphan


def test_unknown_creation_time_still_drops_the_row_not_the_link():
    rows = process_census._windows_rows([(10, 1, None), (11, 10, 150)])
    assert 10 not in rows and rows[11][0] == 10


class _Leader:
    pid = 42_424

    def __init__(self):
        self.exited = False

    def poll(self):
        return 0 if self.exited else None


def test_stale_parent_link_does_not_quarantine_or_signal_a_job(monkeypatch):
    """An unrelated older process whose dead parent's pid was recycled by the
    job leader must not be counted as an escaped descendant."""
    leader = _Leader()
    signalled = []
    calls = 0

    def table():
        nonlocal calls
        calls += 1
        entries = [(7_777, leader.pid, 1_000)]  # unrelated, older than the leader
        if calls < 3:
            entries.append((leader.pid, 4, 9_000))
            return process_census._windows_rows(entries)
        # Exited: gone from the snapshot, but its Popen handle keeps its birth.
        leader.exited = True
        return process_census._windows_rows(entries, {leader.pid: 9_000})

    monkeypatch.setattr(host_job_runner, "process_table", table)
    monkeypatch.setattr(
        process_census, "signal_tree", lambda *a, **k: signalled.append(a)
    )
    quiescent, stopped = host_job_runner.supervise(
        leader, threading.Event(), time.monotonic() + 5, lambda: True
    )
    diagnostics = leader._daiharness_supervision_diagnostics
    assert diagnostics["escaped_children"] == []
    assert (quiescent, stopped, signalled) == (True, False, [])
