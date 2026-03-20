"""
RSS/Atom 数据源实现。
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

import aiohttp
import feedparser

from src.models import Article, Config, SourceConfig, SourceType
from src.sources.base import BaseSource, FetchResult
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags
from src.utils.url import normalize_external_link, normalize_social_links_in_text

logger = get_logger(__name__)


class RSSSource(BaseSource):
    def can_handle(self, source_config: SourceConfig) -> bool:
        return source_config.type in (SourceType.rss, SourceType.atom)

    async def fetch(self, source_config: SourceConfig, cfg: Config) -> FetchResult:
        start = time.monotonic()
        try:
            articles = await _fetch_feed(
                url=source_config.url,
                source_name=source_config.name,
                source_type=source_config.type,
                language=source_config.language,
                cfg=cfg,
            )
            return FetchResult(
                source_name=source_config.name,
                articles=articles,
                success=bool(articles),
                duration=time.monotonic() - start,
            )
        except Exception as e:
            return FetchResult(
                source_name=source_config.name,
                articles=[],
                success=False,
                error=str(e),
                duration=time.monotonic() - start,
            )


async def _fetch_feed(
    url: str,
    source_name: str,
    source_type: SourceType,
    language: str,
    cfg: Config,
) -> list[Article]:
    timeout = aiohttp.ClientTimeout(
        connect=cfg.request_timeout[0],
        sock_read=cfg.request_timeout[1],
    )
    headers = {"User-Agent": cfg.user_agent}

    async with aiohttp.ClientSession(headers=headers, timeout=timeout, trust_env=True) as session:
        async with session.get(url) as resp:
            resp.raise_for_status()
            content = await resp.read()

    feed = feedparser.parse(content)
    articles: list[Article] = []

    for entry in feed.entries[: cfg.max_articles_per_source]:
        raw_title = entry.get("title", "")
        raw_link = entry.get("link", "")
        raw_summary = entry.get("summary", "")

        # 解析发布时间
        published_at = None
        if entry.get("published_parsed"):
            try:
                published_at = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
            except Exception:
                pass
        elif entry.get("published"):
            from src.utils.date import parse_datetime
            published_at = parse_datetime(entry.get("published"))

        art = Article(
            title=clean_html_tags(normalize_social_links_in_text(raw_title)),
            link=normalize_external_link(raw_link),
            summary=normalize_social_links_in_text(clean_html_tags(raw_summary)),
            source=source_name,
            source_type=source_type,
            language=language,
            published_at=published_at,
        )
        articles.append(art)

    logger.info("从 %s 获取到 %d 篇文章", source_name, len(articles))
    return articles
