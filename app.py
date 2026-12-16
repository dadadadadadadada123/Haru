"""개인 일정 관리 및 추천 AI 챗봇 - Streamlit 웹 앱."""

from __future__ import annotations

import hashlib
import os
from datetime import date, time, timedelta

import streamlit as st
from dotenv import load_dotenv

from chatbot import (
    ChatbotError,
    MissingAPIKeyError,
    ScheduleChatbot,
    list_models,
)
from journals import (
    JournalError,
    delete_journal,
    journal_moods,
    load_journals,
    mood_from_option,
    mood_options,
    mood_to_option,
    save_journal,
)
from providers import (
    PROVIDERS,
    Provider,
    filter_chat_models,
    get_provider,
    resolve_model,
)
from schedule_tools import ScheduleToolbox
from schedules import (
    PRIORITIES,
    Schedule,
    ScheduleError,
    add_schedule,
    build_schedule_context,
    conflict_ids,
    delete_schedule,
    find_conflicts,
    format_date_label,
    format_minutes,
    free_slots,
    load_schedules,
    month_grid,
    schedule_stats,
    schedules_for_date,
    schedules_in_range,
    shift_month,
    toggle_done,
    update_schedule,
    week_bounds,
    week_dates,
)

load_dotenv()

st.set_page_config(
    page_title="하루 - 일정 관리 AI 비서",
    page_icon="🗓️",
    layout="centered",
    initial_sidebar_state="expanded",
)

EXAMPLE_PROMPTS = [
    "오늘 할 일을 정리해 줘",
    "퇴근 후 2시간 동안 뭘 하면 좋을까?",
    "내일 시험이 있는데 공부 계획을 짜 줘",
    "이번 주 할 일 우선순위를 정해 줘",
]

CUSTOM_CSS = """
<style>
    .hero {
        background: linear-gradient(135deg, #eef2ff 0%, #fdf2f8 100%);
        border: 1px solid #e5e7eb;
        border-radius: 18px;
        padding: 1.4rem 1.6rem;
        margin-bottom: 1.2rem;
    }
    .hero h1 {
        font-size: 1.7rem;
        margin: 0 0 0.35rem 0;
        color: #1f2937;
    }
    .hero p {
        margin: 0;
        color: #4b5563;
        font-size: 0.98rem;
    }
    div[data-testid="stChatMessage"] {
        border-radius: 14px;
        padding: 0.35rem 0.6rem;
    }
    .footer-note {
        color: #9ca3af;
        font-size: 0.8rem;
        text-align: center;
        margin-top: 2rem;
    }
</style>
"""


