# Tasks: Durable State Machine Agent

This file lists every implementation task, grouped by phase. Each phase is one PR in [PLAN.md](PLAN.md). Work through the tasks in ID order inside a phase. Check a box only after its verification command passes.

Conventions:

- `pkg/` means `src/durable_state_machine_agent/`.
- Commands run from the repository root in the project virtual environment.
- "Dev server tests" use the session-scoped `WorkflowEnvironment.start_local()` fixture that T1.2 adds to `tests/conftest.py`. T3.3 adds the worker and run helpers on top of it.
- Every install uses the constraints file from T1.2: `pip install -e ".[dev]" -c constraints.txt`. Local development and CI therefore resolve the same versions.
- Requirement IDs refer to [PRD.md](PRD.md). Interfaces refer to [DESIGN.md](DESIGN.md).

## Phase 1: Project foundation (PR-1)

### T1.1 Pin dependencies

- [x] Done
- **Depends on:** none
- **Files:** `pyproject.toml`
- **Requirements:** NFR-1, NFR-2
- **Description:** Set the runtime dependencies to `langgraph>=1.3,<2`, `temporalio>=1.37,<2`, and `temporalio-langgraph>=1.0,<2`. Set the dev dependencies to `pytest` and `pytest-asyncio`. Configure pytest with `asyncio_mode = "auto"` and a session-scoped event loop for fixtures and tests.
- **Acceptance criteria:**
  - In a new virtual environment, `pip install -e ".[dev]"` succeeds.
  - `temporalio.langgraph` imports.
- **Verify:**
  ```bash
  python3.12 -m venv /tmp/dsma-venv && /tmp/dsma-venv/bin/pip install -e ".[dev]"
  /tmp/dsma-venv/bin/python -c "import temporalio.langgraph, langgraph; print('ok')"
  ```

### T1.2 Plugin smoke test

- [x] Done
- **Depends on:** T1.1
- **Files:** `tests/conftest.py`, `tests/test_smoke.py`, `constraints.txt`
- **Requirements:** NFR-1, NFR-8, AC-17
- **Description:** Write a test that runs a two-node graph inside a workflow on the dev server. One node is an activity. The other is a workflow node that calls `interrupt()`. A Workflow Update resumes it. The test uses only test-local code. It proves that the resolved versions work together before any agent code exists. Add the session-scoped `WorkflowEnvironment.start_local()` fixture to `conftest.py`.

  After the smoke test passes, record the exact versions it passed with: `pip freeze --exclude-editable > constraints.txt`. `pyproject.toml` keeps its compatible ranges. `constraints.txt` fixes one tested resolution of those ranges. To upgrade, install without `-c`, rerun the smoke test, and regenerate the file in the same commit.
- **Acceptance criteria:**
  - The test reaches the interrupt, sends the update, and gets the resumed result.
  - It passes in under 10 s after the first binary download.
  - `constraints.txt` pins `temporalio`, `temporalio-langgraph`, `langgraph`, and every transitive dependency to exact versions.
  - A new virtual environment that installs with `-c constraints.txt` passes the smoke test.
- **Verify:**
  ```bash
  pytest tests/test_smoke.py -q --durations=1
  grep -E "^(temporalio|temporalio-langgraph|langgraph)==" constraints.txt
  python3.12 -m venv /tmp/dsma-c && /tmp/dsma-c/bin/pip install -e ".[dev]" -c constraints.txt && /tmp/dsma-c/bin/pytest tests/test_smoke.py -q
  ```

### T1.3 Continuous integration

- [x] Done
- **Status:** verified on GitHub. The pull request run 48517875453 on PR #4 passed, and so did the push run 48517853055. The log shows `langgraph-1.3.1`, `temporalio-1.38.0` and `temporalio-langgraph-1.0.0`, which match `constraints.txt`, and reports `32 passed`. The workflow reads no secrets. The only log line that mentions secrets is the runner's own `Secret source: Actions`.
- **Depends on:** T1.2
- **Files:** `.github/workflows/ci.yml`
- **Requirements:** NFR-8, AC-17
- **Description:** Add a GitHub Actions job that runs on pushes and pull requests. It sets up Python 3.12, runs `pip install -e ".[dev]" -c constraints.txt`, and runs `pytest`. It caches pip downloads and the Temporal binaries that the SDK downloads. It defines no secrets.
- **Acceptance criteria:**
  - The job passes on the PR.
  - The workflow file contains no `secrets.` reference.
  - The CI log shows the same `temporalio`, `temporalio-langgraph`, and `langgraph` versions as `constraints.txt`.
