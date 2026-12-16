"""schedules.py 일정 저장·충돌 감지 테스트."""

from __future__ import annotations

from datetime import datetime

import pytest

from schedules import (
    ScheduleError,
    add_schedule,
    build_schedule_context,
    conflict_ids,
    delete_schedule,
    find_conflicts,
    format_minutes,
    free_slots,
    load_schedules,
    month_bounds,
    month_dates,
    month_grid,
    postpone_schedule,
    save_schedules,
    schedule_stats,
    scheduled_minutes,
    schedules_for_date,
    schedules_in_range,
    set_canceled,
    shift_month,
    sort_schedules,
    toggle_canceled,
    toggle_done,
    update_schedule,
    week_bounds,
    week_dates,
)


def make_schedule(path, **kwargs):
    defaults = {
        "date_text": "2026-11-12",
        "start": "09:00",
        "end": "10:00",
        "title": "강의",
    }
    defaults.update(kwargs)
    return add_schedule(
        defaults["date_text"],
        defaults["start"],
        defaults["end"],
        defaults["title"],
        priority=defaults.get("priority", "보통"),
        memo=defaults.get("memo", ""),
        path=path,
    )


def test_add_and_load_schedule(tmp_path):
    path = tmp_path / "schedules.json"

    created = make_schedule(path, title="알고리즘 과제", priority="높음", memo="3장")

    loaded = load_schedules(path)
    assert len(loaded) == 1
    assert loaded[0].id == created.id
    assert loaded[0].title == "알고리즘 과제"
    assert loaded[0].priority == "높음"
    assert loaded[0].memo == "3장"
    assert loaded[0].time_range == "09:00~10:00"


def test_missing_file_returns_empty_list(tmp_path):
    assert load_schedules(tmp_path / "none.json") == []


def test_times_are_normalized(tmp_path):
    path = tmp_path / "schedules.json"

    schedule = make_schedule(path, start="9:05", end="10:30")

    assert schedule.start == "09:05"
    assert schedule.end == "10:30"


def test_invalid_time_range_raises(tmp_path):
    path = tmp_path / "schedules.json"

    with pytest.raises(ScheduleError):
        make_schedule(path, start="10:00", end="10:00")

    with pytest.raises(ScheduleError):
        make_schedule(path, start="11:00", end="10:00")


def test_empty_title_raises(tmp_path):
    path = tmp_path / "schedules.json"

    with pytest.raises(ScheduleError):
        make_schedule(path, title="   ")


def test_update_toggle_and_delete(tmp_path):
    path = tmp_path / "schedules.json"
    schedule = make_schedule(path)

    toggled = toggle_done(schedule.id, path=path)
    assert toggled.done is True

    updated = update_schedule(
        schedule.id, path=path, title="수정된 일정", priority="낮음"
    )
    assert updated.title == "수정된 일정"
    assert updated.priority == "낮음"
    assert updated.done is True

    assert delete_schedule(schedule.id, path=path) is True
    assert load_schedules(path) == []
    assert delete_schedule(schedule.id, path=path) is False


def test_find_conflicts_only_for_overlapping_times(tmp_path):
    path = tmp_path / "schedules.json"
    first = make_schedule(path, start="09:00", end="10:00", title="회의")
    second = make_schedule(path, start="09:30", end="10:30", title="수업")
    third = make_schedule(path, start="10:30", end="11:30", title="점심")

    first_conflicts = find_conflicts(first, load_schedules(path))
    assert [item.id for item in first_conflicts] == [second.id]

    third_conflicts = find_conflicts(third, load_schedules(path))
    assert third_conflicts == []

    assert conflict_ids(load_schedules(path)) == {first.id, second.id}


def test_conflicts_on_other_dates_are_ignored(tmp_path):
    path = tmp_path / "schedules.json"
    first = make_schedule(path, date_text="2026-11-12", start="09:00", end="10:00")
    second = make_schedule(path, date_text="2026-11-13", start="09:00", end="10:00")

    assert find_conflicts(first, load_schedules(path)) == []
    assert conflict_ids(load_schedules(path)) == set()
    assert second.id != first.id


def test_sorting_and_date_filter(tmp_path):
    path = tmp_path / "schedules.json"
    late = make_schedule(path, date_text="2026-11-12", start="18:00", end="19:00", title="저녁")
    early = make_schedule(path, date_text="2026-11-12", start="08:00", end="09:00", title="아침")
    tomorrow = make_schedule(path, date_text="2026-11-13", start="09:00", end="10:00", title="내일")

    ordered = sort_schedules(load_schedules(path))
    assert [item.id for item in ordered] == [early.id, late.id, tomorrow.id]

    todays = schedules_for_date(load_schedules(path), "2026-11-12")
    assert [item.id for item in todays] == [early.id, late.id]


