"""AI 제공자 설정 테스트."""

from providers import (
    DEFAULT_PROVIDER_ID,
    PROVIDERS,
    filter_chat_models,
    get_provider,
    resolve_model,
)


def test_default_provider_is_free():
    default = PROVIDERS[DEFAULT_PROVIDER_ID]

    assert default.free is True
    assert default.id == "gemini"


def test_free_providers_have_openai_compatible_endpoints():
    for provider_id in ("gemini", "groq"):
        provider = PROVIDERS[provider_id]

        assert provider.free is True
        assert provider.base_url
        assert provider.signup_url.startswith("https://")
        assert provider.default_model


def test_all_providers_have_required_settings():
    for provider in PROVIDERS.values():
        assert provider.label
        assert provider.key_env
        assert provider.model_env
        assert provider.signup_url.startswith("https://")
        assert provider.default_model in provider.recommended_models


def test_unknown_provider_falls_back_to_default():
    assert get_provider("does-not-exist").id == DEFAULT_PROVIDER_ID
    assert get_provider(None).id == DEFAULT_PROVIDER_ID


def test_retired_models_are_resolved_to_current_models():
    gemini = PROVIDERS["gemini"]

    assert resolve_model(gemini, "gemini-2.5-flash") == gemini.default_model
    assert resolve_model(gemini, "gemini-2.0-flash") == "gemini-3.6-flash"
    assert resolve_model(PROVIDERS["groq"], "llama-3.3-70b-versatile") == (
        "openai/gpt-oss-120b"
    )


def test_current_and_empty_models_are_kept():
    gemini = PROVIDERS["gemini"]

    assert resolve_model(gemini, "gemini-3.8-flash") == "gemini-3.8-flash"
    assert resolve_model(gemini, "") == gemini.default_model
    assert resolve_model(gemini, None) == gemini.default_model


def test_default_gemini_model_is_not_retired():
    assert PROVIDERS["gemini"].default_model not in {
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
    }


def test_filter_chat_models_keeps_only_chat_models():
    models = [
        "gpt-4o-mini",
        "text-embedding-3-small",
        "whisper-1",
        "gemini-2.5-flash",
        "gpt-4o-mini",
    ]

    assert filter_chat_models(models) == ["gemini-2.5-flash", "gpt-4o-mini"]


def test_filter_chat_models_removes_media_models():
    models = [
        "dall-e-3",
        "gemini-2.5-flash-image",
        "openai/gpt-oss-120b",
        "tts-1",
    ]

    assert filter_chat_models(models) == ["openai/gpt-oss-120b"]
