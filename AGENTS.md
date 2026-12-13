# AGENTS.md — 项目开发规范

> 开发者和 AI 编码助手先阅读本文件，再按任务查阅链接的通用规范。
> 项目专用规则维护在这里，README.md 用于业务说明。

---

## 0. 规范来源

第 6、7 节链接到项目随附的规范。上游来源如下：

| 来源 | 原始链接 |
|------|---------|
| FastAPI 官方 SKILL | https://github.com/fastapi/fastapi/blob/master/fastapi/.agents/skills/fastapi/SKILL.md |
| Python Patterns SKILL | https://github.com/affaan-m/ECC/blob/main/skills/python-patterns/SKILL.md |

上游 FastAPI 规范推荐 SQLModel，本项目使用 **SQLAlchemy 2.0** 实现持久化。ORM 模型、应用层 DTO 和按需建立的领域模型各自按职责定义，选型见第 1 节。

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

箭头表示允许的依赖方向。查询、采集或聚合模块可以通过用例、端口和适配器返回查询 DTO。是否引入领域模型取决于业务规则，是否引入仓储取决于持久化需求。

| 层 | 可以依赖 | 禁止 |
|----|---------|------|
| `domain` | 仅标准库，所需的外部数据由应用层通过端口获取后传入 | 依赖框架、ORM 或其他层，执行网络、数据库或文件 I/O |
| `application` | domain、pydantic、loguru、config | fastapi、sqlalchemy、redis、httpx、infra |
| `infra` | application（ports / DTO / errors）、domain、config | api |
| `api` | 以上全部 | 在路由里写业务规则、直接用 Session |

核心规则：

1. **业务层只认端口**：`application/ports/` 用 Protocol 声明仓储、工作单元、LLM 等能力，`infra` 实现，`api/dependencies.py` 装配。
2. **ORM 模型不出 infra**：仓储按应用层端口的约定返回查询 DTO 或领域模型，ORM 对象仅在基础设施层使用。
3. **按生命周期装配依赖。**

   - **跨请求复用的资源**由 `api/lifespan.py` 创建并在应用关闭时释放，例如数据库引擎、Redis 客户端和 HTTP 连接池。资源挂在 `app.state`，通过依赖注入使用，避免模块级全局单例。新增初始化逻辑时，在代码旁或函数的 docstring 中写明资源用途，以及适用的启用条件、顺序依赖和清理方式。
   - **轻量适配器和无状态用例**默认由 `api/dependencies.py` 按请求装配。例如，上游适配器在构造时接收共享 HTTP 客户端和上游地址，在业务调用其方法时才发起请求。
   - **启动预热**按业务需要引入。登录、预查询或加载数据通常可以推迟到首次使用。例如，LLM 适配器在启动时创建，具体模型在首次调用时初始化。需要提前执行时，说明原因及失败对启动或相关功能的影响。每个 worker 都会执行自己的 `lifespan`，有外部副作用的操作应写明是每个 worker 各执行一次，还是整个部署只应执行一次。

4. **每个包的 `__init__.py` 必须用 docstring 写明职责与禁止事项**，新建包时同样要写。

**模型归属与选择**

| 模型职责 | 位置 | 选择依据 |
|----------|------|----------|
| 请求、响应和查询结果 | `application/dto/` | 通常用 Pydantic 校验字段并序列化。只读用例可以直接返回查询 DTO。 |
| 上游原始响应 | `infra/adapters/` | 外部字段或协议需要映射时，在适配器内解析，并转换为端口约定的类型。 |
| 领域实体和值对象 | `domain/` | 当业务需要维护身份、生命周期、状态约束或领域运算时建立，只依赖标准库。 |
| 数据表映射 | `infra/db/models/` | 用 SQLAlchemy 描述列、关联和数据库约束。 |

端口可以引用应用层 DTO，适配器可以直接构造它。数据结构一致且职责相同时复用同一类型。例如，仓储可以直接返回订单列表的查询 DTO，订单状态流转等业务规则则由领域模型维护。

