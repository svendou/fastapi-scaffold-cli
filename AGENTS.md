# AGENTS.md — 项目开发规范

> 给 AI 编码助手（Claude Code / Cursor / Codex / Copilot / Windsurf 等）和开发者的唯一规范文件。
> 修改代码前先读完本文件；README.md 归业务所有，可随意改写，规范只维护在这里。

---

## 0. 规范来源与同步

第 6、7 节摘编自以下上游 skill，原文以链接为准：

| 来源 | 原始链接 |
|------|---------|
| FastAPI 官方 SKILL | https://github.com/fastapi/fastapi/blob/master/fastapi/.agents/skills/fastapi/SKILL.md |
| Python Patterns SKILL | https://github.com/affaan-m/ECC/blob/main/skills/python-patterns/SKILL.md |

检查上游是否更新（Windows / Linux / macOS 通用，CI 每周自动执行 `.github/workflows/skills-check.yml`）：

```bash
python scripts/check_skills.py           # 有更新时退出码为 1
python scripts/check_skills.py --diff    # 查看与本地快照 scripts/skill_snapshots/ 的差异
python scripts/check_skills.py --update  # 同步本文件后刷新哈希与快照
```

与上游的有意偏离：官方 skill 推荐 SQLModel，本项目使用 **SQLAlchemy 2.0**。原因是大型项目需要 ORM 模型、领域实体、DTO 三者解耦，SQLModel 把它们合成一个类，不利于分层。

---

## 1. 分层架构

```
            ┌──────────── api（接口层 / 组合根）────────────┐
            │ routers · dependencies · middleware · lifespan │
            └───────────────┬──────────────────┬─────────────┘
                            ▼                  ▼
        application（用例 · DTO · 业务异常 · ports）   infra（ports 的实现）
                            │                  │
                            ▼                  │
                     domain（实体）◀───────────┘
        config（配置 · 日志）：任何层都可依赖，自身不依赖其他层
```

| 层 | 可以依赖 | 禁止 |
|----|---------|------|
| `domain` | 标准库 | 任何框架、ORM、其他层 |
| `application` | domain、pydantic、loguru、config | fastapi、sqlalchemy、redis、httpx、infra |
| `infra` | application（ports / errors）、domain、config | api |
| `api` | 以上全部 | 在路由里写业务规则、直接用 Session |

核心规则：

1. **业务层只认端口**：`application/ports/` 用 Protocol 声明仓储、工作单元、缓存、任务队列、LLM 等能力，`infra` 实现，`api/dependencies.py` 装配。
2. **ORM 模型不出 infra**：仓储负责 ORM 模型 ↔ 领域实体转换，应用层拿到的永远是 `domain.entities`。
3. **不用全局单例**：所有共享资源在 `api/lifespan.py` 中创建，挂在 `app.state`，经 `XxxDep` 注入。
4. **每个包的 `__init__.py` 必须用 docstring 写明职责与禁止事项**，新建包时同样要写。

---

## 2. 目录结构

```
fastapi-app/
├── src/
│   ├── main.py                 # create_app() 装配 + main() 按配置启动 uvicorn
│   ├── healthcheck.py          # 容器健康检查：python -m src.healthcheck [--ready]
│   ├── config/                 # settings.py（分层配置）· logging.py（loguru + request_id）
│   ├── domain/entities/        # user.py · item.py（dataclass 实体）
│   ├── application/
│   │   ├── errors.py           # AppError 体系（不含 HTTP 状态码）
│   │   ├── ports/              # repositories.py · security.py · services.py
│   │   ├── dto/                # common.py（Page）· auth.py · items.py
│   │   └── use_cases/          # auth.py（AuthService）· items.py（ItemService，业务样板）
│   ├── infra/
│   │   ├── db/                 # base.py · engine.py · unit_of_work.py · models/
│   │   ├── repositories/       # base.py · users.py · items.py
│   │   ├── cache/              # redis_cache.py · memory_cache.py · rate_limiter.py
│   │   ├── security/           # password.py（bcrypt，线程池）· jwt.py（PyJWT）
│   │   ├── tasks/              # jobs.py · queue.py · worker.py（ARQ）
│   │   └── adapters/           # llm.py（OpenAI 兼容协议）
│   └── api/
│       ├── lifespan.py         # 创建/释放 DB、Redis、HTTP 客户端、任务队列
│       ├── dependencies.py     # 依赖注入组合根：XxxDep / CurrentUserDep / PageParamsDep
│       ├── middleware.py       # RequestContext（request_id/访问日志/500 兜底）· RateLimit
│       ├── errors.py           # 异常 → HTTP 状态码 + 统一错误体
│       ├── responses.py        # ApiResponse[T] / ErrorResponse
│       ├── router.py           # /api/v1 路由汇总
│       └── routers/            # health.py · auth.py · items.py
├── alembic/                    # 迁移（异步引擎，地址来自配置）
├── tests/                      # SQLite + 内存缓存，无需外部服务
├── scripts/                    # check_skills.py（上游规范同步）
├── config.toml                 # 非敏感默认配置
├── .env.example                # 敏感配置模板
├── Dockerfile · compose.yml · deploy.sh
└── AGENTS.md                   # 本文件
```

