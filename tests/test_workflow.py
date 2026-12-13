"""ResearchWorkflow on a local Temporal dev server."""

import asyncio

import pytest
from conftest import per_attempt, wait_for_status
from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError
from temporalio.exceptions import ActivityError

from durable_state_machine_agent.workflow import RunResult


async def test_always_fail_stops_at_limit(make_worker, start_run, run_ledger, run_id):
    seen = []

    def ended(status):
        seen.append(status)
        return status.outcome is not None

    async with make_worker():
        handle = await start_run(None)
        status = await wait_for_status(handle, ended)
        result = await asyncio.wait_for(handle.result(), timeout=10)

    assert result == RunResult(
        run_id=run_id, outcome="retry_limit_reached", attempts=3, final_answer=None
    )
    assert not any(status.waiting_for_approval for status in seen)
    for count in (run_ledger.calls, run_ledger.executions):
        assert per_attempt(count, status.execution_id, "research") == [0, 1, 1, 1, 0]
        assert per_attempt(count, status.execution_id, "answer") == [0, 0, 0, 0, 0]


async def test_pause_reached(make_worker, start_run, run_ledger, run_id):
    async with make_worker():
        handle = await start_run(0)
        status = await wait_for_status(handle, lambda status: status.waiting_for_approval)

    assert status.run_id == run_id
    assert status.step == "awaiting_approval"
    assert status.attempts == 1
    assert status.verdict == "pass"
    assert status.outcome is None
    assert "Why is the sky blue?" in status.pending_review["findings"]
    assert status.pending_review["score"] == 0.9
    assert status.pending_review["attempts"] == 1
    assert per_attempt(run_ledger.calls, status.execution_id, "answer") == [0, 0, 0, 0, 0]


async def test_activity_retry_is_not_a_research_iteration(make_worker, start_run, run_ledger):
    # The fault names the execution ID, so the run starts before its worker does.
    handle = await start_run(0)
    execution_id = handle.result_run_id

    async with make_worker(crash_at=f"{execution_id}/research/1:raise_once"):
        status = await wait_for_status(handle, lambda status: status.waiting_for_approval)

    assert status.attempts == 1
    assert per_attempt(run_ledger.calls, execution_id, "research") == [0, 2, 0, 0, 0]
    assert per_attempt(run_ledger.executions, execution_id, "research") == [0, 1, 0, 0, 0]


async def test_activity_retries_exhausted_fail_the_run(make_worker, start_run, run_ledger):
    """Takes about 15 s: the retry policy waits 1, 2, 4, and 8 s between 5 attempts."""
    handle = await start_run(0)
    execution_id = handle.result_run_id

    async with make_worker(crash_at=f"{execution_id}/plan/0:raise_always"):
        with pytest.raises(WorkflowFailureError) as failure:
            await asyncio.wait_for(handle.result(), timeout=40)

    assert isinstance(failure.value.cause, ActivityError)
    assert (await handle.describe()).status == WorkflowExecutionStatus.FAILED
    assert run_ledger.calls(f"{execution_id}/plan/0") == 5
    assert per_attempt(run_ledger.calls, execution_id, "research") == [0, 0, 0, 0, 0]
