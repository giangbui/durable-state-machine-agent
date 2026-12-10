"""Graph state and the constants that bound the research loop."""

from typing import Literal, TypedDict

MAX_RESEARCH_ATTEMPTS = 3  # FR-6. The only loop limit in the agent.
PASS_THRESHOLD = 0.7  # A score at or above this value passes.
RECURSION_LIMIT = 12  # Backstop. A correct run uses at most 8 steps per graph call.

Outcome = Literal["completed", "rejected", "retry_limit_reached"]
Verdict = Literal["pass", "fail"]
Decision = Literal["approve", "reject"]


class ResearchState(TypedDict, total=False):
    run_id: str  # Workflow ID, shown to the user. Set once at start.
    execution_id: str  # Temporal run ID. Scopes operation IDs. Set once at start.
    question: str  # Set once from workflow input.
    failures_before_pass: int | None  # Mock scenario: 0, 1, or 2. None means every evaluation fails.
    plan: list[str]  # Written by plan.
    attempts: int  # Research attempts finished. Written by research only.
    findings: str  # Latest research result. Written by research.
    score: float  # Latest score. Written by evaluate.
    verdict: Verdict  # Latest verdict. Written by evaluate.
    decision: Decision  # Written by request_approval.
    final_answer: str  # Written by answer.
    outcome: Outcome  # Written by answer, request_approval, or stop_at_limit.
