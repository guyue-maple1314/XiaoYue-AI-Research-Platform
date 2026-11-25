"""技能库测试（TR-12.1）：7 技能字段校验 + 3 个典型任务触发正确技能 + 运行时注入日志。"""

from __future__ import annotations

from pathlib import Path

from robo_scientist.agents import AgentRuntime
from robo_scientist.gateway.models import GatewayResponse, ModelRole
from robo_scientist.orchestrator.events import EventBus
from robo_scientist.skills import SkillLibrary, load_skill, search_skills

SKILLS_ROOT = Path(__file__).resolve().parent.parent.parent / "skills"

EXPECTED = {
    "systematic_review",
    "falsifiable_hypothesis",
    "controlled_experiment_design",
    "statistical_validation",
    "ablation_design",
    "figure_data_reproduction",
    "experiment_debugging",
}


class _Resp:
    def __init__(self, content: str) -> None:
        self.content = content


class CaptureGateway:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def chat(self, messages, **kwargs):  # noqa: ANN001
        self.calls.append({"messages": messages, "kwargs": kwargs})
        return GatewayResponse(content="ok", model="fake", role=ModelRole.PLANNER)


def test_all_skills_load_with_required_fields():
    lib = SkillLibrary(SKILLS_ROOT)
    assert set(lib.names()) == EXPECTED, f"技能目录不完整：{lib.names()}"
    for name in EXPECTED:
        skill = load_skill(SKILLS_ROOT / name / "SKILL.md")
        assert skill.name == name
        assert len(skill.description) >= 20
        assert skill.triggers, "triggers 必填"
        assert "## 步骤" in skill.body, "正文必须含「步骤」节"
        assert "## 质量检查" in skill.body, "正文必须含「质量检查」节"


def test_three_typical_tasks_trigger_correct_skill():
    lib = SkillLibrary(SKILLS_ROOT)
    cases = [
        ("请先做一次系统性文献综述，检索 PPO 裁剪相关的论文并整理证据。", "systematic_review"),
        ("把这个想法转成可证伪假设，明确 H1/H0、变量与判据。", "falsifiable_hypothesis"),
        ("为已批准假设设计对照实验方案，注意控制变量与混淆。", "controlled_experiment_design"),
    ]
    for query, expected in cases:
        hits = lib.search(query, top_k=2)
        assert hits, f"未命中任何技能：{query}"
        assert expected in {s.name for s in hits}, f"任务'{query[:30]}'应命中 {expected}，实际 {[s.name for s in hits]}"


def test_search_threshold_no_false_trigger():
    lib = SkillLibrary(SKILLS_ROOT)
    assert search_skills(lib.skills, "今天天气不错", top_k=2) == []


async def test_runtime_injects_skill_and_logs_event():
    bus = EventBus()
    gw = CaptureGateway()
    runtime = AgentRuntime(gw, bus, skills_root=SKILLS_ROOT)
    await runtime.speak("检索员", "请做系统性文献综述，检索并整理相关论文。", phase="search",
                        purpose="skill-test")
    # 注入生效：system 内容包含技能块
    system_content = gw.calls[0]["messages"][0]["content"]
    assert "相关科研技能" in system_content and "systematic_review" in system_content
    # 调用日志可见：事件总线含 skill_loader 事件
    skill_events = [e for e in bus.history if e.data.get("tool") == "skill_loader"]
    assert skill_events and "systematic_review" in skill_events[0].data["skills"]


async def test_runtime_no_injection_without_trigger():
    bus = EventBus()
    gw = CaptureGateway()
    runtime = AgentRuntime(gw, bus, skills_root=SKILLS_ROOT)
    await runtime.speak("PI", "裁决一下。", phase="review", purpose="no-skill")
    assert "相关科研技能" not in gw.calls[0]["messages"][0]["content"]
    assert not [e for e in bus.history if e.data.get("tool") == "skill_loader"]