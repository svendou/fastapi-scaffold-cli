"""容器健康检查：python -m src.healthcheck [--ready]

端口从 settings 读取，修改 SERVER__PORT 后无需同步改 Dockerfile / compose。
"""

import sys
import urllib.request

from src.config.settings import get_settings


def main() -> int:
    path = "/health/ready" if "--ready" in sys.argv else "/health/live"
    url = f"http://127.0.0.1:{get_settings().server.port}{path}"
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return 0 if response.status == 200 else 1
    except Exception as exc:
        print(f"healthcheck failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
