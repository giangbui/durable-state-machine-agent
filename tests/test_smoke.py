import asyncio
import uuid

from temporalio.api.enums.v1 import EventType
from temporalio.client import WorkflowUpdateFailedError
from temporalio.langgraph import LangGraphPlugin
from temporalio.worker import Worker

from smoke_app import SmokeWorkflow, build_smoke_graph

UPDATE_DEADLINE_SECONDS = 10


async def decide_when_waiting(handle, decision: str) -> None:
    """Send the decide update, retrying only while the run has not reached the interrupt."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + UPDATE_DEADLINE_SECONDS
    while True:
        try:
            await handle.execute_update(SmokeWorkflow.decide, decision)
            return
        except WorkflowUpdateFailedError as err:
            not_waiting = "not waiting for a decision" in str(err.cause)
            if not not_waiting or loop.time() >= deadline:
                raise
        await asyncio.sleep(0.1)


async def test_activity_node_then_interrupt_resumed_by_update(temporal_env):
    question, decision = "q", "approve"
    task_queue = f"smoke-{uuid.uuid4()}"
    plugin = LangGraphPlugin(graphs={"smoke": build_smoke_graph()})

    async with Worker(
        temporal_env.client,
        task_queue=task_queue,
        workflows=[SmokeWorkflow],
        plugins=[plugin],
    ):
        handle = await temporal_env.client.start_workflow(
            SmokeWorkflow.run,
            question,
            id=f"smoke-{uuid.uuid4()}",
            task_queue=task_queue,
        )
        await decide_when_waiting(handle, decision)
        result = await handle.result()

    assert result == {
        "question": question,
        "draft": f"draft for {question}",
        "decision": decision,
    }

    history = await handle.fetch_history()
    scheduled = [
        event.activity_task_scheduled_event_attributes.activity_type.name
        for event in history.events
        if event.event_type == EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED
    ]
    assert len(scheduled) == 1
    assert "draft" in scheduled[0]
