"""
Stage 3.5 — TOP15 精华润色。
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

_REFINE_PROMPT = """你是顶级AI媒体的资深技术新闻编辑。请将以下新闻改写为结构化报道。

文章标题：{title}
文章内容：{summary}

严格按以下格式输出JSON，只有两个key，"refined_summary"的值必须是纯字符串而非嵌套对象：
{{
  "refined_title": "不超过25字的中文标题，专业财经/科技媒体风格",
  "refined_summary": "【核心突破】...（50-80字）\n【关键细节】...（50-80字）\n【深远影响】...（50-80字）"
}}

各段要求：
- 【核心突破】精确说明发生了什么：产品/模型名称、发布方、具体数字或能力，至少含一个数据/专有名词
- 【关键细节】实质性技术或商业细节：架构/参数/价格/合作方/竞品对比，禁止泛泛而谈
- 【深远影响】具体连锁影响：竞争格局/产业链/用户/监管，禁止使用"意义深远""推动发展"等空话
- 禁止重复标题内容，每段必须达到50字下限
- refined_summary整体为纯字符串，三段用换行符\\n分隔，不得输出嵌套JSON

只输出JSON，不要任何其他内容。"""


def _select_top(articles: list[AnalyzedArticle], limit: int, max_per_source: int) -> list[AnalyzedArticle]:
    from collections import defaultdict
    from src.utils.text import is_low_signal_title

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
    summary = clean_html_tags(art.summary)[:400]
    prompt = _REFINE_PROMPT.format(title=title, summary=summary)
    try:
        data = await chat_json(prompt, cfg, temperature=0.3, timeout=300)
        rt = data.get("refined_title", "")
        rs = data.get("refined_summary", "")
        # 防御：模型有时把 refined_summary 输出为嵌套 dict，自动拼接回字符串
        if isinstance(rs, dict):
            parts = []
            for label, key in [("【核心突破】", "核心突破"), ("【关键细节】", "关键细节"), ("【深远影响】", "深远影响")]:
                val = rs.get(key, rs.get(label, ""))
                if val:
                    parts.append(f"{label}{val}")
            rs = "\n".join(parts)
        if rs and "【核心突破】" in rs:
            art.analysis.refined_title = rt
            art.analysis.refined_summary = rs
            logger.info("润色成功: %s", art.title[:40])
        else:
            logger.warning("润色结果格式不符: %s", art.title[:40])
    except Exception as e:
        logger.error("润色失败 [%s]: %s", art.title[:40], e)


async def refine(articles: list[AnalyzedArticle], cfg: Config) -> list[AnalyzedArticle]:
    """对 Top 15 文章进行主编级润色。"""
    top = _select_top(articles, limit=cfg.top_refine_limit, max_per_source=2)
    logger.info("开始润色 Top %d 篇...", len(top))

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