---

## 2. 目录结构

```
fastapi-app/
├── src/
│   ├── main.py                 # ASGI 入口 + 按配置启动 uvicorn
│   ├── healthcheck.py          # 容器健康检查：python -m src.healthcheck [--ready]
│   ├── config/                 # settings.py（分层配置）· logging.py（loguru + request_id）
│   ├── domain/entities/        # 按需实现领域实体（dataclass），add --db 创建骨架
│   ├── application/
│   │   ├── errors.py           # AppError 体系（不含 HTTP 状态码）
│   │   ├── ports/              # repositories/（工作单元和模块仓储协议）· services.py（LLM）
│   │   ├── dto/                # common.py（Page）；add 创建业务 DTO 文件骨架
│   │   └── use_cases/          # add 创建业务用例文件骨架
│   ├── infra/
│   │   ├── db/                 # base.py · engine.py · unit_of_work.py · models/
│   │   ├── repositories/       # base.py；add --db 创建仓储骨架
│   │   └── adapters/           # llm.py（OpenAI 兼容协议）
│   └── api/
│       ├── app.py              # create_app() 装配应用，可单独导入用于测试
│       ├── lifespan.py         # 管理共享 HTTP 客户端及按配置启用的 DB / Redis
│       ├── dependencies.py     # 依赖注入组合根：XxxDep / PageParamsDep
│       ├── middleware.py       # RequestContext（request_id/访问日志）· UnhandledException（500 兜底）
│       ├── errors.py           # 异常 → HTTP 状态码 + 统一错误体
│       ├── responses.py        # ApiResponse[T] / ErrorResponse
│       ├── router.py           # /api/v1 路由汇总
│       └── routers/            # health.py；业务路由由 add 生成
├── alembic/                    # 迁移（异步引擎，地址来自配置）
├── tests/                      # SQLite 临时库，无需外部服务
├── skills/                     # fastapi.md、python-patterns.md，由 fastapi-scaffold skills 更新
├── config.toml                 # 非敏感默认配置
├── .env                        # 本地环境配置，按需填写密钥
├── Dockerfile · compose.yml · deploy.sh
└── AGENTS.md                   # 本文件
```

---

## 3. 请求处理链路

```
RequestContextMiddleware   生成/透传 X-Request-ID，访问日志
  → CORSMiddleware
  → UnhandledExceptionMiddleware   未捕获异常 → 500 统一错误体
  → GZipMiddleware
  → 路由（参数校验）→ 用例（业务）→ 按需调用仓储或其他端口
  → AppError 由 api/errors.py 映射为 HTTP 状态码
```

统一响应格式（`code` 始终为字符串）：

