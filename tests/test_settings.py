from pathlib import Path

import pytest

from durable_state_machine_agent.settings import Settings


def test_empty_environment_gives_documented_defaults():
    settings = Settings.from_env({})

    assert settings.temporal_address == "localhost:7233"
    assert settings.task_queue == "durable-research"
    assert settings.data_dir == Path(".data")
    assert settings.activity_timeout_seconds == 10.0
    assert settings.crash_at is None
    assert settings.ledger_dir == Path(".data") / "ledger"


@pytest.mark.parametrize(
    ("variable", "value", "field", "expected"),
    [
        ("TEMPORAL_ADDRESS", "temporal:7233", "temporal_address", "temporal:7233"),
        ("DSMA_TASK_QUEUE", "q-test", "task_queue", "q-test"),
        ("DSMA_DATA_DIR", "/tmp/dsma", "data_dir", Path("/tmp/dsma")),
        ("DSMA_ACTIVITY_TIMEOUT_SECONDS", "2.5", "activity_timeout_seconds", 2.5),
        ("DSMA_CRASH_AT", "e/plan/0:before_work", "crash_at", "e/plan/0:before_work"),
    ],
)
def test_each_variable_overrides_its_field(variable, value, field, expected):
    settings = Settings.from_env({variable: value})

    assert getattr(settings, field) == expected


def test_ledger_dir_follows_data_dir():
    assert Settings.from_env({"DSMA_DATA_DIR": "/tmp/dsma"}).ledger_dir == Path("/tmp/dsma/ledger")
