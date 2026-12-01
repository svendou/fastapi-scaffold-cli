"""外部能力端口：大模型等。"""

from typing import Protocol


class LanguageModel(Protocol):
    """大模型端口。model_name 是 config.toml 中 [llm.models.<名称>] 的名称，不传则用 [llm] default。"""

    async def chat(
        self, messages: list[dict[str, str]], *, model_name: str | None = None
    ) -> str: ...

    def model_names(self) -> list[str]:
        """已配置的模型名称。"""
        ...