```json
{"code": "OK", "message": "success", "data": {...}}
{"code": "NOT_FOUND", "message": "订单不存在", "request_id": "…", "details": null}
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

---

## 4. 项目与模块操作

### 4.0 常用命令

| 命令 | 用途 |
|------|------|
| `fastapi-scaffold add <模块名>` | 默认使用 `--template minimal`，创建无数据库模块骨架。例如 `fastapi-scaffold add topic_pulses` |
| `fastapi-scaffold add topic_pulses --template http` | 创建可运行的 `GET /api/v1/topic_pulses/status`，自动注册 HTTP 客户端依赖，并生成覆盖成功响应和上游失败的 `MockTransport` 测试。该模板用于无数据库模块 |
| `fastapi-scaffold add pinterest_trends --route-prefix /pinterest/trends` | 自定义模块的静态路径，默认总路由下为 `/api/v1/pinterest/trends`。可加 `--dry-run` 预览，删除时使用模块名 `pinterest_trends` |
| `fastapi-scaffold add --db <模块名>` | 创建数据库模块骨架并接入仓储，例如 `fastapi-scaffold add --db orders` |
| `fastapi-scaffold add topic_pulses --template http --dry-run` | 预览将生成的文件、依赖注册、模块清单变更和路由前缀，不写入项目 |
| `fastapi-scaffold add topic_pulses --template http --diff` | 逐行查看格式化前的模块代码、依赖注册和清单差异。`--diff` 自带只读预览，无需再加 `--dry-run` |
| `fastapi-scaffold remove <模块名> --dry-run` | 预览待删除文件、将撤销的注册、清单变更，以及需要人工检查的引用（见 4.5） |
| `fastapi-scaffold remove topic_pulses --diff` | 逐行查看将删除的代码、撤销的注册和模块清单差异，仅预览 |
| `fastapi-scaffold add topic_pulses --template http --diff --file src/api/dependencies.py` | 只显示指定文件的代码差异。`remove` 同样支持 `--file`，路径相对于项目根目录 |
| `fastapi-scaffold remove topic_pulses --diff --file src/config/settings.py` | 检查删除 HTTP 模块时共享配置的处理方式。预览显示该文件保留，并列出需人工核对的模块配置键 |
| `fastapi-scaffold add topic_pulses --template http --file src/config/settings.py` | 预览首次接入所需的共享配置改动。字段已存在时显示「无差异」，退出码为 0 |

完整参数和示例见 `fastapi-scaffold <命令> --help`。

### 4.1 新增业务模块

1. 在项目根目录使用 4.0 中对应的命令。模块名用小写字母、数字和下划线，以字母开头。需要中文标签时加 `--label`。
2. CLI 会自动推断单数，例如 `orders` → `order`。推断错误时可加 `--singular`，例如 `--singular movie`。推断失败时，无数据库模块沿用模块名，`--db` 需要显式指定。
3. 需要预览时加 `--dry-run`。生成后按照 4.3 实现业务代码，再运行 `uv run ruff check . && uv run pytest`。

### 4.2 命令做了什么

默认模板 `--template minimal` 下，`add amazon_threads` 新建 6 个文件。

| 文件 | 职责 |
|------|------|
| `src/api/routers/amazon_threads.py` | 模块路由 |
| `src/application/dto/amazon_threads.py` | 请求、响应与参数校验 |
| `src/application/use_cases/amazon_threads.py` | 用例编排 |
| `src/application/ports/amazon_threads.py` | 外部能力协议 |
| `src/infra/adapters/amazon_threads.py` | 外部服务适配 |
| `tests/test_amazon_threads.py` | 接口及业务测试 |

`add --db orders` 新建 8 个文件，包括路由、DTO、用例、测试、领域实体 `src/domain/entities/order.py`、ORM 模型 `src/infra/db/models/order.py`、仓储协议 `src/application/ports/repositories/orders.py` 和 SQL 仓储 `src/infra/repositories/orders.py`。

使用 `minimal` 模板时（含 `--db`），DTO、领域实体和 ORM 模型文件只保留职责说明。路由、用例、端口、仓储、适配器和测试文件附带注释版参考用例。采用示例时，按注释装配依赖并补齐业务逻辑。

使用 `--template http` 时，同样的六个文件包含可运行的状态接口、响应 DTO、端口、用例、适配器和测试。CLI 自动在 `src/api/dependencies.py` 装配适配器。两种模板都会在 `src/api/router.py` 注册模块路由。

`--db` 按模块名建立仓储协议文件，`OrderRepository` 起初只有职责说明，按用例需要补充方法签名。新项目在 `src/application/ports/repositories/_unit_of_work.py` 注册 `UnitOfWork.orders`，包入口负责导出 `UnitOfWork`。数据库层在 `src/infra/db/unit_of_work.py` 用当前会话创建 `SqlOrderRepository`。用例通过 `uow.orders` 调用仓储方法。

已有项目继续使用原有的 `UnitOfWork` 注册位置。仍使用 `ports/repositories.py` 的项目首次新增 `--db` 模块时，该文件会移入 `ports/repositories/__init__.py`。已有协议及其导入路径保留，可先用 `--dry-run` 查看这次移动。

### 4.3 生成之后必须做（AI 的工作）

使用 `fastapi-scaffold add topic_pulses --template http --route-prefix /topics/pulses` 生成 `GET /api/v1/topics/pulses/status`。在 `config.toml` 的 `[http.upstreams]` 表中设置 `topic_pulses` 为业务 URL，或在 `.env` 设置 `HTTP__UPSTREAMS__TOPIC_PULSES`。缺少该模块的地址时接口返回 503 `FEATURE_DISABLED`。运行 `uv run pytest tests/test_topic_pulses.py` 可验证请求地址、上游错误和缺配置时的行为。

`add` 和 `remove` 均支持 `--diff`，该选项只预览格式化前的代码、注册和清单差异。新增模块在 `.scaffold/modules.toml` 记录模板类型、版本、模块文件和路由前缀。删除时结合清单与注册锚点检查。没有清单记录的旧模块沿用原有识别方式。

1. 按第 1 节“模型归属与选择”确定所需类型，再实现用例、端口、适配器和测试，装配依赖。按接口场景实现登录、权限和其他业务规则。
2. 为新增接口补齐 OpenAPI 文档（见下方约定）。
3. 数据库模块按业务实现 ORM 模型和仓储方法，同时补齐仓储协议的方法签名。只读查询直接调用仓储，写操作由用例决定何时 `await uow.commit()`。定义并注册 ORM 模型后，再按第 9 节生成并检查迁移。

以下手工装配示例适用于 `--template minimal` 生成的无数据库模块。为 `add orders` 接入 HTTP 服务时，在 `src/api/dependencies.py` 注入应用生命周期管理的共享客户端。

```python
from src.application.ports.orders import OrderStatusReader
from src.infra.adapters.orders import HttpOrderStatusReader


