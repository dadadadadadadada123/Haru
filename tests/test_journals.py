"""journals.py 하루 기록 저장·조회 테스트."""

from __future__ import annotations

import pytest

from journals import (
    JournalError,
    delete_journal,
    get_journal,
    journal_moods,
    load_journals,
    mood_from_option,
    mood_options,
    mood_to_option,
    save_journal,
)


def test_save_and_get_journal(tmp_path):
    path = tmp_path / "journals.json"

    saved = save_journal(
        "2026-11-12",
        mood="😊",
        note="오늘은 산책을 했다.",
        path=path,
    )

    assert saved is not None
    assert saved.mood == "😊"
    assert saved.note == "오늘은 산책을 했다."
    assert saved.updated_at

    loaded = get_journal("2026-11-12", path=path)
    assert loaded is not None
    assert loaded.mood == "😊"
    assert loaded.mood_label == "좋음"


def test_empty_journal_removes_existing_entry(tmp_path):
    path = tmp_path / "journals.json"
    save_journal("2026-11-12", mood="😊", note="좋은 하루", path=path)

    result = save_journal("2026-11-12", mood="", note="  ", path=path)

    assert result is None
    assert get_journal("2026-11-12", path=path) is None
    assert load_journals(path) == []


def test_update_journal_replaces_same_date(tmp_path):
    path = tmp_path / "journals.json"
    save_journal("2026-11-12", mood="😊", note="처음 기록", path=path)
    save_journal("2026-11-12", mood="😴", note="다시 기록", path=path)

    entries = load_journals(path)
    assert len(entries) == 1
    assert entries[0].mood == "😴"
    assert entries[0].note == "다시 기록"


def test_delete_journal(tmp_path):
    path = tmp_path / "journals.json"
    save_journal("2026-11-12", mood="😊", note="기록", path=path)

    assert delete_journal("2026-11-12", path=path) is True
    assert delete_journal("2026-11-12", path=path) is False


def test_unknown_mood_is_ignored(tmp_path):
    path = tmp_path / "journals.json"

    saved = save_journal("2026-11-12", mood="🙃", note="기록", path=path)

    assert saved is not None
    assert saved.mood == ""
    assert saved.mood_label == ""


def test_journal_moods_mapping(tmp_path):
    path = tmp_path / "journals.json"
    save_journal("2026-11-12", mood="😊", note="좋음", path=path)
    save_journal("2026-11-13", note="기분 미선택", path=path)

    assert journal_moods(load_journals(path)) == {"2026-11-12": "😊"}


def test_mood_option_roundtrip():
    options = mood_options()
    assert "😊 좋음" in options
    assert mood_from_option("😊 좋음") == "😊"
    assert mood_to_option("😊") == "😊 좋음"
    assert mood_from_option("없는 기분") == ""
    assert mood_to_option("🙃") == options[0]


def test_invalid_date_raises():
    with pytest.raises(JournalError):
        save_journal("2026-13-40", note="기록")


def test_malformed_journal_file_raises(tmp_path):
    path = tmp_path / "journals.json"
    path.write_text("{not-json", encoding="utf-8")

    with pytest.raises(JournalError):
        load_journals(path)
