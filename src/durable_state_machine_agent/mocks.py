"""Pure, deterministic stand-ins for the LLM calls. No I/O."""

import hashlib
import json

from .state import PASS_THRESHOLD, Verdict

FAILING_SCORE = 0.4
PASSING_SCORE = 0.9


def _tag(*inputs: object) -> str:
    return hashlib.sha256(json.dumps(inputs).encode()).hexdigest()[:8]


def make_plan(question: str) -> list[str]:
    tag = _tag(question)
    return [
        f"[{tag}] Define the key terms in: {question}",
        f"[{tag}] Collect evidence that answers: {question}",
        f"[{tag}] Summarize the evidence into an answer.",
    ]


def do_research(question: str, plan: list[str], attempt: int) -> str:
    tag = _tag(question, plan, attempt)
    return f"[{tag}] Findings for {question!r}, attempt {attempt}, covering {len(plan)} plan steps."


def score_findings(attempt: int, failures_before_pass: int | None) -> tuple[float, Verdict]:
    """Attempt n fails when failures_before_pass is None or n <= failures_before_pass."""
    fails = failures_before_pass is None or attempt <= failures_before_pass
    score = FAILING_SCORE if fails else PASSING_SCORE
    verdict: Verdict = "pass" if score >= PASS_THRESHOLD else "fail"
    return score, verdict


def write_answer(question: str, findings: str) -> str:
    tag = _tag(question, findings)
    return f"[{tag}] Answer to {question!r}, based on: {findings}"
