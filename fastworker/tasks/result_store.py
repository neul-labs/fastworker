"""Optional SQLite store that keeps task results across control plane restarts.

By default the control plane keeps results only in memory, so they are lost when
it stops. When a store path is configured (``--result-store PATH`` or
``FASTWORKER_RESULT_STORE``), every result written to the in-memory cache is also
written to a SQLite file, and unexpired results are loaded back on startup.

The store mirrors the cache: the same TTL and size limit apply, and a result
evicted or expired from the cache is deleted from the file too.

Results are stored as JSON (``TaskResult.model_dump_json``), never pickled. A
result whose value cannot be encoded as JSON stays in the in-memory cache but is
not persisted; a warning is logged.
"""

import logging
import sqlite3
import threading
from datetime import datetime
from typing import List, Optional, Tuple

from fastworker.tasks.models import TaskResult

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS task_results (
    task_id   TEXT PRIMARY KEY,
    result    TEXT NOT NULL,
    stored_at TEXT NOT NULL
)
"""


class SQLiteResultStore:
    """Persist task results in a local SQLite file (stdlib ``sqlite3`` only)."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = sqlite3.connect(path, check_same_thread=False)
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(_SCHEMA)
            self._conn.commit()

    def save(self, result: TaskResult, stored_at: datetime) -> bool:
        """Insert or replace a result. Returns False if it could not be encoded."""
        try:
            payload = result.model_dump_json()
        except Exception as e:  # pydantic raises on values JSON cannot represent
            logger.warning(
                f"Result for task {result.task_id} is not JSON-serializable and was not "
                f"persisted to the result store: {e}"
            )
            return False
        with self._lock:
            if self._conn is None:
                return False
            self._conn.execute(
                "INSERT OR REPLACE INTO task_results (task_id, result, stored_at) VALUES (?, ?, ?)",
                (result.task_id, payload, stored_at.isoformat()),
            )
            self._conn.commit()
        return True

    def delete(self, task_ids: List[str]) -> None:
        """Delete results by task id."""
        if not task_ids:
            return
        with self._lock:
            if self._conn is None:
                return
            self._conn.executemany(
                "DELETE FROM task_results WHERE task_id = ?", [(t,) for t in task_ids]
            )
            self._conn.commit()

    def load(self, ttl_seconds: int, limit: int) -> List[Tuple[TaskResult, datetime]]:
        """Return unexpired results, oldest first, at most ``limit`` of the newest.

        Expired rows and rows beyond the limit are deleted.
        """
        now = datetime.now()
        rows_out: List[Tuple[TaskResult, datetime]] = []
        stale: List[str] = []
        with self._lock:
            if self._conn is None:
                return rows_out
            rows = self._conn.execute(
                "SELECT task_id, result, stored_at FROM task_results ORDER BY stored_at DESC"
            ).fetchall()
        for task_id, payload, stored_at_s in rows:
            try:
                stored_at = datetime.fromisoformat(stored_at_s)
                if (now - stored_at).total_seconds() > ttl_seconds or len(rows_out) >= limit:
                    stale.append(task_id)
                    continue
                rows_out.append((TaskResult.model_validate_json(payload), stored_at))
            except Exception as e:
                logger.warning(f"Dropping unreadable stored result for task {task_id}: {e}")
                stale.append(task_id)
        self.delete(stale)
        rows_out.reverse()
        return rows_out

    def count(self) -> int:
        """Number of stored results."""
        with self._lock:
            if self._conn is None:
                return 0
            return self._conn.execute("SELECT COUNT(*) FROM task_results").fetchone()[0]

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
