import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import llm  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_llm_client():
    """Each test uses asyncio.run (a new event loop); the shared client and
    semaphore must not be reused across loops."""
    llm._client = None
    llm._sem = asyncio.Semaphore(llm.MAX_CONCURRENCY)
    yield
    llm._client = None
