"""A2A 客户端封装（FR-19）：发现 Agent Card → 发送实验任务 → 轮询状态 → 取回结果。

基于 google a2a-sdk 1.2.2（protobuf 类型 + JSONRPC）。
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.types import (
    GetTaskRequest,
    Message,
    Part,
    Role,
    SendMessageConfiguration,
    SendMessageRequest,
    TaskState,
)
from google.protobuf.json_format import MessageToDict

TERMINAL_STATES = {
    TaskState.TASK_STATE_COMPLETED,
    TaskState.TASK_STATE_FAILED,
    TaskState.TASK_STATE_CANCELED,
    TaskState.TASK_STATE_REJECTED,
}


async def fetch_agent_card(endpoint: str, *, timeout_sec: float = 30.0) -> dict[str, Any]:
    """发现并返回 Agent Card（dict 形式，供前端/审计展示）。"""
    async with httpx.AsyncClient(timeout=timeout_sec) as hc:
        card = await A2ACardResolver(hc, endpoint).get_agent_card()
    return MessageToDict(card)


async def call_experiment_task(
    endpoint: str,
    dsl_json: str,
    *,
    overrides: dict[str, Any] | None = None,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    poll_interval_sec: float = 1.0,
    timeout_sec: float = 3600.0,
) -> dict[str, Any]:
    """向实验 A2A 服务下发 DSL 任务并等待结果；返回 BatchResult dict（含 summary_md）。"""
    payload = json.dumps(
        {"dsl_json": dsl_json, "overrides": overrides or {}}, ensure_ascii=False
    )
    async with httpx.AsyncClient(timeout=60.0) as hc:
        card = await A2ACardResolver(hc, endpoint).get_agent_card()
        factory = ClientFactory(ClientConfig(httpx_client=hc, streaming=False, polling=True))
        client = factory.create(card)
        try:
            request = SendMessageRequest(
                message=Message(
                    role=Role.ROLE_USER,
                    message_id=uuid4().hex,
                    parts=[Part(text=payload, media_type="application/json")],
                ),
                configuration=SendMessageConfiguration(return_immediately=True),
            )
            task = None
            async for resp in client.send_message(request):
                if resp.HasField("task"):
                    task = resp.task
            if task is None:
                raise RuntimeError("A2A 服务未返回任务对象")

            deadline = time.time() + timeout_sec
            poll = 0
            while True:
                poll += 1
                current = await client.get_task(GetTaskRequest(id=task.id))
                state_name = TaskState.Name(current.status.state)
                if on_progress is not None:
                    on_progress({
                        "task_id": task.id, "state": state_name, "poll": poll,
                        "run_key": "a2a-task",
                        "status": state_name,
                    })
                if current.status.state in TERMINAL_STATES:
                    break
                if time.time() > deadline:
                    raise TimeoutError(f"A2A 任务超时（{timeout_sec}s，task={task.id}）")
                await asyncio.sleep(poll_interval_sec)

            if current.status.state != TaskState.TASK_STATE_COMPLETED:
                raise RuntimeError(
                    f"A2A 任务未完成：{TaskState.Name(current.status.state)}"
                )
            for artifact in current.artifacts:
                for part in artifact.parts:
                    if part.HasField("data"):
                        return MessageToDict(part.data)
                    if part.HasField("text") and part.text.strip().startswith("{"):
                        return json.loads(part.text)
            raise RuntimeError("A2A 任务完成但无结果 artifact")
        finally:
            await client.close()