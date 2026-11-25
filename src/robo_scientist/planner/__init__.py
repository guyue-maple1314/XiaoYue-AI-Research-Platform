"""T7：假设生成与实验方案 DSL（FR-13/14/15，TR-7.1/7.2）。"""

from robo_scientist.planner.design import generate_design, generate_valid_design, parse_design_json
from robo_scientist.planner.hypothesis import (
    generate_hypotheses,
    parse_hypotheses_json,
    render_evidence_context,
)
from robo_scientist.planner.power import fill_suggested_repeats, suggested_repeats
from robo_scientist.planner.render import render_design, render_hypothesis
from robo_scientist.planner.schemas import (
    ArmConfig,
    Budget,
    ExperimentDSL,
    PowerConfig,
    ResearchHypothesis,
    StoppingCondition,
)
from robo_scientist.planner.validator import (
    Violation,
    is_valid,
    validate_dsl,
    validate_hypothesis,
)

__all__ = [
    "ArmConfig",
    "Budget",
    "ExperimentDSL",
    "PowerConfig",
    "ResearchHypothesis",
    "StoppingCondition",
    "Violation",
    "fill_suggested_repeats",
    "generate_design",
    "generate_valid_design",
    "generate_hypotheses",
    "is_valid",
    "parse_design_json",
    "parse_hypotheses_json",
    "render_design",
    "render_evidence_context",
    "render_hypothesis",
    "suggested_repeats",
    "validate_dsl",
    "validate_hypothesis",
]
