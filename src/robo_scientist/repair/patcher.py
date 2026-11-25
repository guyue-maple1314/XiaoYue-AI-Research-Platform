"""修复补丁生成与应用（TR-9.1）：LLM 读 traceback+规格 → 最小改动补丁 → 应用重跑。

补丁只能触达 RunSpec 的有限字段（env_id / algorithm / parameters），
应用前在服务端做白名单校验，模型越权字段直接丢弃并留痕。
"""

from __future__ import annotations

from typing import Any

from mcp_servers.rl_lab.schemas import RunResult, RunSpec
from robo_scientist.figure_pipeline.extract import loads_lenient_json
from robo_scientist.gateway.client import ModelGateway
from robo_scientist.gateway.models import ModelRole
from robo_scientist.repair.classifier import ErrorClass

# 可推荐环境白名单（修复 agent 只能从中选择；演示场景锁定为轻量 CPU 环境）
_ENV_PREFIXES = (
    "CartPole",
    "MountainCar",
    "LunarLander",
    "MiniGrid-DoorKey",
    "MiniGrid-Empty",
    "MiniGrid-LavaGap",
    "MiniGrid-Crossing",
)
_ALGO_WHITELIST = ("PPO", "A2C", "DQN")


def env_candidates() -> list[str]:
    """从 gymnasium registry 动态筛选允许的轻量环境（含 minigrid 注册表）。"""
    import gymnasium as gym

    try:
        import minigrid  # noqa: F401 - 触发 MiniGrid 注册
    except ImportError:
        pass
    ids = [eid for eid in gym.envs.registry if str(eid).startswith(_ENV_PREFIXES)]
    return sorted(set(str(i) for i in ids))


PATCH_SYSTEM_PROMPT = """你是 RL 实验修复工程师。实验失败的错误信息与运行规格如下。
请给出【最小改动】修复补丁（JSON），不要改变研究问题本身：
1. changes.env_id：替换环境 id，必须来自下方环境白名单；仅在错误指向环境不存在时给出。
2. changes.algorithm：替换算法，取值 PPO/A2C/DQN；仅在算法不被支持时给出。
3. changes.parameters：完整替换臂参数对象（需要时用它纠正/删除非法参数键）。
4. changes.remove_parameters：字符串数组，从现有参数中删除这些键（如非法类型参数）。
5. 禁止修改 seed、total_timesteps、exp_id。
action 取 "patch"（给出修复）或 "give_up"（无法在参数层面修复）。
严格只输出 JSON，第一个字符必须是 {。JSON 字符串值内严禁出现英文半角双引号，引用/强调一律用中文「」。
{"action": "patch", "changes": {...}, "reason": "一句话说明根因与改法"}"""

_ALLOWED_CHANGE_KEYS = {"env_id", "algorithm", "parameters", "remove_parameters"}


def build_patch_prompt(spec: RunSpec, result: RunResult, klass: ErrorClass) -> str:
    candidates = env_candidates()
    return (
        f"错误分类：{klass.value}\n"
        f"错误信息：{result.error}\n\n"
        f"运行规格（RunSpec）：\n{spec.model_dump_json(indent=2)}\n\n"
        f"失败日志尾部：\n{_tail(_read_failure_log(result), 1500)}\n\n"
        f"环境白名单：\n{', '.join(candidates)}\n"
        f"算法白名单：{', '.join(_ALGO_WHITELIST)}\n\n"
        f"{PATCH_SYSTEM_PROMPT}"
    )


def _read_failure_log(result: RunResult) -> str:
    """读取失败日志尾部（logs.txt）用于修复上下文。"""
    path = result.artifacts.get("logs.txt", "")
    if not path:
        return "（无日志）"
    try:
        from pathlib import Path

        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return "（日志不可读）"


def _tail(text: str, n: int) -> str:
    return text[-n:] if len(text) > n else text


def parse_patch_json(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"未找到 JSON: {text[:200]}")
    return loads_lenient_json(text[start : end + 1])


async def propose_patch(
    gateway: ModelGateway, spec: RunSpec, result: RunResult, klass: ErrorClass
) -> dict[str, Any] | None:
    """LLM 提出补丁；解析失败重试一次；仍失败返回 None（升级）。"""
    prompt = build_patch_prompt(spec, result, klass)
    for attempt in range(2):
        resp = await gateway.chat(
            [{"role": "user", "content": prompt + ("\n\n再次强调：直接输出 JSON，禁止思考过程。" if attempt else "")}],
            role=ModelRole.PLANNER,
            temperature=0.2,
            max_tokens=1024,
            thinking=False,
            use_cache=attempt == 0,
            purpose="repair-patch",
        )
        try:
            patch = parse_patch_json(resp.content)
        except Exception:  # noqa: BLE001 - 解析失败重试
            continue
        if patch.get("action") == "patch" and isinstance(patch.get("changes"), dict):
            return patch
        return patch  # give_up 等显式结论原样返回
    return None


def apply_patch(spec: RunSpec, patch: dict[str, Any]) -> tuple[RunSpec, dict[str, Any]]:
    """应用补丁到 RunSpec（服务端白名单校验），返回（新 spec, diff 留痕）。"""
    changes = patch.get("changes") or {}
    updates: dict[str, Any] = {}
    diff: dict[str, Any] = {}
    dropped_keys: list[str] = []
    for key, value in changes.items():
        if key not in _ALLOWED_CHANGE_KEYS:
            dropped_keys.append(key)
            continue
        if key == "env_id":
            if value in env_candidates():
                updates["env_id"] = value
                diff["env_id"] = [spec.env_id, value]
            else:
                dropped_keys.append(f"env_id={value}(不在白名单)")
        elif key == "algorithm":
            if str(value).upper() in _ALGO_WHITELIST:
                updates["algorithm"] = str(value).upper()
                diff["algorithm"] = [spec.algorithm, str(value).upper()]
            else:
                dropped_keys.append(f"algorithm={value}(不支持)")
        elif key == "parameters":
            if isinstance(value, dict):
                updates["parameters"] = dict(value)
                diff["parameters"] = ["(替换)", value]
            else:
                dropped_keys.append("parameters(非法类型)")
        elif key == "remove_parameters":
            if isinstance(value, list):
                params = dict(spec.parameters)
                removed = []
                for k in value:
                    if k in params:
                        params.pop(k)
                        removed.append(k)
                updates["parameters"] = params
                diff["remove_parameters"] = removed
            else:
                dropped_keys.append("remove_parameters(非法类型)")
    new_spec = spec.model_copy(update=updates) if updates else spec
    if dropped_keys:
        diff["dropped_by_server"] = dropped_keys
    return new_spec, diff