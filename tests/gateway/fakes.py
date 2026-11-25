"""网关测试替身：在 ModelGateway._create 边界注入，覆盖重试/降级/缓存/工具回路。

openai 3.x 底层使用 httpx2，respx（拦截 httpx 0.28）无法 mock，故在
网关传输边界打桩；HTTP 协议正确性由 scripts/smoke_models.py 真实调用覆盖。
"""

from __future__ import annotations

import json
from typing import Any

import httpx2
from openai import InternalServerError, RateLimitError
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionMessage,
    ChatCompletionMessageToolCall,
)
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_message_tool_call import Function
from openai.types.completion_usage import CompletionUsage

CHAT_URL = "https://chat.intern-ai.org.cn/api/v1/chat/completions"


def make_completion(
    content: str = "pong",
    *,
    model: str = "intern-s2",
    tool_calls: list[dict[str, Any]] | None = None,
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
) -> ChatCompletion:
    msg_kwargs: dict[str, Any] = {"role": "assistant", "content": content}
    finish = "stop"
    if tool_calls:
        msg_kwargs["tool_calls"] = [
            ChatCompletionMessageToolCall(
                id=tc["id"],
                type="function",
                function=Function(
                    name=tc["function"]["name"],
                    arguments=tc["function"]["arguments"],
                ),
            )
            for tc in tool_calls
        ]
        finish = "tool_calls"
    return ChatCompletion(
        id="chatcmpl-test",
        created=1760000000,
        model=model,
        object="chat.completion",
        choices=[Choice(index=0, message=ChatCompletionMessage(**msg_kwargs), finish_reason=finish)],
        usage=CompletionUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        ),
    )


def tool_call_body(
    call_id: str = "call_1",
    name: str = "get_weather",
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(arguments or {"city": "Shenzhen"}, ensure_ascii=False),
        },
    }


def _status_error(exc_cls: type, status: int, message: str) -> Exception:
    request = httpx2.Request("POST", CHAT_URL)
    response = httpx2.Response(
        status,
        request=request,
        json={"error": {"message": message}},
    )
    return exc_cls(message, response=response, body={"error": {"message": message}})


def rate_limit_error() -> Exception:
    return _status_error(RateLimitError, 429, "rate limited")


def server_error() -> Exception:
    return _status_error(InternalServerError, 500, "internal error")


class ScriptedModel:
    """按模型名编排返回序列；元素为异常时抛出。同时记录全部调用 kwargs。"""

    def __init__(self, script: dict[str, list[Any]]) -> None:
        self.script = script
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.script[kwargs["model"]].pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def calls_for(self, model: str) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["model"] == model]
