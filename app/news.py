import os
import feedparser
from . import db

FEEDS = [
    url.strip()
    for url in os.getenv(
        "NEWS_FEEDS",
        "https://www.e1.ru/news/rss/,https://tass.ru/rss/v2.xml"
    ).split(",")
    if url.strip()
]


def fetch_news(limit=6):
    items = []

    for feed_url in FEEDS:
        try:
            parsed = feedparser.parse(feed_url)
            for entry in parsed.entries[:4]:
                items.append({
                    "title": entry.get("title", "Без заголовка"),
                    "link": entry.get("link", ""),
                    "summary": (entry.get("summary", "") or "")[:240],
                    "published": entry.get("published", ""),
                })
        except Exception:
            continue

    seen = set()
    unique = []
    for item in items:
        if item["link"] and item["link"] not in seen:
            seen.add(item["link"])
            unique.append(item)

    if unique:
        db.cache_news(unique[:20])
        return unique[:limit]

    return db.get_cached_news(limit)