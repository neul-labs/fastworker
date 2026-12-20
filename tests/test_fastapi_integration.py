"""Tests for the FastAPI integration."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from fastworker.integration.fastapi import FastWorker
from fastworker.tasks.models import TaskPriority, TaskResult, TaskStatus


@pytest.mark.parametrize("has_lifespan", [False, True])
def test_lifespan_manages_client(has_lifespan):
    """The client lifecycle wraps both custom and absent lifespan contexts."""
    events = []

    if has_lifespan:

        @asynccontextmanager
        async def lifespan(app):
            events.append("lifespan.start")
            yield {"lifespan": "preserved"}
            events.append("lifespan.stop")

        app = FastAPI(lifespan=lifespan)
    else:
        app = FastAPI()
        app.router.lifespan_context = None

    @app.get("/")
    async def root(request: Request):
        return {"lifespan": request.state.lifespan}

    with patch("fastworker.integration.fastapi.Client") as client_cls:
        client = client_cls.return_value
        client.start = AsyncMock(side_effect=lambda: events.append("client.start"))
        client.stop = Mock(side_effect=lambda: events.append("client.stop"))

        FastWorker(app)

        with TestClient(app) as test_client:
            client.start.assert_awaited_once_with()
            client.stop.assert_not_called()

            if has_lifespan:
                response = test_client.get("/")
                assert response.json() == {"lifespan": "preserved"}

        client.stop.assert_called_once_with()

    expected = ["client.start", "client.stop"]
    if has_lifespan:
        expected = ["lifespan.start", *expected, "lifespan.stop"]
    assert events == expected


@pytest.mark.asyncio
async def test_task_methods_forward_to_client():
    """Task submission helpers pass arguments to the underlying client."""
    app = FastAPI()
    eta = object()
    task_result = TaskResult(task_id="task-id", status=TaskStatus.SUCCESS)

    with patch("fastworker.integration.fastapi.Client") as client_cls:
        client = client_cls.return_value
        client.delay = AsyncMock(return_value="task-id")
        client.submit_task = AsyncMock(return_value=task_result)
        client.delay_with_callback = AsyncMock(return_value="callback-task-id")
        client.submit_batch = AsyncMock(return_value=["batch-task-id"])
        client.cancel_task = AsyncMock(return_value=True)
        client.get_task_result = AsyncMock(return_value=task_result)
        client.get_result = Mock(return_value=task_result)
        client.get_status = Mock(return_value=TaskStatus.SUCCESS)

        worker = FastWorker(app)

        assert (
            await worker.delay(
                "task",
                1,
                2,
                priority=TaskPriority.HIGH,
                eta=eta,
                countdown=5,
                option="value",
            )
            == "task-id"
        )
        client.delay.assert_awaited_once_with(
            "task",
            1,
            2,
            priority=TaskPriority.HIGH,
            eta=eta,
            countdown=5,
            option="value",
        )

        assert (
            await worker.submit_task(
                "task",
                args=(1, 2),
                kwargs={"option": "value"},
                priority=TaskPriority.HIGH,
                eta=eta,
                countdown=5,
            )
            == task_result
        )
        client.submit_task.assert_awaited_once_with(
            "task",
            args=(1, 2),
            kwargs={"option": "value"},
            priority=TaskPriority.HIGH,
            eta=eta,
            countdown=5,
        )

        assert (
            await worker.delay_with_callback(
                "task",
                "http://callback",
                1,
                callback_data={"key": "value"},
                priority=TaskPriority.HIGH,
                eta=eta,
                countdown=5,
                option="value",
            )
            == "callback-task-id"
        )
        client.delay_with_callback.assert_awaited_once_with(
            "task",
            "http://callback",
            1,
            callback_data={"key": "value"},
            priority=TaskPriority.HIGH,
            eta=eta,
            countdown=5,
            option="value",
        )

        tasks = [{"task_name": "task", "args": (1,)}]
        assert await worker.submit_batch(tasks, default_priority=TaskPriority.HIGH) == [
            "batch-task-id"
        ]
        client.submit_batch.assert_awaited_once_with(
            tasks,
            default_priority=TaskPriority.HIGH,
        )

        assert await worker.cancel_task("task-id")
        client.cancel_task.assert_awaited_once_with("task-id")

        assert await worker.get_task_result("task-id") == task_result
        client.get_task_result.assert_awaited_once_with("task-id")


def test_result_helpers_forward_to_client():
    """Local result helpers pass the task ID to the underlying client."""
    task_result = TaskResult(task_id="task-id", status=TaskStatus.SUCCESS)

    with patch("fastworker.integration.fastapi.Client") as client_cls:
        client = client_cls.return_value
        client.get_result = Mock(return_value=task_result)
        client.get_status = Mock(return_value=TaskStatus.SUCCESS)

        worker = FastWorker(FastAPI())

        assert worker.get_result("task-id") == task_result
        client.get_result.assert_called_once_with("task-id")

        assert worker.get_status("task-id") == TaskStatus.SUCCESS
        client.get_status.assert_called_once_with("task-id")


def test_worker_count():
    """Worker count reflects the client's discovered workers."""
    with patch("fastworker.integration.fastapi.Client") as client_cls:
        client = client_cls.return_value
        client.workers = {
            ("worker-1", "tcp://127.0.0.1:5555"),
            ("worker-2", "tcp://127.0.0.1:5556"),
        }

        worker = FastWorker(FastAPI())

        assert worker.worker_count == 2
