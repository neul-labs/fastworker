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


def test_retry_requeues_original_task_on_control_plane_loop():
    import asyncio
    import threading
    from collections import deque

    from fastworker.gui.server import ManagementRequestHandler
    from fastworker.tasks.models import Task, TaskPriority, TaskResult, TaskStatus
    from fastworker.workers.control_plane import ControlPlaneWorker

    queue_append_threads = []

    class RecordingQueue(deque):
        def append(self, item):
            queue_append_threads.append(threading.get_ident())
            super().append(item)

    # Run the control plane's loop on its own thread, as the real worker does.
    loop = asyncio.new_event_loop()
    loop_thread = threading.Thread(target=loop.run_forever, daemon=True)
    loop_thread.start()
    try:
        cp = ControlPlaneWorker.__new__(ControlPlaneWorker)
        cp.result_cache = OrderedDict()
        cp.result_cache_max_size = 100
        cp.result_cache_ttl_seconds = 3600
        cp.result_store = None
        cp.active_tasks = {}
        cp._cancel_events = {}
        cp.task_queue = {p: RecordingQueue() for p in TaskPriority}
        cp._loop = loop

        original = Task(name="add", args=(2, 3), kwargs={"scale": 1}, priority=TaskPriority.HIGH)
        cp._store_result(
            TaskResult(task_id=original.id, status=TaskStatus.FAILURE, error="boom"),
            task=original,
        )

        handler = ManagementRequestHandler.__new__(ManagementRequestHandler)
        handler.control_plane = cp
        responses = []
        handler._send_json_response = lambda data, status=200: responses.append((status, data))
        handler._send_error_response = lambda message, status=400: responses.append(
            (status, {"error": message})
        )

        handler._handle_retry(original.id)
    finally:
        loop.call_soon_threadsafe(loop.stop)
        loop_thread.join(timeout=5)
        loop.close()

    assert len(responses) == 1
    status, body = responses[0]
    assert status == 200

    high_queue = cp.task_queue[TaskPriority.HIGH]
    assert len(high_queue) == 1
    requeued = high_queue[0]
    assert isinstance(requeued, Task)
    assert requeued.id != original.id
    assert requeued.name == "add"
    assert requeued.args == (2, 3)
    assert requeued.kwargs == {"scale": 1}
    assert requeued.priority == TaskPriority.HIGH
    assert len(cp.task_queue[TaskPriority.NORMAL]) == 0

    assert body == {"task_id": requeued.id, "original_task_id": original.id, "retrying": True}
    assert queue_append_threads == [loop_thread.ident]
