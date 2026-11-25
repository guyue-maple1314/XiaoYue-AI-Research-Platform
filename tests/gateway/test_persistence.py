"""缓存与账本 SQLite 测试。"""

from __future__ import annotations

from robo_scientist.gateway.persistence import Database, Ledger, ResponseCache


def test_cache_set_get_hit(tmp_path) -> None:
    db = Database(tmp_path / "t.sqlite3")
    cache = ResponseCache(db)
    assert cache.get("k1") is None
    cache.set("k1", "intern-s2", {"content": "x"})
    assert cache.get("k1") == {"content": "x"}
    rows = db.execute("SELECT hits FROM response_cache WHERE key='k1'")
    assert rows[0]["hits"] == 1


def test_ledger_record_and_summary(tmp_path) -> None:
    db = Database(tmp_path / "t.sqlite3")
    ledger = Ledger(db)
    ledger.record(model="intern-s2", prompt_tokens=10, completion_tokens=5, total_tokens=15)
    ledger.record(
        model="intern-s2",
        prompt_tokens=10,
        completion_tokens=5,
        total_tokens=15,
        cached=True,
    )
    ledger.record(model="intern-s2", status="error", error="boom")
    s = ledger.summary()
    assert s["calls"] == 3
    assert s["prompt_tokens"] == 20
    assert s["billable_tokens"] == 15  # 缓存命中不计费
    assert s["cached_calls"] == 1
    assert s["error_calls"] == 1
    db.close()
