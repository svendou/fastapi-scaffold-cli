"""大模型（LangChain）：默认关闭；开启后配置多个具名模型，调用时用 model_name 选择，返回结构化结果。"""

import json
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, SecretStr, ValidationError
from pydantic_settings import SettingsConfigDict

from src.api.app import create_app
from src.api.dependencies import LanguageModelDep
from src.application.errors import (
    FeatureDisabledError,
    IntegrationError,
    InvalidInputError,
)
from src.config.settings import (
    AppSettings,
    LLMModelSettings,
    LLMSettings,
    Settings,
)
from src.infra.adapters.llm import LLMClient


class Summary(BaseModel):
    title: str


def _llm(
    settings: LLMSettings, calls: list[dict], *, reply: str | None = '{"title": "ok"}'
) -> LLMClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(
            {
                "url": str(request.url),
                "auth": request.headers["Authorization"],
                "body": json.loads(request.content),
            }
        )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 0,
                "model": "test",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": reply},
                    }
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    return LLMClient(
        settings,
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _settings(**kwargs) -> LLMSettings:
    return LLMSettings(
        enabled=True,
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


async def _generate(llm: LLMClient, **kwargs) -> Summary:
    return await llm.generate(
        pydantic_model=Summary,
        human_prompt="总结：{text}",
        input_data={"text": "hi"},
        **kwargs,
    )


async def test_choose_model_by_name() -> None:
    calls: list[dict] = []
    llm = _llm(_settings(default="qwen"), calls)

    literal_prompt = '请保留 {"title": "示例"}'
    assert (await _generate(llm, system_prompt=literal_prompt)).title == "ok"
    assert (await _generate(llm, model_name="gpt")).title == "ok"

    assert calls[0]["url"] == "https://dashscope.example.com/v1/chat/completions"
    assert calls[0]["auth"] == "Bearer sk-qwen"
    assert calls[0]["body"]["model"] == "qwen-max"
    assert calls[0]["body"]["messages"][1] == {
        "role": "system",
        "content": literal_prompt,
    }
    assert calls[1]["url"] == "https://openai.example.com/v1/chat/completions"
    assert calls[1]["auth"] == "Bearer sk-gpt"
    assert calls[1]["body"]["model"] == "gpt-4o-mini"
    assert llm.model_names() == ["qwen", "gpt"]
    # 模板变量已被替换
    assert "总结：hi" in json.dumps(calls[0]["body"], ensure_ascii=False)


async def test_chat_returns_plain_text() -> None:
    calls: list[dict] = []
    llm = _llm(_settings(default="qwen"), calls, reply="ok")
    messages = [{"role": "user", "content": "hi"}]
    assert await llm.chat(messages) == "ok"
    assert calls[0]["body"] == {"model": "qwen-max", "messages": messages}


async def test_chat_rejects_non_text_content() -> None:
    calls: list[dict] = []
    llm = _llm(_settings(default="qwen"), calls, reply=None)
    with pytest.raises(IntegrationError, match="content"):
        await llm.chat([{"role": "user", "content": "hi"}])
    assert len(calls) == 1


@pytest.mark.parametrize("status", [400, 429])
async def test_chat_retries_only_temporary_http_errors(status: int) -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(status)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        with httpx.Client() as sync_http:
            llm = LLMClient(_settings(default="qwen"), http, sync_http)
            messages = [{"role": "user", "content": "hi"}]
            if status == 400:
                with pytest.raises(IntegrationError):
                    await llm.chat(messages)
                assert calls == 1
            else:
                assert await llm.chat(messages) == "ok"
                assert calls == 2


@pytest.mark.parametrize("prompt", ["总结：{text}", "不完整的花括号：{"])
async def test_invalid_human_prompt_becomes_input_error(prompt: str) -> None:
    calls: list[dict] = []
    llm = _llm(_settings(default="qwen"), calls)
    with pytest.raises(InvalidInputError, match="human_prompt"):
        await llm.generate(pydantic_model=Summary, human_prompt=prompt)
    assert calls == []


async def test_model_can_use_json_mode() -> None:
    calls: list[dict] = []
    settings = _settings(default="qwen")
    settings.models["qwen"].structured_output_method = "json_mode"
    llm = _llm(settings, calls)

    assert (await _generate(llm)).title == "ok"
    assert calls[0]["body"]["response_format"] == {"type": "json_object"}


async def test_unknown_or_missing_name_lists_available_models() -> None:
    llm = _llm(_settings(), [])
    with pytest.raises(InvalidInputError, match="qwen、gpt"):
        await _generate(llm, model_name="claude")
    with pytest.raises(InvalidInputError, match="default"):
        await _generate(llm)  # 没有 default 也没有 model_name


async def test_missing_key_points_to_env_var() -> None:
    settings = LLMSettings(
        enabled=True,
        models={
            "deepseek": LLMModelSettings(model="deepseek-chat", base_url="https://x")
        },
    )
    with pytest.raises(FeatureDisabledError, match="LLM__MODELS__DEEPSEEK__API_KEY"):
        await _generate(_llm(settings, []), model_name="deepseek")


async def test_invalid_model_output_becomes_integration_error() -> None:
    llm = _llm(_settings(default="qwen", retry_attempts=1), [], reply="not json")
    with pytest.raises(IntegrationError, match="qwen"):
        await _generate(llm)


def test_llm_is_off_by_default_and_enabled_needs_models() -> None:
    assert LLMSettings().enabled is False
    with pytest.raises(ValidationError, match=r"\[llm\.models"):
        LLMSettings(enabled=True)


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
        '[llm]\nenabled = true\ndefault = "qwen"\n\n'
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
    assert llm.enabled is True
    assert llm.default == "qwen"
    assert llm.models["qwen"].model == "qwen-max"
    assert llm.models["qwen"].api_key.get_secret_value() == "sk-from-env"
    assert llm.models["gpt"].api_key is None


@pytest.mark.parametrize("enabled", [False, True])
async def test_llm_switch_controls_initialization_and_injection(enabled: bool) -> None:
    config = _settings(default="qwen").model_copy(update={"enabled": enabled})
    app = create_app(Settings(_env_file=None, app=AppSettings(env="test"), llm=config))

    @app.get("/_probe", include_in_schema=False)
    async def probe(llm: LanguageModelDep) -> list[str]:
        return llm.model_names()

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
    ):
        r = await c.get("/_probe")
        if enabled:
            assert isinstance(app.state.language_model, LLMClient)
            assert r.status_code == 200
            assert r.json() == ["qwen", "gpt"]
        else:
            assert app.state.language_model is None
            assert r.status_code == 503
            assert r.json()["code"] == "FEATURE_DISABLED"
            assert "[llm]" in r.json()["message"]
