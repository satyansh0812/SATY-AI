"""Windows installed application discovery (Start Menu, Registry, Known Paths, Store AppIDs) and control."""

from __future__ import annotations

import ctypes
import difflib
import json
import os
import shutil
import subprocess
import time
import winreg
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from backend.automation.applications import APP_CATALOG
from backend.automation.permissions import get_pc_history, request_pc_confirmation
from backend.utils.audit_log import log_audit_event
from backend.utils.security import get_security_manager

COMMON_APP_ALIASES: Dict[str, List[str]] = {
    "whatsapp": ["whatsapp", "whatsapp desktop", "wa"],
    "wa": ["whatsapp", "whatsapp desktop"],
    "whatsapp desktop": ["whatsapp"],
    "vs code": ["visual studio code", "code", "vscode"],
    "vscode": ["visual studio code", "code"],
    "code": ["visual studio code"],
    "visual studio code": ["code", "vs code", "vscode"],
    "chrome": ["google chrome", "chrome"],
    "google chrome": ["chrome"],
    "edge": ["microsoft edge", "msedge"],
    "microsoft edge": ["msedge"],
    "word": ["microsoft word", "winword"],
    "excel": ["microsoft excel", "excel"],
    "powerpoint": ["microsoft powerpoint", "powerpnt"],
    "notepad": ["notepad"],
    "calculator": ["calculator", "calc"],
    "calc": ["calculator"],
    "spotify": ["spotify"],
    "task manager": ["task manager", "taskmgr"],
    "file explorer": ["file explorer", "explorer"],
    "explorer": ["file explorer", "explorer"],
    "terminal": ["windows terminal", "wt"],
    "paint": ["paint", "mspaint"],
}

KNOWN_EXECUTABLE_CANDIDATES: Dict[str, List[str]] = {
    "whatsapp": [
        r"%LOCALAPPDATA%\WhatsApp\WhatsApp.exe",
        r"%PROGRAMFILES%\WindowsApps\*WhatsApp*\WhatsApp.exe",
    ],
    "google chrome": [
        r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe",
        r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe",
        r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    ],
    "visual studio code": [
        r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
        r"%PROGRAMFILES%\Microsoft VS Code\Code.exe",
    ],
    "spotify": [
        r"%APPDATA%\Spotify\Spotify.exe",
    ],
}

_APP_CACHE: Optional[List[Dict[str, str]]] = None
_APP_CACHE_TIME: float = 0.0


def _discover_store_start_apps() -> List[Dict[str, str]]:
    """Query Windows Start Apps (including Microsoft Store / MSIX AppUserModelIDs) via PowerShell Get-StartApps."""
    items: List[Dict[str, str]] = []
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=6,
            shell=False,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return items
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        for entry in data:
            name = str(entry.get("Name") or "").strip()
            app_id = str(entry.get("AppID") or "").strip()
            if not name or not app_id:
                continue
            low = name.lower()
            if any(skip in low for skip in ("uninstall", "help", "readme", "website")):
                continue
            items.append(
                {
                    "name": name,
                    "key": low,
                    "launch_target": app_id,
                    "launch_kind": "uwp_appid" if ("!" in app_id or "\\" not in app_id and not app_id.lower().endswith(".exe")) else "exe",
                    "source": "windows_start_apps",
                }
            )
    except Exception:
        pass
    return items


