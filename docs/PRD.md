# Product requirements: Durable State Machine Agent

| Field | Value |
| --- | --- |
| Status | Draft |
| Version | 0.1 |
| Date | 2026-12-08 |
| Principles | [constitution.md](../constitution.md) |

## 1. Problem statement

Most agent examples run in one process and keep their state in memory. A crash, a deploy, or a long wait for a human loses the run. Developers then restart from the beginning and repeat work that already succeeded, including side effects.

Durable execution engines such as Temporal solve this problem, and graph frameworks such as LangGraph make agent control flow explicit. Few small examples show the two together in a form that a developer can run on a laptop, break on purpose, and watch recover.

## 2. Product objective

Provide a minimal, runnable research agent that shows durable, graph-based agent execution with LangGraph and Temporal. A developer can:

- Follow the agent through explicit, bounded steps.
- Kill the worker process at any point and watch the run resume without repeating completed work.
- Leave the run waiting for human approval for days and then finish it.

The example uses deterministic mocks. It needs no API keys and no network services other than a local Temporal server.

## 3. Target users

| User | Need |
| --- | --- |
| Backend and AI engineers who evaluate durable execution for agents | A small, honest reference that shows crash recovery and long pauses working end to end. |
| Learners who study LangGraph or Temporal | Readable code with one clear example of each concept. |
| Contributors | A reproducible setup and tests that prove each guarantee. |

## 4. MVP scope

- A CLI that starts a research run, shows its status, and sends approval or rejection.
- A LangGraph graph with these steps: plan, research, evaluate, request approval, and answer.
- A Temporal workflow that runs the graph durably, and Temporal activities that run all mock side effects.
- Deterministic mock planner, researcher, evaluator, and answer generator.
- A conditional research loop with a hard limit of three attempts.
- A durable human approval pause that survives at least three days and worker restarts.
- Automatic recovery after a worker crash, with no repeated completed work.
- Automated pytest tests for every acceptance criterion.

## 5. Out of scope

- Real LLM providers, web search, or any external API.
- A web UI, a REST API, or authentication.
- Multi-user support, approval roles, or access control.
- Production deployment, Temporal Cloud, Kubernetes, or observability stacks.
- Approval deadlines, reminders, or escalation.
- Editing the research plan or the result during approval.
- Persistence outside Temporal, such as a separate database.

## 6. User stories

| ID | Story |
| --- | --- |
| US-1 | As a developer, I want to start a research run from the CLI with one command, so that I can try the agent without setup beyond a local Temporal server. |
| US-2 | As a developer, I want to see each step and the current state of a run, so that I can follow the graph. |
| US-3 | As a developer, I want the agent to repeat research when quality is too low, and to stop after three attempts, so that I can see a bounded loop. |
| US-4 | As a reviewer, I want to approve or reject the result before the agent writes a final answer, so that a human controls the outcome. |
| US-5 | As a reviewer, I want to respond days after the request, so that the run does not require me to be present. |
| US-6 | As a developer, I want to kill the worker mid-run and restart it, so that I can see the run resume without repeated work. |
| US-7 | As a learner, I want deterministic output, so that my run matches the documentation and the tests. |

## 7. Functional requirements

| ID | Requirement |
| --- | --- |
| FR-1 | The CLI accepts a research question and starts one durable run for it. The CLI prints a run ID. |
| FR-2 | The agent generates a mock research plan from the question. |
| FR-3 | The agent executes mock research according to the plan. |
| FR-4 | The agent evaluates each research result and records a quality score and a pass or fail verdict. |
| FR-5 | When the verdict is fail and fewer than three research attempts have run, the agent runs research again. When the verdict is pass, the agent continues to approval. |
| FR-6 | The agent runs research at most three times per run. Agent control flow contains no unbounded loop. |
| FR-7 | After a passing evaluation, the run pauses and waits for a human decision. The CLI can send an approve or a reject decision by run ID. |
| FR-8 | A paused run accepts a decision at least three days after the pause starts. The pause consumes no worker process time. |
| FR-9 | When a worker process crashes, the run continues automatically after a worker becomes available again. No user action other than starting a worker is required. |
| FR-10 | Recovery keeps all committed state. Recovery does not run again any step that already completed. |
| FR-11 | After approval, the agent generates a final answer from the approved result and ends the run with status `completed`. |
| FR-12 | After rejection, the run ends with status `rejected` and no final answer. When the third attempt fails evaluation, the run ends with status `retry_limit_reached`, no approval request, and no final answer. |
| FR-13 | The CLI shows the status of a run by run ID: the current step, the attempt count, the latest verdict, and the final outcome when the run has ended. The current step is the last finished step, or `awaiting_approval` while the run waits for a decision. |
| FR-14 | The mock components produce the same output for the same input. A developer can select a mock scenario that sets how many evaluations fail before one passes: zero, one, two, or always. |

## 8. Non-functional requirements

