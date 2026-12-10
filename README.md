# Durable State Machine Agent

A small, reproducible educational example of a durable research agent built with LangGraph and Temporal.

The project demonstrates graph-based control flow, bounded iteration, durable checkpoints, crash recovery, human approval, and separation of orchestration from external side effects.

## Requirements

- Python 3.12

## Project status

This repository contains the initial project structure and documentation only. Application logic is not implemented yet.

## Structure

- `constitution.md` — engineering principles for the example.
- `src/durable_state_machine_agent/` — application package.
- `tests/` — automated tests.

## Development

Create a virtual environment, install the project, and run tests:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

External services are expected to be mocked in the initial implementation.
