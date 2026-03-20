"""
URL 处理工具 — 规范化，把 nitter/twitter 统一为 x.com。
"""

from __future__ import annotations

import re
from urllib.parse import urlparse, urlunparse

_SOCIAL_URL_PATTERN = re.compile(
    r"(?:(?:https?://)?(?:www\.)?(?:[^/\s]+\.)?nitter\.[a-z0-9.-]+/[^\s<>\"]+|"
    r"(?:https?://)?(?:www\.)?(?:mobile\.)?twitter\.com/[^\s<>\"]+|"
    r"(?:https?://)?(?:www\.)?x\.com/[^\s<>\"]+)",
    flags=re.IGNORECASE,
)


def _ensure_scheme(url: str) -> str:
    value = (url or "").strip()
    if not value:
        return ""
    if value.startswith("//"):
        return f"https:{value}"
    if re.match(
        r"^(?:www\.)?(?:[^/\s]+\.)?nitter\.[a-z0-9.-]+/|"
        r"^(?:www\.)?(?:mobile\.)?twitter\.com/|"
        r"^(?:www\.)?x\.com/",
        value,
        flags=re.IGNORECASE,
    ):
        return f"https://{value.lstrip('/')}"
    return value


def _is_nitter_host(host: str) -> bool:
    h = host.lower().strip(".")
    return h == "nitter.net" or h.startswith("nitter.") or ".nitter." in h


def _is_twitter_host(host: str) -> bool:
    h = host.lower().strip(".")
    return h in {"twitter.com", "www.twitter.com", "mobile.twitter.com", "m.twitter.com"}


def _normalize_social_path(path: str) -> str:
    path = path or "/"
    m = re.match(r"^/([^/]+)/status/(\d+)", path)
    if m:
        return f"/{m.group(1)}/status/{m.group(2)}"
    m = re.match(r"^/i/(?:web/)?status/(\d+)", path)
    if m:
        return f"/i/status/{m.group(1)}"
    return path


def normalize_external_link(link: str) -> str:
    """把 nitter/twitter 外链统一为 x.com；保持其他 URL 不变。"""
    candidate = _ensure_scheme(link)
    if not candidate:
        return ""
    parsed = urlparse(candidate)
    if not parsed.scheme or not parsed.netloc:
        return candidate

    host = parsed.netloc.split("@")[-1].split(":")[0].lower()
    scheme = parsed.scheme if parsed.scheme in {"http", "https"} else "https"
    path, query, fragment = parsed.path or "/", parsed.query, parsed.fragment

    if _is_nitter_host(host):
        host, path, query, fragment = "x.com", _normalize_social_path(path), "", ""
        scheme = "https"
    elif _is_twitter_host(host) or host in {"x.com", "www.x.com"}:
        host, path, fragment = "x.com", _normalize_social_path(path), ""
        scheme = "https"

    return urlunparse((scheme, host, path, "", query, fragment))


def normalize_social_links_in_text(text: str) -> str:
    if not text:
        return ""
    return _SOCIAL_URL_PATTERN.sub(lambda m: normalize_external_link(m.group(0)), text)
