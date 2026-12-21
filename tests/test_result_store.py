"""Tests for the optional SQLite result store."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from fastworker.tasks.models import TaskResult, TaskStatus
from fastworker.tasks.result_store import SQLiteResultStore
from fastworker.workers.control_plane import ControlPlaneWorker


def _make_cp(path, **kwargs):
    kwargs.setdefault("result_cache_max_size", 100)
    kwargs.setdefault("result_cache_ttl_seconds", 3600)
    return ControlPlaneWorker(
        worker_id="test-cp",
        base_address="tcp://127.0.0.1:5555",
        discovery_address="tcp://127.0.0.1:5550",
        gui_enabled=False,
        result_store_path=str(path) if path else None,
        **kwargs,
    )


def _result(task_id, value=42, status=TaskStatus.SUCCESS):
    return TaskResult(task_id=task_id, status=status, result={"value": value})


def test_without_store_results_are_lost_on_restart(monkeypatch):
    monkeypatch.delenv("FASTWORKER_RESULT_STORE", raising=False)
    cp = _make_cp(None)
    assert cp.result_store is None
    cp._store_result(_result("t1"))
    cp.stop()
    cp2 = _make_cp(None)
    assert cp2._get_result("t1") is None


def test_results_survive_restart(tmp_path):
    db = tmp_path / "results.db"
    cp = _make_cp(db)
    cp._store_result(_result("t1", 1))
    cp._store_result(TaskResult(task_id="t2", status=TaskStatus.FAILURE, error="boom"))
    cp.stop()

    cp2 = _make_cp(db)
    r1 = cp2._get_result("t1")
    assert r1 is not None and r1.result == {"value": 1}
    r2 = cp2._get_result("t2")
    assert r2 is not None and r2.status == TaskStatus.FAILURE and r2.error == "boom"
    cp2.stop()


def test_env_var_enables_store(tmp_path, monkeypatch):
    db = tmp_path / "env.db"
    monkeypatch.setenv("FASTWORKER_RESULT_STORE", str(db))
    cp = _make_cp(None)
    assert cp.result_store is not None
    cp._store_result(_result("t1"))
    cp.stop()
    assert SQLiteResultStore(str(db)).count() == 1


def test_expired_results_are_not_reloaded(tmp_path):
    db = tmp_path / "results.db"
    store = SQLiteResultStore(str(db))
    store.save(_result("old"), datetime.now() - timedelta(seconds=7200))
    store.save(_result("new"), datetime.now())
    store.close()

    cp = _make_cp(db, result_cache_ttl_seconds=3600)
    assert cp._get_result("old") is None
    assert cp._get_result("new") is not None
    assert cp.result_store.count() == 1
    cp.stop()


def test_eviction_removes_from_store(tmp_path):
    db = tmp_path / "results.db"
    cp = _make_cp(db, result_cache_max_size=2)
    for i in range(3):
        cp._store_result(_result(f"t{i}", i))
    assert cp.result_store.count() == 2
    cp.stop()

    cp2 = _make_cp(db, result_cache_max_size=2)
    assert cp2._get_result("t0") is None
    assert cp2._get_result("t1") is not None
    assert cp2._get_result("t2") is not None
    cp2.stop()


def test_reload_respects_size_limit_keeping_newest(tmp_path):
    db = tmp_path / "results.db"
    store = SQLiteResultStore(str(db))
    base = datetime.now()
    for i in range(5):
        store.save(_result(f"t{i}", i), base - timedelta(seconds=10 - i))
    store.close()

    cp = _make_cp(db, result_cache_max_size=3)
    assert list(cp.result_cache) == ["t2", "t3", "t4"]
    cp.stop()


def test_non_json_result_stays_in_memory_only(tmp_path):
    db = tmp_path / "results.db"
    cp = _make_cp(db)
    cp._store_result(TaskResult(task_id="obj", status=TaskStatus.SUCCESS, result=object()))
    assert cp._get_result("obj") is not None
    assert cp.result_store.count() == 0
    cp.stop()


def test_store_never_uses_pickle(tmp_path):
    db = tmp_path / "results.db"
    store = SQLiteResultStore(str(db))
    store.save(_result("t1"), datetime.now())
    (payload,) = store._conn.execute("SELECT result FROM task_results").fetchone()
    assert payload.startswith("{")
    store.close()


@pytest.mark.parametrize("argv_extra,expected", [([], None), (["--result-store", "r.db"], "r.db")])
def test_cli_result_store_flag(argv_extra, expected):
    from fastworker import cli

    argv = ["fastworker", "control-plane", "--no-gui", *argv_extra]
    with (
        patch("sys.argv", argv),
        patch("fastworker.cli.ControlPlaneWorker") as mock_cp,
        patch("fastworker.cli.asyncio.run"),
    ):
        try:
            cli.main()
        except SystemExit:
            pass
    assert mock_cp.call_args.kwargs["result_store_path"] == expected
