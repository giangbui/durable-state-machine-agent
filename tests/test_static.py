"""Static checks that agent control flow stays bounded (FR-6, AC-7)."""

import ast
from pathlib import Path

import pytest

import durable_state_machine_agent
from durable_state_machine_agent.state import MAX_RESEARCH_ATTEMPTS

PACKAGE = Path(durable_state_machine_agent.__file__).parent


def parse(name: str) -> ast.Module:
    return ast.parse((PACKAGE / name).read_text())


@pytest.mark.parametrize("name", ["graph.py", "workflow.py"])
def test_no_while_true_loop(name):
    if name == "workflow.py" and not (PACKAGE / name).exists():
        pytest.skip("workflow.py does not exist yet")

    # Any truthy constant counts, so `while 1` fails too.
    lines = [
        node.lineno
        for node in ast.walk(parse(name))
        if isinstance(node, ast.While) and isinstance(node.test, ast.Constant) and node.test.value
    ]
    assert lines == [], f"{name} has a `while True` loop at lines {lines}"


def test_research_loop_limit_is_the_named_constant():
    # An import alone creates no ast.Name node, so this needs a real use.
    names = {node.id for node in ast.walk(parse("graph.py")) if isinstance(node, ast.Name)}

    assert MAX_RESEARCH_ATTEMPTS == 3
    assert "MAX_RESEARCH_ATTEMPTS" in names
