"""OpenAI 兼容协议的 LLM 适配器：实现 application.ports.LanguageModel。"""

import httpx

from src.application.errors import IntegrationError
from src.config.settings import LLMSettings


class OpenAICompatibleLLM:
    def __init__(self, client: httpx.AsyncClient, settings: LLMSettings) -> None:
        if settings.api_key is None:
            raise IntegrationError("未配置 LLM__API_KEY")
        self._client = client
        self._settings = settings
        self._api_key = settings.api_key.get_secret_value()

    async def chat(
        self, messages: list[dict[str, str]], *, model: str | None = None
    ) -> str:
        try:
            response = await self._client.post(
                f"{self._settings.base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": model or self._settings.default_model,
                    "messages": messages,
                },
                timeout=self._settings.timeout_seconds,
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
        except (httpx.HTTPError, KeyError, IndexError) as exc:
            raise IntegrationError("LLM 调用失败") from exc