---

## 3. 请求处理链路

```
RequestContextMiddleware   生成/透传 X-Request-ID，访问日志，未捕获异常 → 500 统一错误体
  → CORSMiddleware
  → RateLimitMiddleware    IP + 路径滑动窗口；Redis 故障时放行
  → GZipMiddleware
  → 路由（参数校验）→ XxxService（业务）→ UnitOfWork / 仓储 / 缓存 / 任务队列
  → AppError 由 api/errors.py 映射为 HTTP 状态码
```

统一响应格式（`code` 始终为字符串）：

```json
{"code": "OK", "message": "success", "data": {...}}
{"code": "NOT_FOUND", "message": "物品不存在", "request_id": "…", "details": null}
```

| 业务异常 | HTTP | code |
|---------|------|------|
| `NotFoundError` | 404 | NOT_FOUND |
| `ConflictError` | 409 | CONFLICT |
| `InvalidInputError` | 422 | INVALID_INPUT |
| `AuthenticationError` | 401 | AUTHENTICATION_FAILED |
| `PermissionDeniedError` | 403 | PERMISSION_DENIED |
| `IntegrationError` | 502 | INTEGRATION_ERROR |
| 请求参数校验失败 | 422 | VALIDATION_ERROR |
| 限流 | 429 | RATE_LIMITED |

---

## 4. 命令行工具 fastapi-scaffold：增删业务模块、创建项目、更新工具

> **AI 请读这一节。** 用户说“新增模块 / 资源 / CRUD 接口 / 数据表”时，**用 `fastapi-scaffold add` 生成**，
> 不要手写它能生成的文件；生成之后再按业务修改。用户要删掉一个用 `add` 加的模块时，**用 `fastapi-scaffold remove`**（见 4.5）。
>
> 只输入 `fastapi-scaffold` 会列出全部命令；只输入 `fastapi-scaffold add` 这类命令名、或加 `--help`，会列出它的参数和示例。

### 4.0 命令与参数详解

**通用**

| 写法 | 作用 |
|------|------|
| `fastapi-scaffold` | 不带任何参数：列出全部命令和常用示例 |
| `fastapi-scaffold <命令> --help`（或 `-h`） | 显示该命令每个参数的说明和示例 |
| `fastapi-scaffold new` / `add` / `remove` | 这三个命令不带参数时，等同于 `--help` |
| `fastapi-scaffold -V`（或 `--version`） | 显示版本号 |

**`new <目录>`：创建新项目**（在项目目录之外执行）

| 参数 | 作用 | 默认 | 什么时候用 |
|------|------|------|-----------|
| `<目录>` | 新项目所在目录，不存在会自动创建；目录名即默认项目名 | 必填 | 每次都要 |
| `--name 项目名` | 项目名，只能用小写字母、数字、连字符，以字母开头；写进 `pyproject.toml`、compose、镜像名 | 目录名（下划线转为连字符） | 目录名不适合当项目名时，如目录叫 `My_API` |
| `--title 展示名` | 给人看的名称，写进 `config.toml` 的 `[app] name`（接口文档标题）和 README | 由项目名生成，如 `order-service` → `Order Service` | 想用中文标题时，如 `--title "订单服务"` |
| `--port 端口` | 服务端口，写进 `config.toml`、Dockerfile、compose | `18089` | 同一台机器跑多个服务、避免端口冲突时 |
| `--force` | 目标目录不为空时仍然写入（同名文件会被覆盖） | 不覆盖，目录非空直接报错 | **只在用户明确同意覆盖时**使用 |
| `--no-git` | 不执行 `git init` | 会初始化 git 并暂存全部文件（不提交） | 项目要放进已有仓库的子目录时 |
| `--no-lock` | 不执行 `uv lock` | 会生成 `uv.lock` | 本机没装 uv 或离线时 |

**`add <模块名>`：新增业务模块**（在项目根目录执行）

