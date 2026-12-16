"""chatbot.py 핵심 로직 테스트 (실제 API 호출 없음)."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from chatbot import (
    ChatbotError,
    MissingAPIKeyError,
    ScheduleChatbot,
    build_system_prompt,
    list_models,
)


class FakeCompletions:
    def __init__(self, reply: str = "정리해 드릴게요.") -> None:
        self.reply = reply
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=self.reply)
                )
            ]
        )


class FakeClient:
    def __init__(self, reply: str = "정리해 드릴게요.") -> None:
        self.completions = FakeCompletions(reply)
        self.chat = SimpleNamespace(completions=self.completions)


def make_chatbot(reply: str = "정리해 드릴게요.", **kwargs) -> tuple[ScheduleChatbot, FakeClient]:
    client = FakeClient(reply)
    return ScheduleChatbot(client, **kwargs), client


def test_system_prompt_contains_date_and_role():
    prompt = build_system_prompt(datetime(2026, 11, 5, 9, 0))

    assert "하루" in prompt
    assert "2026년 11월 5일" in prompt
    assert "목요일" in prompt
    assert "일정" in prompt


def test_returns_response_and_keeps_history():
    chatbot, client = make_chatbot("오늘은 세 가지를 추천해요.")

    answer = chatbot.get_response("오늘 할 일을 정리해 줘")

    assert answer == "오늘은 세 가지를 추천해요."
    assert [m["role"] for m in chatbot.messages] == ["user", "assistant"]
    assert chatbot.messages[0]["content"] == "오늘 할 일을 정리해 줘"
    assert chatbot.turn_count == 1


def test_request_includes_system_prompt_and_history():
    chatbot, client = make_chatbot()
    chatbot.get_response("첫 번째 질문")
    chatbot.get_response("두 번째 질문")

    last_request = client.completions.calls[-1]
    sent_messages = last_request["messages"]

    assert sent_messages[0]["role"] == "system"
    assert "일정" in sent_messages[0]["content"]
    assert [m["role"] for m in sent_messages[1:]] == [
        "user",
        "assistant",
        "user",
    ]
    assert sent_messages[-1]["content"] == "두 번째 질문"
    assert last_request["model"] == "gpt-4o-mini"


def test_custom_model_is_passed_to_api():
    chatbot, client = make_chatbot(model="gpt-4o")

    chatbot.get_response("질문")

    assert client.completions.calls[0]["model"] == "gpt-4o"


def test_blank_message_raises_without_calling_api():
    chatbot, client = make_chatbot()

    with pytest.raises(ChatbotError):
        chatbot.get_response("   ")

    assert client.completions.calls == []
    assert chatbot.messages == []


def test_api_error_is_wrapped_and_history_is_rolled_back():
    chatbot, client = make_chatbot()

    def fail(**kwargs):
        raise RuntimeError("boom")

    client.completions.create = fail

    with pytest.raises(ChatbotError):
        chatbot.get_response("질문")

    assert chatbot.messages == []
    assert chatbot.turn_count == 0


def test_model_not_found_error_mentions_selected_model():
    class NotFoundError(Exception):
        pass

    chatbot, client = make_chatbot(model="retired-model")

    def fail(**kwargs):
        raise NotFoundError("model not found")

    client.completions.create = fail

    with pytest.raises(ChatbotError) as excinfo:
        chatbot.get_response("질문")

    assert "retired-model" in str(excinfo.value)


def test_server_error_is_not_reported_as_network_error():
    class InternalServerError(Exception):
        status_code = 503

    chatbot, client = make_chatbot()

    def fail(**kwargs):
        raise InternalServerError("503 UNAVAILABLE")

    client.completions.create = fail

    with pytest.raises(ChatbotError) as excinfo:
        chatbot.get_response("질문")

    message = str(excinfo.value)
    assert "혼잡" in message
    assert "연결하지 못했습니다" not in message
    assert excinfo.value.detail is not None
    assert "503" in excinfo.value.detail


def test_connection_error_mentions_network():
    class APIConnectionError(Exception):
        pass

    chatbot, client = make_chatbot()

    def fail(**kwargs):
        raise APIConnectionError("connection refused")

    client.completions.create = fail

    with pytest.raises(ChatbotError) as excinfo:
        chatbot.get_response("질문")

    assert "연결" in str(excinfo.value)


def test_invalid_api_key_gets_key_hint():
    class BadRequestError(Exception):
        pass

    chatbot, client = make_chatbot()

    def fail(**kwargs):
        raise BadRequestError("Please pass a valid API key")

    client.completions.create = fail

    with pytest.raises(ChatbotError) as excinfo:
        chatbot.get_response("질문")

    assert "API 키" in str(excinfo.value)


def test_schedule_context_is_sent_in_system_prompt():
    chatbot, client = make_chatbot()
    context = "[저장된 일정]\n- 09:00~10:00 | 알고리즘 수업 | 우선순위 높음 | 미완료"

    chatbot.get_response("오늘 일정 정리해 줘", schedule_context=context)

    system_message = client.completions.calls[-1]["messages"][0]
    assert system_message["role"] == "system"
    assert "알고리즘 수업" in system_message["content"]
    assert "저장된 일정" in system_message["content"]
    # 저장 일정은 요청에만 쓰이고 대화 기록에는 남지 않는다.
    assert [m["role"] for m in chatbot.messages] == ["user", "assistant"]


def test_without_schedule_context_system_prompt_is_unchanged():
    chatbot, client = make_chatbot()

    chatbot.get_response("질문")

    system_message = client.completions.calls[-1]["messages"][0]
    assert system_message["content"] == chatbot.system_prompt


def test_empty_api_response_is_treated_as_error():
    chatbot, _ = make_chatbot(reply="   ")

    with pytest.raises(ChatbotError):
        chatbot.get_response("질문")

    assert chatbot.messages == []


def test_reset_clears_history():
    chatbot, _ = make_chatbot()
    chatbot.get_response("질문")
    assert chatbot.turn_count == 1

    chatbot.reset()

    assert chatbot.messages == []
    assert chatbot.turn_count == 0


def test_history_is_trimmed_to_limit():
    chatbot, _ = make_chatbot(max_history_messages=4)

    for index in range(4):
        chatbot.get_response(f"질문 {index}")

    messages = chatbot.messages
    assert len(messages) == 4
    assert messages[0]["role"] == "user"
    assert messages[-1]["role"] == "assistant"


def test_messages_property_returns_a_copy():
    chatbot, _ = make_chatbot()
    chatbot.get_response("질문")

    snapshot = chatbot.messages
    snapshot.clear()

    assert len(chatbot.messages) == 2


def test_missing_api_key_raises_before_import():
    with pytest.raises(MissingAPIKeyError):
        ScheduleChatbot.from_api_key("  ")


def test_custom_base_url_is_passed_to_client():
    chatbot = ScheduleChatbot.from_api_key(
        "test-key",
        model="gemini-3.8-flash",
        base_url="https://example.com/v1",
    )

    assert str(chatbot.client.base_url).rstrip("/") == "https://example.com/v1"
    assert chatbot.model == "gemini-3.8-flash"


def test_list_models_returns_sorted_ids(monkeypatch):
    class FakeModels:
        def list(self):
            return SimpleNamespace(
                data=[
                    SimpleNamespace(id="gemini-3.8-flash"),
                    SimpleNamespace(id="gemini-3.6-flash"),
                ]
            )

    monkeypatch.setattr(
        "chatbot._build_client",
        lambda api_key, base_url=None: SimpleNamespace(models=FakeModels()),
    )

    assert list_models("test-key") == [
        "gemini-3.6-flash",
        "gemini-3.8-flash",
    ]


def test_list_models_wraps_api_errors(monkeypatch):
    class FailingModels:
        def list(self):
            raise RuntimeError("boom")

    monkeypatch.setattr(
        "chatbot._build_client",
        lambda api_key, base_url=None: SimpleNamespace(models=FailingModels()),
    )

    with pytest.raises(ChatbotError):
        list_models("test-key")


def test_list_models_rejects_empty_result(monkeypatch):
    monkeypatch.setattr(
        "chatbot._build_client",
        lambda api_key, base_url=None: SimpleNamespace(
            models=SimpleNamespace(list=lambda: SimpleNamespace(data=[]))
        ),
    )

    with pytest.raises(ChatbotError):
        list_models("test-key")


def test_invalid_history_limit_is_rejected():
    client = FakeClient()

    with pytest.raises(ValueError):
        ScheduleChatbot(client, max_history_messages=1)


def test_request_without_tool_executor_has_no_tools():
    chatbot, client = make_chatbot()

    chatbot.get_response("질문")

    assert "tools" not in client.completions.calls[0]


def test_tool_call_executes_and_returns_final_answer():
    class ToolCompletions:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                tool_call = SimpleNamespace(
                    id="call_1",
                    type="function",
                    function=SimpleNamespace(
                        name="add_schedule",
                        arguments=(
                            '{"date": "2026-11-12", "start": "09:00", '
                            '"end": "10:00", "title": "회의"}'
                        ),
                    ),
                )
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="", tool_calls=[tool_call]
                            )
                        )
                    ]
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="일정을 추가했어요.")
                    )
                ]
            )

    completions = ToolCompletions()
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    chatbot = ScheduleChatbot(client)
    executed: list[tuple[str, dict]] = []

    def executor(name, arguments):
        executed.append((name, arguments))
        return "일정을 추가했습니다."

    answer = chatbot.get_response(
        "내일 9시에 회의 추가해 줘", tool_executor=executor
    )

    assert answer == "일정을 추가했어요."
    assert executed == [
        (
            "add_schedule",
            {
                "date": "2026-11-12",
                "start": "09:00",
                "end": "10:00",
                "title": "회의",
            },
        )
    ]
    assert "tools" in completions.calls[0]
    follow_up_messages = completions.calls[1]["messages"]
    assert not any(
        message["role"] == "tool" for message in follow_up_messages
    )
    assert not any(
        message.get("tool_calls") for message in follow_up_messages
    )
    flattened = follow_up_messages[-1]
    assert flattened["role"] == "user"
    assert "도구 실행 결과" in flattened["content"]
    assert "add_schedule" in flattened["content"]
    # 도구 호출 과정은 기록에 남기지 않고 최종 답변만 남긴다.
    assert [m["role"] for m in chatbot.messages] == ["user", "assistant"]


def test_tools_unsupported_falls_back_without_tools():
    class UnsupportedToolsError(Exception):
        status_code = 400

    class FallbackCompletions:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if "tools" in kwargs:
                raise UnsupportedToolsError(
                    "tools are not supported by this model"
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="도구 없이 답변합니다.")
                    )
                ]
            )

    completions = FallbackCompletions()
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    chatbot = ScheduleChatbot(client)

    answer = chatbot.get_response(
        "질문", tool_executor=lambda name, arguments: "ok"
    )

    assert answer == "도구 없이 답변합니다."
    assert "tools" in completions.calls[0]
    assert "tools" not in completions.calls[1]


def test_tool_executor_error_is_reported_to_model():
    class ToolCompletions:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                tool_call = SimpleNamespace(
                    id="call_2",
                    type="function",
                    function=SimpleNamespace(
                        name="delete_schedule",
                        arguments='{"id": "missing"}',
                    ),
                )
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="", tool_calls=[tool_call]
                            )
                        )
                    ]
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="일정을 찾지 못했어요."
                        )
                    )
                ]
            )

    completions = ToolCompletions()
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    chatbot = ScheduleChatbot(client)

    def failing_executor(name, arguments):
        raise RuntimeError("storage unavailable")

    answer = chatbot.get_response(
        "일정 삭제해 줘", tool_executor=failing_executor
    )

    assert answer == "일정을 찾지 못했어요."
    follow_up = completions.calls[1]["messages"][-1]
    assert follow_up["role"] == "user"
    assert "도구 실행 결과" in follow_up["content"]
    assert "도구 실행 오류" in follow_up["content"]


def test_tool_summary_failure_returns_tool_result(tmp_path):
    class SummaryError(Exception):
        status_code = 400

    class ToolThenFailCompletions:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                tool_call = SimpleNamespace(
                    id="call_3",
                    type="function",
                    function=SimpleNamespace(
                        name="delete_schedule",
                        arguments='{"title": "운동"}',
                    ),
                )
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="", tool_calls=[tool_call]
                            )
                        )
                    ]
                )
            raise SummaryError("function response is invalid")

    completions = ToolThenFailCompletions()
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    chatbot = ScheduleChatbot(client)
    executed: list[tuple[str, dict]] = []

    def executor(name, arguments):
        executed.append((name, arguments))
        return "일정을 삭제했습니다. id=abc | 2026-11-12 09:00~10:00 | 운동"

    # 요약 요청이 400으로 실패해도 도구 실행 결과를 그대로 돌려준다.
    answer = chatbot.get_response("운동 삭제해 줘", tool_executor=executor)

    assert executed == [("delete_schedule", {"title": "운동"})]
    assert "일정을 삭제했습니다" in answer
    assert [m["role"] for m in chatbot.messages] == ["user", "assistant"]


def test_full_tool_loop_deletes_real_schedule(tmp_path):
    import json
    import re

    from schedule_tools import ScheduleToolbox
    from schedules import add_schedule, load_schedules

    path = tmp_path / "schedules.json"
    add_schedule("2026-11-12", "09:00", "10:00", "운동", path=path)
    toolbox = ScheduleToolbox(path)

    def tool_call_response(name: str, arguments: str):
        tool_call = SimpleNamespace(
            id=f"call_{name}",
            type="function",
            function=SimpleNamespace(name=name, arguments=arguments),
        )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="", tool_calls=[tool_call]
                    )
                )
            ]
        )

    class MultiStepCompletions:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return tool_call_response("list_schedules", "{}")
            if len(self.calls) == 2:
                last = kwargs["messages"][-1]["content"]
                match = re.search(r"id=([0-9a-f]+)", last)
                assert match is not None
                return tool_call_response(
                    "delete_schedule",
                    json.dumps({"id": match.group(1)}),
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="운동 일정을 삭제했어요."
                        )
                    )
                ]
            )

    completions = MultiStepCompletions()
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    chatbot = ScheduleChatbot(client)

    answer = chatbot.get_response(
        "운동 일정 삭제해 줘", tool_executor=toolbox.execute
    )

    assert answer == "운동 일정을 삭제했어요."
    assert load_schedules(path) == []
    assert len(completions.calls) == 3


def test_empty_follow_up_uses_tool_result():
    class EmptyAfterToolCompletions:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                tool_call = SimpleNamespace(
                    id="call_4",
                    type="function",
                    function=SimpleNamespace(
                        name="list_schedules", arguments="{}"
                    ),
                )
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="", tool_calls=[tool_call]
                            )
                        )
                    ]
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="")
                    )
                ]
            )

    completions = EmptyAfterToolCompletions()
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    chatbot = ScheduleChatbot(client)

    answer = chatbot.get_response(
        "일정 보여 줘",
        tool_executor=lambda name, arguments: "일정 1개\n- id=x | 운동",
    )

    assert "일정 1개" in answer
    assert [m["role"] for m in chatbot.messages] == ["user", "assistant"]

