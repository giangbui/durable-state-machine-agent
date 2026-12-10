# Design: Durable State Machine Agent

This document defines the agent's state, graph, interfaces, policies, and tests. [ARCHITECTURE.md](ARCHITECTURE.md) explains the system and the reasons for these choices. Requirement IDs (FR, NFR, AC) refer to [PRD.md](PRD.md).

## Agent state schema

The graph state is a `TypedDict` that holds JSON values only. Values cross the activity boundary without a custom payload converter.

```python
MAX_RESEARCH_ATTEMPTS = 3      # FR-6. The only loop limit in the agent.
PASS_THRESHOLD = 0.7           # A score at or above this value passes.
RECURSION_LIMIT = 12           # Backstop. A correct run uses at most 8 steps per graph call.

Outcome = Literal["completed", "rejected", "retry_limit_reached"]
Verdict = Literal["pass", "fail"]
Decision = Literal["approve", "reject"]

class ResearchState(TypedDict, total=False):
    run_id: str                       # Workflow ID, shown to the user. Set once at start.
    execution_id: str                 # Temporal run ID. Scopes operation IDs. Set once at start.
    question: str                     # Set once from workflow input.
    failures_before_pass: int | None  # Mock scenario: 0, 1, or 2. None means every evaluation fails.
    plan: list[str]                   # Written by plan.
    attempts: int                     # Research attempts finished. Written by research only.
    findings: str                     # Latest research result. Written by research.
    score: float                      # Latest score. Written by evaluate.
    verdict: Verdict                  # Latest verdict. Written by evaluate.
    decision: Decision                # Written by request_approval.
    final_answer: str                 # Written by answer.
    outcome: Outcome                  # Written by answer, request_approval, or stop_at_limit.
```

These invariants hold at every step:

- `attempts` stays between 0 and `MAX_RESEARCH_ATTEMPTS`.
- `request_approval` runs only when `verdict == "pass"`.
- `final_answer` exists only when `outcome == "completed"`.
- `outcome` is set exactly when the graph reaches `END`.

## State machine

```mermaid
stateDiagram-v2
    [*] --> plan
    plan --> research
    research --> evaluate
    evaluate --> request_approval: verdict = pass
    evaluate --> research: verdict = fail and attempts < 3
    evaluate --> stop_at_limit: verdict = fail and attempts = 3
    request_approval --> answer: decision = approve
    request_approval --> rejected: decision = reject
    answer --> completed
    stop_at_limit --> retry_limit_reached
    completed --> [*]
    rejected --> [*]
    retry_limit_reached --> [*]

    note right of request_approval
        interrupt(): the run waits durably
        until the decide update arrives
    end note
```

The three terminal states are values of `outcome`. Temporal adds a fourth closed status, `Failed`, when an activity uses up its retries. That status is an infrastructure failure, not an agent outcome.

## Node responsibilities

| Node | `execute_in` | Operation ID | Reads | Writes |
| --- | --- | --- | --- | --- |
| `plan` | activity | `{execution_id}/plan/0` | `question` | `plan`, `attempts = 0` |
| `research` | activity | `{execution_id}/research/{attempts + 1}` | `question`, `plan`, `attempts` | `findings`, `attempts + 1` |
| `evaluate` | activity | `{execution_id}/evaluate/{attempts}` | `findings`, `attempts`, `failures_before_pass` | `score`, `verdict` |
| `request_approval` | workflow | none | `findings`, `score`, `attempts` | `decision`. On reject it also writes `outcome = "rejected"`. |
| `answer` | activity | `{execution_id}/answer/0` | `question`, `findings` | `final_answer`, `outcome = "completed"` |
| `stop_at_limit` | workflow | none | nothing | `outcome = "retry_limit_reached"` |

Every activity node follows the same shape: build the operation ID from state, call `ledger.perform(op_id, work)`, and return the stored result as a state update. The `work` callable calls one pure function in `mocks.py`.

Activity nodes are `def` functions. The plugin runs them in a thread pool, so blocking file I/O in the ledger does not block the worker's event loop.

`request_approval` calls `interrupt()` once. The interrupt payload contains `findings`, `score`, and `attempts`, which the status query shows to the reviewer.

The mock evaluator is deterministic. Attempt `n` fails when `failures_before_pass` is `None` or `n <= failures_before_pass`. A failing attempt gets score 0.4, and a passing attempt gets 0.9. The mock text is built from templates and a hash of the question, so the same input gives the same output (FR-14, AC-15).

## Conditional transition rules

