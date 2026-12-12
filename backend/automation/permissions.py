"""Centralized strict READ-ONLY filesystem permission layer and audit tracker for SATY."""

from __future__ import annotations

import os
import re
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from backend.config import ROOT_DIR, get_settings
from backend.utils.audit_log import log_audit_event
from backend.utils.security import SecurityViolationError, get_security_manager


class ReadOnlyPolicyError(SecurityViolationError):
    """Raised whenever an operation attempts to modify, delete, rename, move, copy, or execute user files."""


# Strictly allowed read-only PC operations
READ_ONLY_OPERATIONS = {
    "list_drives",
    "list_folder",
    "read_file",
    "file_metadata",
    "search_files",
    "recent_files",
    "find_projects",
    "open_file",
    "open_folder",
    "open_app",
    "open_file_in_app",
    "list_installed_apps",
    "list_running_apps",
    "check_app_running",
    "switch_app",
    "system_info",
    "volume",
    "open_windows_utility",
}

# Strictly FORBIDDEN write/destructive operations on user files or system state
FORBIDDEN_WRITE_OPERATIONS = {
    "delete_file",
    "modify_file",
    "overwrite_file",
    "rename_file",
    "move_file",
    "move_or_rename_file",
    "copy_file",
    "create_user_file",
    "change_permissions",
    "execute_script",
    "run_code_file",
    "run_executable",
    "modify_registry",
    "modify_system_config",
}

# Confirmation-gated non-filesystem-write desktop actions
CONFIRMATION_REQUIRED_ACTIONS = {
    "close_app",
    "lock_pc",
    "shutdown_pc",
    "restart_pc",
    "take_screenshot",
    "send_email",
    "activate_webcam",
}

# Protected OS directories (never indexed, read, or opened)
PROTECTED_SYSTEM_PREFIXES = (
    r"c:\windows",
    r"c:\system volume information",
    r"c:\recovery",
    r"c:\program files\windowsapps",
    r"c:\programdata\microsoft\crypto",
    r"c:\programdata\microsoft\protect",
)

# Protected credential, browser profile, password store, and auth token patterns
PROTECTED_CREDENTIAL_PATTERNS = (
    re.compile(r"\\google\\chrome\\user data\\", re.I),
    re.compile(r"\\microsoft\\edge\\user data\\", re.I),
    re.compile(r"\\bravesoftware\\brave-browser\\user data\\", re.I),
    re.compile(r"\\opera software\\opera", re.I),
    re.compile(r"\\mozilla\\firefox\\profiles\\", re.I),
    re.compile(r"\\microsoft\\(credentials|vault|protect)\\", re.I),
    re.compile(r"\\\.ssh\\", re.I),
    re.compile(r"\\\.aws\\", re.I),
    re.compile(r"\\\.azure\\", re.I),
    re.compile(r"\\\.gnupg\\", re.I),
    re.compile(r"\\\.kube\\config$", re.I),
    re.compile(r"\\\.docker\\config\.json$", re.I),
    re.compile(r"\\(\.netrc|\.npmrc|\.pypirc|\.git-credentials)$", re.I),
    re.compile(r"\.(kdbx|pfx|p12|pem|key)$", re.I),
    re.compile(r"\\windows\\system32\\config\\(sam|security|system|software)$", re.I),
    re.compile(r"\\microsoft\\windows\\webcache\\", re.I),
    re.compile(r"\\connecteddevicesplatform\\", re.I),
    re.compile(r"\\wpndatabase\.db$", re.I),
)


