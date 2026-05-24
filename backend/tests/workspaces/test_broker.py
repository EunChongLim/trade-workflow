"""WorkspaceBroker — in-process pub/sub (ADR 0007 결정 5번)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from swing_trader.workspaces import WorkspaceBroker, WorkspaceEvent


def _event(namespace: str = "claude", name: str = "h1") -> WorkspaceEvent:
    return WorkspaceEvent(
        type="workspace_upserted",
        namespace=namespace,
        name=name,
        updated_at=datetime.now(timezone.utc),
    )


def test_publish_delivers_to_matching_prefix_subscriber():
    async def run() -> None:
        broker = WorkspaceBroker()
        q_claude = broker.subscribe("claude")
        q_user = broker.subscribe("user")

        event = _event(namespace="claude", name="h1")
        broker.publish(event)

        received = await asyncio.wait_for(q_claude.get(), timeout=1.0)
        assert received == event
        assert q_user.empty()

    asyncio.run(run())


def test_unsubscribe_stops_delivery():
    async def run() -> None:
        broker = WorkspaceBroker()
        q = broker.subscribe("claude")
        broker.unsubscribe(q)

        broker.publish(_event())

        # 짧게 대기 후 빈 큐 확인 (timeout으로 누락 검증)
        try:
            await asyncio.wait_for(q.get(), timeout=0.05)
            raise AssertionError("queue should be empty after unsubscribe")
        except TimeoutError:
            pass

    asyncio.run(run())


def test_multiple_subscribers_same_prefix_all_receive():
    async def run() -> None:
        broker = WorkspaceBroker()
        q1 = broker.subscribe("claude")
        q2 = broker.subscribe("claude")

        event = _event()
        broker.publish(event)

        assert await asyncio.wait_for(q1.get(), timeout=1.0) == event
        assert await asyncio.wait_for(q2.get(), timeout=1.0) == event

    asyncio.run(run())
