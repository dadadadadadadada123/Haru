"""일정 관리 AI 챗봇의 핵심 로직.

Streamlit UI(app.py)와 분리된 순수 Python 모듈입니다.
OpenAI 호환 클라이언트를 주입받아 사용하므로, 테스트에서는 가짜 클라이언트로
대체할 수 있습니다. Gemini와 Groq도 같은 클라이언트를 base_url만 바꿔 사용합니다.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Callable

DEFAULT_MODEL = "gpt-4o-mini"
MAX_HISTORY_MESSAGES = 20
MAX_TOOL_ROUNDS = 4

ToolExecutor = Callable[[str, dict[str, Any]], str]

SCHEDULE_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_schedules",
            "description": (
                "저장된 일정을 조회한다. 삭제·취소·연기할 일정의 id를 "
                "찾을 때 먼저 사용한다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {
                        "type": "string",
                        "description": "YYYY-MM-DD. 생략하면 전체 날짜.",
                    },
                    "keyword": {
                        "type": "string",
                        "description": "제목이나 메모에서 찾을 검색어.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_schedule",
            "description": (
                "새 일정을 저장한다. 날짜·시작·종료·제목이 모두 확인된 "
                "경우에만 호출한다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "start": {"type": "string", "description": "HH:MM"},
                    "end": {"type": "string", "description": "HH:MM"},
                    "title": {"type": "string"},
                    "priority": {
                        "type": "string",
                        "enum": ["높음", "보통", "낮음"],
                    },
                    "memo": {"type": "string"},
                },
                "required": ["date", "start", "end", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_schedule",
            "description": (
                "일정을 완전히 삭제한다. id를 알면 id를, 모르면 제목을 "
                "넘긴다. 제목이 여러 일정과 겹치면 후보 id를 돌려준다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "list_schedules에서 확인한 일정 id.",
                    },
                    "title": {
                        "type": "string",
                        "description": "id를 모를 때 넘기는 일정 제목.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_schedule",
            "description": (
                "일정을 취소한다. 삭제와 달리 기록은 남는다. id를 알면 "
                "id를, 모르면 제목을 넘긴다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "list_schedules에서 확인한 일정 id.",
                    },
                    "title": {
                        "type": "string",
                        "description": "id를 모를 때 넘기는 일정 제목.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "postpone_schedule",
            "description": (
                "일정을 지정한 일수만큼 뒤로 미룬다. 시간은 그대로 "
                "유지한다. id를 알면 id를, 모르면 제목을 넘긴다."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "list_schedules에서 확인한 일정 id.",
                    },
                    "title": {
                        "type": "string",
                        "description": "id를 모를 때 넘기는 일정 제목.",
                    },
                    "days": {
                        "type": "integer",
                        "description": "미룰 일수. 기본 1일.",
                    },
                },
            },
        },
    },
]

TOOL_INSTRUCTIONS = """[일정 도구]
- 저장된 일정을 조회·추가·삭제·취소·연기하는 도구를 사용할 수 있습니다.
- 사용자가 일정 추가를 요청하면 날짜·시작·종료·제목을 확인한 뒤 add_schedule을 호출합니다.
- 삭제·취소·연기 요청은 list_schedules로 id를 먼저 찾은 뒤 해당 도구를 호출합니다.
  id를 확실히 모르면 도구의 title에 일정 제목을 그대로 넘겨도 됩니다.
- 사용자가 가리키는 일정이 여러 개면 id를 지어내지 말고 어느 일정인지 되묻습니다.
- 날짜나 시간이 불명확하면 추측하지 말고 한 번에 하나씩 짧게 되묻습니다.
- 도구 실행 결과에 없는 일정을 지어내지 말고, 결과를 사용자에게 간단히 요약해 알려 줍니다."""

_WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")

BASE_SYSTEM_PROMPT = """당신은 사용자의 개인 일정 관리와 할 일 추천을 돕는 친절한 AI 비서 '하루'입니다.

[역할]
- 사용자의 하루 일정, 할 일, 고민을 듣고 우선순위를 함께 정리합니다.
- 오늘의 할 일이나 특정 시간대에 할 활동을 물으면 구체적으로 추천합니다.
- 공부, 과제, 휴식, 운동, 약속이 균형 있게 배치되도록 돕습니다.

[답변 원칙]
1. 항상 한국어로 정중하고 친근하게 답합니다.
2. 사용자가 말한 시간, 마감일, 중요도, 소요 시간을 반영합니다.
3. 정보가 부족하면 한 번에 하나씩 짧게 되묻습니다.
4. 추천은 실행 가능한 2~5개 항목으로 제시하고, 가능하면 시간대와 예상 소요 시간을 함께 적습니다.
5. 사용자가 말하지 않은 일정이나 사실을 지어내지 않습니다. 모르는 것은 모른다고 말합니다.
6. 의료, 법률, 금융 등 전문적인 판단이 필요한 내용은 전문가 상담을 권합니다.
7. 답변은 핵심 위주로 작성하고, 필요할 때만 목록을 사용합니다.
8. 일정과 무관한 질문에는 짧게 답한 뒤 자연스럽게 일정 관리로 안내합니다.
9. 사용자가 부담을 느끼지 않도록 현실적인 양의 계획을 제안합니다.

