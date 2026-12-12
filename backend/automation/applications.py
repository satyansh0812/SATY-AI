"""Safe Windows application, folder, file-reading, and allowlisted diagnostic command automation."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List

from backend.utils.audit_log import log_audit_event
from backend.utils.security import SecurityViolationError, get_security_manager

# Curated Windows application launch targets (never arbitrary shell strings)
APP_CATALOG: Dict[str, Dict[str, Any]] = {
    "notepad": {"exe": "notepad.exe", "label": "Notepad"},
    "calculator": {"exe": "calc.exe", "label": "Calculator"},
    "calc": {"exe": "calc.exe", "label": "Calculator"},
    "paint": {"exe": "mspaint.exe", "label": "Paint"},
    "explorer": {"exe": "explorer.exe", "label": "File Explorer"},
    "file explorer": {"exe": "explorer.exe", "label": "File Explorer"},
    "settings": {"uri": "ms-settings:", "label": "Windows Settings"},
    "task manager": {"exe": "taskmgr.exe", "label": "Task Manager"},
    "edge": {"exe": "msedge.exe", "label": "Microsoft Edge"},
    "microsoft edge": {"exe": "msedge.exe", "label": "Microsoft Edge"},
    "chrome": {"exe": "chrome.exe", "label": "Google Chrome"},
    "google chrome": {"exe": "chrome.exe", "label": "Google Chrome"},
    "vscode": {"exe": "code", "label": "Visual Studio Code"},
    "vs code": {"exe": "code", "label": "Visual Studio Code"},
    "visual studio code": {"exe": "code", "label": "Visual Studio Code"},
    "spotify": {"exe": "spotify.exe", "label": "Spotify"},
    "terminal": {"exe": "wt.exe", "label": "Windows Terminal", "sensitive": True},
}

# Strictly allowlisted read-only diagnostic commands (still require user confirmation)
APPROVED_DIAGNOSTIC_COMMANDS: Dict[str, List[str]] = {
    "whoami": ["whoami"],
    "hostname": ["hostname"],
    "ipconfig": ["ipconfig"],
    "systeminfo": ["systeminfo"],
    "python_version": ["python", "--version"],
}


def list_supported_apps() -> List[Dict[str, str]]:
    seen = set()
    items = []
    for key, meta in APP_CATALOG.items():
        label = meta["label"]
        if label not in seen:
            seen.add(label)
            items.append({"key": key, "label": label})
    return items


def open_application(app_name: str, bypass_confirmation: bool = False) -> Dict[str, Any]:
    """Launch a curated Windows application safely."""
    sec = get_security_manager()
    sec.assert_active()

    normalized = app_name.strip().lower()
    entry = APP_CATALOG.get(normalized)
    if not entry:
        available = ", ".join(sorted({v["label"] for v in APP_CATALOG.values()}))
        return {
            "ok": False,
            "message": f"Application '{app_name}' is not in SATY's approved application catalog. Supported apps: {available}.",
        }

    if entry.get("sensitive") and not bypass_confirmation:
        pending = sec.create_confirmation(
            action_type="open_application",
            description=f"Open sensitive application: {entry['label']}",
            payload={"app_name": normalized},
            risk_level="medium",
        )
        return {
            "ok": False,
            "requires_confirmation": True,
            "confirmation": pending.to_dict(),
            "message": f"Opening {entry['label']} requires your confirmation, Sir.",
        }

    try:
        if "uri" in entry:
            os.startfile(entry["uri"])  # type: ignore[attr-defined]
        else:
            exe = entry["exe"]
            resolved = shutil.which(exe) or exe
            subprocess.Popen([resolved], shell=False)
        log_audit_event("open_application", "success", {"app": entry["label"]}, risk_level="low")
        return {"ok": True, "app": entry["label"], "message": f"Launched {entry['label']}, Sir."}
    except Exception as exc:
        log_audit_event("open_application", "error", {"app": entry["label"], "error": str(exc)}, risk_level="low")
        return {"ok": False, "message": f"Unable to launch {entry['label']}: {exc}"}


def open_folder(folder_path: str) -> Dict[str, Any]:
    """Open an allowlisted folder in Windows Explorer."""
    sec = get_security_manager()
    sec.assert_active()

    # Resolve common friendly folder aliases
    aliases = {
        "desktop": os.path.expandvars(r"%USERPROFILE%\Desktop"),
        "documents": os.path.expandvars(r"%USERPROFILE%\Documents"),
        "downloads": os.path.expandvars(r"%USERPROFILE%\Downloads"),
        "saty data": r"C:\SATY\data",
    }
    target_raw = aliases.get(folder_path.strip().lower(), folder_path)
    safe_path = sec.validate_safe_path(target_raw, must_exist=True)
    if not safe_path.is_dir():
        return {"ok": False, "message": f"'{safe_path}' is not a directory."}

    os.startfile(str(safe_path))  # type: ignore[attr-defined]
    log_audit_event("open_folder", "success", {"path": str(safe_path)}, risk_level="low")
    return {"ok": True, "path": str(safe_path), "message": f"Opened folder {safe_path.name}, Sir."}


def read_selected_file(file_path: str, max_chars: int = 8000) -> Dict[str, Any]:
    """Read a text file inside SATY's allowed directories."""
    sec = get_security_manager()
    sec.assert_active()

    safe_path = sec.validate_safe_path(file_path, must_exist=True)
    if not safe_path.is_file():
        return {"ok": False, "message": f"'{safe_path}' is not a file."}

    size = safe_path.stat().st_size
    if size > 512 * 1024:
        return {"ok": False, "message": f"File '{safe_path.name}' exceeds the 512 KB safe read limit."}

    try:
        content = safe_path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return {"ok": False, "message": f"Failed to read file: {exc}"}

    truncated = len(content) > max_chars
    preview = content[:max_chars]
    log_audit_event("read_file", "success", {"path": str(safe_path), "bytes": size}, risk_level="low")
    return {
        "ok": True,
        "path": str(safe_path),
        "name": safe_path.name,
        "size_bytes": size,
        "truncated": truncated,
        "content": preview,
    }


