#!/usr/bin/env bash
# =============================================================================
# deploy.sh — 单机 Docker Compose 部署工具（在 Linux 服务器上运行）
#   ./deploy.sh                      打开交互菜单，用 ↑/↓ 选择，回车执行
#   ./deploy.sh deploy [--no-cache] [--strict-ready]   构建 → 替换容器 → 就绪检查
#   ./deploy.sh rollback              回滚到上一次成功部署的镜像
#   ./deploy.sh migrate               手动执行数据库迁移（使用当前镜像；未启用数据库时跳过）
#   ./deploy.sh mirror [HTTPS地址]    配置本机 Docker Hub 加速，默认使用 DaoCloud
#   ./deploy.sh status | logs [服务] [行数] | restart [服务] | stop | shell [服务] | prune
#
# 设计要点
#   1. 只部署应用本身。数据库 / Redis 由你自行提供：在 config.toml 中开启，在 .env 中填写连接地址；
#      本脚本不部署、不备份它们
#   2. 数据库开启后由维护者管理表结构，使用 migrate 命令手动执行当前镜像中的迁移
#   3. 构建使用临时 :candidate 标签；用 :latest 和 :previous 记录当前和上一版
#   4. 迁移必须向后兼容（先加后删），否则镜像回滚后旧代码可能不可用；迁移前请自行备份数据库
# =============================================================================

if [ -z "${BASH_VERSION:-}" ]; then exec bash "$0" "$@"; fi
set -Eeuo pipefail

readonly PROJECT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
cd "$PROJECT_DIR"

