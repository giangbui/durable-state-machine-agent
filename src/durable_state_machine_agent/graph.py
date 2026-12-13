"""The research graph: nodes, routing functions, and build_graph(). Worker side only."""

from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from . import mocks
from .ledger import Ledger
from .state import MAX_RESEARCH_ATTEMPTS, ResearchState


def route_after_evaluate(
    state: ResearchState,
) -> Literal["research", "request_approval", "stop_at_limit"]:
    if state["verdict"] == "pass":
        return "request_approval"
    if state["attempts"] < MAX_RESEARCH_ATTEMPTS:
        return "research"
    return "stop_at_limit"


def route_after_decision(state: ResearchState) -> Literal["answer", "__end__"]:
    return "answer" if state["decision"] == "approve" else END


def request_approval(state: ResearchState) -> ResearchState:
    decision = interrupt(
        {
            "findings": state["findings"],
            "score": state["score"],
            "attempts": state["attempts"],
        }
    )
    if decision != "approve":
        return {"decision": decision, "outcome": "rejected"}
    return {"decision": decision}


def stop_at_limit(state: ResearchState) -> ResearchState:
    return {"outcome": "retry_limit_reached"}


def build_graph(ledger: Ledger, activity_options: dict) -> StateGraph:
    """Return the uncompiled graph. activity_options apply to every activity node."""

    def plan(state: ResearchState) -> ResearchState:
        def work() -> dict:
            return {"plan": mocks.make_plan(state["question"]), "attempts": 0}

        return ledger.perform(f"{state['execution_id']}/plan/0", work)

    def research(state: ResearchState) -> ResearchState:
        attempt = state["attempts"] + 1

        def work() -> dict:
            findings = mocks.do_research(state["question"], state["plan"], attempt)
            return {"findings": findings, "attempts": attempt}

        return ledger.perform(f"{state['execution_id']}/research/{attempt}", work)

    def evaluate(state: ResearchState) -> ResearchState:
        attempt = state["attempts"]

        def work() -> dict:
            score, verdict = mocks.score_findings(attempt, state["failures_before_pass"])
            return {"score": score, "verdict": verdict}

        return ledger.perform(f"{state['execution_id']}/evaluate/{attempt}", work)

    def answer(state: ResearchState) -> ResearchState:
        def work() -> dict:
            final_answer = mocks.write_answer(state["question"], state["findings"])
            return {"final_answer": final_answer, "outcome": "completed"}

        return ledger.perform(f"{state['execution_id']}/answer/0", work)

    activity = {"execute_in": "activity", **activity_options}
    workflow = {"execute_in": "workflow"}

    builder = StateGraph(ResearchState)
    builder.add_node("plan", plan, metadata=activity)
    builder.add_node("research", research, metadata=activity)
    builder.add_node("evaluate", evaluate, metadata=activity)
    builder.add_node("request_approval", request_approval, metadata=workflow)
    builder.add_node("answer", answer, metadata=activity)
    builder.add_node("stop_at_limit", stop_at_limit, metadata=workflow)

    builder.add_edge(START, "plan")
    builder.add_edge("plan", "research")
    builder.add_edge("research", "evaluate")
    builder.add_conditional_edges("evaluate", route_after_evaluate)
    builder.add_conditional_edges("request_approval", route_after_decision)
    builder.add_edge("answer", END)
    builder.add_edge("stop_at_limit", END)
    return builder
