"""大模型适配器（LangChain）：按名称选择模型，返回结构化输出。

只有 config.toml 的 [llm] enabled = true 时才会创建（见 api/lifespan.py），
每个模型在第一次使用时才初始化并缓存，所有模型共用注入的 httpx 连接池（异步 + 同步各一个）：

    result = await llm.generate(
        pydantic_model=Summary,             # 期望的结构化结果
        human_prompt="总结：{text}",         # {} 是 LangChain 模板变量，值来自 input_data
        input_data={"text": "..."},
        model_name="qwen",                  # 不传则使用 [llm] default
    )
"""

import asyncio
import json
from collections.abc import Mapping
from typing import Any, TypeVar

import httpx
from langchain_core.exceptions import LangChainException
from langchain_core.messages.system import SystemMessage
from langchain_core.prompts.chat import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from openai import OpenAIError
from pydantic import BaseModel, ValidationError

from src.application.errors import (
    FeatureDisabledError,
    IntegrationError,
    InvalidInputError,
)
from src.config.settings import LLMModelSettings, LLMSettings

T = TypeVar("T", bound=BaseModel)

SYSTEM_PROMPT = """You are a structured output generator.
Return only JSON that conforms to the following schema.
Do not include Markdown, explanations, analysis, or code fences.

JSON Schema:
{schema_json}
"""


def api_key_env_name(model_name: str) -> str:
    return f"LLM__MODELS__{model_name.upper()}__API_KEY"


class LLMClient:
    def __init__(
        self, settings: LLMSettings, http: httpx.AsyncClient, sync_http: httpx.Client
    ) -> None:
        self._settings = settings
        self._http = http
        self._sync_http = sync_http
        self._models: dict[str, ChatOpenAI] = {}

    def model_names(self) -> list[str]:
        return list(self._settings.models)

    def _resolve(self, model_name: str | None) -> tuple[str, LLMModelSettings]:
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
        attempts = self._settings.retry_attempts
        for attempt in range(1, attempts + 1):
            try:
                response = await self._http.post(
                    f"{config.base_url.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {config.api_key.get_secret_value()}"
                    },
                    json={"model": config.model, "messages": messages},
                    timeout=config.timeout_seconds or self._settings.timeout_seconds,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if attempt == attempts or (status not in (408, 429) and status < 500):
                    raise IntegrationError(f"大模型 {name} 调用失败") from exc
            except httpx.TransportError as exc:
                if attempt == attempts:
                    raise IntegrationError(f"大模型 {name} 调用失败") from exc
            except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
                raise IntegrationError(f"大模型 {name} 调用失败") from exc
            else:
                break
            await asyncio.sleep(0.25 * 2 ** min(attempt - 1, 4))

        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise IntegrationError(f"大模型 {name} 返回结构无效") from exc
        if not isinstance(content, str):
            raise IntegrationError(f"大模型 {name} 返回的 content 必须是字符串")
        return content

    def _get_model(self, name: str, config: LLMModelSettings) -> ChatOpenAI:
        model = self._models.get(name)
        if model is None:
            model = ChatOpenAI(
                model=config.model,
                api_key=config.api_key,
                base_url=config.base_url,
                timeout=config.timeout_seconds or self._settings.timeout_seconds,
                temperature=0,
                max_retries=0,  # 重试统一由下面的 with_retry 控制
                http_async_client=self._http,
                http_client=self._sync_http,
            )
            self._models[name] = model
        return model

    async def generate(
        self,
        *,
        pydantic_model: type[T],
        human_prompt: str,
        input_data: Mapping[str, Any] | None = None,
        system_prompt: str | None = None,
        model_name: str | None = None,
    ) -> T:
        name, config = self._resolve(model_name)
        schema = pydantic_model.model_json_schema()

        try:
            extra_system = (
                [SystemMessage(content=system_prompt)] if system_prompt else []
            )
            prompt = ChatPromptTemplate.from_messages(
                [("system", SYSTEM_PROMPT), *extra_system, ("human", human_prompt)]
            )
            messages = prompt.format_messages(
                **{
                    **(input_data or {}),
                    "schema_json": json.dumps(schema, ensure_ascii=False),
                }
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise InvalidInputError(
                "请检查 human_prompt 的占位符和 input_data，字面花括号请写成 {{ 或 }}"
            ) from exc

        model = self._get_model(name, config)
        method = config.structured_output_method
        structured = model.with_structured_output(
            schema=pydantic_model,
            method=method,
            strict=None if method == "json_mode" else config.strict,
        )
        chain = structured.with_retry(
            stop_after_attempt=self._settings.retry_attempts,
            retry_if_exception_type=(
                ValidationError,
                OpenAIError,
                httpx.HTTPError,
                TimeoutError,
            ),
        )
        try:
            result = await chain.ainvoke(messages)
        except (
            OpenAIError,
            httpx.HTTPError,
            TimeoutError,
            LangChainException,
            ValidationError,
        ) as exc:
            raise IntegrationError(f"模型 {name} 调用失败") from exc

        try:
            return pydantic_model.model_validate(result)
        except (TypeError, ValueError) as exc:
            raise IntegrationError(f"模型 {name} 返回结构无效") from exc