async def get_order_status_reader(client: HttpClientDep) -> OrderStatusReader:
    return HttpOrderStatusReader(client, "https://example.com/")  # 换成业务配置的地址


OrderStatusDep = Annotated[OrderStatusReader, Depends(get_order_status_reader)]
```

实现示例中的端口和适配器后，在路由参数中注入 `reader: OrderStatusDep`，再把它传给用例。

**项目的 OpenAPI 约定**

- 在路由装饰器上分别写 `summary` 和 `description`。简述接口用途，并在描述中说明数据范围、相关业务规则和错误码。
- 在 `APIRouter(tags=[...])` 上声明分组。含义不自明的 DTO 字段和路径、查询参数要补充 `description`。
- 运行 `uv run pytest tests/test_openapi_docs.py`。测试检查每个纳入 OpenAPI 的接口有摘要、不同于摘要的描述和分组。

### 4.4 约定与限制

- 保留总路由里的 `# [scaffold:routers]` 锚点。数据库模块还需要仓储协议和工作单元文件中的注册锚点。`add` 会在写文件前检查所需锚点。
- 同名模块已存在、当前目录不是脚手架项目、锚点缺失时命令直接失败，**不会覆盖**任何已有文件；遇到时先问用户，不要手动绕过
- 不要为了“方便”跳过分层：路由里不直接用 Session，业务层不 import infra（见第 1 节）

### 4.5 删除业务模块：remove

保留模块路由中的 `# [scaffold:module:...]` 标记。`remove` 按它识别模块文件和自动注册项。手动添加的依赖、模型注册和引用由开发者检查和清理。

AI 按下面的顺序做（删除不可逆，**必须先让用户确认**）：

1. 先预览：`fastapi-scaffold remove orders --dry-run`，把输出里“将删除文件 / 将撤销注册 / 没找到”的列表给用户看。
   预览列出仍导入待删模块的 Python 文件和行号，并单独列出文本中匹配模块名或路径的可能引用。逐项核对动态导入、配置和运行时注册。标着“未提交到 git，删除后无法找回”的文件要特别提醒。
