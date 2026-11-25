"""网关行为测试：在 _create 边界注入 ScriptedModel。"""

from __future__ import annotations

import base64
from types import SimpleNamespace

import pytest

from robo_scientist.gateway.models import ModelRole
from tests.gateway.fakes import (
    ScriptedModel,
    make_completion,
    rate_limit_error,
    server_error,
    tool_call_body,
)

MESSAGES = [{"role": "user", "content": "ping"}]

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M8AAAMBAQDJ/pLv"
    "AAAAAElFTkSuQmCC"
)


async def test_chat_success_and_thinking_passthrough(gateway) -> None:
    # 在 SDK 调用边界捕获，验证 thinking_mode / tools 的真实序列化落点
    captured: dict = {}

    async def fake_create(**kwargs) -> object:
        captured.update(kwargs)
        return make_completion("pong")

    gateway._client.chat.completions.create = fake_create  # type: ignore[method-assign]

    tools = [
        {
            "type": "function",
            "function": {"name": "noop", "parameters": {"type": "object", "properties": {}}},
        }
    ]
    resp = await gateway.chat(MESSAGES, purpose="unit", tools=tools)

    assert resp.content == "pong"
    assert resp.model == "intern-s2"
    assert resp.usage.total_tokens == 15
    # planner → intern-s2 默认透传 thinking_mode
    assert captured["extra_body"] == {"thinking_mode": True}
    assert captured["tools"][0]["function"]["name"] == "noop"
    assert captured["messages"] == MESSAGES
    summary = gateway.ledger.summary()
    assert summary["calls"] == 1
    assert summary["billable_tokens"] == 15


async def test_chat_thinking_false_explicit_passthrough(gateway) -> None:
    # 结构化抽取显式关闭思考：thinking_mode=False 必须真正下发（模型默认开启思考链）
    captured: dict = {}

    async def fake_create(**kwargs) -> object:
        captured.update(kwargs)
        return make_completion('{"ok": true}')

    gateway._client.chat.completions.create = fake_create  # type: ignore[method-assign]
    await gateway.chat(MESSAGES, purpose="unit", thinking=False)
    assert captured["extra_body"] == {"thinking_mode": False}


async def test_vision_role_no_thinking(gateway) -> None:
    fake = ScriptedModel(
        {"internvl3.5-latest": [make_completion("图中是损失曲线", model="internvl3.5-latest")]}
    )
    gateway._create = fake
    resp = await gateway.chat(MESSAGES, role=ModelRole.VISION)
    assert resp.model == "internvl3.5-latest"
    # internvl 不支持 thinking_mode，决策层必须解析为 None
    assert fake.calls[0]["thinking"] is None


async def test_retry_after_429(gateway, no_backoff) -> None:
    fake = ScriptedModel(
        {"intern-s2": [rate_limit_error(), make_completion("recovered")]}
    )
    gateway._create = fake
    resp = await gateway.chat(MESSAGES)
    assert resp.content == "recovered"
    assert resp.attempts == 2
    assert len(fake.calls_for("intern-s2")) == 2


async def test_fallback_chain_on_persistent_500(gateway, no_backoff) -> None:
    fake = ScriptedModel(
        {
            "intern-s2": [server_error()] * 4,
            "intern-s2-preview-35b": [
                make_completion("降级模型应答", model="intern-s2-preview-35b")
            ],
        }
    )
    gateway._create = fake
    resp = await gateway.chat(MESSAGES)

    assert resp.fallback_from == "intern-s2"
    assert resp.model == "intern-s2-preview-35b"
    assert resp.content == "降级模型应答"
    assert len(fake.calls_for("intern-s2")) == 4
    assert len(fake.calls_for("intern-s2-preview-35b")) == 1


async def test_failure_all_chain_raises(gateway, no_backoff) -> None:
    from openai import InternalServerError

    fake = ScriptedModel(
        {
            "intern-s2": [server_error()] * 4,
            "intern-s2-preview-35b": [server_error()] * 2,
            "intern-s1-mini": [server_error()] * 2,
        }
    )
    gateway._create = fake
    with pytest.raises(InternalServerError):
        await gateway.chat(MESSAGES)


