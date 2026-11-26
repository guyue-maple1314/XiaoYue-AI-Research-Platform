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
            # brief 此前对未知项目返回 200 空串，与其它子资源不一致
            assert (await client.get("/api/projects/rs-missing/brief")).status_code == 404
            assert (
                await client.get("/api/projects/rs-missing/runs")
            ).status_code == 404
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_subresources_fall_back_to_checkpoint(tmp_path: Path) -> None:
    """只在 checkpoint 里存在状态的项目（运行中被 kill），子资源不应 404。"""
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        tid = "rs-orphan-cp"
        mem.create_project(tid, title="孤儿", question="q?", phase="queued")
        state = {
            "meta": {"thread_id": tid, "question": "q?", "scenario": "rl"},
            "phase": "execute",
            "evidences": [{"id": "ev-1", "claim": "c"}],
            "runs": [{"run_key": "r-1", "status": "success"}],
        }

        class _FakeRunner:
            async def snapshot(self, thread_id: str) -> dict:
                return {
                    "thread_id": thread_id,
                    "phase": "execute",
                    "next": ["analyze"],
                    "interrupted": False,
                    "state": state,
                }

        real = app.state.runner
        app.state.runner = _FakeRunner()
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                runs = await client.get(f"/api/projects/{tid}/runs")
                assert runs.status_code == 200, runs.text
                assert runs.json()["n"] == 1
                ev = await client.get(f"/api/projects/{tid}/evidences")
                assert ev.status_code == 200
                assert ev.json()["evidences"][0]["id"] == "ev-1"
                # 命中 checkpoint 后应顺手补写记忆库，列表不再显示旧阶段
                assert mem.load_state(tid)
        finally:
            app.state.runner = real
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_resume_never_started_project_restarts(tmp_path: Path) -> None:
    """从未开始的项目（排队期进程被重启）点继续执行，应重新发起而非 EmptyInputError。"""
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post(
                "/api/projects", json={"question": QUESTION, "run": False}
            )
            assert created.status_code == 202
            tid = created.json()["thread_id"]

            # 未开始时导出应给出明确 409，而不是生成空包
            early = await client.post(f"/api/projects/{tid}/export")
            assert early.status_code == 409

            resumed = await client.post(f"/api/projects/{tid}/resume")
            assert resumed.status_code == 202
            assert resumed.json()["status"] == "restarted"

            detail: dict = {}
            for _ in range(200):
                detail = (await client.get(f"/api/projects/{tid}")).json()
                if detail["worker_status"] in ("done", "error"):
                    break
                await asyncio.sleep(0.05)
            assert detail["worker_status"] == "done", detail.get("worker_error")
            assert detail["phase"] == "completed"
            assert len(detail["state"]["runs"]) == 3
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
            assert index.status_code == 200 and "晓悦" in index.text
            js = await client.get("/app.js")
            assert js.status_code == 200 and "createProject" in js.text
            assert "deleteProject" in js.text and "proj-del" in js.text
            css = await client.get("/styles.css")
            assert css.status_code == 200 and "--accent" in css.text
    finally:
        await runner.close()
        mem.close()


class _BlockingDecideRunner:
    """decide 阻塞在 gate 上，用于观察运行中状态。"""

    def __init__(self) -> None:
        self.bus = EventBus()
        self.gate = asyncio.Event()
        self.calls = 0

    async def decide(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
        self.calls += 1
        await self.gate.wait()


async def test_duplicate_decide_keeps_running_status() -> None:
    """重复点击审批不得把运行中状态改回 queued（否则界面全程显示“排队中”像卡死）。"""
    runner = _BlockingDecideRunner()
    worker = ProjectWorker(runner, bus=runner.bus)
    job = {"thread_id": "t1", "action": "decide", "decision": "approve"}
    worker.submit(dict(job))
    await asyncio.sleep(0.05)
    assert worker.status_of("t1") == "running"

    worker.submit(dict(job))  # 第二次点击
    await asyncio.sleep(0.05)
    assert worker.status_of("t1") == "running", "重复点击把状态改成了 queued"

    runner.gate.set()
    await worker.drain()
    assert worker.status_of("t1") == "done"
    assert runner.calls == 1  # 第二条被快速通道去重


async def test_delete_project_clears_state_and_checkpoint(tmp_path: Path) -> None:
    """删除接口：清空记忆库与 checkpoint；删后详情 404、列表不含、重复删除 404。"""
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
                detail = (await client.get(f"/api/projects/{tid}")).json()
                if detail["worker_status"] in ("done", "error"):
                    break
                await asyncio.sleep(0.05)
            assert detail["worker_status"] == "done", detail.get("worker_error")
            assert mem.get_project(tid) is not None

            deleted = await client.delete(f"/api/projects/{tid}")
            assert deleted.status_code == 200
            body = deleted.json()
            assert body["status"] == "deleted"
            assert body["deleted"]["projects"] == 1
            assert body["deleted"]["state_snapshots"] >= 1
            assert body["checkpoint_removed"] is True

            assert (await client.get(f"/api/projects/{tid}")).status_code == 404
            listing = (await client.get("/api/projects")).json()["projects"]
            assert all(p["thread_id"] != tid for p in listing)
            assert mem.get_project(tid) is None
            snap = await runner.snapshot(tid)
            assert not (snap.get("state") or snap.get("next"))

            assert (await client.delete(f"/api/projects/{tid}")).status_code == 404
    finally:
        await worker.stop()
        await runner.close()
        mem.close()


async def test_delete_rejects_running_project(tmp_path: Path) -> None:
    """执行中的项目禁止删除（409），结束后可以删除。"""
    app, runner, mem, worker = await _app_with_stub(tmp_path)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post(
                "/api/projects", json={"question": QUESTION, "run": False}
            )
            tid = created.json()["thread_id"]
            worker.status[tid] = "running"
            blocked = await client.delete(f"/api/projects/{tid}")
            assert blocked.status_code == 409
            assert mem.get_project(tid) is not None

            worker.status.pop(tid, None)
            assert (await client.delete(f"/api/projects/{tid}")).status_code == 200
    finally:
        await worker.stop()
        await runner.close()
        mem.close()