| 参数 | 作用 | 默认 | 什么时候用 |
|------|------|------|-----------|
| `<模块名>` | **复数**、小写字母 + 下划线，如 `orders`、`line_items`。它就是表名、接口地址（`/api/v1/orders`）和部分文件名 | 必填 | 每次都要 |
| `--label 中文名` | 模块的中文名称。用在接口文档分组、接口说明（“分页查询我的订单”）、错误提示（“订单不存在”）、字段说明和文件注释里 | 用英文单数名，文案会变成“order不存在” | **建议每次都写** |
| `--singular 单数` | 单数形式，用于类名（`Order`、`OrderService`）和实体文件名（`order.py`） | 按英文规则从模块名推断：`orders→order`、`categories→category`、`addresses→address` | 推断不出（`status`、`news`，会直接报错）或推断错（`movies` 会推成 `movy`）时 |
| `--path 目录` | 项目根目录（包含 `src/` 和 `alembic/` 的目录） | 当前目录 | 不在项目根目录执行时 |
| `--dry-run` | 只预览：列出将要生成和修改的文件，不写入任何内容 | 直接生成 | 不确定参数是否正确时，**先预览一遍**；输出第一行会写出推断的单数 |
| `--no-format` | 生成后不调用 ruff 整理 import 顺序和格式 | 会整理（需要先 `uv sync`，没装好时自动跳过并提示） | 一般不用 |

**`remove <模块名>`：删除 `add` 生成的模块**（在项目根目录执行）

| 参数 | 作用 | 默认 | 什么时候用 |
|------|------|------|-----------|
| `<模块名>` | 与 `add` 时相同的模块名，如 `orders` | 必填 | 每次都要 |
| `--singular 单数` | 单数形式 | 从模块代码中自动读取 | 一般不用；代码被大改、读不出来时 |
| `--path 目录` | 项目根目录 | 当前目录 | 不在项目根目录执行时 |
| `--dry-run` | 只预览：列出将要删除的文件、撤销的注册、找不到而跳过的部分，不改动任何内容 | 直接执行 | **删除前先预览**，并把结果给用户确认 |
| `-y` / `--yes` | 不询问直接执行 | 列出改动后要求输入 `y` 确认 | 用户已确认后；**AI 的终端是非交互环境，必须加**，否则直接报错且不删除任何东西 |
| `--purge-migration` | 连同建表迁移文件一起删除 | 保留建表迁移 | 只在模块刚 `add`、迁移从未在任何数据库执行过时；它必须是当前最新迁移，否则拒绝执行 |
| `--no-format` | 删除后不调用 ruff 整理被修改文件 | 会整理 | 一般不用 |

**`update`：更新 fastapi-scaffold 自身**

| 参数 | 作用 | 默认 | 什么时候用 |
|------|------|------|-----------|
| （无参数） | 下载最新版本、校验 SHA-256、试运行通过后替换当前程序 | — | 日常更新 |
| `--check` | 只检查有没有新版本，不下载 | — | 想先看看版本时 |
| `--mirror [地址]` | 通过加速源下载；不写地址时用默认加速源 `gh-proxy.com`，失败会自动回退直连 | 直连 GitHub | GitHub 访问慢或连不上时 |
| `--to 版本` | 安装指定版本，如 `0.2.0`，可以降级 | 最新版 | 新版本有问题需要回退时 |
| `--force` | 版本相同也重新下载安装 | 版本相同时跳过 | 程序文件损坏时 |

- macOS / Linux 装在 `/usr/local/bin` 时普通用户没有写权限，用 `sudo fastapi-scaffold update`
- 通过 `uv tool install` 安装的不能自更新，命令会提示改用 `uv tool install --force ...`

**`info`**：显示版本号和内置模板位置，没有参数。

### 4.1 新增业务模块（最常用）

在**项目根目录**执行，AI 按下面的顺序做：

1. **确认工具已安装**：`fastapi-scaffold --version`。没有则按 4.6 安装（先征得用户同意）。
2. **确定参数**（每个参数的含义见 4.0；用户没说的自己决定，不要反复追问）：
   - 模块名用**复数**；`--label` 用用户说的中文名（用户说“加一个订单模块” → `orders --label 订单`）
   - 名字是 `status`、`news` 这类推断不出单数的词，或 `movies` 这类会推断错的词，加 `--singular`

3. **执行**（不确定时先加 `--dry-run` 预览一次）：

   ```bash
   fastapi-scaffold add orders --label 订单
   fastapi-scaffold add line_items --singular line_item
   fastapi-scaffold add orders --dry-run
   ```

   **看输出里的单数名**，不对就用 `--singular` 重来。
