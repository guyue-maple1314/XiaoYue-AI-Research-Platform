"""SQLite 持久化：响应缓存与调用账本（本地微秒级操作，WAL 模式 + 锁）。"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS response_cache (
    key        TEXT PRIMARY KEY,
    model      TEXT NOT NULL,
    payload    TEXT NOT NULL,
    created_ts REAL NOT NULL,
    hits       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS call_ledger (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                REAL NOT NULL,
    model             TEXT NOT NULL,
    role              TEXT NOT NULL DEFAULT '',
    purpose           TEXT NOT NULL DEFAULT '',
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    latency_ms        INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL,
    cached            INTEGER NOT NULL DEFAULT 0,
    fallback_from     TEXT,
    attempts          INTEGER NOT NULL DEFAULT 1,
    error             TEXT NOT NULL DEFAULT ''
);
"""


class Database:
    """单文件 SQLite，进程内多线程共享（check_same_thread=False + Lock）。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur.fetchall()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class ResponseCache:
    """确定性响应缓存：相同 model+messages+tools+参数 命中，零 token。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, key: str) -> dict[str, Any] | None:
        rows = self.db.execute("SELECT payload FROM response_cache WHERE key=?", (key,))
        if not rows:
            return None
        self.db.execute("UPDATE response_cache SET hits=hits+1 WHERE key=?", (key,))
        return json.loads(rows[0]["payload"])

    def set(self, key: str, model: str, payload: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO response_cache(key, model, payload, created_ts, hits) "
            "VALUES(?,?,?,?,0)",
            (key, model, json.dumps(payload, ensure_ascii=False), time.time()),
        )


class Ledger:
    """LLM 调用账本：token / 耗时 / 状态 / 降级 / 缓存，供成本面板与评测统计。"""

    def __init__(self, db: Database) -> None:
        self.db = db

    def record(
        self,
        *,
        model: str,
        role: str = "",
        purpose: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        latency_ms: int = 0,
        status: str = "success",
        cached: bool = False,
        fallback_from: str | None = None,
        attempts: int = 1,
        error: str = "",
    ) -> int:
        rows = self.db.execute(
            "INSERT INTO call_ledger(ts, model, role, purpose, prompt_tokens, completion_tokens,"
            " total_tokens, latency_ms, status, cached, fallback_from, attempts, error)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                time.time(),
                model,
                role,
                purpose,
                prompt_tokens,
                completion_tokens,
                total_tokens,
                latency_ms,
                status,
                int(cached),
                fallback_from,
                attempts,
                error[:1000],
            ),
        )
        return rows[0]["id"] if rows else 0

    def summary(self) -> dict[str, Any]:
        rows = self.db.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(prompt_tokens),0) AS p, "
            "COALESCE(SUM(completion_tokens),0) AS c, COALESCE(SUM(CASE WHEN cached=0 THEN "
            "total_tokens ELSE 0 END),0) AS billable, COALESCE(SUM(cached),0) AS cached_n, "
            "COALESCE(SUM(CASE WHEN status!='success' THEN 1 ELSE 0 END),0) AS errors "
            "FROM call_ledger"
        )
        r = rows[0]
        return {
            "calls": r["n"],
            "prompt_tokens": r["p"],
            "completion_tokens": r["c"],
            "billable_tokens": r["billable"],
            "cached_calls": r["cached_n"],
            "error_calls": r["errors"],
        }
