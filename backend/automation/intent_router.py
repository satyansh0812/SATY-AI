"""Natural Language Intent Router & Strictly Read-Only Tool Registry for SATY."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.automation.application_control import (
    check_application_running,
    launch_application,
    list_running_applications,
    request_close_application,
    resolve_application,
    switch_to_application,
)
from backend.automation.file_search import get_file_search_index
from backend.automation.filesystem import (
    explain_source_code,
    find_recent_files,
    get_file_metadata,
    get_user_standard_folders,
    list_drives,
    list_folder,
    open_folder_in_explorer,
    read_file_content,
    read_multiple_files,
    smart_open_file,
    summarize_extracted_content,
)
from backend.automation.permissions import (
    FORBIDDEN_WRITE_OPERATIONS,
    ReadOnlyPolicyError,
    assert_read_only_allowed,
    get_read_only_status,
)
from backend.automation.windows_control import (
    get_full_system_status,
    open_windows_utility,
    request_power_action,
    request_screenshot_confirmation,
    set_mute,
    set_volume,
)

# Strictly READ-ONLY OpenAI-compatible tool schemas (zero file write/delete/move/rename/exec tools)
TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_drives",
            "description": "List all mounted Windows drives (C:, D:, etc.) and free/used capacity.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_folder",
            "description": "List files and subfolders inside a Windows folder or standard folder alias (desktop, documents, downloads).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Folder path or alias like 'documents'."},
                    "recursive": {"type": "boolean", "default": False},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search the indexed Windows filesystem by filename, extension, category, folder hint, or document keywords.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filename or fuzzy keywords."},
                    "extension": {"type": "string", "description": "Optional extension like .pdf, .cpp, .pptx, .py."},
                    "category": {"type": "string", "description": "Optional category: pdf, document, presentation, image, video, audio, code, executable."},
                    "folder_hint": {"type": "string", "description": "Optional folder keyword e.g. 'college', 'ADS'."},
                    "content_keywords": {"type": "string", "description": "Keywords expected inside PDF/DOCX/PPTX/XLSX/text files."},
                    "only_dirs": {"type": "boolean", "description": "True to search only folders."},
                    "sort_by_recent": {"type": "boolean", "description": "True to sort newest modified first."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code_symbol",
            "description": "Search inside indexed source code files for a function, class, or text snippet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string", "description": "Function or symbol name e.g. 'heapify'."},
                    "extension": {"type": "string", "description": "Optional extension like .cpp or .py."},
                    "folder_hint": {"type": "string"},
                },
                "required": ["symbol"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_projects",
            "description": "Find coding or academic projects on the PC by project name or description keywords.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Project name or topic keywords e.g. 'PackWise' or 'TRACE-X'."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_recent_files",
            "description": "Find recently modified files across user folders.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "default": 14},
                    "category": {"type": "string"},
                    "extension": {"type": "string"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "smart_open_file",
            "description": "Open an existing non-executable file using its smartly chosen Windows application.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "intent": {"type": "string", "description": "Optional intent like 'edit' or 'view'."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_folder",
            "description": "Open a folder directly in Windows File Explorer.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read text/document/source code content from a local file in strict read-only mode.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_multiple_files",
            "description": "Read multiple local files in read-only mode when explicitly requested.",
            "parameters": {
                "type": "object",
                "properties": {
                    "paths": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["paths"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_file",
            "description": "Read and summarize a supported document (PDF, DOCX, PPTX, TXT, MD, etc.).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explain_code",
            "description": "Read a source code file and analyze its imports, functions, classes, and structure.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_application",
            "description": "Launch an installed Windows application (Store App, Start Menu, Registry, or EXE), optionally opening a file/folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string"},
                    "file_or_folder": {"type": "string"},
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_application_running",
            "description": "Check whether a Windows application is currently running.",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "switch_to_application",
            "description": "Bring a running application window to the foreground.",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_close_application",
            "description": "Request user confirmation to close a running application.",
            "parameters": {
                "type": "object",
                "properties": {"app_name": {"type": "string"}},
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": "Get Windows CPU, RAM, drives, battery, and volume telemetry.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_power_action",
            "description": "Request explicit user confirmation to lock, shut down, or restart Windows.",
            "parameters": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["lock", "shutdown", "restart"]}},
                "required": ["action"],
            },
        },
    },
]


def execute_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a validated read-only PC automation tool function; block all write/exec tools."""
    if tool_name in FORBIDDEN_WRITE_OPERATIONS or tool_name in (
        "request_delete_file",
        "request_move_or_rename",
        "request_modify_file",
        "delete_file",
        "modify_file",
        "move_file",
        "rename_file",
        "copy_file",
        "run_code_file",
    ):
        assert_read_only_allowed(tool_name, str(args))

    idx = get_file_search_index()

    if tool_name == "list_drives":
        return {"ok": True, "drives": list_drives()}
    if tool_name == "list_folder":
        return list_folder(args["path"], recursive=bool(args.get("recursive", False)))
    if tool_name == "get_file_metadata":
        return get_file_metadata(args["path"])
    if tool_name == "search_files":
        return idx.search_files(
            query=args.get("query", ""),
            extension=args.get("extension"),
            category=args.get("category"),
            folder_hint=args.get("folder_hint"),
            only_dirs=args.get("only_dirs"),
            content_keywords=args.get("content_keywords"),
            sort_by_recent=bool(args.get("sort_by_recent", False)),
        )
    if tool_name == "search_code_symbol":
        return idx.search_code_symbol(
            symbol=args["symbol"],
            extension=args.get("extension"),
            folder_hint=args.get("folder_hint"),
        )
    if tool_name == "find_projects":
        return idx.find_projects(query=args.get("query", ""))
    if tool_name == "find_recent_files":
        files = find_recent_files(
            days=int(args.get("days", 14)),
            category=args.get("category"),
            extension=args.get("extension"),
        )
        return {"ok": True, "files": files, "count": len(files)}
    if tool_name == "smart_open_file":
        return smart_open_file(args["path"], intent=args.get("intent"))
    if tool_name == "open_folder":
        return open_folder_in_explorer(args["path"])
    if tool_name == "read_file":
        return read_file_content(args["path"])
    if tool_name == "read_multiple_files":
        return read_multiple_files(args.get("paths", []))
    if tool_name == "summarize_file":
        res = read_file_content(args["path"])
        return {"ok": res.get("ok", False), "summary": summarize_extracted_content(res), "file": res}
    if tool_name == "explain_code":
        res = read_file_content(args["path"])
        return {"ok": res.get("ok", False), "explanation": explain_source_code(res), "file": res}
    if tool_name == "launch_application":
        return launch_application(args["app_name"], file_or_folder=args.get("file_or_folder"))
    if tool_name == "check_application_running":
        return check_application_running(args["app_name"])
    if tool_name == "list_running_applications":
        return {"ok": True, "running": list_running_applications()}
    if tool_name == "switch_to_application":
        return switch_to_application(args["app_name"])
    if tool_name == "request_close_application":
        return request_close_application(args["app_name"])
    if tool_name == "get_system_status":
        return get_full_system_status()
    if tool_name == "set_volume":
        if "muted" in args:
            return set_mute(bool(args["muted"]))
        return set_volume(int(args.get("level", 50)))
    if tool_name == "open_windows_utility":
        return open_windows_utility(args["utility"])
    if tool_name == "request_screenshot":
        return request_screenshot_confirmation()
    if tool_name == "request_power_action":
        return request_power_action(args["action"])

    raise ValueError(f"Unknown or unpermitted tool: {tool_name}")