def init_session_state() -> None:
    today = date.today()
    defaults = {
        "messages": [],
        "chatbot": None,
        "signature": None,
        "pending_prompt": None,
        "schedule_view_mode": "🗓️ 달력",
        "calendar_month": today.replace(day=1).isoformat(),
        "calendar_selected_date": today.isoformat(),
        "editing_schedule_id": None,
        "postponing_schedule_id": None,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def reset_conversation() -> None:
    st.session_state.messages = []
    if st.session_state.chatbot is not None:
        st.session_state.chatbot.reset()
    st.session_state.pending_prompt = None


def ensure_chatbot(provider: Provider, api_key: str, model: str) -> ScheduleChatbot:
    """제공자/API 키/모델이 바뀌면 새 챗봇을 만들고 대화를 초기화한다."""
    signature = (
        provider.id,
        hashlib.sha256(api_key.encode("utf-8")).hexdigest(),
        model,
    )
    if st.session_state.signature != signature:
        had_messages = bool(st.session_state.messages)
        st.session_state.chatbot = ScheduleChatbot.from_api_key(
            api_key,
            model=model,
            base_url=provider.base_url,
        )
        st.session_state.signature = signature
        if had_messages:
            st.session_state.messages = []
            st.toast("AI 제공자, API 키 또는 모델이 변경되어 대화가 초기화되었습니다.")
    return st.session_state.chatbot


def render_message(role: str, content: str) -> None:
    avatar = "🧑" if role == "user" else "🤖"
    with st.chat_message(role, avatar=avatar):
        st.markdown(content)


def show_chatbot_error(exc: ChatbotError) -> None:
    """오류 메시지와 함께 기술 정보를 접어서 보여 준다."""
    st.error(str(exc), icon="⚠️")
    detail = getattr(exc, "detail", None)
    if detail:
        with st.expander("자세한 오류 정보"):
            st.code(detail, language="text")


def get_saved_schedule_context() -> str | None:
    """AI에게 함께 전달할 저장 일정 요약. 읽기에 실패하면 None."""
    try:
        return build_schedule_context(load_schedules())
    except ScheduleError:
        return None


def handle_prompt(prompt: str, chatbot: ScheduleChatbot) -> None:
    prompt = prompt.strip()
    if not prompt:
        return

    st.session_state.messages.append({"role": "user", "content": prompt})
    render_message("user", prompt)

    try:
        with st.chat_message("assistant", avatar="🤖"):
            with st.spinner("답변을 작성하고 있어요..."):
                answer = chatbot.get_response(
                    prompt,
                    schedule_context=get_saved_schedule_context(),
                    tool_executor=ScheduleToolbox().execute,
                )
            st.markdown(answer)
    except ChatbotError as exc:
        show_chatbot_error(exc)
        return

    st.session_state.messages.append({"role": "assistant", "content": answer})


def get_model_options(provider: Provider, preferred: str) -> list[str]:
    """추천 모델과 불러온 모델 목록을 합쳐 중복 없이 반환한다."""
    loaded = st.session_state.get(f"model_options_{provider.id}", [])

    options: list[str] = []
    for candidate in (
        preferred,
        provider.default_model,
        *provider.recommended_models,
        *loaded,
    ):
        if candidate and candidate not in options:
            options.append(candidate)
    return options


def set_schedule_flash(level: str, message: str) -> None:
    st.session_state["schedule_flash"] = (level, message)
    # 일정 작업 뒤에는 '내 일정' 탭을 선택 상태로 유지한다.
    st.session_state["jump_to_schedule_tab"] = True


def render_today_summary() -> None:
    """사이드바에 오늘의 일정 요약을 보여 준다."""
    try:
        items = schedules_for_date(load_schedules(), date.today().isoformat())
    except ScheduleError:
        st.caption("저장된 일정을 불러오지 못했습니다.")
        return

    st.markdown("**오늘의 일정**")
    if not items:
        st.caption("등록된 일정이 없습니다. '내 일정' 탭에서 추가해 보세요.")
        return

    done_count = sum(
        1 for schedule in items if schedule.done and not schedule.canceled
    )
    canceled_count = sum(1 for schedule in items if schedule.canceled)
    summary = f"{len(items)}개 · 완료 {done_count}개"
    if canceled_count:
        summary += f" · 취소 {canceled_count}개"
    st.caption(summary)
    for schedule in items[:4]:
        if schedule.canceled:
            mark = "🚫"
        elif schedule.done:
            mark = "✅"
        else:
            mark = "•"
        st.caption(f"{mark} {schedule.start} {schedule.title}")
    if len(items) > 4:
        st.caption(f"외 {len(items) - 4}개")


def render_edit_form(schedule: Schedule) -> None:
    """선택한 일정을 수정하는 폼."""
    st.divider()
    st.markdown(f"**일정 수정** · {schedule.title}")
    with st.form(f"edit_schedule_form_{schedule.id}"):
        title = st.text_input("일정 제목", value=schedule.title)
        cols = st.columns(3)
        day = cols[0].date_input(
            "날짜", value=date.fromisoformat(schedule.date)
        )
        start = cols[1].time_input(
            "시작", value=time.fromisoformat(schedule.start)
        )
        end = cols[2].time_input(
            "종료", value=time.fromisoformat(schedule.end)
        )
        priority = st.selectbox(
            "우선순위",
            PRIORITIES,
            index=PRIORITIES.index(schedule.priority),
        )
        memo = st.text_input("메모 (선택)", value=schedule.memo)
        save_col, cancel_col = st.columns(2)
        saved = save_col.form_submit_button(
            "수정 저장", use_container_width=True, type="primary"
        )
        cancelled = cancel_col.form_submit_button(
            "취소", use_container_width=True
        )

    if cancelled:
        st.session_state.pop("editing_schedule_id", None)
        st.rerun()

    if saved:
        try:
            updated = update_schedule(
                schedule.id,
                title=title,
                date=day.isoformat(),
                start=start.strftime("%H:%M"),
                end=end.strftime("%H:%M"),
                priority=priority,
                memo=memo,
            )
            conflicts = find_conflicts(updated, load_schedules())
            if conflicts:
                names = ", ".join(
                    f"{item.start} {item.title}" for item in conflicts
                )
                set_schedule_flash(
                    "warning",
                    f"수정했지만 기존 일정과 시간이 겹칩니다: {names}",
                )
            else:
                set_schedule_flash("success", "일정을 수정했습니다.")
            st.session_state.pop("editing_schedule_id", None)
            st.rerun()
        except ScheduleError as exc:
            st.error(str(exc), icon="⚠️")


def render_week_overview(all_schedules: list[Schedule], anchor: date) -> None:
    """선택한 날짜가 속한 주의 요약과 일별 일정을 보여 준다."""
    start_text, end_text = week_bounds(anchor.isoformat())
    items = schedules_in_range(all_schedules, start_text, end_text)
    stats = schedule_stats(items)

    with st.expander(
        f"🗓️ 주간 보기 · {format_date_label(start_text)} ~ "
        f"{format_date_label(end_text)}",
        expanded=False,
    ):
        cols = st.columns(5)
        cols[0].metric("일정", f"{stats.total}개")
        cols[1].metric("완료", f"{stats.done}개")
        cols[2].metric("취소", f"{stats.canceled}개")
        cols[3].metric("완료율", f"{stats.completion_rate}%")
        cols[4].metric("충돌", f"{stats.conflict_count}개")
        st.caption(
            f"이번 주 예정 시간 {format_minutes(stats.scheduled_minutes)} · "
            f"높음 {stats.priority_counts.get('높음', 0)}개 / "
            f"보통 {stats.priority_counts.get('보통', 0)}개 / "
            f"낮음 {stats.priority_counts.get('낮음', 0)}개"
        )
        st.divider()

        for day_text in week_dates(anchor.isoformat()):
            day_items = schedules_for_date(items, day_text)
            label = format_date_label(day_text)
            if not day_items:
                st.caption(f"• {label} — 일정 없음")
                continue

            done_count = sum(
                1
                for item in day_items
                if item.done and not item.canceled
            )
            st.markdown(
                f"• **{label}** — {len(day_items)}개 (완료 {done_count})"
            )
            for item in day_items:
                if item.canceled:
                    mark = "🚫"
                elif item.done:
                    mark = "✅"
                else:
                    mark = item.priority_emoji
                st.caption(f"　{mark} {item.time_range} · {item.title}")


def render_add_schedule_form(today: date) -> None:
    """일정 추가 폼."""
    with st.form("add_schedule_form", clear_on_submit=True):
        st.markdown("**일정 추가**")
        title = st.text_input(
            "일정 제목",
            placeholder="예: 알고리즘 과제, 팀 회의, 헬스장",
        )
        cols = st.columns(3)
        day = cols[0].date_input("날짜", value=today)
        start = cols[1].time_input("시작", value=time(9, 0))
        end = cols[2].time_input("종료", value=time(10, 0))
        priority = st.selectbox("우선순위", PRIORITIES, index=1)
        memo = st.text_input("메모 (선택)", placeholder="장소, 준비물 등")
        submitted = st.form_submit_button(
            "일정 추가", use_container_width=True, type="primary"
        )

    if submitted:
        try:
            schedule = add_schedule(
                day.isoformat(),
                start.strftime("%H:%M"),
                end.strftime("%H:%M"),
                title,
                priority=priority,
                memo=memo,
            )
            conflicts = find_conflicts(schedule, load_schedules())
            if conflicts:
                names = ", ".join(
                    f"{item.start} {item.title}" for item in conflicts
                )
                set_schedule_flash(
                    "warning",
                    f"일정을 추가했지만 기존 일정과 시간이 겹칩니다: {names}",
                )
            else:
                set_schedule_flash("success", "일정을 추가했습니다.")
            st.rerun()
        except ScheduleError as exc:
            st.error(str(exc), icon="⚠️")


def render_postpone_form(schedule: Schedule) -> None:
    """선택한 일정을 다른 날짜·시간으로 미루는 폼."""
    st.divider()
    st.markdown(f"**⏰ 언제로 연기할까요?** · {schedule.title}")
    next_day = date.fromisoformat(schedule.date) + timedelta(days=1)
    with st.form(f"postpone_form_{schedule.id}"):
        cols = st.columns(3)
        day = cols[0].date_input("연기할 날짜", value=next_day)
        start = cols[1].time_input(
            "시작", value=time.fromisoformat(schedule.start)
        )
        end = cols[2].time_input(
            "종료", value=time.fromisoformat(schedule.end)
        )
        st.caption(
            "원하는 날짜와 시간을 직접 고른 뒤 연기 저장을 누르세요. "
            "기본값은 하루 뒤 같은 시간입니다."
        )
        saved = st.form_submit_button(
            "연기 저장", use_container_width=True, type="primary"
        )
        cancelled = st.form_submit_button(
            "닫기", use_container_width=True
        )

    if cancelled:
        st.session_state.pop("postponing_schedule_id", None)
        st.rerun()

    if saved:
        try:
            updated = update_schedule(
                schedule.id,
                date=day.isoformat(),
                start=start.strftime("%H:%M"),
                end=end.strftime("%H:%M"),
            )
            conflicts = find_conflicts(updated, load_schedules())
            if conflicts:
                names = ", ".join(
                    f"{item.start} {item.title}" for item in conflicts
                )
                set_schedule_flash(
                    "warning",
                    f"연기했지만 기존 일정과 시간이 겹칩니다: {names}",
                )
            else:
                set_schedule_flash("success", "일정을 연기했습니다.")
            st.session_state.pop("postponing_schedule_id", None)
            st.rerun()
        except ScheduleError as exc:
            st.error(str(exc), icon="⚠️")


def render_journal_editor(
    date_text: str, journals: list
) -> None:
    """선택한 날짜의 기분과 하루 기록을 작성한다."""
    entry = next(
        (item for item in journals if item.date == date_text), None
    )
    st.markdown("#### 📝 하루 기록")
    flash = st.session_state.pop("journal_flash", None)
    if flash:
        st.success(flash, icon="✅")
    if entry and entry.updated_at:
        st.caption(
            f"마지막 저장: {entry.updated_at.replace('T', ' ')}"
        )

    choices = ["선택 안 함", *mood_options()]
    current = (
        mood_to_option(entry.mood) if entry and entry.mood else "선택 안 함"
    )
    index = choices.index(current) if current in choices else 0

    with st.form(f"journal_form_{date_text}"):
        mood_option = st.radio(
            "오늘 기분",
            choices,
            index=index,
            horizontal=True,
        )
        note = st.text_area(
            "오늘의 기록",
            value=entry.note if entry else "",
            height=140,
            placeholder=(
                "오늘 하루는 어땠나요? 기억하고 싶은 일을 적어 보세요."
            ),
        )
        saved = st.form_submit_button(
            "기록 저장", use_container_width=True, type="primary"
        )

    if saved:
        try:
            result = save_journal(
                date_text,
                mood=mood_from_option(mood_option),
                note=note,
            )
            st.session_state["journal_flash"] = (
                "하루 기록을 저장했습니다."
                if result
                else "하루 기록을 비웠습니다."
            )
            st.rerun()
        except JournalError as exc:
            st.error(str(exc), icon="⚠️")

    if entry is not None:
        if st.button(
            "기록 삭제",
            key=f"journal_delete_{date_text}",
            use_container_width=True,
        ):
            try:
                delete_journal(date_text)
                st.session_state["journal_flash"] = (
                    "하루 기록을 삭제했습니다."
                )
                st.rerun()
            except JournalError as exc:
                st.error(str(exc), icon="⚠️")


def render_month_calendar(
    all_schedules: list[Schedule], today: date
) -> None:
    """월간 달력과 선택한 날짜의 일정·하루 기록을 보여 준다."""
    try:
        journals = load_journals()
    except JournalError as exc:
        st.error(str(exc), icon="⚠️")
        journals = []
    moods = journal_moods(journals)

    anchor_text = (
        st.session_state.get("calendar_month")
        or today.replace(day=1).isoformat()
    )
    anchor = date.fromisoformat(anchor_text)

    prev_col, title_col, next_col, today_col = st.columns([1, 2.2, 1, 1])
    if prev_col.button("◀ 이전 달", use_container_width=True):
        st.session_state["calendar_month"] = shift_month(anchor_text, -1)
        st.rerun()
    title_col.markdown(
        f"<h4 style='text-align:center;margin:0;'>"
        f"{anchor.year}년 {anchor.month}월</h4>",
        unsafe_allow_html=True,
    )
    if next_col.button("다음 달 ▶", use_container_width=True):
        st.session_state["calendar_month"] = shift_month(anchor_text, 1)
        st.rerun()
    if today_col.button("이번 달", use_container_width=True):
        st.session_state["calendar_month"] = (
            today.replace(day=1).isoformat()
        )
        st.session_state["calendar_selected_date"] = today.isoformat()
        st.rerun()

    header_cols = st.columns(7)
    for col, label in zip(
        header_cols, ["월", "화", "수", "목", "금", "토", "일"]
    ):
        col.markdown(
            "<div style='text-align:center;color:#6b7280;"
            "font-size:0.8rem;font-weight:600;'>"
            f"{label}</div>",
            unsafe_allow_html=True,
        )

    selected_date = (
        st.session_state.get("calendar_selected_date")
        or today.isoformat()
    )
    if selected_date[:7] != anchor_text[:7]:
        selected_date = anchor_text

    for week in month_grid(anchor_text):
        week_cols = st.columns(7)
        for col, day_text in zip(week_cols, week):
            if day_text is None:
                col.markdown(
                    "<div style='height:64px;'></div>",
                    unsafe_allow_html=True,
                )
                continue

            day = date.fromisoformat(day_text)
            day_items = schedules_for_date(all_schedules, day_text)
            active_count = sum(
                1 for item in day_items if not item.canceled
            )
            mood = moods.get(day_text, "")
            is_today = day_text == today.isoformat()
            is_selected = day_text == selected_date

            label = str(day.day)
            if is_today:
                label += " •"
            if col.button(
                label,
                key=f"calendar_day_{day_text}",
                use_container_width=True,
                type="primary" if is_selected else "secondary",
            ):
                st.session_state["calendar_selected_date"] = day_text
                st.rerun()

            bits = []
            if active_count:
                bits.append(f"일정 {active_count}")
            if mood:
                bits.append(mood)
            col.caption(" · ".join(bits) if bits else " ")

    st.divider()
    st.markdown(f"#### {format_date_label(selected_date)}")
    day_items = schedules_for_date(all_schedules, selected_date)
    if not day_items:
        st.caption("이 날짜에 등록된 일정이 없습니다.")
    else:
        conflicts = conflict_ids(day_items)
        for schedule in day_items:
            info_col, postpone_col, cancel_col = st.columns(
                [0.62, 0.19, 0.19]
            )
            conflict_mark = "⚠️ " if schedule.id in conflicts else ""
            if schedule.canceled:
                mark = "🚫"
                title = f"~~{schedule.title}~~"
            elif schedule.done:
                mark = "✅"
                title = f"~~{schedule.title}~~"
            else:
                mark = schedule.priority_emoji
                title = f"**{schedule.title}**"
            info_col.markdown(
                f"{conflict_mark}{mark} {schedule.time_range} · {title}  \n"
                f"{schedule.priority_emoji} {schedule.priority}"
            )
            if schedule.canceled:
                info_col.caption("취소된 일정입니다. 삭제할 수 있어요.")
            elif schedule.memo:
                info_col.caption(schedule.memo)

            if postpone_col.button(
                "⏰ 연기",
                key=f"cal_postpone_{schedule.id}",
                use_container_width=True,
                disabled=schedule.canceled,
            ):
                st.session_state["postponing_schedule_id"] = schedule.id
                st.session_state.pop("editing_schedule_id", None)
                st.rerun()
            if cancel_col.button(
                "🗑️ 삭제",
                key=f"cal_delete_{schedule.id}",
                use_container_width=True,
            ):
                delete_schedule(schedule.id)
                st.session_state.pop("postponing_schedule_id", None)
                st.session_state.pop("editing_schedule_id", None)
                set_schedule_flash("success", "일정을 삭제했습니다.")
                st.rerun()

            if st.session_state.get("postponing_schedule_id") == schedule.id:
                render_postpone_form(schedule)
            elif st.session_state.get("editing_schedule_id") == schedule.id:
                render_edit_form(schedule)

        slots = free_slots(day_items, selected_date)
        if slots:
            st.caption(
                "빈 시간: "
                + " / ".join(f"{start}–{end}" for start, end in slots)
            )
        else:
            st.caption("이 날짜에는 빈 시간이 없습니다.")

    render_journal_editor(selected_date, journals)


def render_schedule_list(all_schedules: list[Schedule]) -> None:
    """날짜별 일정 목록과 주간 요약."""
    today = date.today()
    view_date = st.date_input(
        "일정 보기",
        value=today,
        key="schedule_view_date",
    )
    date_text = view_date.isoformat()

    items = schedules_for_date(all_schedules, date_text)
    st.markdown(f"**{format_date_label(date_text)} 일정**")
    if not items:
        st.info("이 날짜에 등록된 일정이 없습니다.")
    else:
        conflicts = conflict_ids(items)
        for schedule in items:
            (
                checkbox_col,
                info_col,
                postpone_col,
                cancel_col,
                more_col,
            ) = st.columns([0.06, 0.54, 0.14, 0.14, 0.12])
            checked = checkbox_col.checkbox(
                "완료",
                value=schedule.done,
                key=f"done_{schedule.id}",
                label_visibility="collapsed",
                disabled=schedule.canceled,
            )
            if checked != schedule.done:
                toggle_done(schedule.id)
                set_schedule_flash("success", "완료 상태를 저장했습니다.")
                st.rerun()

            conflict_mark = "⚠️ " if schedule.id in conflicts else ""
            if schedule.canceled or schedule.done:
                title_text = f"~~{schedule.title}~~"
            else:
                title_text = f"**{schedule.title}**"
            info_col.markdown(
                f"{conflict_mark}{title_text}  \n"
                f"{schedule.priority_emoji} {schedule.priority} · "
                f"{schedule.time_range}"
            )
            if schedule.canceled:
                info_col.caption("취소된 일정입니다. 삭제할 수 있어요.")
            elif schedule.memo:
                info_col.caption(schedule.memo)

            if postpone_col.button(
                "⏰ 연기",
                key=f"list_postpone_{schedule.id}",
                use_container_width=True,
                disabled=schedule.canceled,
            ):
                st.session_state["postponing_schedule_id"] = schedule.id
                st.session_state.pop("editing_schedule_id", None)
                st.rerun()
            if cancel_col.button(
                "🗑️ 삭제",
                key=f"list_delete_{schedule.id}",
                use_container_width=True,
            ):
                delete_schedule(schedule.id)
                st.session_state.pop("postponing_schedule_id", None)
                st.session_state.pop("editing_schedule_id", None)
                set_schedule_flash("success", "일정을 삭제했습니다.")
                st.rerun()

            with more_col.popover("⋯", use_container_width=True):
                if st.button(
                    "✏️ 수정",
                    key=f"edit_{schedule.id}",
                    use_container_width=True,
                ):
                    st.session_state["editing_schedule_id"] = schedule.id
                    st.session_state.pop("postponing_schedule_id", None)
                    st.rerun()
                if st.button(
                    "📝 하루 기록",
                    key=f"journal_{schedule.id}",
                    use_container_width=True,
                ):
                    st.session_state["calendar_month"] = (
                        date.fromisoformat(schedule.date)
                        .replace(day=1)
                        .isoformat()
                    )
                    st.session_state["calendar_selected_date"] = (
                        schedule.date
                    )
                    st.session_state["schedule_view_mode"] = "🗓️ 달력"
                    st.rerun()

            if st.session_state.get("postponing_schedule_id") == schedule.id:
                render_postpone_form(schedule)
            elif st.session_state.get("editing_schedule_id") == schedule.id:
                render_edit_form(schedule)

        slots = free_slots(items, date_text)
        if slots:
            st.caption(
                "빈 시간: "
                + " / ".join(f"{start}–{end}" for start, end in slots)
            )
        else:
            st.caption("이 날짜에는 빈 시간이 없습니다.")

    st.divider()
    render_week_overview(all_schedules, view_date)

    upcoming = [
        schedule
        for schedule in all_schedules
        if schedule.date > date_text
        and not schedule.done
        and not schedule.canceled
    ]
    if upcoming:
        with st.expander(f"다가오는 일정 {len(upcoming)}개"):
            for schedule in upcoming[:10]:
                st.markdown(
                    f"- {format_date_label(schedule.date)} "
                    f"{schedule.time_range} · {schedule.title}"
                )


def render_schedule_manager() -> None:
    """달력·목록에서 일정과 하루 기록을 관리하는 화면."""
    st.subheader("📅 내 일정")
    st.caption(
        "달력에서 한 달 일정을 한눈에 보고, 날짜를 눌러 하루 기록을 남겨 보세요."
    )

    flash = st.session_state.pop("schedule_flash", None)
    if flash:
        level, message = flash
        if level == "warning":
            st.warning(message, icon="⚠️")
        else:
            st.success(message, icon="✅")

    today = date.today()
    try:
        all_schedules = load_schedules()
    except ScheduleError as exc:
        st.error(str(exc), icon="⚠️")
        return

    with st.expander("➕ 일정 추가", expanded=not all_schedules):
        render_add_schedule_form(today)

    view = st.radio(
        "보기",
        ["🗓️ 달력", "📋 목록"],
        horizontal=True,
        key="schedule_view_mode",
        label_visibility="collapsed",
    )
    if view == "🗓️ 달력":
        render_month_calendar(all_schedules, today)
    else:
        render_schedule_list(all_schedules)


def render_sidebar() -> tuple[Provider, str, str]:
    with st.sidebar:
        st.title("🗓️ 하루")
        st.caption("개인 일정 관리 · 추천 AI 챗봇")
        st.divider()

        provider_ids = list(PROVIDERS)
        env_provider = get_provider(os.getenv("AI_PROVIDER"))
        default_index = provider_ids.index(env_provider.id)

        provider_id = st.selectbox(
            "AI 제공자",
            options=provider_ids,
            index=default_index,
            format_func=lambda pid: PROVIDERS[pid].label,
            help=(
                "Gemini와 Groq은 무료 API 키로 사용할 수 있습니다. "
                "OpenAI는 사용량에 따라 요금이 발생합니다."
            ),
        )
        provider = PROVIDERS[provider_id]
        st.caption(provider.description)

        api_key = st.text_input(
            provider.key_label,
            type="password",
            value=os.getenv(provider.key_env, ""),
            help="키는 서버에 저장되지 않고 현재 브라우저 세션에서만 사용됩니다.",
            key=f"api_key_{provider.id}",
        )

        env_model = os.getenv(provider.model_env, "").strip()
        default_model = resolve_model(provider, env_model)
        model_options = get_model_options(provider, default_model)
        selected_model = st.selectbox(
            "모델",
            options=model_options,
            index=model_options.index(default_model),
            accept_new_options=True,
            help=(
                "목록에 없는 모델은 직접 입력할 수 있습니다. "
                "모델을 찾을 수 없다는 오류가 나면 아래 버튼으로 "
                "실제 사용 가능한 모델을 불러오세요."
            ),
        )
        model = resolve_model(provider, selected_model)
        if env_model and env_model != default_model:
            st.caption(
                f"`{env_model}`은(는) 더 이상 제공되지 않아 "
                f"`{default_model}`(으)로 자동 변경했습니다."
            )

        load_models = st.button(
            "사용 가능한 모델 불러오기",
            use_container_width=True,
            disabled=not api_key,
            help="API 키로 해당 서비스의 실제 모델 목록을 조회합니다.",
        )
        if load_models:
            try:
                with st.spinner("모델 목록을 불러오는 중..."):
                    model_ids = list_models(api_key, provider.base_url)
                chat_models = filter_chat_models(model_ids)
                st.session_state[f"model_options_{provider.id}"] = chat_models
                st.toast(f"사용 가능한 모델 {len(chat_models)}개를 불러왔습니다.")
                st.rerun()
            except ChatbotError as exc:
                show_chatbot_error(exc)

        loaded_models = st.session_state.get(f"model_options_{provider.id}", [])
        if loaded_models:
            st.caption(f"불러온 모델 {len(loaded_models)}개를 목록에 추가했습니다.")

        if api_key:
            message = (
                "무료 API 키가 설정되었습니다."
                if provider.free
                else "API 키가 설정되었습니다."
            )
            st.success(message, icon="✅")
        else:
            st.warning(
                f"{provider.key_label}를 입력하면 대화를 시작할 수 있어요.",
                icon="🔑",
            )
            st.markdown(f"[{provider.key_label} 발급받기]({provider.signup_url})")

        st.divider()
        if st.button("새 대화 시작", use_container_width=True):
            reset_conversation()
            st.rerun()

        st.divider()
        render_today_summary()

        st.divider()
        st.markdown("**이런 걸 도와드려요**")
        st.markdown(
            "- 오늘 할 일 정리\n"
            "- 시간대별 활동 추천\n"
            "- 할 일 우선순위 정리\n"
            "- 공부·휴식 계획 세우기"
        )
        st.divider()
        st.caption(
            "AI 답변은 참고용입니다. 중요한 일정은 직접 한 번 더 확인해 주세요."
        )
    return provider, api_key, model


def render_setup_guide(provider: Provider) -> None:
    st.info(
        f"왼쪽 사이드바에 {provider.key_label}를 입력하면 대화를 시작할 수 있어요.",
        icon="🔑",
    )
    title = "처음 설정하는 방법 (무료)" if provider.free else "처음 설정하는 방법"
    with st.expander(title, expanded=True):
        free_note = " — 신용카드 등록이 필요 없습니다." if provider.free else ""
        st.markdown(
            f"1. [{provider.key_label} 발급]({provider.signup_url})에서 "
            f"API 키를 발급받습니다.{free_note}\n"
            f"2. 왼쪽 사이드바의 **{provider.key_label}** 칸에 키를 붙여 넣습니다.\n"
            "3. 아래 입력창에 오늘의 일정이나 고민을 적어 보세요.\n\n"
            f"매번 입력하지 않으려면 프로젝트 폴더의 `.env` 파일에 "
            f"`{provider.key_env}=...`를 저장하면 됩니다."
        )
        if provider.free:
            st.caption(
                "무료 한도를 넘으면 잠시 후 다시 시도하거나 "
                "다른 무료 제공자(Gemini ↔ Groq)로 바꿔 주세요."
            )


def render_chat(provider: Provider, api_key: str, model: str) -> None:
    """AI 상담 탭."""
    chatbot: ScheduleChatbot | None = None
    if api_key:
        try:
            chatbot = ensure_chatbot(provider, api_key, model)
        except (MissingAPIKeyError, ChatbotError) as exc:
            st.error(str(exc), icon="⚠️")
    else:
        render_setup_guide(provider)

    # 입력창보다 대화 이력을 먼저 그려서, 새 답변이 이력 아래에 쌓이게 한다.
    pending_prompt = st.session_state.pop("pending_prompt", None)

    if not st.session_state.messages and not pending_prompt:
        if chatbot is not None:
            st.markdown("#### 무엇을 도와드릴까요?")
            cols = st.columns(2)
            for index, example in enumerate(EXAMPLE_PROMPTS):
                with cols[index % 2]:
                    if st.button(
                        example,
                        key=f"example_{index}",
                        use_container_width=True,
                    ):
                        st.session_state.pending_prompt = example
                        st.rerun()
    else:
        for message in st.session_state.messages:
            render_message(message["role"], message["content"])

    if chatbot is not None and pending_prompt:
        handle_prompt(pending_prompt, chatbot)

    # 입력창은 항상 대화 이력 아래에 둔다. 제출 시 다음 실행에서 이력에 추가한다.
    prompt = st.chat_input(
        "오늘의 일정이나 고민을 적어 주세요",
        disabled=chatbot is None,
    )
    if prompt:
        st.session_state.pending_prompt = prompt
        st.rerun()


def main() -> None:
    init_session_state()
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    provider, api_key, model = render_sidebar()

    st.markdown(
        """
        <div class="hero">
            <h1>오늘을 가볍게, 하루</h1>
            <p>
                일정 고민을 말하면 AI가 우선순위와 활동을 정리해 드려요.<br>
                💬 AI 상담에서도 일정을 추가·삭제·연기할 수 있어요.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.pop("jump_to_schedule_tab", False):
        st.session_state["main_tabs"] = "📅 내 일정"

    chat_tab, schedule_tab = st.tabs(
        ["💬 AI 상담", "📅 내 일정"],
        default="💬 AI 상담",
        key="main_tabs",
        on_change="rerun",
    )
    with chat_tab:
        render_chat(provider, api_key, model)
    with schedule_tab:
        render_schedule_manager()

    st.markdown(
        '<p class="footer-note">하루 · 개인 일정 관리 및 추천 AI 챗봇</p>',
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
