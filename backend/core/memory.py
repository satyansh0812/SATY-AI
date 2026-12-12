"""Persistent SQLite memory and conversation history manager for SATY."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.database.sqlite_db import SQLiteDatabase


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryManager:
    """Manages conversation transcripts and user-approved persistent memories."""

    def __init__(self, db: Optional[SQLiteDatabase] = None) -> None:
        self.db = db or SQLiteDatabase()

    # ------------------------------------------------------------------
    # Conversations & Messages
    # ------------------------------------------------------------------
    def create_conversation(self, title: str = "New Session", conv_id: Optional[str] = None) -> Dict[str, Any]:
        cid = conv_id or uuid.uuid4().hex[:12]
        now = _now_iso()
        with self.db.connection() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (cid, title[:120], now, now),
            )
        return {"id": cid, "title": title[:120], "created_at": now, "updated_at": now}

    def ensure_conversation(self, conv_id: Optional[str], default_title: str = "New Session") -> str:
        if conv_id:
            existing = self.get_conversation(conv_id)
            if existing:
                return conv_id
        created = self.create_conversation(title=default_title, conv_id=conv_id)
        return created["id"]

    def get_conversation(self, conv_id: str) -> Optional[Dict[str, Any]]:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
                (conv_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_conversations(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.title, c.created_at, c.updated_at,
                       COUNT(m.id) AS message_count
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                GROUP BY c.id
                ORDER BY c.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_conversation_title(self, conv_id: str, title: str) -> None:
        now = _now_iso()
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                (title[:120], now, conv_id),
            )

    def delete_conversation(self, conv_id: str) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
            return cur.rowcount > 0

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self.ensure_conversation(conversation_id)
        now = _now_iso()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self.db.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_id, role, content, meta_json, now),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            msg_id = cur.lastrowid
        return {
            "id": msg_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "metadata": metadata or {},
            "created_at": now,
        }

    def get_messages(self, conversation_id: str, limit: int = 40) -> List[Dict[str, Any]]:
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, metadata_json, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (conversation_id, limit),
            ).fetchall()
        items = []
        for r in reversed(rows):
            d = dict(r)
            try:
                d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
            except json.JSONDecodeError:
                d["metadata"] = {}
            items.append(d)
        return items

    # ------------------------------------------------------------------
    # Long-term User-Approved Memories
    # ------------------------------------------------------------------
    def save_memory(
        self,
        key: str,
        value: str,
        category: str = "preference",
        source: str = "user_approved",
    ) -> Dict[str, Any]:
        now = _now_iso()
        clean_key = key.strip()[:120]
        clean_val = value.strip()[:2000]
        clean_cat = category.strip().lower()[:40] or "preference"
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO memories (category, key, value, source, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET
                    value = excluded.value,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                (clean_cat, clean_key, clean_val, source, now, now),
            )
            row = conn.execute(
                "SELECT id, category, key, value, source, created_at, updated_at FROM memories WHERE category = ? AND key = ?",
                (clean_cat, clean_key),
            ).fetchone()
        return dict(row)

    def list_memories(self, category: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with self.db.connection() as conn:
            if category:
                rows = conn.execute(
                    "SELECT id, category, key, value, source, created_at, updated_at FROM memories WHERE category = ? ORDER BY updated_at DESC LIMIT ?",
                    (category.lower(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, category, key, value, source, created_at, updated_at FROM memories ORDER BY updated_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def search_relevant_memories(self, query: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Retrieve memories ranked by simple keyword overlap + recency."""
        all_memories = self.list_memories(limit=100)
        if not query or not all_memories:
            return all_memories[:limit]
        tokens = {t.lower() for t in query.split() if len(t) > 2}
        scored: list[tuple[int, Dict[str, Any]]] = []
        for m in all_memories:
            haystack = f"{m['category']} {m['key']} {m['value']}".lower()
            score = sum(1 for tok in tokens if tok in haystack)
            scored.append((score, m))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [pair[1] for pair in scored[:limit]]

    def delete_memory(self, memory_id: int) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0
