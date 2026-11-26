"""七角色与真实节点单元测试：角色契约、状态往返、解析工具、节点级（FakeGateway）。"""

from __future__ import annotations

import json

import pytest

from mcp_servers.rl_lab.schemas import BatchResult, RunMetrics, RunResult, RunSpec
from robo_scientist.agents import ALL_ROLES, AgentRuntime, get_role, role_prompt
from robo_scientist.gateway.models import GatewayResponse, ModelRole
from robo_scientist.orchestrator.events import EventBus
from robo_scientist.orchestrator.real_nodes import (
    RealNodes,
    _parse_queries,
    _parse_review,
    _two_sample_stats,
    hypothesis_to_state,
    state_to_research_hypothesis,
)
from robo_scientist.orchestrator.state import (
    Evidence,
    ExperimentRun,
    ExperimentSpec,
    Paper,
    ProjectMeta,
)
from robo_scientist.planner.schemas import ResearchHypothesis


class ScriptedGateway:
    """按顺序返回脚本化内容；记录调用参数。"""

    def __init__(self, contents: list[str]) -> None:
        self._contents = list(contents)
        self.calls: list[dict] = []

    async def chat(self, messages, **kwargs):  # noqa: ANN001
        self.calls.append({"messages": messages, "kwargs": kwargs})
        content = self._contents.pop(0) if self._contents else ""
        return GatewayResponse(content=content, model="fake", role=kwargs.get("role", ModelRole.PLANNER))


def _meta() -> ProjectMeta:
    return ProjectMeta(thread_id="t1", title="t", question="PPO clip 敏感吗？", scenario="rl")


def _evidence() -> Evidence:
    return Evidence(id="ev1", paper_id="ppo", claim="eps=0.2 稳健", kind="method", page=3,
                    anchor_verified=True)


# ---------------------------------------------------------------- 角色契约

def test_seven_roles_complete_contract():
    assert len(ALL_ROLES) == 7
    for name in ALL_ROLES:
        spec = get_role(name)
        assert spec.description and spec.system_prompt
        assert spec.tools and spec.io_contract
        assert "「」" in spec.system_prompt  # JSON 引号禁令已内置
    assert role_prompt(ALL_ROLES[0]).startswith(get_role(ALL_ROLES[0]).system_prompt[:20])


async def test_runtime_roster_and_event_trace():
    bus = EventBus()
    gw = ScriptedGateway(["答复内容"])
    runtime = AgentRuntime(gw, bus)
    roster = runtime.roster()
    assert len(roster) == 7 and roster[0]["name"] == "PI"

    resp = await runtime.speak("PI", "裁决一下", phase="hypothesize", purpose="test")
    assert resp.content == "答复内容"
    events = [e for e in bus.history if e.type == "agent_message"]
    assert len(events) == 2  # start + done
    assert events[0].data["role"] == "PI" and events[1].data["state"] == "done"
    assert events[1].data["completion_tokens"] == 0


# ---------------------------------------------------------------- 状态往返与解析

def _hypothesis() -> ResearchHypothesis:
    return ResearchHypothesis(
        id="H1", statement="clip_eps=0.2 最优", null_hypothesis="三水平无差异",
        independent_variables=["clip_eps"], dependent_variables=["mean_return"],
        controlled_variables=["lr"], falsification_criteria="p>0.05 拒绝",
        evidence_ids=["ev1"], rationale="r", expected_effect="+10%", priority=8,
    )


def test_hypothesis_roundtrip():
    h = _hypothesis()
    back = state_to_research_hypothesis(hypothesis_to_state(h))
    assert back.id == h.id and back.statement == h.statement
    assert back.null_hypothesis == h.null_hypothesis
    assert back.independent_variables == h.independent_variables
    assert back.evidence_ids == h.evidence_ids and back.priority == h.priority


def test_parse_queries_and_review_loose():
    assert _parse_queries('前言 {"queries": ["a", "b"]} 后话', "fb") == ["a", "b"]
    assert _parse_queries("没有 JSON", "fb") == ["fb"]
    d, c, ch = _parse_review('{"decision": "revise", "comments": "种子不足", "requested_changes": ["加种子"]}')
    assert d == "revise" and "种子" in c and ch == ["加种子"]
    d2, c2, _ = _parse_review("我就是一段没有 JSON 的意见")
    assert d2 == "approve" and c2.startswith("我就是")