class PCAutomationHistory:
    """Thread-safe tracker for recent automation actions and recently accessed files."""

    def __init__(self, max_items: int = 50) -> None:
        self._lock = threading.Lock()
        self._actions: Deque[Dict[str, Any]] = deque(maxlen=max_items)
        self._accessed_files: Deque[Dict[str, Any]] = deque(maxlen=max_items)

    def record_action(
        self,
        action: str,
        target: str,
        status: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "action": action,
            "target": target,
            "status": status,
            "message": message,
            "details": details or {},
        }
        with self._lock:
            self._actions.appendleft(entry)
        return entry

    def get_recent_actions(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._actions)[:limit]

    def record_accessed_file(self, path: str, action: str = "opened") -> None:
        p = Path(path)
        entry = {
            "path": str(p),
            "name": p.name,
            "action": action,
            "accessed_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            filtered = [x for x in self._accessed_files if x["path"].lower() != str(p).lower()]
            self._accessed_files.clear()
            self._accessed_files.append(entry)
            self._accessed_files.extend(filtered)

    def get_recently_accessed(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._accessed_files)[:limit]


_pc_history = PCAutomationHistory()


def get_pc_history() -> PCAutomationHistory:
    return _pc_history


def get_read_only_status() -> Dict[str, Any]:
    """Return SATY's enforced read-only security status."""
    settings = get_settings()
    return {
        "mode": "STRICT_READ_ONLY",
        "write_access_user_files": False,
        "writable_saty_dir": str(settings.data_dir.resolve()),
        "forbidden_operations": sorted(FORBIDDEN_WRITE_OPERATIONS),
    }


def assert_read_only_allowed(operation: str, target: Optional[str] = None) -> None:
    """Block all write/delete/modify/rename/move/copy/execute operations on user files."""
    op = operation.strip().lower()
    if op in FORBIDDEN_WRITE_OPERATIONS:
        msg = (
            f"Blocked by SATY Read-Only Security Policy: '{operation}' is forbidden. "
            "SATY has strictly read-only access to your computer files."
        )
        log_audit_event(
            "read_only_policy_block",
            "blocked",
            {"operation": operation, "target": target},
            risk_level="high",
        )
        get_pc_history().record_action(operation, target or "", "blocked", msg)
        raise ReadOnlyPolicyError(msg)


def is_protected_path(candidate: Path) -> Optional[str]:
    """Return a reason string if path is a protected OS, browser profile, or credential location, else None."""
    try:
        norm = str(candidate.resolve()).lower()
    except Exception:
        norm = str(candidate).lower()

    for prefix in PROTECTED_SYSTEM_PREFIXES:
        if norm == prefix or norm.startswith(prefix + "\\"):
            return f"Access denied: '{candidate}' is a protected Windows system directory."

    if "\\$recycle.bin" in norm:
        return f"Access denied: '{candidate}' is inside the protected Recycle Bin."

    for pat in PROTECTED_CREDENTIAL_PATTERNS:
        if pat.search(norm):
            return (
                f"Access denied: '{candidate}' is a protected browser profile, credential store, "
                "or authentication secret."
            )
    return None


def validate_pc_path(raw_path: str, must_exist: bool = True, for_write: bool = False) -> Path:
    """Validate a Windows PC path strictly for read-only access; block any user-file write attempts."""
    sec = get_security_manager()
    sec.assert_active()

    if for_write:
        assert_read_only_allowed("modify_file", raw_path)

    if not raw_path or not raw_path.strip():
        raise SecurityViolationError("Path cannot be empty.")

    expanded = os.path.expandvars(os.path.expanduser(raw_path.strip().strip('"').strip("'")))
    candidate = Path(expanded).resolve()

    reason = is_protected_path(candidate)
    if reason:
        log_audit_event("protected_path_blocked", "denied", {"path": str(candidate), "reason": reason}, risk_level="high")
        raise SecurityViolationError(reason)

    if must_exist and not candidate.exists():
        raise FileNotFoundError(f"Path not found: {candidate}")

    return candidate


def is_saty_internal_writable(path: Path) -> bool:
    """Only SATY's own data directory (DB, logs, audio cache) is writable."""
    settings = get_settings()
    resolved = path.resolve()
    allowed_bases = [settings.data_dir.resolve(), (ROOT_DIR / "data").resolve()]
    for base in allowed_bases:
        try:
            resolved.relative_to(base)
            return True
        except ValueError:
            continue
    return False


def request_pc_confirmation(
    action_type: str,
    description: str,
    payload: Dict[str, Any],
    risk_level: str = "high",
) -> Dict[str, Any]:
    """Create a pending confirmation request for a sensitive non-write desktop action (e.g. Lock PC, Close App)."""
    assert_read_only_allowed(action_type, str(payload))
    sec = get_security_manager()
    pending = sec.create_confirmation(
        action_type=action_type,
        description=description,
        payload=payload,
        risk_level=risk_level,
    )
    return {
        "ok": False,
        "requires_confirmation": True,
        "confirmation": pending.to_dict(),
        "message": f"Confirmation required: {description}",
    }
