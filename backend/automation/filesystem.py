"""Strict READ-ONLY Windows filesystem navigation, multi-format document extraction, and smart opening."""

from __future__ import annotations

import csv
import ctypes
import io
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from backend.automation.permissions import (
    assert_read_only_allowed,
    get_pc_history,
    is_protected_path,
    validate_pc_path,
)
from backend.utils.audit_log import log_audit_event
from backend.utils.security import get_security_manager

FILE_CATEGORIES: Dict[str, str] = {
    ".pdf": "pdf",
    ".doc": "document",
    ".docx": "document",
    ".txt": "document",
    ".rtf": "document",
    ".odt": "document",
    ".md": "document",
    ".log": "document",
    ".ppt": "presentation",
    ".pptx": "presentation",
    ".xls": "spreadsheet",
    ".xlsx": "spreadsheet",
    ".csv": "spreadsheet",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".gif": "image",
    ".bmp": "image",
    ".webp": "image",
    ".svg": "image",
    ".mp4": "video",
    ".mkv": "video",
    ".avi": "video",
    ".mov": "video",
    ".wmv": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".flac": "audio",
    ".aac": "audio",
    ".m4a": "audio",
    ".py": "code",
    ".cpp": "code",
    ".cc": "code",
    ".cxx": "code",
    ".c": "code",
    ".h": "code",
    ".hpp": "code",
    ".js": "code",
    ".jsx": "code",
    ".ts": "code",
    ".tsx": "code",
    ".html": "code",
    ".htm": "code",
    ".css": "code",
    ".xml": "code",
    ".java": "code",
    ".cs": "code",
    ".go": "code",
    ".rs": "code",
    ".json": "code",
    ".exe": "executable",
    ".msi": "executable",
    ".bat": "executable",
    ".cmd": "executable",
    ".ps1": "executable",
}

DRIVE_TYPE_NAMES = {
    0: "Unknown",
    1: "No Root Dir",
    2: "Removable",
    3: "Fixed Local Disk",
    4: "Network Drive",
    5: "CD-ROM",
    6: "RAM Disk",
}

SKIP_RECENT_DIRS = {
    "windows",
    "$recycle.bin",
    "system volume information",
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "appdata",
    "programdata",
}

PLAIN_TEXT_EXTS = {
    ".txt",
    ".md",
    ".log",
    ".json",
    ".xml",
    ".html",
    ".htm",
    ".css",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".py",
    ".c",
    ".cpp",
    ".cc",
    ".cxx",
    ".h",
    ".hpp",
    ".java",
    ".cs",
    ".go",
    ".rs",
    ".yaml",
    ".yml",
    ".ini",
    ".toml",
    ".env",
    ".sql",
}


def categorize_extension(ext: str) -> str:
    return FILE_CATEGORIES.get(ext.lower(), "other")


def _get_volume_label(mountpoint: str) -> str:
    try:
        buf = ctypes.create_unicode_buffer(256)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(mountpoint),
            buf,
            ctypes.sizeof(buf),
            None,
            None,
            None,
            None,
            0,
        )
        return buf.value if ok and buf.value else "Local Disk"
    except Exception:
        return "Local Disk"


def list_drives() -> List[Dict[str, Any]]:
    """Enumerate all mounted Windows drives with capacity and volume info."""
    get_security_manager().assert_active()
    drives: List[Dict[str, Any]] = []
    for part in psutil.disk_partitions(all=False):
        mount = part.mountpoint
        try:
            usage = psutil.disk_usage(mount)
            drive_type_code = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(mount))
            drives.append(
                {
                    "drive": mount.rstrip("\\"),
                    "mountpoint": mount,
                    "label": _get_volume_label(mount),
                    "fstype": part.fstype or "NTFS",
                    "drive_type": DRIVE_TYPE_NAMES.get(drive_type_code, "Disk"),
                    "total_gb": round(usage.total / (1024 ** 3), 2),
                    "used_gb": round(usage.used / (1024 ** 3), 2),
                    "free_gb": round(usage.free / (1024 ** 3), 2),
                    "percent_used": round(usage.percent, 1),
                }
            )
        except Exception:
            continue
    return drives


