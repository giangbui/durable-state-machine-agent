"""File-backed mock ledger. The only module that writes files.

Layout under root:
  results/<quoted op_id>.json  stored result, created once by hard link
  calls.log                    one JSON line per perform() call
  executions.log               one JSON line per work() start
  crash-point.reached          written by a blocking crash_at hook
"""

import json
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

PHASES = ("before_work", "after_work", "raise_once", "raise_always")
MARKER = "crash-point.reached"


class InjectedFault(RuntimeError):
    """A test-only fault. Activities retry it."""


class Ledger:
    def __init__(self, root: Path, crash_at: str | None = None) -> None:
        self.root = Path(root)
        self._results = self.root / "results"
        self._results.mkdir(parents=True, exist_ok=True)
        self._crash_at = crash_at
        self._crash_op, self._crash_phase = None, None
        if crash_at is not None:
            op_id, _, phase = crash_at.rpartition(":")
            if not op_id or phase not in PHASES:
                raise ValueError(f"crash_at must be '<op_id>:<phase>' with phase in {PHASES}: {crash_at!r}")
            self._crash_op, self._crash_phase = op_id, phase

    def perform(self, op_id: str, work: Callable[[], dict]) -> dict:
        self._append("calls.log", op_id)
        final = self._results / f"{quote(op_id, safe='')}.json"
        if final.exists():
            return json.loads(final.read_text())

        hook = self._crash_phase if op_id == self._crash_op else None
        if hook == "before_work":
            self._block()
        if hook == "raise_always":
            raise InjectedFault(self._crash_at)

        self._append("executions.log", op_id)
        self._store_if_absent(final, work())
        result = json.loads(final.read_text())

        if hook == "after_work":
            self._block()
        if hook == "raise_once" and self.calls(op_id) == 1:
            raise InjectedFault(self._crash_at)
        return result

    def calls(self, op_id: str) -> int:
        return self._count("calls.log", op_id)

    def executions(self, op_id: str) -> int:
        return self._count("executions.log", op_id)

    def _append(self, name: str, op_id: str) -> None:
        line = (json.dumps({"op_id": op_id}) + "\n").encode()
        with open(self.root / name, "ab", buffering=0) as log:
            log.write(line)

    def _count(self, name: str, op_id: str) -> int:
        try:
            lines = (self.root / name).read_text().splitlines()
        except FileNotFoundError:
            return 0
        return sum(json.loads(line)["op_id"] == op_id for line in lines)

    def _store_if_absent(self, final: Path, result: dict) -> None:
        fd, tmp = tempfile.mkstemp(dir=self._results, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(result, file)
                file.flush()
                os.fsync(file.fileno())
            try:
                os.link(tmp, final)
            except FileExistsError:
                pass
        finally:
            os.unlink(tmp)

    def _block(self) -> None:
        (self.root / MARKER).write_text(self._crash_at)
        threading.Event().wait()  # Blocks until the test kills the process.
