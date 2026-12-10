import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from durable_state_machine_agent.ledger import InjectedFault, Ledger

OP = "run-1/exec-1/research/1"
WAIT_SECONDS = 5


def result_file(root: Path, op_id: str) -> Path:
    return root / "results" / f"{quote(op_id, safe='')}.json"


def marker_text(root: Path) -> str:
    try:
        return (root / "crash-point.reached").read_text()
    except FileNotFoundError:
        return ""


def wait_until(predicate) -> bool:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def counted_work(value: dict):
    runs = []

    def work() -> dict:
        runs.append(1)
        return value

    return work, runs


def start_blocked_perform(root: Path, phase: str) -> threading.Thread:
    crash_at = f"{OP}:{phase}"
    ledger = Ledger(root, crash_at=crash_at)
    thread = threading.Thread(target=ledger.perform, args=(OP, lambda: {"v": 1}), daemon=True)
    thread.start()
    assert wait_until(lambda: marker_text(root) == crash_at)
    return thread


def test_second_perform_returns_stored_result_without_running_work(tmp_path):
    ledger = Ledger(tmp_path)
    work, runs = counted_work({"v": 1})

    assert ledger.perform(OP, work) == {"v": 1}
    assert ledger.perform(OP, work) == {"v": 1}

    assert ledger.calls(OP) == 2
    assert ledger.executions(OP) == 1
    assert len(runs) == 1


def test_execution_is_recorded_while_work_is_still_running(tmp_path):
    ledger = Ledger(tmp_path)
    seen_during_work = []

    def work() -> dict:
        seen_during_work.append(ledger.executions(OP))
        return {"v": 1}

    ledger.perform(OP, work)

    assert seen_during_work == [1]


def test_new_root_reports_zero_counts(tmp_path):
    ledger = Ledger(tmp_path / "fresh")

    assert ledger.calls(OP) == 0
    assert ledger.executions(OP) == 0


def test_overlapping_performs_both_run_work_and_return_one_stored_result(tmp_path):
    ledger = Ledger(tmp_path)
    barrier = threading.Barrier(2, timeout=WAIT_SECONDS)
    results = {}

    def run(name: str) -> None:
        def work() -> dict:
            barrier.wait()
            return {"by": name}

        results[name] = ledger.perform(OP, work)

    threads = [threading.Thread(target=run, args=(name,), daemon=True) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2 * WAIT_SECONDS)

    assert not any(thread.is_alive() for thread in threads)
    assert results["a"] == results["b"]
    assert results["a"] in ({"by": "a"}, {"by": "b"})
    assert ledger.executions(OP) == 2


def test_before_work_blocks_before_recording_an_execution(tmp_path):
    thread = start_blocked_perform(tmp_path, "before_work")

    assert Ledger(tmp_path).executions(OP) == 0
    assert not result_file(tmp_path, OP).exists()
    assert thread.is_alive()

    retry = Ledger(tmp_path)
    assert retry.perform(OP, lambda: {"v": 1}) == {"v": 1}
    assert retry.executions(OP) == 1


def test_after_work_blocks_after_storing_the_result(tmp_path):
    thread = start_blocked_perform(tmp_path, "after_work")

    assert Ledger(tmp_path).executions(OP) == 1
    assert result_file(tmp_path, OP).exists()
    assert thread.is_alive()

    retry = Ledger(tmp_path)
    work, runs = counted_work({"v": 2})
    assert retry.perform(OP, work) == {"v": 1}
    assert retry.calls(OP) == 2
    assert retry.executions(OP) == 1
    assert runs == []


def test_raise_once_fails_the_first_call_after_storing_the_result(tmp_path):
    ledger = Ledger(tmp_path, crash_at=f"{OP}:raise_once")
    work, runs = counted_work({"v": 1})

    with pytest.raises(InjectedFault):
        ledger.perform(OP, work)
    assert ledger.perform(OP, work) == {"v": 1}

    assert ledger.calls(OP) == 2
    assert ledger.executions(OP) == 1
    assert len(runs) == 1


def test_raise_always_fails_every_call_before_any_execution(tmp_path):
    ledger = Ledger(tmp_path, crash_at=f"{OP}:raise_always")
    work, runs = counted_work({"v": 1})

    for _ in range(3):
        with pytest.raises(InjectedFault):
            ledger.perform(OP, work)

    assert ledger.calls(OP) == 3
    assert ledger.executions(OP) == 0
    assert runs == []
    assert not result_file(tmp_path, OP).exists()


@pytest.mark.parametrize("crash_at", [f"{OP}:explode", OP, ":before_work"])
def test_invalid_crash_at_is_rejected(tmp_path, crash_at):
    with pytest.raises(ValueError):
        Ledger(tmp_path, crash_at=crash_at)


@pytest.mark.parametrize("phase", ["before_work", "after_work", "raise_once", "raise_always"])
def test_hook_for_another_op_id_does_not_fire(tmp_path, phase):
    ledger = Ledger(tmp_path, crash_at=f"run-1/exec-1/plan/0:{phase}")
    results = []
    thread = threading.Thread(
        target=lambda: results.append(ledger.perform(OP, lambda: {"v": 1})), daemon=True
    )

    thread.start()
    thread.join(timeout=WAIT_SECONDS)

    assert results == [{"v": 1}]
    assert ledger.executions(OP) == 1
    assert marker_text(tmp_path) == ""