Two routing functions hold all of the branching. Both are pure functions of state and run in the workflow.

`route_after_evaluate(state)`:

| `verdict` | `attempts` | Next node |
| --- | --- | --- |
| `pass` | any | `request_approval` |
| `fail` | `< MAX_RESEARCH_ATTEMPTS` | `research` |
| `fail` | `== MAX_RESEARCH_ATTEMPTS` | `stop_at_limit` |

`route_after_decision(state)`:

| `decision` | Next node |
| --- | --- |
| `approve` | `answer` |
| `reject` | `END` |

The research loop is bounded by its edge condition, not by a counter in workflow code. `research` is the only writer of `attempts`, and it increments `attempts` by exactly one. So `research` runs at most `MAX_RESEARCH_ATTEMPTS` times. `RECURSION_LIMIT` is a second guard against a routing bug.

## Module boundaries and interfaces

```text
src/durable_state_machine_agent/
  state.py      ResearchState, Outcome, Verdict, Decision, constants. Imports nothing from the package.
  mocks.py      Pure, deterministic functions. No I/O.
  ledger.py     The file-backed mock ledger. The only module that writes files.
  graph.py      Node functions, routing functions, and build_graph(). Worker side only.
  workflow.py   ResearchWorkflow plus the RunInput, RunStatus, and RunResult types.
  settings.py   Settings.from_env(). Read by the CLI and the worker, never by workflow code.
  worker.py     build_worker() and run_worker().
  cli.py        The dsma entry point (argparse).
```

The dependencies form one direction: `cli -> workflow -> state`, and `worker -> graph -> (state, mocks, ledger)`. `workflow.py` does not import `graph.py`, `mocks.py`, or `ledger.py`. It gets the graph by name, so the Temporal sandbox never loads worker-side code.

### `mocks.py`

```python
def make_plan(question: str) -> list[str]: ...
def do_research(question: str, plan: list[str], attempt: int) -> str: ...
def score_findings(attempt: int, failures_before_pass: int | None) -> tuple[float, Verdict]: ...
def write_answer(question: str, findings: str) -> str: ...
```

### `ledger.py`

```python
class Ledger:
    def __init__(self, root: Path, crash_at: str | None = None) -> None: ...
    def perform(self, op_id: str, work: Callable[[], dict]) -> dict: ...
    def calls(self, op_id: str) -> int: ...       # Times an activity asked for op_id.
    def executions(self, op_id: str) -> int: ...  # Times work() started for op_id.
```

`perform` follows these steps:

1. Append a call record.
2. If a result is already stored for `op_id`, return it.
3. Otherwise append an execution record, run `work()`, and store the result with an atomic create-if-absent: write a temporary file, then hard-link it to the final name.
4. If another attempt stored a result first, return that result.

Overlapping attempts therefore converge on one stored result, and the execution count shows each time the work ran. The count is written before the work, so a kill at any point cannot hide an execution.

The ledger keeps two counts per operation ID. `calls` proves that Temporal did not run a completed activity again (AC-12). `executions` proves that a retried activity did not repeat its side effect (AC-13). If deduplication breaks, `executions` rises to 2 and the test fails.

`crash_at` is a test hook, set from `DSMA_CRASH_AT=<op_id>:<phase>`. The phase is `before_work` or `after_work`. When `perform` reaches that point, it writes `<root>/crash-point.reached` and blocks, so the test can kill the worker there.

### `graph.py`

```python
def build_graph(ledger: Ledger, activity_options: dict) -> StateGraph: ...
def route_after_evaluate(state: ResearchState) -> Literal["research", "request_approval", "stop_at_limit"]: ...
def route_after_decision(state: ResearchState) -> Literal["answer", "__end__"]: ...
```

Node functions are closures over `ledger`. The plugin supports closures as nodes because it names each activity `<graph>.<node>`. The worker registers the graph as `"research"`.

### `workflow.py`

```python
@dataclass
class RunInput:
    question: str
    failures_before_pass: int | None = 0

@dataclass
class RunStatus:
    run_id: str
    execution_id: str
    step: str                  # Last finished node, "starting", or "awaiting_approval".
    attempts: int
    verdict: Verdict | None
    waiting_for_approval: bool
    pending_review: dict | None  # The interrupt payload while waiting.
    outcome: Outcome | None

@dataclass
class RunResult:
    run_id: str
    outcome: Outcome
    attempts: int
    final_answer: str | None

@workflow.defn
class ResearchWorkflow:
    @workflow.run
    async def run(self, input: RunInput) -> RunResult: ...
    @workflow.query
    def status(self) -> RunStatus: ...
    @workflow.update
    async def decide(self, decision: Decision) -> None: ...
```

