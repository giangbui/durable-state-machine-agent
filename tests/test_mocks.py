import ast
import sys
from pathlib import Path

import pytest

from durable_state_machine_agent import mocks

QUESTION = "Why is the sky blue?"
OTHER_QUESTION = "How do tides work?"


def test_each_mock_returns_equal_output_for_equal_input():
    plan = mocks.make_plan(QUESTION)
    findings = mocks.do_research(QUESTION, plan, 1)

    assert mocks.make_plan(QUESTION) == plan
    assert mocks.do_research(QUESTION, plan, 1) == findings
    assert mocks.score_findings(1, 1) == mocks.score_findings(1, 1)
    assert mocks.write_answer(QUESTION, findings) == mocks.write_answer(QUESTION, findings)


def test_plan_is_a_non_empty_list_of_strings():
    plan = mocks.make_plan(QUESTION)

    assert plan
    assert all(isinstance(step, str) and step for step in plan)


def test_different_questions_give_different_plans():
    assert mocks.make_plan(QUESTION) != mocks.make_plan(OTHER_QUESTION)


def test_research_and_answer_depend_on_their_inputs():
    plan = mocks.make_plan(QUESTION)
    findings = mocks.do_research(QUESTION, plan, 1)

    assert mocks.do_research(OTHER_QUESTION, plan, 1) != findings
    assert mocks.do_research(QUESTION, plan, 2) != findings
    assert mocks.write_answer(OTHER_QUESTION, findings) != mocks.write_answer(QUESTION, findings)


FAIL = (0.4, "fail")
PASS = (0.9, "pass")


@pytest.mark.parametrize(
    ("failures_before_pass", "expected_by_attempt"),
    [
        (0, [PASS, PASS, PASS]),
        (1, [FAIL, PASS, PASS]),
        (2, [FAIL, FAIL, PASS]),
        (None, [FAIL, FAIL, FAIL]),
    ],
)
def test_score_table(failures_before_pass, expected_by_attempt):
    actual = [mocks.score_findings(attempt, failures_before_pass) for attempt in (1, 2, 3)]

    assert actual == expected_by_attempt


def test_mocks_imports_only_stdlib_and_state():
    tree = ast.parse(Path(mocks.__file__).read_text())
    allowed_package_modules = {"durable_state_machine_agent.state"}
    disallowed = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 1 and node.module == "state":
                continue
            if node.level:
                disallowed.append("." * node.level + (node.module or ""))
                continue
            names = [node.module]
        else:
            continue
        for name in names:
            if name in allowed_package_modules:
                continue
            if name.split(".")[0] not in sys.stdlib_module_names:
                disallowed.append(name)

    assert disallowed == []
