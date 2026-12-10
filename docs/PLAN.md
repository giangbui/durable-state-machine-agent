# Implementation plan: Durable State Machine Agent

This plan turns [PRD.md](PRD.md), [ARCHITECTURE.md](ARCHITECTURE.md), and [DESIGN.md](DESIGN.md) into six pull requests. Each PR ends in a state that you can check. [TASKS.md](TASKS.md) lists the tasks inside each PR, with files, requirement IDs, and verification commands.

The plan follows the approved design. [Changes to the design](#changes-to-the-design) lists the three small additions and the reason for each.

## Implementation overview

The work builds the system from the inside out:

1. Pure code that needs no Temporal: the state types, the mocks, the ledger, and the settings.
2. The LangGraph graph, tested as plain LangGraph.
3. The Temporal workflow and worker around the graph.
4. The approval pause and the `decide` update.
5. Real worker crashes.
6. The `dsma` CLI and the README.

Each layer is tested before the next one depends on it. A failure in Phase 3 points at the Temporal wiring, because Phase 2 already proved the graph.

Two test environments carry most of the work:

- **The Temporal dev server.** `WorkflowEnvironment.start_local()` runs it, with the default worker cache. Every workflow test uses it, except one.
- **The time-skipping test server.** `WorkflowEnvironment.start_time_skipping()` runs it. Only the 72-hour pause test (AC-8) uses it. [ARCHITECTURE.md](ARCHITECTURE.md#findings-from-adversarial-review) explains why the other tests avoid it.

No test needs an API key or a network service other than localhost. The SDK downloads the Temporal server binaries once, on the first run (AC-17).

### Business iterations and activity retries

The plan keeps two kinds of repetition apart, and tests each one on its own:

| | Business iteration | Activity retry |
| --- | --- | --- |
| What repeats | The `research` and `evaluate` nodes, after a `fail` verdict | One activity attempt, after an error or a timeout |
| Who decides | The `route_after_evaluate` edge in the graph | Temporal's `RetryPolicy` |
| Limit | `MAX_RESEARCH_ATTEMPTS = 3` | `maximum_attempts = 5` per activity |
| Counter | `ResearchState.attempts` | Temporal's activity attempt number |
| Operation ID | A new ID per iteration: `research/1`, `research/2`, `research/3` | The same ID on every retry |
| Evidence in the ledger | More operation IDs | More `calls` on one operation ID. `executions` stays at 1. |

Task T3.5 proves the difference. A transient failure in research attempt 1 makes Temporal retry the activity. `attempts` still ends at 1, and the ledger shows `research/1` with `calls` 2 and `executions` 1.

## Implementation phases

Each phase is one PR. The PRs land in order: PR-1, PR-2, PR-3, PR-4, PR-5, PR-6.

| PR | Phase | One change | Main requirements |
| --- | --- | --- | --- |
| PR-1 | Project foundation | Dependencies, CI, integration smoke test, state types, mocks, ledger, settings | NFR-1, NFR-2, NFR-5, NFR-8, FR-14, AC-15 (unit), AC-17 |
| PR-2 | LangGraph state machine | The graph with its nodes, routing, and loop limit, tested without Temporal | FR-2 to FR-6, FR-12, AC-7 |
| PR-3 | Temporal integration | The workflow, the worker, and status, up to the approval pause or the retry limit | FR-1 (start), FR-9, FR-13, NFR-3, NFR-4, NFR-6, NFR-7, AC-5, AC-16 (partial) |
| PR-4 | Human-in-the-loop | The `decide` update, the resume, the final answer, and the 72-hour pause | FR-7, FR-8, FR-10, FR-11, FR-12, AC-2, AC-3, AC-4, AC-6, AC-8, AC-9, AC-10 (a), AC-15, AC-16 |
| PR-5 | Crash recovery | `kill -9` tests at every crash point | FR-9, FR-10, NFR-5, AC-11, AC-12, AC-13 |
| PR-6 | CLI and MVP completion | The `dsma` CLI, the README, and the definition-of-done audit | FR-1, FR-7, FR-13, NFR-9, NFR-10, AC-1, AC-10 (b), AC-14, AC-17 |

### Requirement coverage

Every PRD requirement maps to at least one PR:

| Requirement | PR | Requirement | PR |
| --- | --- | --- | --- |
| FR-1 | PR-3, PR-6 | NFR-1 | PR-1 |
| FR-2, FR-3, FR-4 | PR-2 | NFR-2 | PR-1 |
| FR-5, FR-6 | PR-2, PR-3 | NFR-3 | PR-3, PR-4 |
| FR-7 | PR-4, PR-6 | NFR-4 | PR-3 |
| FR-8 | PR-4 | NFR-5 | PR-1, PR-5 |
| FR-9 | PR-3, PR-5 | NFR-6 | PR-3 |
| FR-10 | PR-4, PR-5 | NFR-7 | PR-3 |
| FR-11 | PR-4 | NFR-8 | PR-1 |
| FR-12 | PR-2, PR-4 | NFR-9 | All PRs |
| FR-13 | PR-3, PR-6 | NFR-10 | PR-6 |
| FR-14 | PR-1 | | |

Every acceptance criterion has exactly one owning task. The owner holds the assertion that closes the criterion. A contributing task verifies part of it earlier, and the criterion is met only when the owner passes.

| AC | Owner | Contributors |
| --- | --- | --- |
| AC-1 | T6.2 | |
| AC-2, AC-3, AC-4 | T4.2 | |
| AC-5 | T3.4 | |
| AC-6 | T4.2 | |
| AC-7 | T2.3 | |
| AC-8 | T4.3 | |
| AC-9 | T4.2 | |
| AC-10 | T6.2: a decision for a closed run | T4.2: a decision before the pause |
| AC-11, AC-12 | T5.2 | |
| AC-13 | T5.3 | T1.5: ledger counts |
| AC-14 | T6.3 | |
| AC-15 | T4.2: end-to-end runs | T1.4: mock determinism |
| AC-16 | T4.4: all scenario histories | T3.6: the always-fail history and the negative case |
| AC-17 | T6.4: clean clone and CI | T1.2: constraints file, T1.3: CI job |

## Phase dependencies

```mermaid
flowchart LR
    PR1[PR-1 Foundation] --> PR2[PR-2 State machine]
    PR2 --> PR3[PR-3 Temporal integration]
    PR3 --> PR4[PR-4 Human-in-the-loop]
    PR4 --> PR5[PR-5 Crash recovery]
    PR4 --> PR6[PR-6 CLI and MVP]
    PR5 --> PR6
```

The chain is strict through PR-4, because each PR builds on the module that the previous PR added. PR-5 and PR-6 both need the full workflow from PR-4.

PR-5 and PR-6 touch different files, so they could be built in parallel. PR-6 still waits for PR-5 before it merges, because its definition-of-done audit (T6.4) runs the crash tests.

| PR | Branches from | May touch |
| --- | --- | --- |
| PR-1 | `main` | `pyproject.toml`, `.github/workflows/ci.yml`, `src/.../state.py`, `mocks.py`, `ledger.py`, `settings.py`, `tests/test_smoke.py`, `tests/test_mocks.py`, `tests/test_ledger.py`, `tests/test_settings.py`, `tests/conftest.py`, `constraints.txt`, `CLAUDE.md` |
| PR-2 | PR-1 | `src/.../graph.py`, `tests/test_graph.py`, `tests/test_static.py` |
| PR-3 | PR-2 | `src/.../workflow.py`, `src/.../worker.py`, `tests/conftest.py`, `tests/test_workflow.py`, `tests/test_replay.py` |
| PR-4 | PR-3 | `src/.../workflow.py`, `tests/conftest.py`, `tests/test_workflow.py`, `tests/test_replay.py` |
| PR-5 | PR-4 | `tests/crash_harness.py`, `tests/test_crash_recovery.py`, `pyproject.toml` (pytest marker only) |
| PR-6 | PR-4 | `src/.../cli.py`, `pyproject.toml` (console script), `tests/test_cli.py`, `README.md` |

`src/...` means `src/durable_state_machine_agent`.

## Deliverables per phase

### PR-1: Project foundation

- [x] Depends on: nothing.
- [x] Builds: compatible dependency ranges in `pyproject.toml`, a `constraints.txt` recorded after the smoke test passes, CI on Python 3.12, a plugin smoke test, `state.py`, `mocks.py`, `ledger.py`, `settings.py`, and developer notes in `CLAUDE.md`.
- [x] Result you see: `pytest` passes locally and in CI. The two-node smoke test (an activity node and an interrupting workflow node, resumed by an Update) runs through `LangGraphPlugin` in under 10 s. Local part verified: 32 tests pass and the smoke test takes 0.2 s. In CI, PR #4 run 48517875453 reports 32 passed in 1.70 s.
- [x] Unit: `test_smoke.py`, `test_mocks.py`, `test_ledger.py`, and `test_settings.py` pass.
- [x] Live: in a new virtual environment, `pip install -e ".[dev]" -c constraints.txt` followed by `pytest` passes. The CI run on the PR passes with the same resolved versions. Local part verified in a clean copy: the installed set equals `constraints.txt`. In CI, PR #4 run 48517875453 installed the same versions and passed.
- [x] Perf: not applicable. No PRD requirement is a performance target.

### PR-2: LangGraph state machine

- [ ] Depends on: PR-1.
- [ ] Builds: `graph.py` with six nodes, two routing functions, and `build_graph(ledger, activity_options)`.
- [ ] Result you see: the graph, compiled by plain LangGraph with `InMemorySaver`, reaches the right end for each of the four scenarios and both decisions.
- [ ] Unit: `test_graph.py` and `test_static.py` pass.
- [ ] Live: not applicable. This PR adds no runnable surface.
- [ ] Perf: not applicable.

### PR-3: Temporal integration

- [ ] Depends on: PR-2.
- [ ] Builds: `workflow.py` (`ResearchWorkflow.run` and the `status` query) and `worker.py` (`build_worker`, `run_worker`, and `python -m durable_state_machine_agent.worker`).
- [ ] Result you see: a run reaches `awaiting_approval` or ends as `retry_limit_reached`, and a status query shows each step.
- [ ] Unit: `test_workflow.py` (retry limit, pause reached, activity retry versus iteration, retries used up) and `test_replay.py` pass.
- [ ] Live: with `temporal server start-dev` and the worker running, `temporal workflow start` and `temporal workflow query` show the run at `awaiting_approval`.
- [ ] Perf: not applicable.

### PR-4: Human-in-the-loop

- [ ] Depends on: PR-3.
- [ ] Builds: the `decide` update handler and the second graph round. `RunResult` is built from `aget_state`.
- [ ] Result you see: approve gives `completed` with a final answer, reject gives `rejected`, and a 72-hour pause still accepts an approval.
- [ ] Unit: the `test_workflow.py` decision tests, the 72-hour test, and the replay of approved and rejected histories pass.
- [ ] Live: `temporal workflow update execute --name decide` approves a waiting run, and `temporal workflow result` shows `completed`.
- [ ] Perf: not applicable.
- [ ] Review: the operator reviews before merge, because this PR adds the approval interaction.

### PR-5: Crash recovery

- [ ] Depends on: PR-4.
- [ ] Builds: a crash harness that runs the worker as a subprocess and kills it with `SIGKILL` at a marked point, plus the AC-11, AC-12, and AC-13 tests.
- [ ] Result you see: every crash case ends with the same `RunResult` as an uninterrupted run, apart from `run_id`. Completed operations show `calls` 1.
- [ ] Unit: `test_crash_recovery.py` passes.
- [ ] Live: these tests are the live check. They kill a real process.
- [ ] Perf: each crash case finishes in under 30 s. The prototype baseline is about 14 s per case with `DSMA_ACTIVITY_TIMEOUT_SECONDS=3`. A case that takes longer than 30 s fails the gate.

### PR-6: CLI and MVP completion

- [ ] Depends on: PR-4 and PR-5.
- [ ] Builds: `cli.py` with `worker`, `start`, `status`, `approve`, `reject`, and `result`, the `dsma` console script, and the README.
- [ ] Result you see: the README demo works from a clean clone, including the `kill -9` demo.
- [ ] Unit: `test_cli.py` passes.
- [ ] Live: the README demo runs by hand: start, status, crash the worker, restart it, approve, and read the result.
- [ ] Perf: the whole suite finishes in under 5 minutes in CI.
- [ ] Review: the operator reviews before merge, because this PR adds the user-facing CLI.

## Verification gates

A PR merges only when all of its gates pass. Each gate is a command or an observation that anyone can rerun.

| Gate | Applies to | Pass condition |
| --- | --- | --- |
| G1 Tests | Every PR | `pytest` exits 0 locally and in CI, both installed with `-c constraints.txt`. |
| G2 Requirement tests | Every PR | Each AC that the PR owns has a test that fails when the behavior breaks. Before merge, break the behavior once by hand (for example, set `MAX_RESEARCH_ATTEMPTS = 4`) and confirm that the test fails. |
| G3 Determinism | PR-3 onward | `test_replay.py` replays every recorded history with no nondeterminism error, and its negative case raises `NondeterminismError`. |
| G4 Live run | PR-3, PR-4, PR-6 | The live scenario in the PR's section passes against `temporal server start-dev`. |
| G5 Crash budget | PR-5 | Each crash case finishes in under 30 s. |
| G6 No keys | PR-1, PR-6 | CI passes on a clean runner with no secrets configured, and the workflow file contains no `secrets.` reference. |
| G7 Review | PR-4, PR-6 | The operator approves the interaction change. |

## Technical risks and mitigation strategies

| Risk | Effect | Mitigation | Task |
| --- | --- | --- | --- |
| The plugin or LangGraph changes behavior between versions. The plugin README lists several breaking changes. Ranges alone resolve to new versions over time: in a recheck on 2026-12-10, the same ranges resolved `temporalio` 1.38.0 and `langgraph` 1.3.1, not the 1.37.0 and 1.3.0 that the design verified. | Builds fail, runs stop replaying, or local and CI runs test different code. | `pyproject.toml` keeps `temporalio-langgraph>=1.0,<2`, `temporalio>=1.37,<2`, and `langgraph>=1.3,<2`. `constraints.txt` records the exact versions that passed the smoke test, and every install uses it. Upgrades regenerate the file only after the smoke test passes. | T1.1, T1.2, T1.3 |
| A decision reaches a worker with no cached state and is refused once. | The reviewer sees a refusal while status says the run is waiting. | The handler waits for the activation to settle before it checks (prototype: 80 of 80 accepted). A refusal leaves the run unchanged, so a resend works. The README documents the resend. | T4.1, T6.3 |
| The time-skipping server loses updates after a worker restart. | AC-9 would flake there. | Only AC-8 uses the time-skipping server, with no worker restart. AC-9 runs on the dev server. | T4.2, T4.3 |
| Crash tests are slow or depend on timing. | The suite flakes or takes too long. | A marker file signals the exact crash point. Every wait has a timeout. The activity timeout drops to 3 s in tests. The suite registers a `crash` marker, so `pytest -m "not crash"` gives a fast loop. | T5.1 |
| Workflow code is nondeterministic, for example by reading settings or the clock. | Recovery fails after a crash. | `workflow.py` imports only `state.py`. The sandbox blocks file and environment access. Replay tests run on every scenario. | T3.1, T3.6 |
| The first test run needs a network download. | A fresh checkout fails offline. | AC-17 allows the one-time download. CI caches it. | T1.2 |
| Two activity attempts for one operation ID overlap. | Both perform the work, and `executions` reaches 2. | The ledger gives **persisted-result deduplication**: an attempt that starts after a result is stored reuses it. It does not give **concurrent-execution deduplication**: the atomic create-if-absent keeps one result, but it cannot stop two running attempts from both doing the work. So the ledger does not give exactly-once work. Overlap needs an activity that outlives its timeout, and the mocks take milliseconds. The MVP adds no lock, and T1.5 tests and documents the limit. A real external service would need its own deduplication by operation ID. | T1.5 |
| The dev server deletes closed runs after one day. | An old run ID could be reused. | Operation IDs use the execution ID, so a reused run ID never collides in the ledger. | T2.1 |
| A `def` node blocks in the crash hook. | The worker's event loop stops. | The plugin runs `def` nodes in a thread pool. The crash hook blocks only that thread until the test kills the process. | T1.5, T5.1 |

## Changes to the design

The plan adds three details that the design does not specify. None of them changes the architecture.

1. **Two raising phases in the ledger hook.** `DSMA_CRASH_AT=<op_id>:raise_once` stores the result and then raises a retryable error once. `raise_always` raises on every call. `raise_once` shows an activity retry next to a business iteration inside one process, without killing anything. `raise_always` shows that activity retries are bounded and end in a failed run (T3.5). The reason is the planning requirement to tell the two kinds of repetition apart. A kill test alone needs a subprocess and takes about 14 s.
2. **A module entry point for the worker before the CLI exists.** `python -m durable_state_machine_agent.worker` calls the `run_worker()` that DESIGN.md defines. PR-3 to PR-5 use it with the `temporal` CLI for live checks, so they do not wait for PR-6. `dsma worker` calls the same function later.
3. **`pytest-asyncio` as a dev dependency.** The tests share one Temporal environment per session, and that needs an async fixture with session scope. The plugin's own test suite uses the same setup.