4. **按业务修改样板**（见 4.3）。
5. **验证**：`uv run ruff check . && uv run pytest`，全部通过再交付（测试用临时 SQLite，不需要真实数据库）。
   项目启用了数据库、且表结构由本项目管理时，再执行 `uv run alembic upgrade head` 建表（见第 9 节）。

### 4.2 命令做了什么

生成 8 个文件（以 `orders` / `order` 为例）：

| 文件 | 内容 |
|------|------|
| `src/domain/entities/order.py` | 领域实体 |
| `src/application/dto/orders.py` | `OrderCreate` / `OrderUpdate` / `OrderOut` |
| `src/application/use_cases/orders.py` | `OrderService`：CRUD、读缓存、归属校验 |
| `src/infra/db/models/order.py` | ORM 模型 `OrderModel` |
| `src/infra/repositories/orders.py` | `SqlOrderRepository`（ORM 与实体互转） |
| `src/api/routers/orders.py` | 路由 `/api/v1/orders`（需登录，带 `summary` + `description`） |
| `alembic/versions/日期_修订号_add_orders.py` | 建表迁移，接在当前 alembic head 之后 |
| `tests/test_orders.py` | 样板测试（正常流程、未登录、越权、分页） |

并自动注册到 5 个已有文件：`src/api/router.py`（include 路由）、`src/application/ports/repositories.py`（仓储协议 + UnitOfWork 属性）、
`src/infra/db/unit_of_work.py`、`src/api/dependencies.py`（`OrderServiceDep`）、`src/infra/db/models/__init__.py`。
这些文件由模板里的 `items` 样板渲染而来。

### 4.3 生成之后必须做（AI 的工作）

1. 样板字段只有 `name` / `description` / `owner_id`。**按业务修改**：实体、DTO、ORM 模型、仓储里的转换函数、用例里的业务规则、测试。
2. 把路由的 `summary` / `description` 和 DTO 字段的 `Field(description=...)` 改成真实的业务说明（每个接口必须有，`tests/test_openapi_docs.py` 会检查，见第 6 节第 13 条）。
3. 改了模型字段后，用 `uv run alembic revision --autogenerate -m "..."` **另起一个迁移**并人工检查；**不要手改已应用的迁移**（命令生成的建表迁移只对应样板字段）。
4. 缓存 TTL 默认用 `cache.default_ttl`；需要单独配置时在 `CacheSettings` 里加字段。

### 4.4 约定与限制

- 注册依赖源码里的 `# [scaffold:xxx]` 锚点注释（`repositories.py`、`unit_of_work.py`、`dependencies.py`、`router.py`），**不要删除**；缺失时命令报错且**不会写入任何文件**
- 旧版本的命令名 `add-module` 已改为 `add`，不再支持旧名
- 同名模块已存在、当前目录不是脚手架项目、锚点缺失时命令直接失败，**不会覆盖**任何已有文件；遇到时先问用户，不要手动绕过
- 不要为了“方便”跳过分层：路由里不直接用 Session，业务层不 import infra（见第 1 节）

### 4.5 删除业务模块：remove

`remove` 只用来删除 `add` 生成的模块，与 `add` 完全对称：删除那 7 个模块文件，并从 5 个已有文件中撤销注册。
刚 `add` 完、还没执行过迁移时，`remove --purge-migration` 会让项目**逐字节恢复原样**。

AI 按下面的顺序做（删除不可逆，**必须先让用户确认**）：

1. 先预览：`fastapi-scaffold remove orders --dry-run`，把输出里“将删除文件 / 将撤销注册 / 没找到”的列表给用户看。
   标着“未提交到 git，删除后无法找回”的文件要特别提醒。
2. 用户同意后执行：`fastapi-scaffold remove orders --yes`（AI 的终端是非交互环境，不加 `--yes` 会直接报错，不会删除任何东西）。
3. 处理迁移（二选一）：
   - **模块已经部署过 / 迁移已在任何数据库执行过**：不加 `--purge-migration`。建表迁移会保留（历史迁移不能删），
     然后执行 `uv run alembic revision --autogenerate -m "drop orders"` 生成删表迁移并人工检查（需要连接已升级到最新的数据库）。
     在此之前 `alembic check` 会提示模型与迁移不一致，这是预期的
   - **刚 `add`、迁移从未在任何地方执行过**：加 `--purge-migration` 连建表迁移一起删。只有它是当前 alembic head 时才允许，否则命令拒绝执行
4. 验证：`uv run ruff check . && uv run pytest`。

