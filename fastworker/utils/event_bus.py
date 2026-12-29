"""Event bus for state transition events."""

import asyncio
import logging
import threading
from collections.abc import Callable
from typing import Optional

logger = logging.getLogger(__name__)


class EventBus:
    """Simple pub/sub event bus for asyncio and cross-thread subscribers.

    Publishers call :meth:`emit`. Async subscribers iterate over
    :meth:`subscribe`, which yields events as they arrive. Subscribers on
    other threads can register a thread-safe callback with
    :meth:`add_listener` and unregister it with :meth:`remove_listener`.
    """

    def __init__(self, maxsize: int = 0):
        self._queues: list[asyncio.Queue] = []
        self._listeners: list[Callable[[dict], None]] = []
        self._lock = threading.Lock()
        self._maxsize = maxsize

    def add_listener(self, callback: Callable[[dict], None]) -> None:
        """Register a thread-safe synchronous callback for emitted events."""
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[dict], None]) -> None:
        """Unregister a previously registered callback."""
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    async def emit(self, event_name: str, data: Optional[dict] = None) -> None:
        """Publish an event to all subscribers."""
        event = {"name": event_name, "data": data or {}}
        with self._lock:
            queues = list(self._queues)
            listeners = list(self._listeners)

        dead_queues = []
        for q in queues:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                logger.debug(f"EventBus queue full, dropping event: {event_name}")
            except Exception:
                dead_queues.append(q)

        dead_listeners = []
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                logger.exception("EventBus listener failed for event: %s", event_name)
                dead_listeners.append(listener)

        if dead_queues or dead_listeners:
            with self._lock:
                for q in dead_queues:
                    if q in self._queues:
                        self._queues.remove(q)
                for listener in dead_listeners:
                    if listener in self._listeners:
                        self._listeners.remove(listener)

    async def subscribe(self):
        """Async generator that yields events as they arrive."""
        q: asyncio.Queue = asyncio.Queue(maxsize=self._maxsize)
        with self._lock:
            self._queues.append(q)
        try:
            while True:
                event = await q.get()
                yield event
        finally:
            with self._lock:
                if q in self._queues:
                    self._queues.remove(q)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._queues) + len(self._listeners)
