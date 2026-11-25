"""书生模型网关真实链路冒烟（TR-2.1）。

前置：在 .env 或环境变量中配置 INTERN_API_KEY。
运行：.venv\\Scripts\\python.exe scripts/smoke_models.py

覆盖：
  1. /models 连通性与模型清单
  2. planner(intern-s2) 推理 + thinking_mode 透传
  3. 确定性缓存命中（第二次零调用）
  4. function-calling 工具回路（get_current_time）
  5. vision(internvl3.5) 多模态图片理解
"""

from __future__ import annotations

import asyncio
import json
import struct
import sys
import time
import zlib
from pathlib import Path

# 允许从仓库根直接运行脚本
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from robo_scientist.config import get_settings  # noqa: E402
from robo_scientist.gateway import ModelGateway  # noqa: E402
from robo_scientist.gateway.models import ModelRole  # noqa: E402


def make_red_png(path: Path, size: int = 64) -> Path:
    """用标准库生成纯红 RGB PNG（避免引入绘图依赖）。"""

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    raw = (b"\x00" + b"\xff\x00\x00" * size) * size
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw))
    png += chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


async def main() -> int:
    settings = get_settings()
    if not settings.api_configured:
        print("FAIL: 未检测到 INTERN_API_KEY。")
        print("      请在 .env 中填写（参考 .env.example），或设置环境变量后重试。")
        return 2

    gateway = ModelGateway()
    failures: list[str] = []

    async def step(name: str, coro) -> object:
        print(f"\n=== {name} ===")
        t0 = time.monotonic()
        try:
            result = await coro
            print(f"[PASS] {name}（{time.monotonic() - t0:.1f}s）")
            return result
        except Exception as exc:  # noqa: BLE001 - 冒烟脚本需收集全部失败
            failures.append(name)
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")
            return None

    # 1. 模型清单
    models = await step("1. GET /models 连通性", gateway.list_models())
    if models:
        print("可用模型:", ", ".join(models[:10]))

    # 2. planner 推理（thinking 默认开启）
    q = "用一句话解释 PPO 目标函数中 clip 比值的作用。"
    r1 = await step(
        "2. planner chat（intern-s2 + thinking_mode）",
        gateway.chat(
            [{"role": "user", "content": q}],
            role=ModelRole.PLANNER,
            max_tokens=512,
            purpose="smoke-planner",
        ),
    )
    if r1:
        print(f"回答: {r1.content[:200]}")
        print(f"model={r1.model} tokens={r1.usage.total_tokens} attempts={r1.attempts}")

    # 3. 缓存命中
    if r1:
        r2 = await step(
            "3. 确定性缓存命中（应零调用）",
            gateway.chat(
                [{"role": "user", "content": q}],
                role=ModelRole.PLANNER,
                max_tokens=512,
                purpose="smoke-planner",
            ),
        )
        if r2:
            assert r2.cached, "第二次调用未命中缓存"
            print("cached=True，token 消耗计为 0（billable）")

    # 4. function-calling 回路
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_current_time",
                "description": "获取当前北京时间",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]

    def executor(name: str, args: dict) -> str:
        if name == "get_current_time":
            return time.strftime("%Y-%m-%d %H:%M:%S %Z")
        raise ValueError(f"unknown tool {name}")

    loop_result = await step(
        "4. function-calling 回路（get_current_time）",
        gateway.chat_with_tools(
            [{"role": "user", "content": "现在几点了？请调用工具获取准确时间。"}],
            tools,
            executor,
            role=ModelRole.PLANNER,
            max_tokens=512,
            purpose="smoke-tools",
        ),
    )
    if loop_result:
        print(
            f"轮次={loop_result.rounds} 工具执行={[e.name for e in loop_result.executions]}"
        )
        print(f"终答: {loop_result.response.content[:200]}")
        if not loop_result.executions:
            failures.append("4. function-calling 未触发工具")
            print("[FAIL] 模型没有调用 get_current_time")

    # 5. vision
    img = make_red_png(settings.robo_data_dir / "smoke" / "red.png")
    v = await step(
        "5. vision 多模态（internvl3.5，纯红测试图）",
        gateway.vision_chat(
            "这张图片的主色调是什么？只回答颜色词。",
            img,
            max_tokens=64,
        ),
    )
    if v:
        print(f"model={v.model} 回答: {v.content.strip()[:80]}")

    # 账本
    print("\n=== 调用账本 ===")
    print(json.dumps(gateway.ledger.summary(), ensure_ascii=False, indent=2))
    await gateway.aclose()

    if failures:
        print(f"\nSMOKE FAILED: {len(failures)} 项失败 -> {failures}")
        return 1
    print("\nSMOKE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