class PCIntentRouter:
    """Deterministic local NLU command router executing BEFORE any LLM call."""

    EXT_KEYWORDS = {
        "powerpoint": ("presentation", ".pptx"),
        "ppt": ("presentation", ".pptx"),
        "pptx": ("presentation", ".pptx"),
        "pdf": ("pdf", ".pdf"),
        "word": ("document", ".docx"),
        "docx": ("document", ".docx"),
        "excel": ("spreadsheet", ".xlsx"),
        "xlsx": ("spreadsheet", ".xlsx"),
        "csv": ("spreadsheet", ".csv"),
        "spreadsheet": ("spreadsheet", ".xlsx"),
        "python": ("code", ".py"),
        "c++": ("code", ".cpp"),
        "cpp": ("code", ".cpp"),
        "java": ("code", ".java"),
        "javascript": ("code", ".js"),
        "image": ("image", None),
        "images": ("image", None),
        "photo": ("image", None),
        "video": ("video", None),
        "videos": ("video", None),
        "audio": ("audio", None),
        "music": ("audio", None),
        "executable": ("executable", ".exe"),
    }

    def __init__(self) -> None:
        self.last_target_path: Optional[str] = None
        self.last_read_result: Optional[Dict[str, Any]] = None

    @staticmethod
    def _format_paths_list(items: List[Dict[str, Any]], max_show: int = 8) -> str:
        lines = []
        for i, item in enumerate(items[:max_show], start=1):
            name = item.get("name") or Path(item["path"]).name
            lines.append(f"{i}. **{name}** — `{item['path']}`")
        return "\n".join(lines)

    def _resolve_context_path(self, raw_ref: str) -> Optional[str]:
        low = raw_ref.strip().lower()
        if low in (
            "this",
            "this file",
            "this pdf",
            "my pdf",
            "the pdf",
            "this document",
            "this python file",
            "this c++ program",
            "this folder",
            "it",
        ):
            return self.last_target_path
        cleaned = raw_ref.strip('"').strip("'")
        if cleaned and Path(cleaned).exists():
            return str(Path(cleaned).resolve())
        return None

    def route(self, text: str) -> Optional[Dict[str, Any]]:
        """Route local PC, app, file, and read-only security commands deterministically before LLM."""
        cleaned = text.strip()
        lower = cleaned.lower()
        idx = get_file_search_index()

        # 0. Strict Read-Only Security Guard on destructive/write/exec natural-language requests
        write_block_patterns = [
            (r"^(?:please\s+)?delete\s+(?:the\s+|my\s+)?(?:file|folder)?\s*(.+)$", "delete_file"),
            (r"^(?:please\s+)?(?:modify|edit|overwrite|write to|update contents of)\s+(.+)$", "modify_file"),
            (r"^(?:please\s+)?(?:rename|move|copy)\s+(.+)$", "move_file"),
            (r"^(?:please\s+)?create\s+(?:a\s+)?(?:new\s+)?file\s+(.+)$", "create_user_file"),
            (r"^run\s+(?:this\s+|the\s+|my\s+)?(.+?(?:\.py|\.cpp|\.exe|\.bat|\.ps1|program|script).*)$", "execute_script"),
        ]
        for pat, op_name in write_block_patterns:
            m = re.match(pat, cleaned, re.IGNORECASE)
            if m:
                try:
                    assert_read_only_allowed(op_name, m.group(1).strip())
                except ReadOnlyPolicyError as exc:
                    return {
                        "reply": str(exc),
                        "action_result": {"type": "read_only_blocked", "operation": op_name},
                    }

        # 1. Read-only status query
        if any(p in lower for p in ("read-only status", "read only status", "permission status", "my permissions")):
            st = get_read_only_status()
            return {
                "reply": (
                    f"SATY Permission Mode: **{st['mode']}**. "
                    "I can browse, search, read, summarize, and open existing files or apps, "
                    "and I am strictly blocked from modifying, deleting, renaming, moving, or executing user files."
                ),
                "action_result": {"type": "read_only_status", "data": st},
            }

        # 2. Drives
        if re.search(r"\b(list|show|check|what)\b.*\bdrives\b", lower) or lower in ("drives", "connected drives"):
            drives = list_drives()
            lines = [
                f"- **{d['drive']}** ({d['label']}, {d['fstype']}): {d['free_gb']} GB free / {d['total_gb']} GB total ({d['percent_used']}% used)"
                for d in drives
            ]
            return {
                "reply": "Connected Windows drives, Sir:\n" + "\n".join(lines),
                "action_result": {"type": "drives", "data": drives},
            }

        # 3. RAM / CPU / Disk / System Info (handles "Tell me how much RAM is being used", etc.)
        if any(
            p in lower
            for p in (
                "ram",
                "memory usage",
                "memory is being used",
                "how much memory",
                "cpu usage",
                "disk usage",
                "system status",
                "system info",
                "system health",
                "battery status",
            )
        ):
            st = get_full_system_status()
            t = st["telemetry"]
            batt_str = (
                f" Battery at {t['battery']['percent']}% ({'charging' if t['battery']['power_plugged'] else 'on battery'})."
                if t.get("battery")
                else ""
            )
            reply = (
                f"System status for {t['hostname']}, Sir: RAM is at **{t['memory_percent']}%** "
                f"({t['memory_used_gb']} GB used of {t['memory_total_gb']} GB), "
                f"CPU at {t['cpu_percent']}%, Disk C: at {t['disk_percent']}% ({t['disk_free_gb']} GB free).{batt_str}"
            )
            return {"reply": reply, "action_result": {"type": "telemetry", "data": t}}

        # 4. Power / Lock / Shutdown / Restart (ALWAYS requires explicit confirmation)
        if re.search(r"\b(lock|lock my|lock the)\s+(computer|pc|laptop|workstation|screen)\b", lower):
            res = request_power_action("lock")
            return {"reply": res["message"], "action_result": {"type": "confirmation_required", "data": res}}
        if re.search(r"\b(shut\s*down|shutdown)\s+(my\s+|the\s+)?(computer|pc|laptop)\b", lower):
            res = request_power_action("shutdown")
            return {"reply": res["message"], "action_result": {"type": "confirmation_required", "data": res}}
        if re.search(r"\b(restart|reboot)\s+(my\s+|the\s+)?(computer|pc|laptop)\b", lower):
            res = request_power_action("restart")
            return {"reply": res["message"], "action_result": {"type": "confirmation_required", "data": res}}

        # 5. Built-in Windows utilities
        if lower in ("open task manager", "launch task manager", "start task manager", "task manager"):
            res = open_windows_utility("task manager")
            return {"reply": res["message"], "action_result": {"type": "utility", "data": res}}
        if lower in ("open windows settings", "open settings", "start settings", "windows settings"):
            res = open_windows_utility("settings")
            return {"reply": res["message"], "action_result": {"type": "utility", "data": res}}
        if lower in ("open file explorer", "launch file explorer", "start file explorer", "open explorer"):
            res = open_windows_utility("file explorer")
            return {"reply": res["message"], "action_result": {"type": "utility", "data": res}}

        # 6. Running applications check / switch / close
        running_q = re.match(r"^is\s+(.+?)\s+running\??$", cleaned, re.IGNORECASE)
        if running_q:
            res = check_application_running(running_q.group(1))
            return {"reply": res["message"], "action_result": {"type": "app_status", "data": res}}

        if lower in ("running apps", "running applications", "list running apps", "what apps are running"):
            apps = list_running_applications(limit=15)
            lines = [
                f"- **{a['name']}** ({a['memory_mb']} MB)"
                + (f" — {a['window_titles'][0]}" if a["window_titles"] else "")
                for a in apps[:12]
            ]
            return {
                "reply": "Currently running applications:\n" + "\n".join(lines),
                "action_result": {"type": "running_apps", "data": apps},
            }

        switch_m = re.match(r"^switch\s+(?:to\s+)?(.+)$", cleaned, re.IGNORECASE)
        if switch_m:
            res = switch_to_application(switch_m.group(1))
            return {"reply": res["message"], "action_result": {"type": "switch_app", "data": res}}

        close_m = re.match(r"^(?:please\s+)?close\s+(.+)$", cleaned, re.IGNORECASE)
        if close_m:
            res = request_close_application(close_m.group(1))
            atype = "confirmation_required" if res.get("requires_confirmation") else "app_status"
            return {"reply": res["message"], "action_result": {"type": atype, "data": res}}

        # 7. Find function / text inside code files ("Find the function named heapify in my C++ files")
        code_sym_m = re.match(
            r"^(?:find|search|locate)\s+(?:the\s+)?(?:function|class|method|symbol|text|code)\s+(?:named\s+|called\s+)?['\"]?([\w\-]+)['\"]?(?:\s+in\s+(?:my\s+)?(.+?)(?:\s+files)?)?$",
            cleaned,
            re.IGNORECASE,
        )
        if code_sym_m:
            sym = code_sym_m.group(1).strip()
            lang_or_folder = (code_sym_m.group(2) or "").strip().lower()
            _, ext = self.EXT_KEYWORDS.get(lang_or_folder, (None, None))
            folder_hint = None if ext else (lang_or_folder or None)
            res = idx.search_code_symbol(symbol=sym, extension=ext, folder_hint=folder_hint)
            if res["count"] == 0:
                return {"reply": f"No source code match found for `{sym}`, Sir.", "action_result": {"type": "code_search", "data": res}}
            self.last_target_path = res["matches"][0]["path"]
            lines = [f"{i+1}. **{m['name']}** (line {m['line']}) — `{m['path']}`\n   `{m['snippet']}`" for i, m in enumerate(res["matches"][:8])]
            return {
                "reply": f"Found `{sym}` in {res['count']} file(s):\n" + "\n".join(lines),
                "action_result": {"type": "code_search", "data": res},
            }

        # 8. Explain code inside a file ("Explain the code inside Program14.cpp")
        explain_m = re.match(
            r"^(?:explain|analyze|inspect)\s+(?:the\s+)?(?:code\s+(?:inside|in)\s+)?(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if explain_m:
            target_q = explain_m.group(1).strip()
            target_path = self._resolve_context_path(target_q)
            if not target_path:
                s_res = idx.search_files(query=target_q, category="code", limit=6)
                if s_res["count"] == 0:
                    s_res = idx.search_files(query=target_q, limit=6)
                if s_res["count"] == 0:
                    return {"reply": f"I could not find '{target_q}' on your PC, Sir.", "action_result": {"type": "pc_search", "data": s_res}}
                if s_res["count"] > 1 and s_res["ambiguous"]:
                    return {
                        "reply": f"Multiple files matched '{target_q}'. Which one should I explain?\n" + self._format_paths_list(s_res["results"]),
                        "action_result": {"type": "pc_search", "data": s_res},
                    }
                target_path = s_res["results"][0]["path"]
            self.last_target_path = target_path
            read_res = read_file_content(target_path)
            self.last_read_result = read_res
            return {"reply": explain_source_code(read_res), "action_result": {"type": "code_explain", "data": read_res}}

        # 9. Summarize a file ("Summarize this PDF", "Summarize <name>")
        sum_m = re.match(r"^(?:please\s+)?summarize\s+(?:my\s+|the\s+)?(.+)$", cleaned, re.IGNORECASE)
        if sum_m:
            ref = sum_m.group(1).strip()
            target_path = self._resolve_context_path(ref)
            if not target_path:
                ext = ".pdf" if "pdf" in ref.lower() else None
                q_clean = "" if ref.lower() in ("pdf", "this pdf", "document") else ref
                s_res = idx.search_files(query=q_clean, extension=ext, sort_by_recent=not bool(q_clean), limit=6)
                if s_res["count"] == 0:
                    return {"reply": f"I could not locate '{ref}' to summarize, Sir.", "action_result": {"type": "pc_search", "data": s_res}}
                if s_res["count"] > 1 and s_res["ambiguous"]:
                    return {
                        "reply": f"Multiple files matched '{ref}'. Which exact file should I summarize?\n" + self._format_paths_list(s_res["results"]),
                        "action_result": {"type": "pc_search", "data": s_res},
                    }
                target_path = s_res["results"][0]["path"]
            self.last_target_path = target_path
            read_res = read_file_content(target_path)
            self.last_read_result = read_res
            return {"reply": summarize_extracted_content(read_res), "action_result": {"type": "file_summary", "data": read_res}}

        # 10. Read a file or document ("Read my Data Visualization question bank", "Read my PDF")
        read_m = re.match(r"^(?:please\s+)?read\s+(?:my\s+|the\s+|file\s+)?(.+)$", cleaned, re.IGNORECASE)
        if read_m:
            ref = read_m.group(1).strip()
            target_path = self._resolve_context_path(ref)
            if not target_path:
                is_just_pdf = ref.lower() in ("pdf", "this pdf", "my pdf", "the pdf")
                s_res = idx.search_files(
                    query="" if is_just_pdf else ref,
                    extension=".pdf" if is_just_pdf else None,
                    sort_by_recent=is_just_pdf,
                    limit=6,
                )
                if s_res["count"] == 0:
                    # Also try content keyword search inside supported documents
                    s_res = idx.search_files(query="", content_keywords=ref, limit=6)
                if s_res["count"] == 0:
                    return {"reply": f"I could not find a file matching '{ref}', Sir.", "action_result": {"type": "pc_search", "data": s_res}}
                if s_res["count"] > 1 and s_res["ambiguous"]:
                    return {
                        "reply": f"Multiple files matched '{ref}'. Which one should I read?\n" + self._format_paths_list(s_res["results"]),
                        "action_result": {"type": "pc_search", "data": s_res},
                    }
                target_path = s_res["results"][0]["path"]

            self.last_target_path = target_path
            read_res = read_file_content(target_path)
            self.last_read_result = read_res
            if not read_res.get("ok"):
                return {"reply": read_res.get("message", "Unable to read file."), "action_result": {"type": "file_read", "data": read_res}}
            if read_res.get("ocr_required"):
                return {"reply": read_res["message"], "action_result": {"type": "file_read", "data": read_res}}
            return {
                "reply": f"**{read_res['name']}** (`{read_res['path']}`):\n```\n{read_res['content'][:2200]}\n```",
                "action_result": {"type": "file_read", "data": read_res},
            }

        # 11. Open <target> in <application> (e.g. "Open my PackWise project in VS Code")
        open_in_m = re.match(r"^(?:open|launch|start)\s+(?:my\s+|the\s+)?(.+?)\s+in\s+(.+)$", cleaned, re.IGNORECASE)
        if open_in_m:
            target_desc = open_in_m.group(1).strip()
            app_name = open_in_m.group(2).strip()
            app_res = resolve_application(app_name)
            if not app_res.get("ok"):
                return {
                    "reply": f"Sir, I couldn't locate {app_name} on this computer. Would you like me to check whether it is installed?",
                    "action_result": {"type": "app_status", "data": app_res},
                }

            target_path = self._resolve_context_path(target_desc)
            if not target_path:
                if "project" in target_desc.lower():
                    q_proj = re.sub(r"\b(project|my|that|the)\b", " ", target_desc, flags=re.I).strip()
                    p_res = idx.find_projects(query=q_proj)
                    if p_res["count"] == 0:
                        return {"reply": f"No matching project found for '{target_desc}', Sir.", "action_result": {"type": "pc_projects", "data": p_res}}
                    if p_res["count"] > 1 and p_res["ambiguous"]:
                        return {
                            "reply": f"I found multiple projects matching '{target_desc}'. Which path should I open in {app_res['name']}?\n" + self._format_paths_list(p_res["projects"]),
                            "action_result": {"type": "pc_projects", "data": p_res},
                        }
                    target_path = p_res["projects"][0]["path"]
                else:
                    s_res = idx.search_files(query=target_desc, limit=6)
                    if s_res["count"] == 0:
                        return {"reply": f"Could not find '{target_desc}' on your PC, Sir.", "action_result": {"type": "pc_search", "data": s_res}}
                    if s_res["count"] > 1 and s_res["ambiguous"]:
                        return {
                            "reply": f"Multiple matches found for '{target_desc}'. Which one should I open in {app_res['name']}?\n" + self._format_paths_list(s_res["results"]),
                            "action_result": {"type": "pc_search", "data": s_res},
                        }
                    target_path = s_res["results"][0]["path"]

            self.last_target_path = target_path
            res = launch_application(app_name, file_or_folder=target_path)
            return {"reply": res["message"], "action_result": {"type": "open_in_app", "data": res}}

        # 12. Refresh file index explicitly
        if any(p in lower for p in ("refresh file index", "reindex files", "update file index", "scan my drives")):
            res = idx.refresh_index()
            return {
                "reply": f"File search index updated, Sir: {res['indexed_count']} entries indexed across {len(res['roots'])} root location(s).",
                "action_result": {"type": "index_refresh", "data": res},
            }

        # 13. Show files in folder ("Show me files in my third semester folder")
        show_folder_m = re.match(
            r"^(?:show|list|what are)(?:\s+me)?(?:\s+the)?\s+files\s+in\s+(?:my\s+|the\s+)?(.+?)(?:\s+folder)?$",
            cleaned,
            re.IGNORECASE,
        )
        if show_folder_m:
            fq = show_folder_m.group(1).strip()
            std = get_user_standard_folders()
            if fq.lower() in std:
                listed = list_folder(str(std[fq.lower()]))
                if listed.get("ok"):
                    return {
                        "reply": f"Files in `{listed['path']}` ({listed['count']} items):\n" + self._format_paths_list(listed["items"], max_show=15),
                        "action_result": {"type": "folder_list", "data": listed},
                    }
            s_res = idx.search_files(query=fq, only_dirs=True, limit=6)
            if s_res["count"] == 0:
                return {"reply": f"I could not find a folder matching '{fq}', Sir.", "action_result": {"type": "pc_search", "data": s_res}}
            if s_res["count"] > 1 and s_res["ambiguous"]:
                return {
                    "reply": f"Multiple folders matched '{fq}'. Which folder should I list?\n" + self._format_paths_list(s_res["results"]),
                    "action_result": {"type": "pc_search", "data": s_res},
                }
            listed = list_folder(s_res["results"][0]["path"])
            return {
                "reply": f"Files in `{listed['path']}` ({listed['count']} items):\n" + self._format_paths_list(listed.get("items", []), max_show=15),
                "action_result": {"type": "folder_list", "data": listed},
            }

        # 14. Find projects / files related to a project ("find my PackWise project", "Search for all files related to my TRACE-X project")
        proj_rel_m = re.match(
            r"^(?:search\s+for\s+all\s+files\s+related\s+to|find\s+all\s+files\s+(?:for|in|related\s+to))\s+(?:my\s+|the\s+)?(.+?)(?:\s+project)?$",
            cleaned,
            re.IGNORECASE,
        )
        if proj_rel_m:
            q = proj_rel_m.group(1).strip()
            s_res = idx.search_files(query=q, limit=20)
            p_res = idx.find_projects(query=q, limit=5)
            combined = p_res["projects"] + s_res["results"]
            if not combined:
                return {"reply": f"No files or projects found related to '{q}', Sir.", "action_result": {"type": "pc_search", "data": s_res}}
            return {
                "reply": f"Found {len(combined)} item(s) related to '{q}':\n" + self._format_paths_list(combined, max_show=12),
                "action_result": {"type": "pc_search", "data": s_res},
            }

        proj_m = re.match(
            r"^(?:find|locate|where is|open|show)\s+(?:my\s+|that\s+|the\s+)?(.+?)\s+project\??$",
            cleaned,
            re.IGNORECASE,
        )
        where_m = re.match(r"^where\s+is\s+(?:my\s+|the\s+)?(.+?)\??$", cleaned, re.IGNORECASE)
        if proj_m or where_m:
            q = (proj_m.group(1) if proj_m else where_m.group(1)).strip()
            p_res = idx.find_projects(query=q)
            if p_res["count"] > 0:
                if p_res["count"] == 1 or not p_res["ambiguous"]:
                    best = p_res["projects"][0]
                    self.last_target_path = best["path"]
                    if lower.startswith("open "):
                        open_res = open_folder_in_explorer(best["path"])
                        return {"reply": open_res["message"], "action_result": {"type": "pc_projects", "data": p_res}}
                    files_preview = ", ".join(f["name"] for f in best.get("files", [])[:6])
                    return {
                        "reply": f"Located project **{best['name']}** at `{best['path']}`.\nKey items: {files_preview}.",
                        "action_result": {"type": "pc_projects", "data": p_res},
                    }
                return {
                    "reply": f"I found {p_res['count']} matching projects for '{q}'. Which one would you like to open?\n" + self._format_paths_list(p_res["projects"]),
                    "action_result": {"type": "pc_projects", "data": p_res},
                }

            f_res = idx.search_files(query=q, limit=8)
            if f_res["count"] == 0:
                return {"reply": f"I searched your indexed drives and could not find '{q}', Sir.", "action_result": {"type": "pc_search", "data": f_res}}
            if f_res["count"] == 1:
                self.last_target_path = f_res["results"][0]["path"]
                if lower.startswith("open "):
                    res = smart_open_file(self.last_target_path, intent=cleaned)
                    return {"reply": res["message"], "action_result": {"type": "pc_search", "data": f_res}}
            return {
                "reply": f"Matches for '{q}':\n" + self._format_paths_list(f_res["results"]),
                "action_result": {"type": "pc_search", "data": f_res},
            }

        # 15. Find PDF containing keywords
        pdf_kw_m = re.match(
            r"^(?:find|search|locate)\s+(?:the\s+)?pdf\s+(?:containing|with|about)\s+(.+)$",
            cleaned,
            re.IGNORECASE,
        )
        if pdf_kw_m:
            kw = pdf_kw_m.group(1).strip()
            s_res = idx.search_files(query="", extension=".pdf", content_keywords=kw, limit=10)
            if s_res["count"] == 0 and len(kw.split()) > 2:
                s_res = idx.search_files(query="", extension=".pdf", content_keywords=" ".join(kw.split()[:2]), limit=10)
            if s_res["count"] == 0:
                return {"reply": f"I found no PDF containing '{kw}' across indexed folders, Sir.", "action_result": {"type": "pc_search", "data": s_res}}
            self.last_target_path = s_res["results"][0]["path"]
            return {
                "reply": f"Found {s_res['count']} matching PDF(s):\n" + self._format_paths_list(s_res["results"]),
                "action_result": {"type": "pc_search", "data": s_res},
            }

        # 16. Find all <type> files in <folder>
        in_folder_m = re.match(
            r"^(?:find|list|show)\s+(?:all\s+)?(.+?)\s+files\s+in\s+(?:my\s+|the\s+)?(.+?)(?:\s+folder)?$",
            cleaned,
            re.IGNORECASE,
        )
        if in_folder_m:
            type_raw = in_folder_m.group(1).strip().lower()
            folder_raw = in_folder_m.group(2).strip()
            cat, ext = self.EXT_KEYWORDS.get(type_raw, (None, None))
            s_res = idx.search_files(
                query="" if (cat or ext) else type_raw,
                category=cat,
                extension=ext,
                folder_hint=folder_raw,
                limit=20,
            )
            if s_res["count"] == 0:
                return {
                    "reply": f"No {type_raw} files found in folders matching '{folder_raw}', Sir.",
                    "action_result": {"type": "pc_search", "data": s_res},
                }
            self.last_target_path = s_res["results"][0]["path"]
            return {
                "reply": f"Found {s_res['count']} {type_raw} file(s) in '{folder_raw}':\n" + self._format_paths_list(s_res["results"]),
                "action_result": {"type": "pc_search", "data": s_res},
            }

        # 17. Recent / Latest file by type ("Find the Python file I worked on recently", "Open my latest C++ program")
        recent_type_m = re.match(
            r"^(?:find|show|open)\s+(?:the\s+|my\s+)?(.+?)\s+(?:file|program|document)\s+i\s+worked\s+on\s+recently$",
            cleaned,
            re.IGNORECASE,
        )
        latest_m = re.match(
            r"^(?:open|find|show)\s+(?:my\s+|the\s+)?(?:latest|newest|most recent)\s+(.+?)(?:\s+(?:file|program|document))?$",
            cleaned,
            re.IGNORECASE,
        )
        if recent_type_m or latest_m:
            kind = (recent_type_m.group(1) if recent_type_m else latest_m.group(1)).strip().lower()
            cat, ext = self.EXT_KEYWORDS.get(kind, (None, None))
            s_res = idx.search_files(
                query="" if (cat or ext) else kind,
                category=cat,
                extension=ext,
                sort_by_recent=True,
                limit=8,
            )
            if s_res["count"] == 0:
                return {"reply": f"I could not find any recent '{kind}' files, Sir.", "action_result": {"type": "pc_search", "data": s_res}}
            best = s_res["results"][0]
            self.last_target_path = best["path"]
            if lower.startswith("open "):
                open_res = smart_open_file(best["path"], intent=cleaned)
                return {
                    "reply": f"{open_res['message']} (`{best['path']}`)",
                    "action_result": {"type": "open_file", "data": open_res},
                }
            return {
                "reply": f"Most recent {kind} file(s):\n" + self._format_paths_list(s_res["results"]),
                "action_result": {"type": "pc_search", "data": s_res},
            }

        # 18. Recent files
        if any(p in lower for p in ("recently modified files", "recent files", "latest files")):
            recents = find_recent_files(days=14, limit=10)
            if not recents:
                return {"reply": "No recently modified files found in standard folders.", "action_result": {"type": "recent_files", "data": []}}
            return {
                "reply": "Recently modified files:\n" + self._format_paths_list(recents),
                "action_result": {"type": "recent_files", "data": recents},
            }

        # 19. Open specific folder by natural name ("Open my Downloads folder", "Open my third-semester ADS folder")
        open_folder_m = re.match(
            r"^(?:open|launch)\s+(?:my\s+|the\s+)?(.+?)\s+folder$",
            cleaned,
            re.IGNORECASE,
        )
        if open_folder_m:
            fq = open_folder_m.group(1).strip()
            std = get_user_standard_folders()
            if fq.lower() in std:
                res = open_folder_in_explorer(str(std[fq.lower()]))
                self.last_target_path = res.get("path")
                return {"reply": res["message"], "action_result": {"type": "folder", "data": res}}

            s_res = idx.search_files(query=fq, only_dirs=True, limit=8)
            if s_res["count"] == 0:
                return {"reply": f"I could not find a folder matching '{fq}', Sir.", "action_result": {"type": "pc_search", "data": s_res}}
            if s_res["count"] > 1 and s_res["ambiguous"]:
                return {
                    "reply": f"Multiple folders matched '{fq}'. Which path would you like me to open?\n" + self._format_paths_list(s_res["results"]),
                    "action_result": {"type": "pc_search", "data": s_res},
                }
            best_path = s_res["results"][0]["path"]
            self.last_target_path = best_path
            res = open_folder_in_explorer(best_path)
            return {"reply": res["message"], "action_result": {"type": "folder", "data": res}}

        # 20. General "find file ..." or "search files ..."
        find_m = re.match(r"^(?:find|search|locate)\s+(?:file|files|folder|folders)?\s*(.+)$", cleaned, re.IGNORECASE)
        if find_m:
            q = find_m.group(1).strip()
            s_res = idx.search_files(query=q, limit=10)
            if s_res["count"] == 0:
                return {"reply": f"No files or folders matched '{q}', Sir.", "action_result": {"type": "pc_search", "data": s_res}}
            self.last_target_path = s_res["results"][0]["path"]
            return {
                "reply": f"Found {s_res['count']} match(es) for '{q}':\n" + self._format_paths_list(s_res["results"]),
                "action_result": {"type": "pc_search", "data": s_res},
            }

        # 21. Open / Launch / Start Application OR Context File ("Open WhatsApp", "Launch Chrome", "Start VS Code", "Open this PDF")
        open_gen_m = re.match(r"^(?:open|launch|start)\s+(?:my\s+|the\s+)?(.+)$", cleaned, re.IGNORECASE)
        if open_gen_m:
            target = open_gen_m.group(1).strip()

            # A) Context reference ("Open this PDF")
            ctx_path = self._resolve_context_path(target)
            if ctx_path:
                self.last_target_path = ctx_path
                res = smart_open_file(ctx_path, intent=cleaned)
                return {"reply": res["message"], "action_result": {"type": "open_file", "data": res}}

            # B) Installed Windows Application (Store App, Start Menu, Registry, Known Paths, Catalog)
            app_check = resolve_application(target)
            if app_check.get("ok") or app_check.get("ambiguous"):
                res = launch_application(target)
                return {"reply": res["message"], "action_result": {"type": "application", "data": res}}

            # C) File/folder index if query looks like a file/document
            if "." not in target.lower() or Path(target).suffix.lower() in (".pdf", ".py", ".cpp", ".docx", ".pptx", ".xlsx", ".csv", ".txt", ".md", ".html"):
                s_res = idx.search_files(query=target, limit=6)
                if s_res["count"] == 1 or (s_res["count"] > 1 and not s_res["ambiguous"]):
                    best_path = s_res["results"][0]["path"]
                    self.last_target_path = best_path
                    res = smart_open_file(best_path, intent=cleaned)
                    return {"reply": res["message"], "action_result": {"type": "open_file", "data": res}}
                if s_res["count"] > 1:
                    return {
                        "reply": f"Multiple matches found for '{target}'. Which path should I open?\n" + self._format_paths_list(s_res["results"]),
                        "action_result": {"type": "pc_search", "data": s_res},
                    }

            # D) Explicit honest not-found message instead of falling through to LLM!
            return {
                "reply": f"Sir, I couldn't locate {target} on this computer. Would you like me to check whether it is installed?",
                "action_result": {"type": "app_not_found", "target": target},
            }

        return None
