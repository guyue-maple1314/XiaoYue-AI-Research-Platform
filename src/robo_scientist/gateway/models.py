"""模型角色、路由画像与网关数据结构。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ModelRole(StrEnum):
    """模型在科研流水线中的分工。"""

    PLANNER = "planner"  # intern-s2：推理/规划/假设/写作（thinking）
    VISION = "vision"  # internvl3.5：论文图表、实验截图理解
    SEARCH = "search"  # intern-s1-pro：内置联网检索
    LIGHT = "light"  # intern-s2-preview-35b / mini：低成本分类、简单工具步骤


class RoleModelProfile(BaseModel):
    """某角色对应模型的静态画像。"""

    role: ModelRole
    model: str
    supports_thinking: bool = False
    supports_vision: bool = False
    default_max_tokens: int = 4096


# 支持 thinking_mode 的书生模型（API 文档：intern-s2/35b/s1 系列）
_THINKING_CAPABLE = {
    "intern-s2",
    "intern-latest",
    "intern-s2-preview-35b",
    "intern-s2-preview",
    "intern-s1-pro",
    "intern-s1",
    "intern-s1-mini",
}

# 多模态模型
_VISION_CAPABLE = {"internvl3.5-latest", "internvl3.5-241b-a28b", "intern-s1-pro", "intern-s2"}


class ToolCall(BaseModel):
    """模型发起的一次工具调用。"""

    id: str = Field(default="call_0")
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolCallResult(BaseModel):
    """工具执行结果（回灌给模型的 tool message 内容）。"""

    call_id: str
    name: str
    content: str
    is_error: bool = False


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class GatewayResponse(BaseModel):
    """网关统一返回（对 OpenAI 响应的精简封装）。"""

    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    model: str
    role: ModelRole = ModelRole.PLANNER
    finish_reason: str = "stop"
    usage: Usage = Field(default_factory=Usage)
    cached: bool = False
    fallback_from: str | None = None
    attempts: int = 1

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


def model_supports_thinking(model: str) -> bool:
    return model in _THINKING_CAPABLE


def model_supports_vision(model: str) -> bool:
    return model in _VISION_CAPABLE
