# Architecture: Durable State Machine Agent

This document explains how the agent is built and why. It covers the main parts, where state lives, and how a run survives crashes and long pauses. [DESIGN.md](DESIGN.md) defines the state schema, interfaces, and tests. [PRD.md](PRD.md) is the source of truth for requirements.

## System overview

A research run is a LangGraph `StateGraph` that runs inside one Temporal workflow execution. Temporal records every completed step in the workflow's event history. When a worker dies, another worker replays that history and continues from the first step that did not complete. Steps that already completed do not run again.

Four processes take part:

| Process | Role |
| --- | --- |
| `dsma` CLI | Starts runs, reads status and results, and sends approve and reject decisions. It is a Temporal client and exits after each command. |
| Temporal dev server | Stores workflow history and timers, and dispatches tasks to workers. It is the only durable store for agent state. |
| `dsma worker` | Runs the workflow code (the graph and its routing) and the activities (the mock side effects). You can kill and restart it at any time. |
| Mock ledger (files under `.data/ledger/`) | Plays the external world. Mock activities record their calls and results here, so that tests can count side effects across worker processes. |

```mermaid
flowchart LR
    user([Developer]) -->|start, status, approve, reject, result| cli[dsma CLI]
    cli -->|gRPC: start, query, update, result| server[(Temporal dev server<br/>event history, timers)]
    server <-->|workflow and activity tasks| worker
    subgraph worker[dsma worker process]
        direction TB
        wf[ResearchWorkflow<br/>deterministic]
        graph[LangGraph StateGraph<br/>routing and workflow nodes]
        acts[Activity nodes<br/>plan, research, evaluate, answer]
        wf --> graph
        graph -->|LangGraphPlugin schedules| acts
    end
    acts -->|idempotent by operation ID| ledger[(Mock ledger<br/>.data/ledger/)]
    acts --> mocks[Deterministic mocks<br/>planner, researcher, evaluator, answerer]
```

## Component responsibilities

### LangGraph owns the agent's control flow

- **Nodes** hold the steps: plan, research, evaluate, request approval, answer, and stop at the limit.
- **Conditional edges** hold every branch: retry research, ask for approval, give up, approve, or reject.
- **The state schema** holds the agent's data. Nodes communicate only through state updates.
- **`interrupt()`** marks the point where the graph needs a human decision.

LangGraph does not own persistence, retries, timers, or recovery.

### Temporal owns durability and execution

- **The workflow** runs the graph, waits for the human decision, and answers status queries. Its code is deterministic.
- **Activities** run every side effect. Each activity node gets a timeout and a bounded retry policy.
- **Event history** is the durable record of every activity result and every message received.
- **Workers** are stateless. Any worker can continue any run by replaying its history.
- **Updates and queries** let the CLI send a decision and read status.

### The official plugin joins them

`temporalio-langgraph` (`LangGraphPlugin`) runs each graph node as a Temporal activity or as workflow code, according to the node's `execute_in` metadata. The workflow gets the graph by name with `temporalio.langgraph.graph("research")`. The project writes no orchestration code of its own.

### Mocks and the ledger stand in for external services

The mocks are pure functions that return the same output for the same input. The ledger is a directory of files that records calls and results by operation ID. It is the fake external system, not agent storage. The workflow never reads it.

## Technology decisions and trade-offs

