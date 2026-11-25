"""ASGI 入口别名：`uvicorn robo_scientist.api.main:app`（Docker/compose 与一键复现使用）。"""

from __future__ import annotations

from robo_scientist.api.app import create_app

app = create_app()
