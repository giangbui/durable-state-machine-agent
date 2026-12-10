"""Test-local two-node graph and workflow for the LangGraphPlugin smoke test.

The ``draft`` node runs as a Temporal activity. The ``review`` node runs in
the workflow and pauses on ``interrupt()`` until a Workflow Update resumes it.
"""

from datetime import timedelta
from typing import TypedDict

from temporalio import workflow
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command, interrupt
    from temporalio.langgraph import graph


class SmokeState(TypedDict, total=False):
    question: str
    draft: str
    decision: str


def draft(state: SmokeState) -> SmokeState:
    return {"draft": f"draft for {state['question']}"}


def review(state: SmokeState) -> SmokeState:
    decision = interrupt(state["draft"])
    return {"decision": decision}


def build_smoke_graph() -> StateGraph:
    builder = StateGraph(SmokeState)
    builder.add_node(
        "draft",
        draft,
        metadata={
            "execute_in": "activity",
            "start_to_close_timeout": timedelta(seconds=10),
        },
    )
    builder.add_node("review", review, metadata={"execute_in": "workflow"})
    builder.add_edge(START, "draft")
    builder.add_edge("draft", "review")
    builder.add_edge("review", END)
    return builder


@workflow.defn
class SmokeWorkflow:
    def __init__(self) -> None:
        self._pending: str | None = None
        self._decision: str | None = None

    @workflow.run
    async def run(self, question: str) -> dict:
        app = graph("smoke").compile(checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": workflow.info().workflow_id}}

        result = await app.ainvoke({"question": question}, config)
        self._pending = result["__interrupt__"][0].value

        await workflow.wait_condition(lambda: self._decision is not None)

        await app.ainvoke(Command(resume=self._decision), config)
        snapshot = await app.aget_state(config)
        return dict(snapshot.values)

    @workflow.update
    async def decide(self, decision: str) -> None:
        await workflow.wait_condition(lambda: True)
        if self._pending is None or self._decision is not None:
            raise ApplicationError("not waiting for a decision")
        self._decision = decision
