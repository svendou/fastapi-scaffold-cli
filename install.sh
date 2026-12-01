#!/bin/sh
# fastapi-scaffold 一键安装脚本（Linux / macOS）
#
#   一键安装：   curl -LsSf https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh
#   加速源安装： curl -LsSf https://gh-proxy.com/https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh -s -- --mirror
#   卸载：       curl -LsSf https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh -s -- uninstall
#
# 做的事：识别系统与架构 → 从 GitHub Release 下载 → 校验 SHA-256 → 装进 PATH 里的目录。
# 默认装到 /usr/local/bin；没有写权限时用 sudo；没有 sudo 时装到 ~/.local/bin。
#
# 参数：
#   --mirror        使用加速源下载（默认 gh-proxy.com，失败自动回退直连 GitHub）
#   uninstall       卸载
#
# 环境变量：
#   FASTAPI_SCAFFOLD_VERSION      指定版本，如 0.2.0（默认最新版）
#   FASTAPI_SCAFFOLD_INSTALL_DIR  安装目录（默认 /usr/local/bin）
#   FASTAPI_SCAFFOLD_MIRROR       1 = 使用默认加速源；也可填自定义加速源地址，如 https://ghfast.top
#   FASTAPI_SCAFFOLD_BASE_URL     自建下载地址（目录下需有同名文件和 SHA256SUMS.txt），优先级最高
#   FASTAPI_SCAFFOLD_SKIP_VERIFY  1 = 跳过 SHA-256 校验（不推荐）

set -eu

REPO="svendou/fastapi-scaffold-cli"
BIN_NAME="fastapi-scaffold"
DEFAULT_MIRROR="https://gh-proxy.com"

say() { printf '%s\n' "$*"; }
fail() {
    printf '错误：%s\n' "$*" >&2
    exit 1
}

download() { # download <url> <dest>
    # 连接 10 秒超时；下载速度低于 1KB/s 持续 20 秒即放弃，避免 GitHub 不通时无限挂起
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --retry 1 --connect-timeout 10 --speed-limit 1024 --speed-time 20 -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget -q --timeout=20 --tries=2 -O "$2" "$1"
    else
        fail "需要 curl 或 wget"
    fi
}

# fetch <文件名> <目标路径> <源1> [源2 ...]：依次尝试各下载源，成功后把所用的源记在 used_source
used_source=""
fetch() {
    name=$1
    dest=$2
    shift 2
    for source in "$@"; do
        if download "$source/$name" "$dest" 2>/dev/null; then
            used_source=$source
            return 0
        fi
        say "  下载源不可用，尝试下一个：$source"
    done
    return 1
}

sha256_of() { # sha256_of <file>
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d' ' -f1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | cut -d' ' -f1
    else
        return 1
    fi
}

uninstall() {
    path=$(command -v "$BIN_NAME" 2>/dev/null) || fail "没有找到已安装的 $BIN_NAME"
    if [ -w "$(dirname "$path")" ]; then
        rm -f "$path"
    else
        command -v sudo >/dev/null 2>&1 || fail "没有删除 $path 的权限，且没有 sudo"
        sudo rm -f "$path"
    fi
    say "已卸载：$path"
    say "如装过 AI skill，可再删除 ~/.claude/skills/fastapi-scaffold-cli 和 ~/.agents/skills/fastapi-scaffold-cli"
}

