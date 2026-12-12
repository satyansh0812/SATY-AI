"""Permission-gated OpenCV webcam manager (disabled by default until explicitly activated)."""

from __future__ import annotations

import base64
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from backend.config import get_settings
from backend.utils.audit_log import log_audit_event
from backend.utils.security import SecurityViolationError, get_security_manager


class WebcamManager:
    """Controls OpenCV webcam access strictly behind explicit user activation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._enabled = False
        self._capture = None
        self._device_index = 0

    @property
    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "device_index": self._device_index,
                "active_handle": self._capture is not None,
            }

    def activate(self, explicit_permission: bool = False, device_index: int = 0) -> Dict[str, Any]:
        sec = get_security_manager()
        sec.assert_active()

        if not explicit_permission:
            raise SecurityViolationError(
                "Webcam activation requires explicit user permission."
            )

        with self._lock:
            if self._enabled and self._capture is not None:
                return {"ok": True, "enabled": True, "message": "Webcam is already active, Sir."}

            try:
                import cv2

                cap = cv2.VideoCapture(device_index, cv2.CAP_DSHOW)
                if not cap or not cap.isOpened():
                    if cap:
                        cap.release()
                    cap = cv2.VideoCapture(device_index)
                if not cap or not cap.isOpened():
                    if cap:
                        cap.release()
                    return {
                        "ok": False,
                        "enabled": False,
                        "message": "No accessible webcam device was detected on this system.",
                    }
                self._capture = cap
                self._enabled = True
                self._device_index = device_index
                log_audit_event("webcam_activate", "success", {"device_index": device_index}, risk_level="medium")
                return {"ok": True, "enabled": True, "message": "Webcam activated with your permission, Sir."}
            except Exception as exc:
                log_audit_event("webcam_activate", "error", {"error": str(exc)}, risk_level="medium")
                return {"ok": False, "enabled": False, "message": f"Webcam activation failed: {exc}"}

    def deactivate(self) -> Dict[str, Any]:
        with self._lock:
            if self._capture is not None:
                try:
                    self._capture.release()
                except Exception:
                    pass
                self._capture = None
            was_enabled = self._enabled
            self._enabled = False

        if was_enabled:
            log_audit_event("webcam_deactivate", "success", {}, risk_level="low")
        return {"ok": True, "enabled": False, "message": "Webcam disabled and hardware released, Sir."}

    def capture_frame(self, save: bool = True) -> Dict[str, Any]:
        sec = get_security_manager()
        sec.assert_active()

        with self._lock:
            if not self._enabled or self._capture is None:
                return {
                    "ok": False,
                    "message": "Webcam is currently disabled. Activate it explicitly before capturing a frame.",
                }
            ret, frame = self._capture.read()

        if not ret or frame is None:
            return {"ok": False, "message": "Failed to read frame from webcam."}

        import cv2

        ok_enc, buffer = cv2.imencode(".jpg", frame)
        if not ok_enc:
            return {"ok": False, "message": "Failed to encode webcam frame."}

        jpg_bytes = buffer.tobytes()
        saved_path: Optional[Path] = None
        if save:
            settings = get_settings()
            settings.ensure_directories()
            filename = f"webcam_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
            saved_path = settings.uploads_dir / filename
            saved_path.write_bytes(jpg_bytes)

        log_audit_event("webcam_capture", "success", {"saved_path": str(saved_path) if saved_path else None}, risk_level="medium")
        return {
            "ok": True,
            "image_bytes": jpg_bytes,
            "image_base64": base64.b64encode(jpg_bytes).decode("ascii"),
            "mime_type": "image/jpeg",
            "saved_path": str(saved_path) if saved_path else None,
        }


_webcam_manager = WebcamManager()


def get_webcam_manager() -> WebcamManager:
    return _webcam_manager
