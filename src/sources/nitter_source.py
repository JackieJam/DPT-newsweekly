"""
Nitter X/RSS 数据源 — 竞速模式：asyncio.wait(FIRST_COMPLETED)。
最坏情况从串行 N×15s → 15s（单次超时）。
"""

from __future__ import annotations

import asyncio
import re
import socket
import time
from datetime import datetime, timezone
import ssl
from urllib.parse import urlparse

import aiohttp
import feedparser

from src.models import Article, Config, SourceConfig, SourceType
from src.sources.base import BaseSource, FetchResult
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags, clean_tweet_text
from src.utils.url import normalize_external_link, normalize_social_links_in_text

logger = get_logger(__name__)

_USERNAME_RE = re.compile(r"nitter\.[^/]+/([^/]+)/rss", re.IGNORECASE)
_INSTANCE_SCORE: dict[str, int] = {}
_NITTER_BATCH_SIZE = 2
_NITTER_FETCH_CONCURRENCY = 3
_RSS_PREFIXES = (b"<?xml", b"<rss", b"<feed")
# Semaphore 惰性初始化：在事件循环启动后才创建，兼容 Python 3.10+
_NITTER_FETCH_LIMITER: asyncio.Semaphore | None = None
_HOST_LIMITERS: dict[str, asyncio.Semaphore] = {}
_DISCOVER_LOCK: asyncio.Lock | None = None
_DISCOVERED_INSTANCES: list[str] | None = None


def _get_fetch_limiter() -> asyncio.Semaphore:
    global _NITTER_FETCH_LIMITER
    if _NITTER_FETCH_LIMITER is None:
        _NITTER_FETCH_LIMITER = asyncio.Semaphore(_NITTER_FETCH_CONCURRENCY)
    return _NITTER_FETCH_LIMITER


def _get_discover_lock() -> asyncio.Lock:
    global _DISCOVER_LOCK
    if _DISCOVER_LOCK is None:
        _DISCOVER_LOCK = asyncio.Lock()
    return _DISCOVER_LOCK


def _extract_username(url: str) -> str | None:
    m = _USERNAME_RE.search(url)
    return m.group(1) if m else None


def _build_external_x_feed_url(cfg: Config, username: str) -> str:
    base = cfg.x_rss_base_url.rstrip("/")
    path = cfg.x_rss_path_template.format(username=username)
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}"


def _is_external_x_feed_url(url: str, cfg: Config) -> bool:
    if not cfg.x_rss_base_url:
        return False
    base = cfg.x_rss_base_url.rstrip("/")
    return url == base or url.startswith(f"{base}/")


def _instance_host(url: str) -> str:
    return urlparse(url).netloc or url


def _prioritize_urls(urls: list[str]) -> list[str]:
    return sorted(urls, key=lambda url: _INSTANCE_SCORE.get(_instance_host(url), 0), reverse=True)


def _looks_like_rss(content: bytes) -> bool:
    head = content.lstrip().lower()[:128]
    return any(head.startswith(prefix) for prefix in _RSS_PREFIXES)


def _host_limiter(host: str) -> asyncio.Semaphore:
    if host not in _HOST_LIMITERS:
        _HOST_LIMITERS[host] = asyncio.Semaphore(1)
    return _HOST_LIMITERS[host]


class NitterSource(BaseSource):
    def can_handle(self, source_config: SourceConfig) -> bool:
        return source_config.type == SourceType.x_rss

    async def fetch(self, source_config: SourceConfig, cfg: Config) -> FetchResult:
        start = time.monotonic()
        username = source_config.username or _extract_username(source_config.url)

        if not username:
            return FetchResult(
                source_name=source_config.name,
                articles=[],
                success=False,
                error=f"无法解析 Nitter URL 中的用户名: {source_config.url}",
                duration=time.monotonic() - start,
            )

        if cfg.x_rss_base_url:
            urls = [_build_external_x_feed_url(cfg, username)]
        else:
            urls = [f"https://{inst}/{username}/rss" for inst in cfg.nitter_instances]
            if not urls:
                urls = [source_config.url]

        try:
            async with _get_fetch_limiter():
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


def _make_ssl_ctx(insecure: bool = False) -> ssl.SSLContext:
    """强制 HTTP/1.1；必要时允许宽松证书校验以兼容公共 Nitter 镜像。"""
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    ctx.set_alpn_protocols(["http/1.1"])
    return ctx


async def _fetch_url_content(url: str, cfg: Config, insecure_ssl: bool = False) -> bytes:
    host = _instance_host(url)
    is_external_backend = _is_external_x_feed_url(url, cfg)
    timeout = aiohttp.ClientTimeout(
        connect=cfg.request_timeout[0] if is_external_backend else min(cfg.request_timeout[0], 4),
        sock_read=cfg.request_timeout[1] if is_external_backend else min(cfg.request_timeout[1], 8),
    )
    headers = {"User-Agent": cfg.user_agent}
    connector = aiohttp.TCPConnector(
        ssl=_make_ssl_ctx(insecure=insecure_ssl),
        family=socket.AF_INET,
    )

    async with _host_limiter(host):
        async with aiohttp.ClientSession(headers=headers, timeout=timeout, connector=connector, trust_env=True) as session:
            async with session.get(url) as resp:
                resp.raise_for_status()
                return await resp.read()


