"""Modular Email client (IMAP read / SMTP send with mandatory explicit confirmation)."""

from __future__ import annotations

import email
import imaplib
import smtplib
from email.header import decode_header
from email.message import EmailMessage
from typing import Any, Dict, List

from backend.config import get_settings
from backend.utils.audit_log import log_audit_event
from backend.utils.security import get_security_manager


def email_status() -> Dict[str, Any]:
    s = get_settings()
    imap_ready = bool(s.email_imap_host and s.email_address and s.email_password)
    smtp_ready = bool(s.email_smtp_host and s.email_address and s.email_password)
    return {
        "configured": imap_ready or smtp_ready,
        "imap_ready": imap_ready,
        "smtp_ready": smtp_ready,
        "email_address": s.email_address or None,
        "missing_env_vars": [
            k
            for k, v in {
                "EMAIL_IMAP_HOST": s.email_imap_host,
                "EMAIL_SMTP_HOST": s.email_smtp_host,
                "EMAIL_ADDRESS": s.email_address,
                "EMAIL_PASSWORD": s.email_password,
            }.items()
            if not v
        ],
    }


def _decode_mime(value: str) -> str:
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for text, enc in parts:
        if isinstance(text, bytes):
            decoded.append(text.decode(enc or "utf-8", errors="replace"))
        else:
            decoded.append(text)
    return "".join(decoded)


def fetch_recent_emails(limit: int = 5) -> Dict[str, Any]:
    """Read recent inbox headers via IMAP when configured; never fabricates emails."""
    s = get_settings()
    if not (s.email_imap_host and s.email_address and s.email_password):
        return {
            "ok": False,
            "configured": False,
            "emails": [],
            "message": "Email IMAP credentials are not configured. Set EMAIL_IMAP_HOST, EMAIL_ADDRESS, and EMAIL_PASSWORD in .env.",
        }

    try:
        items: List[Dict[str, str]] = []
        with imaplib.IMAP4_SSL(s.email_imap_host, s.email_imap_port) as mail:
            mail.login(s.email_address, s.email_password)
            mail.select("INBOX", readonly=True)
            _, data = mail.search(None, "ALL")
            ids = data[0].split()[-limit:]
            for msg_id in reversed(ids):
                _, msg_data = mail.fetch(msg_id, "(RFC822.HEADER)")
                raw = msg_data[0][1]
                msg = email.message_from_bytes(raw)
                items.append(
                    {
                        "subject": _decode_mime(msg.get("Subject", "(No Subject)")),
                        "from": _decode_mime(msg.get("From", "")),
                        "date": msg.get("Date", ""),
                    }
                )
        return {"ok": True, "configured": True, "emails": items}
    except Exception as exc:
        return {"ok": False, "configured": True, "emails": [], "message": f"IMAP fetch failed: {exc}"}


def request_send_email_confirmation(to_addr: str, subject: str, body: str) -> Dict[str, Any]:
    """Require explicit user confirmation before sending any email."""
    sec = get_security_manager()
    sec.assert_active()

    s = get_settings()
    if not (s.email_smtp_host and s.email_address and s.email_password):
        return {
            "ok": False,
            "configured": False,
            "message": "SMTP email credentials are not configured. Set EMAIL_SMTP_HOST, EMAIL_ADDRESS, and EMAIL_PASSWORD in .env.",
        }

    pending = sec.create_confirmation(
        action_type="send_email",
        description=f"Send email to '{to_addr}' with subject '{subject[:80]}'",
        payload={"to": to_addr.strip(), "subject": subject.strip(), "body": body},
        risk_level="high",
    )
    return {
        "ok": False,
        "requires_confirmation": True,
        "confirmation": pending.to_dict(),
        "message": f"Explicit permission is required before sending an email to {to_addr}, Sir.",
    }


def execute_send_email(to_addr: str, subject: str, body: str) -> Dict[str, Any]:
    """Send an email via SMTP after confirmation has been approved."""
    sec = get_security_manager()
    sec.assert_active()
    s = get_settings()

    msg = EmailMessage()
    msg["From"] = s.email_address
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(s.email_smtp_host, s.email_smtp_port, timeout=15) as server:
            server.starttls()
            server.login(s.email_address, s.email_password)
            server.send_message(msg)
        log_audit_event("send_email", "success", {"to": to_addr, "subject": subject}, risk_level="high")
        return {"ok": True, "message": f"Email sent to {to_addr}, Sir."}
    except Exception as exc:
        log_audit_event("send_email", "error", {"to": to_addr, "error": str(exc)}, risk_level="high")
        return {"ok": False, "message": f"Failed to send email: {exc}"}