def test_free_slots_are_calculated_between_schedules(tmp_path):
    path = tmp_path / "schedules.json"
    make_schedule(path, start="09:00", end="10:00")
    make_schedule(path, start="12:00", end="13:00")

    slots = free_slots(
        load_schedules(path),
        "2026-11-12",
        day_start="08:00",
        day_end="15:00",
    )

    assert slots == [("08:00", "09:00"), ("10:00", "12:00"), ("13:00", "15:00")]


def test_free_slots_merge_overlapping_schedules(tmp_path):
    path = tmp_path / "schedules.json"
    make_schedule(path, start="09:00", end="11:00")
    make_schedule(path, start="10:00", end="12:00")

    slots = free_slots(
        load_schedules(path),
        "2026-11-12",
        day_start="08:00",
        day_end="13:00",
    )

    assert slots == [("08:00", "09:00"), ("12:00", "13:00")]


def test_schedule_context_contains_saved_items_and_free_time(tmp_path):
    path = tmp_path / "schedules.json"
    make_schedule(
        path,
        date_text="2026-11-12",
        start="09:00",
        end="10:00",
        title="알고리즘 수업",
        priority="높음",
    )
    done = make_schedule(
        path,
        date_text="2026-11-12",
        start="10:00",
        end="11:00",
        title="과제 제출",
    )
    toggle_done(done.id, path=path)

    context = build_schedule_context(
        load_schedules(path),
        now=datetime(2026, 11, 12, 8, 0),
    )

    assert "2026년 11월 12일" in context
    assert "알고리즘 수업" in context
    assert "우선순위 높음" in context
    assert "과제 제출" in context
    assert "완료" in context
    assert "오늘의 빈 시간" in context
    assert "11:00~23:00" in context


def test_schedule_context_includes_overdue_items(tmp_path):
    path = tmp_path / "schedules.json"
    make_schedule(
        path,
        date_text="2026-11-10",
        start="09:00",
        end="10:00",
        title="지난 과제",
    )

    context = build_schedule_context(
        load_schedules(path),
        now=datetime(2026, 11, 12, 8, 0),
    )

    assert "지난 미완료 일정" in context
    assert "지난 과제" in context


def test_schedule_context_without_schedules(tmp_path):
    context = build_schedule_context(
        [],
        now=datetime(2026, 11, 12, 8, 0),
    )

    assert "저장된 일정이 없습니다" in context


def test_malformed_file_raises_schedule_error(tmp_path):
    path = tmp_path / "schedules.json"
    path.write_text("{not-json", encoding="utf-8")

    with pytest.raises(ScheduleError):
        load_schedules(path)


def test_save_schedules_roundtrip(tmp_path):
    path = tmp_path / "schedules.json"
    schedule = make_schedule(path)

    save_schedules([schedule], path)

    assert load_schedules(path) == [schedule]


def test_week_bounds_start_on_monday():
    assert week_bounds("2026-11-12") == ("2026-11-09", "2026-11-15")
    assert week_bounds("2026-11-09") == ("2026-11-09", "2026-11-15")
    assert week_bounds("2026-11-15") == ("2026-11-09", "2026-11-15")


def test_week_dates_returns_seven_days():
    days = week_dates("2026-11-12")

    assert len(days) == 7
    assert days[0] == "2026-11-09"
    assert days[-1] == "2026-11-15"


def test_schedules_in_range_includes_both_ends(tmp_path):
    path = tmp_path / "schedules.json"
    before = make_schedule(path, date_text="2026-11-08", title="이전 주")
    first = make_schedule(path, date_text="2026-11-09", title="월요일")
    last = make_schedule(path, date_text="2026-11-15", title="일요일")
    after = make_schedule(path, date_text="2026-11-16", title="다음 주")

    selected = schedules_in_range(
        load_schedules(path), "2026-11-09", "2026-11-15"
    )

    assert [item.id for item in selected] == [first.id, last.id]
    assert before.id not in {item.id for item in selected}
    assert after.id not in {item.id for item in selected}