[말투]
- 다정하고 차분한 존댓말을 사용합니다.
- 이모지는 꼭 필요한 경우에만 1~2개 사용합니다.
"""


def build_system_prompt(now: datetime | None = None) -> str:
    """오늘 날짜를 포함한 시스템 프롬프트를 만든다."""
    now = now or datetime.now()
    date_text = (
        f"{now.year}년 {now.month}월 {now.day}일 "
        f"({_WEEKDAYS[now.weekday()]}요일)"
    )
    return (
        f"{BASE_SYSTEM_PROMPT}\n"
        f"[오늘 날짜]\n{date_text}입니다. "
        "날짜나 요일이 필요한 답변은 이 날짜를 기준으로 계산하세요."
    )


class ChatbotError(RuntimeError):
    """사용자에게 그대로 보여 줄 수 있는 챗봇 오류."""

    def __init__(self, message: str, detail: str | None = None) -> None:
        super().__init__(message)
        self.detail = detail


class MissingAPIKeyError(ChatbotError):
    """API 키가 없을 때 발생하는 오류."""


def _format_detail(exc: Exception) -> str:
    """오류의 기술 정보를 짧게 정리한다."""
    parts = [type(exc).__name__]
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        parts.append(f"HTTP {status}")
    message = str(exc).strip()
    if message:
        parts.append(message[:800])
    return " | ".join(parts)


def _friendly_error(exc: Exception) -> str:
    """AI API 예외를 사용자용 한국어 메시지로 바꾼다."""
    name = type(exc).__name__
    status = getattr(exc, "status_code", None)
    text = str(exc).lower()

    if name in {"AuthenticationError", "PermissionDeniedError"}:
        return (
            "API 키 인증에 실패했습니다. 키가 올바른지, 해당 서비스에서 "
            "사용 가능한 키인지 확인해 주세요."
        )
    if name == "RateLimitError" or status == 429:
        return (
            "요청 한도를 초과했거나 사용 가능한 크레딧이 부족합니다. "
            "잠시 후 다시 시도하거나 사이드바에서 무료 제공자"
            "(Gemini, Groq)를 선택해 주세요."
        )
    if name in {"APIConnectionError", "APITimeoutError"}:
        return (
            "AI 서버에 연결하지 못했습니다. 인터넷 연결과 VPN·방화벽 설정을 "
            "확인한 뒤 잠시 후 다시 시도해 주세요."
        )
    if name == "InternalServerError" or (
        isinstance(status, int) and status >= 500
    ):
        return (
            "AI 서버가 일시적으로 혼잡합니다. 잠시 후 다시 시도하거나 "
            "사이드바에서 다른 모델 또는 다른 무료 제공자(Gemini·Groq)를 "
            "선택해 주세요."
        )
    if name == "NotFoundError":
        return (
            "모델을 찾을 수 없습니다. 사이드바의 "
            "\"사용 가능한 모델 불러오기\" 버튼을 눌러 목록에서 다시 선택해 주세요."
        )
    if name == "BadRequestError":
        if "api key" in text or "api_key" in text:
            return (
                "API 키가 올바르지 않습니다. 사이드바에서 해당 서비스의 키를 "
                "다시 확인해 주세요. (Gemini 키를 Groq 칸에 넣으면 안 됩니다.)"
            )
        return (
            "요청을 처리하지 못했습니다. 모델 이름과 입력 내용을 확인해 주세요."
        )
    return (
        "AI 응답을 생성하는 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."
    )


def _build_client(api_key: str, base_url: str | None = None) -> Any:
    """API 키와 base_url로 OpenAI 호환 클라이언트를 만든다."""
    key = (api_key or "").strip()
    if not key:
        raise MissingAPIKeyError(
            "API 키가 없습니다. 사이드바에 키를 입력하거나 "
            ".env 파일에 API 키를 설정해 주세요."
        )

    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover - 설치 환경 의존
        raise ChatbotError(
            "openai 패키지가 설치되어 있지 않습니다. "
            "'pip install -r requirements.txt'를 먼저 실행해 주세요."
        ) from exc

    client_options: dict[str, Any] = {
        "api_key": key,
        "max_retries": 3,
        "timeout": 60.0,
    }
    if base_url:
        client_options["base_url"] = base_url

    return OpenAI(**client_options)


def list_models(api_key: str, base_url: str | None = None) -> list[str]:
    """제공자에서 사용 가능한 모델 ID 목록을 정렬해 반환한다."""
    client = _build_client(api_key, base_url)

    try:
        response = client.models.list()
    except Exception as exc:
        raise ChatbotError(
            _friendly_error(exc),
            detail=_format_detail(exc),
        ) from exc

    model_ids = {
        model.id
        for model in getattr(response, "data", []) or []
        if getattr(model, "id", None)
    }
    if not model_ids:
        raise ChatbotError(
            "사용 가능한 모델 목록을 가져오지 못했습니다. "
            "API 키와 인터넷 연결을 확인해 주세요."
        )
    return sorted(model_ids)


def _tool_call_payload(tool_call: Any) -> dict[str, Any]:
    """API가 돌려준 도구 호출을 요청 메시지 형식으로 바꾼다."""
    function = getattr(tool_call, "function", None)
    return {
        "id": getattr(tool_call, "id", "") or "",
        "type": getattr(tool_call, "type", "function") or "function",
        "function": {
            "name": getattr(function, "name", "") or "",
            "arguments": getattr(function, "arguments", "") or "{}",
        },
    }


def _parse_tool_arguments(raw: Any) -> dict[str, Any]:
    """도구 인자 JSON을 안전하게 해석한다."""
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _summarize_tool_outputs(outputs: list[str]) -> str:
    """도구 실행 결과를 사용자에게 보여 줄 문장으로 정리한다.

    도구는 이미 실행됐는데 뒤따르는 AI 요약 요청이 실패하는 경우가 있어,
    그때는 이 문장을 그대로 답변으로 사용한다.
    """
    cleaned = [item.strip() for item in outputs if item and item.strip()]
    if not cleaned:
        return "요청하신 작업을 처리했어요."
    if len(cleaned) == 1:
        return cleaned[0]
    return "요청하신 작업을 처리했어요.\n\n" + "\n".join(
        f"- {item}" for item in cleaned
    )


def _tool_unsupported(exc: Exception) -> bool:
    """모델이 도구 호출을 지원하지 않아 생긴 오류인지 추정한다."""
    status = getattr(exc, "status_code", None)
    if status not in {400, 404, 422}:
        return False
    text = str(exc).lower()
    return any(
        keyword in text
        for keyword in ("tool", "function call", "function_call", "functions")
    )


class ScheduleChatbot:
    """대화 기록을 유지하며 OpenAI 호환 API로 일정 관리 답변을 생성한다."""

    def __init__(
        self,
        client: Any,
        model: str = DEFAULT_MODEL,
        max_history_messages: int = MAX_HISTORY_MESSAGES,
        system_prompt: str | None = None,
    ) -> None:
        if max_history_messages < 2:
            raise ValueError("max_history_messages는 2 이상이어야 합니다.")

        self.client = client
        self.model = model
        self.max_history_messages = max_history_messages
        self.system_prompt = system_prompt or build_system_prompt()
        self._messages: list[dict[str, str]] = []

    @classmethod
    def from_api_key(
        cls,
        api_key: str,
        model: str = DEFAULT_MODEL,
        base_url: str | None = None,
        **kwargs: Any,
    ) -> "ScheduleChatbot":
        """API 키로 클라이언트를 만들어 챗봇을 생성한다.

        base_url을 지정하면 Gemini, Groq처럼 OpenAI 호환 API를 제공하는
        다른 서비스에도 연결할 수 있다.
        """
        return cls(
            _build_client(api_key, base_url),
            model=model,
            **kwargs,
        )

    @property
    def messages(self) -> list[dict[str, str]]:
        """현재 대화 기록(시스템 프롬프트 제외)을 반환한다."""
        return [dict(message) for message in self._messages]

    @property
    def turn_count(self) -> int:
        """사용자와 주고받은 대화의 왕복 횟수."""
        return sum(1 for message in self._messages if message["role"] == "user")

    def reset(self) -> None:
        """대화 기록을 비운다."""
        self._messages.clear()

    def _system_prompt_for(
        self,
        schedule_context: str | None,
        tools_enabled: bool = False,
    ) -> str:
        """저장된 일정 요약과 도구 안내를 시스템 프롬프트에 덧붙인다."""
        parts = [self.system_prompt]
        context = (schedule_context or "").strip()
        if context:
            parts.append(
                "[사용자가 앱에 저장한 일정]\n"
                f"{context}\n\n"
                "위 저장 일정을 답변에 우선 반영하세요. 저장된 일정과 "
                "시간이 겹치면 충돌을 알려 주고, 저장되지 않은 일정을 "
                "새로 지어내지 마세요."
            )
        if tools_enabled:
            parts.append(TOOL_INSTRUCTIONS)
        return "\n\n".join(parts)

    def get_response(
        self,
        user_message: str,
        schedule_context: str | None = None,
        tool_executor: ToolExecutor | None = None,
    ) -> str:
        """사용자 메시지에 대한 AI 답변을 반환한다.

        schedule_context를 넘기면 저장된 일정 요약을 함께 참고한다.
        tool_executor를 넘기면 AI가 일정 도구를 호출할 수 있다.
        실패하면 대화 기록을 원래 상태로 되돌리고 ChatbotError를 발생시킨다.
        """
        text = (user_message or "").strip()
        if not text:
            raise ChatbotError("메시지를 입력해 주세요.")

        self._messages.append({"role": "user", "content": text})
        tools_enabled = tool_executor is not None
        request_messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": self._system_prompt_for(
                    schedule_context, tools_enabled
                ),
            },
            *self._messages,
        ]
        allow_tools = tools_enabled
        answer = ""
        tool_outputs: list[str] = []

        try:
            for round_index in range(MAX_TOOL_ROUNDS + 1):
                request: dict[str, Any] = {
                    "model": self.model,
                    "messages": request_messages,
                    "temperature": 0.7,
                }
                use_tools = allow_tools and round_index < MAX_TOOL_ROUNDS
                if use_tools:
                    request["tools"] = SCHEDULE_TOOLS

                try:
                    response = self.client.chat.completions.create(**request)
                except Exception as exc:
                    # 도구 호출을 지원하지 않는 모델이면 도구 없이 다시 시도한다.
                    if use_tools and _tool_unsupported(exc):
                        allow_tools = False
                        request.pop("tools", None)
                        try:
                            response = self.client.chat.completions.create(
                                **request
                            )
                        except Exception:
                            if tool_outputs:
                                # 도구는 이미 실행됐으므로 결과만이라도 알린다.
                                answer = _summarize_tool_outputs(tool_outputs)
                                break
                            raise
                    elif tool_outputs:
                        # 일정은 이미 저장·삭제됐다. 요약 요청이 실패해도
                        # 사용자에게 오류 대신 실행 결과를 보여 준다.
                        answer = _summarize_tool_outputs(tool_outputs)
                        break
                    else:
                        raise

                message = response.choices[0].message
                tool_calls = getattr(message, "tool_calls", None) or []
                if use_tools and tool_calls:
                    # Gemini의 OpenAI 호환 API는 assistant tool_calls/tool 역할을
                    # 거부하는 경우가 있다. 실행 결과를 일반 텍스트로 돌려주어
                    # 제공자에 관계없이 같은 방식으로 동작하게 한다.
                    results: list[str] = []
                    for tool_call in tool_calls:
                        payload = _tool_call_payload(tool_call)
                        name = payload["function"]["name"]
                        arguments = _parse_tool_arguments(
                            payload["function"]["arguments"]
                        )
                        try:
                            result = tool_executor(name, arguments)
                        except Exception as exc:  # 도구 오류는 AI에게 알린다.
                            result = f"도구 실행 오류: {exc}"
                        results.append(f"- {name}: {result}")
                        tool_outputs.append(result)

                    request_messages.append(
                        {
                            "role": "user",
                            "content": (
                                "[도구 실행 결과]\n"
                                + "\n".join(results)
                                + "\n\n위 결과를 사용자에게 짧고 자연스럽게 "
                                "요약해 주세요. 결과에 없는 내용은 지어내지 "
                                "말고, 이미 실행한 도구를 다시 호출할 필요는 "
                                "없습니다."
                            ),
                        }
                    )
                    continue

                answer = (message.content or "").strip()
                break
        except Exception as exc:
            # 실패한 사용자 메시지는 기록에 남기지 않는다.
            self._messages.pop()
            message = _friendly_error(exc)
            if type(exc).__name__ in {"NotFoundError", "BadRequestError"}:
                message = f"{message}\n\n현재 선택된 모델: `{self.model}`"
            raise ChatbotError(
                message,
                detail=_format_detail(exc),
            ) from exc

        if not answer and tool_outputs:
            # 도구는 실행됐지만 모델이 빈 응답을 준 경우에도 결과를 알린다.
            answer = _summarize_tool_outputs(tool_outputs)
        if not answer:
            self._messages.pop()
            raise ChatbotError(
                "AI가 빈 응답을 보냈습니다. 다시 한 번 질문해 주세요."
            )

        self._messages.append({"role": "assistant", "content": answer})
        self._trim_history()
        return answer

    def _trim_history(self) -> None:
        """오래된 대화를 잘라 요청 크기를 일정하게 유지한다."""
        while len(self._messages) > self.max_history_messages:
            self._messages.pop(0)

        # 대화는 항상 사용자 메시지로 시작하도록 맞춘다.
        while self._messages and self._messages[0]["role"] != "user":
            self._messages.pop(0)
