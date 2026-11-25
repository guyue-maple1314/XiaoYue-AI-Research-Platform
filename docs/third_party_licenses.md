# 第三方依赖与许可证登记

> 随开发推进持续更新；交付前由 T20 逐项复核。

| 依赖 | 用途 | 许可证 | 备注 |
|---|---|---|---|
| langgraph / langchain-core | 智能体编排 | MIT | T3 引入 |
| mcp (Model Context Protocol SDK) | 工具协议 | Apache-2.0 | T4 引入 |
| a2a-sdk | 智能体间协议 | Apache-2.0 | T10 引入 |
| fastapi / uvicorn / sse-starlette | 后端 | MIT / BSD | T15 引入 |
| openai (Python SDK) | 书生 API 兼容客户端 | MIT | T2 引入 |
| pydantic / pydantic-settings | 数据模型/配置 | MIT | 核心 |
| httpx / tenacity / structlog / typer | HTTP/重试/日志/CLI | BSD / MIT / Apache-2.0 / MIT | 核心 |
| pymupdf | PDF 解析 | AGPL-3.0（商业注意） | 仅本参赛项目使用；交付文档说明替代方案(pdfplumber, Apache) |
| gymnasium / minigrid | RL 环境 | MIT / Apache-2.0 | T8 |
| stable-baselines3 / torch | RL 算法 | MIT / BSD-3 | T8（重型 extras） |
| matplotlib / scipy / pandas / statsmodels | 统计绘图 | PSF/BSD 等 | T8/T11 |
| chromadb | 向量记忆 | Apache-2.0 | T14 |
| ROS2 / Gazebo / Nav2 / TurtleBot3 | 场景 B | Apache-2.0 / BSD | T17，容器隔离分发 |
| Next.js / React / Tailwind / shadcn-ui | 前端 | MIT 等 | T16 |
| React Flow | 拓扑/谱系图 | MIT | T16 |

注意：PyMuPDF 当前版本为 AGPL-3.0，若赛后商业化需替换为 pdfplumber(Apache-2.0) 或获取商业授权。