- **Verify:**
  ```bash
  gh pr checks --watch
  grep -c "secrets\." .github/workflows/ci.yml   # expect 0
  ```

### T1.4 State types and mocks

- [x] Done
- **Depends on:** T1.1
- **Files:** `pkg/state.py`, `pkg/mocks.py`, `tests/test_mocks.py`
- **Requirements:** FR-2, FR-3, FR-4, FR-14, AC-15
- **Description:** Add `ResearchState`, `Outcome`, `Verdict`, `Decision`, `MAX_RESEARCH_ATTEMPTS`, `PASS_THRESHOLD`, and `RECURSION_LIMIT`, as DESIGN.md defines them. Add the four pure mock functions.
- **Acceptance criteria:**
  - For the same input, each mock returns equal output on two calls.
  - Different questions give different plans.
  - `score_findings` returns `fail` with 0.4 for attempts up to `failures_before_pass` and `pass` with 0.9 after.
  - With `failures_before_pass=None`, every attempt fails.
  - `mocks.py` imports nothing outside the standard library and `state.py`.
- **Verify:**
  ```bash
  pytest tests/test_mocks.py -q
  ```

### T1.5 Mock ledger

- [x] Done
- **Depends on:** T1.1
- **Files:** `pkg/ledger.py`, `tests/test_ledger.py`
- **Requirements:** NFR-5, AC-12, AC-13
- **Description:** Implement `Ledger.perform`, `calls`, and `executions`, as DESIGN.md specifies. Record the execution before `work()` runs. Store results with an atomic create-if-absent. Add the `crash_at` hook with four phases:
  - `before_work`: write the marker file and block.
  - `after_work`: store the result, write the marker file, and block.
  - `raise_once`: store the result, then raise a retryable error on the first call only.
  - `raise_always`: raise on every call.
- **Acceptance criteria:**
  - A second `perform` with the same ID returns the stored result without running `work`: `calls` 2, `executions` 1.
  - **Persisted-result deduplication:** a call that starts after a result is stored returns that result and does not run `work`. This is the crash-and-retry case.
  - **No concurrent-execution deduplication:** two threads that start `perform` on one ID before either stores a result can both run `work`. The test asserts that both get the same stored result and that `executions` counts each run, so `executions` can be 2. The atomic create-if-absent picks one result. It does not stop the work from running twice. The MVP adds no lock, because overlap needs an activity that outlives its timeout.
  - With deduplication disabled in a test double, `executions` reaches 2. This proves that the counter can fail. Verified without a test double: the concurrent-overlap test reaches `executions == 2`, and removing the stored-result check fails 3 ledger tests.
  - Each `crash_at` phase does what it names. The blocking phases are tested in a thread and observed through the marker file.
  - A ledger on a new directory reports zero for every count.
- **Verify:**
  ```bash
  pytest tests/test_ledger.py -q
  ```

### T1.6 Settings

- [x] Done
- **Depends on:** T1.1
- **Files:** `pkg/settings.py`, `tests/test_settings.py`
- **Requirements:** NFR-2
- **Description:** Implement `Settings.from_env()` with the five variables and defaults from DESIGN.md.
- **Acceptance criteria:**
  - Unset variables give the documented defaults.
  - Each variable overrides its field.
- **Verify:**
  ```bash
  pytest tests/test_settings.py -q
  ```

### T1.7 Developer notes

- [x] Done
- **Depends on:** T1.3
- **Files:** `CLAUDE.md`
- **Requirements:** NFR-9, NFR-10
- **Description:** Write the setup and test commands: Python 3.12, `pip install -e ".[dev]" -c constraints.txt`, installing the Temporal CLI, `temporal server start-dev --db-filename .data/temporal.db`, `pytest`, and `pytest -m "not crash"`. Link to the design documents.
- **Acceptance criteria:**
  - Every command in the file runs as written on a clean clone.
- **Verify:** Run each command in `CLAUDE.md` once.

## Phase 2: LangGraph state machine (PR-2)

### T2.1 Routing functions

