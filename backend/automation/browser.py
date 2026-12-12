"""Safe web browser automation: opening validated URLs, Google Search, and YouTube Search."""

from __future__ import annotations

import urllib.parse
import webbrowser
from typing import Any, Dict

from backend.utils.audit_log import log_audit_event
from backend.utils.security import SecurityViolationError, get_security_manager

QUICK_WEBSITES: Dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com",
    "wikipedia": "https://www.wikipedia.org",
    "reddit": "https://www.reddit.com",
    "stackoverflow": "https://stackoverflow.com",
}


def validate_http_url(raw_url: str) -> str:
    candidate = raw_url.strip()
    if candidate.lower() in QUICK_WEBSITES:
        return QUICK_WEBSITES[candidate.lower()]

    if "://" not in candidate and ":" not in candidate.split("/")[0]:
        if "." in candidate and " " not in candidate:
            candidate = f"https://{candidate}"

    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SecurityViolationError("Only valid http:// or https:// URLs are permitted.")
    return candidate


def open_website(url_or_name: str) -> Dict[str, Any]:
    sec = get_security_manager()
    sec.assert_active()

    safe_url = validate_http_url(url_or_name)
    opened = webbrowser.open(safe_url, new=2)
    log_audit_event("open_website", "success" if opened else "attempted", {"url": safe_url}, risk_level="low")
    return {
        "ok": True,
        "url": safe_url,
        "message": f"Opening {safe_url} in your browser, Sir.",
    }


def search_google(query: str) -> Dict[str, Any]:
    sec = get_security_manager()
    sec.assert_active()

    cleaned = sec.sanitize_user_text(query, max_length=300)
    if not cleaned:
        return {"ok": False, "message": "Please specify what you would like me to search on Google."}
    url = f"https://www.google.com/search?q={urllib.parse.quote_plus(cleaned)}"
    webbrowser.open(url, new=2)
    log_audit_event("search_google", "success", {"query": cleaned}, risk_level="low")
    return {"ok": True, "url": url, "query": cleaned, "message": f"Searching Google for '{cleaned}', Sir."}


def search_youtube(query: str) -> Dict[str, Any]:
    sec = get_security_manager()
    sec.assert_active()

    cleaned = sec.sanitize_user_text(query, max_length=300)
    if not cleaned:
        return {"ok": False, "message": "Please specify what you would like me to search on YouTube."}
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(cleaned)}"
    webbrowser.open(url, new=2)
    log_audit_event("search_youtube", "success", {"query": cleaned}, risk_level="low")
    return {"ok": True, "url": url, "query": cleaned, "message": f"Searching YouTube for '{cleaned}', Sir."}
