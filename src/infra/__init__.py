"""基础设施层：实现 application.ports 中声明的端口。

db/            SQLAlchemy 引擎、ORM 模型、工作单元
repositories/  仓储实现，负责 ORM 模型与领域实体的相互转换
adapters/      第三方服务适配器（LLM 等）
"""
