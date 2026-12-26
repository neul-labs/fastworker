"""Test cases for FastWorker CLI."""

import asyncio
import io
import math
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
    convert_arg_type,
    convert_args,
    get_task_status,
    list_tasks,
    load_tasks,
    main,
    start_control_plane,
    start_subworker,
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


def test_submit_passes_typed_kwargs(monkeypatch):
    client = Mock(start=AsyncMock(), delay=AsyncMock(return_value="task-id"))
    monkeypatch.setattr("fastworker.cli.Client", Mock(return_value=client))
    monkeypatch.setattr(
        "sys.argv",
        [
            "fastworker",
            "submit",
            "--task-name",
            "send",
            "--non-blocking",
            "--args",
            "42",
            "--kwargs",
            "to=a@b.c",
            "retries=3",
            "dry=true",
            "label=a=b",
        ],
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        assert executor.submit(main).result() == 0
    client.delay.assert_awaited_once_with(
        "send", 42, priority="normal", countdown=None, to="a@b.c", retries=3, dry=True, label="a=b"
    )


@pytest.mark.parametrize(
    "item", ["bad", "=x", "priority=x", "eta=x", "countdown=3", "task_name=x", "self=x"]
)
def test_submit_rejects_invalid_kwargs(item, monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.argv", ["fastworker", "submit", "--task-name", "send", "--kwargs", item]
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "argument --kwargs:" in capsys.readouterr().err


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


@pytest.mark.parametrize(
    ("raw", "expected", "expected_type"),
    [
        ("true", True, bool),
        ("True", True, bool),
        ("FALSE", False, bool),
        ("0", 0, int),
        ("42", 42, int),
        ("-5", -5, int),
        ("3.14", 3.14, float),
        ("-2.5", -2.5, float),
        ("1e3", 1000.0, float),
        ("-1.5e-2", -0.015, float),
        ("inf", math.inf, float),
        ("hello", "hello", str),
        ("12a", "12a", str),
        ("", "", str),
    ],
)
def test_convert_arg_type(raw, expected, expected_type):
    """--args strings become bool/int/float where they parse as one."""
    result = convert_arg_type(raw)
    assert result == expected
    # bool is a subclass of int, so check the exact type: "0" must not
    # come back as False and "true" must not come back as 1.
    assert type(result) is expected_type


def test_convert_arg_type_nan():
    """ "nan" parses as a float NaN rather than staying a string."""
    result = convert_arg_type("nan")
    assert type(result) is float
    assert math.isnan(result)


def test_convert_args_converts_each_argument():
    assert convert_args(["5", "true", "2.5", "name"]) == (5, True, 2.5, "name")
    assert convert_args([]) == ()


def _control_plane_args(**overrides):
    args = SimpleNamespace(
        worker_id="cp-1",
        base_address="tcp://127.0.0.1:5555",
        discovery_address="tcp://127.0.0.1:5550",
        subworker_port=5560,
        result_cache_size=500,
        result_cache_ttl=120,
        result_store="results.db",
        task_modules=["mytasks"],
        no_gui=True,
        gui_host="127.0.0.1",
        gui_port=9090,
        concurrency=4,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


@patch("fastworker.cli.ControlPlaneWorker")
@patch("fastworker.cli.asyncio.run")
def test_start_control_plane_passes_flags(mock_run, mock_cp_class):
    """CLI flags reach ControlPlaneWorker and the worker is started."""
    mock_cp = mock_cp_class.return_value
    mock_cp.worker_id = "cp-1"

    with patch("fastworker.cli.load_tasks") as mock_load:
        start_control_plane(_control_plane_args())

    mock_load.assert_called_once_with(["mytasks"])
    mock_cp_class.assert_called_once_with(
        worker_id="cp-1",
        base_address="tcp://127.0.0.1:5555",
        discovery_address="tcp://127.0.0.1:5550",
        subworker_management_port=5560,
        result_cache_max_size=500,
        result_cache_ttl_seconds=120,
        result_store_path="results.db",
        gui_enabled=False,
        gui_host="127.0.0.1",
        gui_port=9090,
        concurrency=4,
    )
    mock_run.assert_called_once_with(mock_cp.start())


@patch("fastworker.cli.ControlPlaneWorker")
@patch("fastworker.cli.asyncio.run")
def test_start_control_plane_defaults(mock_run, mock_cp_class):
    """No --worker-id defaults to control-plane and the GUI stays on."""
    mock_cp = mock_cp_class.return_value
    mock_cp.worker_id = "control-plane"
    args = _control_plane_args(worker_id=None, no_gui=False, result_store=None, task_modules=[])

    with patch("fastworker.cli.load_tasks") as mock_load:
        start_control_plane(args)

    mock_load.assert_not_called()
    kwargs = mock_cp_class.call_args.kwargs
    assert kwargs["worker_id"] == "control-plane"
    assert kwargs["gui_enabled"] is True
    assert kwargs["result_store_path"] is None
    mock_run.assert_called_once_with(mock_cp.start())


@patch("fastworker.cli.ControlPlaneWorker")
@patch("fastworker.cli.asyncio.run")
def test_start_control_plane_ctrl_c_stops_worker(mock_run, mock_cp_class):
    mock_cp = mock_cp_class.return_value
    mock_cp.worker_id = "cp-1"
    mock_run.side_effect = KeyboardInterrupt

    with patch("fastworker.cli.load_tasks"):
        start_control_plane(_control_plane_args())

    mock_cp.stop.assert_called_once_with()


def _subworker_args(**overrides):
    args = SimpleNamespace(
        worker_id="sub-1",
        control_plane_address="tcp://127.0.0.1:5555",
        base_address="tcp://127.0.0.1:5556",
        discovery_address="tcp://127.0.0.1:5550",
        task_modules=["mytasks"],
        concurrency=3,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


@patch("fastworker.cli.SubWorker")
@patch("fastworker.cli.asyncio.run")
def test_start_subworker_passes_flags(mock_run, mock_subworker_class):
    """CLI flags reach SubWorker and the subworker is started."""
    mock_subworker = mock_subworker_class.return_value

    with patch("fastworker.cli.load_tasks") as mock_load:
        start_subworker(_subworker_args())

    mock_load.assert_called_once_with(["mytasks"])
    mock_subworker_class.assert_called_once_with(
        worker_id="sub-1",
        control_plane_address="tcp://127.0.0.1:5555",
        base_address="tcp://127.0.0.1:5556",
        discovery_address="tcp://127.0.0.1:5550",
        concurrency=3,
    )
    mock_run.assert_called_once_with(mock_subworker.start())


@patch("fastworker.cli.SubWorker")
@patch("fastworker.cli.asyncio.run")
def test_start_subworker_ctrl_c_stops_worker(mock_run, mock_subworker_class):
    mock_subworker = mock_subworker_class.return_value
    mock_run.side_effect = KeyboardInterrupt

    with patch("fastworker.cli.load_tasks"):
        start_subworker(_subworker_args())

    mock_subworker.stop.assert_called_once_with()


@patch("fastworker.cli.Client")
def test_cancel_task_exception_exits_one(mock_client_class, capsys):
    """Cancel exits 1 and reports the error when the client raises."""
    mock_client = mock_client_class.return_value
    mock_client.start = AsyncMock()
    mock_client.cancel_task = AsyncMock(side_effect=RuntimeError("connection refused"))

    assert cancel_task(_cli_args()) == 1
    assert "Error cancelling task: connection refused" in capsys.readouterr().out
    mock_client.stop.assert_called_once_with()


@patch("fastworker.cli.Client")
def test_get_task_status_exception_propagates(mock_client_class):
    """Status has no except branch, so client errors propagate.

    This pins the current behaviour (unlike cancel, which exits 1);
    the client is still stopped either way.
    """
    mock_client = mock_client_class.return_value
    mock_client.start = AsyncMock()
    mock_client.get_task_result = AsyncMock(side_effect=RuntimeError("connection refused"))

    with pytest.raises(RuntimeError, match="connection refused"):
        get_task_status(_cli_args())

    mock_client.stop.assert_called_once_with()
