"""
Nitter X/RSS 数据源 — 竞速模式：asyncio.wait(FIRST_COMPLETED)。
最坏情况从串行 N×15s → 15s（单次超时）。
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone

import ssl

import aiohttp
import feedparser

from src.models import Article, Config, SourceConfig, SourceType
from src.sources.base import BaseSource, FetchResult
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags, clean_tweet_text
from src.utils.url import normalize_external_link, normalize_social_links_in_text

logger = get_logger(__name__)

_USERNAME_RE = re.compile(r"nitter\.[^/]+/([^/]+)/rss", re.IGNORECASE)


def _extract_username(url: str) -> str | None:
    m = _USERNAME_RE.search(url)
    return m.group(1) if m else None


class NitterSource(BaseSource):
    def can_handle(self, source_config: SourceConfig) -> bool:
        return source_config.type == SourceType.x_rss

    async def fetch(self, source_config: SourceConfig, cfg: Config) -> FetchResult:
        start = time.monotonic()
        username = _extract_username(source_config.url)

        if not username:
            return FetchResult(
                source_name=source_config.name,
                articles=[],
                success=False,
                error=f"无法解析 Nitter URL 中的用户名: {source_config.url}",
                duration=time.monotonic() - start,
            )

        urls = [f"https://{inst}/{username}/rss" for inst in cfg.nitter_instances]
        if not urls:
            urls = [source_config.url]

        try:
            articles = await _race_fetch(
                urls=urls,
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


def _make_ssl_ctx() -> ssl.SSLContext:
    """强制 HTTP/1.1：部分 Nitter 实例不支持 HTTP/2，ALPN 协商失败会导致连接超时。"""
    ctx = ssl.create_default_context()
    ctx.set_alpn_protocols(["http/1.1"])
    return ctx


async def _try_one_url(
    url: str,
    source_name: str,
    source_type: SourceType,
    language: str,
    cfg: Config,
) -> list[Article]:
    """抓取单个 Nitter 实例，成功则返回 Article 列表，否则抛出异常。"""
    timeout = aiohttp.ClientTimeout(
        connect=cfg.request_timeout[0],
        sock_read=cfg.request_timeout[1],
    )
    headers = {"User-Agent": cfg.user_agent}
    connector = aiohttp.TCPConnector(ssl=_make_ssl_ctx())

    async with aiohttp.ClientSession(headers=headers, timeout=timeout, connector=connector, trust_env=True) as session:
        async with session.get(url) as resp:
            resp.raise_for_status()
            content = await resp.read()

    feed = feedparser.parse(content)
    if not feed.entries:
        raise ValueError("空 feed")

    articles: list[Article] = []
    for entry in feed.entries[: cfg.max_articles_per_source]:
        raw_title = entry.get("title", "")
        raw_link = entry.get("link", "")
        raw_summary = entry.get("summary", "")

        title = clean_tweet_text(clean_html_tags(raw_title))
        summary = clean_tweet_text(normalize_social_links_in_text(clean_html_tags(raw_summary)))

        published_at = None
        if entry.get("published_parsed"):
            try:
                published_at = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
            except Exception:
                pass

        art = Article(
            title=title,
            link=normalize_external_link(raw_link),
            summary=summary,
            source=source_name,
            source_type=source_type,
            language=language,
            published_at=published_at,
        )
        articles.append(art)

    return articles


async def _race_fetch(
    urls: list[str],
    source_name: str,
    source_type: SourceType,
    language: str,
    cfg: Config,
) -> list[Article]:
    """同时向所有 Nitter 实例发请求，取最快成功者，其余取消。"""
    loop = asyncio.get_event_loop()
    tasks = {
        loop.create_task(
            _try_one_url(url, source_name, source_type, language, cfg),
            name=url,
        )
        for url in urls
    }

    pending = set(tasks)
    result: list[Article] = []

    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is None:
                result = task.result()
                # 取消剩余任务
                for t in pending:
                    t.cancel()
                logger.info("Nitter 竞速成功: %s (%d 篇)", source_name, len(result))
                return result
            else:
                logger.debug("Nitter 实例失败 [%s]: %s", task.get_name(), exc)

    raise RuntimeError(f"所有 Nitter 实例均失败: {source_name}")
