# syntax=docker/dockerfile:1
# ============================================================================
# 两阶段构建
#   builder : 官方 astral/uv 镜像（https://hub.docker.com/r/astral/uv），只负责安装依赖
#   runtime : 纯 Python slim 镜像，不带 uv / 编译工具，体积更小、攻击面更小
# 两个镜像必须是同一 Python 小版本 + 同一 Debian 发行版（trixie），虚拟环境才能直接复制
# ============================================================================
ARG UV_IMAGE=astral/uv:python3.11-trixie-slim
ARG PYTHON_IMAGE=python:3.11-slim-trixie

# ---------------------------------------------------------------- builder ---
FROM ${UV_IMAGE} AS builder

ARG UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/
ENV UV_DEFAULT_INDEX=${UV_DEFAULT_INDEX} \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_HTTP_TIMEOUT=300 \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

# 只挂载依赖清单：源码改动不会让依赖层缓存失效
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# ---------------------------------------------------------------- runtime ---
FROM ${PYTHON_IMAGE} AS runtime

ARG APT_MIRROR=mirrors.aliyun.com
# tzdata：让 TZ 生效；不安装任何编译工具
RUN sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    TZ=Asia/Shanghai \
    # 限制 glibc malloc arena 数量：线程池场景下可显著抑制 RSS 只增不减（“伪内存泄漏”）
    MALLOC_ARENA_MAX=2 \
    APP__ENV=prod

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app config.toml alembic.ini ./
COPY --chown=app:app alembic ./alembic
COPY --chown=app:app app ./app

USER app
EXPOSE 18089
STOPSIGNAL SIGTERM

# 端口从配置读取，修改 SERVER__PORT 无需改这里
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-m", "app.healthcheck"]

# 所有 uvicorn 参数（workers、limit_max_requests、优雅关闭等）统一来自 settings.server，
# 通过 config.toml 或 SERVER__XXX 环境变量调整，不在这里硬编码
CMD ["python", "-m", "app.main"]
