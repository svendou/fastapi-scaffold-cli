"""领域实体：一个实体一个文件，使用 @dataclass(slots=True, kw_only=True)。

实体上可以放与自身状态相关的业务规则（如 Item.is_owned_by），不做 I/O。
"""
