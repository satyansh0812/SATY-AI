"""Tests for SATY Full PC Access, File Intelligence, App Control, and Strict Read-Only Policy."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.automation.application_control import (
    discover_installed_applications,
    list_running_applications,
    request_close_application,
)
from backend.automation.file_search import FileSearchIndex
from backend.automation.filesystem import (
    execute_delete_file,
    execute_modify_file,
    execute_move_or_rename,
    get_file_metadata,
    list_drives,
)
from backend.automation.intent_router import PCIntentRouter, execute_tool
from backend.automation.permissions import ReadOnlyPolicyError, validate_pc_path
from backend.automation.windows_control import request_power_action
from backend.core.memory import MemoryManager
from backend.database.sqlite_db import SQLiteDatabase
from backend.main import create_app
from backend.utils.security import SecurityViolationError, get_security_manager


@pytest.fixture(autouse=True)
def reset_sec():
    sec = get_security_manager()
    sec.reset_emergency_stop()
    yield
    sec.reset_emergency_stop()


def test_real_windows_drives_and_installed_apps():
    drives = list_drives()
    assert len(drives) >= 1
    assert any(d["drive"].upper().startswith("C:") for d in drives)

    apps = discover_installed_applications()
    assert len(apps) >= 3

    running = list_running_applications(limit=20)
    assert isinstance(running, list)


def test_protected_paths_and_credentials_blocked():
    with pytest.raises(SecurityViolationError):
        validate_pc_path(r"C:\Windows\System32\drivers\etc\hosts", must_exist=False)

    with pytest.raises(SecurityViolationError):
        validate_pc_path(
            r"C:\Users\sysy7\AppData\Local\Google\Chrome\User Data\Default\Login Data",
            must_exist=False,
        )

    with pytest.raises(SecurityViolationError):
        validate_pc_path(r"C:\Users\sysy7\.ssh\id_rsa", must_exist=False)

    p = validate_pc_path(r"C:\SATY\backend\main.py", must_exist=True)
    assert p.name == "main.py"


def test_indexed_search_projects_and_ambiguity(tmp_path: Path, monkeypatch):
    packwise = tmp_path / "Projects" / "PackWise"
    packwise.mkdir(parents=True)
    (packwise / "package.json").write_text('{"name": "packwise"}', encoding="utf-8")
    (packwise / "README.md").write_text("PackWise: packaged food scanner and nutrition advisor", encoding="utf-8")

    ads = tmp_path / "College" / "third-semester ADS"
    ads.mkdir(parents=True)
    (ads / "trees_notes.txt").write_text("AVL trees and Data Visualization questions", encoding="utf-8")
    (ads / "lecture1.pptx").write_bytes(b"fake pptx header")

    cpp_old = tmp_path / "Code" / "old_sort.cpp"
    cpp_old.parent.mkdir(parents=True)
    cpp_old.write_text("int main(){return 0;}", encoding="utf-8")
    os.utime(cpp_old, (1700000000, 1700000000))

    cpp_new = tmp_path / "Code" / "Program14.cpp"
    cpp_new.write_text("void heapify(int arr[], int n, int i) {}\nint main(){return 0;}", encoding="utf-8")

    idx = FileSearchIndex(index_db_path=tmp_path / "idx.db")
    res = idx.refresh_index(roots=[tmp_path])
    assert res["ok"] is True
    assert res["indexed_count"] >= 6

    p1 = idx.find_projects("PackWise")
    assert p1["count"] == 1
    assert p1["projects"][0]["name"] == "PackWise"

    p2 = idx.find_projects("packaged food")
    assert p2["count"] == 1
    assert p2["projects"][0]["name"] == "PackWise"

    ppt = idx.search_files(category="presentation", folder_hint="college")
    assert ppt["count"] == 1
    assert ppt["results"][0]["name"] == "lecture1.pptx"

    cpp = idx.search_files(extension=".cpp", sort_by_recent=True)
    assert cpp["results"][0]["name"] == "Program14.cpp"

    sym = idx.search_code_symbol("heapify", extension=".cpp")
    assert sym["count"] == 1
    assert sym["matches"][0]["line"] == 1

    (tmp_path / "College" / "report_final.txt").write_text("report", encoding="utf-8")
    (tmp_path / "Code" / "report_final.txt").write_text("report", encoding="utf-8")
    idx.refresh_index(roots=[tmp_path])
    amb = idx.search_files(query="report_final.txt")
    assert amb["count"] == 2
    assert amb["ambiguous"] is True

    monkeypatch.setattr("backend.automation.intent_router.get_file_search_index", lambda: idx)
    router = PCIntentRouter()
    routed = router.route("find my PackWise project")
    assert routed is not None
    assert "PackWise" in routed["reply"]

    routed_ppt = router.route("Find all PowerPoint files in my college folder")
    assert routed_ppt is not None
    assert "lecture1.pptx" in routed_ppt["reply"]

    routed_sym = router.route("Find the function named heapify in my C++ files")
    assert routed_sym is not None
    assert "Program14.cpp" in routed_sym["reply"]


def test_readonly_policy_blocks_all_writes(tmp_path: Path):
    lock_req = request_power_action("lock")
    assert lock_req["requires_confirmation"] is True

    f1 = tmp_path / "temp_note.txt"
    f1.write_text("hello saty", encoding="utf-8")
    f2 = tmp_path / "renamed_note.txt"

    # All write/delete/move/modify/exec operations are strictly impossible
    with pytest.raises(ReadOnlyPolicyError):
        execute_delete_file(str(f1))
    with pytest.raises(ReadOnlyPolicyError):
        execute_move_or_rename(str(f1), str(f2))
    with pytest.raises(ReadOnlyPolicyError):
        execute_modify_file(str(f1), "tampered")
    with pytest.raises(ReadOnlyPolicyError):
        execute_tool("delete_file", {"path": str(f1)})
    with pytest.raises(ReadOnlyPolicyError):
        execute_tool("run_code_file", {"path": str(f1)})
    with pytest.raises(ValueError):
        execute_tool("arbitrary_shell_exec", {"cmd": "dir"})

    assert f1.exists()
    assert f1.read_text(encoding="utf-8") == "hello saty"

    close_res = request_close_application("nonexistent_app_xyz_123")
    assert close_res["ok"] is False


def test_pc_api_readonly_endpoints(tmp_path: Path):
    app = create_app()
    db = SQLiteDatabase(db_path=tmp_path / "pc_api.db")
    app.state.assistant.db = db
    app.state.assistant.memory = MemoryManager(db)
    app.state.assistant.schedule.db = db

    sample_file = tmp_path / "demo.txt"
    sample_file.write_text("SATY PC test content", encoding="utf-8")

    with TestClient(app) as client:
        assert client.get("/api/pc/drives").status_code == 200
        assert client.get("/api/pc/read-only-status").json()["mode"] == "STRICT_READ_ONLY"
        assert client.get("/api/pc/index/progress").status_code == 200

        folder_res = client.get("/api/pc/folder", params={"path": str(tmp_path)})
        assert folder_res.status_code == 200
        assert folder_res.json()["count"] >= 1

        read_res = client.get("/api/pc/file/read", params={"path": str(sample_file)})
        assert read_res.status_code == 200
        assert "SATY PC test content" in read_res.json()["content"]

        meta = get_file_metadata(str(sample_file))
        assert meta["ok"] is True

        # Delete / Move / Modify endpoints are strictly forbidden (403)
        assert client.post("/api/pc/file/delete", json={"path": str(sample_file)}).status_code == 403
        assert client.post("/api/pc/file/move", json={"src_path": str(sample_file), "dst_path": str(tmp_path / "x.txt")}).status_code == 403
        assert client.post("/api/pc/file/modify", json={"path": str(sample_file), "content": "hacked"}).status_code == 403
        assert sample_file.exists()

        lock_res = client.post("/api/pc/power/lock")
        assert lock_res.status_code == 200
        assert lock_res.json()["requires_confirmation"] is True
