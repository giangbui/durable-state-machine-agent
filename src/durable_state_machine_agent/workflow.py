"""The durable workflow that runs the research graph."""

from dataclasses import dataclass

from temporalio import workflow

from .state import RECURSION_LIMIT, Outcome, Verdict

with workflow.unsafe.imports_passed_through():
    from langgraph.checkpoint.memory import InMemorySaver
    from temporalio.langgraph import graph


@dataclass
class RunInput:
    question: str
    failures_before_pass: int | None = 0


@dataclass
class RunStatus:
    run_id: str
    execution_id: str
    step: str = "starting"  # Last finished node, "starting", or "awaiting_approval".
    attempts: int = 0
    verdict: Verdict | None = None
    waiting_for_approval: bool = False
    pending_review: dict | None = None  # The interrupt payload while waiting.
    outcome: Outcome | None = None


@dataclass
class RunResult:
    run_id: str
    outcome: Outcome
    attempts: int
    final_answer: str | None


@workflow.defn
class ResearchWorkflow:
    def __init__(self) -> None:
        info = workflow.info()
        self._status = RunStatus(run_id=info.workflow_id, execution_id=info.run_id)

    @workflow.run
    async def run(self, input: RunInput) -> RunResult:
        # Temporal history is the durable record. Replay rebuilds these checkpoints.
        app = graph("research").compile(checkpointer=InMemorySaver())
        config = {
            "configurable": {"thread_id": self._status.run_id},
            "recursion_limit": RECURSION_LIMIT,
        }
        graph_input = {
            "run_id": self._status.run_id,
            "execution_id": self._status.execution_id,
            "question": input.question,
            "failures_before_pass": input.failures_before_pass,
        }

        async for chunk in app.astream(graph_input, config, stream_mode="updates"):
            self._record(chunk)

        if self._status.waiting_for_approval:
            # T4.1 replaces this with a wait for the decide update.
            await workflow.wait_condition(lambda: False)

        final = (await app.aget_state(config)).values
        return RunResult(
            run_id=self._status.run_id,
            outcome=final["outcome"],
            attempts=final["attempts"],
            final_answer=final.get("final_answer"),
        )

    @workflow.query
    def status(self) -> RunStatus:
        return self._status

    def _record(self, chunk: dict) -> None:
        """Apply one astream chunk, {node: update} or {"__interrupt__": (interrupt,)}."""
        for node, update in chunk.items():
            if node == "__interrupt__":
                self._status.step = "awaiting_approval"
                self._status.waiting_for_approval = True
                self._status.pending_review = update[0].value
                continue
            self._status.step = node
            for field in ("attempts", "verdict", "outcome"):
                if field in update:
                    setattr(self._status, field, update[field])
