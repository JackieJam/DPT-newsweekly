"""
Stage 4 — 移动端 PDF 生成。
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from src.llm.ollama_client import chat_json
from src.models import AnalyzedArticle, Config
from src.utils.date import format_date
from src.utils.logging import get_logger
from src.utils.text import (
    clean_html_tags,
    has_chinese,
    is_low_signal_title,
    is_mostly_english,
    strip_social_prefix,
)

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 文章选取
# ---------------------------------------------------------------------------

def _story_ai_signal(article: AnalyzedArticle) -> int:
    analysis = article.analysis
    signal = len(analysis.ai_subfields[:2]) * 3
    companies = analysis.entities.get("companies", [])
    products = analysis.entities.get("products", [])
    signal += len((companies + products)[:2]) * 2
    signal += sum(1 for cat in article.categories if cat not in {"general", "industry"}) * 2
    signal += 1 if article.source_type.value == "x_rss" else 0
    return signal


def select_top_stories(
    articles: list[AnalyzedArticle],
    limit: int = 10,
    max_per_source: int = 2,
    max_age_days: int = 7,
) -> list[AnalyzedArticle]:
    from datetime import timedelta
    from src.utils.date import parse_datetime

    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

    sorted_arts = sorted(
        articles,
        key=lambda a: (
            a.analysis.quality_score,
            _story_ai_signal(a),
            parse_datetime(str(a.published_at) if a.published_at else None) or datetime.min.replace(tzinfo=timezone.utc),
        ),
        reverse=True,
    )

    selected: list[AnalyzedArticle] = []
    source_counts: dict[str, int] = defaultdict(int)

    for art in sorted_arts:
        if is_low_signal_title(art.title):
            continue
        if _story_ai_signal(art) < 2:
            continue
        # 只选 LLM 分析过的文章（score > 55），启发式层文章缺中文标题和摘要质量不足
        if art.analysis.quality_score <= 55:
            continue
        # 按 published_at 过滤旧文（回退到 fetched_at）
        ref_dt = art.published_at or art.fetched_at
        if ref_dt:
            if ref_dt.tzinfo is None:
                ref_dt = ref_dt.replace(tzinfo=timezone.utc)
            if ref_dt < cutoff:
                continue
        if source_counts[art.source] >= max_per_source:
            continue
        selected.append(art)
        source_counts[art.source] += 1
        if len(selected) >= limit:
            break

    return selected


# ---------------------------------------------------------------------------
# 标题与摘要构建
# ---------------------------------------------------------------------------

_CATEGORY_MAP = {
    "llm": "大语言模型", "computer_vision": "计算机视觉", "nlp": "自然语言处理",
    "robotics": "机器人/自动驾驶", "reinforcement_learning": "强化学习",
    "generative_ai": "生成式AI", "multimodal": "多模态模型", "agents": "AI智能体",
    "reasoning": "推理能力", "alignment": "对齐与安全", "efficiency": "效率优化",
    "research": "学术研究", "industry": "行业动态", "product": "产品发布",
    "technical": "技术进展", "policy": "政策监管", "ethics": "伦理安全",
    "applications": "应用案例", "insights": "观点见解", "general": "综合新闻",
}

_ACTION_PATTERNS = [
    (r"\b(open[\s-]?source|open[\s-]?sourced?)\b|开源", "开源"),
    (r"\b(launch(?:es|ed)?|release(?:s|d)?|unveil(?:s|ed)?|introduce(?:s|d)?|debut(?:s|ed)?)\b|发布", "发布"),
    (r"\b(raise(?:s|d)?|funding|funded|investment)\b|融资", "融资"),
    (r"\b(acquire(?:s|d)?|acquisition)\b|收购", "收购"),
    (r"\b(partner(?:s|ed)?|collaborat(?:e|es|ed))\b|合作", "合作"),
    (r"\b(outperform(?:s|ed)?|beat(?:s|ing|en)?)\b|超越", "超越"),
    (r"\b(improv(?:e|es|ed)|boost(?:s|ed)?)\b|提升", "提升"),
    (r"\b(regulat(?:e|es|ed)|investigat(?:e|es|ed)|policy|government)\b|监管|政策", "监管"),
    (r"\b(research|paper|study|benchmark)\b|研究|论文", "研究"),
]


def _infer_action(title: str) -> str:
    t = strip_social_prefix(title or "")
    for pattern, action in _ACTION_PATTERNS:
        if re.search(pattern, t, re.IGNORECASE):
            return action
    return "动态更新"


def _topic_labels(article: AnalyzedArticle, limit: int = 2) -> list[str]:
    labels = []
    for sf in article.analysis.ai_subfields[:limit]:
        labels.append(_CATEGORY_MAP.get(sf, sf))
    if not labels:
        for cat in article.categories[:limit]:
            labels.append(_CATEGORY_MAP.get(cat, cat))
    return labels


def _overlaps_with_title(text: str, title: str, threshold: float = 0.75) -> bool:
    if not title or not text:
        return False
    ref = re.sub(r"\s+", "", title[:30])
    chk = re.sub(r"\s+", "", text[:30])
    if not ref:
        return False
    common = sum(1 for c in chk if c in ref)
    return (common / len(ref)) > threshold


def build_brief(article: AnalyzedArticle) -> str:
    """构建卡片摘要（完整显示）。优先 refined_summary 三段式，次选 improved_summary（上限250字）。"""
    analysis = article.analysis

    # 优先 refined 三段式（完整）
    if analysis.refined_summary and "【核心突破】" in analysis.refined_summary:
        return analysis.refined_summary.strip()

    # 次选 improved_summary（LLM生成的中文摘要，上限250字避免原始长文混入）
    if analysis.improved_summary:
        text = analysis.improved_summary.strip()
        return text[:250] + ("…" if len(text) > 250 else "")

    # 兜底：从实体和类别构造简短说明
    entities = analysis.entities.get("companies", []) + analysis.entities.get("products", [])
    entities = list(dict.fromkeys(entities))[:2]
    topics = "、".join(_topic_labels(article))
    action = _infer_action(article.title)
    subject = "、".join(entities) if entities else article.source
    return f"{subject}{action}{'，重点涉及' + topics if topics else ''}。"


def get_display_title(article: AnalyzedArticle, max_length: int = 100) -> tuple[str, Optional[str]]:
    # 优先 refined_title（润色阶段生成）
    if article.analysis.refined_title:
        return article.analysis.refined_title, None
    # 次选 zh_title（分析阶段翻译）
    if article.analysis.zh_title:
        return article.analysis.zh_title, None
    # 兜底：原标题
    return clean_html_tags(article.title)[:max_length], None


def _get_source_icon(article: AnalyzedArticle) -> str:
    url = article.link.lower()
    if article.source_type.value == "x_rss" or "x.com" in url:
        return " 🐦"
    if "youtube.com" in url or "youtu.be" in url:
        return " 🎥"
    if "reddit.com" in url:
        return " 👽"
    return ""


# ---------------------------------------------------------------------------
# HTML 模板
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 全局导读（Executive Summary）
# ---------------------------------------------------------------------------

_INSIGHT_PROMPT = """\
你是AI科技媒体主编，只输出JSON，不要任何其他内容。

