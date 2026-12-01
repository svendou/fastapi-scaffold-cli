"""业务用例：一个业务模块一个 XxxService。

约定：
    - 通过构造函数注入端口（UnitOfWork / LanguageModel ...），不自行创建依赖
    - 写操作必须显式 await uow.commit()
    - 失败时抛出 application.errors 中的业务异常
"""
