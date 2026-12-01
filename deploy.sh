#!/usr/bin/env bash
# =============================================================================
# deploy.sh — 单机 Docker Compose 部署工具（在 Linux 服务器上运行）
#
#   ./deploy.sh deploy [--no-cache]   构建 → 备份 → 迁移 → 滚动替换 → 健康检查，失败自动回滚
#   ./deploy.sh rollback              回滚到上一次成功部署的镜像
#   ./deploy.sh migrate               仅执行数据库迁移（使用当前镜像）
#   ./deploy.sh backup                备份 PostgreSQL 到 backups/
#   ./deploy.sh status | logs [服务] [行数] | restart [服务] | stop | shell [服务] | prune
#
# 设计要点
#   1. 迁移在切换流量之前、用新镜像以一次性容器执行；迁移失败则旧版本继续服务，零影响
#   2. 每次成功部署把镜像额外打上 :previous 与 :<git sha> 标签，回滚只需重新打标签
#   3. 迁移前自动备份数据库；迁移必须向后兼容（先加后删），否则镜像回滚后旧代码可能不可用
#   4. 并发保护：同一时间只允许一个部署进程
# =============================================================================

if [ -z "${BASH_VERSION:-}" ]; then exec bash "$0" "$@"; fi
set -Eeuo pipefail

readonly PROJECT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
cd "$PROJECT_DIR"

readonly COMPOSE_FILE="${COMPOSE_FILE:-compose.yml}"
readonly IMAGE_NAME="${IMAGE_NAME:-fastapi-app}"
readonly APP_SERVICES=(api worker)
readonly WAIT_TIMEOUT="${WAIT_TIMEOUT:-180}"
readonly BACKUP_DIR="${BACKUP_DIR:-$PROJECT_DIR/backups}"
readonly BACKUP_KEEP="${BACKUP_KEEP:-10}"
readonly BACKUP_BEFORE_MIGRATE="${BACKUP_BEFORE_MIGRATE:-1}"
readonly MIN_FREE_GB="${MIN_FREE_GB:-3}"
readonly LOCK_FILE="$PROJECT_DIR/.deploy.lock"
export IMAGE_NAME

# ---------------------------------------------------------------- 输出工具 ---
if [[ -t 1 ]]; then C_G=$'\033[32m' C_Y=$'\033[33m' C_R=$'\033[31m' C_B=$'\033[1;36m' C_0=$'\033[0m'
else C_G='' C_Y='' C_R='' C_B='' C_0=''; fi
log()  { printf '%s[%s]%s %s\n' "$C_G" "$(date '+%F %T')" "$C_0" "$*"; }
warn() { printf '%s[WARN]%s %s\n' "$C_Y" "$C_0" "$*" >&2; }
die()  { printf '%s[ERROR]%s %s\n' "$C_R" "$C_0" "$*" >&2; exit 1; }
step() { printf '\n%s==> %s%s\n' "$C_B" "$*" "$C_0"; }
trap 'warn "第 ${LINENO} 行命令失败：${BASH_COMMAND}"' ERR

compose() { docker compose -f "$COMPOSE_FILE" "$@"; }

