# fastapi-scaffold-cli

一条命令生成 **FastAPI 大型后端项目**，再用另一条命令往项目里加业务模块。
支持 Linux / macOS / Windows，单个可执行文件，**模板已内置，生成项目不需要联网**。

生成的项目包含：分层架构（domain / application / infra / api）、SQLAlchemy 2.0 async + Alembic（支持 PostgreSQL / MySQL）、
可选的 Redis 连接、统一响应与异常、结构化日志、Docker 两阶段构建、
带自动回滚的 `deploy.sh`，以及给 AI 编码助手读的 `AGENTS.md`。

**数据库和 Redis 默认都不使用**，生成后不配置任何外部服务就能直接运行。需要时在配置里打开开关、填写连接地址即可；
项目只负责连接和使用，不会创建、启动或部署数据库，也不会擅自改动已有库的表结构。

---

## 1. 安装

和 uv 一样，**每个系统一条命令**：自动识别系统与架构、校验 SHA-256，并装进系统本来就在 PATH 里的目录，不需要改环境变量。
命令名是 `fastapi-scaffold`。

### 一键安装

**macOS 和 Linux**

```bash
curl -LsSf https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh
```

**Windows**（CMD 和 PowerShell 里都能直接运行，不需要管理员权限）

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
```

### 加速源一键安装

GitHub 访问慢或连不上时（常见于中国大陆网络）用这组命令，下载走公共加速代理 `gh-proxy.com`：

**macOS 和 Linux**

```bash
curl -LsSf https://gh-proxy.com/https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh -s -- --mirror
```

**Windows**（CMD 和 PowerShell 里都能直接运行）

```powershell
powershell -ExecutionPolicy ByPass -c "[Environment]::SetEnvironmentVariable('FASTAPI_SCAFFOLD_MIRROR','1'); irm https://gh-proxy.com/https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
```

- 加速源失败时**自动回退直连 GitHub**，不会因为代理挂了而装不上
- 校验文件（很小）优先从 GitHub 直连获取：只要直连可达，即使程序文件经过第三方代理，被篡改也会校验失败；
  如果直连也不通，校验文件同样来自加速源，此时只能防下载损坏，**不能防代理被篡改**，脚本会明确提示
- 公共加速代理是第三方服务，可能随时失效。换一个：`FASTAPI_SCAFFOLD_MIRROR=https://其它加速源地址`
  （macOS / Linux 在 `| sh` 前面加这个变量，Windows 把上面命令里的 `'1'` 换成地址）

> 仓库必须是**公开**的：私有仓库的 Release 和 raw 地址无法匿名下载，上面的命令会失败。
> 想先看脚本再执行：[`install.sh`](install.sh) / [`install.ps1`](install.ps1)，只做“下载 → 校验 → 复制到下表位置”。

| 系统 | 安装位置 | 说明 |
|------|---------|------|
| Linux | `/usr/local/bin/fastapi-scaffold` | 支持 x64 / arm64；没有写权限时自动用 `sudo`（会提示输入密码），没有 `sudo` 则装到 `~/.local/bin` |
| macOS | `/usr/local/bin/fastapi-scaffold` | 支持 Apple Silicon；Intel Mac 请用文末的“其他安装方式” |
| Windows | `%LOCALAPPDATA%\Microsoft\WindowsApps\fastapi-scaffold.exe` | 支持 x64（ARM 版 Windows 可运行）；该目录默认就在 PATH 中 |

装完如果当前终端提示找不到命令，关掉重开一个即可。

### 验证、升级、卸载

```bash
fastapi-scaffold --version
```

- **更新**：`fastapi-scaffold update`（GitHub 慢时加 `--mirror`；macOS / Linux 装在 `/usr/local/bin` 时用 `sudo fastapi-scaffold update`），也可以重新执行上面的安装命令
- **卸载**：
  - macOS / Linux：`curl -LsSf https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh -s -- uninstall`
  - Windows：`Remove-Item (Get-Command fastapi-scaffold).Source`

### 其他可选项（环境变量）

| 环境变量 | 作用 |
|---------|------|
| `FASTAPI_SCAFFOLD_VERSION` | 安装指定版本，如 `0.2.0`；默认最新版 |
| `FASTAPI_SCAFFOLD_INSTALL_DIR` | 自定义安装目录 |
| `FASTAPI_SCAFFOLD_MIRROR` | `1` 使用默认加速源，或填自定义加速源地址 |
| `FASTAPI_SCAFFOLD_BASE_URL` | 自建下载地址（目录下需有同名文件和 `SHA256SUMS.txt`），优先级最高 |
| `FASTAPI_SCAFFOLD_SKIP_VERIFY` | `1` 跳过 SHA-256 校验（不推荐） |

```bash
# macOS 和 Linux：指定版本
curl -LsSf https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | FASTAPI_SCAFFOLD_VERSION=0.2.0 sh
```

```powershell
# Windows：指定版本
powershell -ExecutionPolicy ByPass -c "[Environment]::SetEnvironmentVariable('FASTAPI_SCAFFOLD_VERSION','0.2.0'); irm https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
```