2. 用户同意后执行：`fastapi-scaffold remove orders --yes`（AI 的终端是非交互环境，不加 `--yes` 会直接报错，不会删除任何东西）。
3. 按第 9 节处理业务自行添加的迁移，再运行 `uv run ruff check . && uv run pytest`。

**旧模块**：`remove` 也会尝试撤销旧 CLI 生成的注册项，以预览为准。`--purge-migration` 仅用于旧版 CLI 自动生成、仍是当前 Alembic head、且确认从未执行的建表迁移。已执行的迁移保留，删表时另建迁移。

### 4.6 常见报错

| 报错 | 处理 |
|------|------|
| 无法推断单数形式 | 加 `--singular xxx` |
| 不是 fastapi-scaffold 生成的项目 | `cd` 到项目根目录再执行 |
| 找不到注册锚点 | 按报错路径恢复对应的 `# [scaffold:...]` 注释 |
| 模块已存在，文件冲突 | 换模块名；不要覆盖 |
| 未能运行 ruff | 先 `uv sync`，再 `uv run ruff check --fix . && uv run ruff format .` |
| 非交互环境请加 --yes（`remove`） | 先 `--dry-run` 给用户确认，再加 `--yes` |
| 不是当前 alembic head（`remove --purge-migration`） | 之后有迁移依赖它，去掉 `--purge-migration`，另写删表迁移 |

---

## 5. 关键约定

**数据库与 Redis**：默认都不使用（`config.toml` 中 `enabled = false`），关闭时应用完全不连接它们、也不需要填写地址。项目**只负责连接和使用**：不创建、不启动数据库，应用启动时也不建表；库和表由使用者准备与管理。
- 开启数据库：在 `config.toml` 的 `[database]` 中设置 `enabled = true`，在 `.env` 中填写 `DATABASE__URL`。PostgreSQL 用 `postgresql+asyncpg://user:password@host:5432/dbname`，MySQL 用 `mysql+aiomysql://user:password@host:3306/dbname?charset=utf8mb4`；写成不带异步驱动的地址（如 `mysql://`）时启动即报错并给出正确写法
- 开启 Redis：在 `config.toml` 的 `[redis]` 中设置 `enabled = true`，在 `.env` 中填写 `REDIS__URL`。未开启时应用不创建 Redis 客户端；需要用到时注入 `RedisDep`，未开启会返回 503
- 已启用的数据库或 Redis 缺少连接地址时，启动校验失败，并提示需要填写的配置项。
- 分工：`config.toml` 只放开关与不敏感的参数（可提交 git）；连接地址含账号密码，只放 `.env`（不提交 git）
- 数据库未开启时，依赖数据库的接口（业务模块）返回 503 `FEATURE_DISABLED`，并在消息中说明如何开启
- 迁移由维护者手动执行，见第 9 节。
- AI 不要替用户启动、创建或部署数据库 / Redis，也不要往 compose 里加数据库服务；只修改连接配置

**事务**：使用数据库的请求按需注入 `UnitOfWork`。仓储可 `flush`，由用例显式 `await uow.commit()`；未提交的修改随会话关闭回滚。`commit()` 会将捕获的完整性约束错误转换为 `ConflictError`，提前 `flush` 时出现的约束错误由仓储按业务处理。

**不内置的能力**：登录鉴权、缓存、限流、后台任务队列都不在骨架里，需要时按业务自行实现。轻量的后台任务优先用 FastAPI 自带的 `BackgroundTasks`（随 API 进程执行，进程退出即丢失）；要用 Redis 时注入 `RedisDep`。

**阻塞操作**：async 函数内禁止阻塞 I/O 与 CPU 密集计算（如密码哈希、压缩），使用 `anyio.to_thread.run_sync` 或改用 `def` 路由。

**出站 HTTP 默认复用连接池。** 通过 `HttpClientDep` 注入共享客户端，在单次请求中传入上游 URL、鉴权头和超时。需要独立连接池、专用代理或隔离 Cookie 会话时，说明隔离原因，并由 `lifespan` 管理专用客户端。

