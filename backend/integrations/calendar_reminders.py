"""Local SQLite Calendar Events and Reminders management."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.database.sqlite_db import SQLiteDatabase


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AssistantScheduleManager:
    """Manages persistent reminders and calendar events in SQLite."""

    def __init__(self, db: Optional[SQLiteDatabase] = None) -> None:
        self.db = db or SQLiteDatabase()

    # Reminders
    def add_reminder(self, title: str, due_at: Optional[str] = None, notes: str = "") -> Dict[str, Any]:
        now = _now_iso()
        with self.db.connection() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (title, due_at, notes, completed, created_at) VALUES (?, ?, ?, 0, ?)",
                (title.strip()[:200], due_at, notes.strip()[:500], now),
            )
            rid = cur.lastrowid
            row = conn.execute("SELECT * FROM reminders WHERE id = ?", (rid,)).fetchone()
        return dict(row)

    def list_reminders(self, include_completed: bool = False) -> List[Dict[str, Any]]:
        with self.db.connection() as conn:
            if include_completed:
                rows = conn.execute("SELECT * FROM reminders ORDER BY completed ASC, id DESC").fetchall()
            else:
                rows = conn.execute("SELECT * FROM reminders WHERE completed = 0 ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]

    def complete_reminder(self, reminder_id: int, completed: bool = True) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute(
                "UPDATE reminders SET completed = ? WHERE id = ?",
                (1 if completed else 0, reminder_id),
            )
            return cur.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return cur.rowcount > 0

    # Calendar Events
    def add_event(
        self,
        title: str,
        start_time: str,
        end_time: Optional[str] = None,
        location: str = "",
        notes: str = "",
    ) -> Dict[str, Any]:
        now = _now_iso()
        with self.db.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO calendar_events (title, start_time, end_time, location, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (title.strip()[:200], start_time.strip(), end_time, location.strip()[:200], notes.strip()[:500], now),
            )
            eid = cur.lastrowid
            row = conn.execute("SELECT * FROM calendar_events WHERE id = ?", (eid,)).fetchone()
        return dict(row)

    def list_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM calendar_events ORDER BY start_time ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def delete_event(self, event_id: int) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
            return cur.rowcount > 0
