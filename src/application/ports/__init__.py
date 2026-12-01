"""端口（Protocol）：业务层对基础设施的全部依赖都声明在这里。"""

from src.application.ports.repositories import UnitOfWork
from src.application.ports.services import LanguageModel

__all__ = [
    "LanguageModel",
    "UnitOfWork",
]
