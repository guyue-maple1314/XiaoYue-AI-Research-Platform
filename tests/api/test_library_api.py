"""文献库 API 与题录导入端点测试（离线，不访问网络）。"""

from __future__ import annotations

import contextlib
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from robo_scientist.api import ProjectWorker, create_app
from robo_scientist.config import Settings
from robo_scientist.memory import ResearchMemory
from robo_scientist.orchestrator.runner import ResearchRunner

RIS_TEXT = """TY  - JOUR
TI  - 基于深度强化学习的机器人导航方法
AU  - 张三
AU  - 李四
PY  - 2021
JO  - 自动化学报
DO  - 10.1234/abc.2021.001
AB  - 本文提出一种新的机器人导航方法。
ER  - 
"""


async def _app_with_stub(tmp_path: Path):
    settings = Settings(_env_file=None, robo_data_dir=tmp_path, robo_api_token="dev-token-change-me")
    mem = ResearchMemory(tmp_path / "db" / "memory.sqlite3")
    runner = await ResearchRunner.create(
        settings, auto_approve=True, db_path=tmp_path / "db" / "cp.sqlite3", memory=mem
    )
    app = create_app(
        settings=settings, runner=runner, bus=runner.bus, memory=mem,
        frontend_dir=tmp_path / "no-ui",
    )
    worker = ProjectWorker(runner, bus=runner.bus).start()
    app.state.worker = worker  # 测试不跑 lifespan，手动装配后台 worker
    return app, runner, mem, worker


async def _cleanup(app, runner, mem, worker) -> None:
    await worker.stop()
    lit = getattr(app.state, "literature_service", None)
    if lit is not None:
        with contextlib.suppress(BaseException):
            await lit.aclose()
    await runner.close()
    mem.close()


async def test_import_ris_then_list_library(tmp_path: Path) -> None:
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post("/api/library/import", json={"text": RIS_TEXT})
            assert r.status_code == 200
            body = r.json()
            assert body["format"] == "ris"
            assert body["imported"] == 1
            assert body["papers"][0]["title"] == "基于深度强化学习的机器人导航方法"

            r = await client.get("/api/library", params={"keyword": "机器人", "limit": 10})
            assert r.status_code == 200
            papers = r.json()["papers"]
            assert any(p["paper_id"] == "doi:10.1234/abc.2021.001" for p in papers)
    finally:
        await _cleanup(app, runner, mem, worker)


async def test_import_rejects_empty_and_garbage(tmp_path: Path) -> None:
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r = await client.post("/api/library/import", json={"text": "   "})
            assert r.status_code == 400
            assert "为空" in r.json()["detail"]

            r = await client.post("/api/library/import", json={"text": "这不是任何题录"})
            assert r.status_code == 400
            assert "无法识别" in r.json()["detail"]
    finally:
        await _cleanup(app, runner, mem, worker)