`run` compiles `graph("research")` with an `InMemorySaver` and uses `thread_id = workflow_id`. It calls the graph at most twice, in a `for` loop over two rounds. The first round starts the graph. The second round resumes it with `Command(resume=decision)`.

Each round reads `astream(stream_mode="updates")` and updates the `RunStatus` snapshot after every node. An `__interrupt__` chunk sets `waiting_for_approval`. The workflow then calls `workflow.wait_condition()` with no timeout. A prototype confirmed the chunk shapes and the resume behavior. After the last round, `run` builds `RunResult` from `await app.aget_state(config)`. The last stream chunk holds only the last node's update, so it is not a complete source.

`decide` has no validator. The handler follows these steps:

1. Run `await workflow.wait_condition(lambda: True)`. The SDK checks conditions only after every ready coroutine has run, so the main coroutine first processes any activity result in the same activation.
2. If the run is not waiting for approval, or a decision already exists, raise `ApplicationError("run is not waiting for approval (step: <step>)")`. The client receives `WorkflowUpdateFailedError`. The run state does not change.
3. Otherwise store the decision. The main coroutine wakes from `wait_condition` and resumes the graph.

A validator would read state from before the last activity result, and its rejections leave no record in history. Adversarial review proved that design refuses valid decisions. See [ARCHITECTURE.md](ARCHITECTURE.md#findings-from-adversarial-review).

### `worker.py` and `settings.py`

| Variable | Default | Used by |
| --- | --- | --- |
| `TEMPORAL_ADDRESS` | `localhost:7233` | CLI and worker |
| `DSMA_TASK_QUEUE` | `durable-research` | CLI and worker |
| `DSMA_DATA_DIR` | `.data` | Worker (ledger root is `$DSMA_DATA_DIR/ledger`) |
| `DSMA_ACTIVITY_TIMEOUT_SECONDS` | `10` | Worker. Tests lower it to make retries faster. |
| `DSMA_CRASH_AT` | unset | Worker. Tests only. |

`build_worker()` creates one `LangGraphPlugin(graphs={"research": build_graph(...)})`. It also sets `workflow_failure_exception_types=[GraphRecursionError]`.

## CLI command contracts

The entry point is `dsma`, a `[project.scripts]` console script. Output is plain `key: value` lines, so scripts and tests can parse it.

| Command | Effect | Output | Exit code |
| --- | --- | --- | --- |
| `dsma worker` | Runs a worker until it is stopped. | Log lines | 0 on Ctrl+C |
| `dsma start QUESTION [--failures {0,1,2,always}] [--run-id ID]` | Starts `ResearchWorkflow`. The default run ID is `research-<8 hex>`. A run ID that already exists is refused. | `run_id: ...` | 0, or 1 if the ID exists |
| `dsma status RUN_ID` | Describes the run and queries `status`. Queries work on open and closed runs, and they need a running worker. | `run_id`, `temporal_status` (Running, Completed, or Failed), `step`, `attempts`, `verdict`, `waiting_for_approval`, `outcome`. While the run waits, also `findings` and `score`. | 0, or 1 if the run is unknown or no worker answers |
| `dsma approve RUN_ID` | Describes the run. If the run is closed, the command refuses the decision without sending it. Otherwise it sends `decide("approve")` and waits for the result. It also maps `RPCError` to a refusal, because the run can close between the two calls. | `decision: approve` | 0, or 1 if the decision is refused. The message is `run is not waiting for approval` plus the step, or `run is closed (<status>)`. |
| `dsma reject RUN_ID` | Sends `decide("reject")`. | `decision: reject` | Same as approve |
| `dsma result RUN_ID [--wait]` | Prints the final result. Without `--wait`, the command returns at once if the run is still open. | `outcome`, `attempts`, `final_answer` | 0, 1 if the run failed or is unknown, 3 if the run is not finished |

A refused decision leaves the run as it was, so you can send it again. A resend is the recovery for the rare cold-cache refusal described in [ARCHITECTURE.md](ARCHITECTURE.md#failure-recovery-model).

A decision does not need a worker that is running. The server keeps the update request until a worker processes it. The `approve` command waits until a worker accepts or refuses the decision.

## Human approval sequence

```mermaid
sequenceDiagram
    actor Reviewer
    participant CLI as dsma CLI
    participant T as Temporal server
    participant W as Worker (ResearchWorkflow)
    participant G as LangGraph

    W->>G: astream(input)
    G-->>W: updates: plan, research, evaluate (verdict = pass)
    G-->>W: __interrupt__ (findings, score)
    W->>W: waiting_for_approval = true
    W->>T: workflow task complete, waiting
    Note over T,W: The run waits durably. Days may pass. Workers may stop and start.
    Reviewer->>CLI: dsma status RUN_ID
    CLI->>T: query status
    T->>W: query (a new worker replays first, if needed)
    W-->>CLI: awaiting_approval, findings, score
    Reviewer->>CLI: dsma approve RUN_ID
    CLI->>T: update decide("approve")
    T->>W: run decide handler
    W->>W: wait_condition(lambda: True), then check waiting_for_approval
    W-->>CLI: accepted
    W->>G: astream(Command(resume="approve"))
    G->>G: request_approval returns decision
    G-->>W: updates: request_approval, answer (outcome = completed)
    W->>T: complete with RunResult
    Reviewer->>CLI: dsma result RUN_ID
    CLI-->>Reviewer: outcome: completed, final_answer
```

## Crash recovery sequence

This example crashes the worker after `research` attempt 1 has stored its result in the ledger, but before Temporal records the activity as complete.

```mermaid
sequenceDiagram
    participant T as Temporal server
    participant W1 as Worker 1
    participant L as Mock ledger
    participant W2 as Worker 2

    W1->>T: plan completed (recorded in history)
    T->>W1: run activity research, op research/1
    W1->>L: perform(run/research/1): calls = 1
    L->>L: executions = 1, work runs, result stored
    Note over W1: kill -9 before the result returns
    Note over T: no completion before start_to_close_timeout
    T->>T: activity attempt 1 timed out, schedule retry
    W2->>T: poll (the developer starts a new worker)
    T->>W2: workflow task: replay history
    W2->>W2: replay plan from history (plan is not called again)
    T->>W2: run activity research, attempt 2, same op ID
    W2->>L: perform(run/research/1): calls = 2
    L-->>W2: stored result (executions stays 1)
    W2->>T: research completed
    W2->>W2: continue with evaluate
```

## Retry and timeout policies

| Item | Policy | Reason |
| --- | --- | --- |
| Activity `start_to_close_timeout` | 10 s (`DSMA_ACTIVITY_TIMEOUT_SECONDS`) | Mocks finish in milliseconds. The timeout is how Temporal detects a dead worker during an activity. |
| Activity `retry_policy` | Initial interval 1 s, backoff 2.0, maximum interval 10 s, at most 5 attempts | Bounded (NFR-6). The worst case per node is about 65 s (5 timeouts of 10 s plus 15 s of backoff) before the run fails. |
| Activity `heartbeat_timeout` | Not set | `def` nodes cannot heartbeat, and the mocks are short. |
| Activity `schedule_to_close_timeout` | Not set | Maximum attempts already bound the total time. |
| LangGraph node `retry_policy` and `TimeoutPolicy` | Not used | The plugin refuses both. Temporal owns retries. |
| Workflow execution and run timeouts | Not set | The approval wait has no deadline (PRD out of scope). |
| Workflow task timeout | Temporal default (10 s) | Bounds recovery after a worker dies between activities. |
| Approval wait | `wait_condition` with no timeout | It uses no worker time while waiting (FR-8). |
| `recursion_limit` | `RECURSION_LIMIT = 12` | Backstop. `GraphRecursionError` fails the run, and the workflow task does not retry forever. |
| Workflow ID reuse | `REJECT_DUPLICATE` | One run ID names one run. `start` cannot create a second run by accident. |

Idempotency comes from operation IDs. Each ID is a function of committed state only: execution ID, node name, and attempt number. The ID is the same on every retry and every replay.

## Testing strategy

Tests run in five layers. Each layer uses the cheapest environment that can prove its criteria.

| Layer | Environment | Purpose |
| --- | --- | --- |
| Unit | Plain pytest, no Temporal | Mocks, routing tables, ledger deduplication and counts, static checks |
| Workflow | `WorkflowEnvironment.start_local()` (dev server), in-process worker, default cache | Branches, limits, decisions, worker restart during the pause |
| Long pause | `WorkflowEnvironment.start_time_skipping()`, in-process worker, default cache, no worker restart | The 72-hour pause only |
| Crash | `WorkflowEnvironment.start_local()`, worker in a subprocess, `DSMA_CRASH_AT`, `SIGKILL`, `DSMA_ACTIVITY_TIMEOUT_SECONDS=3` | Real process death at each crash point. A prototype recovered in about 14 s per crash. |
| Replay | `temporalio.worker.Replayer` with the same `LangGraphPlugin` | Determinism of recorded histories |

Two setups are avoided on purpose. A worker with `max_cached_workflows=0` that also answers status queries made valid decisions fail in some runs. The time-skipping server lost updates after a worker restart. Replay is covered instead by the Replayer and by the crash tests, where every new worker starts cold.

Each test uses its own run ID and its own temporary `DSMA_DATA_DIR`, so ledger counts never mix between tests. Tests find operation IDs through `RunStatus.execution_id`.

### Requirement traceability

| AC | Test | Layer | What it asserts |
| --- | --- | --- | --- |
| AC-1 | `test_cli.py::test_start_prints_run_id_and_status` | Crash env (dev server) | `dsma start` prints `run_id`. `dsma status` returns `step` within 5 s. |
| AC-2 | `test_workflow.py::test_zero_failures_approved` | Workflow | Outcome `completed`. `executions` is 1 for plan, research/1, evaluate/1, and answer. |
| AC-3 | `test_workflow.py::test_one_failure_approved` | Workflow | Research and evaluate have 2 operation IDs, each with `executions` 1. Outcome `completed`. |
| AC-4 | `test_workflow.py::test_two_failures_approved` | Workflow | 3 research and 3 evaluate operation IDs. Outcome `completed`. |
| AC-5 | `test_workflow.py::test_always_fail_stops_at_limit` | Workflow | Exactly 3 research operation IDs. Outcome `retry_limit_reached`. The status never showed `waiting_for_approval`. No answer operation ID. |
| AC-6 | `test_workflow.py::test_rejected` | Workflow | Outcome `rejected`. No answer operation ID. |
| AC-7 | `test_static.py` | Unit | The AST of `graph.py` and `workflow.py` has no `while True`. `MAX_RESEARCH_ATTEMPTS == 3` and `graph.py` uses this constant. |
| AC-8 | `test_workflow.py::test_pause_survives_72_hours` | Long pause | After `env.sleep(timedelta(hours=72))`, status is `awaiting_approval`. Approval then gives outcome `completed`. |
| AC-9 | `test_workflow.py::test_pause_survives_worker_restart` | Workflow | Stop the worker during the pause, start a new one, then approve. Outcome `completed`. Plan, research/1, and evaluate/1 have `calls` 1. |
| AC-10 | `test_workflow.py::test_decision_refused_when_not_waiting` | Workflow | (a) `decide` while research runs raises `WorkflowUpdateFailedError` with "not waiting", and the status is unchanged. A later approval at the pause is accepted. (b) `dsma approve` on a completed run, and on a `retry_limit_reached` run, exits 1 with `run is closed`. |
| AC-11 | `test_crash_recovery.py::test_crash_at_each_boundary` (parametrized) | Crash | For each operation ID in the two-failure scenario, crash at `before_work`. The final `RunResult` equals the one from an uninterrupted run in every field except `run_id`. |
| AC-12 | Same test as AC-11 | Crash | Every operation ID that completed before the crash has `calls` 1. Every operation ID has `executions` 1. |
| AC-13 | `test_crash_recovery.py::test_crash_after_work_reuses_operation_id` | Crash | Crash at `after_work`. That operation ID has `calls` 2 and `executions` 1. |
| AC-14 | README "Crash the worker" section | Manual | `kill -9` during research, start a worker, and the run completes. |
| AC-15 | `test_workflow.py::test_deterministic_output` and `test_mocks.py` | Unit and workflow | Two runs with the same input have equal plan, findings, score, and final answer. |
| AC-16 | `test_replay.py` | Replay | Histories from each scenario replay with no nondeterminism error. |
| AC-17 | CI job on a clean checkout | All | `pip install -e ".[dev]"` and `pytest` pass with no API keys. |

## PRD changes made for this design

The design led to three wording changes in [PRD.md](PRD.md). None of them changes the scope.

1. **NFR-1 dependencies.** The official integration is the separate package `temporalio-langgraph` (version 1.0.0, verified). It also brings `langchain-core` and `pydantic`. NFR-1 now allows `temporalio-langgraph` as the third runtime dependency.
2. **AC-17 network access.** `WorkflowEnvironment` downloads the Temporal test server and dev server binaries on the first test run. AC-17 now allows that one-time download.
3. **FR-13 "current step".** Status reports the last finished node, or `awaiting_approval`. The design cannot report a node while it runs without extra signaling from the activity side, which adds complexity for little benefit. FR-13 now defines the current step this way.
