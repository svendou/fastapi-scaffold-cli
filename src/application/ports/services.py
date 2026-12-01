"""外部能力端口：大模型等。"""

from collections.abc import Mapping
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LanguageModel(Protocol):
    """大模型端口（结构化输出）。model_name 是 config.toml 中 [llm.models.<名称>] 的名称，不传则用 [llm] default。"""

    async def chat(
        self, messages: list[dict[str, str]], *, model_name: str | None = None
    ) -> str: ...

    async def generate(
        self,
        *,
        pydantic_model: type[T],
        human_prompt: str,
        input_data: Mapping[str, Any] | None = None,
        system_prompt: str | None = None,
        model_name: str | None = None,
    ) -> T: ...

    def model_names(self) -> list[str]:
        """已配置的模型名称。"""
        ...
