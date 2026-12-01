"""应用层：编排业务流程。

职责：
    - use_cases/  业务用例（XxxService），负责事务提交、缓存失效、任务投递
    - dto/        接口入参 / 出参模型（Pydantic）
    - ports/      对基础设施的抽象（Protocol），由 infra 实现
    - errors.py   业务异常，不含 HTTP 状态码
禁止：
    - import fastapi / sqlalchemy / redis 等框架与驱动
"""
