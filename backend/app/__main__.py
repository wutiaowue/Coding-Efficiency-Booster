"""本地启动入口：强制使用配置中的回环地址与单 worker。"""

from __future__ import annotations

import uvicorn

from app.config import AppSettings
from app.core.runtime import validateStartup
from app.main import app


def main() -> None:
    settings = AppSettings()
    validateStartup(settings)
    uvicorn.run(app, host=settings.app_host, port=settings.app_port, workers=1)


if __name__ == "__main__":
    main()
