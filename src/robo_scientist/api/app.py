"""FastAPI 后端（T15）：项目 CRUD / 研究发起与审批 / SSE 事件流 / 可观测 / 静态工作台托管。

鉴权：设置 `ROBO_API_TOKEN` 为非默认值后启用单用户 token（Header `X-API-Token` 或 `?token=`）；
默认值（dev-token-change-me）视为本地开发免鉴权。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from robo_scientist.config import Settings, get_settings
from robo_scientist.memory import ResearchMemory
from robo_scientist.orchestrator.events import PHASES, Event, EventBus, EventType
from robo_scientist.orchestrator.runner import ResearchRunner

_DEFAULT_TOKEN = "dev-token-change-me"
_HEARTBEAT_SEC = 15.0


# ---------------------------------------------------------------- 请求体


class ProjectCreate(BaseModel):
    question: str
    title: str = ""
    scenario: str = "rl"
    run: bool = True


class DecisionIn(BaseModel):
    decision: str = Field(default="approve", pattern="^(approve|reject)$")
    reason: str = ""
    reviewer: str = "human"
    apply_to_revisions: bool = False


class LibraryImportIn(BaseModel):
    """题录导入请求体（RIS / BibTeX 纯文本）。"""

    text: str = ""


# ---------------------------------------------------------------- SSE 生成器


def matches_thread(event: Event, thread_id: str) -> bool:
    tagged = str(event.data.get("thread_id") or "")
    return (not tagged) or tagged == thread_id


async def event_stream(
    bus: EventBus, thread_id: str, request: Request | None = None
) -> AsyncIterator[dict[str, str]]:
    """SSE：先订阅再重放历史，最后推送实时事件；空闲发心跳保活。"""
    queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=2000)

    def push(event: Event) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:  # pragma: no cover - 极端慢消费者
            pass

    unsub = bus.subscribe(push)
    seen: set[str] = set()

    def pack(event: Event) -> dict[str, str]:
        key = f"{event.ts:.4f}|{event.type}|{event.message[:40]}"
        seen.add(key)
        return {
            "event": event.type,
            "id": f"{event.ts:.4f}",
            "data": json.dumps(event.model_dump(), ensure_ascii=False),
        }

    try:
        for event in list(bus.history):
            if matches_thread(event, thread_id):
                yield pack(event)
        while True:
            if request is not None and await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=_HEARTBEAT_SEC)
            except TimeoutError:
                yield {"event": "ping", "data": "{}"}
                continue
            if not matches_thread(event, thread_id):
                continue
            key = f"{event.ts:.4f}|{event.type}|{event.message[:40]}"
            if key in seen:
                continue
            yield pack(event)
    finally:
        unsub()


# ---------------------------------------------------------------- 应用装配


def create_app(
    *,
    settings: Settings | None = None,
    runner: ResearchRunner | None = None,
    bus: EventBus | None = None,
    memory: ResearchMemory | None = None,
    auto_approve: bool = False,
    frontend_dir: str | Path | None = None,
    build_runner: Any = None,
) -> FastAPI:
    s = settings or get_settings()
    s.ensure_dirs()
    bus = bus or EventBus()
    memory = memory or ResearchMemory(s.robo_data_dir / "db" / "memory.sqlite3")
    frontend = Path(frontend_dir) if frontend_dir else Path(__file__).resolve().parents[3] / "frontend"
    requires_auth = s.robo_api_token not in ("", _DEFAULT_TOKEN)

    async def _default_build_runner() -> ResearchRunner:
        from robo_scientist.gateway import ModelGateway
        from robo_scientist.orchestrator import RealNodes

        gateway = ModelGateway(s)
        demo_seeds = [
            int(x) for x in s.robo_demo_seeds.split(",") if x.strip().lstrip("-").isdigit()
        ]
        nodes = RealNodes(
            bus,
            gateway,
            auto_approve=auto_approve,
            data_dir=s.robo_data_dir,
            demo_timesteps=s.robo_demo_timesteps,
            demo_seeds=demo_seeds or None,
        )
        return await ResearchRunner.create(
            s,
            auto_approve=auto_approve,
            bus=bus,
            nodes=nodes.as_dict(),
            db_path=s.robo_data_dir / "db" / "checkpoints.sqlite3",
            memory=memory,
        )

    async def _sync_project_states(r: ResearchRunner, mem: ResearchMemory) -> None:
        """进程重启后把 checkpoint 里的阶段补写回记忆库。

        运行中被 kill 的项目只在 checkpoint 里有最新状态，记忆库停在旧阶段
        （例如 queued），会导致列表阶段陈旧、子资源 404。
        """
        for p in mem.list_projects(limit=200):
            if p.get("phase") == "completed":
                continue
            try:
                snap = await r.snapshot(p["thread_id"])
            except Exception:  # noqa: BLE001 - 单个项目失败不影响其它
                continue
            st = snap.get("state") or {}
            if st:
                try:
                    mem.save_state(p["thread_id"], st, phase=snap.get("phase"))
                except Exception:  # noqa: BLE001
                    continue

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned = app.state.runner is None
        if owned:
            app.state.runner = await (
                build_runner() if build_runner else _default_build_runner()
            )
        from robo_scientist.api.worker import ProjectWorker

        app.state.worker = ProjectWorker(app.state.runner, bus=bus).start()
        sync_task = asyncio.create_task(_sync_project_states(app.state.runner, memory))
        try:
            yield
        finally:
            await app.state.worker.stop()
            sync_task.cancel()
            with contextlib.suppress(BaseException):
                await sync_task
            lit = getattr(app.state, "literature_service", None)
            if lit is not None:
                with contextlib.suppress(BaseException):
                    await lit.aclose()
            if owned:
                await app.state.runner.close()
                memory.close()

    app = FastAPI(
        title="晓悦 XiaoYue API",
        version="0.1.0",
        description="AI 科研系统平台后端：项目 / 审批 / 事件流 / 可观测",
        lifespan=lifespan,
    )
    app.state.settings = s
    app.state.runner = runner
    app.state.bus = bus
    app.state.memory = memory
    app.state.literature_service = None

    async def auth(request: Request) -> None:
        if not requires_auth:
            return
        given = (
            request.headers.get("x-api-token")
            or request.query_params.get("token")
            or ""
        )
        if given != s.robo_api_token:
            raise HTTPException(status_code=401, detail="invalid api token")

    def get_runner(request: Request) -> ResearchRunner:
        r = request.app.state.runner
        if r is None:  # pragma: no cover - lifespan 之后不会为空
            raise HTTPException(status_code=503, detail="runner not ready")
        return r

    def get_literature() -> Any:  # noqa: ANN401 - 按需创建并复用单例，避免每请求泄漏连接
        svc = getattr(app.state, "literature_service", None)
        if svc is None:
            from mcp_servers.literature.service import LiteratureService

            svc = LiteratureService(s)
            app.state.literature_service = svc
        return svc

    # ------------------------------------------------------------ 基础
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "version": app.version,
            "phases": PHASES,
            "event_types": [
                EventType.PHASE_TRANSITION, EventType.AGENT_MESSAGE, EventType.TOOL_CALL,
                EventType.TOOL_RESULT, EventType.APPROVAL_REQUEST, EventType.APPROVAL_RESULT,
                EventType.HITL, EventType.RUN_METRIC, EventType.ERROR,
            ],
            "models": {
                "planner": s.intern_model_planner,
                "vision": s.intern_model_vision,
                "search": s.intern_model_search,
                "light": s.intern_model_light,
            },
            "api_key_configured": s.api_configured,
            "auth_required": requires_auth,
            "data_dir": str(s.robo_data_dir.resolve()),
        }

    @app.get("/api/projects")
    async def list_projects(
        request: Request, limit: int = Query(default=50, ge=1, le=200)
    ) -> dict[str, Any]:
        await auth(request)
        mem: ResearchMemory = app.state.memory
        worker_status = getattr(app.state, "worker", None)
        items = []
        for p in mem.list_projects(limit=limit):
            item = dict(p)
            item["worker_status"] = (
                worker_status.status_of(p["thread_id"]) if worker_status else ""
            )
            items.append(item)
        return {"projects": items, "n": len(items)}

    @app.post("/api/projects", status_code=202)
    async def create_project(payload: ProjectCreate, request: Request) -> dict[str, Any]:
        await auth(request)
        import uuid

        tid = f"rs-{uuid.uuid4().hex[:12]}"
        worker = app.state.worker
        title = payload.title or payload.question[:30]
        # 先落占位项目：worker 排队期间前端也能立刻看到这个项目
        app.state.memory.create_project(
            tid,
            title=title,
            question=payload.question,
            scenario=payload.scenario,
            phase="queued" if payload.run else "created",
        )
        if not payload.run:
            return {"thread_id": tid, "status": "created", "note": "未提交执行"}
        worker.submit({
            "thread_id": tid,
            "action": "start",
            "question": payload.question,
            "title": title,
            "scenario": payload.scenario,
        })
        return {"thread_id": tid, "status": "queued"}

    @app.get("/api/projects/{thread_id}")
    async def project_detail(thread_id: str, request: Request) -> dict[str, Any]:
        await auth(request)
        r = get_runner(request)
        mem: ResearchMemory = app.state.memory
        project = mem.get_project(thread_id)
        try:
            snap = await r.snapshot(thread_id)
        except Exception:  # noqa: BLE001 - 无 checkpoint 时以记忆库为准
            snap = {}
        state = snap.get("state") or mem.load_state(thread_id) or {}
        worker = getattr(app.state, "worker", None)
        worker_status = worker.status_of(thread_id) if worker else ""
        if not project and not state and worker_status not in ("queued", "running"):
            raise HTTPException(status_code=404, detail="project not found")
        return {
            "thread_id": thread_id,
            "project": project,
            "phase": snap.get("phase") or (project or {}).get("phase"),
            "next": snap.get("next", []),
            "interrupted": snap.get("interrupted", False),
            "interrupts": snap.get("interrupts", []),
            "worker_status": worker_status,
            "worker_error": (worker.error.get(thread_id, "") if worker else ""),
            "state": state,
            "pending": mem.pending_items(thread_id),
            "resume_brief": mem.resume_brief(thread_id) if state else "",
        }

    @app.delete("/api/projects/{thread_id}")
    async def delete_project(thread_id: str, request: Request) -> dict[str, Any]:
        """删除项目：清空记忆库全部数据 + LangGraph checkpoint；运行中的项目拒绝删除。"""
        await auth(request)
        worker = getattr(app.state, "worker", None)
        if worker and worker.status_of(thread_id) in ("queued", "running"):
            raise HTTPException(
                status_code=409, detail="项目仍在执行，请等它结束（或重启服务）后再删除"
            )
        mem: ResearchMemory = app.state.memory
        r = app.state.runner
        exists = mem.get_project(thread_id) is not None
        if not exists and r is not None:
            try:
                snap = await r.snapshot(thread_id)
            except Exception:  # noqa: BLE001 - checkpoint 损坏时按不存在处理
                snap = {}
            exists = bool(snap.get("state") or snap.get("next"))
        if not exists:
            raise HTTPException(status_code=404, detail="project not found")
        deleted = mem.delete_project(thread_id)
        checkpoint_removed = False
        if r is not None:
            try:
                checkpoint_removed = await r.delete_thread(thread_id)
            except Exception:  # noqa: BLE001 - checkpoint 清理失败不阻塞删除
                checkpoint_removed = False
        if worker:
            worker.forget(thread_id)
        return {
            "thread_id": thread_id,
            "status": "deleted",
            "deleted": deleted,
            "checkpoint_removed": checkpoint_removed,
        }

    @app.post("/api/projects/{thread_id}/decide", status_code=202)
    async def decide(
        thread_id: str, payload: DecisionIn, request: Request
    ) -> dict[str, Any]:
        await auth(request)
        app.state.worker.submit({
            "thread_id": thread_id,
            "action": "decide",
            "decision": payload.decision,
            "reason": payload.reason,
            "reviewer": payload.reviewer,
            "apply_to_revisions": payload.apply_to_revisions,
        })
        return {"thread_id": thread_id, "status": "queued", "decision": payload.decision}

    @app.post("/api/projects/{thread_id}/resume", status_code=202)
    async def resume(thread_id: str, request: Request) -> dict[str, Any]:
        await auth(request)
        mem: ResearchMemory = app.state.memory
        r = get_runner(request)
        try:
            snap = await r.snapshot(thread_id)
        except Exception:  # noqa: BLE001 - 无 checkpoint 按未开始处理
            snap = {}
        if not (snap.get("state") or snap.get("next")):
            # 孤儿项目（例如排队期间进程被重启，从未真正开始）：
            # LangGraph 没有 checkpoint，直接 resume 会抛 EmptyInputError，
            # 这里按原始问题重新发起，让「继续执行」按钮真正可用。
            project = mem.get_project(thread_id)
            if not project:
                raise HTTPException(status_code=404, detail="project not found")
            question = str(project.get("question") or "").strip()
            if not question:
                raise HTTPException(status_code=409, detail="项目缺少研究问题，无法续跑")
            app.state.worker.submit({
                "thread_id": thread_id,
                "action": "start",
                "question": question,
                "title": project.get("title") or None,
                "scenario": project.get("scenario") or "rl",
            })
            return {"thread_id": thread_id, "status": "restarted", "note": "项目从未开始，已重新发起"}
        app.state.worker.submit({"thread_id": thread_id, "action": "resume"})
        return {"thread_id": thread_id, "status": "queued"}

    # ------------------------------------------------------------ 子资源
    async def _state_or_404(thread_id: str) -> dict[str, Any]:
        """取项目状态：优先长记忆快照，缺失时回落到 LangGraph checkpoint。

        运行中被 kill 的项目可能只在 checkpoint 里存在状态（尚未落库），
        此前会导致 /runs、/evidences、/report、/export 全部 404，与详情页表现不一致。
        """
        mem: ResearchMemory = app.state.memory
        state = mem.load_state(thread_id)
        if state:
            return state
        runner = app.state.runner
        if runner is not None:
            try:
                snap = await runner.snapshot(thread_id)
            except Exception:  # noqa: BLE001 - checkpoint 损坏时按无状态处理
                snap = {}
            state = snap.get("state") or {}
            if state:
                # 顺手补写记忆库，让列表/子资源与详情页保持一致
                mem.save_state(thread_id, state, phase=snap.get("phase"))
                return state
        if not mem.get_project(thread_id):
            raise HTTPException(status_code=404, detail="project not found")
        return {}

    @app.get("/api/projects/{thread_id}/events")
    async def project_events(thread_id: str, request: Request) -> Any:
        await auth(request)
        from sse_starlette.sse import EventSourceResponse

        return EventSourceResponse(event_stream(app.state.bus, thread_id, request))

    @app.get("/api/projects/{thread_id}/graph")
    async def project_graph(thread_id: str, request: Request) -> dict[str, Any]:
        await auth(request)
        return app.state.memory.export_graph(thread_id)

    @app.get("/api/projects/{thread_id}/runs")
    async def project_runs(thread_id: str, request: Request) -> dict[str, Any]:
        await auth(request)
        runs = (await _state_or_404(thread_id)).get("runs") or []
        return {"runs": runs, "n": len(runs)}

    @app.get("/api/projects/{thread_id}/evidences")
    async def project_evidences(thread_id: str, request: Request) -> dict[str, Any]:
        await auth(request)
        state = await _state_or_404(thread_id)
        return {
            "evidences": state.get("evidences") or [],
            "papers": state.get("papers") or [],
        }

    @app.get("/api/projects/{thread_id}/report", response_class=PlainTextResponse)
    async def project_report(thread_id: str, request: Request) -> PlainTextResponse:
        await auth(request)
        md = ((await _state_or_404(thread_id)).get("report") or {}).get("markdown") or ""
        return PlainTextResponse(md, media_type="text/markdown; charset=utf-8")

    @app.get("/api/projects/{thread_id}/brief", response_class=PlainTextResponse)
    async def project_brief(thread_id: str, request: Request) -> PlainTextResponse:
        await auth(request)
        if not app.state.memory.get_project(thread_id):
            raise HTTPException(status_code=404, detail="project not found")
        return PlainTextResponse(app.state.memory.resume_brief(thread_id))

    @app.post("/api/projects/{thread_id}/export")
    async def project_export(thread_id: str, request: Request) -> dict[str, Any]:
        await auth(request)
        state = await _state_or_404(thread_id)
        if not state:
            raise HTTPException(status_code=409, detail="项目尚未产生研究状态，暂无可导出内容")
        from robo_scientist.reporting import export_repro_bundle

        figures = [
            {"path": p, "caption": Path(p).stem}
            for p in (state.get("report") or {}).get("artifact_paths", [])
            if str(p).endswith(".png") and Path(p).parent.name == "figures"
        ]
        info = export_repro_bundle(
            state,
            out_root=s.robo_data_dir / "exports",
            repo_root=Path.cwd(),
            name=f"{thread_id}-bundle",
            runs_root=s.robo_data_dir / "runs",
            figures=figures,
        )
        return info

    @app.get("/api/projects/{thread_id}/search")
    async def search_evidence(
        thread_id: str, request: Request, q: str = Query(min_length=1), k: int = Query(default=5, ge=1, le=20)
    ) -> dict[str, Any]:
        await auth(request)
        return {"hits": app.state.memory.search_evidence(thread_id, q, k=k)}

    # ------------------------------------------------------------ 文献库 / 题录导入
    @app.get("/api/library")
    async def list_library(
        request: Request,
        keyword: str = "",
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        """浏览本地文献库（含检索入库与题录导入的文献）。"""
        await auth(request)
        papers = get_literature().list_library(keyword=keyword, limit=limit)
        return {"papers": [p.model_dump() for p in papers], "n": len(papers)}

    @app.post("/api/library/import")
    async def import_library(payload: LibraryImportIn, request: Request) -> dict[str, Any]:
        """导入知网/EndNote/RefWorks/NoteExpress 导出的 RIS 或 BibTeX 题录。"""
        await auth(request)
        if not (payload.text or "").strip():
            raise HTTPException(status_code=400, detail="题录内容为空，请粘贴 RIS 或 BibTeX 文本")
        try:
            return get_literature().import_records(payload.text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------ 可观测
    @app.get("/api/traces")
    async def traces(
        request: Request, limit: int = Query(default=50, ge=1, le=500)
    ) -> dict[str, Any]:
        await auth(request)
        path = s.robo_data_dir / "db" / "gateway.sqlite3"
        if not path.exists():
            return {"traces": [], "n": 0}
        con = sqlite3.connect(str(path))
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(
                "SELECT ts, model, role, purpose, prompt_tokens, completion_tokens,"
                " total_tokens, latency_ms, status, cached FROM call_ledger"
                " ORDER BY id DESC LIMIT ?", (limit,),
            ).fetchall()
        finally:
            con.close()
        items = [dict(r) for r in rows]
        summary = {
            "calls": len(items),
            "tokens": sum(int(i["total_tokens"] or 0) for i in items),
            "cached": sum(1 for i in items if i["cached"]),
            "errors": sum(1 for i in items if i["status"] != "success"),
            "avg_latency_ms": round(
                sum(float(i["latency_ms"] or 0) for i in items) / max(1, len(items)), 1
            ),
        }
        return {"traces": items, "n": len(items), "summary": summary}

    @app.get("/api/artifacts")
    async def artifact(
        request: Request, path: str = Query(min_length=1)
    ) -> FileResponse:
        await auth(request)
        target = Path(path).resolve()
        root = s.robo_data_dir.resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise HTTPException(status_code=404, detail="artifact not found")
        return FileResponse(target)

    # ------------------------------------------------------------ 静态工作台（放最后）
    if frontend.is_dir():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=str(frontend), html=True), name="ui")

    return app