- [ ] Done
- **Depends on:** T1.4
- **Files:** `pkg/graph.py`, `tests/test_graph.py`
- **Requirements:** FR-5, FR-6, FR-12
- **Description:** Implement `route_after_evaluate` and `route_after_decision` as the tables in DESIGN.md define them. Write the test first. It covers every row of both tables.
- **Acceptance criteria:**
  - A `pass` verdict goes to `request_approval` for attempts 1, 2, and 3.
  - A `fail` verdict goes to `research` for attempts 1 and 2, and to `stop_at_limit` for attempt 3.
  - `approve` goes to `answer`, and `reject` goes to `END`.
- **Verify:**
  ```bash
  pytest tests/test_graph.py -q -k route
  ```

### T2.2 Nodes and graph builder

- [ ] Done
- **Depends on:** T1.5, T2.1
- **Files:** `pkg/graph.py`, `tests/test_graph.py`
- **Requirements:** FR-2, FR-3, FR-4, FR-5, FR-6, FR-7, FR-11, FR-12, NFR-4, NFR-5
- **Description:** Implement the six nodes and `build_graph(ledger, activity_options)`. Activity nodes are `def` closures that call `ledger.perform` with `{execution_id}/{node}/{attempt}` operation IDs. Set `execute_in` on every node. Test the graph with plain LangGraph: `compile(checkpointer=InMemorySaver())`, `invoke`, then `Command(resume=...)`. No Temporal runs in these tests.
- **Acceptance criteria:**
  - With 0, 1, and 2 failures before a pass, followed by an approval, the outcome is `completed` with 1, 2, and 3 research operation IDs.
  - With failures always, the outcome is `retry_limit_reached` with 3 research operation IDs, no interrupt, and no answer operation ID.
  - A rejection gives `rejected` and no answer operation ID.
  - The interrupt payload holds `findings`, `score`, and `attempts`.
  - Every node carries `execute_in` metadata. Only `request_approval` and `stop_at_limit` say `workflow`.
- **Verify:**
  ```bash
  pytest tests/test_graph.py -q
  ```

### T2.3 Static loop check

- [ ] Done
- **Depends on:** T2.2
- **Files:** `tests/test_static.py`
- **Requirements:** FR-6, AC-7
- **Description:** Parse `graph.py` and `workflow.py` with `ast`, if each file exists. Fail on any `while True` loop. Assert `MAX_RESEARCH_ATTEMPTS == 3`, and assert that `graph.py` refers to the constant by name.
- **Acceptance criteria:**
  - The test passes on the real code.
  - The test fails when a `while True:` loop is added to `graph.py`. Check this once by hand.
- **Verify:**
  ```bash
  pytest tests/test_static.py -q
  ```

## Phase 3: Temporal integration (PR-3)

### T3.1 Workflow up to the pause

- [ ] Done
- **Depends on:** T2.2
- **Files:** `pkg/workflow.py`
- **Requirements:** FR-1, FR-13, NFR-3, NFR-7
- **Description:** Implement `RunInput`, `RunStatus`, `RunResult`, the `status` query, and the first graph round. The first round compiles `graph("research")` with `InMemorySaver`, sets `recursion_limit`, reads `astream(stream_mode="updates")`, and updates the status snapshot. On `__interrupt__` it sets `waiting_for_approval` and waits. `workflow.py` imports only `state.py` and the plugin. The `decide` update comes in T4.1.
- **Acceptance criteria:** T3.4 covers this task's behavior.
- **Verify:**
  ```bash
  python -c "import durable_state_machine_agent.workflow"
  ```

### T3.2 Worker

- [ ] Done
- **Depends on:** T1.6, T3.1
- **Files:** `pkg/worker.py`
- **Requirements:** FR-9, NFR-6
- **Description:** Implement `build_worker(client, settings, ledger)` and `run_worker()`, plus a `__main__` guard. Build activity options from `settings`: the start-to-close timeout and a `RetryPolicy` with a 1 s initial interval, backoff 2.0, a 10 s maximum interval, and at most 5 attempts. Register `GraphRecursionError` in `workflow_failure_exception_types`.
- **Acceptance criteria:**
  - `python -m durable_state_machine_agent.worker` connects to a running dev server and polls `durable-research`.
- **Verify:**
  ```bash
  temporal server start-dev --db-filename .data/temporal.db &
  python -m durable_state_machine_agent.worker   # stop with Ctrl+C after "Worker started"
  ```

### T3.3 Workflow test fixtures

- [ ] Done
- **Depends on:** T3.2
- **Files:** `tests/conftest.py`
- **Requirements:** NFR-8
- **Description:** Add these fixtures and helpers on top of the T1.2 dev server fixture:
  - A worker factory: an in-process worker with a temporary ledger directory.
  - A unique run ID per test.
  - `wait_for_status(handle, predicate, timeout)`, which polls the `status` query with a timeout.
  - Ledger count helpers keyed by `RunStatus.execution_id`.
