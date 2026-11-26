"""robo 命令行：研究任务的启动 / 审批 / 断点续跑 / 状态查询。"""

from __future__ import annotations

import asyncio
import json
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from robo_scientist.orchestrator.events import EventType
from robo_scientist.orchestrator.runner import ResearchRunner

app = typer.Typer(help="晓悦 XiaoYue — 基于书生大模型的 AI 科研系统平台")
research_app = typer.Typer(help="研究任务管理")
app.add_typer(research_app, name="research")
console = Console()


def _wire_events(runner: ResearchRunner) -> None:
    def _print(event) -> None:  # noqa: ANN001
        if event.type == EventType.PHASE_TRANSITION:
            console.print(f"[cyan]▶ {event.data['from']} → {event.data['to']}[/cyan]")
        elif event.type == EventType.APPROVAL_REQUEST:
            console.print("[yellow]⏸ 实验方案待审批[/yellow]")
        elif event.type == EventType.APPROVAL_RESULT:
            console.print(f"[yellow]  审批决定：{event.data.get('decision')}[/yellow]")
        elif event.type == EventType.RUN_METRIC:
            console.print(f"   {event.message}")
        elif event.message:
            console.print(f"   {event.message}")

    runner.bus.subscribe(_print)


async def _run_async(question: str, auto_approve: bool, thread_id: str | None) -> None:
    runner = await ResearchRunner.create(auto_approve=auto_approve)
    _wire_events(runner)
    try:
        tid, snap = await runner.start(question, thread_id=thread_id)
        console.print(f"\n[bold]thread_id[/bold]: {tid}")

        while snap["interrupted"]:
            plan = snap["interrupts"][0].get("plan") or {}
            table = Table(title="实验方案待审批")
            table.add_column("项")
            table.add_column("值")
            for key in ("id", "name", "scenario", "env_id", "algorithm", "seeds", "budget"):
                table.add_row(key, str(plan.get(key)))
            console.print(table)
            approved = typer.confirm("批准执行该实验方案？", default=True)
            if approved:
                reason = typer.prompt("理由（可空）", default="", show_default=False)
                snap = await runner.decide(tid, "approve", reason=reason or "cli-approve")
            else:
                reason = typer.prompt("驳回理由", default="需要修订")
                snap = await runner.decide(tid, "reject", reason=reason)

        state = snap["state"]
        console.print(f"\n[bold green]完成[/bold green] phase={snap['phase']}")
        if state.get("runs"):
            console.print(f"实验 run：{len(state['runs'])} 个；"
                          f"报告：{len(state['report'].get('markdown', '')) if state.get('report') else 0} 字符")
    finally:
        await runner.close()


@research_app.command("run")
def run(
    question: Annotated[str, typer.Argument(help="研究问题")],
    auto_approve: Annotated[bool, typer.Option("--auto-approve", help="跳过人工审批")] = False,
    thread_id: Annotated[str | None, typer.Option("--thread", help="指定 thread_id")] = None,
) -> None:
    """启动一次端到端研究（桩模式；真实节点在后续版本替换）。"""
    asyncio.run(_run_async(question, auto_approve, thread_id))


async def _resume_async(thread_id: str) -> None:
    runner = await ResearchRunner.create(auto_approve=False)
    _wire_events(runner)
    try:
        snap = await runner.snapshot(thread_id)
        if not snap["phase"]:
            console.print(f"[red]未找到线程 {thread_id}[/red]")
            raise typer.Exit(1)
        if snap["interrupted"]:
            approved = typer.confirm("存在待审批方案，批准？", default=True)
            decision = "approve" if approved else "reject"
            snap = await runner.decide(thread_id, decision, reason="cli-resume")
        elif snap["next"]:
            snap = await runner.resume(thread_id)
        console.print(f"phase={snap['phase']} next={snap['next']}")
    finally:
        await runner.close()


@research_app.command("resume")
def resume(thread_id: Annotated[str, typer.Argument(help="thread_id")]) -> None:
    """从最近 checkpoint 恢复一个研究线程（进程重启/被 kill 后使用）。"""
    asyncio.run(_resume_async(thread_id))


async def _show_async(thread_id: str) -> None:
    runner = await ResearchRunner.create(auto_approve=True)
    try:
        snap = await runner.snapshot(thread_id)
        if not snap["phase"]:
            console.print(f"[red]未找到线程 {thread_id}[/red]")
            raise typer.Exit(1)
        console.print_json(json.dumps(snap, ensure_ascii=False, default=str))
    finally:
        await runner.close()


@research_app.command("show")
def show(thread_id: Annotated[str, typer.Argument(help="thread_id")]) -> None:
    """查看线程完整状态快照（JSON）。"""
    asyncio.run(_show_async(thread_id))


async def _list_async() -> None:
    runner = await ResearchRunner.create(auto_approve=True)
    try:
        threads = await runner.list_threads()
        table = Table(title="研究线程")
        table.add_column("thread_id")
        table.add_column("checkpoint_ts")
        for t in threads:
            table.add_row(t["thread_id"], str(t["checkpoint_ts"]))
        console.print(table)
    finally:
        await runner.close()


@research_app.command("list")
def list_threads() -> None:
    """列出本地 checkpoint 中的研究线程。"""
    asyncio.run(_list_async())


if __name__ == "__main__":
    app()
