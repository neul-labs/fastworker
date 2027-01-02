"""Tests for EventBus pub/sub and thread-safe listeners."""

import asyncio

import pytest

from fastworker.utils.event_bus import EventBus


@pytest.mark.asyncio
async def test_listeners_receive_events_alongside_async_subscribers():
    bus = EventBus()
    received_sync = []

    def listener(event):
        received_sync.append(event)

    bus.add_listener(listener)
    bus.add_listener(listener)  # idempotent
    assert bus.subscriber_count() == 1

    stream = bus.subscribe()
    next_event = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    assert bus.subscriber_count() == 2

    await bus.emit("task.started", {"task_id": "abc"})

    async_event = await asyncio.wait_for(next_event, timeout=1)
    assert async_event == {"name": "task.started", "data": {"task_id": "abc"}}
    assert received_sync == [{"name": "task.started", "data": {"task_id": "abc"}}]

    await stream.aclose()
    bus.remove_listener(listener)
    bus.remove_listener(listener)  # idempotent
    assert bus.subscriber_count() == 0


@pytest.mark.asyncio
async def test_failing_listener_is_removed_without_blocking_others():
    bus = EventBus()
    received = []

    def bad_listener(_event):
        raise RuntimeError("boom")

    def good_listener(event):
        received.append(event)

    bus.add_listener(bad_listener)
    bus.add_listener(good_listener)

    await bus.emit("task.queued", {"task_id": "1"})
    await bus.emit("task.started", {"task_id": "1"})

    assert len(received) == 2
    assert bus.subscriber_count() == 1