def test_two_sample_stats_numeric():
    st = _two_sample_stats([400.0, 420.0], [460.0, 470.0])
    assert "mannwhitneyu" in st and 0 <= st["mannwhitneyu"]["p_value"] <= 1
    assert st["cohens_d"]["value"] > 0  # 处理组更高
    assert _two_sample_stats([], [1.0]) == {}


# ---------------------------------------------------------------- 节点级（FakeGateway / monkeypatch）

async def test_hypothesize_node_selects_top_priority():
    hypotheses_json = json.dumps({"hypotheses": [
        {"id": "H1", "statement": "s1", "null_hypothesis": "h0", "independent_variables": ["clip_eps"],
         "dependent_variables": ["mean_return"], "controlled_variables": [], "expected_effect": "+10%",
         "falsification_criteria": "p>0.05", "evidence_ids": ["ev1"], "rationale": "r", "priority": 9},
        {"id": "H2", "statement": "s2", "null_hypothesis": "h0", "independent_variables": ["lr"],
         "dependent_variables": ["mean_return"], "controlled_variables": [], "expected_effect": "+5%",
         "falsification_criteria": "p>0.05", "evidence_ids": ["ev1"], "rationale": "r", "priority": 5},
    ]}, ensure_ascii=False)
    gw = ScriptedGateway([hypotheses_json, "选定 H1：效应更大且可验证。"])
    bus = EventBus()
    nodes = RealNodes(bus, gw)
    out = await nodes.hypothesize({"meta": _meta(), "evidences": [_evidence()]})
    assert out["hypotheses"][0].id == "H1"
    assert out["hypotheses"][0].variables["priority"] == 9
    assert any(e.type == "agent_message" and e.data.get("role") == "PI" for e in bus.history)


async def test_execute_node_maps_batch_to_runs(monkeypatch):
    import mcp_servers.rl_lab.service as service_mod

    dsl_json = json.dumps({
        "id": "EXP-T", "name": "t", "env_id": "CartPole-v1", "algorithm": "PPO",
        "arms": [{"name": "base", "role": "control", "parameters": {}},
                 {"name": "treat", "role": "treatment", "parameters": {}}],
        "seeds": [0, 1], "n_repeats": 2, "metrics": ["mean_return"],
    })

    def _spec(arm: str, seed: int) -> RunSpec:
        return RunSpec(exp_id="EXP-T", arm_name=arm, arm_role="control" if arm == "base" else "treatment",
                       seed=seed, env_id="CartPole-v1", algorithm="PPO", total_timesteps=100)

    async def fake_run_dsl(self, dsl, **kwargs):  # noqa: ANN001
        results = [
            RunResult(spec=_spec("base", 0), status="success",
                      metrics=RunMetrics(mean_return=100.0, success_rate=0.5),
                      artifacts={"metrics.json": "/tmp/m0.json"}),
            RunResult(spec=_spec("treat", 1), status="failed", error="boom"),
        ]
        return BatchResult(exp_id=dsl.id, n_runs=2, n_success=1, n_failed=1,
                           duration_sec=1.0, results=results, summary_dir="/tmp/exp")

    monkeypatch.setattr(service_mod.RLLabService, "run_dsl", fake_run_dsl)
    bus = EventBus()
    nodes = RealNodes(bus, ScriptedGateway([]))
    plan = ExperimentSpec(id="EXP-T", name="t", env_id="CartPole-v1", algorithm="PPO",
                          seeds=[0, 1], dsl_json=dsl_json)
    out = await nodes.execute({"meta": _meta(), "plan": plan})
    runs = out["runs"]
    assert len(runs) == 2
    assert runs[0].id == "EXP-T/base/seed0" and runs[0].status == "success"
    assert runs[0].metrics["mean_return"] == 100.0
    assert runs[1].status == "failed" and runs[1].error == "boom"


