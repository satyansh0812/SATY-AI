"""Windows System Control: system info, utilities, volume, screenshots, and confirmation-gated power actions."""

from __future__ import annotations

import ctypes
import os
import subprocess
from typing import Any, Dict

from backend.automation.filesystem import list_drives
from backend.automation.permissions import get_pc_history, request_pc_confirmation
from backend.automation.system_control import (
    capture_screenshot,
    get_system_telemetry,
    get_volume_status,
    request_screenshot_confirmation,
    set_mute,
    set_volume,
)
from backend.utils.audit_log import log_audit_event
from backend.utils.security import get_security_manager


def get_full_system_status() -> Dict[str, Any]:
    """Combine system telemetry, all mounted drives, and volume status."""
    telemetry = get_system_telemetry()
    drives = list_drives()
    volume = get_volume_status()
    return {
        "ok": True,
        "telemetry": telemetry,
        "drives": drives,
        "volume": volume,
    }


def open_windows_utility(utility: str) -> Dict[str, Any]:
    """Open safe built-in Windows utilities: Settings, Task Manager, or File Explorer."""
    get_security_manager().assert_active()
    key = utility.strip().lower()

    if key in ("settings", "windows settings"):
        os.startfile("ms-settings:")  # type: ignore[attr-defined]
        get_pc_history().record_action("open_utility", "Windows Settings", "success", "Opened Windows Settings")
        return {"ok": True, "message": "Opened Windows Settings, Sir."}

    if key in ("task manager", "taskmgr"):
        subprocess.Popen(["taskmgr.exe"], shell=False)
        get_pc_history().record_action("open_utility", "Task Manager", "success", "Opened Task Manager")
        return {"ok": True, "message": "Opened Task Manager, Sir."}

    if key in ("file explorer", "explorer"):
        subprocess.Popen(["explorer.exe"], shell=False)
        get_pc_history().record_action("open_utility", "File Explorer", "success", "Opened File Explorer")
        return {"ok": True, "message": "Opened File Explorer, Sir."}

    return {"ok": False, "message": f"Unknown Windows utility '{utility}'."}


def request_power_action(action: str) -> Dict[str, Any]:
    """Require explicit user confirmation for lock, shutdown, or restart."""
    act = action.strip().lower()
    if act not in ("lock", "shutdown", "restart"):
        return {"ok": False, "message": f"Unsupported power action '{action}'."}

    descriptions = {
        "lock": "Lock your Windows workstation immediately",
        "shutdown": "Shut down this Windows computer",
        "restart": "Restart this Windows computer",
    }
    return request_pc_confirmation(
        action_type=f"{act}_pc",
        description=descriptions[act],
        payload={"action": act},
        risk_level="critical" if act in ("shutdown", "restart") else "high",
    )


def execute_power_action(action: str) -> Dict[str, Any]:
    """Execute a confirmed lock, shutdown, or restart action."""
    get_security_manager().assert_active()
    act = action.strip().lower()
    log_audit_event(f"pc_{act}", "executed", {"action": act}, risk_level="critical")
    get_pc_history().record_action(f"{act}_pc", "workstation", "success", f"Executed {act}")

    if act == "lock":
        ok = bool(ctypes.windll.user32.LockWorkStation())
        return {
            "ok": ok,
            "message": "Workstation locked, Sir." if ok else "Failed to lock workstation.",
        }
    if act == "shutdown":
        subprocess.Popen(["shutdown", "/s", "/t", "5"], shell=False)
        return {"ok": True, "message": "System shutdown initiated (5 second delay), Sir."}
    if act == "restart":
        subprocess.Popen(["shutdown", "/r", "/t", "5"], shell=False)
        return {"ok": True, "message": "System restart initiated (5 second delay), Sir."}
    return {"ok": False, "message": f"Unknown power action '{act}'."}


__all__ = [
    "capture_screenshot",
    "execute_power_action",
    "get_full_system_status",
    "get_volume_status",
    "open_windows_utility",
    "request_power_action",
    "request_screenshot_confirmation",
    "set_mute",
    "set_volume",
]