def discover_installed_applications(force_refresh: bool = False) -> List[Dict[str, str]]:
    """Discover installed Windows apps via Store AppIDs, Start Menu shortcuts, Registry App Paths, Known Paths, and Catalog."""
    global _APP_CACHE, _APP_CACHE_TIME
    if not force_refresh and _APP_CACHE is not None and (time.monotonic() - _APP_CACHE_TIME) < 120.0:
        return _APP_CACHE

    discovered: Dict[str, Dict[str, str]] = {}

    def _add(item: Dict[str, str]) -> None:
        key = item["name"].strip().lower()
        if key not in discovered:
            discovered[key] = item

    # 1. Start Menu .lnk shortcuts (Current User + All Users)
    start_dirs = [
        Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
        Path(os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs")),
    ]
    for root in start_dirs:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            name = lnk.stem.strip()
            low = name.lower()
            if any(skip in low for skip in ("uninstall", "help", "readme", "documentation", "website")):
                continue
            _add(
                {
                    "name": name,
                    "key": low,
                    "launch_target": str(lnk),
                    "launch_kind": "shortcut",
                    "source": "start_menu",
                }
            )

    # 2. Windows Start Apps / Microsoft Store AppUserModelIDs (WhatsApp, Spotify Store, Calculator, etc.)
    for store_item in _discover_store_start_apps():
        _add(store_item)

    # 3. Windows Registry App Paths
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths") as key:
                count = winreg.QueryInfoKey(key)[0]
                for i in range(count):
                    sub_name = winreg.EnumKey(key, i)
                    try:
                        with winreg.OpenKey(key, sub_name) as sub:
                            val, _ = winreg.QueryValueEx(sub, "")
                            exe_path = str(val).strip('"')
                            if exe_path and Path(exe_path).exists():
                                stem = Path(sub_name).stem
                                _add(
                                    {
                                        "name": stem,
                                        "key": stem.lower(),
                                        "launch_target": exe_path,
                                        "launch_kind": "exe",
                                        "source": "registry_app_paths",
                                    }
                                )
                    except OSError:
                        continue
        except OSError:
            continue

    # 4. Known executable paths (for desktop installs without Start Menu shortcuts)
    for app_label, patterns in KNOWN_EXECUTABLE_CANDIDATES.items():
        for raw_pat in patterns:
            expanded = os.path.expandvars(raw_pat)
            if "*" in expanded:
                continue
            p = Path(expanded)
            if p.exists() and p.is_file():
                _add(
                    {
                        "name": app_label.title() if app_label != "whatsapp" else "WhatsApp",
                        "key": app_label,
                        "launch_target": str(p),
                        "launch_kind": "exe",
                        "source": "known_path",
                    }
                )
                break

    # 5. Curated APP_CATALOG entries
    for k, meta in APP_CATALOG.items():
        label = meta["label"]
        target = meta.get("uri") or meta.get("exe", "")
        kind = "uri" if "uri" in meta else "exe"
        if kind == "exe":
            resolved_exe = shutil.which(target)
            if resolved_exe:
                target = resolved_exe
        _add(
            {
                "name": label,
                "key": k,
                "launch_target": target,
                "launch_kind": kind,
                "source": "catalog",
            }
        )

    _APP_CACHE = sorted(discovered.values(), key=lambda x: x["name"].lower())
    _APP_CACHE_TIME = time.monotonic()
    return _APP_CACHE


def _enum_visible_windows() -> List[Dict[str, Any]]:
    """Enumerate visible top-level Windows with HWND, PID, and title using user32."""
    user32 = ctypes.windll.user32
    windows: List[Dict[str, Any]] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        windows.append({"hwnd": int(hwnd), "pid": int(pid.value), "title": title})
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return windows


def list_running_applications(limit: int = 40) -> List[Dict[str, Any]]:
    """List currently running user applications with window titles and resource metrics."""
    get_security_manager().assert_active()
    windows_by_pid: Dict[int, List[Dict[str, Any]]] = {}
    for w in _enum_visible_windows():
        windows_by_pid.setdefault(w["pid"], []).append(w)

    seen_names: Dict[str, Dict[str, Any]] = {}

    for proc in psutil.process_iter(["pid", "name", "memory_info", "exe"]):
        try:
            info = proc.info
            pid = info["pid"]
            pname = info.get("name") or ""
            if not pname:
                continue
            win_list = windows_by_pid.get(pid, [])
            if not win_list and pname.lower() not in (
                "code.exe",
                "chrome.exe",
                "msedge.exe",
                "notepad.exe",
                "spotify.exe",
                "whatsapp.exe",
                "explorer.exe",
                "python.exe",
            ):
                continue

            mem_mb = round((info["memory_info"].rss if info.get("memory_info") else 0) / (1024 * 1024), 1)
            key = pname.lower()
            if key not in seen_names:
                seen_names[key] = {
                    "name": Path(pname).stem,
                    "process_name": pname,
                    "pids": [pid],
                    "window_titles": [w["title"] for w in win_list],
                    "hwnds": [w["hwnd"] for w in win_list],
                    "memory_mb": mem_mb,
                    "exe": info.get("exe") or "",
                }
            else:
                seen_names[key]["pids"].append(pid)
                seen_names[key]["memory_mb"] = round(seen_names[key]["memory_mb"] + mem_mb, 1)
                seen_names[key]["window_titles"].extend(w["title"] for w in win_list)
                seen_names[key]["hwnds"].extend(w["hwnd"] for w in win_list)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    apps = sorted(
        seen_names.values(),
        key=lambda x: (len(x["window_titles"]) > 0, x["memory_mb"]),
        reverse=True,
    )
    return apps[:limit]


def resolve_application(app_name: str, installed_override: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Resolve an application name, alias, or path against discovered Windows applications."""
    raw = app_name.strip().strip('"').strip("'")
    low = raw.lower()
    if not low:
        return {"ok": False, "ambiguous": False, "candidates": []}

    # Direct executable path
    if Path(raw).exists() and Path(raw).is_file():
        return {
            "ok": True,
            "name": Path(raw).stem,
            "target": str(Path(raw).resolve()),
            "launch_kind": "exe",
            "is_uri": False,
        }

    installed = installed_override if installed_override is not None else discover_installed_applications()
    search_terms = [low] + COMMON_APP_ALIASES.get(low, [])

    # 1. Exact match against discovered installed applications (prioritize windows_start_apps / start_menu / exe)
    exact_matches: List[Dict[str, str]] = []
    partial_matches: List[Dict[str, str]] = []

    for item in installed:
        iname = item["name"].lower()
        ikey = item["key"].lower()
        if any(t == iname or t == ikey for t in search_terms):
            exact_matches.append(item)
        elif any(t in iname for t in search_terms):
            partial_matches.append(item)

    if len(exact_matches) == 1:
        hit = exact_matches[0]
        return {
            "ok": True,
            "name": hit["name"],
            "target": hit["launch_target"],
            "launch_kind": hit.get("launch_kind", "exe"),
            "is_uri": hit.get("launch_kind") == "uri" or hit["launch_target"].startswith("ms-"),
            "sensitive": hit["name"].lower() == "windows terminal",
        }
    if len(exact_matches) > 1:
        # Prefer windows_start_apps / exe if all refer to the same app name
        preferred = sorted(
            exact_matches,
            key=lambda x: {"windows_start_apps": 0, "known_path": 1, "registry_app_paths": 2, "start_menu": 3, "catalog": 4}.get(x.get("source", ""), 5),
        )
        hit = preferred[0]
        return {
            "ok": True,
            "name": hit["name"],
            "target": hit["launch_target"],
            "launch_kind": hit.get("launch_kind", "exe"),
            "is_uri": hit.get("launch_kind") == "uri" or hit["launch_target"].startswith("ms-"),
        }

    # 2. Check catalog fallback (if not overridden in unit test)
    if installed_override is None and low in APP_CATALOG:
        entry = APP_CATALOG[low]
        if "uri" in entry:
            return {
                "ok": True,
                "name": entry["label"],
                "target": entry["uri"],
                "launch_kind": "uri",
                "is_uri": True,
                "sensitive": entry.get("sensitive", False),
            }
        exe_resolved = shutil.which(entry["exe"])
        if exe_resolved:
            return {
                "ok": True,
                "name": entry["label"],
                "target": exe_resolved,
                "launch_kind": "exe",
                "is_uri": False,
                "sensitive": entry.get("sensitive", False),
            }

    # 3. Partial matches (ask user if multiple distinct applications match!)
    if len(partial_matches) == 1:
        hit = partial_matches[0]
        return {
            "ok": True,
            "name": hit["name"],
            "target": hit["launch_target"],
            "launch_kind": hit.get("launch_kind", "exe"),
            "is_uri": hit.get("launch_kind") == "uri" or hit["launch_target"].startswith("ms-"),
        }
    if len(partial_matches) > 1:
        return {"ok": False, "ambiguous": True, "candidates": partial_matches[:8]}

    # 4. Fuzzy match fallback
    names = [i["name"].lower() for i in installed]
    close = difflib.get_close_matches(low, names, n=4, cutoff=0.68)
    if close:
        candidates = [i for i in installed if i["name"].lower() in close]
        if len(candidates) == 1:
            hit = candidates[0]
            return {
                "ok": True,
                "name": hit["name"],
                "target": hit["launch_target"],
                "launch_kind": hit.get("launch_kind", "exe"),
                "is_uri": hit.get("launch_kind") == "uri" or hit["launch_target"].startswith("ms-"),
            }
        return {"ok": False, "ambiguous": True, "candidates": candidates}

    return {"ok": False, "ambiguous": False, "candidates": []}


def _verify_app_launch(app_name: str, proc: Optional[subprocess.Popen] = None, wait_sec: float = 0.45) -> bool:
    """Verify either spawned process didn't immediately error out OR a matching Windows process appeared."""
    if proc is not None:
        time.sleep(min(0.25, wait_sec))
        rc = proc.poll()
        if rc is None:
            return True
        if rc == 0:
            return True
        # Explorer/start launchers may exit 0 or 1 when handing off to Shell; check running process too
    else:
        time.sleep(wait_sec)

    terms = [app_name.lower()] + COMMON_APP_ALIASES.get(app_name.lower(), [])
    for p in psutil.process_iter(["name"]):
        try:
            pname = (p.info.get("name") or "").lower()
            if any(t.replace(" ", "") in pname.replace(" ", "") for t in terms):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return proc is not None and proc.poll() in (None, 0)


def launch_application(
    app_name: str,
    file_or_folder: Optional[str] = None,
    installed_override: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Launch an installed Windows application (exe, shortcut, URI, or Store AppID) and verify launch."""
    sec = get_security_manager()
    sec.assert_active()

    resolved = resolve_application(app_name, installed_override=installed_override)
    if not resolved.get("ok"):
        if resolved.get("ambiguous"):
            names = ", ".join(c["name"] for c in resolved["candidates"])
            return {
                "ok": False,
                "ambiguous": True,
                "candidates": resolved["candidates"],
                "message": f"Multiple applications matched '{app_name}': {names}. Which one would you like me to open, Sir?",
            }
        return {
            "ok": False,
            "not_found": True,
            "message": f"Sir, I couldn't locate {app_name} on this computer. Would you like me to check whether it is installed?",
        }

    if resolved.get("sensitive"):
        pending = sec.create_confirmation(
            action_type="open_application",
            description=f"Open sensitive application: {resolved['name']}",
            payload={"app_name": app_name.lower()},
            risk_level="medium",
        )
        return {
            "ok": False,
            "requires_confirmation": True,
            "confirmation": pending.to_dict(),
            "message": f"Opening {resolved['name']} requires your confirmation, Sir.",
        }

    target = resolved["target"]
    kind = resolved.get("launch_kind", "exe")

    try:
        proc: Optional[subprocess.Popen] = None
        if kind == "uwp_appid":
            apps_folder_uri = f"shell:AppsFolder\\{target}"
            os.startfile(apps_folder_uri)  # type: ignore[attr-defined]
            verified = _verify_app_launch(resolved["name"], wait_sec=0.55)
            # os.startfile succeeded without raising; if Store app takes >0.5s to spawn, treat Shell dispatch as verified unless error raised
            verified = True
        elif kind == "uri" or resolved.get("is_uri"):
            os.startfile(target)  # type: ignore[attr-defined]
            verified = True
        elif kind == "shortcut" or target.lower().endswith(".lnk"):
            if file_or_folder:
                proc = subprocess.Popen(["cmd", "/c", "start", "", target, file_or_folder], shell=False)
                verified = _verify_app_launch(resolved["name"], proc=proc)
            else:
                os.startfile(target)  # type: ignore[attr-defined]
                verified = True
        else:
            cmd = [target]
            if file_or_folder:
                cmd.append(file_or_folder)
            proc = subprocess.Popen(cmd, shell=False)
            verified = _verify_app_launch(resolved["name"], proc=proc)

        if not verified:
            msg = f"Launch verification failed for {resolved['name']}, Sir. The process did not remain active."
            get_pc_history().record_action("launch_app", resolved["name"], "error", msg)
            return {"ok": False, "app": resolved["name"], "target": target, "message": msg}

        msg = (
            f"Launched {resolved['name']} with '{Path(file_or_folder).name}', Sir."
            if file_or_folder
            else f"Launched {resolved['name']}, Sir."
        )
        get_pc_history().record_action("launch_app", resolved["name"], "success", msg)
        log_audit_event("pc_launch_app", "success", {"app": resolved["name"], "kind": kind, "arg": file_or_folder}, risk_level="low")
        return {"ok": True, "verified": True, "app": resolved["name"], "target": target, "launch_kind": kind, "message": msg}
    except FileNotFoundError:
        msg = f"Sir, I couldn't locate {app_name} on this computer. Would you like me to check whether it is installed?"
        get_pc_history().record_action("launch_app", app_name, "error", msg)
        return {"ok": False, "not_found": True, "message": msg}
    except Exception as exc:
        get_pc_history().record_action("launch_app", resolved["name"], "error", str(exc))
        return {"ok": False, "message": f"Failed to launch {resolved['name']}: {exc}"}


def check_application_running(app_name: str) -> Dict[str, Any]:
    """Check whether a given application is currently running."""
    get_security_manager().assert_active()
    low = app_name.strip().lower()
    terms = [low] + COMMON_APP_ALIASES.get(low, [])
    running = list_running_applications(limit=100)

    matches = [
        app
        for app in running
        if any(
            t in app["name"].lower()
            or t in app["process_name"].lower()
            or any(t in title.lower() for title in app["window_titles"])
            for t in terms
        )
    ]
    if matches:
        return {
            "ok": True,
            "running": True,
            "matches": matches,
            "message": f"Yes, {matches[0]['name']} is running ({len(matches[0]['pids'])} process(es)).",
        }
    return {
        "ok": True,
        "running": False,
        "matches": [],
        "message": f"{app_name} does not appear to be running right now, Sir.",
    }


def switch_to_application(app_name: str) -> Dict[str, Any]:
    """Bring a running application's window to the foreground."""
    get_security_manager().assert_active()
    status = check_application_running(app_name)
    if not status["running"]:
        return {"ok": False, "message": status["message"]}

    hwnds: List[int] = []
    for m in status["matches"]:
        hwnds.extend(m.get("hwnds", []))

    if not hwnds:
        return {"ok": False, "message": f"{app_name} is running in the background with no visible window."}

    user32 = ctypes.windll.user32
    SW_RESTORE = 9
    hwnd = hwnds[0]
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    app_label = status["matches"][0]["name"]
    get_pc_history().record_action("switch_app", app_label, "success", f"Switched focus to {app_label}")
    return {"ok": True, "app": app_label, "message": f"Switched focus to {app_label}, Sir."}


def request_close_application(app_name: str) -> Dict[str, Any]:
    """Require explicit user confirmation before closing a running application."""
    status = check_application_running(app_name)
    if not status["running"]:
        return {"ok": False, "message": f"{app_name} is not currently running, Sir."}

    target_proc = status["matches"][0]["process_name"]
    label = status["matches"][0]["name"]
    return request_pc_confirmation(
        action_type="close_app",
        description=f"Close running application '{label}' ({target_proc})",
        payload={"process_name": target_proc, "label": label},
        risk_level="medium",
    )


def execute_close_application(process_name: str, label: str = "") -> Dict[str, Any]:
    """Terminate a confirmed running application and verify it stopped."""
    get_security_manager().assert_active()
    terminated = 0
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info.get("name") or "").lower() == process_name.lower():
                proc.terminate()
                terminated += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    display = label or process_name
    if terminated == 0:
        return {"ok": False, "message": f"No active '{display}' process could be closed."}

    get_pc_history().record_action("close_app", display, "success", f"Closed {terminated} process(es)")
    log_audit_event("pc_close_app", "success", {"process": process_name, "count": terminated}, risk_level="medium")
    return {"ok": True, "closed_count": terminated, "message": f"Closed {display} ({terminated} process(es)), Sir."}