main() {
    do_uninstall=0
    mirror="${FASTAPI_SCAFFOLD_MIRROR:-}"
    for arg in "$@"; do
        case "$arg" in
            uninstall) do_uninstall=1 ;;
            --mirror) [ -n "$mirror" ] || mirror=1 ;;
            *) fail "未知参数：${arg}（可用：--mirror  uninstall）" ;;
        esac
    done
    if [ "$do_uninstall" = "1" ]; then
        uninstall
        return
    fi

    os=$(uname -s)
    arch=$(uname -m)
    case "$os" in
        Linux) os=linux ;;
        Darwin) os=macos ;;
        *) fail "不支持的系统：${os}（Windows 请使用 install.ps1）" ;;
    esac
    case "$arch" in
        x86_64 | amd64) arch=x64 ;;
        aarch64 | arm64) arch=arm64 ;;
        *) fail "不支持的架构：$arch" ;;
    esac

    asset="fastapi-scaffold-cli-$os-$arch"
    case "$asset" in
        fastapi-scaffold-cli-linux-x64 | fastapi-scaffold-cli-linux-arm64 | fastapi-scaffold-cli-macos-arm64) ;;
        *) fail "暂不提供 $os-$arch 的预编译版本，可改用：uv tool install \"git+https://github.com/$REPO#subdirectory=cli\"" ;;
    esac

    # 下载源：程序文件按 bases 顺序尝试；校验文件按 sums_bases 顺序尝试
    if [ -n "${FASTAPI_SCAFFOLD_VERSION:-}" ]; then
        direct="https://github.com/$REPO/releases/download/cli-v${FASTAPI_SCAFFOLD_VERSION#v}"
    else
        direct="https://github.com/$REPO/releases/latest/download"
    fi
    if [ -n "${FASTAPI_SCAFFOLD_BASE_URL:-}" ]; then
        direct="${FASTAPI_SCAFFOLD_BASE_URL%/}"
        bases="$direct"
        sums_bases="$direct"
    elif [ -n "$mirror" ]; then
        case "$mirror" in 1 | true | yes) mirror="$DEFAULT_MIRROR" ;; esac
        mirror="${mirror%/}"
        say "使用加速源：${mirror}（失败时自动回退直连 GitHub）"
        bases="$mirror/$direct $direct"
        # 校验文件很小，优先直连 GitHub 获取：这样即使程序文件经过第三方加速源，也能发现被篡改
        sums_bases="$direct $mirror/$direct"
    else
        bases="$direct"
        sums_bases="$direct"
    fi

    tmp=$(mktemp -d 2>/dev/null || mktemp -d -t fastapi-scaffold) || fail "无法创建临时目录"
    trap 'rm -rf "$tmp"' EXIT INT TERM

    say "下载 $asset ..."
    # shellcheck disable=SC2086  # 下载源是不含空格的 URL，需要按空格拆分
    if ! fetch "$asset" "$tmp/$asset" $bases; then
        if [ -z "$mirror" ] && [ -z "${FASTAPI_SCAFFOLD_BASE_URL:-}" ]; then
            fail "无法从 GitHub 下载。网络受限时请改用加速源：
  curl -LsSf $DEFAULT_MIRROR/https://raw.githubusercontent.com/$REPO/main/install.sh | sh -s -- --mirror"
        fi
        fail "下载失败，已尝试：$bases"
    fi

    if [ "${FASTAPI_SCAFFOLD_SKIP_VERIFY:-0}" != "1" ]; then
        # shellcheck disable=SC2086
        fetch "SHA256SUMS.txt" "$tmp/SHA256SUMS.txt" $sums_bases ||
            fail "校验文件下载失败（可设置 FASTAPI_SCAFFOLD_SKIP_VERIFY=1 跳过校验）"
        expected=$(awk -v n="$asset" '$2 == n { print $1 }' "$tmp/SHA256SUMS.txt")
        [ -n "$expected" ] || fail "SHA256SUMS.txt 中没有 $asset"
        actual=$(sha256_of "$tmp/$asset") || fail "系统没有 sha256sum / shasum，无法校验"
        [ "$expected" = "$actual" ] || fail "SHA-256 校验失败，已丢弃下载的文件"
        if [ "$used_source" = "$direct" ]; then
            say "SHA-256 校验通过（校验文件来自 GitHub）"
        else
            say "SHA-256 校验通过（注意：校验文件也来自加速源，只能防下载损坏，不能防加速源被篡改）"
        fi
    fi

    dir="${FASTAPI_SCAFFOLD_INSTALL_DIR:-/usr/local/bin}"
    use_sudo=""
    if ! { mkdir -p "$dir" 2>/dev/null && [ -w "$dir" ]; }; then
        if command -v sudo >/dev/null 2>&1; then
            use_sudo="sudo"
            say "需要管理员权限安装到 ${dir}，可能会提示输入密码 ..."
        elif [ -z "${FASTAPI_SCAFFOLD_INSTALL_DIR:-}" ]; then
            dir="$HOME/.local/bin"
            mkdir -p "$dir" || fail "无法创建 $dir"
        else
            fail "没有 $dir 的写权限，且系统没有 sudo"
        fi
    fi

    $use_sudo mkdir -p "$dir"
    $use_sudo install -m 755 "$tmp/$asset" "$dir/$BIN_NAME" || fail "写入 $dir/$BIN_NAME 失败"

    say ""
    say "✔ 已安装：$dir/$BIN_NAME"
    "$dir/$BIN_NAME" --version || fail "安装后无法运行，请确认系统架构是否匹配"

    case ":$PATH:" in
        *":$dir:"*) ;;
        *) say "注意：$dir 不在 PATH 中，请把它加入 PATH，或使用完整路径 $dir/$BIN_NAME 运行" ;;
    esac

    say ""
    say "下一步："
    say "  $BIN_NAME new ./my-api          # 创建项目"
}

# 整个脚本定义完才执行 main：通过管道下载被中断时，不会执行残缺的脚本
main "$@"
