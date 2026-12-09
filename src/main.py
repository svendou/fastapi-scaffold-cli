"""应用入口：创建 ASGI 应用；main() 按 settings.server 启动 uvicorn。

本地与容器使用同一启动方式：python -m src.main
（也可用 FastAPI CLI：fastapi dev / fastapi run，入口见 pyproject 的 [tool.fastapi]）
"""

import sys
from pathlib import Path

# PyCharm “运行当前文件”时补全项目根目录到导入路径
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn

from src.api.app import create_app
from src.config.settings import get_settings

SRC_DIR = Path(__file__).resolve().parent


app = create_app()


def main() -> None:
    settings = get_settings()
    server = settings.server
    uvicorn.run(
        "src.main:app",
        host=server.host,
        port=server.port,
        reload=server.reload,
        reload_dirs=[str(SRC_DIR)] if server.reload else None,
        workers=None if server.reload else server.workers,
        backlog=server.backlog,
        limit_concurrency=server.limit_concurrency,
        limit_max_requests=server.limit_max_requests,
        timeout_keep_alive=server.timeout_keep_alive,
        timeout_graceful_shutdown=server.timeout_graceful_shutdown,
        proxy_headers=server.proxy_headers,
        forwarded_allow_ips=server.forwarded_allow_ips,
        access_log=server.access_log,
        log_level=settings.logging.level.lower(),
        log_config=None,  # 交给 loguru 接管，避免 uvicorn 覆盖日志配置
        server_header=False,
    )


if __name__ == "__main__":
    main()