- **Acceptance criteria:**
  - T3.4 uses these fixtures.
  - No helper sleeps without a timeout.
- **Verify:** Covered by T3.4.

### T3.4 Retry limit and pause tests

- [ ] Done
- **Depends on:** T3.3
- **Files:** `tests/test_workflow.py`
- **Requirements:** FR-5, FR-6, FR-12, FR-13, AC-5
- **Description:** These are dev server tests.
- **Acceptance criteria:**
  - **AC-5:** with failures always, the run returns `RunResult(outcome="retry_limit_reached", attempts=3, final_answer=None)`. The ledger shows exactly 3 research operation IDs and no answer operation ID. No status poll during the run saw `waiting_for_approval=True`.
  - With 0 failures, status reaches `waiting_for_approval=True`, `step="awaiting_approval"`, and `pending_review` holds the findings and score.
- **Verify:**
  ```bash
  pytest tests/test_workflow.py -q -k "limit or pause_reached"
  ```

### T3.5 Activity retries compared with business iterations

- [ ] Done
- **Depends on:** T3.3
- **Files:** `tests/test_workflow.py`
- **Requirements:** NFR-5, NFR-6
- **Description:** These are dev server tests that use the ledger hook in-process.
- **Acceptance criteria:**
  - With 0 failures and `crash_at="<exec>/research/1:raise_once"`, the run reaches the pause with `attempts == 1`. The ledger shows `research/1` with `calls` 2 and `executions` 1, and no `research/2`.
  - With `raise_always` on `plan/0`, the run ends with Temporal status `Failed` and an `ActivityError`. `plan/0` shows `calls` 5.
- **Verify:**
  ```bash
  pytest tests/test_workflow.py -q -k "activity_retry or retries_exhausted"
  ```

### T3.6 Replay test

- [ ] Done
- **Depends on:** T3.4
- **Files:** `tests/test_replay.py`
- **Requirements:** NFR-3, AC-16
- **Description:** Run the always-fail scenario, fetch its history, and replay it with `Replayer(workflows=[ResearchWorkflow], plugins=[LangGraphPlugin(...)])`. Add a negative test that replays the same history against an incompatible graph. Build that graph after `monkeypatch` replaces `graph.route_after_evaluate` with a variant that stops after 2 attempts. The recorded history schedules a third research activity that the variant never schedules.
- **Acceptance criteria:**
  - Replay with the real graph finishes with `replay_failure` set to `None`.
  - Replay with the variant graph raises `temporalio.workflow.NondeterminismError`. The test asserts this exception type. A prototype on the same SDK raised it (`TMPRL1100`) for a loop limit lowered from 3 to 2.
  - Replay-safe APIs such as `workflow.now()` are not used as the negative case, because they replay without error.
- **Verify:**
  ```bash
  pytest tests/test_replay.py -q
  ```

### PR-3 live check

- [ ] Done
- **Verify:** With the dev server and `python -m durable_state_machine_agent.worker` running:
  ```bash
  temporal workflow start --type ResearchWorkflow --task-queue durable-research \
    --workflow-id live-1 --input '{"question": "What is Temporal?", "failures_before_pass": 1}'
  temporal workflow query --workflow-id live-1 --name status
  ```
- **Pass:** the query shows `"step": "awaiting_approval"` and `"attempts": 2`.

## Phase 4: Human-in-the-loop (PR-4)

### T4.1 Decide update and final result

- [ ] Done
- **Depends on:** T3.4
- **Files:** `pkg/workflow.py`
- **Requirements:** FR-7, FR-10, FR-11, FR-12
- **Description:** Add the `decide` update. It has no validator. The handler runs `await workflow.wait_condition(lambda: True)` first, then refuses with `ApplicationError` unless the run waits and has no decision. Otherwise it stores the decision. Add the second graph round with `Command(resume=decision)`. Build `RunResult` from `await app.aget_state(config)`.
- **Acceptance criteria:** T4.2 covers this task's behavior.
- **Verify:**
  ```bash
  python -c "import durable_state_machine_agent.workflow"
  ```

### T4.2 Decision tests on the dev server