### 其他安装方式

- **手动安装**：在 [Releases](https://github.com/svendou/fastapi-scaffold-cli/releases/latest) 下载对应系统的文件，重命名为 `fastapi-scaffold`（Windows 为 `fastapi-scaffold.exe`），放进上表的安装位置即可
- **从源码安装**（已装 [uv](https://docs.astral.sh/uv/)，Intel Mac 用这个）：

```bash
uv tool install "git+https://github.com/svendou/fastapi-scaffold-cli#subdirectory=cli"
```

---

## 2. 使用

只输入 `fastapi-scaffold` 会列出全部命令；只输入命令名（如 `fastapi-scaffold add`）会列出它的参数说明和示例。

```text
fastapi-scaffold new <目录>        创建新项目
fastapi-scaffold add [--db] <模块名>  新增业务模块骨架（加 --db 生成数据库层并接入工作单元）
fastapi-scaffold remove <模块名>   删除 add 添加的业务模块
fastapi-scaffold skills            下载最新 FastAPI 和 Python 规范，覆盖项目 skills/ 下的副本
fastapi-scaffold agents            预览或更新项目 AGENTS.md
fastapi-scaffold update            更新 fastapi-scaffold 到最新版本
fastapi-scaffold info              显示版本与内置模板位置
```

### 创建项目

```bash
fastapi-scaffold new ./order-service                         # 项目名默认取目录名
fastapi-scaffold new ./order-service --title "订单服务" --port 18090
```

执行后会：复制模板 → 替换项目名/端口 → 生成按需填写的 `.env` 并保留 `.env.example` → 写入业务 README →
复制内置的 `uv.lock` → `git init`（已暂存，未提交）并把 `deploy.sh` 标记为可执行。
创建项目时可直接使用内置锁文件。首次安装依赖的 `uv sync` 仍可能需要联网。

| 参数 | 说明 | 默认 |
|------|------|------|
| `--name` | 项目名（小写字母/数字/连字符） | 目录名 |
| `--title` | 展示名称 | 由项目名生成 |
| `--port` | 服务端口 | `18089` |
| `--force` | 允许写入非空目录并覆盖同名文件，使用前需确认覆盖 | 否 |
| `--no-git` / `--no-lock` | 不初始化 git / 跳过自动执行 `uv lock`，仍复制内置锁文件 | |

然后：

```bash
cd order-service
uv sync
uv run python -m src.main                # http://localhost:18089/docs
```

需要数据库 / Redis 时（默认都关闭，关闭时完全不连接）：

1. 在项目的 `config.toml` 中打开开关：

```toml
[database]
enabled = true

[redis]
enabled = true
```

2. 在项目的 `.env` 中填写连接地址（含密码，`.env` 不提交 git）：

```bash
DATABASE__URL=postgresql+asyncpg://user:password@host:5432/dbname
# MySQL：DATABASE__URL=mysql+aiomysql://user:password@host:3306/dbname?charset=utf8mb4
REDIS__URL=redis://:password@host:6379/0
```

表结构由本项目管理时执行 `uv run alembic upgrade head` 建表；连接已有的库则不需要。

生成的项目需要 [uv](https://docs.astral.sh/uv/) 与 Python 3.11+；CLI 本身不依赖它们。

### 新增业务模块：add

在项目根目录执行：

```bash
fastapi-scaffold add amazon_trends                  # 无数据库模块骨架
fastapi-scaffold add topic_pulses --template http --route-prefix /topics/pulses  # 生成 GET /api/v1/topics/pulses/status 和离线测试
fastapi-scaffold add topic_pulses --template http --diff  # 只读预览代码与注册差异
fastapi-scaffold remove topic_pulses --diff               # 只读预览删除和撤销注册
fastapi-scaffold add pinterest_trends --route-prefix /pinterest/trends --dry-run  # 预览 /api/v1/pinterest/trends
fastapi-scaffold add --db orders --label 订单        # 数据库模块骨架
fastapi-scaffold add amazon_trends --dry-run         # 预览生成和注册
```

默认创建路由、DTO、用例、端口、适配器和测试，共 6 个文件。从 v0.3.5 起，`--db` 创建路由、DTO、用例、实体、ORM 模型、仓储协议、SQL 仓储和测试，共 8 个文件。

每个文件顶部写明职责，DTO、领域实体和 ORM 模型文件只留职责说明。从 v0.3.7 起，其他业务文件附带注释版参考用例。无数据库模块演示查询上游状态，数据库模块演示查询记录总数。路由文件初始化 `APIRouter` 并注册到总路由。

从 v0.3.3 起，`--db` 会把仓储接入 `UnitOfWork`。v0.3.5 起协议按模块名放在 `src/application/ports/repositories/`，例如 `orders.py`。从 v0.3.7 起，新项目将 `UnitOfWork` 声明放在同目录的 `_unit_of_work.py`。接口处理、仓储方法、ORM 模型和迁移由业务实现。

完整参数见 `fastapi-scaffold add --help`。常用命令见生成项目的 `AGENTS.md` 第 4.0 节。

### 删除业务模块：remove

删除 `add` 生成的模块并撤销注册，CLI 会识别模块类型。下方迁移相关选项适用于旧版生成的建表迁移。

```bash
fastapi-scaffold remove orders --dry-run            # 先预览要删除和修改的内容
fastapi-scaffold remove orders                      # 确认后删除；建表迁移保留
fastapi-scaffold remove orders --purge-migration    # 旧版生成的迁移从未执行过时，可以一起删除
```

- 执行前会列出全部改动并要求输入 `y` 确认；脚本或 AI 等非交互环境需加 `--yes`
- 未提交到 git 的文件会特别标出（删除后无法找回）
- 已部署过的模块不要加 `--purge-migration`：保留建表迁移，再用 `alembic revision --autogenerate -m "drop orders"` 生成删表迁移

### 更新项目规范：agents

从 v0.3.2 起，`agents` 默认从 GitHub `main` 下载最新的 `AGENTS.md`。仓库更新文档后，已安装的 CLI 可以直接获取。在项目根目录运行：

```bash
fastapi-scaffold agents          # 联网获取并预览差异
fastapi-scaffold agents --check  # 有差异时退出码为 1
fastapi-scaffold agents --write  # 用联网获取的规范替换整个 AGENTS.md
fastapi-scaffold agents --offline  # 使用 CLI 内置规范，可搭配 --check 或 --write
```

v0.3.0 和 v0.3.1 的 `agents` 只读取当时打包的文档。项目已有自定义规范时，先看差异再决定是否替换。可用 `--path` 指定项目目录。

### 更新工具：update

```bash
fastapi-scaffold update                 # 更新到最新版（下载 → 校验 SHA-256 → 替换自身）
fastapi-scaffold update --check         # 只检查有没有新版本
fastapi-scaffold update --mirror        # GitHub 访问慢时使用加速源，失败自动回退直连
fastapi-scaffold update --to 0.2.0      # 安装指定版本（可降级）
```

macOS / Linux 装在 `/usr/local/bin` 时普通用户没有写权限，用 `sudo fastapi-scaffold update`。
通过 `uv tool install` 安装的用 `uv tool install --force "git+https://github.com/svendou/fastapi-scaffold-cli#subdirectory=cli"` 更新。

### 其他命令

```bash
fastapi-scaffold info            # 版本与内置模板位置
```

---

## 3. 让 AI 助手会用它

生成项目的根目录包含 `AGENTS.md`，支持该文件的 AI 编码助手会读取其中的项目规范。
里面第 4 节写明了命令行工具怎么用：比如你对 AI 说“新增一个订单模块”，它读到这一节后会自己执行
`fastapi-scaffold add --db orders --label 订单`，再按业务修改字段、补迁移、跑测试，而不是手写十几个文件；
说“删掉订单模块”时，它会先 `remove orders --dry-run` 给你确认，再执行删除。

AGENTS.md 同时包含项目的架构与开发规范，所以 AI 生成的代码会遵守同一套分层、命名、事务和接口文档约定。

> 创建**新项目**（`new`）发生在项目目录出现之前，此时还没有 AGENTS.md，需要你自己执行第 2 节的命令；
> 之后的一切（新增模块、改代码、部署）AI 都可以按 AGENTS.md 完成。

---

## 4. 仓库结构

| 路径 | 说明 |
|------|------|
| 根目录（除下面几项） | 项目模板本身，可以直接作为项目运行与测试 |
| `cli/` | 命令行工具源码；构建 wheel / 可执行文件时把模板打进去 |
| `install.sh` / `install.ps1` | 一行命令安装脚本（Linux·macOS / Windows），下载 Release 里的可执行文件 |
| `.github/workflows/release-cli.yml` | 多平台测试与 PyInstaller 打包；发布指向 `main` 历史的 `cli-v*` 标签 |
| `README.md`、`cli/`、`install.sh`、`install.ps1`、`.github/` | 脚手架自己的文件，**不会**被复制到新项目 |

模板里的项目名占位符是 `fastapi-app` / `FastAPI App`，生成时会被替换成你的项目名；
命令名 `fastapi-scaffold` 与此无关，不会被替换。

## 5. 维护模板

```bash
uv sync && uv run pytest                         # 模板项目测试（SQLite，无需外部服务）
uv run --project cli pytest cli/tests            # CLI 测试
fastapi-scaffold skills --diff                   # 比较上游规范与项目内置副本
fastapi-scaffold skills                          # 下载并覆盖 skills/ 下的两份文件
```

### 发布 CLI

在开发分支完成改动和版本号更新，验证后合入 `main`。切到本地 `main` 并与远端同步，再打标签并推送。将下方的 `X.Y.Z` 换成 `cli/fastapi_scaffold_cli/__init__.py` 中的版本号。

```bash
git switch main
git pull --ff-only origin main
git tag -a cli-vX.Y.Z -m "CLI X.Y.Z" origin/main
git push origin refs/tags/cli-vX.Y.Z
```

GitHub Actions 仅在标签对应的提交已合入 `main`、版本号一致且构建和测试通过后发布 Release。
