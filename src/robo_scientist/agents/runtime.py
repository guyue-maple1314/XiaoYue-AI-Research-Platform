"""角色运行时（FR-12）：绑定网关与事件总线，全量留痕每次发言（角色/阶段/token）。

所有模型调用统一经此出口：事件总线可完整回放"谁在何时说了什么、花了多少 token"，
供前端拓扑（T15）与协作评审（TR-10.3）消费。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from robo_scientist.agents.roles import RoleName, get_role
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.gateway.models import GatewayResponse
from robo_scientist.orchestrator.events import EventBus, EventType
from robo_scientist.skills import SkillLibrary, render_skills_prompt


class AgentRuntime:
    def __init__(
        self, gateway: ModelGateway, bus: EventBus, *, skills_root: str | Path | None = "skills"
    ) -> None:
        self.gateway = gateway
        self.bus = bus
        self.skills = SkillLibrary(skills_root or "skills")

    async def speak(
        self,
        role: str,
        user_prompt: str,
        *,
        phase: str,
        temperature: float | None = None,
        max_tokens: int = 4096,
        thinking: bool = False,
        purpose: str = "",
        use_cache: bool = True,
    ) -> GatewayResponse:
        """以指定角色发言：技能检索注入 → 「开始」事件 → 模型调用 → 「完成」事件（含 token）。"""
        spec = get_role(role)
        # 按任务描述自动检索技能并注入（调用日志经事件总线可见）
        hits = self.skills.search(user_prompt, top_k=2)
        system_content = spec.system_prompt
        if hits:
            system_content = f"{system_content}\n\n{render_skills_prompt(hits)}"
            self.bus.emit(
                EventType.TOOL_CALL,
                phase=phase,
                message=f"[技能加载器] 命中并注入技能：{[s.name for s in hits]}",
                data={
                    "tool": "skill_loader",
                    "role": spec.name,
                    "skills": [s.name for s in hits],
                    "query": user_prompt[:120],
                },
            )
        self.bus.emit(
            EventType.AGENT_MESSAGE,
            phase=phase,
            message=f"[{spec.name}] 开始思考（{purpose or spec.description}）",
            data={"role": spec.name, "state": "start", "purpose": purpose},
        )
        t0 = time.time()
        resp = await self.gateway.chat(
            [
                {"role": "system", "content": system_content},
                {"role": "user", "content": user_prompt},
            ],
            role=spec.model_role,
            temperature=spec.temperature if temperature is None else temperature,
            max_tokens=max_tokens,
            thinking=thinking,
            purpose=purpose or f"agent:{spec.name}",
            use_cache=use_cache,
        )
        self.bus.emit(
            EventType.AGENT_MESSAGE,
            phase=phase,
            message=f"[{spec.name}] {resp.content[:200]}",
            data={
                "role": spec.name,
                "state": "done",
                "purpose": purpose,
                "model": resp.model,
                "finish_reason": resp.finish_reason,
                "cached": resp.cached,
                "n_chars": len(resp.content),
                "prompt_tokens": resp.usage.prompt_tokens,
                "completion_tokens": resp.usage.completion_tokens,
                "elapsed_sec": round(time.time() - t0, 2),
            },
        )
        return resp

    def tool_activity(
        self,
        role: str,
        tool: str,
        *,
        phase: str,
        detail: dict[str, Any] | None = None,
        result_summary: str = "",
        is_error: bool = False,
    ) -> None:
        """记录一次工具活动（调用 + 结果）事件。"""
        payload = {"role": role, "tool": tool, "detail": detail or {}, "is_error": is_error}
        if result_summary:
            self.bus.emit(
                EventType.TOOL_RESULT, phase=phase, message=f"[{role}] {tool} → {result_summary}",
                data=payload,
            )
        else:
            self.bus.emit(
                EventType.TOOL_CALL, phase=phase, message=f"[{role}] 调用 {tool}", data=payload
            )

    def roster(self) -> list[dict[str, Any]]:
        """七角色名册（供前端拓扑与文档）。"""
        out = []
        for name in (
            RoleName.PI,
            RoleName.SEARCHER,
            RoleName.READER,
            RoleName.HYPOTHESIZER,
            RoleName.ENGINEER,
            RoleName.STATISTICIAN,
            RoleName.REVIEWER,
        ):
            spec = get_role(name)
            out.append(
                {
                    "name": spec.name,
                    "description": spec.description,
                    "model_role": str(spec.model_role),
                    "tools": list(spec.tools),
                    "io_contract": spec.io_contract,
                }
            )
        return out