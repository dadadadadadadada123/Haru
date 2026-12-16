"""하루 기록(일기) 저장·조회 로직.

날짜 하나에 기분 아이콘과 짧은 기록을 남긴다. 일정과 마찬가지로
JSON 파일에 저장하며 ``HARU_JOURNAL_FILE`` 환경 변수로 위치를 바꿀 수 있다.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from pathlib import Path

MOODS: tuple[tuple[str, str], ...] = (
    ("🤩", "신남"),
    ("😊", "좋음"),
    ("🙂", "괜찮음"),
    ("😐", "보통"),
    ("😔", "가라앉음"),
    ("😣", "힘듦"),
    ("😴", "피곤"),
)
MOOD_LABELS = {emoji: label for emoji, label in MOODS}


class JournalError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 기록 오류."""


@dataclass(frozen=True)
class JournalEntry:
    """하루 기록 한 건."""

    date: str  # YYYY-MM-DD
    mood: str = ""  # MOODS의 이모지
    note: str = ""
    updated_at: str = ""

    @property
    def mood_label(self) -> str:
        return MOOD_LABELS.get(self.mood, "")


def default_journal_file() -> Path:
    """하루 기록 JSON 파일의 기본 경로."""
    custom = os.getenv("HARU_JOURNAL_FILE", "").strip()
    if custom:
        return Path(custom)
    return Path(__file__).resolve().parent / "data" / "journals.json"


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError as exc:
        raise JournalError("날짜는 YYYY-MM-DD 형식이어야 합니다.") from exc


def _normalize_mood(mood: str | None) -> str:
    value = (mood or "").strip()
    return value if value in MOOD_LABELS else ""


def load_journals(path: str | Path | None = None) -> list[JournalEntry]:
    """저장된 하루 기록을 날짜순으로 불러온다."""
    file = Path(path) if path else default_journal_file()
    if not file.exists():
        return []

    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise JournalError(
            f"하루 기록 파일을 읽지 못했습니다: {file}"
        ) from exc

    if not isinstance(raw, list):
        raise JournalError("하루 기록 파일 형식이 올바르지 않습니다.")

    entries: list[JournalEntry] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        try:
            day = _parse_date(str(row["date"])).isoformat()
        except (KeyError, JournalError):
            continue
        entries.append(
            JournalEntry(
                date=day,
                mood=_normalize_mood(row.get("mood")),
                note=str(row.get("note") or ""),
                updated_at=str(row.get("updated_at") or ""),
            )
        )
    return sorted(entries, key=lambda entry: entry.date)


def save_journals(
    entries: list[JournalEntry], path: str | Path | None = None
) -> None:
    """하루 기록 목록을 JSON 파일에 안전하게 저장한다."""
    file = Path(path) if path else default_journal_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(file.suffix + ".tmp")
    payload = [asdict(entry) for entry in entries]
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp, file)


def get_journal(
    date_text: str, path: str | Path | None = None
) -> JournalEntry | None:
    """해당 날짜의 기록을 반환한다. 없으면 None."""
    day = _parse_date(date_text).isoformat()
    for entry in load_journals(path):
        if entry.date == day:
            return entry
    return None


def save_journal(
    date_text: str,
    mood: str = "",
    note: str = "",
    path: str | Path | None = None,
) -> JournalEntry | None:
    """해당 날짜의 기록을 저장한다. 내용이 비면 기록을 지운다."""
    day = _parse_date(date_text).isoformat()
    clean_mood = _normalize_mood(mood)
    clean_note = (note or "").strip()

    entries = [entry for entry in load_journals(path) if entry.date != day]
    if not clean_mood and not clean_note:
        save_journals(entries, path)
        return None

    entry = JournalEntry(
        date=day,
        mood=clean_mood,
        note=clean_note,
        updated_at=datetime.now().isoformat(timespec="seconds"),
    )
    entries.append(entry)
    save_journals(entries, path)
    return entry


def delete_journal(
    date_text: str, path: str | Path | None = None
) -> bool:
    """해당 날짜의 기록을 지운다. 실제로 지웠으면 True."""
    day = _parse_date(date_text).isoformat()
    entries = load_journals(path)
    remaining = [entry for entry in entries if entry.date != day]
    if len(remaining) == len(entries):
        return False
    save_journals(remaining, path)
    return True


def journal_moods(
    entries: list[JournalEntry],
) -> dict[str, str]:
    """달력 표시용 날짜 → 기분 이모지 매핑."""
    return {
        entry.date: entry.mood
        for entry in entries
        if entry.mood
    }


def mood_options() -> list[str]:
    """기분 선택 UI에 쓸 '이모지 라벨' 목록."""
    return [f"{emoji} {label}" for emoji, label in MOODS]


def mood_from_option(option: str) -> str:
    """'😊 좋음' → '😊'. 알 수 없으면 빈 문자열."""
    emoji = (option or "").strip().split(" ", 1)[0]
    return emoji if emoji in MOOD_LABELS else ""


def mood_to_option(mood: str) -> str:
    """'😊' → '😊 좋음'. 알 수 없으면 첫 번째 옵션."""
    label = MOOD_LABELS.get(mood, "")
    if label:
        return f"{mood} {label}"
    return mood_options()[0]
