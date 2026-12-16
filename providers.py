"""AI 제공자 설정.

Gemini와 Groq은 OpenAI 호환 API를 제공하므로 기존 OpenAI Python SDK를
그대로 사용하면서 base_url만 바꿔 연결한다.

모델은 서비스마다 수시로 바뀌므로, 앱에서 실제 사용 가능한 모델 목록을
불러와 선택할 수 있게 한다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    """하나의 AI 제공자 설정."""

    id: str
    label: str
    base_url: str | None
    default_model: str
    recommended_models: tuple[str, ...]
    key_env: str
    model_env: str
    key_label: str
    signup_url: str
    description: str
    free: bool


PROVIDERS: dict[str, Provider] = {
    "gemini": Provider(
        id="gemini",
        label="Google Gemini (무료)",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        # 2026년 기준 gemini-2.5/2.0 계열은 신규 프로젝트에서 404가 발생한다.
        # 무료 한도에서 3.8-flash가 혼잡할 때가 있어 기본은 Lite 모델을 사용한다.
        default_model="gemini-3.5-flash-lite",
        recommended_models=(
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-flash-latest",
        ),
        key_env="GEMINI_API_KEY",
        model_env="GEMINI_MODEL",
        key_label="Gemini API 키",
        signup_url="https://aistudio.google.com/apikey",
        description="Google AI Studio에서 무료로 발급하며 신용카드가 필요 없습니다.",
        free=True,
    ),
    "groq": Provider(
        id="groq",
        label="Groq (무료)",
        base_url="https://api.groq.com/openai/v1",
        # 2026년 8월 llama-3.3-70b-versatile 서비스 종료 → GPT-OSS로 변경
        default_model="openai/gpt-oss-120b",
        recommended_models=(
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.6-27b",
            "qwen/qwen3.8-27b",
        ),
        key_env="GROQ_API_KEY",
        model_env="GROQ_MODEL",
        key_label="Groq API 키",
        signup_url="https://console.groq.com/keys",
        description="Groq Console에서 무료로 발급할 수 있습니다.",
        free=True,
    ),
    "openai": Provider(
        id="openai",
        label="OpenAI (유료)",
        base_url=None,
        default_model="gpt-4o-mini",
        recommended_models=(
            "gpt-4o-mini",
            "gpt-4.1-mini",
            "gpt-4.1",
        ),
        key_env="OPENAI_API_KEY",
        model_env="OPENAI_MODEL",
        key_label="OpenAI API 키",
        signup_url="https://platform.openai.com/api-keys",
        description="사용량에 따라 요금이 발생합니다.",
        free=False,
    ),
}

DEFAULT_PROVIDER_ID = "gemini"

# 서비스가 종료되었거나 신규 프로젝트에서 사용할 수 없는 모델을 현재 모델로 연결한다.
RETIRED_MODEL_REPLACEMENTS: dict[str, str] = {
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-3.8-flash",
    "gemini-2.0-flash": "gemini-3.6-flash",
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-001": "gemini-3.6-flash",
    "gemini-2.0-flash-lite-001": "gemini-3.5-flash-lite",
    "gemini-1.5-flash": "gemini-3.5-flash-lite",
    "gemini-1.5-pro": "gemini-3.8-flash",
    "llama-3.3-70b-versatile": "openai/gpt-oss-120b",
    "moonshotai/kimi-k2-instruct": "openai/gpt-oss-120b",
    "moonshotai/kimi-k2-instruct-0905": "openai/gpt-oss-120b",
}

# 채팅에 쓰이지 않는 모델(임베딩, 음성, 이미지 생성 등)을 목록에서 제외한다.
_NON_CHAT_KEYWORDS = (
    "embed",
    "whisper",
    "tts",
    "moderation",
    "dall-e",
    "image",
    "audio",
    "realtime",
    "transcribe",
    "rerank",
    "guard",
    "safety",
)


def get_provider(provider_id: str | None = None) -> Provider:
    """ID에 해당하는 제공자를 반환하고, 없으면 기본(무료) 제공자를 반환한다."""
    return PROVIDERS.get(provider_id or "", PROVIDERS[DEFAULT_PROVIDER_ID])


def resolve_model(provider: Provider, model: str | None) -> str:
    """종료된 모델 ID를 현재 모델로 바꾸고, 빈 값이면 기본 모델을 반환한다."""
    cleaned = (model or "").strip()
    if not cleaned:
        return provider.default_model
    return RETIRED_MODEL_REPLACEMENTS.get(cleaned, cleaned)


def filter_chat_models(model_ids: list[str]) -> list[str]:
    """모델 목록에서 채팅용 모델만 골라 정렬해 반환한다."""
    filtered = [
        model_id
        for model_id in model_ids
        if not any(keyword in model_id.lower() for keyword in _NON_CHAT_KEYWORDS)
    ]
    return sorted(set(filtered))
