"""Test cases for FastWorker CLI."""

import asyncio
import io
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from fastworker.cli import (
    cancel_task,
    check_health,
    get_task_status,
    list_tasks,
    load_tasks,
    main,
    start_worker,
    submit_task,
)
from fastworker.patterns.nng_patterns import ReqRepPattern
from fastworker.tasks.models import TaskResult, TaskStatus
from fastworker.tasks.serializer import TaskSerializer


@pytest.fixture(autouse=True)
def _keep_a_current_event_loop():
    """asyncio.run() (used by the health command) closes its loop and leaves the
    process without a current one; tests elsewhere in the suite call
    asyncio.get_event_loop() and would fail after this module runs."""
    yield
    asyncio.set_event_loop(asyncio.new_event_loop())


def test_load_tasks_success():
    """Test successful task loading."""
    with patch("fastworker.cli.importlib.import_module") as mock_import:
        load_tasks(["test_module"])
        mock_import.assert_called_once_with("test_module")


def test_load_tasks_import_error():
    """Test task loading with import error."""
    with patch("fastworker.cli.importlib.import_module") as mock_import:
        mock_import.side_effect = ImportError("Module not found")

        # Capture stdout instead of mocking print directly
        import io
        from contextlib import redirect_stdout

        captured_output = io.StringIO()
        with redirect_stdout(captured_output):
            load_tasks(["nonexistent_module"])

        output = captured_output.getvalue()
        assert "Failed to import nonexistent_module: Module not found" in output


@patch("fastworker.cli.Worker")
@patch("fastworker.cli.asyncio.run")
def test_start_worker(mock_run, mock_worker_class):
    """Test worker start functionality."""
    mock_worker = Mock()
    mock_worker_class.return_value = mock_worker

    args = Mock()
    args.worker_id = "test-worker"
    args.base_address = "tcp://127.0.0.1:5555"
    args.discovery_address = "tcp://127.0.0.1:5550"
    args.task_modules = ["test_module"]
    args.concurrency = None

    with patch("fastworker.cli.load_tasks") as mock_load:
        start_worker(args)

        mock_load.assert_called_once_with(["test_module"])
        mock_worker_class.assert_called_once_with(
            worker_id="test-worker",
            base_address="tcp://127.0.0.1:5555",
            discovery_address="tcp://127.0.0.1:5550",
            concurrency=1,
        )
        mock_run.assert_called_once_with(mock_worker.start())


@patch("fastworker.cli.Client")
@patch("fastworker.cli.asyncio.run")
def test_submit_task(mock_run, mock_client_class):
    """Test task submission functionality."""
    mock_client = Mock()
    mock_client_class.return_value = mock_client

    # Mock asyncio.run to return None (non-blocking mode returns None)
    mock_run.return_value = None

    args = Mock()
    args.discovery_address = "tcp://127.0.0.1:5550"
    args.task_name = "test_task"
    args.args = ["arg1", "arg2"]
    args.priority = "normal"
    args.task_modules = ["test_module"]
    args.non_blocking = True

    with patch("fastworker.cli.load_tasks") as mock_load:
        submit_task(args)

        # Verify task modules were loaded
        mock_load.assert_called_once_with(["test_module"])
        # Verify client was created with correct address
        mock_client_class.assert_called_once_with(discovery_address="tcp://127.0.0.1:5550")
        # Verify asyncio.run was called (which runs the submit coroutine)
        mock_run.assert_called_once()


@patch("fastworker.cli.task_registry")
def test_list_tasks(mock_registry):
    """Test task listing functionality."""
    mock_registry.list_tasks.return_value = ["task1", "task2", "task3"]

    args = Mock()
    args.task_modules = ["test_module"]
    args.list_periodic = False
    args.tree = False

    with patch("fastworker.cli.load_tasks") as mock_load:
        with patch("builtins.print") as mock_print:
            list_tasks(args)

            mock_load.assert_called_once_with(["test_module"])
            mock_print.assert_any_call("Available tasks:")
            mock_print.assert_any_call("  - task1")
            mock_print.assert_any_call("  - task2")
            mock_print.assert_any_call("  - task3")


def test_main_no_command():
    """Test main function with no command."""
    with patch("sys.argv", ["fastworker"]):
        with patch("fastworker.cli.argparse.ArgumentParser.print_help") as mock_help:
            main()
            mock_help.assert_called_once()


def test_main_with_worker_command():
    """Test main function with worker command."""
    test_args = [
        "fastworker",
        "worker",
        "--worker-id",
        "test-worker",
        "--base-address",
        "tcp://127.0.0.1:5555",
        "--discovery-address",
        "tcp://127.0.0.1:5550",
    ]

    with patch("sys.argv", test_args):
        with patch("fastworker.cli.start_worker") as mock_start:
            main()
            # Verify that start_worker was called with correct arguments
            mock_start.assert_called_once()


def test_main_with_submit_command():
    """Test main function with submit command."""
    test_args = [
        "fastworker",
        "submit",
        "--task-name",
        "test_task",
        "--args",
        "arg1",
        "arg2",
    ]

    with patch("sys.argv", test_args):
        with patch("fastworker.cli.submit_task") as mock_submit:
            main()
            mock_submit.assert_called_once()
            assert mock_submit.call_args.args[0].timeout == 60.0


