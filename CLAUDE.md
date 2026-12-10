# Durable State Machine Agent

An educational research agent: a LangGraph `StateGraph` runs durably inside a Temporal workflow through the official `temporalio-langgraph` plugin. All external calls are deterministic mocks, so no API keys are needed.

## Documents

- [docs/PRD.md](docs/PRD.md): requirements (FR, NFR, AC IDs).
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, durability, and failure recovery.
- [docs/DESIGN.md](docs/DESIGN.md): state schema, interfaces, policies, and test traceability.
- [docs/PLAN.md](docs/PLAN.md) and [docs/TASKS.md](docs/TASKS.md): the six-PR implementation plan and its task checklist.
- [constitution.md](constitution.md): engineering rules. Read it before you change code.

## Setup

Use Python 3.12. Install with the constraints file, so that you get the versions that CI tests:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]" -c constraints.txt
```

`pyproject.toml` holds compatible version ranges. `constraints.txt` holds one tested resolution of them. To upgrade, install without `-c`, run `pytest tests/test_smoke.py`, and then regenerate the file in the same commit:

```bash
.venv/bin/pip freeze --exclude-editable > constraints.txt
```

## Temporal

Install the Temporal CLI. On Linux x86_64:

```bash
curl -sSfL -o temporal.tar.gz "https://temporal.download/cli/archive/latest?platform=linux&arch=amd64"
tar -xzf temporal.tar.gz temporal && install -m 0755 temporal ~/.local/bin/temporal
temporal --version
```

For other platforms, see the [Temporal CLI install guide](https://docs.temporal.io/cli#install).

Run a local server that keeps its data across restarts. The directory must exist first:

```bash
mkdir -p .data
temporal server start-dev --db-filename .data/temporal.db
```

The server listens on `localhost:7233`, and the web UI runs at <http://localhost:8233>. `.data/` also holds the mock ledger, and git ignores it.

Tests do not use this server. `WorkflowEnvironment` starts its own servers, and it downloads their binaries to the temp directory on the first run.

## Tests

```bash
.venv/bin/pytest                    # all tests
.venv/bin/pytest tests/test_smoke.py  # plugin smoke test on a real dev server
.venv/bin/pytest -m "not crash"     # skip the crash-recovery tests (added in PR-5)
```
