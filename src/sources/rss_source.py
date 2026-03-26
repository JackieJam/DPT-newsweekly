"""
RSS/Atom 数据源实现。
Session 采用模块级惰性单例，避免每次请求重建 TCP 连接。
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

# 模块级 Session 单例，按 User-Agent 缓存（403 重试时需要切换 UA）
_rss_sessions: dict[str, aiohttp.ClientSession] = {}


def _get_rss_session(user_agent: str, timeout: aiohttp.ClientTimeout) -> aiohttp.ClientSession:
    if user_agent not in _rss_sessions or _rss_sessions[user_agent].closed:
        _rss_sessions[user_agent] = aiohttp.ClientSession(
            headers={
                "User-Agent": user_agent,
                "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Cache-Control": "no-cache",
            },
            timeout=timeout,
            trust_env=True,
        )
    return _rss_sessions[user_agent]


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
    user_agents = [cfg.user_agent]
    if cfg.user_agent != "Mozilla/5.0":
        user_agents.append("Mozilla/5.0")

    last_error: Exception | None = None
    content: bytes | None = None
    for user_agent in user_agents:
        try:
            session = _get_rss_session(user_agent, timeout)
            async with session.get(url) as resp:
                resp.raise_for_status()
                content = await resp.read()
                break
        except aiohttp.ClientResponseError as e:
            last_error = e
            if e.status != 403 or user_agent == user_agents[-1]:
                raise
            logger.info("RSS 抓取 403，使用简洁 User-Agent 重试: %s", source_name)
        except Exception as e:
            last_error = e
            raise

    if content is None:
        raise last_error or RuntimeError(f"抓取 RSS 失败: {source_name}")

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
