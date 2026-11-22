"""Cross-module test isolation for Auto-GUI."""
import asyncio

import pytest


@pytest.fixture(autouse=True)
def isolated_asyncio_policy():
    """Do not leak a sync helper's running loop into the next async test.

    AnyIO and Playwright install a default loop. pytest-asyncio needs a fresh
    policy for each test: module-scoped policies are restored during teardown.
    """
    policy = asyncio.DefaultEventLoopPolicy()
    asyncio.set_event_loop_policy(policy)
    yield
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = None
    if loop is not None and not loop.is_running():
        loop.close()
    asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
