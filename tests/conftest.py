import pytest
from temporalio.testing import WorkflowEnvironment


@pytest.fixture(scope="session")
async def temporal_env():
    """A local Temporal dev server shared by every test in the session."""
    async with await WorkflowEnvironment.start_local() as env:
        yield env