def get_user_standard_folders() -> Dict[str, Path]:
    """Return standard Windows user folders."""
    home = Path.home()
    candidates = {
        "home": home,
        "desktop": home / "Desktop",
        "documents": home / "Documents",
        "downloads": home / "Downloads",
        "pictures": home / "Pictures",
        "videos": home / "Videos",
        "music": home / "Music",
        "onedrive": home / "OneDrive",
        "saty": Path(r"C:\SATY"),
    }
    return {k: v for k, v in candidates.items() if v.exists()}


def get_file_metadata(raw_path: str) -> Dict[str, Any]:
    """Retrieve detailed read-only metadata for a file or folder."""
    p = validate_pc_path(raw_path, must_exist=True)
    st = p.stat()
    ext = p.suffix.lower() if p.is_file() else ""
    return {
        "ok": True,
        "name": p.name or str(p),
        "path": str(p),
        "parent": str(p.parent),
        "is_dir": p.is_dir(),
        "extension": ext,
        "category": "folder" if p.is_dir() else categorize_extension(ext),
        "size_bytes": 0 if p.is_dir() else st.st_size,
        "size_kb": 0.0 if p.is_dir() else round(st.st_size / 1024, 2),
        "created_at": datetime.fromtimestamp(st.st_ctime, tz=timezone.utc).isoformat(),
        "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
        "accessed_at": datetime.fromtimestamp(st.st_atime, tz=timezone.utc).isoformat(),
    }