readonly COMPOSE_FILE="${COMPOSE_FILE:-compose.yml}"
readonly WAIT_TIMEOUT="${WAIT_TIMEOUT:-180}"
readonly MIN_FREE_GB="${MIN_FREE_GB:-3}"
readonly LOCK_FILE="$PROJECT_DIR/.deploy.lock"
readonly TRANSACTION_FILE="$LOCK_FILE.transaction"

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
    [[ -f .env ]] || die "缺少 .env：请在项目根目录创建 .env，并填写当前部署环境的配置"
    compose config --quiet || die "compose 配置校验失败"
    [[ "$WAIT_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || die "WAIT_TIMEOUT 必须是正整数"
}

check_build_space() {
    local free_gb
    [[ "$MIN_FREE_GB" =~ ^(0|[1-9][0-9]*)$ ]] || die "MIN_FREE_GB 必须是非负整数"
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

# 从该项目的 Compose 配置读取镜像名，支持 .env 和带端口的私有仓库。
resolve_image_name() {
    local image
    image=$(IMAGE_TAG=latest compose config --images api) || die "无法读取 api 镜像配置"
    [[ $image == *:latest && $image != *$'\n'* ]] || die "api.image 需要使用 IMAGE_TAG 作为标签"
    IMAGE_NAME=${image%:latest}
    export IMAGE_NAME
}

image_id() { docker image ls --no-trunc --format '{{.ID}}' "$1"; }

remove_tag() {
    local id
    id=$(image_id "$1") || return 1
    if [[ -n "$id" ]]; then
        docker image rm "$1"
    fi
}

prune_build_images() {
    remove_tag "$IMAGE_NAME:candidate" || return 1
    docker image prune -f --filter "label=io.fastapi-scaffold.image-name=$IMAGE_NAME"
}

# ---------------------------------------------------------------- 数据库迁移 ---
run_migrations() {
    log "手动执行数据库迁移"
    IMAGE_TAG=latest compose --profile tools run --rm --no-deps migrate python -m src.migrate --force
}

# ---------------------------------------------------------------- 部署 ---
switch_to() {
    local image="$1"
    docker tag "$image" "$IMAGE_NAME:latest" || return 1
    IMAGE_TAG=latest compose up -d --no-build --pull never --remove-orphans \
        --wait --wait-timeout "$WAIT_TIMEOUT" api
}

begin_switch() {
    local temp
    temp=$(mktemp "$TRANSACTION_FILE.XXXXXXXX") || return 1
    printf '%s\n' "$IMAGE_NAME" "$1" "$2" > "$temp" && mv -f -- "$temp" "$TRANSACTION_FILE"
}

restore_switch() {
    local -a snapshot
    mapfile -t snapshot < "$TRANSACTION_FILE" || return 1
    [[ ${#snapshot[@]} == 3 && ${snapshot[0]} == "$IMAGE_NAME" ]] || return 1
    local prior_latest_id=${snapshot[1]} prior_previous_id=${snapshot[2]}
    local image_id_pattern='^(sha256:[[:xdigit:]]{64})?$'
    [[ $prior_latest_id =~ $image_id_pattern && $prior_previous_id =~ $image_id_pattern ]] || return 1

    local restore_id=${prior_latest_id:-$prior_previous_id}
    if [[ -n "$restore_id" ]]; then
        switch_to "$restore_id" || return 1
    else
        # 首次部署失败时，先移除失败的 API 容器，再移除它的镜像标签。
        IMAGE_TAG=latest compose rm --stop --force api || return 1
        remove_tag "$IMAGE_NAME:latest" || return 1
    fi
    if [[ -n "$prior_previous_id" ]]; then
        docker tag "$prior_previous_id" "$IMAGE_NAME:previous" || return 1
    else
        remove_tag "$IMAGE_NAME:previous" || return 1
    fi
    rm -- "$TRANSACTION_FILE"
}

recover_interrupted_switch() {
    if [[ -f "$TRANSACTION_FILE" ]]; then
        warn "检测到未完成的镜像切换，恢复部署前的镜像"
        restore_switch || die "无法恢复镜像，已保留部署记录：$TRANSACTION_FILE"
    fi
}

require_completed_switch() {
    [[ ! -f "$TRANSACTION_FILE" ]] || die "存在未完成的镜像切换，请先执行 ./deploy.sh rollback"
}

deploy() {
    local no_cache=0 strict_ready=0 arg
    for arg in "$@"; do
        case "$arg" in
            --no-cache) no_cache=1 ;;
            --strict-ready) strict_ready=1 ;;
            *) die "未知部署参数：$arg" ;;
        esac
    done
    preflight
    resolve_image_name
    acquire_lock
    recover_interrupted_switch
    check_build_space
    local started=$SECONDS candidate="$IMAGE_NAME:candidate" candidate_id
    local prior_latest_id prior_previous_id
    prior_latest_id=$(image_id "$IMAGE_NAME:latest")
    prior_previous_id=$(image_id "$IMAGE_NAME:previous")

    step "1/3 构建镜像 $candidate"
    if (( no_cache )); then
        IMAGE_TAG=candidate compose build --pull --no-cache api
    else
        IMAGE_TAG=candidate compose build api
    fi
    candidate_id=$(image_id "$candidate")
    [[ -n "$candidate_id" ]] || die "构建产物 $candidate 不存在"

    step "2/3 切换到新版本"
    begin_switch "$prior_latest_id" "$prior_previous_id"
    if ! switch_to "$candidate_id"; then
        warn "新版本未通过健康检查，最近日志："
        compose logs --tail 80 api || true
        restore_switch || die "恢复失败，已保留部署记录：$TRANSACTION_FILE"
        remove_tag "$candidate" || warn "未能清理 $candidate"
        if [[ -n "$prior_latest_id$prior_previous_id" ]]; then
            die "部署失败，已恢复上一版本。若执行过数据库迁移，请确认旧代码兼容新表结构"
        fi
        die "部署失败，且没有可回滚的版本"
    fi
    step "3/3 就绪检查"
    if ! IMAGE_TAG=latest compose exec -T api python -m src.healthcheck --ready; then
        warn "就绪检查未通过，请检查日志与 .env 中的数据库 / Redis 连接配置"
        if (( strict_ready )); then
            compose logs --tail 80 api || true
            restore_switch || die "恢复失败，已保留部署记录：$TRANSACTION_FILE"
            remove_tag "$candidate" || warn "未能清理 $candidate"
            die "部署失败，已恢复部署前的状态"
        fi
    fi

    if [[ -n "$prior_latest_id" && "$prior_latest_id" != "$candidate_id" ]]; then
        docker tag "$prior_latest_id" "$IMAGE_NAME:previous"
    fi
    # 两个标签都就位后删除记录，完成切换。此前发生中断时可以重复恢复。
    rm -- "$TRANSACTION_FILE"

    compose ps
    prune_build_images || warn "未能清理 $IMAGE_NAME 的构建镜像"
    log "部署完成：$IMAGE_NAME:latest（耗时 $((SECONDS - started))s）"
}

rollback() {
    preflight
    resolve_image_name
    acquire_lock
    if [[ -f "$TRANSACTION_FILE" ]]; then
        recover_interrupted_switch
        compose ps
        return
    fi
    local prior_latest_id prior_previous_id
    prior_latest_id=$(image_id "$IMAGE_NAME:latest")
    prior_previous_id=$(image_id "$IMAGE_NAME:previous")
    [[ -n "$prior_previous_id" ]] || die "没有 $IMAGE_NAME:previous，无法回滚"
    step "回滚到 $IMAGE_NAME:previous"
    begin_switch "$prior_latest_id" "$prior_previous_id"
    if ! switch_to "$prior_previous_id"; then
        restore_switch || die "回滚失败，已保留部署记录：$TRANSACTION_FILE"
        die "回滚失败，已恢复回滚前的版本"
    fi
    # 交换标签，允许再次执行 rollback 回到回滚前的版本。
    if [[ -n "$prior_latest_id" ]]; then
        docker tag "$prior_latest_id" "$IMAGE_NAME:previous"
    fi
    rm -- "$TRANSACTION_FILE"
    compose ps
    log "回滚完成。数据库结构不会自动回退，如需降级请手动执行 alembic downgrade"
}

prune() {
    resolve_image_name
    acquire_lock
    require_completed_switch
    log "清理项目的候选标签、悬空镜像与过期构建缓存"
    prune_build_images
    docker builder prune -f --filter 'until=168h'
}

# 只调整镜像源顺序，其余设置按原值写出。
write_mirror_config() {
    local mirror=$1 source=$2
    if [[ ! -e $source ]]; then
        printf '{"registry-mirrors":["%s"]}\n' "$mirror"
    elif command -v python3 >/dev/null || command -v python >/dev/null; then
        local python
        python=$(command -v python3 || command -v python)
        "$python" - "$mirror" "$source" <<'PYTHON'
import json
import sys

mirror, source = sys.argv[1:]
try:
    with open(source, encoding="utf-8") as stream:
        config = json.load(stream)
except (OSError, UnicodeError, json.JSONDecodeError) as exc:
    sys.exit(f"daemon.json 无法读取或不是有效 JSON：{exc}")
if not isinstance(config, dict):
    sys.exit("daemon.json 必须是 JSON 对象")
mirrors = config.get("registry-mirrors", [])
if not isinstance(mirrors, list) or not all(isinstance(url, str) for url in mirrors):
    sys.exit("registry-mirrors 必须是字符串数组")
config["registry-mirrors"] = [mirror] + [url for url in mirrors if url.rstrip("/") != mirror]
json.dump(config, sys.stdout, indent=2)
sys.stdout.write("\n")
PYTHON
    elif command -v jq >/dev/null; then
        jq -e --arg mirror "$mirror" '
            if type != "object" then error("daemon.json 必须是 JSON 对象") else . end
            | if has("registry-mirrors")
                and (.["registry-mirrors"] | type != "array" or any(.[]; type != "string"))
              then error("registry-mirrors 必须是字符串数组") else . end
            | .["registry-mirrors"] |= ([$mirror] + ((. // []) | map(select(rtrimstr("/") != $mirror))))
        ' "$source"
    else
        warn "合并已有的 daemon.json 需要 Python 或 jq"
        return 1
    fi
}

configure_mirror() (
    local mirror=${1:-https://docker.m.daocloud.io}
    if (( $# == 0 )) && [[ -t 0 ]]; then
        local input
        printf '配置本机 Docker 服务。回车使用 DaoCloud，或输入 HTTPS 镜像源地址。\n'
        read -r -p "镜像源 [$mirror]（q 退出）> " input || return 0
        [[ $input == q ]] && return 0
        mirror=${input:-$mirror}
    fi
    mirror=${mirror%/}
    [[ $mirror =~ ^https://[a-zA-Z0-9.-]+(:[0-9]+)?$ ]] || die "请输入 HTTPS 镜像源地址，例如 https://docker.m.daocloud.io"
    if (( EUID != 0 )); then
        exec sudo -- bash "$PROJECT_DIR/deploy.sh" mirror "$mirror"
    fi

    local tool config=/etc/docker/daemon.json work
    for tool in dockerd docker systemctl flock; do
        command -v "$tool" >/dev/null || die "配置 Docker 镜像源需要 $tool"
    done
    systemctl is-active --quiet docker || die "需要本机运行中的 docker.service"
    [[ $(systemctl show -p CanReload docker) == CanReload=yes ]] || die "本机 docker.service 不支持热加载"

    config=$(realpath -m "$config")
    local dir
    dir=$(dirname "$config")
    mkdir -p "$dir"
    exec 8<"$dir"
    flock -x 8
    work=$(mktemp -d "$dir/.mirror.XXXXXXXX")
    local pending=0
    finish_mirror_update() {
        if (( pending )); then
            if [[ -f $work/original ]]; then
                mv -fT -- "$work/original" "$config" || return 1
            else
                rm -f -- "$config" || return 1
            fi
            systemctl reload docker || warn "原配置文件已恢复，请检查 docker.service 的加载状态"
        fi
        rm -f -- "$work/original" "$work/daemon.json"
        rmdir -- "$work"
    }
    trap finish_mirror_update EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    trap 'exit 129' HUP
    if [[ -e $config ]]; then
        cp -p -- "$config" "$work/original"
        cp -p -- "$config" "$work/daemon.json"
    fi

    write_mirror_config "$mirror" "$work/original" > "$work/daemon.json" || die "无法合并 $config，原配置已保留"
    local daemon_help
    daemon_help=$(dockerd --help)
    if [[ $daemon_help == *--validate* ]]; then
        dockerd --validate --config-file "$work/daemon.json" || die "Docker 配置校验失败"
    fi

    pending=1
    mv -fT -- "$work/daemon.json" "$config"
    if systemctl reload docker; then
        local attempt active_mirror
        for attempt in {1..10}; do
            if active_mirror=$(docker --host unix:///var/run/docker.sock info \
                --format '{{with .RegistryConfig.Mirrors}}{{index . 0}}{{end}}') &&
                [[ ${active_mirror%/} == "$mirror" ]]; then
                pending=0
                log "Docker Hub 首选镜像源已生效：$mirror"
                return 0
            fi
            sleep 0.3
        done
    fi
    die "镜像源未生效，正在恢复原配置"
)

menu() {
    local -a entries=(
        'status|查看容器运行状态'
        'logs|实时查看 API 日志'
        'deploy|部署当前代码（日常更新）'
        'deploy --no-cache|部署当前代码（刷新基础镜像，无缓存重建）'
        'rollback|回滚到上一镜像'
        'migrate|执行数据库迁移'
        'restart|重启 API'
        'stop|停止项目服务'
        'shell|进入 API 容器'
        'mirror|配置 Docker Hub 国内镜像加速'
        'prune|清理镜像和构建缓存'
        'help|查看命令帮助'
        'exit|退出'
    )
    local selected=0 count=${#entries[@]} index entry key arrow
    local -a args

    printf '\n部署菜单（↑/↓ 选择，回车执行，q 退出）\n'
    while true; do
        for index in "${!entries[@]}"; do
            entry=${entries[index]}
            if (( index == selected )); then
                printf '  > %s\n' "${entry#*|}"
            else
                printf '    %s\n' "${entry#*|}"
            fi
        done

        IFS= read -rsn1 key || return 0
        case "$key" in
            $'\e')
                IFS= read -rsN2 -t 1 arrow || return 0
                case "$arrow" in
                    '[A'|'OA') selected=$(( (selected + count - 1) % count )) ;;
                    '[B'|'OB') selected=$(( (selected + 1) % count )) ;;
                esac
                ;;
            '')
                entry=${entries[selected]}
                [[ ${entry%%|*} == exit ]] && return 0
                read -r -a args <<< "${entry%%|*}"
                exec bash "$PROJECT_DIR/deploy.sh" "${args[@]}"
                ;;
            q|Q) return 0 ;;
        esac
        printf '\033[%dA' "$count"
    done
}

usage() {
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
    cat <<EOF

--strict-ready 在就绪检查失败时恢复部署前的状态并返回非零退出码。
可调环境变量：COMPOSE_FILE IMAGE_NAME WAIT_TIMEOUT MIN_FREE_GB
EOF
}

# ---------------------------------------------------------------- 入口 ---
if (( $# == 0 )) && [[ -t 0 && -t 1 ]]; then
    menu
    exit 0
fi
cmd="${1:-help}"
shift || true
case "$cmd" in
    deploy)   deploy "$@" ;;
    rollback) rollback ;;
    migrate)  preflight; acquire_lock; require_completed_switch; run_migrations ;;
    status)   compose ps ;;
    logs)     compose logs --tail "${2:-200}" -f "${1:-api}" ;;
    restart)  preflight; acquire_lock; require_completed_switch; compose restart "${1:-api}" ;;
    stop)     acquire_lock; compose stop ;;
    shell)    compose exec "${1:-api}" sh ;;
    mirror)   trap - ERR; configure_mirror "$@" ;;
    prune)    prune ;;
    help|-h|--help) usage ;;
    *) usage >&2; exit 2 ;;
esac
