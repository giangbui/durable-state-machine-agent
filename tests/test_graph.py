from datetime import timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END
from langgraph.types import Command

from durable_state_machine_agent import mocks
from durable_state_machine_agent.graph import (
    build_graph,
    route_after_decision,
    route_after_evaluate,
)
from durable_state_machine_agent.ledger import Ledger
from durable_state_machine_agent.state import RECURSION_LIMIT

QUESTION = "Why is the sky blue?"
ACTIVITY_OPTIONS = {"start_to_close_timeout": timedelta(seconds=10)}
CONFIG = {"configurable": {"thread_id": "run-1"}, "recursion_limit": RECURSION_LIMIT}


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path)


def compile_app(ledger, saver):
    return build_graph(ledger, ACTIVITY_OPTIONS).compile(checkpointer=saver)


def start(app, failures_before_pass):
    return app.invoke(
        {
            "run_id": "run-1",
            "execution_id": "exec-1",
            "question": QUESTION,
            "failures_before_pass": failures_before_pass,
        },
        CONFIG,
    )


def calls_per_attempt(ledger, node):
    """Calls for attempts 0 to 4, one past each end of the valid range 1 to 3."""
    return [ledger.calls(f"exec-1/{node}/{attempt}") for attempt in range(5)]


@pytest.mark.parametrize(
    ("verdict", "attempts", "expected"),
    [
        ("pass", 1, "request_approval"),
        ("pass", 2, "request_approval"),
        ("pass", 3, "request_approval"),
        ("fail", 1, "research"),
        ("fail", 2, "research"),
        ("fail", 3, "stop_at_limit"),
        ("fail", 4, "stop_at_limit"),
    ],
)
def test_route_after_evaluate(verdict, attempts, expected):
    assert route_after_evaluate({"verdict": verdict, "attempts": attempts}) == expected


@pytest.mark.parametrize(("decision", "expected"), [("approve", "answer"), ("reject", END)])
def test_route_after_decision(decision, expected):
    assert route_after_decision({"decision": decision}) == expected


@pytest.mark.parametrize(
    ("failures", "attempts", "expected_calls"),
    [
        (0, 1, [0, 1, 0, 0, 0]),
        (1, 2, [0, 1, 1, 0, 0]),
        (2, 3, [0, 1, 1, 1, 0]),
    ],
)
def test_approved_run_completes(ledger, failures, attempts, expected_calls):
    app = compile_app(ledger, InMemorySaver())

    start(app, failures)

    assert ledger.calls("exec-1/answer/0") == 0

    result = app.invoke(Command(resume="approve"), CONFIG)

    plan = mocks.make_plan(QUESTION)
    findings = mocks.do_research(QUESTION, plan, attempts)
    assert result == {
        "run_id": "run-1",
        "execution_id": "exec-1",
        "question": QUESTION,
        "failures_before_pass": failures,
        "plan": plan,
        "attempts": attempts,
        "findings": findings,
        "score": 0.9,
        "verdict": "pass",
        "decision": "approve",
        "final_answer": mocks.write_answer(QUESTION, findings),
        "outcome": "completed",
    }
    assert calls_per_attempt(ledger, "research") == expected_calls
    assert calls_per_attempt(ledger, "evaluate") == expected_calls
    assert ledger.calls("exec-1/plan/0") == 1
    assert ledger.calls("exec-1/answer/0") == 1


def test_always_failing_run_stops_at_limit(ledger):
    app = compile_app(ledger, InMemorySaver())

    result = start(app, None)

    assert result["outcome"] == "retry_limit_reached"
    assert result["attempts"] == 3
    assert result["verdict"] == "fail"
    assert "__interrupt__" not in result
    assert "final_answer" not in result
    assert app.get_state(CONFIG).next == ()
    assert calls_per_attempt(ledger, "research") == [0, 1, 1, 1, 0]
    assert calls_per_attempt(ledger, "evaluate") == [0, 1, 1, 1, 0]
    assert ledger.calls("exec-1/answer/0") == 0


def test_rejected_run_has_no_answer(ledger):
    app = compile_app(ledger, InMemorySaver())
    start(app, 0)

    result = app.invoke(Command(resume="reject"), CONFIG)

    assert result["decision"] == "reject"
    assert result["outcome"] == "rejected"
    assert "final_answer" not in result
    assert app.get_state(CONFIG).next == ()
    assert ledger.calls("exec-1/answer/0") == 0


def test_unknown_decision_counts_as_rejection(ledger):
    app = compile_app(ledger, InMemorySaver())
    start(app, 0)

    result = app.invoke(Command(resume="maybe"), CONFIG)

    assert result["outcome"] == "rejected"
    assert "final_answer" not in result
    assert app.get_state(CONFIG).next == ()
    assert ledger.calls("exec-1/answer/0") == 0


def test_interrupt_payload_holds_the_review_data(ledger):
    app = compile_app(ledger, InMemorySaver())

    result = start(app, 1)

    assert [interrupt.value for interrupt in result["__interrupt__"]] == [
        {
            "findings": mocks.do_research(QUESTION, mocks.make_plan(QUESTION), 2),
            "score": 0.9,
            "attempts": 2,
        }
    ]
    assert "decision" not in result
    assert "outcome" not in result


def test_node_metadata(ledger):
    nodes = build_graph(ledger, ACTIVITY_OPTIONS).nodes

    activity = {"execute_in": "activity", "start_to_close_timeout": timedelta(seconds=10)}
    workflow = {"execute_in": "workflow"}
    assert {name: node.metadata for name, node in nodes.items()} == {
        "plan": activity,
        "research": activity,
        "evaluate": activity,
        "request_approval": workflow,
        "answer": activity,
        "stop_at_limit": workflow,
    }


def test_resume_from_checkpoint_does_not_repeat_completed_operations(ledger):
    """Checks calls, because the ledger keeps executions at 1 even if a node runs again."""
    saver = InMemorySaver()
    start(compile_app(ledger, saver), 1)
    completed = ["plan/0", "research/1", "evaluate/1", "research/2", "evaluate/2"]
    assert [ledger.calls(f"exec-1/{op}") for op in completed] == [1, 1, 1, 1, 1]

    result = compile_app(ledger, saver).invoke(Command(resume="approve"), CONFIG)

    assert result["outcome"] == "completed"
    assert [ledger.calls(f"exec-1/{op}") for op in completed] == [1, 1, 1, 1, 1]
    assert [ledger.executions(f"exec-1/{op}") for op in completed] == [1, 1, 1, 1, 1]
    assert ledger.calls("exec-1/answer/0") == 1
