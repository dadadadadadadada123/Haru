"""챗봇이 사용할 일정 도구.

AI가 함수 호출로 일정을 조회·추가·삭제할 수 있도록, ``schedules.py`` 의
순수 로직을 감싸 사용자에게 보여 줄 한국어 결과 문자열로 바꿔 준다.
Streamlit UI에 의존하지 않으므로 테스트에서 그대로 실행할 수 있다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from schedules import (
    Schedule,
    ScheduleError,
    add_schedule,
    delete_schedule,
    find_conflicts,
    load_schedules,
    postpone_schedule,
    schedules_for_date,
    set_canceled,
    sort_schedules,
)

MAX_LIST_ITEMS = 30


def _text(value: Any) -> str:
    """도구 인자를 안전하게 문자열로 바꾼다."""
    if value is None:
        return ""
    return str(value).strip()


def _matches_keyword(schedule: Schedule, keyword: str) -> bool:
    needle = keyword.casefold()
    return needle in schedule.title.casefold() or needle in schedule.memo.casefold()


class ScheduleToolbox:
    """AI 함수 호출을 실제 일정 저장소 작업으로 실행한다."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = path

    def execute(self, name: str, arguments: dict[str, Any] | None) -> str:
        """도구 이름과 인자로 작업을 실행하고 결과 설명을 반환한다."""
        args = arguments or {}
        try:
            if name == "list_schedules":
                return self._list(args)
            if name == "add_schedule":
                return self._add(args)
            if name == "delete_schedule":
                return self._delete(args)
            if name == "cancel_schedule":
                return self._cancel(args)
            if name == "postpone_schedule":
                return self._postpone(args)
            return f"알 수 없는 도구입니다: {name}"
        except ScheduleError as exc:
            return f"오류: {exc}"

    def _list(self, args: dict[str, Any]) -> str:
        date_text = _text(args.get("date"))
        keyword = _text(args.get("keyword"))

        try:
            schedules = load_schedules(self.path)
        except ScheduleError as exc:
            return f"일정을 불러오지 못했습니다: {exc}"

        items = schedules
        if date_text:
            try:
                items = schedules_for_date(items, date_text)
            except ScheduleError as exc:
                return f"날짜를 확인해 주세요: {exc}"
        if keyword:
            items = [
                item for item in items if _matches_keyword(item, keyword)
            ]
        items = sort_schedules(items)

        if not items:
            return "조건에 맞는 일정이 없습니다."

        lines = [f"일정 {len(items)}개"]
        for schedule in items[:MAX_LIST_ITEMS]:
            if schedule.canceled:
                status = "취소"
            else:
                status = "완료" if schedule.done else "미완료"
            lines.append(
                f"- id={schedule.id} | {schedule.date} "
                f"{schedule.start}~{schedule.end} | {schedule.title} | "
                f"우선순위 {schedule.priority} | {status}"
            )
        if len(items) > MAX_LIST_ITEMS:
            lines.append(f"외 {len(items) - MAX_LIST_ITEMS}개")
        return "\n".join(lines)

    def _add(self, args: dict[str, Any]) -> str:
        date_text = _text(args.get("date"))
        start = _text(args.get("start"))
        end = _text(args.get("end"))
        title = _text(args.get("title"))
        priority = _text(args.get("priority")) or "보통"
        memo = _text(args.get("memo"))

        missing = [
            label
            for label, value in (
                ("날짜", date_text),
                ("시작 시간", start),
                ("종료 시간", end),
                ("제목", title),
            )
            if not value
        ]
        if missing:
            return (
                "일정을 추가하려면 다음 정보가 필요합니다: "
                + ", ".join(missing)
            )

        created = add_schedule(
            date_text,
            start,
            end,
            title,
            priority=priority,
            memo=memo,
            path=self.path,
        )
        conflicts = find_conflicts(created, load_schedules(self.path))
        summary = (
            f"일정을 추가했습니다. id={created.id} | {created.date} "
            f"{created.time_range} | {created.title} | "
            f"우선순위 {created.priority}"
        )
        if conflicts:
            names = ", ".join(
                f"{item.start} {item.title}" for item in conflicts
            )
            summary += f"\n⚠️ 시간이 겹치는 일정: {names}"
        return summary

    def _resolve_target(
        self, args: dict[str, Any]
    ) -> tuple[list[Schedule], str]:
        """id 또는 제목으로 대상 일정을 찾는다.

        작은 모델은 12자리 id를 정확히 넘기지 못하거나 제목을 그대로
        넘기는 경우가 많다. id가 맞지 않으면 id 접두사와 제목으로도
        찾아 삭제·취소·연기가 실제로 실행되도록 한다.

        반환값은 (후보 목록, 안내 문구)이다. 안내 문구가 비어 있지
        않으면 후보가 없거나 모호한 경우다.
        """
        raw_id = _text(args.get("id"))
        raw_title = _text(args.get("title")) or _text(args.get("keyword"))
        needle = (raw_title or raw_id).casefold()

        try:
            schedules = load_schedules(self.path)
        except ScheduleError as exc:
            return [], f"일정을 불러오지 못했습니다: {exc}"

        if not needle:
            return (
                [],
                "삭제·취소·연기할 일정의 id나 제목이 필요합니다. "
                "list_schedules로 일정을 조회해 확인하세요.",
            )

        if raw_id:
            exact = next(
                (item for item in schedules if item.id == raw_id), None
            )
            if exact is not None:
                return [exact], ""
            prefix = [
                item for item in schedules if item.id.startswith(raw_id)
            ]
            if len(prefix) == 1:
                return prefix, ""

        # 제목(또는 id 자리에 들어온 제목)으로 찾는다.
        by_title = [
            item
            for item in schedules
            if needle in item.title.casefold()
            or item.title.casefold() in needle
        ]
        exact_title = [
            item for item in by_title if item.title.casefold() == needle
        ]
        candidates = exact_title or by_title

        if not candidates:
            return [], f"'{raw_title or raw_id}'에 해당하는 일정을 찾지 못했습니다."
        if len(candidates) > 1:
            lines = "여러 일정이 찾아졌습니다. id를 지정해 주세요:"
            for item in candidates:
                lines += (
                    f"\n- id={item.id} | {item.date} {item.time_range} | "
                    f"{item.title}"
                )
            return [], lines
        return candidates, ""

    def _delete(self, args: dict[str, Any]) -> str:
        targets, message = self._resolve_target(args)
        if message:
            return message

        schedule = targets[0]
        if delete_schedule(schedule.id, path=self.path):
            return (
                f"일정을 삭제했습니다. id={schedule.id} | {schedule.date} "
                f"{schedule.time_range} | {schedule.title}"
            )
        return f"id={schedule.id}인 일정을 찾지 못했습니다."

    def _cancel(self, args: dict[str, Any]) -> str:
        targets, message = self._resolve_target(args)
        if message:
            return message

        canceled = set_canceled(
            targets[0].id, canceled=True, path=self.path
        )
        return (
            f"일정을 취소했습니다. id={canceled.id} | "
            f"{canceled.date} {canceled.time_range} | {canceled.title}"
        )

    def _postpone(self, args: dict[str, Any]) -> str:
        raw_days = args.get("days", 1)
        try:
            days = int(raw_days)
        except (TypeError, ValueError):
            return "연기 일수는 정수로 입력해 주세요. (예: 1)"

        targets, message = self._resolve_target(args)
        if message:
            return message

        postponed = postpone_schedule(
            targets[0].id, days=days, path=self.path
        )
        conflicts = find_conflicts(
            postponed, load_schedules(self.path)
        )
        summary = (
            f"일정을 {days}일 연기했습니다. id={postponed.id} | "
            f"{postponed.date} {postponed.time_range} | {postponed.title}"
        )
        if conflicts:
            names = ", ".join(
                f"{item.start} {item.title}" for item in conflicts
            )
            summary += f"\n⚠️ 연기한 날짜에 시간이 겹치는 일정: {names}"
        return summary