| 参数 | 说明 |
|------|------|
| `<模块名>` | 与 `add` 时相同，如 `orders` |
| `--singular` | 单数形式，默认从模块代码中读取，通常不用填 |
| `--dry-run` | 只列出将要删除和修改的内容，不写文件 |
| `-y` / `--yes` | 不询问直接执行（非交互环境必须加） |
| `--purge-migration` | 连同建表迁移一起删除（见上面第 3 步） |
| `--no-format` | 不调用 ruff 整理格式 |

- 注册内容被手动改过时，`remove` 找不到的部分会列为“将跳过”而不报错；执行后请检查这些文件
- 不能删除内置的 `auth` / `users`；模块不存在时命令报错且不改动任何文件

### 4.6 安装、更新命令行工具

`fastapi-scaffold --version` 报找不到命令时，**先征得用户同意**（会往系统可执行目录写入文件，macOS / Linux 可能要输入 sudo 密码），再执行一键安装；不要用 `pip install` / `npm install`：

```bash
# macOS 和 Linux
curl -LsSf https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh
```

```powershell
# Windows（CMD 和 PowerShell 都可以直接运行）
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
```

GitHub 访问慢或超时（常见于中国大陆网络）时用加速源版本，加速源失败会自动回退直连：

```bash
curl -LsSf https://gh-proxy.com/https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.sh | sh -s -- --mirror
```

```powershell
powershell -ExecutionPolicy ByPass -c "[Environment]::SetEnvironmentVariable('FASTAPI_SCAFFOLD_MIRROR','1'); irm https://gh-proxy.com/https://raw.githubusercontent.com/svendou/fastapi-scaffold-cli/main/install.ps1 | iex"
```

- 需要输入 sudo 密码时 AI 无法代替用户输入，请让用户在**自己的终端**里执行
- Windows 装完提示找不到命令时，让用户重开一个终端。macOS / Linux 装到 `/usr/local/bin`，Windows 装到 `%LOCALAPPDATA%\Microsoft\WindowsApps`，都已在 PATH 中
- **更新**：`fastapi-scaffold update`（下载新版本、校验 SHA-256 后替换自身）；GitHub 慢时用 `fastapi-scaffold update --mirror`，只检查不下载用 `--check`。macOS / Linux 装在 `/usr/local/bin` 时需要 `sudo fastapi-scaffold update`。也可以重新执行上面的安装命令

### 4.7 创建新项目（在项目目录之外执行）

```bash
fastapi-scaffold new ./order-service --title "订单服务" --port 18090
```

| 参数 | 说明 | 默认 |
|------|------|------|
| `<目录>` | 项目目录，目录名即项目名 | 必填 |
| `--name` | 项目名，小写字母/数字/连字符，以字母开头 | 取目录名 |
| `--title` | 展示名称 | 由项目名生成 |
| `--port` | 服务端口 | 18089 |
| `--force` | 目录非空时仍然写入（需用户明确同意） | 否 |
| `--no-git` / `--no-lock` | 不初始化 git / 不执行 `uv lock` | |

会复制模板、替换项目名和端口、生成带**随机密钥**的 `.env`（不要打印、不要提交）、执行 `uv lock`、`git init`。
然后 `cd` 进去执行 `uv sync`、`uv run python -m src.main` 即可启动。数据库和 Redis 默认不使用，需要时按第 5 节“数据库与 Redis”配置连接地址。

### 4.8 常见报错

| 报错 | 处理 |
|------|------|
| 无法推断单数形式 | 加 `--singular xxx` |
| 不是 fastapi-scaffold 生成的项目 | `cd` 到项目根目录（有 `src/main.py` 和 `alembic/`）再执行 |
| 找不到注册锚点 | 恢复被删除的 `# [scaffold:xxx]` 注释，或按 4.9 手动注册 |
| 模块已存在，文件冲突 | 换模块名；不要覆盖 |
| 未能运行 ruff | 先 `uv sync`，再 `uv run ruff check --fix . && uv run ruff format .` |
| 目录非空（`new`） | 换目录，或经用户同意后加 `--force` |
| 非交互环境请加 --yes（`remove`） | 先 `--dry-run` 给用户确认，再加 `--yes` |
| 不是当前 alembic head（`remove --purge-migration`） | 之后有迁移依赖它，去掉 `--purge-migration`，另写删表迁移 |
| 没有权限写入（`update`） | macOS / Linux 用 `sudo fastapi-scaffold update`；Windows 先关闭其它正在运行的 fastapi-scaffold |
| 下载失败（`update` / 安装） | GitHub 访问不稳定，加 `--mirror` 或改用加速源安装命令 |

