# RoboScientist 核心服务镜像（API + 编排 + MCP 客户端）
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 先装依赖（利用层缓存）
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --upgrade pip && pip install -e ".[orchestrator,mcp,api,literature,rl]"

# 工作台静态前端 + 技能库 + 复现脚本（RUNBOOK 方式 A 需 scripts/run_dsl.py）
COPY frontend ./frontend
COPY skills ./skills
COPY scripts ./scripts

EXPOSE 8000
CMD ["uvicorn", "robo_scientist.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
