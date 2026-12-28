"""`fastworker submit --non-blocking` against a real control plane."""

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pynng
import pytest

TASKS = """
from pathlib import Path

from fastworker import task


@task
def write_marker(path):
    Path(path).write_text("done")
"""


def _free_block(size: int) -> int:
    """First port of a block of free ports, which a control plane needs next to each other."""
    for _ in range(50):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            first = probe.getsockname()[1]
        try:
            for port in range(first, first + size):
                with socket.socket() as check:
                    check.bind(("127.0.0.1", port))
        except (OSError, OverflowError):
            continue
        return first
    raise RuntimeError("no free block of ports")


def _command(*args: str) -> list[str]:
    return [
        sys.executable,
        "-c",
        "import sys; from fastworker.cli import main; sys.exit(main())",
        *args,
    ]


def _submit(discovery: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        _command("submit", "--discovery-address", discovery, "--non-blocking", *args),
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.fixture
def control_plane(tmp_path):
    """Discovery address of a control plane that has the write_marker task."""
    (tmp_path / "marker_tasks.py").write_text(TASKS)
    # Four priorities and the result port, then the subworker registry and discovery.
    base = _free_block(7)
    discovery = f"tcp://127.0.0.1:{base + 6}"
    log = (tmp_path / "control-plane.log").open("w")
    process = subprocess.Popen(
        _command(
            "control-plane",
            *("--base-address", f"tcp://127.0.0.1:{base}"),
            *("--subworker-port", str(base + 5)),
            *("--discovery-address", discovery),
            *("--task-modules", "marker_tasks"),
            "--no-gui",
        ),
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        yield discovery
    finally:
        process.kill()
        process.wait()
        log.close()


def _appears(path: Path, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while not path.exists():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


@pytest.mark.parametrize("extra", [(), ("--priority", "critical"), ("--countdown", "1")])
def test_task_runs_after_the_command_exits(control_plane, tmp_path, extra):
    marker = tmp_path / "marker"
    done = _submit(control_plane, "--task-name", "write_marker", "--args", str(marker), *extra)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "Task submitted with ID: " in done.stdout
    assert _appears(marker, 10), (tmp_path / "control-plane.log").read_text()


def test_exits_1_when_no_control_plane_is_reachable():
    discovery = f"tcp://127.0.0.1:{_free_block(1)}"
    done = _submit(discovery, "--task-name", "write_marker", "--args", "x", "--timeout", "1")

    assert done.returncode == 1
    assert "no control plane accepted the task within 1.0s" in done.stdout
    assert "Task submitted" not in done.stdout


@contextmanager
def _fake_control_plane(reply):
    """Discovery address of a control plane that answers each task with ``reply(task_id)``.

    A reply of None sends no answer. Also gives the list of the task IDs it received.
    """
    base = _free_block(7)
    discovery = f"tcp://127.0.0.1:{base + 6}"
    received = []
    stop = threading.Event()

    def announce():
        while not stop.wait(0.1):
            bus.send(f"WORKER_ANNOUNCE:fake:tcp://127.0.0.1:{base}".encode())

    def answer():
        while not stop.is_set():
            try:
                task_id = json.loads(tasks.recv())["task"]["id"]
            except pynng.Timeout:
                continue
            received.append(task_id)
            if reply(task_id) is not None:
                tasks.send(json.dumps(reply(task_id)).encode())

    with (
        pynng.Bus0(listen=discovery) as bus,
        # Normal priority is the third port
        pynng.Rep0(listen=f"tcp://127.0.0.1:{base + 2}", recv_timeout=100) as tasks,
    ):
        threads = [threading.Thread(target=announce), threading.Thread(target=answer)]
        for thread in threads:
            thread.start()
        try:
            yield discovery, received
        finally:
            stop.set()
            for thread in threads:
                thread.join()


@pytest.mark.parametrize(
    "reply",
    [
        lambda task_id: {"accepted": True, "task_id": "another-task"},
        lambda task_id: {"accepted": True},
        lambda task_id: {"accepted": False, "task_id": task_id},
        lambda task_id: {"accepted": "no", "task_id": task_id},
        lambda task_id: [],
    ],
    ids=["other-id", "no-id", "refused", "accepted-not-true", "not-an-object"],
)
def test_exits_1_when_the_reply_does_not_accept_this_task(reply):
    with _fake_control_plane(reply) as (discovery, received):
        done = _submit(discovery, "--task-name", "write_marker", "--args", "x")

    assert len(received) == 1
    assert done.returncode == 1
    assert f"Control plane did not accept task {received[0]}" in done.stdout
    assert "Task submitted" not in done.stdout


def test_says_that_acceptance_is_unconfirmed_when_no_reply_arrives():
    with _fake_control_plane(lambda task_id: None) as (discovery, received):
        done = _submit(discovery, "--task-name", "write_marker", "--args", "x", "--timeout", "1")

    assert len(received) == 1
    assert done.returncode == 1
    assert re.search(
        rf"could not confirm within 1\.0s .* accepted task {received[0]}; it may already be queued",
        done.stdout,
    )
    assert "Task submitted" not in done.stdout