### 4.9 没有命令行工具时手动完成（`orders` 为例，照抄 `items` 样板）

| 步骤 | 文件 | 内容 |
|-----|------|------|
| 1 | `src/domain/entities/order.py` | `@dataclass(slots=True, kw_only=True) class Order` |
| 2 | `src/application/ports/repositories.py` | 新增 `OrderRepository` 协议，并在 `UnitOfWork` 协议加 `orders` |
| 3 | `src/application/dto/orders.py` | `OrderCreate` / `OrderUpdate` / `OrderOut(from_attributes=True)` |
| 4 | `src/application/use_cases/orders.py` | `OrderService(uow, ...)`，写操作后 `await uow.commit()` |
| 5 | `src/infra/db/models/order.py` + `models/__init__.py` | `OrderModel(TimestampMixin, Base)` 并在注册表导入 |
| 6 | `src/infra/repositories/orders.py` | `SqlOrderRepository(SqlRepository)` + `_to_entity()` |
| 7 | `src/infra/db/unit_of_work.py` | `self.orders = SqlOrderRepository(session)` |
| 8 | `src/api/dependencies.py` | `get_order_service` + `OrderServiceDep` |
| 9 | `src/api/routers/orders.py` + `src/api/router.py` | 路由并 include；每个接口写 `summary` + `description`（第 6 节第 13 条） |
| 10 | 迁移 | `uv run alembic revision --autogenerate -m "add orders"`，**人工检查**后 `upgrade head` |
| 11 | `tests/test_orders.py` | 至少覆盖：正常流程、未登录 401、越权访问 404、参数校验 422 |

---

## 5. 关键约定

**数据库与 Redis**：默认都不使用（`config.toml` 中 `enabled = false`），关闭时应用完全不连接它们、也不需要填写地址。项目**只负责连接和使用**：不创建、不启动数据库，应用启动时也不建表；库和表由使用者准备与管理。
- 开启数据库：在 `config.toml` 的 `[database]` 中设置 `enabled = true`，在 `.env` 中填写 `DATABASE__URL`。PostgreSQL 用 `postgresql+asyncpg://user:password@host:5432/dbname`，MySQL 用 `mysql+aiomysql://user:password@host:3306/dbname?charset=utf8mb4`；写成不带异步驱动的地址（如 `mysql://`）时启动即报错并给出正确写法
- 开启 Redis：在 `config.toml` 的 `[redis]` 中设置 `enabled = true`，在 `.env` 中填写 `REDIS__URL`。未开启时缓存 / 限流 / 任务队列在进程内实现（单进程有效）
- 开关打开但没填地址，启动时直接报错，不会带着错误配置运行
- 分工：`config.toml` 只放开关与不敏感的参数（可提交 git）；连接地址含账号密码，只放 `.env`（不提交 git）
- 数据库未开启时，依赖数据库的接口（认证、业务模块）返回 503 `FEATURE_DISABLED`，并在消息中说明如何开启
- 迁移：部署时只有 `database.migrate_on_deploy = true` 才自动执行（默认 `false`，连接已有的线上库时不会改动表结构）；需要时手动执行，见第 9 节
- AI 不要替用户启动、创建或部署数据库 / Redis，也不要往 compose 里加数据库服务；只修改连接配置

**事务**：一次请求一个 `UnitOfWork`。仓储只 `flush` 不提交；用例显式 `await uow.commit()`；未提交的修改在请求结束时自动回滚。唯一约束冲突在 commit 时转为 `ConflictError`。

**缓存**：只通过 `CacheStore` 端口；值必须可 JSON 序列化（Pydantic 用 `model_dump(mode="json")`）；**必须设置 TTL**（TTL 从 `settings.cache.*` 读取）；写操作**提交成功后**再删除缓存。缓存是尽力而为的，Redis 故障时自动回落数据库；未开启 Redis 时使用进程内缓存。

**后台任务**：在 `infra/tasks/jobs.py` 定义 `async def job(ctx, **kwargs)` 并加入 `JOBS`；业务层 `await tasks.enqueue("job", ...)`，放在 commit 之后，投递失败不影响主流程。开启 Redis 并部署 `worker`（`.env` 设 `COMPOSE_PROFILES=worker`）时由独立进程执行；未开启 Redis 时在 API 进程内执行。

**认证**：路由参数加 `user: CurrentUserDep` 即受保护。越权访问他人资源统一返回 404（不暴露资源是否存在）。

**阻塞操作**：async 函数内禁止阻塞 I/O 与 CPU 密集计算（如 bcrypt），使用 `anyio.to_thread.run_sync` 或改用 `def` 路由。

