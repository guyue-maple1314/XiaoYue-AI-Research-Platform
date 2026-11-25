"""T15 测试：API 核心端点全链路、SSE 事件流、鉴权与参数校验。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from robo_scientist.api import ProjectWorker, create_app, event_stream
from robo_scientist.config import Settings
from robo_scientist.memory import ResearchMemory
from robo_scientist.orchestrator.events import EventBus, EventType
from robo_scientist.orchestrator.runner import ResearchRunner

QUESTION = "内在奖励能否提升 PPO 在 MiniGrid-DoorKey 上的样本效率？"


async def _app_with_stub(tmp_path: Path, *, token: str = "dev-token-change-me"):
    settings = Settings(
        _env_file=None, robo_data_dir=tmp_path, robo_api_token=token
    )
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


async def test_health_reports_protocol(tmp_path: Path) -> None:
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r = await client.get("/api/health")
            assert r.status_code == 200
            body = r.json()
            assert body["ok"] is True
            assert len(body["phases"]) == 11
            assert EventType.APPROVAL_REQUEST in body["event_types"]
            assert body["auth_required"] is False
            assert "planner" in body["models"]
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_project_end_to_end_via_api(tmp_path: Path) -> None:
    """TR-15.1：发起→后台执行→详情/运行/证据/报告/图谱/检索/导出 全链路。"""
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post("/api/projects", json={"question": QUESTION})
            assert created.status_code == 202
            tid = created.json()["thread_id"]

            detail: dict = {}
            for _ in range(200):
                r = await client.get(f"/api/projects/{tid}")
                assert r.status_code == 200
                detail = r.json()
                if detail["worker_status"] in ("done", "error"):
                    break
                await asyncio.sleep(0.05)
            assert detail["worker_status"] == "done", detail.get("worker_error")
            assert detail["phase"] == "completed"
            assert detail["interrupted"] is False
            state = detail["state"]
            assert len(state["papers"]) == 2 and len(state["evidences"]) == 2
            assert len(state["runs"]) == 3
            assert state["reviews"][-1]["decision"] == "approve"
            assert detail["resume_brief"].startswith("# 继续研究")

            runs = (await client.get(f"/api/projects/{tid}/runs")).json()
            assert runs["n"] == 3
            ev = (await client.get(f"/api/projects/{tid}/evidences")).json()
            assert len(ev["evidences"]) == 2 and len(ev["papers"]) == 2
            report = await client.get(f"/api/projects/{tid}/report")
            assert report.status_code == 200 and "假设" in report.text
            graph = (await client.get(f"/api/projects/{tid}/graph")).json()
            assert any(n["kind"] == "run" for n in graph["nodes"])
            search = (
                await client.get(f"/api/projects/{tid}/search", params={"q": "内在奖励"})
            ).json()
            assert search["hits"]
            brief = await client.get(f"/api/projects/{tid}/brief")
            assert "未决事项" in brief.text

            projects = (await client.get("/api/projects")).json()
            assert projects["n"] == 1
            assert projects["projects"][0]["thread_id"] == tid

            exported = await client.post(f"/api/projects/{tid}/export")
            assert exported.status_code == 200
            bundle = Path(exported.json()["bundle_dir"])
            assert (bundle / "report.md").exists()
            assert (bundle / "RUNBOOK.md").exists()

            traces = (await client.get("/api/traces")).json()
            assert traces["n"] == 0  # 测试环境无模型账本，返回空而非报错
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_sse_replay_and_live_filtering() -> None:
    bus = EventBus()
    bus.emit(EventType.PHASE_TRANSITION, phase="intake", message="a",
             data={"thread_id": "t1", "to": "intake"})
    bus.emit(EventType.PHASE_TRANSITION, phase="search", message="b",
             data={"thread_id": "t2", "to": "search"})

    gen = event_stream(bus, "t1")
    first = await anext(gen)
    assert json.loads(first["data"])["phase"] == "intake"
    assert first["event"] == EventType.PHASE_TRANSITION

    pending = asyncio.create_task(anext(gen))
    bus.emit(EventType.AGENT_MESSAGE, message="实时消息", data={"thread_id": "t1"})
    second = await asyncio.wait_for(pending, timeout=2.0)
    payload = json.loads(second["data"])
    assert payload["message"] == "实时消息"
    assert payload["data"]["thread_id"] == "t1"
    await gen.aclose()


async def test_auth_and_validation(tmp_path: Path) -> None:
    app, runner, mem, worker = await _app_with_stub(tmp_path, token="secret-token")
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/api/projects")).status_code == 401
            ok = await client.get(
                "/api/projects", headers={"X-API-Token": "secret-token"}
            )
            assert ok.status_code == 200
            via_query = await client.get("/api/projects?token=secret-token")
            assert via_query.status_code == 200

            bad = await client.post(
                "/api/projects/rs-x/decide", json={"decision": "maybe"},
                headers={"X-API-Token": "secret-token"},
            )
            assert bad.status_code == 422

            outside = await client.get(
                "/api/artifacts", params={"path": str(tmp_path / "secret.txt")},
                headers={"X-API-Token": "secret-token"},
            )
            assert outside.status_code == 404
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_project_404(tmp_path: Path) -> None:
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            r = await client.get("/api/projects/rs-missing")
            assert r.status_code == 404
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_frontend_static_mount(tmp_path: Path) -> None:
    """T16：FastAPI 直接托管静态工作台（零 Node 依赖）。"""
    settings = Settings(_env_file=None, robo_data_dir=tmp_path)
    mem = ResearchMemory(tmp_path / "db" / "memory.sqlite3")
    runner = await ResearchRunner.create(
        settings, auto_approve=True, db_path=tmp_path / "db" / "cp.sqlite3", memory=mem
    )
    app = create_app(settings=settings, runner=runner, bus=runner.bus, memory=mem)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            index = await client.get("/")
            assert index.status_code == 200 and "知机" in index.text
            js = await client.get("/app.js")
            assert js.status_code == 200 and "createProject" in js.text
            css = await client.get("/styles.css")
            assert css.status_code == 200 and "--accent" in css.text
    finally:
        await runner.close()
        mem.close()

