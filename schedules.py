"""일정 저장·조회, 충돌 감지, 빈 시간 계산 로직.

Streamlit UI와 분리된 순수 Python 모듈입니다. 일정은 프로젝트 폴더의
``data/schedules.json`` 에 저장되며, ``HARU_DATA_FILE`` 환경 변수로
저장 위치를 바꿀 수 있습니다.
"""

from __future__ import annotations

import calendar
import json
import os
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

PRIORITIES = ("높음", "보통", "낮음")
PRIORITY_EMOJI = {"높음": "🔴", "보통": "🟡", "낮음": "🟢"}
_PRIORITY_ORDER = {"높음": 0, "보통": 1, "낮음": 2}
WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")
MIN_FREE_MINUTES = 30


class ScheduleError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 일정 오류."""


@dataclass(frozen=True)
class Schedule:
    """저장된 일정 한 건."""

    id: str
    date: str  # YYYY-MM-DD
    start: str  # HH:MM
    end: str  # HH:MM
    title: str
    priority: str = "보통"
    done: bool = False
    canceled: bool = False
    memo: str = ""

    @property
    def time_range(self) -> str:
        return f"{self.start}~{self.end}"

    @property
    def priority_emoji(self) -> str:
        return PRIORITY_EMOJI.get(self.priority, "🟡")


def default_data_file() -> Path:
    """일정 JSON 파일의 기본 경로."""
    custom = os.getenv("HARU_DATA_FILE", "").strip()
    if custom:
        return Path(custom)
    return Path(__file__).resolve().parent / "data" / "schedules.json"


def _parse_time(value: str) -> datetime:
    text = (value or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ScheduleError("시간은 HH:MM 형식으로 입력해 주세요. (예: 09:30)")


def _normalize_time(value: str) -> str:
    return _parse_time(value).strftime("%H:%M")


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError as exc:
        raise ScheduleError("날짜는 YYYY-MM-DD 형식이어야 합니다.") from exc


def _validate(date_text: str, start: str, end: str) -> tuple[str, str, str]:
    day = _parse_date(date_text).isoformat()
    start_time = _parse_time(start)
    end_time = _parse_time(end)
    if end_time <= start_time:
        raise ScheduleError("종료 시간은 시작 시간보다 늦어야 합니다.")
    return day, start_time.strftime("%H:%M"), end_time.strftime("%H:%M")


def _normalize_priority(priority: str | None) -> str:
    return priority if priority in PRIORITIES else "보통"


def load_schedules(path: str | Path | None = None) -> list[Schedule]:
    """저장된 일정을 불러온다. 파일이 없으면 빈 목록을 반환한다."""
    file = Path(path) if path else default_data_file()
    if not file.exists():
        return []

    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScheduleError(
            f"일정 파일을 읽지 못했습니다: {file}"
        ) from exc

    if not isinstance(raw, list):
        raise ScheduleError("일정 파일 형식이 올바르지 않습니다.")

    schedules: list[Schedule] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        try:
            day, start, end = _validate(
                str(row["date"]), str(row["start"]), str(row["end"])
            )
            title = str(row["title"]).strip()
            if not title:
                continue
            schedules.append(
                Schedule(
                    id=str(row.get("id") or uuid.uuid4().hex[:12]),
                    date=day,
                    start=start,
                    end=end,
                    title=title,
                    priority=_normalize_priority(row.get("priority")),
                    done=bool(row.get("done", False)),
                    canceled=bool(row.get("canceled", False)),
                    memo=str(row.get("memo") or ""),
                )
            )
        except (KeyError, ScheduleError):
            # 손상된 항목은 건너뛰고 나머지 일정은 살린다.
            continue
    return sort_schedules(schedules)


def save_schedules(
    schedules: list[Schedule], path: str | Path | None = None
) -> None:
    """일정 목록을 JSON 파일에 안전하게 저장한다."""
    file = Path(path) if path else default_data_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(file.suffix + ".tmp")
    payload = [asdict(schedule) for schedule in schedules]
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp, file)


def add_schedule(
    date_text: str,
    start: str,
    end: str,
    title: str,
    priority: str = "보통",
    memo: str = "",
    path: str | Path | None = None,
) -> Schedule:
    """새 일정을 추가하고 저장한다."""
    day, start_text, end_text = _validate(date_text, start, end)
    clean_title = (title or "").strip()
    if not clean_title:
        raise ScheduleError("일정 제목을 입력해 주세요.")

    schedule = Schedule(
        id=uuid.uuid4().hex[:12],
        date=day,
        start=start_text,
        end=end_text,
        title=clean_title,
        priority=_normalize_priority(priority),
        memo=(memo or "").strip(),
    )
    schedules = load_schedules(path)
    schedules.append(schedule)
    save_schedules(sort_schedules(schedules), path)
    return schedule


def update_schedule(
    schedule_id: str,
    path: str | Path | None = None,
    **changes,
) -> Schedule:
    """일정의 일부 필드를 바꾼다."""
    schedules = load_schedules(path)
    for index, current in enumerate(schedules):
        if current.id != schedule_id:
            continue

        merged = replace(
            current,
            title=str(changes.get("title", current.title)).strip(),
            priority=_normalize_priority(
                changes.get("priority", current.priority)
            ),
            done=bool(changes.get("done", current.done)),
            canceled=bool(changes.get("canceled", current.canceled)),
            memo=str(changes.get("memo", current.memo)).strip(),
        )
        day, start, end = _validate(
            str(changes.get("date", current.date)),
            str(changes.get("start", current.start)),
            str(changes.get("end", current.end)),
        )
        merged = replace(merged, date=day, start=start, end=end)
        if not merged.title:
            raise ScheduleError("일정 제목을 입력해 주세요.")

        schedules[index] = merged
        save_schedules(sort_schedules(schedules), path)
        return merged
    raise ScheduleError("수정할 일정을 찾지 못했습니다.")


def delete_schedule(
    schedule_id: str, path: str | Path | None = None
) -> bool:
    """일정을 삭제한다. 실제로 지웠으면 True를 반환한다."""
    schedules = load_schedules(path)
    remaining = [s for s in schedules if s.id != schedule_id]
    if len(remaining) == len(schedules):
        return False
    save_schedules(remaining, path)
    return True


def toggle_done(
    schedule_id: str, path: str | Path | None = None
) -> Schedule:
    """일정의 완료 상태를 반전한다."""
    schedules = load_schedules(path)
    for current in schedules:
        if current.id == schedule_id:
            return update_schedule(schedule_id, path=path, done=not current.done)
    raise ScheduleError("일정을 찾지 못했습니다.")


def set_canceled(
    schedule_id: str,
    canceled: bool = True,
    path: str | Path | None = None,
) -> Schedule:
    """일정을 취소하거나 취소에서 복원한다."""
    return update_schedule(schedule_id, path=path, canceled=canceled)


def toggle_canceled(
    schedule_id: str, path: str | Path | None = None
) -> Schedule:
    """일정의 취소 상태를 반전한다."""
    schedules = load_schedules(path)
    for current in schedules:
        if current.id == schedule_id:
            return set_canceled(
                schedule_id,
                canceled=not current.canceled,
                path=path,
            )
    raise ScheduleError("일정을 찾지 못했습니다.")


def postpone_schedule(
    schedule_id: str,
    days: int = 1,
    path: str | Path | None = None,
) -> Schedule:
    """일정 날짜를 days만큼 미룬다. 시간은 그대로 유지한다."""
    if not isinstance(days, int) or isinstance(days, bool):
        raise ScheduleError("연기 일수는 정수로 입력해 주세요.")
    if days == 0:
        raise ScheduleError("연기 일수는 0이 될 수 없습니다.")

    schedules = load_schedules(path)
    for current in schedules:
        if current.id == schedule_id:
            new_day = _parse_date(current.date) + timedelta(days=days)
            return update_schedule(
                schedule_id,
                path=path,
                date=new_day.isoformat(),
            )
    raise ScheduleError("일정을 찾지 못했습니다.")


def sort_schedules(schedules: list[Schedule]) -> list[Schedule]:
    """날짜 → 시작 시간 → 우선순위 순으로 정렬한다."""
    return sorted(
        schedules,
        key=lambda s: (
            s.date,
            s.start,
            _PRIORITY_ORDER.get(s.priority, 1),
            s.title,
        ),
    )


def schedules_for_date(
    schedules: list[Schedule], date_text: str
) -> list[Schedule]:
    """특정 날짜의 일정만 골라 정렬한다."""
    return sort_schedules([s for s in schedules if s.date == date_text])


def week_bounds(date_text: str) -> tuple[str, str]:
    """해당 날짜가 속한 주(월~일)의 시작일과 종료일을 반환한다."""
    day = _parse_date(date_text)
    start = day - timedelta(days=day.weekday())
    end = start + timedelta(days=6)
    return start.isoformat(), end.isoformat()


def week_dates(date_text: str) -> list[str]:
    """해당 날짜가 속한 주의 월~일 날짜 7개를 반환한다."""
    start_text, _ = week_bounds(date_text)
    start = _parse_date(start_text)
    return [(start + timedelta(days=offset)).isoformat() for offset in range(7)]


def month_bounds(date_text: str) -> tuple[str, str]:
    """해당 날짜가 속한 달의 첫날과 마지막 날을 반환한다."""
    day = _parse_date(date_text)
    first = day.replace(day=1)
    last = day.replace(
        day=calendar.monthrange(day.year, day.month)[1]
    )
    return first.isoformat(), last.isoformat()


def month_dates(date_text: str) -> list[str]:
    """해당 날짜가 속한 달의 모든 날짜를 반환한다."""
    first_text, last_text = month_bounds(date_text)
    first = _parse_date(first_text)
    last = _parse_date(last_text)
    count = (last - first).days + 1
    return [(first + timedelta(days=offset)).isoformat() for offset in range(count)]


def month_grid(date_text: str) -> list[list[str | None]]:
    """월~일 7칸 기준 달력 격자를 만든다. 빈 칸은 None."""
    first_text, _ = month_bounds(date_text)
    first = _parse_date(first_text)
    days = month_dates(first_text)

    cells: list[str | None] = [None] * first.weekday()
    cells.extend(days)
    while len(cells) % 7:
        cells.append(None)
    return [cells[index : index + 7] for index in range(0, len(cells), 7)]


def shift_month(date_text: str, months: int) -> str:
    """해당 날짜를 months개월 만큼 이동한다. 일자는 말일로 맞춘다."""
    day = _parse_date(date_text)
    month_index = day.year * 12 + (day.month - 1) + months
    year, month_zero = divmod(month_index, 12)
    month = month_zero + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day)).isoformat()


def schedules_in_range(
    schedules: list[Schedule], start_text: str, end_text: str
) -> list[Schedule]:
    """시작일과 종료일 사이(양 끝 포함)의 일정을 정렬해 반환한다."""
    start = _parse_date(start_text).isoformat()
    end = _parse_date(end_text).isoformat()
    return sort_schedules(
        [s for s in schedules if start <= s.date <= end]
    )


def scheduled_minutes(schedules: list[Schedule]) -> int:
    """취소되지 않은 일정들의 예정 시간을 분 단위로 합산한다."""
    total = 0
    for schedule in schedules:
        if schedule.canceled:
            continue
        delta = _parse_time(schedule.end) - _parse_time(schedule.start)
        total += int(delta.total_seconds() // 60)
    return total


@dataclass(frozen=True)
class ScheduleStats:
    """일정 묶음의 요약 통계."""

    total: int
    done: int
    canceled: int
    scheduled_minutes: int
    conflict_count: int
    priority_counts: dict[str, int]

    @property
    def completion_rate(self) -> int:
        """취소를 제외한 일정의 완료율(%). 일정이 없으면 0."""
        active = self.total - self.canceled
        if active <= 0:
            return 0
        return round(self.done / active * 100)


def schedule_stats(
    schedules: list[Schedule],
    start_text: str | None = None,
    end_text: str | None = None,
) -> ScheduleStats:
    """일정 묶음의 개수·완료·예정 시간·충돌·우선순위 통계를 계산한다.

    start_text와 end_text를 모두 넘기면 해당 기간의 일정만 계산한다.
    """
    items = schedules
    if start_text and end_text:
        items = schedules_in_range(schedules, start_text, end_text)

    priority_counts = {priority: 0 for priority in PRIORITIES}
    for schedule in items:
        priority_counts[schedule.priority] = (
            priority_counts.get(schedule.priority, 0) + 1
        )

    return ScheduleStats(
        total=len(items),
        done=sum(
            1
            for schedule in items
            if schedule.done and not schedule.canceled
        ),
        canceled=sum(1 for schedule in items if schedule.canceled),
        scheduled_minutes=scheduled_minutes(items),
        conflict_count=len(conflict_ids(items)),
        priority_counts=priority_counts,
    )


def overlaps(first: Schedule, second: Schedule) -> bool:
    """두 일정의 시간이 겹치는지 확인한다."""
    return (
        first.date == second.date
        and first.id != second.id
        and not first.canceled
        and not second.canceled
        and first.start < second.end
        and second.start < first.end
    )


def find_conflicts(
    target: Schedule, schedules: list[Schedule]
) -> list[Schedule]:
    """대상 일정과 시간이 겹치는 다른 일정을 반환한다."""
    return [s for s in schedules if overlaps(target, s)]


def conflict_ids(schedules: list[Schedule]) -> set[str]:
    """충돌에 연루된 일정 ID 집합."""
    ids: set[str] = set()
    for index, current in enumerate(schedules):
        for other in schedules[index + 1 :]:
            if overlaps(current, other):
                ids.add(current.id)
                ids.add(other.id)
    return ids


def free_slots(
    schedules: list[Schedule],
    date_text: str,
    day_start: str = "08:00",
    day_end: str = "23:00",
    min_minutes: int = MIN_FREE_MINUTES,
) -> list[tuple[str, str]]:
    """해당 날짜의 빈 시간대를 계산한다."""
    start_dt = _parse_time(day_start)
    end_dt = _parse_time(day_end)
    if end_dt <= start_dt:
        return []

    intervals: list[tuple[datetime, datetime]] = []
    for schedule in schedules_for_date(schedules, date_text):
        if schedule.canceled:
            continue
        item_start = max(_parse_time(schedule.start), start_dt)
        item_end = min(_parse_time(schedule.end), end_dt)
        if item_start < item_end:
            intervals.append((item_start, item_end))
    intervals.sort()

    merged: list[tuple[datetime, datetime]] = []
    for item_start, item_end in intervals:
        if merged and item_start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], item_end))
        else:
            merged.append((item_start, item_end))

    slots: list[tuple[str, str]] = []
    cursor = start_dt
    for item_start, item_end in merged:
        if (item_start - cursor) >= timedelta(minutes=min_minutes):
            slots.append((cursor.strftime("%H:%M"), item_start.strftime("%H:%M")))
        cursor = max(cursor, item_end)
    if (end_dt - cursor) >= timedelta(minutes=min_minutes):
        slots.append((cursor.strftime("%H:%M"), end_dt.strftime("%H:%M")))
    return slots


def format_date_label(date_text: str) -> str:
    """2026-11-12 → 11/12 (목)."""
    day = _parse_date(date_text)
    return f"{day.month}/{day.day} ({WEEKDAYS[day.weekday()]})"


def format_minutes(minutes: int) -> str:
    """125 → '2시간 5분'."""
    hours, remainder = divmod(max(int(minutes), 0), 60)
    if hours and remainder:
        return f"{hours}시간 {remainder}분"
    if hours:
        return f"{hours}시간"
    return f"{remainder}분"


def build_schedule_context(
    schedules: list[Schedule],
    now: datetime | None = None,
    days: int = 7,
) -> str:
    """AI에게 전달할 저장 일정 요약을 만든다."""
    now = now or datetime.now()
    today = now.date()
    limit = today + timedelta(days=days)

    upcoming: list[Schedule] = []
    overdue: list[Schedule] = []
    for schedule in schedules:
        try:
            day = _parse_date(schedule.date)
        except ScheduleError:
            continue
        if today <= day <= limit:
            upcoming.append(schedule)
        elif day < today and not schedule.done and not schedule.canceled:
            overdue.append(schedule)

    today_text = (
        f"오늘은 {today.year}년 {today.month}월 {today.day}일 "
        f"({WEEKDAYS[today.weekday()]}요일)입니다."
    )
    if not upcoming and not overdue:
        return f"{today_text}\n저장된 일정이 없습니다."

    lines = [today_text, "", "[저장된 일정]"]
    current_date = ""
    for schedule in sort_schedules(upcoming)[:30]:
        if schedule.date != current_date:
            current_date = schedule.date
            lines.append(f"{format_date_label(current_date)}")
        if schedule.canceled:
            status = "취소"
        else:
            status = "완료" if schedule.done else "미완료"
        lines.append(
            f"- {schedule.start}~{schedule.end} | {schedule.title} | "
            f"우선순위 {schedule.priority} | {status}"
        )
        if schedule.memo:
            lines.append(f"  메모: {schedule.memo}")

    slots = free_slots(schedules, today.isoformat())
    if slots:
        lines.append("")
        lines.append(
            "오늘의 빈 시간: "
            + ", ".join(f"{start}~{end}" for start, end in slots)
        )

    if overdue:
        lines.append("")
        lines.append("[지난 미완료 일정]")
        for schedule in sort_schedules(overdue)[:5]:
            lines.append(
                f"- {format_date_label(schedule.date)} "
                f"{schedule.start}~{schedule.end} | {schedule.title}"
            )

    return "\n".join(lines)
