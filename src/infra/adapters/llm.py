"""OpenAI 兼容协议的大模型适配器：实现 application.ports.LanguageModel。

支持配置多个具名模型（通义、GPT、DeepSeek……），调用时用 model_name 选择：

    await llm.chat(messages, model_name="qwen")   # 使用 [llm.models.qwen]
    await llm.chat(messages)                       # 使用 [llm] default 指定的模型

所有模型共用注入的 httpx.AsyncClient 连接池。
"""

import httpx

from src.application.errors import (
    FeatureDisabledError,
    IntegrationError,
    InvalidInputError,
)
from src.config.settings import LLMModelSettings, LLMSettings


def api_key_env_name(model_name: str) -> str:
    return f"LLM__MODELS__{model_name.upper()}__API_KEY"


class OpenAICompatibleLLM:
    def __init__(self, client: httpx.AsyncClient, settings: LLMSettings) -> None:
        self._client = client
        self._settings = settings

    def model_names(self) -> list[str]:
        return list(self._settings.models)

    def _resolve(self, model_name: str | None) -> tuple[str, LLMModelSettings]:
        if not self._settings.models:
            raise FeatureDisabledError(
                "未配置任何大模型：在 config.toml 中添加 [llm.models.<名称>]（model、base_url），"
                "并在 .env 中填写 LLM__MODELS__<名称>__API_KEY"
            )
        name = model_name or self._settings.default
        if name is None:
            raise InvalidInputError(
                f"没有指定 model_name，且 [llm] default 未设置；可用模型：{'、'.join(self.model_names())}"
            )
        config = self._settings.models.get(name)
        if config is None:
            raise InvalidInputError(
                f"未配置的模型 {name!r}，可用模型：{'、'.join(self.model_names())}"
            )
        if config.api_key is None or not config.api_key.get_secret_value().strip():
            raise FeatureDisabledError(
                f"模型 {name} 缺少密钥：在 .env 中设置 {api_key_env_name(name)}"
            )
        return name, config

    async def chat(
        self, messages: list[dict[str, str]], *, model_name: str | None = None
    ) -> str:
        name, config = self._resolve(model_name)
        assert config.api_key is not None  # noqa: S101 - _resolve 已校验
        try:
            response = await self._client.post(
                f"{config.base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {config.api_key.get_secret_value()}"
                },
                json={"model": config.model, "messages": messages},
                timeout=config.timeout_seconds or self._settings.timeout_seconds,
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise IntegrationError(f"大模型 {name} 调用失败") from exc
