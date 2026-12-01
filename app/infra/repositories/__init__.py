"""仓储实现：一个聚合一个仓储（users.py / items.py），继承 SqlRepository。

只做持久化 I/O，不提交事务（提交由 UnitOfWork 负责），不包含业务规则。
"""
