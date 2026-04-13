"""
Stage 3.5 — TOP15 精华润色。

需代理源（requires_proxy=True 或 x_rss 类型）使用 _REFINE_PROMPT_PROXY：
  5 段结构，250-400 字，目标是让读者无需访问原文即可获得完整信息。

不需代理源使用 _REFINE_PROMPT_STANDARD：
  3 段结构，120-210 字，引导读者自行点击阅读原文。
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from src.llm.ollama_client import chat_json
from src.models import AnalyzedArticle, Config
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags, is_low_signal_title

logger = get_logger(__name__)

_STRUCTURED_LABELS = (
    "【事件摘要】", "【关键信息】", "【影响点评】",
    "【核心突破】", "【关键细节】", "【深远影响】",
    "【核心数据】", "【背景补充】",
)

# ── 标准版（不需代理，读者可直接访问原文）────────────────────────────────
_REFINE_PROMPT_STANDARD = """你是谨慎的 AI 科技媒体编辑，请将以下新闻改写为结构化报道。

文章标题：{title}
文章内容：{summary}

严格按以下格式输出JSON，只有两个key，"refined_summary"的值必须是纯字符串而非嵌套对象：
{{
  "refined_title": "不超过25字的中文标题，专业财经/科技媒体风格",
  "refined_summary": "【事件摘要】...（40-70字）\\n【关键信息】...（40-70字）\\n【影响点评】...（25-45字）"
}}

各段要求：
- 只能使用标题和内容中明确给出的事实，禁止补充未披露的数字、参数、客户、竞品对比、市场份额或监管后果
- 【事件摘要】只写发生了什么，必须点出主体/产品/事件
- 【关键信息】只写已披露的细节；如果原文缺细节，可明确写"原文未披露具体细节"
- 【影响点评】只允许 1 句审慎判断，可写"这反映出…""值得关注的是…"，禁止"颠覆、改写格局、直接挑战"等夸张表达
- 禁止重复标题内容，不得输出空洞套话
- refined_summary整体为纯字符串，三段用换行符\\n分隔，不得输出嵌套JSON

只输出JSON，不要任何其他内容。"""

# ── 代理版（需代理，读者可能无法访问原文，摘要须自给自足）──────────────
_REFINE_PROMPT_PROXY = """你是谨慎的 AI 科技媒体编辑。以下新闻来自国内需科学上网才能访问的网站，读者很可能无法查看原文，因此你的改写必须让读者仅凭摘要就能充分理解事件全貌。

文章标题：{title}
文章内容：{summary}

严格按以下格式输出JSON，只有两个key，"refined_summary"的值必须是纯字符串而非嵌套对象：
{{
  "refined_title": "不超过25字的中文标题，专业财经/科技媒体风格",
  "refined_summary": "【事件摘要】...（50-80字）\\n【核心数据】...（50-80字）\\n【背景补充】...（40-60字）\\n【关键细节】...（40-60字）\\n【影响点评】...（30-50字）"
}}

各段要求：
- 只能使用标题和内容中明确给出的事实，禁止补充原文未出现的数字、参数、合作方、竞品结论
- 【事件摘要】交代"谁做了什么"，必须点出主体/产品/事件名称
- 【核心数据】列出原文披露的具体数字、参数、规格、定价等；若原文未提供任何数据，写"原文未披露具体数据"
- 【背景补充】说明该公司/产品的背景，或事件发生的行业背景（让没有背景知识的读者也能理解）
- 【关键细节】补充原文给出的其他重要技术/商业细节；如原文细节不足，写"原文未披露更多细节"
- 【影响点评】只允许 1 句审慎判断，禁止"颠覆、改写格局、直接挑战"等夸张表达
- 禁止重复标题内容，不得输出空洞套话
- refined_summary整体为纯字符串，五段用换行符\\n分隔，不得输出嵌套JSON

