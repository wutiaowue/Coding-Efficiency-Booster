"""启动环境预检：Docker 可用性与 DeepSeek 必要配置。"""

from __future__ import annotations

import asyncio

from app.config import AppSettings


def _checkDockerSync() -> dict[str, str | None]:
    try:
        import docker

        client = docker.from_env(timeout=5)
        try:
            client.ping()
        finally:
            client.close()
        return {"status": "available", "message": None}
    except Exception:
        # 不向前端暴露内部错误与路径
        return {
            "status": "unavailable",
            "message": "无法连接 Docker 守护进程，请确认 Docker Desktop 已启动",
        }


def _checkDeepSeekSync(settings: AppSettings) -> dict[str, str | None]:
    if settings.deepseek_api_key.strip():
        return {"status": "configured", "message": None}
    return {
        "status": "not_configured",
        "message": "未配置 DEEPSEEK_API_KEY，请在 backend/.env 中补充后重启服务",
    }


class PreflightService:
    def __init__(self, settings: AppSettings) -> None:
        self._settings = settings

    async def check(self) -> dict[str, dict[str, str | None]]:
        dockerState, deepseekState = await asyncio.gather(
            asyncio.to_thread(_checkDockerSync),
            asyncio.to_thread(_checkDeepSeekSync, self._settings),
        )
        return {"docker": dockerState, "deepseek": deepseekState}