def test_submit_timeout_reports_pending_task(monkeypatch, capsys):
    task_id = "pending-task"
    client = Mock(
        start=AsyncMock(),
        delay=AsyncMock(return_value=task_id),
        get_result=Mock(return_value=TaskResult(task_id=task_id, status=TaskStatus.PENDING)),
    )
    monkeypatch.setattr("fastworker.cli.Client", Mock(return_value=client))
    monkeypatch.setattr(
        "sys.argv", ["fastworker", "submit", "--task-name", "example", "--timeout", "0.125"]
    )
    now = 0.0

    async def sleep(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr("fastworker.cli.monotonic", lambda: now)
    monkeypatch.setattr("fastworker.cli.asyncio.sleep", sleep)

    # Keep the CLI's asyncio.run() from clearing the test runner's event loop.
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(main).result()

    assert now == pytest.approx(0.125)
    assert f"Timeout waiting for task result (task ID: {task_id})" in capsys.readouterr().out
    client.get_result.assert_called_with(task_id)
    client.stop.assert_called_once()


@pytest.mark.parametrize("timeout", ["0", "-1", "nan", "inf", "invalid"])
def test_submit_rejects_invalid_timeout(timeout, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv", ["fastworker", "submit", "--task-name", "example", "--timeout", timeout]
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 2
    assert "timeout must be a positive, finite number" in capsys.readouterr().err


def test_main_with_list_command():
    """Test main function with list command."""
    test_args = ["fastworker", "list"]

    with patch("sys.argv", test_args):
        with patch("fastworker.cli.list_tasks") as mock_list:
            main()
            mock_list.assert_called_once()


def _free_port() -> int:
    """Pick a loopback port nothing is listening on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_health_exits_one_when_nothing_is_listening():
    """A probe against a dead address fails instead of hanging."""
    args = SimpleNamespace(address=f"tcp://127.0.0.1:{_free_port()}", timeout=0.3, json=False)

    assert check_health(args) == 1


def test_health_exits_zero_against_a_control_plane():
    """A probe against a live ReqRep endpoint prints one line and exits 0."""
    address = f"tcp://127.0.0.1:{_free_port()}"
    ready = threading.Event()
    received = []

    def serve():
        async def reply_once():
            responder = ReqRepPattern(address, is_server=True)
            await responder.start()
            ready.set()
            try:
                received.append(TaskSerializer.deserialize(await responder.recv()))
                await responder.send(
                    TaskSerializer.serialize(
                        {"status": "ok", "role": "control-plane", "workers": 2, "queue_depth": 0}
                    )
                )
                await asyncio.sleep(0.5)  # keep the reply port open until the probe returns
            finally:
                responder.close()

        asyncio.run(reply_once())

    server = threading.Thread(target=serve, daemon=True)
    server.start()
    assert ready.wait(5)

    args = SimpleNamespace(address=address, timeout=2.0, json=False)
    output = io.StringIO()
    with redirect_stdout(output):
        code = check_health(args)
    server.join(5)

    assert code == 0
    assert received == [{"action": "health"}]
    assert output.getvalue().strip() == f"ok {address} role=control-plane workers=2 queue_depth=0"


def _cli_args(**overrides):
    args = Mock()
    args.discovery_address = "tcp://127.0.0.1:5550"
    args.task_id = "task-1"
    args.task_modules = []
    args.countdown = None
    args.timeout = 60.0
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


@patch("fastworker.cli.Client")
def test_cancel_task_exit_codes(mock_client_class):
    """Cancel exits 0 when cancelled and 1 when not found/terminal."""
    mock_client = mock_client_class.return_value
    mock_client.start = AsyncMock()
    mock_client.cancel_task = AsyncMock(side_effect=[True, False])

    assert cancel_task(_cli_args()) == 0
    assert cancel_task(_cli_args()) == 1


@patch("fastworker.cli.Client")
def test_get_task_status_exit_codes(mock_client_class):
    """Status exits 0 when found and 1 when not found/expired."""
    found = Mock(
        status=TaskStatus.SUCCESS, result="ok", error=None, started_at=None, completed_at=None
    )
    mock_client = mock_client_class.return_value
    mock_client.start = AsyncMock()
    mock_client.get_task_result = AsyncMock(side_effect=[found, None])

    assert get_task_status(_cli_args()) == 0
    assert get_task_status(_cli_args()) == 1


@patch("fastworker.cli.Client")
@patch("fastworker.cli.asyncio.run")
def test_submit_task_exit_codes(mock_run, mock_client_class):
    """Blocking submit exits 1 on failure and 0 on success."""
    failed = Mock(status=TaskStatus.FAILURE, result=None, error="boom")
    succeeded = Mock(status=TaskStatus.SUCCESS, result="ok", error=None)
    mock_run.side_effect = [failed, succeeded]

    args = _cli_args(task_name="test_task", args=[], priority="normal", non_blocking=False)
    assert submit_task(args) == 1
    assert submit_task(args) == 0


def test_main_returns_handler_exit_code():
    """main() propagates the subcommand handler's exit code."""
    with patch("sys.argv", ["fastworker", "cancel", "--task-id", "task-1"]):
        with patch("fastworker.cli.cancel_task", return_value=1):
            assert main() == 1
    with patch("sys.argv", ["fastworker", "status", "--task-id", "task-1"]):
        with patch("fastworker.cli.get_task_status", return_value=0):
            assert main() == 0