async def test_plan_applies_demo_budget(monkeypatch):
    """演示预算：arm 参数里的 total_timesteps 与 budget 同步改写，审批卡与实际执行一致。"""
    import robo_scientist.orchestrator.real_nodes as rn
    from robo_scientist.planner.schemas import ArmConfig, ExperimentDSL

    dsl = ExperimentDSL(
        id="EXP-D", name="d", env_id="CartPole-v1", algorithm="PPO",
        arms=[
            ArmConfig(name="base", role="control",
                      parameters={"total_timesteps": 200000, "vf_coef": 0.5}),
            ArmConfig(name="treat", role="treatment",
                      parameters={"total_timesteps": 200000, "vf_coef": 1.0}),
        ],
        seeds=[0, 1, 2], n_repeats=3, metrics=["mean_return"],
        primary_metric="mean_return",
    )
    hyp = ResearchHypothesis(
        id="H1", statement="vf_coef 影响稳定性", null_hypothesis="无影响",
        independent_variables=["vf_coef"], dependent_variables=["mean_return"],
        falsification_criteria="p>0.05", evidence_ids=["ev1"],
    )

    async def fake_generate(gateway, h, evidences, *, scenario="rl"):  # noqa: ANN001
        return dsl, h, [], 1

    monkeypatch.setattr(rn, "generate_valid_design", fake_generate)
    nodes = RealNodes(EventBus(), ScriptedGateway([]), demo_timesteps=600, demo_seeds=[0, 1])
    out = await nodes.plan({
        "meta": _meta(), "hypotheses": [hypothesis_to_state(hyp)], "evidences": [],
    })
    spec = out["plan"]
    got = json.loads(spec.dsl_json) if isinstance(spec.dsl_json, str) else spec.dsl_json
    assert got["budget"]["total_timesteps"] == 600
    assert got["budget"]["max_runs"] == 4
    assert got["seeds"] == [0, 1] and got["n_repeats"] == 2
    assert [a["parameters"]["total_timesteps"] for a in got["arms"]] == [600, 600]
    assert got["arms"][0]["parameters"]["vf_coef"] == 0.5  # 其它参数不被覆盖
    assert "演示预算" in got["notes"]


async def test_write_prompt_carries_experiment_facts(tmp_path):
    """撰写提示必须带真实实验规模，防止正文编造种子数/步数/run 数。"""
    from robo_scientist.orchestrator.state import AnalysisResult

    dsl = json.dumps({
        "arms": [
            {"name": "base", "role": "control"},
            {"name": "treat", "role": "treatment"},
        ],
        "budget": {"total_timesteps": 600, "max_runs": 4},
    })
    gw = ScriptedGateway(["## 摘要\n\n结论 [ev1]。\n"])
    nodes = RealNodes(EventBus(), gw, data_dir=tmp_path)
    hyp = ResearchHypothesis(
        id="H1", statement="s", null_hypothesis="h0",
        independent_variables=["vf_coef"], dependent_variables=["mean_return"],
        falsification_criteria="p>0.05", evidence_ids=["ev1"],
    )
    state = {
        "meta": _meta(),
        "hypotheses": [hypothesis_to_state(hyp)],
        "evidences": [_evidence()],
        "papers": [Paper(id="arxiv:1", title="t")],
        "plan": ExperimentSpec(
            id="EXP", name="e", env_id="CartPole-v1", algorithm="PPO",
            seeds=[0, 1], budget={"total_timesteps": 600}, dsl_json=dsl,
        ),
        "runs": [
            ExperimentRun(id="EXP/base/seed0", spec_id="EXP", seed=0,
                          status="success", metrics={"mean_return": 100.0}),
            ExperimentRun(id="EXP/treat/seed0", spec_id="EXP", seed=0,
                          status="success", metrics={"mean_return": 120.0}),
        ],
        "analyses": [AnalysisResult(hypothesis_id="H1", supported=False,
                                   effect_summary="无显著差异")],
        "reviews": [],
    }
    await nodes.write(state)
    prompt = gw.calls[0]["messages"][-1]["content"]
    assert "实验事实" in prompt
    assert "每 run 训练步数 600" in prompt
    assert "每臂随机种子 2 个（[0, 1]）" in prompt
    assert "实际完成 run 共 2 条" in prompt
    assert "CartPole-v1" in prompt


async def test_analyze_node_produces_stats():
    runs = [
        ExperimentRun(id="EXP/base/seed0", spec_id="EXP", seed=0, status="success",
                      metrics={"mean_return": 400.0}),
        ExperimentRun(id="EXP/base/seed1", spec_id="EXP", seed=1, status="success",
                      metrics={"mean_return": 420.0}),
        ExperimentRun(id="EXP/treat/seed0", spec_id="EXP", seed=0, status="success",
                      metrics={"mean_return": 460.0}),
        ExperimentRun(id="EXP/treat/seed1", spec_id="EXP", seed=1, status="success",
                      metrics={"mean_return": 470.0}),
    ]
    gw = ScriptedGateway(["效应方向为正；样本量偏小，需扩大种子数确认。"])
    bus = EventBus()
    nodes = RealNodes(bus, gw)
    out = await nodes.analyze({
        "meta": _meta(),
        "runs": runs,
        "hypotheses": [hypothesis_to_state(_hypothesis())],
    })
    analysis = out["analyses"][0]
    assert analysis.hypothesis_id == "H1"
    assert any(t["name"] == "mannwhitneyu" for t in analysis.statistical_tests)
    assert any(t["name"] == "cohens_d" for t in analysis.statistical_tests)
    assert "样本量" in analysis.effect_summary