# ---------------------------------------------------------------- 前置检查 ---
preflight() {
    command -v docker >/dev/null 2>&1 || die "未安装 docker"
    docker compose version >/dev/null 2>&1 || die "需要 Docker Compose v2（docker compose）"
    docker info >/dev/null 2>&1 || die "Docker 守护进程未运行或当前用户无权限"
    [[ -f "$COMPOSE_FILE" ]] || die "找不到 $COMPOSE_FILE"
    [[ -f .env ]] || die "缺少 .env：cp .env.example .env 并填写（或用 scripts/new_project.py 生成）"
    grep -Eq '^(AUTH__SECRET_KEY|POSTGRES_PASSWORD|REDIS_PASSWORD)=CHANGE_ME' .env \
        && die ".env 中仍有 CHANGE_ME 占位值，请先替换为随机密钥"
    compose config --quiet || die "compose 配置校验失败"
    [[ "$WAIT_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || die "WAIT_TIMEOUT 必须是正整数"

    local free_gb
    free_gb=$(df -Pk "$PROJECT_DIR" | awk 'NR==2 {print int($4/1024/1024)}')
    (( free_gb >= MIN_FREE_GB )) || die "磁盘剩余 ${free_gb}GB，低于 ${MIN_FREE_GB}GB，请先执行 ./deploy.sh prune"
}

acquire_lock() {
    if command -v flock >/dev/null 2>&1; then
        exec 9>"$LOCK_FILE"
        flock -n 9 || die "已有部署正在进行"
    else
        mkdir "$LOCK_FILE.d" 2>/dev/null || die "已有部署正在进行（如确认无进程，删除 $LOCK_FILE.d）"
        trap 'rmdir "$LOCK_FILE.d" 2>/dev/null || true' EXIT
    fi
}

image_exists() { docker image inspect "$1" >/dev/null 2>&1; }
git_rev()      { git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S; }

# ---------------------------------------------------------------- 数据库 ---
backup_db() {
    mkdir -p "$BACKUP_DIR"
    compose up -d --wait postgres >/dev/null
    local file="$BACKUP_DIR/appdb_$(date +%Y%m%d_%H%M%S).sql.gz"
    log "备份数据库 → $file"
    compose exec -T postgres pg_dump -U app -d appdb --no-owner --clean --if-exists \
        | gzip > "$file.part" || { rm -f "$file.part"; die "数据库备份失败"; }
    mv "$file.part" "$file"
    # 只保留最近 BACKUP_KEEP 份
    ls -1t "$BACKUP_DIR"/appdb_*.sql.gz 2>/dev/null | tail -n +"$((BACKUP_KEEP + 1))" | xargs -r rm -f
}

run_migrations() {
    log "执行数据库迁移（一次性容器：alembic upgrade head）"
    compose --profile tools run --rm --no-deps migrate
}

# ---------------------------------------------------------------- 部署 ---
switch_to() {
    # 把指定镜像设为 :latest 并滚动替换应用容器，等待健康检查通过
    local image="$1"
    docker tag "$image" "$IMAGE_NAME:latest"
    compose up -d --no-build --pull never --remove-orphans \
        --wait --wait-timeout "$WAIT_TIMEOUT" "${APP_SERVICES[@]}"
}

deploy() {
    local build_args=()
    [[ "${1:-}" == "--no-cache" ]] && build_args=(--pull --no-cache)

    preflight
    acquire_lock
    local started=$SECONDS rev candidate
    rev=$(git_rev)
    candidate="$IMAGE_NAME:$rev"

    step "1/5 构建镜像 $candidate"
    IMAGE_TAG="$rev" compose build "${build_args[@]}" api
    image_exists "$candidate" || die "构建产物 $candidate 不存在"

    step "2/5 启动依赖服务"
    compose up -d --wait --wait-timeout "$WAIT_TIMEOUT" postgres redis

    step "3/5 备份 + 迁移"
    [[ "$BACKUP_BEFORE_MIGRATE" == "1" ]] && backup_db
    if ! IMAGE_TAG="$rev" run_migrations; then
        die "迁移失败，旧版本未受影响、仍在运行。修复后重新部署"
    fi

    step "4/5 切换到新版本"
    # 记录当前正在运行的镜像，作为回滚目标
    if image_exists "$IMAGE_NAME:latest"; then
        docker tag "$IMAGE_NAME:latest" "$IMAGE_NAME:previous"
    fi
    if ! switch_to "$candidate"; then
        warn "新版本未通过健康检查，最近日志："
        compose logs --tail 80 "${APP_SERVICES[@]}" || true
        if image_exists "$IMAGE_NAME:previous"; then
            warn "自动回滚到 $IMAGE_NAME:previous"
            switch_to "$IMAGE_NAME:previous" || die "回滚失败，请人工介入（./deploy.sh logs）"
            die "部署失败，已回滚到上一版本。注意：数据库迁移已执行，需确认旧代码兼容新表结构"
        fi
        die "部署失败，且没有可回滚的版本"
    fi

    step "5/5 就绪检查"
    compose exec -T api python -m src.healthcheck --ready || warn "就绪检查未通过（数据库/缓存异常），请检查日志"
    compose ps
    log "部署完成：$candidate（耗时 $((SECONDS - started))s）"
}

rollback() {
    preflight
    acquire_lock
    image_exists "$IMAGE_NAME:previous" || die "没有 $IMAGE_NAME:previous，无法回滚"
    local current
    current=$(docker image inspect -f '{{.Id}}' "$IMAGE_NAME:latest" 2>/dev/null || true)
    step "回滚到 $IMAGE_NAME:previous"
    switch_to "$IMAGE_NAME:previous" || die "回滚失败，请人工介入"
    # 交换标签：再次执行 rollback 可回到回滚前的版本
    [[ -n "$current" ]] && docker tag "$current" "$IMAGE_NAME:previous"
    compose ps
    log "回滚完成。数据库结构不会自动回退，如需降级请手动执行 alembic downgrade"
}

prune() {
    log "清理悬空镜像与构建缓存（保留 latest / previous 及最近的 sha 标签）"
    docker image prune -f
    docker builder prune -f --filter 'until=168h'
    docker image ls "$IMAGE_NAME" --format '{{.Tag}}' \
        | grep -Ev '^(latest|previous)$' | tail -n +6 \
        | xargs -r -I{} docker image rm "$IMAGE_NAME:{}" || true
}

usage() {
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
    cat <<EOF

可调环境变量：COMPOSE_FILE IMAGE_NAME WAIT_TIMEOUT BACKUP_DIR BACKUP_KEEP
             BACKUP_BEFORE_MIGRATE(1/0) MIN_FREE_GB
EOF
}

# ---------------------------------------------------------------- 入口 ---
cmd="${1:-help}"
shift || true
case "$cmd" in
    deploy)   deploy "$@" ;;
    rollback) rollback ;;
    migrate)  preflight; acquire_lock; run_migrations ;;
    backup)   preflight; backup_db ;;
    status)   compose ps ;;
    logs)     compose logs --tail "${2:-200}" -f "${1:-api}" ;;
    restart)  preflight; acquire_lock; compose restart "${1:-api}" ;;
    stop)     acquire_lock; compose stop ;;
    shell)    compose exec "${1:-api}" sh ;;
    prune)    prune ;;
    help|-h|--help) usage ;;
    *) usage >&2; exit 2 ;;
esac