- [ ] Done
- **Depends on:** T4.1
- **Files:** `tests/conftest.py`, `tests/test_workflow.py`
- **Requirements:** FR-7, FR-10, FR-11, FR-12, FR-14, AC-2, AC-3, AC-4, AC-6, AC-9, AC-10, AC-15
- **Description:** Add `run_to_pause(scenario)` and `decide(handle, decision)` helpers to `conftest.py`, then the tests below.
- **Acceptance criteria:**
  - **AC-2:** 0 failures plus approve gives `completed`. `plan/0`, `research/1`, `evaluate/1`, and `answer/0` each have `executions` 1.
  - **AC-3:** 1 failure plus approve gives 2 research and 2 evaluate operation IDs, each with `executions` 1, and `completed`.
  - **AC-4:** 2 failures plus approve gives 3 research and 3 evaluate operation IDs, and `completed`.
  - **AC-6:** 0 failures plus reject gives `rejected` and no answer operation ID.
  - **AC-9:** the test stops the worker while the run waits, starts a new worker, and approves. The result is `completed`. `plan/0`, `research/1`, and `evaluate/1` keep `calls` 1, so their results were reused, not recomputed.
  - **AC-10 (a):** `decide` sent while research runs raises `WorkflowUpdateFailedError`, and status is unchanged. A later approval at the pause is accepted.
  - **AC-15:** two runs with the same question and scenario give equal plans, findings, scores, and final answers.
- **Verify:**
  ```bash
  pytest tests/test_workflow.py -q
  ```

### T4.3 72-hour pause

- [ ] Done
- **Depends on:** T4.1
- **Files:** `tests/test_workflow.py`
- **Requirements:** FR-8, AC-8
- **Description:** Run on `WorkflowEnvironment.start_time_skipping()` with the default worker cache and no worker restart.
- **Acceptance criteria:**
  - After `env.sleep(timedelta(hours=72))`, status still shows `awaiting_approval`.
  - An approval then gives `completed`.
  - The test runs in under 10 s of wall-clock time.
- **Verify:**
  ```bash
  pytest tests/test_workflow.py -q -k 72_hours --durations=1
  ```

### T4.4 Replay of decision histories

- [ ] Done
- **Depends on:** T4.2, T3.6
- **Files:** `tests/test_replay.py`
- **Requirements:** NFR-3, AC-16
- **Description:** Extend the replay test to the histories of approved runs (0 and 2 failures) and a rejected run.
- **Acceptance criteria:**
  - All four histories replay with no nondeterminism error.
- **Verify:**
  ```bash
  pytest tests/test_replay.py -q
  ```

### PR-4 live check

- [ ] Done
- **Verify:** Continue from the PR-3 live check:
  ```bash
  temporal workflow update execute --workflow-id live-1 --name decide --input '"approve"'
  temporal workflow result --workflow-id live-1
  ```
- **Pass:** the result shows `"outcome": "completed"` and a `final_answer`.

## Phase 5: Crash recovery (PR-5)

### T5.1 Crash harness

- [ ] Done
- **Depends on:** T4.2
- **Files:** `tests/crash_harness.py`, `tests/test_crash_recovery.py`, `pyproject.toml`
- **Requirements:** FR-9, NFR-8
- **Description:** Build a harness that does these steps:
  1. Start `python -m durable_state_machine_agent.worker` as a subprocess with `TEMPORAL_ADDRESS` set to the test server, a temporary `DSMA_DATA_DIR`, `DSMA_ACTIVITY_TIMEOUT_SECONDS=3`, and `DSMA_CRASH_AT`.
  2. Wait for the marker file, with a 30 s timeout.
  3. Send `SIGKILL` and confirm that the process exited.
  4. Start a second worker without `DSMA_CRASH_AT`.
  5. Always stop both workers on exit.

  Register a `crash` pytest marker. Prove the harness with one case: a crash at `plan/0:before_work` recovers.
- **Acceptance criteria:**
  - The first worker's exit code is `-9`.
  - The run reaches the pause on the second worker.
  - No worker process remains after the test.
- **Verify:**
  ```bash
  pytest tests/test_crash_recovery.py -q -k harness
  pgrep -f durable_state_machine_agent.worker || echo "no leftover workers"
  ```

### T5.2 Crash before work at every step

