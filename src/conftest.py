"""Cross-module test isolation for Auto-GUI."""
import asyncio

import pytest


@pytest.fixture
def event_loop_policy():
    """Give each module the policy pytest-asyncio expects.

    Synchronous AnyIO and Playwright helpers install a default loop. Without a
    fresh module policy, that loop leaks into the next async test and makes
    pytest-asyncio call Runner.run from an already-running loop.
    """
    policy = asyncio.DefaultEventLoopPolicy()
    asyncio.set_event_loop_policy(policy)
    return policy
