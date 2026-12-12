"""Incremental SQLite file-search database with drive selection, progress reporting, and code/doc search."""

from __future__ import annotations

import difflib
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.automation.filesystem import (
    PLAIN_TEXT_EXTS,
    categorize_extension,
    get_user_standard_folders,
    list_drives,
    read_file_content,
)
from backend.automation.permissions import get_pc_history, is_protected_path
from backend.config import get_settings
from backend.utils.security import get_security_manager

INDEX_SKIP_DIRS = {
    "windows",
    "$recycle.bin",
    "system volume information",
    "recovery",
    "windowsapps",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".next",
    "dist",
    "build",
    "target",
}

PROJECT_MARKERS = {
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "cargo.toml",
    "cmakelists.txt",
    "makefile",
    "go.mod",
    "pom.xml",
    "readme.md",
}

CONTENT_SEARCH_EXTS = PLAIN_TEXT_EXTS | {".pdf", ".docx", ".pptx", ".xlsx", ".csv"}


class FileSearchIndex:
    """Thread-safe SQLite-backed incremental file and project index (never alters user files)."""

    def __init__(self, index_db_path: Optional[Path] = None) -> None:
        settings = get_settings()
        self.db_path = index_db_path or (settings.data_dir / "saty_file_index.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._progress_lock = threading.Lock()
        self._progress: Dict[str, Any] = {
            "running": False,
            "scanned": 0,
            "max_entries": 25000,
            "current_root": "",
            "selected_drives": [],
            "percent_estimate": 0,
            "last_indexed_at": None,
        }
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS file_index (
                        path TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        name_lower TEXT NOT NULL,
                        parent_lower TEXT NOT NULL,
                        extension TEXT NOT NULL,
                        category TEXT NOT NULL,
                        is_dir INTEGER NOT NULL,
                        is_project INTEGER NOT NULL DEFAULT 0,
                        size_bytes INTEGER NOT NULL DEFAULT 0,
                        mtime REAL NOT NULL DEFAULT 0,
                        indexed_at REAL NOT NULL DEFAULT 0
                    );

                    CREATE INDEX IF NOT EXISTS idx_fi_name_lower ON file_index(name_lower);
                    CREATE INDEX IF NOT EXISTS idx_fi_ext ON file_index(extension);
                    CREATE INDEX IF NOT EXISTS idx_fi_cat ON file_index(category);
                    CREATE INDEX IF NOT EXISTS idx_fi_mtime ON file_index(mtime DESC);
                    CREATE INDEX IF NOT EXISTS idx_fi_proj ON file_index(is_project);

                    CREATE TABLE IF NOT EXISTS index_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def get_progress(self) -> Dict[str, Any]:
        with self._progress_lock:
            return dict(self._progress)

    def default_index_roots(self, drives: Optional[List[str]] = None) -> List[Path]:
        """Determine user-accessible roots across selected (or all) mounted drives, excluding OS/sensitive dirs."""
        selected_prefixes = {d.strip().rstrip("\\").lower() for d in drives if d.strip()} if drives else None
        roots: List[Path] = []
        seen: set[str] = set()

        def _drive_allowed(p: Path) -> bool:
            if not selected_prefixes:
                return True
            drive_part = p.drive.rstrip("\\").lower()
            return drive_part in selected_prefixes or f"{drive_part}\\" in selected_prefixes

        std = get_user_standard_folders()
        for key in ("desktop", "documents", "downloads", "pictures", "videos", "music", "onedrive", "saty"):
            if key in std:
                p = std[key].resolve()
                if _drive_allowed(p) and str(p).lower() not in seen:
                    seen.add(str(p).lower())
                    roots.append(p)

        for d in list_drives():
            mp = Path(d["mountpoint"])
            if not _drive_allowed(mp):
                continue
            if str(mp).lower().startswith("c:\\"):
                try:
                    for child in mp.iterdir():
                        if child.is_dir() and child.name.lower() not in INDEX_SKIP_DIRS and child.name.lower() != "users":
                            if not is_protected_path(child) and str(child).lower() not in seen:
                                seen.add(str(child).lower())
                                roots.append(child)
                except OSError:
                    pass
            else:
                if str(mp).lower() not in seen:
                    seen.add(str(mp).lower())
                    roots.append(mp)

        return roots

    def refresh_index(
        self,
        roots: Optional[List[Path]] = None,
        drives: Optional[List[str]] = None,
        max_entries: int = 25000,
    ) -> Dict[str, Any]:
        """Incrementally scan selected drives/roots and update SQLite index without altering user files."""
        get_security_manager().assert_active()
        scan_roots = roots or self.default_index_roots(drives=drives)
        now_ts = datetime.now(timezone.utc).timestamp()

        with self._progress_lock:
            self._progress.update(
                {
                    "running": True,
                    "scanned": 0,
                    "max_entries": max_entries,
                    "current_root": str(scan_roots[0]) if scan_roots else "",
                    "selected_drives": drives or [d["drive"] for d in list_drives()],
                    "percent_estimate": 2,
                }
            )

        rows_to_upsert: List[tuple] = []
        scanned = 0
        visited_dirs: set[str] = set()

        try:
            for root_path in scan_roots:
                if not root_path.exists():
                    continue
                with self._progress_lock:
                    self._progress["current_root"] = str(root_path)

                for cur_root, dirs, files in os.walk(root_path, followlinks=False, onerror=lambda _err: None):
                    cur_p = Path(cur_root)
                    try:
                        resolved_key = str(cur_p.resolve()).lower()
                    except OSError:
                        continue
                    if resolved_key in visited_dirs:
                        dirs[:] = []
                        continue
                    visited_dirs.add(resolved_key)

                    dirs[:] = [
                        d
                        for d in dirs
                        if d.lower() not in INDEX_SKIP_DIRS
                        and not d.startswith(".")
                        and not (cur_p / d).is_symlink()
                        and not is_protected_path(cur_p / d)
                    ]

                    lower_files = {f.lower() for f in files}
                    is_proj = 1 if (lower_files & PROJECT_MARKERS or any(f.lower().endswith(".sln") for f in files)) else 0

                    try:
                        st_dir = cur_p.stat()
                        rows_to_upsert.append(
                            (
                                str(cur_p),
                                cur_p.name or str(cur_p),
                                (cur_p.name or str(cur_p)).lower(),
                                str(cur_p.parent).lower(),
                                "",
                                "folder",
                                1,
                                is_proj,
                                0,
                                st_dir.st_mtime,
                                now_ts,
                            )
                        )
                        scanned += 1
                    except OSError:
                        pass

                    for fname in files:
                        fp = cur_p / fname
                        if is_protected_path(fp):
                            continue
                        try:
                            st = fp.stat()
                            ext = fp.suffix.lower()
                            rows_to_upsert.append(
                                (
                                    str(fp),
                                    fname,
                                    fname.lower(),
                                    str(cur_p).lower(),
                                    ext,
                                    categorize_extension(ext),
                                    0,
                                    0,
                                    st.st_size,
                                    st.st_mtime,
                                    now_ts,
                                )
                            )
                            scanned += 1
                        except OSError:
                            continue

                        if scanned % 250 == 0:
                            with self._progress_lock:
                                self._progress["scanned"] = scanned
                                self._progress["percent_estimate"] = min(95, int((scanned / max_entries) * 100))

                        if scanned >= max_entries:
                            break
                    if scanned >= max_entries:
                        break
                if scanned >= max_entries:
                    break

            with self._lock:
                conn = self._connect()
                try:
                    conn.executemany(
                        """
                        INSERT INTO file_index (
                            path, name, name_lower, parent_lower, extension,
                            category, is_dir, is_project, size_bytes, mtime, indexed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(path) DO UPDATE SET
                            name = excluded.name,
                            name_lower = excluded.name_lower,
                            parent_lower = excluded.parent_lower,
                            extension = excluded.extension,
                            category = excluded.category,
                            is_dir = excluded.is_dir,
                            is_project = excluded.is_project,
                            size_bytes = excluded.size_bytes,
                            mtime = excluded.mtime,
                            indexed_at = excluded.indexed_at
                        """,
                        rows_to_upsert,
                    )
                    for r in scan_roots:
                        prefix = str(r).lower()
                        existing = conn.execute(
                            "SELECT path FROM file_index WHERE LOWER(path) LIKE ? AND indexed_at < ?",
                            (prefix + "%", now_ts),
                        ).fetchall()
                        stale = [(row["path"],) for row in existing if not Path(row["path"]).exists()]
                        if stale:
                            conn.executemany("DELETE FROM file_index WHERE path = ?", stale)

                    ts_iso = datetime.now(timezone.utc).isoformat()
                    conn.execute(
                        "INSERT INTO index_meta (key, value) VALUES ('last_indexed_at', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (ts_iso,),
                    )
                    conn.commit()
                finally:
                    conn.close()

            with self._progress_lock:
                self._progress.update(
                    {
                        "running": False,
                        "scanned": scanned,
                        "percent_estimate": 100,
                        "last_indexed_at": ts_iso,
                    }
                )
        except Exception:
            with self._progress_lock:
                self._progress["running"] = False
            raise

        get_pc_history().record_action("refresh_index", f"{len(scan_roots)} roots", "success", f"Indexed {scanned} entries")
        return {
            "ok": True,
            "indexed_count": scanned,
            "roots": [str(r) for r in scan_roots],
            "last_indexed_at": ts_iso,
            "progress": self.get_progress(),
        }

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                total = conn.execute("SELECT COUNT(*) FROM file_index").fetchone()[0]
                projects = conn.execute("SELECT COUNT(*) FROM file_index WHERE is_project = 1").fetchone()[0]
                meta = conn.execute("SELECT value FROM index_meta WHERE key = 'last_indexed_at'").fetchone()
                return {
                    "total_entries": total,
                    "project_count": projects,
                    "last_indexed_at": meta[0] if meta else None,
                    "progress": self.get_progress(),
                }
            finally:
                conn.close()

    def ensure_populated(self) -> None:
        if self.stats()["total_entries"] == 0:
            self.refresh_index()

    @staticmethod
    def _score_match(query_tokens: List[str], full_query: str, row: sqlite3.Row) -> float:
        name = row["name_lower"]
        parent = row["parent_lower"]
        score = 0.0

        if full_query:
            if name == full_query:
                score += 120.0
            elif full_query in name:
                score += 80.0
            elif full_query in parent:
                score += 45.0

        for tok in query_tokens:
            if tok in name:
                score += 32.0
            elif tok in parent:
                score += 18.0
            else:
                ratio = difflib.SequenceMatcher(None, tok, name).ratio()
                if ratio >= 0.62:
                    score += ratio * 24.0

        if full_query:
            ratio_full = difflib.SequenceMatcher(None, full_query, name).ratio()
            if ratio_full >= 0.55:
                score += ratio_full * 28.0

        return score

    @staticmethod
    def _file_contains_keywords(path: Path, keywords: List[str]) -> Optional[str]:
        """Check if a supported document/code file contains all keywords; returns a matching snippet or None."""
        if not keywords or not path.is_file():
            return ""
        ext = path.suffix.lower()
        if ext not in CONTENT_SEARCH_EXTS:
            return None
        try:
            res = read_file_content(str(path), max_chars=40000)
            if not res.get("ok") or res.get("ocr_required"):
                return None
            text = res.get("content") or ""
            low = text.lower()
            if all(k in low for k in keywords):
                # Extract matching line snippet
                for line in text.splitlines():
                    if any(k in line.lower() for k in keywords):
                        return line.strip()[:180]
                return text[:180]
        except Exception:
            return None
        return None

    def search_files(
        self,
        query: str = "",
        extension: Optional[str] = None,
        category: Optional[str] = None,
        folder_hint: Optional[str] = None,
        only_dirs: Optional[bool] = None,
        content_keywords: Optional[str] = None,
        sort_by_recent: bool = False,
        limit: int = 25,
    ) -> Dict[str, Any]:
        """Search the index using exact, substring, fuzzy, folder-scoped, and document-content matching."""
        get_security_manager().assert_active()
        self.ensure_populated()

        clean_q = re.sub(r"[^\w\s.\-+]", " ", (query or "").strip().lower())
        tokens = [t for t in clean_q.split() if len(t) >= 2]
        folder_tokens = [t for t in re.sub(r"[^\w\s]", " ", (folder_hint or "").lower()).split() if len(t) >= 2]
        content_tokens = [t for t in re.sub(r"[^\w\s]", " ", (content_keywords or "").lower()).split() if len(t) >= 2]

        sql = "SELECT * FROM file_index WHERE 1=1"
        params: List[Any] = []

        if extension:
            ext_norm = f".{extension.lstrip('.').lower()}"
            sql += " AND extension = ?"
            params.append(ext_norm)
        if category:
            sql += " AND category = ?"
            params.append(category.lower())
        if only_dirs is True:
            sql += " AND is_dir = 1"
        elif only_dirs is False:
            sql += " AND is_dir = 0"

        for ft in folder_tokens:
            sql += " AND (parent_lower LIKE ? OR name_lower LIKE ?)"
            params.extend([f"%{ft}%", f"%{ft}%"])

        sql += " ORDER BY mtime DESC LIMIT 5000"

        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, params).fetchall()
            finally:
                conn.close()

        candidates: List[tuple[float, Dict[str, Any]]] = []
        for r in rows:
            p = Path(r["path"])
            if is_protected_path(p) or not p.exists():
                continue

            if tokens or clean_q:
                score = self._score_match(tokens, clean_q, r)
                if score < 18.0 and not content_tokens:
                    continue
            else:
                score = 10.0

            snippet = ""
            if content_tokens:
                hit_snippet = self._file_contains_keywords(p, content_tokens)
                if hit_snippet is None:
                    continue
                snippet = hit_snippet
                score += 40.0

            item = {
                "name": r["name"],
                "path": r["path"],
                "is_dir": bool(r["is_dir"]),
                "is_project": bool(r["is_project"]),
                "extension": r["extension"],
                "category": r["category"],
                "size_bytes": r["size_bytes"],
                "modified_at": datetime.fromtimestamp(r["mtime"], tz=timezone.utc).isoformat(),
                "mtime": r["mtime"],
                "score": round(score, 1),
                "snippet": snippet,
            }
            candidates.append((score, item))

        if sort_by_recent:
            candidates.sort(key=lambda x: (x[1]["mtime"], x[0]), reverse=True)
        else:
            candidates.sort(key=lambda x: (x[0], x[1]["mtime"]), reverse=True)

        results = []
        for _, item in candidates[:limit]:
            item.pop("mtime", None)
            results.append(item)

        ambiguous = len(results) > 1 and (not results[0]["score"] > results[1]["score"] + 25.0)

        get_pc_history().record_action(
            "search_files",
            query or content_keywords or category or extension or "all",
            "success",
            f"Found {len(results)} match(es)",
        )
        return {
            "ok": True,
            "query": query,
            "count": len(results),
            "ambiguous": ambiguous,
            "results": results,
        }

    def search_code_symbol(
        self,
        symbol: str,
        extension: Optional[str] = None,
        folder_hint: Optional[str] = None,
        limit: int = 15,
    ) -> Dict[str, Any]:
        """Search inside indexed source code files for a function, class, or text snippet with line numbers."""
        get_security_manager().assert_active()
        self.ensure_populated()

        sym = symbol.strip()
        if not sym:
            return {"ok": False, "count": 0, "matches": [], "message": "Empty search symbol."}

        sql = "SELECT path, name, extension FROM file_index WHERE is_dir = 0 AND category = 'code'"
        params: List[Any] = []
        if extension:
            sql += " AND extension = ?"
            params.append(f".{extension.lstrip('.').lower()}")
        if folder_hint:
            sql += " AND parent_lower LIKE ?"
            params.append(f"%{folder_hint.lower()}%")
        sql += " ORDER BY mtime DESC LIMIT 1500"

        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, params).fetchall()
            finally:
                conn.close()

        sym_l = sym.lower()
        matches: List[Dict[str, Any]] = []
        for r in rows:
            p = Path(r["path"])
            if is_protected_path(p) or not p.is_file():
                continue
            try:
                if p.stat().st_size > 1024 * 1024:
                    continue
                with p.open("r", encoding="utf-8", errors="replace") as fh:
                    for line_no, line in enumerate(fh, start=1):
                        if sym_l in line.lower():
                            matches.append(
                                {
                                    "name": r["name"],
                                    "path": r["path"],
                                    "line": line_no,
                                    "snippet": line.strip()[:160],
                                }
                            )
                            break
                if len(matches) >= limit:
                    break
            except OSError:
                continue

        get_pc_history().record_action("search_code_symbol", sym, "success", f"Found {len(matches)} code match(es)")
        return {"ok": True, "symbol": sym, "count": len(matches), "matches": matches}

    def find_projects(self, query: str = "", limit: int = 15) -> Dict[str, Any]:
        """Discover coding/college projects and their associated files."""
        get_security_manager().assert_active()
        self.ensure_populated()

        clean_q = re.sub(r"[^\w\s\-+]", " ", (query or "").strip().lower())
        tokens = [t for t in clean_q.split() if len(t) >= 2]

        with self._lock:
            conn = self._connect()
            try:
                proj_rows = conn.execute(
                    "SELECT * FROM file_index WHERE is_project = 1 ORDER BY mtime DESC"
                ).fetchall()
            finally:
                conn.close()

        scored: List[tuple[float, sqlite3.Row]] = []
        for row in proj_rows:
            p = Path(row["path"])
            if not p.exists() or is_protected_path(p):
                continue

            score = self._score_match(tokens, clean_q, row) if tokens else 10.0

            if tokens and score < 30.0:
                for doc_name in ("README.md", "readme.md", "package.json", "pyproject.toml"):
                    doc_path = p / doc_name
                    if doc_path.is_file() and doc_path.stat().st_size <= 200_000:
                        try:
                            with doc_path.open("r", encoding="utf-8", errors="replace") as fh:
                                text = fh.read().lower()
                            hits = sum(1 for tok in tokens if tok in text)
                            if hits > 0:
                                score += hits * 26.0
                                break
                        except OSError:
                            pass

            if not tokens or score >= 20.0:
                scored.append((score, row))

        scored.sort(key=lambda x: (x[0], x[1]["mtime"]), reverse=True)

        projects: List[Dict[str, Any]] = []
        for score, row in scored[:limit]:
            proj_dir = Path(row["path"])
            sample_files = []
            try:
                for child in sorted(proj_dir.iterdir(), key=lambda x: (x.is_dir(), x.name.lower()))[:12]:
                    sample_files.append(
                        {"name": child.name, "path": str(child), "is_dir": child.is_dir()}
                    )
            except OSError:
                pass
            projects.append(
                {
                    "name": row["name"],
                    "path": row["path"],
                    "score": round(score, 1),
                    "modified_at": datetime.fromtimestamp(row["mtime"], tz=timezone.utc).isoformat(),
                    "files": sample_files,
                }
            )

        ambiguous = len(projects) > 1 and (projects[0]["score"] <= projects[1]["score"] + 25.0)
        return {
            "ok": True,
            "query": query,
            "count": len(projects),
            "ambiguous": ambiguous,
            "projects": projects,
        }


_file_search_index: Optional[FileSearchIndex] = None


def get_file_search_index() -> FileSearchIndex:
    global _file_search_index
    if _file_search_index is None:
        _file_search_index = FileSearchIndex()
    return _file_search_index