| Decision | Choice | Reason | Cost |
| --- | --- | --- | --- |
| Durable execution | Temporal, through `LangGraphPlugin` | Automatic recovery, durable timers, and multi-day waits without custom code. The plugin is the officially supported integration. | Adds a server process and the plugin's rules (see [Plugin constraints](#plugin-constraints)). |
| Agent control flow | LangGraph `StateGraph` | Explicit nodes and edges, as the [constitution](../constitution.md) requires. A reader can see every transition in one file. | A second framework. See [Alternatives considered](#alternatives-considered). |
| LangGraph checkpointer | `InMemorySaver`, rebuilt for every workflow execution | `interrupt()` needs a checkpointer. Temporal already makes the run durable. The plugin documentation recommends this setup. | None. No second persistence layer. |
| Human decision transport | Temporal **Update**, checked in the handler, not in a validator | An update can refuse a decision and return an error to the CLI (AC-10). A signal cannot return an error. The handler checks the state only after the workflow has processed every pending event. See [Findings from adversarial review](#findings-from-adversarial-review). | A refused decision is recorded in history as a failed update. That record is harmless. |
| Approval node location | `execute_in="workflow"` | The node has no side effect. A workflow node avoids an activity round trip and the plugin's one-`interrupt()`-per-activity rule. | The node must stay deterministic. |
| State type | `TypedDict` with JSON values only | No custom payload converter. Values cross the activity boundary unchanged. | No runtime validation of fields. Inputs are validated once, at the CLI. |
| Status tracking | The workflow reads `astream(stream_mode="updates")` and keeps a status snapshot | One update per finished node, deterministic, and documented by the plugin. | Status shows the last finished node, not a node that is still running. |
| Local server | Temporal CLI `temporal server start-dev --db-filename .data/temporal.db` | One binary. The SQLite file keeps runs across server restarts, so a multi-day pause survives a reboot. | The developer installs the Temporal CLI. |
| Side-effect evidence | File ledger under `.data/ledger/` | Counts survive `kill -9`, so tests can prove that completed work did not run again. | A small amount of file I/O code in the mocks. |

### Plugin constraints

The plugin README documents these rules, and the design follows each one:

- Every node sets `execute_in`. Routing functions always run in the workflow, so they must be deterministic.
- Every activity node sets `start_to_close_timeout`. Without one, the workflow task fails and the run stays open.
- LangGraph `retry_policy`, `TimeoutPolicy(idle_timeout=...)`, and `CachePolicy(ttl=...)` are refused. Retries use Temporal's `RetryPolicy` only.
- An error that LangGraph raises in workflow code fails the workflow task, so the task retries forever. The worker lists `GraphRecursionError` in `workflow_failure_exception_types`, which fails the run instead.
- Interrupt IDs change after replay. The workflow keeps one interrupt pending and resumes it with a plain value, `Command(resume=decision)`.
- The graph lives in an importable module, not in `__main__`. The workflow module imports it only through `workflow.unsafe.imports_passed_through()`.

## Durability and persistence model

**Temporal event history is the only durable record of a run.** Everything else is either rebuilt from it or is the fake external world.

| State | Owner | Durable? | Rebuilt how |
| --- | --- | --- | --- |
| Run input (question, failure scenario) | Workflow start event | Yes | Read from history. |
| Activity node results (plan, research, evaluation, answer) | `ActivityTaskCompleted` events | Yes | Replay returns the recorded result. The activity does not run again. |
| Workflow node results (approval, stop at limit) | Not stored | No need | Replay runs the deterministic code again and gets the same result. |
| Human decision | Update accepted event | Yes | Replay delivers the same decision. |
| LangGraph checkpoints | `InMemorySaver` inside the workflow | No | Replay rebuilds them as the graph runs again. |
| Status snapshot for queries | Workflow instance fields | No | Replay rebuilds it from the same `astream` updates. |
| Mock call and execution records | Mock ledger | Yes | Not rebuilt. It plays the external world and only tests read it. |

### Commit points

A step is committed when Temporal records its result in history:

- An **activity node** is committed when the server records `ActivityTaskCompleted`. Work that an activity performs before that point can run again.
- A **workflow node** has no commit of its own. It is a deterministic function of committed inputs, so replay always reaches the same result.
- A **human decision** is committed when the server accepts the update. The CLI receives the result after that point.

### Replay

A worker that picks up a run with no cached state replays the run's history from the start. The workflow runs the graph again. Each activity node gets its recorded result instead of a new execution. Each workflow node runs its deterministic code again. Replay stops at the first step that has no recorded result, and normal execution continues there.

Replay needs the workflow code to be deterministic. The workflow reads no clock, random value, file, or environment variable. The run ID and the execution ID come from `workflow.info()`. Activity options that the worker builds from environment variables are not part of that rule, because they are not workflow decisions.

## Failure recovery model

Temporal gives **at-least-once** activity execution. An activity can run more than once if a worker dies before its result is recorded. The design never claims exactly-once execution. It gets the same effect for the external world through operation IDs:

1. Each activity node derives a stable operation ID from committed state: `{execution_id}/{node}/{attempt}`. `execution_id` is the Temporal run ID of the workflow execution (`workflow.info().run_id`). It stays the same across retries and replays. It differs between two runs, even when they reuse a workflow ID.
2. The mock ledger keeps the first result stored for each operation ID. Later calls with the same ID return that stored result and perform no new work.

This deduplication covers retries that run one after another, which is the case for a crash. Two attempts that overlap can both perform the work. Overlap happens only when an activity keeps running after its timeout, and the mocks finish in milliseconds. A real external service needs its own atomic deduplication by operation ID to cover overlap.

| Crash point | What history holds | What happens after restart | Side-effect result |
| --- | --- | --- | --- |
| Before an activity starts work | The activity is scheduled or started. No result. | Temporal retries the activity after `start_to_close_timeout`. | The work runs once, on the retry. |
| During an activity, after the work and before the result is recorded | The activity is started. No result. | Temporal retries. The retry uses the same operation ID. The ledger returns the stored result. | The work ran once. The activity was called twice. |
| After an activity completes | `ActivityTaskCompleted` | A new worker replays the result and continues with the next node. | The completed activity is not called again. |
| While waiting for approval | The interrupt is reached. No decision yet. | Nothing runs. The run waits in history and uses no worker. Any later worker accepts the decision. | None. |
| After the decision is accepted | The update is recorded. | Replay delivers the same decision and continues to `answer` or to the end. | `answer` runs once. |

Other failures:

- **A decision arrives at a worker with no cached state.** In rare cases the update reaches the workflow before the last activity result does. The handler then sees the run as not waiting, and it refuses the decision. The run stays waiting, and a resent decision is accepted. Prototype measurements: 2 of 40 decisions were refused with the worker cache turned off, and 0 of 80 with the default cache. Every resend was accepted.
- **An activity uses up its retries.** The run ends with Temporal status `Failed` and an `ActivityError`. A prototype confirmed this behavior. Mock activities fail only when a test injects a fault.
- **A bug escapes the loop limit.** `recursion_limit` raises `GraphRecursionError`. The worker turns this error into a failed run, not a workflow task that retries forever.
- **The Temporal server restarts.** Runs survive because the dev server writes to `.data/temporal.db`. The PRD does not require this case. It protects the multi-day demo.

## Alternatives considered

These are the designs we challenged the proposal with. Two are simpler, and one is more reliable than the original plan. The project adopts the more reliable one.

1. **Temporal without LangGraph. Simpler, and rejected only because of scope.** A workflow with `for attempt in range(1, MAX_RESEARCH_ATTEMPTS + 1)`, four activities, and `workflow.wait_condition()` meets every functional requirement. It has one dependency, no plugin rules, no `InMemorySaver`, and no recursion limit. The PRD requires LangGraph because the project teaches the combination. If you only need durability, start here.
2. **LangGraph without Temporal, with a SQLite checkpointer. Simpler to install, and less reliable.** It needs no server, but nothing restarts a run after a crash. You would write a supervisor that finds stalled threads, plus a timer service for long waits. That is a second orchestrator, so this design is rejected.
3. **A custom bridge, where the workflow calls activities directly and LangGraph only routes. Rejected.** The control flow would live in two places. The official plugin removes the need for it.
4. **A signal for the decision, as in the official human-in-the-loop sample. Replaced by an update.** A signal cannot report "this run is not waiting for approval" back to the sender. A query before the signal has a race between the two calls. An update refuses the decision and returns the error to the sender. This choice is the reliability improvement.
5. **The approval node as an activity, as in the official sample. Changed to a workflow node.** The node makes no external call, so an activity adds a round trip and a retry policy and gains nothing.

## Findings from adversarial review

Three independent reviewers built prototypes of this design and tried to break it. Each finding below was reproduced with a run, and the design was changed to fix it.

| Finding | Evidence | Change |
| --- | --- | --- |
| An update **validator** can refuse a valid decision. The SDK runs updates before activity results in the same activation, so the validator reads state from before the last `evaluate`. A validator rejection leaves no trace in history, so every resend was refused too. | 4 to 21 of 40 to 60 runs refused on a worker with no cache | The handler first runs `await workflow.wait_condition(lambda: True)`, which lets the main coroutine process the activation. It then checks the state. The early decision is still refused. A valid decision was accepted in 80 of 80 runs with the default cache. |
| Operation IDs built from the workflow ID returned an **old run's results** after the ID was reused. The dev server deletes closed runs after one day, and the ledger lives longer than that. | Run 2 ("How do penguins sleep?") returned run 1's answer | Operation IDs use the execution ID. |
| `executions` counted stored results, so it **could not exceed 1**. A test could not detect repeated work. | The AC-13 assertion passed with deduplication removed | The ledger records an execution each time `work()` starts. |
| A decision sent to a **closed run** raises `RPCError`, not the update error. | `workflow execution already completed`, and `update ... not found` | The CLI checks the run's state first and reports a closed run as refused. |
| The time-skipping server with a worker restart **lost updates** with the default cache. | `WorkflowUpdateRPCTimeoutOrCancelledError` after a restart | Decision tests use the dev server. The time-skipping server is used only for the 72-hour test. |