**出站 HTTP**：只用注入的 `HttpClientDep`（共享连接池），外部异常转换为 `IntegrationError`。

**大模型（LLM）**：可以同时配置多个模型（通义、DeepSeek、GPT……），调用时用名称选择。

- 配置：`config.toml` 中每个模型一段 `[llm.models.<名称>]`，写 `model`（服务商的模型 ID）和 `base_url`（OpenAI 兼容接口地址），
  可选 `timeout_seconds`；`[llm] default` 指定不传名称时用哪个（留空则调用时必须指定）
- 密钥：放 `.env`，变量名 `LLM__MODELS__<名称大写>__API_KEY`，如 `LLM__MODELS__QWEN__API_KEY=sk-xxx`
- 名称只用小写字母、数字、下划线（环境变量名里不能有 `-` 和 `.`）

```toml
[llm]
default = "qwen"

[llm.models.qwen]
model = "qwen-max"
base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"

[llm.models.gpt]
model = "gpt-4o-mini"
base_url = "https://api.openai.com/v1"
```

- 使用：路由注入 `LanguageModelDep`，或用例通过构造函数接收 `LanguageModel` 端口（业务层不直接 import 适配器）：

```python
messages = [{"role": "user", "content": "你好"}]

# 不传 model_name：用 [llm] default 指定的模型
reply = await llm.chat(messages)

# 指定模型：名称就是 config.toml 里的 [llm.models.<名称>]
reply = await llm.chat(messages, model_name="gpt")
```

- 错误：名称不存在 → `InvalidInputError`（提示里列出已配置的模型）；没配置任何模型或缺少密钥 → `FeatureDisabledError`（提示要设置的变量名）；
  调用失败 → `IntegrationError`

**配置**：优先级 `环境变量 > .env > config.toml > 代码默认值`；嵌套用双下划线（`SERVER__PORT`）。密钥只放 `.env`，类型用 `SecretStr`。`APP__ENV=prod` 时启动校验密钥强度、禁止 CORS `*`、关闭 `/docs`。

**日志**：只用 `from loguru import logger`，参数用 `{}` 占位而非 f-string；request_id 自动附加；禁止打印密钥、令牌、密码。

**时间**：`datetime.now(UTC)`，禁止 `datetime.utcnow()`。

---

## 6. FastAPI 规范（摘自官方 SKILL）

1. **Annotated 声明一切参数与依赖**，并为依赖建立可复用别名：`CurrentUserDep = Annotated[User, Depends(get_current_user)]`。
2. **优先使用返回类型注解**（`-> ApiResponse[ItemOut]`），仅当返回值与公开 schema 不同时才用 `response_model`。
3. **不用 `...`** 作为必填参数或模型字段的默认值。
4. **不用 `RootModel`**，用 `Annotated[list[int], Field(min_length=1), Body()]`。
5. **不用 `ORJSONResponse` / `UJSONResponse`**（已弃用），由返回类型交给 Pydantic 序列化。
6. **路由级 prefix / tags / 共享依赖声明在 `APIRouter(...)` 上**，不写在 `include_router()`。
7. **async 仅用于确定不阻塞的逻辑**；拿不准时用 `def`（自动进线程池）。
8. **一个 HTTP 方法一个函数**。
9. **请求体大小用 `max_body_size` 限制**（已在 `create_app` 按 `app.max_body_size` 配置）。
10. 流式响应 / SSE 用 `response_class=EventSourceResponse` + `yield`。
11. 可观测性优先使用 FastAPI 原生 OpenTelemetry（见 `.env.example` 中的 `OTEL_*`）。
12. 启动可用 FastAPI CLI：`uv run fastapi dev`（入口见 `pyproject.toml` 的 `[tool.fastapi]`）。
13. **每个接口必须写 `summary` 和 `description`**（本项目约定，`tests/test_openapi_docs.py` 强制检查，漏写测试失败）：
    - `summary`：一句短语，列表里一眼看懂，如“分页查询我的物品”
    - `description`：写在装饰器的 `description=` 参数里（不要依赖 docstring），说明做什么、数据范围、非显而易见的规则（权限/归属、缓存、限流、幂等）和会返回的业务错误码；**不能和 `summary` 一样**
    - `tags` 声明在 `APIRouter(tags=[...])` 上
    - 含义不自明的请求/响应字段用 `Field(description="...")`，路径与查询参数用 `Path/Query(description=...)`

    ```python
    @router.post(
        "/keyword-search-volume",
        summary="查询关键词搜索量",
        description=(
            "按关键词查询月度搜索量与搜索排名，并返回前三个商品。"
            "关键词为空返回 422；上游服务不可用返回 502。"
        ),
    )
    ```

