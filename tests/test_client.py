"""Test cases for FastWorker Client."""

import asyncio
from unittest.mock import patch

import pytest

from fastworker.clients.client import Client
from fastworker.tasks.models import Task, TaskPriority, TaskStatus


@pytest.mark.asyncio
async def test_client_initialization():
    """Test client initialization."""
    client = Client()
    assert client.discovery_address == "tcp://127.0.0.1:5550"
    assert client.timeout == 30
    assert client.retries == 3
    assert not client.running
    assert len(client.workers) == 0


@pytest.mark.asyncio
async def test_client_start():
    """Test client start functionality."""
    with patch.object(Client, "_listen_for_workers") as mock_listen:
        client = Client()
        await client.start()

        assert client.running
        mock_listen.assert_called_once()


@pytest.mark.asyncio
async def test_client_stop():
    """Test client stop functionality."""
    client = Client()
    await client.start()
    client.stop()

    assert not client.running


@pytest.mark.asyncio
async def test_worker_discovery():
    """Test worker discovery functionality."""
    client = Client()

    # Simulate receiving worker announcement
    client.workers.add(("worker1", "tcp://127.0.0.1:5555"))

    assert len(client.workers) == 1
    assert ("worker1", "tcp://127.0.0.1:5555") in client.workers


@pytest.mark.asyncio
async def test_submit_task_no_workers():
    """Test submitting task when no workers are available - task is queued."""
    client = Client()
    # Don't start client - it would try to connect to discovery

    # Manually set running flag and empty workers
    client.running = True
    client.workers = set()

    # When no workers are available, task is queued and returned with PENDING status
    result = await client.submit_task("test_task", (), {}, TaskPriority.NORMAL)

    # Task should be pending (queued) when no workers are available
    assert result.status == TaskStatus.PENDING
    # The task should be in the pending tasks queue
    assert len(client.pending_tasks) == 1


@pytest.mark.asyncio
async def test_delay_method():
    """Test delay method interface."""
    client = Client()
    client.running = True
    client.workers.add(("worker1", "tcp://127.0.0.1:5555"))

    # delay() returns a task ID (string), not a TaskResult
    # It creates the task and submits it in the background
    task_id = await client.delay("test_task", "arg1", "arg2", priority=TaskPriority.HIGH)

    # task_id should be a non-empty string
    assert isinstance(task_id, str)
    assert len(task_id) > 0

    # The result should be stored in task_results with PENDING status
    assert task_id in client.task_results
    result = client.task_results[task_id]
    assert result.status == TaskStatus.PENDING


@pytest.mark.asyncio
async def test_custom_client_settings():
    """Test client with custom settings."""
    client = Client(discovery_address="tcp://127.0.0.1:6000", timeout=60, retries=5)

    assert client.discovery_address == "tcp://127.0.0.1:6000"
    assert client.timeout == 60
    assert client.retries == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["delay", "delay_with_callback", "pending"])
async def test_background_submissions_are_referenced_until_done(method):
    """asyncio keeps only weak references to tasks, so the client must hold them."""
    client = Client()
    release = asyncio.Event()

    async def submit(task):
        await release.wait()

    client._submit_task_internal = submit
    if method == "delay":
        await client.delay("test_task")
    elif method == "delay_with_callback":
        await client.delay_with_callback("test_task", "tcp://127.0.0.1:6000")
    else:
        client.running = True
        client.workers.add(("worker1", "tcp://127.0.0.1:5555"))
        client.pending_tasks.append(Task(name="test_task"))
        processor = asyncio.create_task(client._process_pending_tasks())
        await asyncio.sleep(0.05)
        processor.cancel()

    (submission,) = client._submission_tasks
    assert not submission.done()
    release.set()
    await submission
    await asyncio.sleep(0)
    assert not client._submission_tasks


@pytest.mark.asyncio
async def test_stop_cancels_the_discovery_listener():
    client = Client()
    with patch("fastworker.clients.client.BusPattern.recv", new=asyncio.Event().wait):
        await client.start()
        listener = client._listener_task
        assert not listener.done()
        client.stop()
        await asyncio.wait([listener], timeout=1)
    assert listener.cancelled()


class _FakeBus:
    """A discovery bus that announces one worker after `delay` seconds, or never."""

    def __init__(self, delay=None):
        self.delay = delay

    async def start(self):
        pass

    async def recv(self):
        if self.delay is None:
            await asyncio.Event().wait()
        await asyncio.sleep(self.delay)
        self.delay = None
        return b"WORKER_ANNOUNCE:control-plane:tcp://127.0.0.1:5555"

    def close(self):
        pass


async def _time_start(client, *args):
    begin = asyncio.get_running_loop().time()
    try:
        await client.start(*args)
        return asyncio.get_running_loop().time() - begin
    finally:
        client.stop()


@pytest.mark.asyncio
async def test_start_returns_when_the_first_worker_is_found():
    client = Client()
    client.discovery_bus = _FakeBus(delay=0.05)
    assert await _time_start(client) < 1.0
    assert client.workers == {("control-plane", "tcp://127.0.0.1:5555")}


@pytest.mark.asyncio
async def test_start_stops_waiting_after_the_given_time():
    client = Client()
    client.discovery_bus = _FakeBus()
    assert 0.09 <= await _time_start(client, 0.1) < 1.0
    assert not client.workers


@pytest.mark.asyncio
async def test_start_with_zero_does_not_wait():
    client = Client()
    client.discovery_bus = _FakeBus()
    assert await _time_start(client, 0) < 0.09


@pytest.mark.asyncio
async def test_discovery_timeout_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("FASTWORKER_DISCOVERY_TIMEOUT", "0.1")
    client = Client()
    client.discovery_bus = _FakeBus()
    assert 0.09 <= await _time_start(client) < 1.0