| ID | Requirement |
| --- | --- |
| NFR-1 | The project uses Python 3.12, LangGraph, and Temporal. Runtime dependencies are limited to `langgraph`, `temporalio`, and `temporalio-langgraph` (the official integration), plus their own dependencies and the Python standard library. |
| NFR-2 | The only infrastructure is a local Temporal development server. The project needs no API keys. |
| NFR-3 | Temporal workflow code is deterministic. Workflow code reads no clock, random value, file, or network resource directly. |
| NFR-4 | All side effects, including mock LLM and mock research calls, run in Temporal activities or in isolated adapters that activities call. |
| NFR-5 | Every activity that can run more than once uses a stable operation ID, and the mock services deduplicate by that ID. |
| NFR-6 | Retries are bounded. Each activity has an explicit retry policy with a maximum attempt count. |
| NFR-7 | Durable state is committed at node boundaries. Each graph node maps to a step that Temporal records as complete. |
| NFR-8 | Tests run with `pytest` and need no external network access. Tests that need Temporal use the Temporal Python SDK test environment. |
| NFR-9 | All code, comments, CLI output, and documentation are in English. |
| NFR-10 | The README explains how to run the demo, crash the worker, and resume a paused run. |

## 9. Acceptance criteria

Each criterion is an automated pytest test unless the criterion says otherwise. "Execution count" means the number of times a mock service performed work for an operation ID, as recorded by the mock service and not by the workflow.

### Happy path and branching

| ID | Covers | Criterion |
| --- | --- | --- |
| AC-1 | FR-1, FR-13 | Starting a run from the CLI prints a run ID. A status query with that ID returns the current step within 5 seconds. |
| AC-2 | FR-2 to FR-5, FR-11 | In the zero-failure scenario, followed by an approval, the run ends with status `completed`. The plan, research, evaluate, and answer steps each have an execution count of exactly 1. |
| AC-3 | FR-5 | In the one-failure scenario, followed by an approval, research and evaluate each have an execution count of 2, and the run ends with status `completed`. |
| AC-4 | FR-5 | In the two-failure scenario, followed by an approval, research and evaluate each have an execution count of 3, and the run ends with status `completed`. |

### Bounded loop and graceful termination

| ID | Covers | Criterion |
| --- | --- | --- |
| AC-5 | FR-6, FR-12 | In the always-fail scenario, research has an execution count of exactly 3. The run ends with status `retry_limit_reached`. No approval request is made, and answer has an execution count of 0. |
| AC-6 | FR-12 | In the zero-failure scenario, followed by a rejection, the run ends with status `rejected`, and answer has an execution count of 0. |
| AC-7 | FR-6 | A static check of the agent control flow code finds no `while True` loop. The graph defines its loop limit as one named constant with the value 3. |

### Durable pause

| ID | Covers | Criterion |
| --- | --- | --- |
| AC-8 | FR-7, FR-8 | Using the Temporal time-skipping test environment, a paused run advanced by 72 hours stays in the waiting-for-approval step. An approval then ends the run with status `completed`. |
| AC-9 | FR-8, FR-9 | A paused run survives a worker shutdown during the pause. After a new worker starts, an approval ends the run with status `completed`. Plan, research, and evaluate each keep an execution count of 1. |
| AC-10 | FR-7 | An approval or a rejection sent to a run that is not waiting for approval is refused with a clear error. The run state does not change. |

### Crash recovery and preservation of completed work

| ID | Covers | Criterion |
| --- | --- | --- |
| AC-11 | FR-9, FR-10 | For each step boundary (after plan, after each research, and after each evaluate), the test stops the worker when the step completes and then starts a new worker. In every case, the run reaches the same final status as an uninterrupted run with the same scenario and decision. |
| AC-12 | FR-10, NFR-5 | In every case of AC-11, every completed step keeps an execution count of 1 per attempt. The recovered run produces final output identical to that of an uninterrupted run. |
| AC-13 | FR-10, NFR-5 | When the worker stops while an activity runs, and the mock service has already performed the work, the retried activity reuses the same operation ID. The execution count for that operation ID stays at 1. |
| AC-14 | FR-9 | Manual demo, documented in the README: run `kill -9` on the worker process during research, then start a worker again. The run completes without a manual restart of the run. |

### Determinism and setup

| ID | Covers | Criterion |
| --- | --- | --- |
| AC-15 | FR-14, NFR-3 | Two runs with the same question and scenario produce identical plans, results, scores, and final answers. |
| AC-16 | NFR-3 | Temporal replay tests replay recorded histories for each scenario without a nondeterminism error. |
| AC-17 | NFR-1, NFR-2, NFR-8 | On a clean checkout, `pip install -e ".[dev]"` followed by `pytest` passes with no API keys. The only network access other than localhost is the one-time download of the Temporal test server and dev server binaries on the first test run. |

## 10. Definition of done

The MVP is done when all of these conditions are true:

- AC-1 to AC-17 pass. AC-1 to AC-13 and AC-15 to AC-17 are automated tests that run with `pytest`.
- Each functional requirement maps to at least one acceptance criterion.
- The project complies with every rule in [constitution.md](../constitution.md).
- The README covers setup, the demo, the crash demo (AC-14), and the approval pause.
- The README documents each loop limit and its termination condition.
- The repository contains no API keys, secrets, or dependencies outside NFR-1.
- All code and documentation are in English.
