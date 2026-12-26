"""`fastworker submit --non-blocking` against a real control plane."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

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