async def test_read_node_fresh_deepread_path(tmp_path, monkeypatch):
    """回归：新论文（缓存 miss）精读路径不得崩溃（dropped_findings 是 int 计数）。"""
    import robo_scientist.orchestrator.real_nodes as rn_mod
    from robo_scientist.reader.schemas import DeepReadResult, EvidenceAnchor, Finding

    async def fake_deep_read(gateway, pdf_path, paper_id, **kwargs):  # noqa: ANN001
        return DeepReadResult(
            paper_id=paper_id, title="T",
            findings=[Finding(statement="s", kind="claim",
                              anchor=EvidenceAnchor(kind="page_quote", page=1, quote="q"))],
            dropped_findings=2,
        )

    monkeypatch.setattr(rn_mod, "deep_read_paper", fake_deep_read)
    pdf = tmp_path / "papers" / "x.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"%PDF-1.4")
    nodes = RealNodes(EventBus(), ScriptedGateway([]), data_dir=tmp_path)
    out = await nodes.read({
        "meta": _meta(),
        "papers": [Paper(id="arxiv:x", title="X", pdf_path=str(pdf))],
    })
    assert len(out["evidences"]) == 1
    assert out["evidences"][0].paper_id == "arxiv:x"
    assert (tmp_path / "deep_reads" / "x_deepread.json").exists()


def _huge_dsl(arms: int, seeds: list[int], timesteps: int) -> str:
    return json.dumps({
        "id": "EXP-HUGE", "name": "huge", "env_id": "CartPole-v1", "algorithm": "PPO",
        "arms": [
            {"name": f"arm{i}", "role": "treatment" if i else "control",
             "parameters": {"total_timesteps": timesteps}}
            for i in range(arms)
        ],
        "seeds": seeds, "n_repeats": 1, "metrics": ["mean_return"],
        "budget": {"total_timesteps": timesteps, "max_runs": arms * len(seeds)},
    })


async def test_execute_guard_blocks_oversized_plan():
    """安全护栏：历史超大方案（如 4 臂 × 11 种子 × 20 万步）必须被拒绝，避免跑满机器。"""
    nodes = RealNodes(EventBus(), ScriptedGateway([]))
    plan = ExperimentSpec(
        id="EXP-HUGE", name="huge", env_id="CartPole-v1", algorithm="PPO",
        seeds=list(range(11)), dsl_json=_huge_dsl(4, list(range(11)), 200000),
    )
    with pytest.raises(RuntimeError) as ei:
        await nodes.execute({"meta": _meta(), "plan": plan})
    assert "安全上限" in str(ei.value) and "44" in str(ei.value)


async def test_execute_guard_skips_demo_budget(monkeypatch):
    """演示预算会收敛规模，护栏不得误伤演示模式。"""
    import mcp_servers.rl_lab.service as service_mod

    captured: dict = {}

    async def fake_run_dsl(self, dsl, **kwargs):  # noqa: ANN001
        captured["timesteps"] = kwargs.get("timesteps_override")
        return BatchResult(exp_id=dsl.id, n_runs=0, n_success=0, n_failed=0,
                           duration_sec=0.0, results=[], summary_dir="/tmp/exp")

    monkeypatch.setattr(service_mod.RLLabService, "run_dsl", fake_run_dsl)
    nodes = RealNodes(EventBus(), ScriptedGateway([]), demo_timesteps=600, demo_seeds=[0, 1])
    plan = ExperimentSpec(
        id="EXP-HUGE", name="huge", env_id="CartPole-v1", algorithm="PPO",
        seeds=list(range(11)), dsl_json=_huge_dsl(4, list(range(11)), 200000),
    )
    out = await nodes.execute({"meta": _meta(), "plan": plan})
    assert out["runs"] == []
    assert captured["timesteps"] == 600