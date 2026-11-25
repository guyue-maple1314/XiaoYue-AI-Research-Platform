"""API 服务入口：`robo-api` 或 `python -m robo_scientist.api.server`。"""

from __future__ import annotations

import uvicorn

from robo_scientist.api.app import create_app
from robo_scientist.config import get_settings


def main() -> None:
    settings = get_settings()
    app = create_app(settings=settings)
    print(
        f"RoboScientist API → http://{settings.robo_api_host}:{settings.robo_api_port}"
        f"（工作台 http://127.0.0.1:{settings.robo_api_port}/）"
    )
    uvicorn.run(app, host=settings.robo_api_host, port=settings.robo_api_port)


if __name__ == "__main__":
    main()
