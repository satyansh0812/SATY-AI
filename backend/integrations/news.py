"""News integration using RSS feeds (no API key needed) or NewsAPI when configured."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any, Dict, List

import httpx

from backend.config import get_settings


async def get_top_news(limit: int = 5) -> Dict[str, Any]:
    """Fetch real news headlines; never fabricates headlines if unreachable."""
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            if settings.news_api_key:
                resp = await client.get(
                    "https://newsapi.org/v2/top-headlines",
                    params={"language": "en", "pageSize": limit, "apiKey": settings.news_api_key},
                )
                resp.raise_for_status()
                articles = [
                    {
                        "title": a.get("title", ""),
                        "source": (a.get("source") or {}).get("name", "NewsAPI"),
                        "url": a.get("url", ""),
                        "published_at": a.get("publishedAt", ""),
                    }
                    for a in (resp.json().get("articles") or [])[:limit]
                ]
                return {"ok": True, "provider": "newsapi", "articles": articles}

            resp = await client.get(settings.news_rss_url)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            articles: List[Dict[str, str]] = []
            for item in root.findall(".//item")[:limit]:
                articles.append(
                    {
                        "title": (item.findtext("title") or "").strip(),
                        "source": "RSS Feed",
                        "url": (item.findtext("link") or "").strip(),
                        "published_at": (item.findtext("pubDate") or "").strip(),
                    }
                )
            return {"ok": True, "provider": "rss", "articles": articles}
    except Exception as exc:
        return {
            "ok": False,
            "provider": "rss",
            "articles": [],
            "error": f"News feed unavailable: {exc}",
        }
