"""The Temporal worker that runs the research workflow and its activities."""

import asyncio
import logging
from contextlib import suppress
from datetime import timedelta

from langgraph.errors import GraphRecursionError
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.langgraph import LangGraphPlugin
from temporalio.worker import Worker

from .graph import build_graph
from .ledger import Ledger
from .settings import Settings
from .workflow import ResearchWorkflow

logger = logging.getLogger(__name__)


def build_worker(client: Client, settings: Settings, ledger: Ledger) -> Worker:
    activity_options = {
        "start_to_close_timeout": timedelta(seconds=settings.activity_timeout_seconds),
        "retry_policy": RetryPolicy(
            initial_interval=timedelta(seconds=1),
            backoff_coefficient=2.0,
            maximum_interval=timedelta(seconds=10),
            maximum_attempts=5,
        ),
    }
    # The plugin changes the graph it registers, so each worker builds its own.
    plugin = LangGraphPlugin(graphs={"research": build_graph(ledger, activity_options)})
    return Worker(
        client,
        task_queue=settings.task_queue,
        workflows=[ResearchWorkflow],
        plugins=[plugin],
        # Without this, the error fails the workflow task, which retries forever.
        workflow_failure_exception_types=[GraphRecursionError],
    )


def run_worker() -> None:
    """Run a worker from the environment settings until Ctrl+C."""
    logging.basicConfig(level=logging.INFO)
    with suppress(KeyboardInterrupt):
        asyncio.run(_serve(Settings.from_env()))


async def _serve(settings: Settings) -> None:
    client = await Client.connect(settings.temporal_address)
    worker = build_worker(client, settings, Ledger(settings.ledger_dir, settings.crash_at))
    logger.info("Worker started: %s on %s", settings.task_queue, settings.temporal_address)
    await worker.run()


if __name__ == "__main__":
    run_worker()
