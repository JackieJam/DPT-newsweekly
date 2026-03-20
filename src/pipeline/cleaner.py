"""
Stage 2 — 清洗与去重。
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import aiohttp

from src.models import AnalyzedArticle, Article, Config, SourceType
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags, is_low_signal_title

logger = get_logger(__name__)

# AI 关键词（用于全站 feed 过滤）
_AI_KEYWORDS = [
    "AI", "artificial intelligence", "machine learning", "ML", "deep learning",
    "neural network", "transformer", "LLM", "large language model", "GPT", "ChatGPT",
    "Claude", "Gemini", "Copilot", "computer vision", "NLP", "natural language processing",
    "reinforcement learning", "generative AI", "GenAI", "人工智能", "机器学习", "深度学习",
    "神经网络", "大语言模型", "生成式AI", "计算机视觉", "自然语言处理", "强化学习",
    "diffusion", "stable diffusion", "midjourney", "dall-e", "whisper", "bert",
    "pytorch", "tensorflow", "huggingface", "OpenAI", "Anthropic", "DeepMind",
    "Meta AI", "Microsoft AI", "NVIDIA", "Hugging Face", "autonomous", "robot",
    "robotics", "自动驾驶", "语音识别", "AI agent", "agent", "autonomous agent",
]

_FULL_SITE_SOURCES = {"36kr", "wired", "techcrunch"}

_CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "research": ["paper", "research", "arxiv", "论文", "study", "experiment"],
    "industry": ["company", "startup", "融资", "funding", "venture", "投资", "ipo", "收购"],
    "product": ["launch", "release", "产品", "发布", "feature", "update", "version"],
    "technical": ["code", "github", "library", "框架", "algorithm", "模型", "开源"],
    "policy": ["regulation", "政策", "法律", "监管", "government", "compliance"],
    "ethics": ["ethics", "安全", "safety", "alignment", "bias", "公平"],
    "applications": ["application", "用例", "use case", "implementation", "部署"],
}


# ---------------------------------------------------------------------------
# 过滤
# ---------------------------------------------------------------------------

def _is_ai_related(article: Article) -> bool:
    if article.source_type == SourceType.x_rss:
        return True

    title = clean_html_tags(article.title).lower()
    summary = clean_html_tags(article.summary).lower()
    source_lower = article.source.lower()

    if any(s in source_lower for s in _FULL_SITE_SOURCES):
        if is_low_signal_title(article.title):
            return False
        text = f"{title} {summary}"
        title_hits = sum(1 for kw in _AI_KEYWORDS if kw.lower() in title)
        text_hits = sum(1 for kw in _AI_KEYWORDS if kw.lower() in text)
        return title_hits >= 1 or text_hits >= 2

    return True


def _categorize(article: Article) -> list[str]:
    text = f"{article.title} {article.summary}".lower()
    cats = [cat for cat, kws in _CATEGORY_KEYWORDS.items() if any(kw in text for kw in kws)]
    if not cats:
        src = article.source.lower()
        if any(x in src for x in ["arxiv", "stanford", "berkeley", "mit"]):
            cats = ["research"]
        elif any(x in src for x in ["techcrunch", "venturebeat", "36kr"]):
            cats = ["industry"]
        elif article.source_type == SourceType.x_rss:
            cats = ["insights"]
    return cats or ["general"]


# ---------------------------------------------------------------------------
# 去重
# ---------------------------------------------------------------------------

def _jaccard(s1: str, s2: str) -> float:
    t1 = set(re.findall(r"\w+", s1.lower()))
    t2 = set(re.findall(r"\w+", s2.lower()))
    if not t1 or not t2:
        return 0.0
    return len(t1 & t2) / len(t1 | t2)


async def _llm_is_duplicate(title1: str, title2: str, cfg: Config) -> bool:
    prompt = (
        "You are a smart news aggregator. Determine if two headlines describe the EXACT SAME core event.\n"
        "Reply strictly with 'YES' or 'NO'.\n\n"
        f"Headline 1: {title1}\nHeadline 2: {title2}\n\nSame event?"
    )
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                cfg.ollama_api_url,
                json={
                    "model": cfg.ollama_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    "options": {"temperature": 0.1},
                },
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                resp.raise_for_status()
                data = await resp.json()
        result = data.get("message", {}).get("content", "").strip().upper()
        return "YES" in result
    except Exception as e:
        logger.warning("LLM 去重调用失败: %s", e)
        return False


async def _remove_duplicates(articles: list[Article], cfg: Config) -> list[Article]:
    unique: list[Article] = []
    seen: dict[str, Article] = {}  # title → article
    llm_calls = 0

    for article in articles:
        title = article.title.strip()
        if not title:
            continue
        title_lower = title.lower()
        is_dup = False
        dup_of: Optional[Article] = None

        for seen_title, seen_art in seen.items():
            seen_lower = seen_title.lower()

            # 绝对包含（快速通道）
            if len(title_lower) > 20 and len(seen_lower) > 20:
                if title_lower in seen_lower or seen_lower in title_lower:
                    is_dup, dup_of = True, seen_art
                    break

            sim = _jaccard(title_lower, seen_lower)
            if sim >= cfg.jaccard_dedup_threshold:
                is_dup, dup_of = True, seen_art
                break
            if cfg.jaccard_llm_threshold_low <= sim < cfg.jaccard_dedup_threshold:
                llm_calls += 1
                if await _llm_is_duplicate(title, seen_title, cfg):
                    is_dup, dup_of = True, seen_art
                    break

        if is_dup and dup_of:
            dup_of.heat_index += 1
        else:
            seen[title] = article
            unique.append(article)

    logger.info(
        "去重完成: %d → %d 篇（去除 %d 篇，LLM 调用 %d 次）",
        len(articles), len(unique), len(articles) - len(unique), llm_calls,
    )
    return unique


# ---------------------------------------------------------------------------
# 公共入口
# ---------------------------------------------------------------------------

def _is_recent(article: Article, max_age_days: int) -> bool:
    """以 published_at 为准判断文章是否在有效时间窗口内，无 published_at 时回退到 fetched_at。"""
    ref = article.published_at or article.fetched_at
    if ref is None:
        return True
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    return ref >= cutoff


async def clean(articles: list[Article], cfg: Config) -> list[AnalyzedArticle]:
    """过滤 → 去重 → 增强，返回 AnalyzedArticle 列表（analysis 为空壳，待 analyzer 填充）。"""
    # 1. 过滤非 AI 内容
    ai_articles = [a for a in articles if _is_ai_related(a)]
    logger.info("AI 相关文章: %d/%d", len(ai_articles), len(articles))

    # 2. 时效过滤（按 published_at，回退到 fetched_at）
    recent = [a for a in ai_articles if _is_recent(a, cfg.max_article_age_days)]
    stale = len(ai_articles) - len(recent)
    logger.info("时效过滤（最近 %d 天）: %d → %d 篇（过滤 %d 篇旧文）",
                cfg.max_article_age_days, len(ai_articles), len(recent), stale)
    ai_articles = recent

    # 2. 去重
    unique = await _remove_duplicates(ai_articles, cfg)

    # 3. 转换为 AnalyzedArticle（附加分类信息）
    result: list[AnalyzedArticle] = []
    for art in unique:
        cats = _categorize(art)
        is_rt = art.title.startswith("RT by @") or art.title.startswith("R to @")
        is_rep = art.title.startswith("R to @")
        aa = AnalyzedArticle(
            **art.model_dump(),
            categories=cats,
            is_retweet=is_rt,
            is_reply=is_rep,
        )
        result.append(aa)

    # 按发布时间排序
    result.sort(key=lambda a: a.published_at or a.fetched_at, reverse=True)
    return result


def save_cleaned(articles: list[AnalyzedArticle], cfg: Config) -> Path:
    date_str = datetime.now().strftime("%Y%m%d")
    out_file = cfg.data_dir / f"cleaned_{date_str}.json"
    payload = {
        "cleaned_at": datetime.now(timezone.utc).isoformat(),
        "total": len(articles),
        "articles": [a.model_dump(mode="json") for a in articles],
    }
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("清洗结果已保存: %s", out_file)
    return out_file


def load_cleaned(cfg: Config) -> list[AnalyzedArticle]:
    candidates = sorted(cfg.data_dir.glob("cleaned_????????.json"), reverse=True)
    if not candidates:
        raise FileNotFoundError("未找到 cleaned_YYYYMMDD.json，请先运行 clean 阶段")
    data = json.loads(candidates[0].read_text(encoding="utf-8"))
    articles = [AnalyzedArticle(**a) for a in data["articles"]]
    logger.info("从 %s 加载了 %d 篇清洗文章", candidates[0].name, len(articles))
    return articles
