"""Tests for the Management GUI server."""

from collections import OrderedDict
from unittest.mock import MagicMock


class FakeHandler:
    """Minimal fake for ManagementRequestHandler to test endpoint dispatch."""

    def __init__(self, control_plane):
        self.control_plane = control_plane
        self._status = 200
        self._response_data = None
        self._headers = {}

    def send_response(self, code):
        self._status = code

    def send_header(self, key, value):
        self._headers[key] = value

    def end_headers(self):
        pass

    def send_json_response(self, data, status=200):
        self._status = status
        self._response_data = data

    def send_error_response(self, message, status=500):
        self._status = status
        self._response_data = {"error": message}

    def _handle_status(self):
        cp = self.control_plane
        self.send_json_response(
            {
                "worker_id": cp.worker_id,
                "active_workers": 1,
                "queued_tasks": 0,
                "active_tasks": 0,
                "cached_results": 0,
                "uptime_seconds": None,
            }
        )

    def _handle_workers(self):
        cp = self.control_plane
        self.send_json_response(
            {
                "total_workers": 1,
                "workers": [{"id": cp.worker_id, "address": cp.base_address, "status": "active"}],
            }
        )

    def _handle_tasks(self):
        self.send_json_response(
            {
                "tasks": [],
                "total": 0,
                "limit": 50,
                "offset": 0,
            }
        )

    def _handle_cache_stats(self):
        self.send_json_response(
            {
                "max_size": 10000,
                "current_size": 0,
                "ttl_seconds": 3600,
            }
        )

    def _handle_queue_stats(self):
        self.send_json_response(
            {
                "queues": {
                    "critical": {"size": 0, "next_tasks": []},
                    "high": {"size": 0, "next_tasks": []},
                    "normal": {"size": 0, "next_tasks": []},
                    "low": {"size": 0, "next_tasks": []},
                }
            }
        )

    def _handle_registered_tasks(self):
        self.send_json_response({"tasks": []})


class MockControlPlane:
    worker_id = "test-cp"
    base_address = "tcp://127.0.0.1:5555"
    result_cache = OrderedDict()
    result_cache_max_size = 10000
    result_cache_ttl_seconds = 3600
    subworkers = {}
    task_queue = {}
    task_registry = MagicMock()


def test_status_endpoint():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h._handle_status()
    assert h._status == 200
    assert h._response_data["worker_id"] == "test-cp"


def test_workers_endpoint():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h._handle_workers()
    assert h._status == 200
    assert h._response_data["total_workers"] == 1


def test_tasks_endpoint():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h._handle_tasks()
    assert h._status == 200
    assert h._response_data["total"] == 0


def test_cache_stats_endpoint():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h._handle_cache_stats()
    assert h._status == 200
    assert h._response_data["max_size"] == 10000


def test_queue_stats_endpoint():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h._handle_queue_stats()
    assert h._status == 200
    assert "critical" in h._response_data["queues"]


def test_registered_tasks_endpoint():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h._handle_registered_tasks()
    assert h._status == 200
    assert h._response_data["tasks"] == []


def test_send_error_response():
    cp = MockControlPlane()
    h = FakeHandler(cp)
    h.send_error_response("something broke", 503)
    assert h._status == 503
    assert h._response_data["error"] == "something broke"


def _cancel_handler(control_plane):
    """A real ManagementRequestHandler with its responses captured."""
    from fastworker.gui.server import ManagementRequestHandler

    handler = ManagementRequestHandler.__new__(ManagementRequestHandler)
    handler.control_plane = control_plane
    responses = []
    handler._send_json_response = lambda data, status=200: responses.append((status, data))
    handler._send_error_response = lambda message, status=400: responses.append(
        (status, {"error": message})
    )
    return handler, responses


def test_cancel_endpoint_runs_on_control_plane_loop():
    """The GUI cancel handler must await _handle_cancel on the CP loop.

    Regression test: the handler used to call the async _handle_cancel
    directly from the HTTP thread, so it always reported success and
    nothing was cancelled.
    """
    import asyncio
    import gc
    import threading
    import warnings

    from fastworker.tasks.models import Task, TaskPriority
    from fastworker.workers.control_plane import ControlPlaneWorker

    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    try:
        cp = ControlPlaneWorker(gui_enabled=False)
        cp._loop = loop
        task = Task(name="add", args=(2, 3))
        cp.task_queue[TaskPriority.NORMAL].append(task)

        handler, responses = _cancel_handler(cp)
        # Collect coroutines leaked by earlier tests first, so only this
        # handler's own warnings are recorded below.
        gc.collect()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            handler._handle_cancel(task.id)
            handler._handle_cancel("no-such-task")
            gc.collect()
        assert not [
            w
            for w in caught
            if "never awaited" in str(w.message) and "_handle_cancel" in str(w.message)
        ]
    finally:
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5)
        loop.close()

    assert responses[0] == (200, {"task_id": task.id, "cancelled": True})
    assert len(cp.task_queue[TaskPriority.NORMAL]) == 0
    assert responses[1][0] == 404


def test_cancel_endpoint_without_control_plane_loop():
    """No running control plane loop means 503, not a fake success."""
    from fastworker.workers.control_plane import ControlPlaneWorker

    cp = ControlPlaneWorker(gui_enabled=False)
    handler, responses = _cancel_handler(cp)
    handler._handle_cancel("some-task")
    assert responses[0][0] == 503


def test_sse_delivers_events_across_threads():
    """SSE clients on another thread receive events emitted on the main loop promptly."""
    import asyncio
    import http.client
    import json
    import threading
    import time

    from fastworker.gui.server import ManagementServer
    from fastworker.utils.event_bus import EventBus

    event_bus = EventBus()
    server = ManagementServer(
        control_plane=MockControlPlane(),
        host="127.0.0.1",
        port=0,
        event_bus=event_bus,
    )
    server.start()
    port = server.server.server_address[1]
    assert event_bus.subscriber_count() == 1

    connected = threading.Event()
    received: list[tuple[str, dict]] = []
    errors: list[BaseException] = []

    def read_sse():
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            conn.request("GET", "/api/events")
            resp = conn.getresponse()
            assert resp.status == 200
            connected.set()

            event_name = None
            while len(received) < 3:
                raw_line = resp.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8").strip()
                if line.startswith("event: "):
                    event_name = line[len("event: ") :]
                elif line.startswith("data: "):
                    payload = json.loads(line[len("data: ") :])
                    received.append((event_name, payload))
                    event_name = None
        except BaseException as exc:
            errors.append(exc)
            connected.set()
        finally:
            conn.close()

    client_thread = threading.Thread(target=read_sse, daemon=True)
    client_thread.start()

    expected = [
        ("task.queued", {"task_id": "t1", "seq": 1}),
        ("task.started", {"task_id": "t1", "seq": 2}),
        ("task.success", {"task_id": "t1", "seq": 3}),
    ]

    try:
        assert connected.wait(timeout=2), "SSE client did not connect in time"

        async def emit_all():
            for name, data in expected:
                await event_bus.emit(name, data)

        start = time.monotonic()
        asyncio.run(emit_all())
        client_thread.join(timeout=1)
        elapsed = time.monotonic() - start
    finally:
        server.stop()

    assert not errors, f"SSE client raised: {errors}"
    assert not client_thread.is_alive(), "SSE client did not receive all events within 1s"
    assert elapsed < 1.0
    assert received == expected
    assert event_bus.subscriber_count() == 0
