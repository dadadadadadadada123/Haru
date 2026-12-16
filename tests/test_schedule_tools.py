"""schedule_tools.py 챗봇 일정 도구 테스트."""

from __future__ import annotations

from schedule_tools import ScheduleToolbox
from schedules import load_schedules


def test_toolbox_add_list_cancel_postpone_delete(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)

    added = toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "팀 회의",
            "priority": "높음",
        },
    )
    assert "일정을 추가했습니다" in added

    items = load_schedules(path)
    assert len(items) == 1
    schedule_id = items[0].id

    listing = toolbox.execute("list_schedules", {})
    assert schedule_id in listing
    assert "팀 회의" in listing
    assert "미완료" in listing

    canceled = toolbox.execute("cancel_schedule", {"id": schedule_id})
    assert "일정을 취소했습니다" in canceled
    assert load_schedules(path)[0].canceled is True

    listing = toolbox.execute(
        "list_schedules", {"date": "2026-11-12"}
    )
    assert "취소" in listing

    postponed = toolbox.execute(
        "postpone_schedule", {"id": schedule_id, "days": 2}
    )
    assert "2일 연기했습니다" in postponed
    assert load_schedules(path)[0].date == "2026-11-14"

    deleted = toolbox.execute("delete_schedule", {"id": schedule_id})
    assert "일정을 삭제했습니다" in deleted
    assert load_schedules(path) == []


def test_toolbox_filters_by_date_and_keyword(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "알고리즘 과제",
        },
    )
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-13",
            "start": "09:00",
            "end": "10:00",
            "title": "팀 회의",
        },
    )

    by_date = toolbox.execute(
        "list_schedules", {"date": "2026-11-12"}
    )
    assert "알고리즘 과제" in by_date
    assert "팀 회의" not in by_date

    by_keyword = toolbox.execute(
        "list_schedules", {"keyword": "회의"}
    )
    assert "팀 회의" in by_keyword
    assert "알고리즘 과제" not in by_keyword


def test_toolbox_reports_missing_arguments(tmp_path):
    toolbox = ScheduleToolbox(tmp_path / "schedules.json")

    assert "필요" in toolbox.execute("add_schedule", {})
    assert "id" in toolbox.execute("delete_schedule", {})
    assert "id" in toolbox.execute("cancel_schedule", {})
    assert "id" in toolbox.execute("postpone_schedule", {})
    assert "정수" in toolbox.execute(
        "postpone_schedule", {"id": "x", "days": "하루"}
    )
    assert "알 수 없는" in toolbox.execute("unknown_tool", {})


def test_toolbox_delete_by_title(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "운동",
        },
    )

    result = toolbox.execute("delete_schedule", {"title": "운동"})

    assert "일정을 삭제했습니다" in result
    assert load_schedules(path) == []


def test_toolbox_cancel_by_title(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "치과 예약",
        },
    )

    result = toolbox.execute("cancel_schedule", {"title": "치과"})

    assert "일정을 취소했습니다" in result
    assert load_schedules(path)[0].canceled is True


def test_toolbox_postpone_by_title(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "팀 회의",
        },
    )

    result = toolbox.execute(
        "postpone_schedule", {"title": "팀 회의", "days": 3}
    )

    assert "3일 연기했습니다" in result
    assert load_schedules(path)[0].date == "2026-11-15"


def test_toolbox_ambiguous_title_returns_candidates(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "운동",
        },
    )
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-13",
            "start": "09:00",
            "end": "10:00",
            "title": "운동",
        },
    )

    result = toolbox.execute("delete_schedule", {"title": "운동"})

    assert "여러 일정" in result
    assert len(load_schedules(path)) == 2
    for item in load_schedules(path):
        assert item.id in result


def test_toolbox_resolves_id_prefix(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "약속",
        },
    )
    schedule_id = load_schedules(path)[0].id

    result = toolbox.execute(
        "delete_schedule", {"id": schedule_id[:6]}
    )

    assert "일정을 삭제했습니다" in result
    assert load_schedules(path) == []


def test_toolbox_warns_about_conflicts(tmp_path):
    path = tmp_path / "schedules.json"
    toolbox = ScheduleToolbox(path)
    toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:00",
            "end": "10:00",
            "title": "회의",
        },
    )

    result = toolbox.execute(
        "add_schedule",
        {
            "date": "2026-11-12",
            "start": "09:30",
            "end": "10:30",
            "title": "수업",
        },
    )

    assert "시간이 겹치는 일정" in result
    assert "회의" in result
