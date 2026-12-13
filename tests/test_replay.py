"""Recorded histories replay without a nondeterminism error (NFR-3, AC-16)."""

import asyncio
from datetime import timedelta

import pytest
from temporalio.client import WorkflowHistory
from temporalio.langgraph import LangGraphPlugin
from temporalio.worker import Replayer, WorkflowReplayResult
from temporalio.workflow import NondeterminismError

from durable_state_machine_agent import graph
from durable_state_machine_agent.workflow import ResearchWorkflow


@pytest.fixture
async def always_fail_history(make_worker, start_run):
    async with make_worker():
        handle = await start_run(None)
        await asyncio.wait_for(handle.result(), timeout=10)
    return await handle.fetch_history()


@pytest.fixture
def replay(run_ledger):
    async def run(history: WorkflowHistory) -> WorkflowReplayResult:
        options = {"start_to_close_timeout": timedelta(seconds=10)}
        plugin = LangGraphPlugin(graphs={"research": graph.build_graph(run_ledger, options)})
        replayer = Replayer(workflows=[ResearchWorkflow], plugins=[plugin])
        return await replayer.replay_workflow(history)

    return run


async def test_always_fail_history_replays(always_fail_history, replay):
    result = await replay(always_fail_history)

    assert result.replay_failure is None


async def test_replay_detects_a_changed_loop_limit(always_fail_history, replay, monkeypatch):
    def stop_after_two_attempts(state):
        return "research" if state["attempts"] < 2 else "stop_at_limit"

    monkeypatch.setattr(graph, "route_after_evaluate", stop_after_two_attempts)

    with pytest.raises(NondeterminismError):
        await replay(always_fail_history)