以下是今日精选 {n} 条 AI 新闻：
{news_list}

请输出一段"今日行业洞察"：
{{
  "insight": "2-3句话，共100-150汉字。从宏观叙事视角将上述新闻串联，提炼今日AI行业的核心叙事主线。要求：①具体提及至少一个代表性事件、公司或数字；②做出有判断力的论断，说明这些动态对行业格局的影响；③语言凝练有力，避免空洞套话。"
}}"""


async def generate_executive_summary(articles: list[AnalyzedArticle], cfg: Config) -> str:
    """对 TOP N 文章调用 LLM，生成一段宏观行业洞察（100-150 字）。"""
    if not articles:
        return ""
    news_list = "\n".join(
        "{i}. {title}  {summary}".format(
            i=i,
            title=(a.analysis.refined_title or a.analysis.zh_title or a.title)[:40],
            summary=(a.analysis.improved_summary or "")[:80],
        )
        for i, a in enumerate(articles, 1)
    )
    prompt = _INSIGHT_PROMPT.format(n=len(articles), news_list=news_list)
    try:
        data = await chat_json(prompt, cfg, temperature=0.5, timeout=90)
        insight = (data.get("insight") or "").strip()
        if len(insight) >= 30:
            return insight
    except Exception as e:
        logger.warning("导读生成失败: %s", e)
    return ""


def _format_brief_html(brief: str) -> str:
    """将摘要转为 HTML：三段式【】标记变加粗段落，普通文本保留换行。"""
    brief = clean_html_tags(brief)
    if "【" not in brief:
        return brief.replace("\n", "<br>")
    # 将 【核心突破】xxx\n 格式的三段式转为 <p> 段落，标题加粗
    result = re.sub(
        r"【([^】]+)】([^【]*)",
        lambda m: f"<p><strong>【{m.group(1)}】</strong>{m.group(2).strip()}</p>",
        brief,
    )
    return result or f"<p>{brief}</p>"


def _build_source_stats(
    analysis_data: list[AnalyzedArticle],
    top_articles: list[AnalyzedArticle],
) -> dict:
    """统计分析池中的来源分布，标记哪些来源进入了 TOP 报告。"""
    from collections import Counter
    source_type_map = {a.source: a.source_type.value for a in analysis_data}
    source_counts = Counter(a.source for a in analysis_data)
    top_sources = {a.source for a in top_articles}

    rss_sources = sorted(
        [{"name": s, "count": c, "in_top": s in top_sources}
         for s, c in source_counts.items() if source_type_map.get(s) != "x_rss"],
        key=lambda x: (-x["in_top"], -x["count"]),
    )
    x_sources = sorted(
        [{"name": s, "count": c, "in_top": s in top_sources}
         for s, c in source_counts.items() if source_type_map.get(s) == "x_rss"],
        key=lambda x: (-x["in_top"], -x["count"]),
    )
    return {
        "rss": rss_sources,
        "x": x_sources,
        "total_articles": len(analysis_data),
        "total_sources": len(source_counts),
        "top_source_count": len(top_sources),
    }


def generate_html(
    analysis_data: list[AnalyzedArticle],
    report_date: str,
    top_n: int = 10,
    max_age_days: int = 7,
    executive_summary: str = "",
) -> str:
    """用 Jinja2 渲染 HTML 报告。"""
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    top_articles = select_top_stories(analysis_data, limit=top_n, max_per_source=2, max_age_days=max_age_days)

    sentiment_text_map = {
        "positive": ("↑ 正向", "#10b981"),
        "neutral":  ("→ 中性", "#f59e0b"),
        "negative": ("↓ 负向", "#ef4444"),
    }

    articles_ctx = []
    for article in top_articles:
        title, _ = get_display_title(article, max_length=100)
        sent_text, sent_color = sentiment_text_map.get(article.analysis.sentiment, ("→ 中性", "#f59e0b"))
        pub_dt = article.published_at or article.fetched_at
        articles_ctx.append({
            "title":      clean_html_tags(title),
            "link":       article.link,
            "icon":       _get_source_icon(article),
            "source":     article.source,
            "pub_str":    pub_dt.strftime("%Y-%m-%d") if pub_dt else "日期未知",
            "sent_text":  sent_text,
            "sent_color": sent_color,
            "score":      article.analysis.quality_score,
            "brief_html": _format_brief_html(build_brief(article)),
            "keywords":   article.analysis.keywords[:3],
        })

    source_stats = _build_source_stats(analysis_data, top_articles)

    templates_dir = Path(__file__).parent.parent / "templates"
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("mobile_report.html.j2")
    return template.render(
        top_n=top_n,
        report_date=report_date,
        executive_summary=executive_summary,
        articles=articles_ctx,
        source_stats=source_stats,
    )


# ---------------------------------------------------------------------------
# PDF 导出（WeasyPrint）
# ---------------------------------------------------------------------------

def export_pdf(html_path: Path, pdf_path: Path) -> None:
    """使用 WeasyPrint 将 HTML 转为 PDF。
    依赖系统库：macOS → brew install pango；Ubuntu → apt install libpango-1.0-0
    """
    import weasyprint
    weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))
    logger.info("PDF 导出成功: %s", pdf_path)


async def generate_report(
    articles: list[AnalyzedArticle],
    cfg: Config,
    executive_summary: str = "",
) -> Path:
    """生成移动端 PDF，返回 PDF 路径。executive_summary 由调用方传入（避免重复调用 LLM）。"""
    report_date = format_date(datetime.now(timezone.utc).isoformat())
    html_content = generate_html(
        articles, report_date,
        top_n=cfg.top_report_limit,
        max_age_days=cfg.max_article_age_days,
        executive_summary=executive_summary,
    )

    date_str = datetime.now().strftime("%Y%m%d")
    pdf_path = cfg.reports_dir / f"AI新闻日报_TOP{cfg.top_report_limit}移动版_{date_str}.pdf"
    tmp_html = cfg.reports_dir / "_tmp_mobile_report.html"

    try:
        tmp_html.write_text(html_content, encoding="utf-8")
        logger.info("正在渲染 PDF，请稍候...")
        export_pdf(tmp_html, pdf_path)
    finally:
        if tmp_html.exists():
            tmp_html.unlink()

    if pdf_path.exists():
        logger.info("PDF 生成成功: %s (%.1f KB)", pdf_path, pdf_path.stat().st_size / 1024)
    return pdf_path