**可选上游的配置与调用错误。** 某项可选功能缺少上游地址或密钥时，应用仍可启动。调用该功能时抛出 `FeatureDisabledError`，由对应接口返回 503 `FEATURE_DISABLED`。上游请求超时或连接失败时，适配器抛出 `IntegrationError`，接口返回 502 `INTEGRATION_ERROR`。

**大模型（LLM）**：`config.toml` 的 `[llm] enabled` 默认为 `false`。关闭时跳过 LLM 初始化，使用 `LanguageModelDep` 的接口返回 503 `FEATURE_DISABLED`。开启后在应用启动时创建共享适配器，按名称调用模型。

- 配置：`config.toml` 中每个模型一段 `[llm.models.<名称>]`，写 `model`（服务商的模型 ID）和 `base_url`（OpenAI 兼容接口地址），
  可选 `timeout_seconds`；`[llm] default` 指定不传名称时用哪个（留空则调用时必须指定）
- 密钥：放 `.env`，变量名 `LLM__MODELS__<名称大写>__API_KEY`，如 `LLM__MODELS__QWEN__API_KEY=sk-xxx`
- 名称只用小写字母、数字、下划线（环境变量名里不能有 `-` 和 `.`）

```toml
[llm]
enabled = true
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

- 错误：开启时至少要配置一个模型，否则启动校验失败。名称不存在 → `InvalidInputError`（提示里列出已配置的模型）；调用时缺少密钥 → `FeatureDisabledError`（提示要设置的变量名）；
  调用失败 → `IntegrationError`

**配置**：优先级 `环境变量 > .env > config.toml > 代码默认值`；嵌套用双下划线（`SERVER__PORT`）。密钥只放 `.env`，类型用 `SecretStr`。`APP__ENV=prod` 时关闭 `/docs` 和 `/openapi.json`。

新项目的 `.env` 默认写入 `CORS_ORIGINS='["*"]'`。所有环境均允许任意来源，使用通配符时关闭跨域凭证。需要跨域携带 Cookie 时，将其改成明确的前端来源，例如 `CORS_ORIGINS='["https://app.example.com"]'`。

**日志**：只用 `from loguru import logger`，参数用 `{}` 占位而非 f-string；request_id 自动附加；禁止打印密钥、令牌、密码。

**时间**：`datetime.now(UTC)`，禁止 `datetime.utcnow()`。

---

## 6. FastAPI 规范

编写或修改 FastAPI 接口前，先阅读项目内的 [FastAPI 规范](skills/fastapi.md)。分层与 OpenAPI 文档按第 1 节和 4.3 执行。

---

## 7. Python 规范

编写或审查 Python 代码前，先阅读项目内的 [Python Patterns 规范](skills/python-patterns.md)。

**按功能职责组织模块。** 新增或扩展功能时，把独立变化的逻辑放在各自的模块中。例如，路由处理请求，用例编排业务，适配器调用上游。文件逐渐接近几百行时，先检查职责边界，把可独立维护的功能拆出，再继续扩展。

同一领域概念下的实体、值对象及其方法可以放在同一文件。例如，订单、订单行和金额值对象可以一起维护。拆分时以功能职责为依据，保留内聚的类和方法。

**代码注释。** 当业务规则有例外，或分支的理由难以从代码看出时，在对应代码旁说明原因。调用方需要遵守的约定写在函数或端口的 docstring 中。例如，仓储方法可以 `flush`，事务由用例决定何时 `commit`。行为变更时同步更新对应说明。

---

## 8. 测试

- `uv run pytest`：使用 `tests/conftest.py` 的 `client` 夹具，SQLite 临时库，无需 Docker
- 每个业务模块一个 `tests/test_<模块>.py`；断言状态码和 `code` 字段
- 在项目根目录运行 `uv run ruff check .` 和 `uv run pytest` 可检查代码和测试，迁移校验见第 9 节。

---

## 9. 数据库迁移

只在启用了数据库、且**表结构由本项目管理**时才需要；连接已有的库、表结构由别处维护时，不要执行迁移。

- 本地建表 / 升级：`uv run alembic upgrade head`（使用 `.env` 中的 `DATABASE__URL`；也可用 `-x url=...` 临时指定）
- 服务器上由维护者选择迁移时间，运行 `./deploy.sh migrate` 使用当前镜像中的迁移。若新代码启动前需要新表结构，应先从含该迁移的版本手动执行 Alembic，再切换应用。
- **迁移前请自行备份数据库**，部署脚本不会备份
- 迁移文件只用 `alembic revision --autogenerate` 生成，再人工检查
- `uv run alembic check` 用于确认模型与迁移一致
- **迁移必须向后兼容（先加后删）**：应用可能回滚到旧镜像，旧代码必须能在新表结构上运行。删字段分两次发布：先停止使用，再删除
- 约束命名由 `infra/db/base.py` 的 `NAMING_CONVENTION` 统一生成，不要手写约束名

---

## 10. 部署

服务器（Linux + Docker Compose v2）。**只部署应用本身**，数据库 / Redis 由你自行提供：在 `config.toml` 中开启，在 `.env` 中配置地址；它们在宿主机上时，容器内地址写 `host.docker.internal`。

```bash
./deploy.sh                    # 在 SSH 终端用 ↑/↓ 选择操作，回车执行，q 退出
./deploy.sh deploy             # 构建 → 切换 → 检查
./deploy.sh deploy --no-cache  # 拉取最新基础镜像全量构建
./deploy.sh mirror             # 配置本机 Docker Hub 镜像加速，回车使用 DaoCloud
./deploy.sh rollback           # 回滚到上一个版本（镜像标签 :previous）
./deploy.sh migrate           # 手动执行迁移（启用了数据库时）
./deploy.sh status | logs [服务] [行数] | restart [服务] | shell [服务] | prune
```

- 镜像两阶段构建：`astral/uv` 安装依赖 → `python:3.11-slim-trixie` 运行，非 root、只读根文件系统
- Compose 切换失败时，脚本有上一版镜像才尝试回滚。切换后的 `/health/ready` 检查失败会记录警告。
- 部署或回滚中断后，下一次 `deploy` 先恢复部署前的版本，再构建部署。`rollback` 遇到未完成的切换时只执行恢复。
- 自动清理仅处理保留给脚本的 `:candidate` 标签和带项目构建标签的悬空镜像。旧版数字标签按名称手动清理。
- 本地与容器共用 `python -m src.main` 启动入口。Compose 可通过环境变量覆盖配置，例如 `SERVER__WORKERS`。
- 防内存膨胀：`limit_max_requests` 定期重启 worker、`MALLOC_ARENA_MAX=2`、compose `mem_limit`
- Docker 部署时在 `.env` 中用 `SERVER__PORT` 设置容器监听端口，用 `API_PORT` 设置宿主机端口，两者默认 `18089`。
- Compose 默认将端口发布到宿主机的 `127.0.0.1`。需要外部直连时在 `.env` 设置 `API_BIND_HOST`。在反向代理后用 `SERVER__FORWARDED_ALLOW_IPS` 填写 Uvicorn 在容器内看到的可信代理来源，逗号分隔。

---

## 11. 常用命令

```bash
uv sync                                  # 安装依赖（含 dev 组）
uv run pre-commit install                # 安装提交钩子
uv run alembic upgrade head              # 建表（仅启用数据库、且表结构由本项目管理时）
fastapi-scaffold add amazon_trends              # 新增无数据库模块
fastapi-scaffold add --db orders --label 订单    # 新增数据库模块骨架
fastapi-scaffold remove orders --dry-run         # 预览删除模块（见 4.5）
uv run python -m src.main                # 启动（配置见 config.toml [server]）
uv run fastapi dev                       # 或使用 FastAPI CLI 热重载
uv run ruff check . && uv run ruff format --check . && uv run pytest   # 提交前检查
```
