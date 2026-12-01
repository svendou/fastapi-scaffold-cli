"""大模型：配置多个具名模型，调用时用 model_name 选择。"""

import json
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr, ValidationError
from pydantic_settings import SettingsConfigDict

from src.application.errors import FeatureDisabledError, InvalidInputError
from src.config.settings import LLMModelSettings, LLMSettings, Settings
from src.infra.adapters.llm import OpenAICompatibleLLM


def _llm(settings: LLMSettings, calls: list[dict]) -> OpenAICompatibleLLM:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "url": str(request.url),
                "auth": request.headers["Authorization"],
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    return OpenAICompatibleLLM(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)), settings
    )


def _settings(**kwargs) -> LLMSettings:
    return LLMSettings(
        models={
            "qwen": LLMModelSettings(
                model="qwen-max",
                base_url="https://dashscope.example.com/v1/",
                api_key=SecretStr("sk-qwen"),
            ),
            "gpt": LLMModelSettings(
                model="gpt-4o-mini",
                base_url="https://openai.example.com/v1",
                api_key=SecretStr("sk-gpt"),
            ),
        },
        **kwargs,
    )


async def test_choose_model_by_name() -> None:
    calls: list[dict] = []
    llm = _llm(_settings(default="qwen"), calls)
    messages = [{"role": "user", "content": "hi"}]

    assert await llm.chat(messages) == "ok"  # 不传 model_name → default
    assert await llm.chat(messages, model_name="gpt") == "ok"

    assert calls[0]["url"] == "https://dashscope.example.com/v1/chat/completions"
    assert calls[0]["auth"] == "Bearer sk-qwen"
    assert calls[0]["body"]["model"] == "qwen-max"
    assert calls[1]["url"] == "https://openai.example.com/v1/chat/completions"
    assert calls[1]["auth"] == "Bearer sk-gpt"
    assert calls[1]["body"]["model"] == "gpt-4o-mini"
    assert llm.model_names() == ["qwen", "gpt"]


async def test_unknown_or_missing_name_lists_available_models() -> None:
    llm = _llm(_settings(), [])
    with pytest.raises(InvalidInputError, match="qwen、gpt"):
        await llm.chat([], model_name="claude")
    with pytest.raises(InvalidInputError, match="default"):
        await llm.chat([])  # 没有 default 也没有 model_name


async def test_missing_key_points_to_env_var() -> None:
    settings = LLMSettings(
        models={
            "deepseek": LLMModelSettings(model="deepseek-chat", base_url="https://x")
        }
    )
    with pytest.raises(FeatureDisabledError, match="LLM__MODELS__DEEPSEEK__API_KEY"):
        await _llm(settings, []).chat([], model_name="deepseek")


async def test_no_models_configured() -> None:
    with pytest.raises(FeatureDisabledError, match=r"\[llm\.models"):
        await _llm(LLMSettings(), []).chat([])


def test_default_must_exist() -> None:
    with pytest.raises(ValidationError, match="可用：qwen、gpt"):
        _settings(default="claude")
    assert LLMSettings(default="").default is None  # config.toml 中留空 = 未设置


def test_toml_models_merge_with_env_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """config.toml 写 model / base_url，.env（环境变量）写 api_key，两者合并成同一个模型。"""
    toml = tmp_path / "config.toml"
    toml.write_text(
        '[llm]\ndefault = "qwen"\n\n'
        '[llm.models.qwen]\nmodel = "qwen-max"\nbase_url = "https://q/v1"\n\n'
        '[llm.models.gpt]\nmodel = "gpt-4o-mini"\nbase_url = "https://o/v1"\n',
        encoding="utf-8",
    )

    class TomlSettings(Settings):
        model_config = SettingsConfigDict(
            **{**Settings.model_config, "toml_file": toml}
        )

    monkeypatch.setenv("LLM__MODELS__QWEN__API_KEY", "sk-from-env")
    llm = TomlSettings(_env_file=None).llm
    assert llm.default == "qwen"
    assert llm.models["qwen"].model == "qwen-max"
    assert llm.models["qwen"].api_key.get_secret_value() == "sk-from-env"
    assert llm.models["gpt"].api_key is None