async def _probe_instance(instance: str, cfg: Config, sample_username: str = "OpenAI") -> bool:
    url = f"https://{instance}/{sample_username}/rss"
    timeout = aiohttp.ClientTimeout(connect=2, sock_read=4)
    headers = {"User-Agent": "Mozilla/5.0"}
    host = _instance_host(url)

    for insecure_ssl in (False, True):
        try:
            connector = aiohttp.TCPConnector(
                ssl=_make_ssl_ctx(insecure=insecure_ssl),
                family=socket.AF_INET,
            )
            async with _host_limiter(host):
                async with aiohttp.ClientSession(headers=headers, timeout=timeout, connector=connector, trust_env=True) as session:
                    async with session.get(url) as resp:
                        resp.raise_for_status()
                        content = await resp.read()
            if _looks_like_rss(content):
                feed = feedparser.parse(content)
                return bool(feed.entries)
        except Exception:
            continue
    return False


async def discover_nitter_instances(cfg: Config, sample_username: str = "OpenAI") -> list[str]:
    """预检当前机器可用的 Nitter 实例，避免每个账号重复超时。"""
    global _DISCOVERED_INSTANCES

    async with _get_discover_lock():
        if _DISCOVERED_INSTANCES is not None:
            return list(_DISCOVERED_INSTANCES)

        if not cfg.nitter_instances:
            _DISCOVERED_INSTANCES = []
            return []

        async def _probe_with_instance(instance: str) -> tuple[str, bool]:
            return instance, await _probe_instance(instance, cfg, sample_username=sample_username)

        working: list[str] = []
        tasks = [
            asyncio.create_task(_probe_with_instance(instance))
            for instance in cfg.nitter_instances
        ]
        for task in asyncio.as_completed(tasks):
            try:
                instance, ok = await task
                if ok:
                    working.append(instance)
            except Exception:
                continue

        # 保持原配置顺序，只保留可用实例
        _DISCOVERED_INSTANCES = [instance for instance in cfg.nitter_instances if instance in working]
        return list(_DISCOVERED_INSTANCES)


async def probe_x_feed_backend(cfg: Config) -> tuple[bool, str]:
    """预检当前配置下的 X 源抓取后端。"""
    sample_username = cfg.x_rss_probe_username or "OpenAI"

    if cfg.x_rss_base_url:
        url = _build_external_x_feed_url(cfg, sample_username)
        try:
            contents = await _fetch_url_content(url, cfg, insecure_ssl=False)
        except Exception:
            try:
                contents = await _fetch_url_content(url, cfg, insecure_ssl=True)
            except Exception as e:
                return False, f"外部 X RSS 后端不可用: {e}"

        if not _looks_like_rss(contents):
            return False, "外部 X RSS 后端返回内容不是 RSS/XML"
        feed = feedparser.parse(contents)
        if not feed.entries:
            return False, "外部 X RSS 后端返回空 feed"
        return True, f"external:{cfg.x_rss_base_url}"

    working = await discover_nitter_instances(cfg, sample_username=sample_username)
    if working:
        return True, ", ".join(working)
    return False, "当前机器无法连通任何 Nitter 实例"


async def _try_one_url(
    url: str,
    source_name: str,
    source_type: SourceType,
    language: str,
    cfg: Config,
) -> list[Article]:
    """抓取单个 Nitter 实例，成功则返回 Article 列表，否则抛出异常。"""
    last_error: Exception | None = None
    contents: bytes | None = None

    for insecure_ssl in (False, True):
        try:
            contents = await _fetch_url_content(url, cfg, insecure_ssl=insecure_ssl)
            break
        except Exception as e:
            last_error = e
            if insecure_ssl:
                raise

    if contents is None:
        raise last_error or RuntimeError("Nitter 抓取失败")

    if not _looks_like_rss(contents):
        raise ValueError("返回内容不是 RSS/XML")

    feed = feedparser.parse(contents)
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
    """按小批量竞速 Nitter 实例，减少瞬时并发并优先复用成功镜像。"""
    loop = asyncio.get_running_loop()
    ordered_urls = _prioritize_urls(urls)
    failures: list[str] = []

    for start in range(0, len(ordered_urls), _NITTER_BATCH_SIZE):
        batch = ordered_urls[start:start + _NITTER_BATCH_SIZE]
        tasks = {
            loop.create_task(
                _try_one_url(url, source_name, source_type, language, cfg),
                name=url,
            )
            for url in batch
        }
        pending = set(tasks)

        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                url = task.get_name()
                host = _instance_host(url)
                exc = task.exception()
                if exc is None:
                    result = task.result()
                    _INSTANCE_SCORE[host] = _INSTANCE_SCORE.get(host, 0) + 2
                    for t in pending:
                        t.cancel()
                    logger.info("Nitter 竞速成功: %s via %s (%d 篇)", source_name, host, len(result))
                    return result

                _INSTANCE_SCORE[host] = _INSTANCE_SCORE.get(host, 0) - 1
                short_err = str(exc).strip().replace("\n", " ")
                failures.append(f"{host}: {short_err[:80]}")
                logger.debug("Nitter 实例失败 [%s]: %s", url, exc)

        # 当前批次全部失败后，再继续下一批

    details = "; ".join(failures[:4]) if failures else "无可用实例"
    raise RuntimeError(f"所有 Nitter 实例均失败: {source_name} | {details}")
