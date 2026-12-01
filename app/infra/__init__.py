"""基础设施层：实现 application.ports 中声明的端口。

db/            SQLAlchemy 引擎、ORM 模型、工作单元
repositories/  仓储实现，负责 ORM 模型与领域实体的相互转换
cache/         Redis / 内存缓存与限流器
security/      密码哈希、JWT
tasks/         后台任务函数、ARQ worker、任务队列
adapters/      第三方服务适配器（LLM 等）
"""
