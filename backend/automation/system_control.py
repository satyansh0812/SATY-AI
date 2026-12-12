"""Windows system monitoring, volume control, and permission-gated screenshots."""

from __future__ import annotations

import platform
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import psutil

from backend.config import get_settings
from backend.utils.audit_log import log_audit_event
from backend.utils.security import get_security_manager


def get_system_telemetry() -> Dict[str, Any]:
    """Collect real-time CPU, RAM, disk, battery, and uptime metrics via psutil."""
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\")
    cpu_percent = psutil.cpu_percent(interval=0.1)
    boot_ts = psutil.boot_time()
    uptime_seconds = max(0, int(time.time() - boot_ts))

    battery_info: Optional[Dict[str, Any]] = None
    try:
        batt = psutil.sensors_battery()
        if batt is not None:
            battery_info = {
                "percent": round(batt.percent, 1),
                "power_plugged": bool(batt.power_plugged),
                "secs_left": batt.secsleft if batt.secsleft >= 0 else None,
            }
    except Exception:
        battery_info = None

    net = psutil.net_io_counters()
    return {
        "hostname": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "architecture": platform.machine(),
        "cpu_percent": round(cpu_percent, 1),
        "cpu_cores": psutil.cpu_count(logical=True),
        "memory_percent": round(vm.percent, 1),
        "memory_used_gb": round(vm.used / (1024 ** 3), 2),
        "memory_total_gb": round(vm.total / (1024 ** 3), 2),
        "disk_percent": round(disk.percent, 1),
        "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        "disk_total_gb": round(disk.total / (1024 ** 3), 2),
        "battery": battery_info,
        "uptime_seconds": uptime_seconds,
        "net_bytes_sent": net.bytes_sent,
        "net_bytes_recv": net.bytes_recv,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _get_volume_interface():
    """Return Windows Core Audio IAudioEndpointVolume interface via pycaw."""
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    comtypes.CoInitialize()
    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):
        return speakers.EndpointVolume
    interface = speakers.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
    return interface.QueryInterface(IAudioEndpointVolume)


def get_volume_status() -> Dict[str, Any]:
    try:
        vol = _get_volume_interface()
        level = round(vol.GetMasterVolumeLevelScalar() * 100)
        muted = bool(vol.GetMute())
        return {"ok": True, "volume": level, "muted": muted}
    except Exception as exc:
        return {"ok": False, "volume": None, "muted": None, "error": str(exc)}


def set_volume(level_percent: int) -> Dict[str, Any]:
    sec = get_security_manager()
    sec.assert_active()

    clamped = max(0, min(100, int(level_percent)))
    try:
        vol = _get_volume_interface()
        vol.SetMasterVolumeLevelScalar(clamped / 100.0, None)
        if clamped > 0:
            vol.SetMute(0, None)
        log_audit_event("set_volume", "success", {"volume": clamped}, risk_level="low")
        return {"ok": True, "volume": clamped, "muted": False, "message": f"Volume set to {clamped}%, Sir."}
    except Exception as exc:
        return {"ok": False, "message": f"Could not adjust system volume: {exc}"}


def set_mute(muted: bool) -> Dict[str, Any]:
    sec = get_security_manager()
    sec.assert_active()

    try:
        vol = _get_volume_interface()
        vol.SetMute(1 if muted else 0, None)
        state = "muted" if muted else "unmuted"
        log_audit_event("set_mute", "success", {"muted": muted}, risk_level="low")
        return {"ok": True, "muted": muted, "message": f"System audio {state}, Sir."}
    except Exception as exc:
        return {"ok": False, "message": f"Could not change mute state: {exc}"}


def request_screenshot_confirmation() -> Dict[str, Any]:
    sec = get_security_manager()
    sec.assert_active()
    pending = sec.create_confirmation(
        action_type="take_screenshot",
        description="Capture a screenshot of the current desktop screen and save it locally.",
        payload={},
        risk_level="medium",
    )
    return {
        "ok": False,
        "requires_confirmation": True,
        "confirmation": pending.to_dict(),
        "message": "Taking a screenshot requires your explicit permission, Sir.",
    }


def capture_screenshot(analyze: bool = False) -> Dict[str, Any]:
    """Capture desktop screenshot after user approval."""
    sec = get_security_manager()
    sec.assert_active()

    settings = get_settings()
    settings.ensure_directories()
    filename = f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    target: Path = settings.screenshots_dir / filename

    try:
        from PIL import ImageGrab

        img = ImageGrab.grab()
        img.save(target, format="PNG")
        log_audit_event("capture_screenshot", "success", {"path": str(target)}, risk_level="medium")
        return {
            "ok": True,
            "path": str(target),
            "filename": filename,
            "width": img.width,
            "height": img.height,
            "analyze": analyze,
            "message": f"Screenshot captured and saved to {filename}, Sir.",
        }
    except Exception as exc:
        log_audit_event("capture_screenshot", "error", {"error": str(exc)}, risk_level="medium")
        return {"ok": False, "message": f"Screenshot failed: {exc}"}