async def test_cache_hit_skips_call(gateway) -> None:
    fake = ScriptedModel({"intern-s2": [make_completion("cached-answer")]})
    gateway._create = fake
    r1 = await gateway.chat(MESSAGES)
    r2 = await gateway.chat(MESSAGES)
    assert r1.content == r2.content == "cached-answer"
    assert len(fake.calls) == 1
    assert r2.cached is True
    assert gateway.ledger.summary()["cached_calls"] == 1


async def test_tool_call_response_not_cached(gateway) -> None:
    completion = make_completion(
        "",
        tool_calls=[tool_call_body(name="get_weather", arguments={"city": "SZ"})],
    )
    fake = ScriptedModel({"intern-s2": [completion, completion]})
    gateway._create = fake
    await gateway.chat(MESSAGES)
    await gateway.chat(MESSAGES)
    assert len(fake.calls) == 2  # 工具响应必须每次真实调用，防副作用重复执行


async def test_chat_with_tools_loop(gateway) -> None:
    tool_completion = make_completion(
        "",
        tool_calls=[tool_call_body(name="get_weather", arguments={"city": "Shenzhen"})],
    )
    final_completion = make_completion("深圳今天晴，26°C")
    fake = ScriptedModel({"intern-s2": [tool_completion, final_completion]})
    gateway._create = fake

    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "查询城市天气",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                    "required": ["city"],
                },
            },
        }
    ]

    def executor(name: str, args: dict) -> str:
        assert name == "get_weather"
        assert args["city"] == "Shenzhen"
        return "晴, 26°C"

    result = await gateway.chat_with_tools(MESSAGES, tools, executor)
    assert result.rounds == 2
    assert len(result.executions) == 1
    assert result.response.content == "深圳今天晴，26°C"
    # 第二轮必须带 assistant(tool_calls) + tool 回灌消息
    second_messages = fake.calls[1]["messages"]
    roles = [m["role"] for m in second_messages]
    assert roles[-2:] == ["assistant", "tool"]
    assert second_messages[-2]["tool_calls"][0]["function"]["name"] == "get_weather"


async def test_tool_error_feeds_back(gateway) -> None:
    tool_completion = make_completion("", tool_calls=[tool_call_body(name="bad_tool")])
    final_completion = make_completion("工具失败，我改用推理回答")
    fake = ScriptedModel({"intern-s2": [tool_completion, final_completion]})
    gateway._create = fake

    tools = [
        {
            "type": "function",
            "function": {"name": "bad_tool", "parameters": {"type": "object", "properties": {}}},
        }
    ]

    def executor(name: str, args: dict) -> str:
        raise RuntimeError("kaboom")

    result = await gateway.chat_with_tools(MESSAGES, tools, executor)
    assert result.executions[0].is_error is True
    assert "kaboom" in result.executions[0].result
    assert result.response.content == "工具失败，我改用推理回答"


async def test_max_rounds_cap(gateway) -> None:
    # 每轮都要求调工具；达到上限后补一轮无工具收尾
    comp = make_completion("", tool_calls=[tool_call_body()])
    final = make_completion("收尾答案")
    fake = ScriptedModel({"intern-s2": [comp] * 3 + [final]})
    gateway._create = fake

    def executor(name: str, args: dict) -> str:
        return "ok"

    result = await gateway.chat_with_tools(
        MESSAGES,
        [
            {
                "type": "function",
                "function": {"name": "get_weather", "parameters": {"type": "object"}},
            }
        ],
        executor,
        max_rounds=3,
    )
    assert result.rounds == 3
    assert result.response.content == "收尾答案"
    assert len(fake.calls) == 4  # 3 轮工具 + 1 次收尾


def test_build_vision_messages_local_and_url(tmp_path, gateway) -> None:
    img = tmp_path / "a.png"
    img.write_bytes(PNG_1X1)
    messages = gateway.build_vision_messages("描述这张图", [img, "https://x/y.png"])
    blocks = messages[0]["content"]
    assert blocks[0]["type"] == "text"
    assert blocks[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert blocks[2]["image_url"]["url"] == "https://x/y.png"


async def test_list_models(gateway) -> None:
    async def fake_list() -> SimpleNamespace:
        return SimpleNamespace(
            data=[SimpleNamespace(id="intern-s2"), SimpleNamespace(id="internvl3.5-latest")]
        )

    gateway._client = SimpleNamespace(models=SimpleNamespace(list=fake_list))
    models = await gateway.list_models()
    assert "intern-s2" in models
