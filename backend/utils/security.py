"""Security controls: path allowlisting, input validation, confirmation tokens, and emergency stop."""

from __future__ import annotations

import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from backend.config import get_settings
from backend.utils.audit_log import log_audit_event


class SecurityViolationError(PermissionError):
    """Raised when an operation violates SATY's security policy."""


@dataclass
class PendingConfirmation:
    """Represents a sensitive action waiting for explicit user approval."""

    confirmation_id: str
    action_type: str
    description: str
    payload: Dict[str, Any]
    risk_level: str = "high"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc) + timedelta(minutes=5)
    )
    status: str = "pending"  # pending | approved | denied | expired | executed

    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) > self.expires_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "confirmation_id": self.confirmation_id,
            "action_type": self.action_type,
            "description": self.description,
            "payload": self.payload,
            "risk_level": self.risk_level,
            "status": "expired" if self.status == "pending" and self.is_expired() else self.status,
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
        }


class SecurityManager:
    """Thread-safe security manager for confirmations, emergency stop, and path/input checks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._emergency_stopped = False
        self._pending: Dict[str, PendingConfirmation] = {}

    @property
    def emergency_stopped(self) -> bool:
        with self._lock:
            return self._emergency_stopped

    def trigger_emergency_stop(self, reason: str = "User triggered emergency stop") -> None:
        with self._lock:
            self._emergency_stopped = True
            for item in self._pending.values():
                if item.status == "pending":
                    item.status = "denied"
        log_audit_event("emergency_stop", "activated", {"reason": reason}, risk_level="critical")

    def reset_emergency_stop(self) -> None:
        with self._lock:
            self._emergency_stopped = False
        log_audit_event("emergency_stop", "reset", {}, risk_level="medium")

    def assert_active(self) -> None:
        if self.emergency_stopped:
            raise SecurityViolationError(
                "SATY is currently halted by the Emergency Stop. Reset emergency stop to resume."
            )

    def create_confirmation(
        self,
        action_type: str,
        description: str,
        payload: Dict[str, Any],
        risk_level: str = "high",
    ) -> PendingConfirmation:
        self.assert_active()
        cid = uuid.uuid4().hex[:12]
        item = PendingConfirmation(
            confirmation_id=cid,
            action_type=action_type,
            description=description,
            payload=payload,
            risk_level=risk_level,
        )
        with self._lock:
            self._pending[cid] = item
        log_audit_event(
            "confirmation_requested",
            "pending",
            {"confirmation_id": cid, "action_type": action_type, "description": description},
            risk_level=risk_level,
        )
        return item

    def list_pending(self) -> list[Dict[str, Any]]:
        with self._lock:
            results = []
            for item in self._pending.values():
                if item.status == "pending" and item.is_expired():
                    item.status = "expired"
                if item.status == "pending":
                    results.append(item.to_dict())
            return results

    def resolve_confirmation(self, confirmation_id: str, approved: bool) -> Optional[PendingConfirmation]:
        with self._lock:
            item = self._pending.get(confirmation_id)
            if not item:
                return None
            if item.status != "pending":
                return item
            if item.is_expired():
                item.status = "expired"
                return item
            item.status = "approved" if approved else "denied"

        log_audit_event(
            "confirmation_resolved",
            item.status,
            {"confirmation_id": confirmation_id, "action_type": item.action_type},
            risk_level=item.risk_level,
        )
        return item

    def mark_executed(self, confirmation_id: str) -> None:
        with self._lock:
            item = self._pending.get(confirmation_id)
            if item:
                item.status = "executed"

    @staticmethod
    def validate_safe_path(raw_path: str, must_exist: bool = False) -> Path:
        """Ensure a requested path resolves inside user-allowed directories."""
        if not raw_path or not raw_path.strip():
            raise SecurityViolationError("Path cannot be empty.")

        expanded = os.path.expandvars(os.path.expanduser(raw_path.strip()))
        candidate = Path(expanded).resolve()
        settings = get_settings()

        allowed = False
        for base in settings.allowed_directories:
            try:
                candidate.relative_to(base)
                allowed = True
                break
            except ValueError:
                continue

        if not allowed:
            raise SecurityViolationError(
                f"Access denied: '{candidate}' is outside SATY's configured allowed directories."
            )

        if must_exist and not candidate.exists():
            raise FileNotFoundError(f"Path not found: {candidate}")

        return candidate

    @staticmethod
    def sanitize_user_text(text: str, max_length: int = 8000) -> str:
        """Normalize and bound user input text."""
        if not isinstance(text, str):
            raise ValueError("Input text must be a string.")
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()
        if len(cleaned) > max_length:
            cleaned = cleaned[:max_length]
        return cleaned


_security_manager = SecurityManager()


def get_security_manager() -> SecurityManager:
    return _security_manager
