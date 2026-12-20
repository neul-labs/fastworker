"""Tests for fastworker.integration.fastapi."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fastworker.integration.fastapi import FastWorker
from fastworker.tasks.models import TaskPriority, TaskResult, TaskStatus


def test_fastworker_init_and_worker_count():
    app = FastAPI()
    with patch("fastworker.integration.fastapi.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.workers = ["w1", "w2"]
        mock_client_cls.return_value = mock_client

        fw = FastWorker(app, client_kwargs={"timeout": 30})

        mock_client_cls.assert_called_once_with(timeout=30)
        assert fw.client is mock_client
        assert fw.worker_count == 2


def test_fastworker_lifespan_starts_and_stops_client():
    app = FastAPI()
    with patch("fastworker.integration.fastapi.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.start = AsyncMock()
        mock_client.stop = MagicMock()
        mock_client_cls.return_value = mock_client

        FastWorker(app)

        with TestClient(app):
            mock_client.start.assert_awaited_once()
        mock_client.stop.assert_called_once()


def test_fastworker_preserves_existing_lifespan():
    events = []

    @asynccontextmanager
    async def existing_lifespan(app):
        events.append("enter")
        yield {"custom": True}
        events.append("exit")

    app = FastAPI(lifespan=existing_lifespan)
    with patch("fastworker.integration.fastapi.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.start = AsyncMock()
        mock_client.stop = MagicMock()
        mock_client_cls.return_value = mock_client

        FastWorker(app)

        with TestClient(app):
            assert events == ["enter"]
            mock_client.start.assert_awaited_once()
        assert events == ["enter", "exit"]
        mock_client.stop.assert_called_once()


@pytest.mark.asyncio
async def test_fastworker_delay_delegates_to_client():
    app = FastAPI()
    with patch("fastworker.integration.fastapi.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.delay = AsyncMock(return_value="task-123")
        mock_client_cls.return_value = mock_client

        fw = FastWorker(app)
        result = await fw.delay("send_email", "a@b.com", priority=TaskPriority.HIGH)

        assert result == "task-123"
        mock_client.delay.assert_awaited_once_with(
            "send_email",
            "a@b.com",
            priority=TaskPriority.HIGH,
            eta=None,
            countdown=None,
        )


@pytest.mark.asyncio
async def test_fastworker_submit_task_delegates_to_client():
    app = FastAPI()
    with patch("fastworker.integration.fastapi.Client") as mock_client_cls:
        mock_client = MagicMock()
        expected = TaskResult(task_id="task-1", status=TaskStatus.COMPLETED, result=42)
        mock_client.submit_task = AsyncMock(return_value=expected)
        mock_client_cls.return_value = mock_client

        fw = FastWorker(app)
        result = await fw.submit_task("add", args=(20, 22), priority=TaskPriority.NORMAL)

        assert result == expected
        mock_client.submit_task.assert_awaited_once_with(
            "add",
            args=(20, 22),
            kwargs=None,
            priority=TaskPriority.NORMAL,
            eta=None,
            countdown=None,
            timeout=None,
        )


@pytest.mark.asyncio
async def test_fastworker_cancel_and_result_helpers():
    app = FastAPI()
    with patch("fastworker.integration.fastapi.Client") as mock_client_cls:
        mock_client = MagicMock()
        task_res = TaskResult(task_id="t1", status=TaskStatus.COMPLETED, result="ok")
        mock_client.cancel_task = AsyncMock(return_value=True)
        mock_client.get_task_result = AsyncMock(return_value=task_res)
        mock_client.get_result = AsyncMock(return_value="ok")
        mock_client.get_status = AsyncMock(return_value=TaskStatus.COMPLETED)
        mock_client_cls.return_value = mock_client

        fw = FastWorker(app)

        assert await fw.cancel_task("t1") is True
        mock_client.cancel_task.assert_awaited_once_with("t1")

        assert await fw.get_task_result("t1") == task_res
        mock_client.get_task_result.assert_awaited_once_with("t1")

        assert await fw.get_result("t1", timeout=5.0) == "ok"
        mock_client.get_result.assert_awaited_once_with("t1", timeout=5.0)

        assert await fw.get_status("t1") == TaskStatus.COMPLETED
        mock_client.get_status.assert_awaited_once_with("t1")
