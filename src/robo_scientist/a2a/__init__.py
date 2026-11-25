"""A2A 实验服务（T10）：服务端（experiment-engineer）与客户端封装。"""

from robo_scientist.a2a.client import call_experiment_task, fetch_agent_card
from robo_scientist.a2a.server import build_agent_card, create_app

__all__ = ["build_agent_card", "call_experiment_task", "create_app", "fetch_agent_card"]