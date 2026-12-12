"""Structured audit logging for security-sensitive SATY actions."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Optional

from backend.config import get_settings


def _build_logger() -> logging.Logger:
    settings = get_settings()
    settings.ensure_directories()
    logger = logging.getLogger("saty.audit")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(
        settings.log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    formatter = logging.Formatter("%(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def log_audit_event(
    action: str,
    status: str,
    details: Optional[Dict[str, Any]] = None,
    risk_level: str = "low",
) -> None:
    """Write a JSON-line audit record to the SATY audit log."""
    logger = _build_logger()
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "status": status,
        "risk_level": risk_level,
        "details": details or {},
    }
    logger.info(json.dumps(payload, ensure_ascii=False))