def request_approved_command(command_key: str) -> Dict[str, Any]:
    """Request explicit confirmation before running an allowlisted diagnostic command."""
    sec = get_security_manager()
    sec.assert_active()

    key = command_key.strip().lower()
    if key not in APPROVED_DIAGNOSTIC_COMMANDS:
        raise SecurityViolationError(
            f"Command '{command_key}' is not on SATY's approved diagnostic allowlist. Arbitrary terminal execution is prohibited."
        )

    pending = sec.create_confirmation(
        action_type="run_approved_command",
        description=f"Run diagnostic command: {' '.join(APPROVED_DIAGNOSTIC_COMMANDS[key])}",
        payload={"command_key": key},
        risk_level="medium",
    )
    return {
        "ok": False,
        "requires_confirmation": True,
        "confirmation": pending.to_dict(),
        "message": f"Confirmation required before executing '{key}', Sir.",
    }


def execute_approved_command(command_key: str) -> Dict[str, Any]:
    """Execute an allowlisted diagnostic command after confirmation has been granted."""
    sec = get_security_manager()
    sec.assert_active()

    argv = APPROVED_DIAGNOSTIC_COMMANDS.get(command_key.strip().lower())
    if not argv:
        raise SecurityViolationError("Command is not allowlisted.")

    proc = subprocess.run(argv, capture_output=True, text=True, timeout=15, shell=False)
    output = (proc.stdout or proc.stderr or "").strip()[:6000]
    log_audit_event(
        "execute_approved_command",
        "success" if proc.returncode == 0 else "error",
        {"command": argv, "returncode": proc.returncode},
        risk_level="medium",
    )
    return {
        "ok": proc.returncode == 0,
        "command": " ".join(argv),
        "returncode": proc.returncode,
        "output": output,
    }