def list_folder(raw_path: str, recursive: bool = False, max_items: int = 200) -> Dict[str, Any]:
    """List folder contents with metadata."""
    aliases = get_user_standard_folders()
    alias_hit = aliases.get(raw_path.strip().lower())
    target = str(alias_hit) if alias_hit else raw_path

    folder = validate_pc_path(target, must_exist=True)
    if not folder.is_dir():
        return {"ok": False, "message": f"'{folder}' is a file, not a folder."}

    items: List[Dict[str, Any]] = []
    truncated = False

    def _entry_dict(p: Path) -> Optional[Dict[str, Any]]:
        if is_protected_path(p):
            return None
        try:
            st = p.stat()
            ext = p.suffix.lower() if p.is_file() else ""
            return {
                "name": p.name,
                "path": str(p),
                "is_dir": p.is_dir(),
                "extension": ext,
                "category": "folder" if p.is_dir() else categorize_extension(ext),
                "size_bytes": 0 if p.is_dir() else st.st_size,
                "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            }
        except OSError:
            return None

    if not recursive:
        try:
            entries = sorted(folder.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except PermissionError:
            return {"ok": False, "message": f"Permission denied reading '{folder}'."}
        for p in entries:
            d = _entry_dict(p)
            if d:
                items.append(d)
            if len(items) >= max_items:
                truncated = True
                break
    else:
        for root, dirs, files in os.walk(folder, followlinks=False):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_RECENT_DIRS and not is_protected_path(Path(root) / d)]
            for name in dirs + files:
                d = _entry_dict(Path(root) / name)
                if d:
                    items.append(d)
                if len(items) >= max_items:
                    truncated = True
                    break
            if truncated:
                break

    get_pc_history().record_action("list_folder", str(folder), "success", f"Listed {len(items)} items")
    return {
        "ok": True,
        "path": str(folder),
        "count": len(items),
        "truncated": truncated,
        "items": items,
    }


def open_folder_in_explorer(raw_path: str) -> Dict[str, Any]:
    """Open a verified folder in Windows File Explorer."""
    aliases = get_user_standard_folders()
    alias_hit = aliases.get(raw_path.strip().lower())
    target = str(alias_hit) if alias_hit else raw_path

    folder = validate_pc_path(target, must_exist=True)
    if not folder.is_dir():
        folder = folder.parent

    subprocess.Popen(["explorer.exe", str(folder)], shell=False)
    get_pc_history().record_action("open_folder", str(folder), "success", f"Opened folder {folder.name}")
    get_pc_history().record_accessed_file(str(folder), action="folder_opened")
    log_audit_event("pc_open_folder", "success", {"path": str(folder)}, risk_level="low")
    return {
        "ok": True,
        "path": str(folder),
        "message": f"Opened '{folder}' in File Explorer, Sir.",
    }


def _find_preferred_app_for_file(file_path: Path, intent: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Determine smart application selection for a given file extension and user intent."""
    ext = file_path.suffix.lower()
    intent_l = (intent or "").lower()

    code_exts = {".py", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".js", ".jsx", ".ts", ".tsx", ".json", ".md", ".css", ".java", ".go", ".rs", ".xml"}
    if ext in code_exts or (ext in {".html", ".htm"} and any(k in intent_l for k in ("edit", "code", "vs code", "vscode"))):
        code_exe = shutil.which("code") or shutil.which("code.cmd")
        if not code_exe:
            candidate = Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"))
            if candidate.exists():
                code_exe = str(candidate)
        if code_exe:
            return {"exe": code_exe, "label": "Visual Studio Code"}

    if ext in {".docx", ".doc"}:
        for p in (
            r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        ):
            if Path(p).exists():
                return {"exe": p, "label": "Microsoft Word"}

    if ext in {".pptx", ".ppt"}:
        for p in (
            r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE",
            r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE",
        ):
            if Path(p).exists():
                return {"exe": p, "label": "Microsoft PowerPoint"}

    return None


def smart_open_file(
    raw_path: str,
    app_exe: Optional[str] = None,
    app_label: Optional[str] = None,
    intent: Optional[str] = None,
) -> Dict[str, Any]:
    """Open an existing non-executable file or folder in its smartly selected application."""
    target = validate_pc_path(raw_path, must_exist=True)
    if target.is_dir():
        if app_exe:
            subprocess.Popen([app_exe, str(target)], shell=False)
            label = app_label or Path(app_exe).stem
            get_pc_history().record_action("open_in_app", str(target), "success", f"Opened folder in {label}")
            get_pc_history().record_accessed_file(str(target), action=f"opened_in_{label}")
            return {"ok": True, "path": str(target), "app": label, "message": f"Opened '{target.name}' in {label}, Sir."}
        return open_folder_in_explorer(str(target))

    # Never directly execute user scripts/executables simply from opening a found file
    if target.suffix.lower() in {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs"}:
        assert_read_only_allowed("execute_script", str(target))

    chosen_exe = app_exe
    chosen_label = app_label
    if not chosen_exe:
        smart = _find_preferred_app_for_file(target, intent=intent)
        if smart:
            chosen_exe = smart["exe"]
            chosen_label = smart["label"]

    try:
        if chosen_exe:
            subprocess.Popen([chosen_exe, str(target)], shell=False)
            used = chosen_label or Path(chosen_exe).stem
        else:
            os.startfile(str(target))  # type: ignore[attr-defined]
            used = "Windows Default Application"

        get_pc_history().record_action("open_file", str(target), "success", f"Opened {target.name} via {used}")
        get_pc_history().record_accessed_file(str(target), action="opened")
        log_audit_event("pc_open_file", "success", {"path": str(target), "app": used}, risk_level="low")
        return {
            "ok": True,
            "path": str(target),
            "app": used,
            "message": f"Opened '{target.name}' with {used}, Sir.",
        }
    except Exception as exc:
        get_pc_history().record_action("open_file", str(target), "error", str(exc))
        return {"ok": False, "path": str(target), "message": f"Failed to open '{target.name}': {exc}"}


def _extract_pdf_text(target: Path, max_pages: int = 30) -> Dict[str, Any]:
    """Read PDF text using PyMuPDF (fitz) with pypdf fallback, detecting scanned PDFs."""
    # 1. PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        pages_text: List[str] = []
        total_pages = 0
        with fitz.open(str(target)) as doc:
            total_pages = len(doc)
            for idx in range(min(total_pages, max_pages)):
                txt = (doc[idx].get_text("text") or "").strip()
                if txt:
                    pages_text.append(f"--- Page {idx + 1} ---\n{txt}")
        combined = "\n\n".join(pages_text).strip()
        if total_pages > 0 and len(combined) < 15:
            return {
                "ok": True,
                "pages": total_pages,
                "ocr_required": True,
                "reader": "pymupdf",
                "content": "",
                "message": (
                    f"'{target.name}' has {total_pages} page(s), but no selectable text layer was found. "
                    "It appears to be a scanned or image-based PDF—OCR is required to extract its text."
                ),
            }
        return {"ok": True, "pages": total_pages, "ocr_required": False, "reader": "pymupdf", "content": combined}
    except ImportError:
        pass
    except Exception as exc:
        return {"ok": False, "message": f"PyMuPDF failed reading '{target.name}': {exc}"}

    # 2. Fallback: pypdf
    try:
        from pypdf import PdfReader

        with target.open("rb") as fh:
            reader = PdfReader(fh)
            total_pages = len(reader.pages)
            pages_text = []
            for idx, page in enumerate(reader.pages[:max_pages]):
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages_text.append(f"--- Page {idx + 1} ---\n{txt}")
        combined = "\n\n".join(pages_text).strip()
        if total_pages > 0 and len(combined) < 15:
            return {
                "ok": True,
                "pages": total_pages,
                "ocr_required": True,
                "reader": "pypdf",
                "content": "",
                "message": (
                    f"'{target.name}' has {total_pages} page(s), but contains no selectable text. "
                    "It appears to be a scanned/image PDF and requires OCR."
                ),
            }
        return {"ok": True, "pages": total_pages, "ocr_required": False, "reader": "pypdf", "content": combined}
    except Exception as exc:
        return {"ok": False, "message": f"Failed to extract PDF text: {exc}"}


def _extract_docx_text(target: Path) -> Dict[str, Any]:
    from docx import Document

    with target.open("rb") as fh:
        doc = Document(fh)
    parts: List[str] = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())
    for table in doc.tables:
        for row in table.rows:
            row_txt = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_txt:
                parts.append(row_txt)
    return {"ok": True, "reader": "python-docx", "content": "\n".join(parts)}


def _extract_doc_legacy(target: Path) -> Dict[str, Any]:
    """Best-effort read-only extraction for legacy binary .doc files."""
    # Try Microsoft Word COM read-only if installed
    try:
        import win32com.client  # type: ignore

        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        try:
            doc = word.Documents.Open(str(target), ReadOnly=True, AddToRecentFiles=False)
            text = doc.Content.Text or ""
            doc.Close(False)
            return {"ok": True, "reader": "word_com_readonly", "content": text.strip()}
        finally:
            word.Quit()
    except Exception:
        return {
            "ok": False,
            "message": (
                f"Legacy binary '.doc' reader is unavailable for '{target.name}' (Microsoft Word COM is not installed). "
                "Convert to .docx or open it in your default viewer."
            ),
        }


def _extract_pptx_text(target: Path) -> Dict[str, Any]:
    from pptx import Presentation

    with target.open("rb") as fh:
        prs = Presentation(fh)
    slides_out: List[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        lines = [f"--- Slide {idx} ---"]
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    lines.append(txt)
            if getattr(shape, "has_table", False) and shape.table:
                for row in shape.table.rows:
                    row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                    if row_txt:
                        lines.append(row_txt)
        if getattr(slide, "has_notes_slide", False) and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"[Notes] {notes}")
        if len(lines) > 1:
            slides_out.append("\n".join(lines))
    return {"ok": True, "slides": len(prs.slides), "reader": "python-pptx", "content": "\n\n".join(slides_out)}


def _extract_xlsx_text(target: Path, max_rows: int = 300) -> Dict[str, Any]:
    import openpyxl

    wb = openpyxl.load_workbook(filename=str(target), read_only=True, data_only=True)
    try:
        sheets_out: List[str] = []
        for name in wb.sheetnames[:10]:
            ws = wb[name]
            rows_txt = [f"--- Sheet: {name} ---"]
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx >= max_rows:
                    rows_txt.append("... (truncated)")
                    break
                vals = ["" if v is None else str(v) for v in row]
                if any(vals):
                    rows_txt.append(" | ".join(vals))
            sheets_out.append("\n".join(rows_txt))
        return {"ok": True, "sheets": wb.sheetnames, "reader": "openpyxl_readonly", "content": "\n\n".join(sheets_out)}
    finally:
        wb.close()


def _extract_csv_text(target: Path, max_rows: int = 300) -> Dict[str, Any]:
    rows_out: List[str] = []
    with target.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.reader(fh)
        for idx, row in enumerate(reader):
            if idx >= max_rows:
                rows_out.append("... (truncated)")
                break
            rows_out.append(" | ".join(row))
    return {"ok": True, "reader": "csv_readonly", "content": "\n".join(rows_out)}


def read_file_content(raw_path: str, max_chars: int = 24000) -> Dict[str, Any]:
    """Read supported documents and source code strictly using read-only handles."""
    target = validate_pc_path(raw_path, must_exist=True)
    if not target.is_file():
        return {"ok": False, "message": f"'{target}' is not a file."}

    ext = target.suffix.lower()
    size = target.stat().st_size

    if ext == ".pdf":
        res = _extract_pdf_text(target)
    elif ext == ".docx":
        res = _extract_docx_text(target)
    elif ext == ".doc":
        res = _extract_doc_legacy(target)
    elif ext == ".pptx":
        res = _extract_pptx_text(target)
    elif ext == ".xlsx":
        res = _extract_xlsx_text(target)
    elif ext == ".csv":
        res = _extract_csv_text(target)
    elif ext in PLAIN_TEXT_EXTS or size <= 512 * 1024:
        if size > 2 * 1024 * 1024:
            return {"ok": False, "message": f"File '{target.name}' exceeds 2 MB read limit."}
        with target.open("r", encoding="utf-8", errors="replace") as fh:
            raw_text = fh.read()
        # Detect binary blob if unknown extension
        if ext not in PLAIN_TEXT_EXTS and "\x00" in raw_text[:1024]:
            return {"ok": False, "message": f"'{target.name}' appears to be a binary file ({ext or 'unknown'})."}
        res = {"ok": True, "reader": "text_readonly", "content": raw_text}
    else:
        return {"ok": False, "message": f"Unsupported or oversized file format '{ext}' for '{target.name}'."}

    if not res.get("ok"):
        return res

    full_content = res.get("content", "")
    get_pc_history().record_accessed_file(str(target), action="read")
    get_pc_history().record_action("read_file", str(target), "success", f"Read {target.name} ({res.get('reader')})")
    log_audit_event("pc_read_file", "success", {"path": str(target), "reader": res.get("reader")}, risk_level="low")

    return {
        "ok": True,
        "path": str(target),
        "name": target.name,
        "extension": ext,
        "size_bytes": size,
        "reader": res.get("reader"),
        "pages": res.get("pages"),
        "slides": res.get("slides"),
        "sheets": res.get("sheets"),
        "ocr_required": bool(res.get("ocr_required", False)),
        "message": res.get("message", ""),
        "truncated": len(full_content) > max_chars,
        "content": full_content[:max_chars],
    }


def read_multiple_files(paths: List[str], max_chars_each: int = 6000) -> Dict[str, Any]:
    """Read multiple files in read-only mode when explicitly requested."""
    results = []
    for p in paths[:8]:
        try:
            results.append(read_file_content(p, max_chars=max_chars_each))
        except Exception as exc:
            results.append({"ok": False, "path": p, "message": str(exc)})
    return {"ok": True, "count": len(results), "files": results}


def summarize_extracted_content(read_res: Dict[str, Any]) -> str:
    """Create a grounded extractive summary from actual file contents without fabricating details."""
    if not read_res.get("ok"):
        return read_res.get("message", "Unable to read file.")
    if read_res.get("ocr_required"):
        return read_res["message"]

    content = (read_res.get("content") or "").strip()
    if not content:
        return f"'{read_res['name']}' is empty (0 characters extracted)."

    lines = [ln.strip() for ln in content.splitlines() if ln.strip() and not ln.startswith("--- ")]
    word_count = len(content.split())
    headings = [ln for ln in lines if ln.startswith("#") or ln.isupper() or ln.endswith(":")][:6]
    key_lines = lines[:6]

    summary_parts = [
        f"**Summary of `{read_res['name']}`** ({read_res.get('reader')}, {word_count} words, {len(lines)} non-empty lines):"
    ]
    if headings:
        summary_parts.append("Key headings/sections: " + " | ".join(h[:80] for h in headings[:5]))
    summary_parts.append("Opening & core content:\n" + "\n".join(f"- {ln[:220]}" for ln in key_lines))
    return "\n".join(summary_parts)


def explain_source_code(read_res: Dict[str, Any]) -> str:
    """Inspect actual source code content to extract language, imports, functions/classes, and line count."""
    if not read_res.get("ok"):
        return read_res.get("message", "Unable to read source code.")
    code = read_res.get("content") or ""
    lines = code.splitlines()
    ext = read_res.get("extension", "")

    includes = [ln.strip() for ln in lines if re.match(r"^(#include|import |from .+ import )", ln.strip())][:12]
    defs: List[str] = []
    for idx, ln in enumerate(lines, start=1):
        s = ln.strip()
        if re.match(r"^(def |async def |class |function |const \w+\s*=\s*\()", s):
            defs.append(f"L{idx}: `{s[:90]}`")
        elif ext in (".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".java") and re.match(
            r"^(?:[\w:<>*&\s]+)\s+\w+\s*\([^;]*\)\s*\{?$", s
        ) and not s.startswith(("if", "for", "while", "switch", "return")):
            defs.append(f"L{idx}: `{s[:90]}`")

    parts = [
        f"**Code analysis for `{read_res['name']}`** ({len(lines)} lines, path `{read_res['path']}`):"
    ]
    if includes:
        parts.append("- Imports/Includes: " + ", ".join(f"`{i}`" for i in includes[:8]))
    if defs:
        parts.append("- Functions/Classes detected:\n  " + "\n  ".join(defs[:15]))
    else:
        parts.append("- No named functions/classes detected by static signature scan.")
    snippet = "\n".join(lines[:25])
    parts.append(f"Source preview:\n```{ext.lstrip('.')}\n{snippet}\n```")
    return "\n".join(parts)


def find_recent_files(
    roots: Optional[List[str]] = None,
    days: int = 14,
    category: Optional[str] = None,
    extension: Optional[str] = None,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    """Find recently modified files across standard user folders or specified roots."""
    get_security_manager().assert_active()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    cutoff_ts = cutoff.timestamp()

    scan_roots: List[Path] = []
    if roots:
        for r in roots:
            try:
                scan_roots.append(validate_pc_path(r, must_exist=True))
            except Exception:
                continue
    else:
        std = get_user_standard_folders()
        for key in ("desktop", "documents", "downloads", "saty"):
            if key in std:
                scan_roots.append(std[key])

    ext_filter = f".{extension.lstrip('.').lower()}" if extension else None
    cat_filter = category.lower() if category else None
    matches: List[Dict[str, Any]] = []

    for root_dir in scan_roots:
        for cur_root, dirs, files in os.walk(root_dir, followlinks=False):
            dirs[:] = [
                d
                for d in dirs
                if d.lower() not in SKIP_RECENT_DIRS
                and not d.startswith(".")
                and not is_protected_path(Path(cur_root) / d)
            ]
            for fname in files:
                fp = Path(cur_root) / fname
                if is_protected_path(fp):
                    continue
                try:
                    st = fp.stat()
                    if st.st_mtime < cutoff_ts:
                        continue
                    ext = fp.suffix.lower()
                    cat = categorize_extension(ext)
                    if ext_filter and ext != ext_filter:
                        continue
                    if cat_filter and cat != cat_filter:
                        continue
                    matches.append(
                        {
                            "name": fname,
                            "path": str(fp),
                            "extension": ext,
                            "category": cat,
                            "size_bytes": st.st_size,
                            "mtime": st.st_mtime,
                            "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                        }
                    )
                except OSError:
                    continue

    matches.sort(key=lambda item: item["mtime"], reverse=True)
    for m in matches[:limit]:
        m.pop("mtime", None)
    return matches[:limit]


# ------------------------------------------------------------------
# Strictly Blocked Write/Delete/Move/Rename Stubs (Read-Only Enforcement)
# ------------------------------------------------------------------
def request_delete_file(raw_path: str) -> Dict[str, Any]:
    assert_read_only_allowed("delete_file", raw_path)
    return {"ok": False}


def execute_delete_file(raw_path: str) -> Dict[str, Any]:
    assert_read_only_allowed("delete_file", raw_path)
    return {"ok": False}


def request_move_or_rename(src_path: str, dst_path: str) -> Dict[str, Any]:
    assert_read_only_allowed("move_or_rename_file", f"{src_path} -> {dst_path}")
    return {"ok": False}


def execute_move_or_rename(src_path: str, dst_path: str) -> Dict[str, Any]:
    assert_read_only_allowed("move_or_rename_file", f"{src_path} -> {dst_path}")
    return {"ok": False}


def request_modify_file(raw_path: str, new_content: str, mode: str = "overwrite") -> Dict[str, Any]:
    assert_read_only_allowed("modify_file", raw_path)
    return {"ok": False}


def execute_modify_file(raw_path: str, new_content: str, mode: str = "overwrite") -> Dict[str, Any]:
    assert_read_only_allowed("modify_file", raw_path)
    return {"ok": False}
