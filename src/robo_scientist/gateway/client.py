"""模型网关核心：路由 / thinking 透传 / 限流 / 退避重试 / 降级 / 缓存 / 记账 / 工具回路。

对接书生 API（OpenAI 兼容 /api/v1/chat/completions）。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
import random
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    RateLimitError,
)
from pydantic import BaseModel, Field

from robo_scientist.config import Settings, get_settings
from robo_scientist.gateway.models import (
    GatewayResponse,
    ModelRole,
    ToolCall,
    ToolCallResult,
    Usage,
    model_supports_thinking,
)
from robo_scientist.gateway.persistence import Database, Ledger, ResponseCache
from robo_scientist.gateway.ratelimit import TokenBucket

# 可重试的瞬时错误
_RETRYABLE: tuple[type[BaseException], ...] = (
    RateLimitError,
    APITimeoutError,
    APIConnectionError,
    InternalServerError,
)

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[Any] | Any]


class ToolExecutionRecord(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: str = ""
    is_error: bool = False


class ToolLoopResult(BaseModel):
    response: GatewayResponse
    rounds: int = 0
    executions: list[ToolExecutionRecord] = Field(default_factory=list)


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, _RETRYABLE):
        return True
    # 502/503/504 等 5xx（非 500 子类时）
    return isinstance(exc, APIStatusError) and exc.response.status_code >= 500


def encode_image(image: str | Path | bytes, mime: str | None = None) -> str:
    """本地图片 → data URL；http(s) 链接原样返回。"""

    if isinstance(image, str) and image.startswith(("http://", "https://", "data:")):
        return image
    if isinstance(image, bytes):
        b = image
        mime = mime or "image/png"
    else:
        p = Path(image)
        mime = mime or mimetypes.guess_type(str(p))[0] or "image/png"
        b = p.read_bytes()
    return f"data:{mime};base64,{base64.b64encode(b).decode('ascii')}"


class ModelGateway:
    """书生模型统一网关（全异步、单例可复用）。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        db_path: str | Path | None = None,
        client: AsyncOpenAI | None = None,
        rpm: int | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_dirs()
        db_file = db_path or (self.settings.robo_data_dir / "db" / "gateway.sqlite3")
        self.db = Database(db_file)
        self.cache = ResponseCache(self.db)
        self.ledger = Ledger(self.db)
        self.limiter = TokenBucket(rpm or self.settings.intern_rate_limit_rpm)
        self._client = client or AsyncOpenAI(
            api_key=self.settings.intern_api_key or "missing-api-key",
            base_url=self.settings.intern_base_url,
            timeout=180.0,
        )

    # ------------------------------------------------------------------ 路由
    def model_for(self, role: ModelRole) -> str:
        return {
            ModelRole.PLANNER: self.settings.intern_model_planner,
            ModelRole.VISION: self.settings.intern_model_vision,
            ModelRole.SEARCH: self.settings.intern_model_search,
            ModelRole.LIGHT: self.settings.intern_model_light,
        }[role]

    def _thinking_for(self, role: ModelRole, model: str, override: bool | None) -> bool | None:
        if override is not None:
            return override if model_supports_thinking(model) else None
        if role == ModelRole.PLANNER and model_supports_thinking(model):
            return True
        return None

    # ------------------------------------------------------------------ 底层调用
    async def _create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        temperature: float,
        max_tokens: int,
        thinking: bool | None,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice or "auto"
        if thinking is True:
            kwargs["extra_body"] = {"thinking_mode": True}
        elif thinking is False:
            # 结构化抽取任务需要显式关闭：thinking 模型默认开启思考链，会占满输出预算
            kwargs["extra_body"] = {"thinking_mode": False}
        return await self._client.chat.completions.create(**kwargs)

    async def _call_with_retry(
        self,
        *,
        model: str,
        role: ModelRole,
        purpose: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        temperature: float,
        max_tokens: int,
        thinking: bool | None,
        max_attempts: int = 4,
    ) -> tuple[Any, int]:
        """单模型调用 + 指数退避重试；返回 (completion, attempts)。"""
        last_exc: BaseException | None = None
        for attempt in range(1, max_attempts + 1):
            await self.limiter.acquire()
            t0 = time.monotonic()
            try:
                completion = await self._create(
                    model=model,
                    messages=messages,
                    tools=tools,
                    tool_choice=tool_choice,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    thinking=thinking,
                )
                return completion, attempt
            except BaseException as exc:  # noqa: BLE001 - 分类记账后重抛/重试
                latency_ms = int((time.monotonic() - t0) * 1000)
                retryable = _is_retryable(exc)
                self.ledger.record(
                    model=model,
                    role=role.value,
                    purpose=purpose,
                    latency_ms=latency_ms,
                    status="retrying" if retryable and attempt < max_attempts else "error",
                    attempts=attempt,
                    error=f"{type(exc).__name__}: {exc}"[:1000],
                )
                if not retryable or attempt == max_attempts:
                    raise
                last_exc = exc
                backoff = min(2**attempt + random.uniform(0, 0.5), 30.0)
                await asyncio.sleep(backoff)
        # 不可达
        raise RuntimeError("unreachable") from last_exc  # pragma: no cover

    async def _call_chain(
        self,
        *,
        role: ModelRole,
        model: str,
        purpose: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        temperature: float,
        max_tokens: int,
        thinking: bool | None,
        enable_fallback: bool,
    ) -> tuple[Any, str, str | None, int]:
        """主模型 → 降级链。返回 (completion, served_model, fallback_from, attempts)。"""
        chain: list[str] = [model]
        if enable_fallback:
            chain += [m for m in self.settings.fallback_models if m != model]
        attempts_total = 0
        for idx, candidate in enumerate(chain):
            cand_think = self._thinking_for(role, candidate, thinking)
            try:
                completion, attempts = await self._call_with_retry(
                    model=candidate,
                    role=role,
                    purpose=purpose,
                    messages=messages,
                    tools=tools,
                    tool_choice=tool_choice,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    thinking=cand_think,
                    max_attempts=2 if idx > 0 else 4,
                )
                return completion, candidate, (model if candidate != model else None), (
                    attempts_total + attempts
                )
            except BaseException:  # noqa: BLE001
                if idx == len(chain) - 1:
                    raise
                attempts_total += 2
                continue
        raise RuntimeError("unreachable")  # pragma: no cover

    @staticmethod
    def _parse(completion: Any, model: str, role: ModelRole) -> tuple[GatewayResponse, dict]:
        choice = completion.choices[0]
        msg = choice.message
        tool_calls: list[ToolCall] = []
        for tc in getattr(msg, "tool_calls", None) or []:
            raw_args = tc.function.arguments or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {"_raw_arguments": raw_args}
            tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
        u = getattr(completion, "usage", None)
        usage = Usage(
            prompt_tokens=getattr(u, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(u, "completion_tokens", 0) or 0,
            total_tokens=getattr(u, "total_tokens", 0) or 0,
        )
        resp = GatewayResponse(
            content=msg.content or "",
            tool_calls=tool_calls,
            model=model,
            role=role,
            finish_reason=choice.finish_reason or "stop",
            usage=usage,
        )
        return resp, msg.model_dump() if hasattr(msg, "model_dump") else dict(msg)

    def _cache_key(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        temperature: float,
        max_tokens: int,
        thinking: bool | None,
    ) -> str:
        blob = json.dumps(
            {
                "model": model,
                "messages": messages,
                "tools": tools or [],
                "tool_choice": tool_choice,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "thinking": bool(thinking),
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ 主 API
    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        role: ModelRole = ModelRole.PLANNER,
        model: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        thinking: bool | None = None,
        use_cache: bool = True,
        enable_fallback: bool = True,
        purpose: str = "",
    ) -> GatewayResponse:
        target = model or self.model_for(role)
        think = self._thinking_for(role, target, thinking)
        mt = max_tokens or 4096
        key = self._cache_key(
            model=target,
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            temperature=temperature,
            max_tokens=mt,
            thinking=think,
        )
        if use_cache:
            hit = self.cache.get(key)
            if hit is not None:
                resp = GatewayResponse.model_validate(hit)
                self.ledger.record(
                    model=resp.model,
                    role=role.value,
                    purpose=purpose,
                    prompt_tokens=resp.usage.prompt_tokens,
                    completion_tokens=resp.usage.completion_tokens,
                    total_tokens=resp.usage.total_tokens,
                    status="success",
                    cached=True,
                )
                resp.cached = True
                return resp

        t0 = time.monotonic()
        try:
            completion, served, fallback_from, attempts = await self._call_chain(
                role=role,
                model=target,
                purpose=purpose,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                max_tokens=mt,
                thinking=think,
                enable_fallback=enable_fallback,
            )
        except BaseException as exc:
            self.ledger.record(
                model=target,
                role=role.value,
                purpose=purpose,
                latency_ms=int((time.monotonic() - t0) * 1000),
                status="error",
                error=f"{type(exc).__name__}: {exc}"[:1000],
            )
            raise
        resp, _ = self._parse(completion, served, role)
        resp.fallback_from = fallback_from
        resp.attempts = attempts
        latency_ms = int((time.monotonic() - t0) * 1000)
        self.ledger.record(
            model=served,
            role=role.value,
            purpose=purpose,
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            total_tokens=resp.usage.total_tokens,
            latency_ms=latency_ms,
            status="success",
            fallback_from=fallback_from,
            attempts=attempts,
        )
        # 工具调用响应不缓存，避免重复执行有副作用的工具
        if use_cache and not resp.wants_tools and resp.finish_reason == "stop":
            self.cache.set(key, served, resp.model_dump())
        return resp

    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        executor: ToolExecutor,
        *,
        role: ModelRole = ModelRole.PLANNER,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        thinking: bool | None = None,
        max_rounds: int = 6,
        purpose: str = "",
    ) -> ToolLoopResult:
        """function-calling 回路：模型发 tool_calls → 执行 → 回灌 → 直到终答。"""

        convo: list[dict[str, Any]] = list(messages)
        executions: list[ToolExecutionRecord] = []
        rounds = 0
        target = model or self.model_for(role)
        for rounds in range(1, max_rounds + 1):
            # 工具回路中间步骤不走缓存（防副作用重复执行）
            resp = await self.chat(
                convo,
                role=role,
                model=target,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
                thinking=thinking,
                use_cache=False,
                purpose=purpose or f"tool-loop-r{rounds}",
            )
            if not resp.wants_tools:
                return ToolLoopResult(response=resp, rounds=rounds, executions=executions)
            convo.append(
                {
                    "role": "assistant",
                    "content": resp.content or None,
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in resp.tool_calls
                    ],
                }
            )
            for tc in resp.tool_calls:
                outcome = ToolExecutionRecord(name=tc.name, arguments=tc.arguments)
                try:
                    result = executor(tc.name, tc.arguments)
                    if asyncio.iscoroutine(result):
                        result = await result
                    outcome.result = str(result)
                except Exception as exc:  # noqa: BLE001 - 工具异常回灌模型继续推理
                    outcome.is_error = True
                    outcome.result = f"[ToolError] {type(exc).__name__}: {exc}"
                executions.append(outcome)
                convo.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": outcome.result,
                    }
                )
        # 达到轮数上限：让模型基于已有上下文收尾（无工具）
        final = await self.chat(
            convo,
            role=role,
            model=target,
            temperature=temperature,
            max_tokens=max_tokens,
            thinking=thinking,
            use_cache=False,
            purpose=f"{purpose}-final".strip("-"),
        )
        return ToolLoopResult(response=final, rounds=rounds, executions=executions)

    # ------------------------------------------------------------------ 多模态
    @staticmethod
    def build_vision_messages(
        prompt: str, images: list[str | Path | bytes] | str | Path | bytes
    ) -> list[dict[str, Any]]:
        if not isinstance(images, list):
            images = [images]
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for img in images:
            content.append(
                {"type": "image_url", "image_url": {"url": encode_image(img)}}
            )
        return [{"role": "user", "content": content}]

    async def vision_chat(
        self,
        prompt: str,
        images: list[str | Path | bytes] | str | Path | bytes,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.3,
        purpose: str = "vision",
    ) -> GatewayResponse:
        messages = self.build_vision_messages(prompt, images)
        return await self.chat(
            messages,
            role=ModelRole.VISION,
            temperature=temperature,
            max_tokens=max_tokens,
            use_cache=False,
            purpose=purpose,
        )

    # ------------------------------------------------------------------ 流式
    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        role: ModelRole = ModelRole.PLANNER,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        thinking: bool | None = None,
    ) -> Any:
        """yield 文本增量（供 SSE/WebSocket 推送）。流式不缓存、不降级。"""

        target = model or self.model_for(role)
        think = self._thinking_for(role, target, thinking)
        await self.limiter.acquire()
        stream = await self._create(
            model=target,
            messages=messages,
            tools=None,
            tool_choice=None,
            temperature=temperature,
            max_tokens=max_tokens or 4096,
            thinking=think,
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            text = getattr(delta, "content", None)
            if text:
                yield text

    async def list_models(self) -> list[str]:
        await self.limiter.acquire()
        page = await self._client.models.list()
        return [m.id for m in page.data]

    async def aclose(self) -> None:
        await self._client.close()
        self.db.close()


__all__ = [
    "ToolExecutionRecord",
    "ToolLoopResult",
    "ToolExecutor",
    "ToolCallResult",
    "encode_image",
]
