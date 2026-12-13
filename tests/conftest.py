import asyncio
import uuid
from collections.abc import Callable

import pytest
from temporalio.client import WorkflowHandle
from temporalio.testing import WorkflowEnvironment

from durable_state_machine_agent.ledger import Ledger
from durable_state_machine_agent.settings import Settings
from durable_state_machine_agent.worker import build_worker
from durable_state_machine_agent.workflow import ResearchWorkflow, RunInput, RunStatus


@pytest.fixture(scope="session")
async def temporal_env():
    """A local Temporal dev server shared by every test in the session."""
    async with await WorkflowEnvironment.start_local() as env:
        yield env


@pytest.fixture
def run_id():
    return f"test-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def settings(run_id, tmp_path):
    """The run ID is also the task queue, so a worker never takes another test's work."""
    return Settings(task_queue=run_id, data_dir=tmp_path)


@pytest.fixture
def run_ledger(settings):
    """Reads the counts that every worker of this test writes."""
    return Ledger(settings.ledger_dir)


@pytest.fixture
def make_worker(temporal_env, settings):
    """Build an in-process worker. Start it with `async with`."""

    def make(crash_at: str | None = None):
        return build_worker(temporal_env.client, settings, Ledger(settings.ledger_dir, crash_at))

    return make


@pytest.fixture
def start_run(temporal_env, settings, run_id):
    async def start(failures_before_pass: int | None) -> WorkflowHandle:
        return await temporal_env.client.start_workflow(
            ResearchWorkflow.run,
            RunInput("Why is the sky blue?", failures_before_pass),
            id=run_id,
            task_queue=settings.task_queue,
        )

    return start


async def wait_for_status(
    handle: WorkflowHandle, predicate: Callable[[RunStatus], bool], timeout: float = 10
) -> RunStatus:
    """Poll the status query until predicate accepts a status."""
    status = None
    try:
        async with asyncio.timeout(timeout):
            while True:
                status = await handle.query(ResearchWorkflow.status)
                if predicate(status):
                    return status
                await asyncio.sleep(0.02)
    except TimeoutError:
        pytest.fail(f"status not reached in {timeout} s, last status: {status}")


def per_attempt(count: Callable[[str], int], execution_id: str, node: str) -> list[int]:
    """Ledger counts for attempts 0 to 4, one past each end of the research range 1 to 3.

    Pass `ledger.calls` or `ledger.executions` as count.
    """
    return [count(f"{execution_id}/{node}/{attempt}") for attempt in range(5)]
