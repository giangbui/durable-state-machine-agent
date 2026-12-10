"""Process settings from environment variables. Read by the CLI and the worker, never by workflow code."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    temporal_address: str = "localhost:7233"
    task_queue: str = "durable-research"
    data_dir: Path = Path(".data")
    activity_timeout_seconds: float = 10.0
    crash_at: str | None = None

    @property
    def ledger_dir(self) -> Path:
        return self.data_dir / "ledger"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        defaults = cls()
        return cls(
            temporal_address=env.get("TEMPORAL_ADDRESS", defaults.temporal_address),
            task_queue=env.get("DSMA_TASK_QUEUE", defaults.task_queue),
            data_dir=Path(env.get("DSMA_DATA_DIR", defaults.data_dir)),
            activity_timeout_seconds=float(
                env.get("DSMA_ACTIVITY_TIMEOUT_SECONDS", defaults.activity_timeout_seconds)
            ),
            crash_at=env.get("DSMA_CRASH_AT") or None,
        )