---

## 7. Python 规范（摘自 Python Patterns SKILL）

- 类型注解必写，使用 3.11+ 语法：`list[str]`、`str | None`，不用 `List` / `Optional`
- 捕获具体异常并 `raise ... from exc`，禁止裸 `except:` 和静默吞异常
- `is None` 判空、`isinstance()` 判类型
- 禁止可变默认参数（`def f(items=[])`）、禁止 `from x import *`
- f-string 格式化（日志除外，见第 5 节），`pathlib.Path` 处理路径
- 资源用 `with` / `async with` 管理；大数据量用生成器
- 数据容器优先 `dataclass(slots=True)`（领域实体）或 Pydantic（DTO）

---

## 8. 测试

- `uv run pytest`：使用 `tests/conftest.py` 的 `client` / `auth_headers` 夹具，SQLite 临时库 + 进程内缓存，无需 Docker
- 每个业务模块一个 `tests/test_<模块>.py`；断言状态码和 `code` 字段
- CI（`.github/workflows/ci.yml`）执行 lint、测试、迁移校验，均不依赖 Docker

---

## 9. 数据库迁移

只在启用了数据库、且**表结构由本项目管理**时才需要；连接已有的库、表结构由别处维护时，不要执行迁移。

- 本地建表 / 升级：`uv run alembic upgrade head`（使用 `.env` 中的 `DATABASE__URL`；也可用 `-x url=...` 临时指定）
- 部署：`config.toml` 设 `[database] migrate_on_deploy = true` 后，`./deploy.sh deploy` 会在切换新版本前自动迁移；保持 `false` 时只能用 `./deploy.sh migrate` 手动执行
- **迁移前请自行备份数据库**，部署脚本不会备份
- 迁移文件只用 `alembic revision --autogenerate` 生成，再人工检查
- `uv run alembic check` 用于确认模型与迁移一致（CI 中强制执行）
- **迁移必须向后兼容（先加后删）**：部署时先迁移再切换版本，失败会回滚到旧镜像，旧代码必须能在新表结构上运行。删字段分两次发布：先停止使用，再删除
- 约束命名由 `infra/db/base.py` 的 `NAMING_CONVENTION` 统一生成，不要手写约束名

---

## 10. 部署

服务器（Linux + Docker Compose v2）。**只部署应用本身**，数据库 / Redis 由你自行提供：在 `config.toml` 中开启，在 `.env` 中配置地址；它们在宿主机上时，容器内地址写 `host.docker.internal`。

```bash
./deploy.sh deploy             # 构建 → 迁移（仅 migrate_on_deploy=true 时）→ 切换 → 健康检查，失败自动回滚
./deploy.sh deploy --no-cache  # 拉取最新基础镜像全量构建
./deploy.sh rollback           # 回滚到上一个版本（镜像标签 :previous）
./deploy.sh migrate           # 手动执行迁移（启用了数据库时）
./deploy.sh status | logs [服务] [行数] | restart [服务] | shell [服务] | prune
```

- 镜像两阶段构建：`astral/uv` 安装依赖 → `python:3.11-slim-trixie` 运行，非 root、只读根文件系统
- uvicorn 参数（workers、`limit_max_requests` 回收内存、优雅关闭等）全部来自 `settings.server`，本地 `python -m src.main` 与容器完全一致
- 防内存膨胀：`limit_max_requests` 定期重启 worker、`MALLOC_ARENA_MAX=2`、compose `mem_limit`
- 后台任务 `worker` 容器默认不部署；开启 Redis 后在 `.env` 设置 `COMPOSE_PROFILES=worker`，`deploy.sh` 会一并部署
- 服务端口默认 `18089`

---

## 11. 常用命令

```bash
uv sync                                  # 安装依赖（含 dev 组）
uv run pre-commit install                # 安装提交钩子
uv run alembic upgrade head              # 建表（仅启用数据库、且表结构由本项目管理时）
fastapi-scaffold add orders --label 订单          # 新增业务模块（见第 4 节）
fastapi-scaffold remove orders --dry-run         # 预览删除模块（见 4.5）
uv run python -m src.main                # 启动（配置见 config.toml [server]）
uv run fastapi dev                       # 或使用 FastAPI CLI 热重载
uv run arq src.infra.tasks.worker.WorkerSettings   # 本地启动任务 worker（需要先开启 Redis）
uv run ruff check . && uv run ruff format --check . && uv run pytest   # 提交前检查
```