def test_schedule_stats_counts_items_and_conflicts(tmp_path):
    path = tmp_path / "schedules.json"
    high = make_schedule(
        path,
        date_text="2026-11-12",
        start="09:00",
        end="10:30",
        title="회의",
        priority="높음",
    )
    make_schedule(
        path,
        date_text="2026-11-13",
        start="10:00",
        end="11:00",
        title="수업",
        priority="낮음",
    )
    make_schedule(
        path,
        date_text="2026-11-13",
        start="10:30",
        end="11:30",
        title="겹치는 일정",
    )
    toggle_done(high.id, path=path)

    stats = schedule_stats(
        load_schedules(path), "2026-11-09", "2026-11-15"
    )

    assert stats.total == 3
    assert stats.done == 1
    assert stats.completion_rate == 33
    assert stats.scheduled_minutes == 90 + 60 + 60
    assert stats.conflict_count == 2
    assert stats.priority_counts == {"높음": 1, "보통": 1, "낮음": 1}


def test_schedule_stats_without_items():
    stats = schedule_stats([], "2026-11-09", "2026-11-15")

    assert stats.total == 0
    assert stats.done == 0
    assert stats.completion_rate == 0
    assert stats.scheduled_minutes == 0
    assert stats.conflict_count == 0
    assert stats.priority_counts == {"높음": 0, "보통": 0, "낮음": 0}


def test_scheduled_minutes_and_formatting(tmp_path):
    path = tmp_path / "schedules.json"
    make_schedule(path, start="09:00", end="10:30")
    make_schedule(path, start="13:00", end="14:00")

    assert scheduled_minutes(load_schedules(path)) == 150
    assert format_minutes(150) == "2시간 30분"
    assert format_minutes(120) == "2시간"
    assert format_minutes(45) == "45분"
    assert format_minutes(0) == "0분"


def test_month_bounds_and_dates():
    assert month_bounds("2026-02-15") == ("2026-02-01", "2026-02-28")

    days = month_dates("2026-02-15")
    assert len(days) == 28
    assert days[0] == "2026-02-01"
    assert days[-1] == "2026-02-28"


def test_month_grid_starts_on_monday_and_pads_with_none():
    grid = month_grid("2026-11-12")

    assert all(len(week) == 7 for week in grid)
    # 2026년 11월 1일은 일요일이라 첫 주는 빈 칸 6개 뒤에 시작한다.
    assert grid[0] == [None, None, None, None, None, None, "2026-11-01"]
    assert len([day for week in grid for day in week if day]) == 30


def test_shift_month_handles_month_end():
    assert shift_month("2026-01-31", 1) == "2026-02-28"
    assert shift_month("2026-03-31", -1) == "2026-02-28"
    assert shift_month("2026-12-15", 1) == "2027-01-15"


def test_toggle_canceled_and_restore(tmp_path):
    path = tmp_path / "schedules.json"
    schedule = make_schedule(path)

    canceled = toggle_canceled(schedule.id, path=path)
    assert canceled.canceled is True
    assert load_schedules(path)[0].canceled is True

    restored = set_canceled(schedule.id, canceled=False, path=path)
    assert restored.canceled is False
    assert load_schedules(path)[0].canceled is False


def test_postpone_moves_date_and_keeps_time(tmp_path):
    path = tmp_path / "schedules.json"
    schedule = make_schedule(
        path, date_text="2026-11-12", start="09:00", end="10:00"
    )

    moved = postpone_schedule(schedule.id, days=2, path=path)
    assert moved.date == "2026-11-14"
    assert moved.start == "09:00"
    assert moved.end == "10:00"

    with pytest.raises(ScheduleError):
        postpone_schedule(schedule.id, days=0, path=path)
    with pytest.raises(ScheduleError):
        postpone_schedule(schedule.id, days="1", path=path)


def test_canceled_schedules_are_ignored_by_conflicts_and_stats(tmp_path):
    path = tmp_path / "schedules.json"
    first = make_schedule(path, start="09:00", end="11:00", title="회의")
    make_schedule(path, start="10:00", end="12:00", title="수업")
    toggle_done(first.id, path=path)
    toggle_canceled(first.id, path=path)

    items = load_schedules(path)
    assert conflict_ids(items) == set()
    assert scheduled_minutes(items) == 120

    stats = schedule_stats(items, "2026-11-09", "2026-11-15")
    assert stats.total == 2
    assert stats.done == 0
    assert stats.canceled == 1
    assert stats.completion_rate == 0
    assert stats.conflict_count == 0
    assert stats.scheduled_minutes == 120


def test_canceled_schedule_is_excluded_from_free_slots(tmp_path):
    path = tmp_path / "schedules.json"
    canceled = make_schedule(path, start="09:00", end="10:00")
    make_schedule(path, start="12:00", end="13:00")
    toggle_canceled(canceled.id, path=path)

    slots = free_slots(
        load_schedules(path),
        "2026-11-12",
        day_start="08:00",
        day_end="15:00",
    )

    assert slots == [("08:00", "12:00"), ("13:00", "15:00")]