只输出JSON，不要任何其他内容。"""


def _is_proxy_source(art: AnalyzedArticle) -> bool:
    """判断文章是否来自需代理的信源。"""
    source_type_val = getattr(art.source_type, "value", "")
    if source_type_val == "x_rss":
        return True
    return bool(getattr(art, "requires_proxy", False))


def _has_structured_summary(text: str) -> bool:
    return any(label in text for label in _STRUCTURED_LABELS)


def _select_top(articles: list[AnalyzedArticle], limit: int, max_per_source: int) -> list[AnalyzedArticle]:
    from collections import defaultdict

    sorted_arts = sorted(articles, key=lambda a: a.analysis.quality_score, reverse=True)
    selected: list[AnalyzedArticle] = []
    source_counts: dict[str, int] = defaultdict(int)

    for art in sorted_arts:
        if is_low_signal_title(art.title):
            continue
        if source_counts[art.source] >= max_per_source:
            continue
        selected.append(art)
        source_counts[art.source] += 1
        if len(selected) >= limit:
            break

    return selected


async def _refine_one(art: AnalyzedArticle, cfg: Config) -> None:
    if art.analysis.refined_summary:
        return

    title = art.title[:200]
    proxy = _is_proxy_source(art)

    if proxy:
        # 需代理：喂给 LLM 更多原文（800字），用长摘要 prompt
        summary = clean_html_tags(art.summary)[:800]
        prompt = _REFINE_PROMPT_PROXY.format(title=title, summary=summary)
    else:
        summary = clean_html_tags(art.summary)[:400]
        prompt = _REFINE_PROMPT_STANDARD.format(title=title, summary=summary)

    try:
        data = await chat_json(prompt, cfg, temperature=0.3, timeout=300)
        rt = data.get("refined_title", "")
        rs = data.get("refined_summary", "")
        # 防御：模型有时把 refined_summary 输出为嵌套 dict，自动拼接回字符串
        if isinstance(rs, dict):
            label_keys = [
                ("【事件摘要】", "事件摘要"),
                ("【核心数据】", "核心数据"),
                ("【背景补充】", "背景补充"),
                ("【关键信息】", "关键信息"),
                ("【关键细节】", "关键细节"),
                ("【影响点评】", "影响点评"),
                ("【核心突破】", "核心突破"),
                ("【深远影响】", "深远影响"),
            ]
            parts = []
            for label, key in label_keys:
                val = rs.get(key, rs.get(label, ""))
                if val:
                    parts.append(f"{label}{val}")
            rs = "\n".join(parts)

        if rs and _has_structured_summary(rs):
            art.analysis.refined_title = rt
            art.analysis.refined_summary = rs
            mode = "代理版(5段)" if proxy else "标准版(3段)"
            logger.info("润色成功[%s]: %s", mode, art.title[:40])
        else:
            logger.warning("润色结果格式不符: %s", art.title[:40])
    except Exception as e:
        logger.error("润色失败 [%s]: %s", art.title[:40], e)


async def refine(articles: list[AnalyzedArticle], cfg: Config) -> list[AnalyzedArticle]:
    """对 Top 15 文章进行主编级润色。"""
    top = _select_top(articles, limit=cfg.top_refine_limit, max_per_source=2)
    proxy_count = sum(1 for a in top if _is_proxy_source(a))
    logger.info(
        "开始润色 Top %d 篇（其中需代理 %d 篇用长摘要，其余 %d 篇用标准摘要）...",
        len(top), proxy_count, len(top) - proxy_count,
    )

    for i, art in enumerate(top, 1):
        logger.info("润色 %d/%d: %s", i, len(top), art.title[:50])
        await _refine_one(art, cfg)

    refined = sum(1 for a in top if a.analysis.refined_summary)
    logger.info("润色完成，成功 %d/%d 篇", refined, len(top))
    return articles


def save_refined(articles: list[AnalyzedArticle], cfg: Config) -> Path:
    """将润色结果回写到 analyzed_*.json（原地更新）。"""
    candidates = sorted(cfg.data_dir.glob("analyzed_????????.json"), reverse=True)
    if not candidates:
        logger.warning("未找到 analyzed_*.json，跳过保存")
        return cfg.data_dir
    out_file = candidates[0]
    payload = {
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "total": len(articles),
        "articles": [a.model_dump(mode="json") for a in articles],
    }
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("润色结果已回写: %s", out_file)
    return out_file