- [ ] Done
- **Depends on:** T5.1
- **Files:** `tests/test_crash_recovery.py`
- **Requirements:** FR-9, FR-10, AC-11, AC-12
- **Description:** Parametrize over the 8 operation IDs of the two-failure scenario with approval: `plan/0`, `research/1` to `research/3`, `evaluate/1` to `evaluate/3`, and `answer/0`. Crash each one at `before_work`. For `answer/0`, approve before the crash point. Compare each result with an uninterrupted baseline run of the same scenario.
- **Acceptance criteria:**
  - **AC-11:** each `RunResult` equals the baseline in every field except `run_id`.
  - **AC-12:** every operation completed before the crash has `calls` 1, so Temporal reused its recorded result. The crashed operation has `calls` 2. Every operation has `executions` 1.
  - Each case takes under 30 s (gate G5).
- **Verify:**
  ```bash
  pytest tests/test_crash_recovery.py -q -k before_work --durations=0
  ```

### T5.3 Crash after work

- [ ] Done
- **Depends on:** T5.1
- **Files:** `tests/test_crash_recovery.py`
- **Requirements:** FR-10, NFR-5, AC-13
- **Description:** Crash at `after_work` for `research/2` and for `answer/0`.
- **Acceptance criteria:**
  - **AC-13:** the crashed operation ID has `calls` 2 and `executions` 1.
  - The run completes with the baseline result.
- **Verify:**
  ```bash
  pytest tests/test_crash_recovery.py -q -k after_work
  ```

## Phase 6: CLI and MVP completion (PR-6)

### T6.1 CLI

- [ ] Done
- **Depends on:** T4.1
- **Files:** `pkg/cli.py`, `pyproject.toml`
- **Requirements:** FR-1, FR-7, FR-13, NFR-9
- **Description:** Implement `worker`, `start`, `status`, `approve`, `reject`, and `result`, with the output and exit codes in the DESIGN.md contract table. `approve` and `reject` describe the run first. They report a closed run as `run is closed (<status>)` and map `RPCError` to the same refusal. Add the `dsma` console script.
- **Acceptance criteria:** T6.2 covers this task's behavior.
- **Verify:**
  ```bash
  dsma --help
  ```

### T6.2 CLI tests

- [ ] Done
- **Depends on:** T6.1
- **Files:** `tests/test_cli.py`
- **Requirements:** FR-1, FR-7, FR-13, AC-1, AC-10
- **Description:** These are dev server tests. They call the CLI as a subprocess with `TEMPORAL_ADDRESS` set to the test server.
- **Acceptance criteria:**
  - **AC-1:** `dsma start` prints `run_id: ...`, and `dsma status` prints a `step` line within 5 s.
  - **AC-10 (b):** `dsma approve` on a completed run, and on a `retry_limit_reached` run, exits 1 and prints `run is closed`.
  - `dsma result` on an open run exits 3. With `--wait` after an approval, it prints `outcome: completed`.
  - An unknown run ID exits 1 for `status`, `approve`, and `result`.
  - `dsma start --run-id X`, run twice, exits 1 the second time.
- **Verify:**
  ```bash
  pytest tests/test_cli.py -q
  ```

### T6.3 README

- [ ] Done
- **Depends on:** T6.2, T5.2
- **Files:** `README.md`
- **Requirements:** NFR-9, NFR-10, AC-14
- **Description:** Document these topics:
  - Setup.
  - The four scenarios.
  - The approval demo, including a resend after a refusal.
  - The crash demo: `kill -9` on the worker during research, then a restart.
  - The loop limit and its termination condition.
  - The pointer to the design documents.

  Run the crash demo by hand and paste its output into the PR description.
- **Acceptance criteria:**
  - **AC-14:** following the README crash demo on a clean clone completes the run without restarting it.
- **Verify:** Follow the README by hand in a new terminal.

### T6.4 Definition-of-done audit

- [ ] Done
- **Depends on:** T6.3
- **Files:** none
- **Requirements:** AC-17, PRD section 10
- **Description:** Check the PRD definition of done from a fresh clone.
- **Acceptance criteria:**
  - On a fresh clone in a new virtual environment, `pip install -e ".[dev]" -c constraints.txt` and `pytest` pass, crash tests included.
  - CI passes with no secrets configured.
  - Every AC in the DESIGN.md traceability table has a passing test, except AC-14, which is manual.
  - `pyproject.toml` lists only the dependencies that NFR-1 allows.
  - Each check above is ticked in the PR description.
- **Verify:**
  ```bash
  git clone https://github.com/giangbui/durable-state-machine-agent /tmp/dsma-clean && cd /tmp/dsma-clean
  python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]" -c constraints.txt && .venv/bin/pytest -q --durations=5
  ```
