"""
Stage 4 — 移动端 PDF 生成。
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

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

_SOURCE_PRIORITY: dict[str, int] = {
    "OpenAI Blog": 10,
    "Google DeepMind Blog": 10,
    "Google AI Blog": 10,
    "Microsoft AI Blog": 9,
    "NVIDIA Blog": 9,
    "AWS Machine Learning Blog": 9,
    "The Verge AI": 8,
    "TechCrunch AI": 8,
    "MIT Technology Review AI": 8,
    "VentureBeat AI": 7,
    "Wired": 6,
    "ArXiv cs.AI": 6,
    "Stanford AI Lab Blog": 6,
    "36kr": 4,
    "量子位": 4,
    "雷锋网": 4,
    "虎嗅科技": 4,
}

_LOCAL_CHINA_SOURCES = {"36kr", "量子位", "雷锋网", "虎嗅科技"}
_GLOBAL_ENTITY_HINTS = {
    "openai", "anthropic", "google", "deepmind", "microsoft", "meta",
    "amazon", "aws", "nvidia", "tesla", "xai", "apple",
}
_AI_PURITY_TERMS = (
    "ai", "artificial intelligence", "llm", "model", "models", "agent", "agents",
    "copilot", "chatgpt", "claude", "gemini", "openai", "anthropic", "deepmind",
    "multimodal", "robot", "robotics", "芯片", "模型", "多模态", "智能体", "机器人",
    "自动驾驶", "生成式", "人工智能",
)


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


def _published_ref(article: AnalyzedArticle) -> datetime:
    ref_dt = article.published_at or article.fetched_at
    if ref_dt is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if ref_dt.tzinfo is None:
        return ref_dt.replace(tzinfo=timezone.utc)
    return ref_dt


def _source_priority(article: AnalyzedArticle) -> int:
    base = _SOURCE_PRIORITY.get(article.source, 5)
    if article.source_type.value == "x_rss":
        base = max(base - 3, 1)
    return base


def _has_global_entity(article: AnalyzedArticle) -> bool:
    analysis = article.analysis
    entities = analysis.entities.get("companies", []) + analysis.entities.get("products", [])
    haystack = " ".join(entities + [article.title, article.summary]).lower()
    return any(hint in haystack for hint in _GLOBAL_ENTITY_HINTS)


def _is_ai_pure_story(article: AnalyzedArticle) -> bool:
    analysis = article.analysis
    signal_count = 0
    if analysis.ai_subfields:
        signal_count += 2
    if analysis.keywords:
        signal_count += 1
    if analysis.entities.get("products"):
        signal_count += 1
    if analysis.entities.get("companies"):
        signal_count += 1
    text = f"{article.title} {article.summary}".lower()
    if any(term in text for term in _AI_PURITY_TERMS):
        signal_count += 1
    return signal_count >= 2


def _is_china_watch_candidate(article: AnalyzedArticle) -> bool:
    return article.language == "zh" and article.source in _LOCAL_CHINA_SOURCES and not _has_global_entity(article)


def _recency_bonus(article: AnalyzedArticle) -> int:
    age_hours = max((datetime.now(timezone.utc) - _published_ref(article)).total_seconds() / 3600, 0)
    return max(0, int((168 - min(age_hours, 168)) / 7))


def _selection_score(article: AnalyzedArticle) -> int:
    return (
        article.analysis.quality_score * 10
        + _source_priority(article) * 8
        + _story_ai_signal(article) * 4
        + min(article.heat_index, 8) * 8   # 周报：热度权重提升，上限从4→8
        + _recency_bonus(article)
    )


def _is_story_eligible(article: AnalyzedArticle, cutoff: datetime) -> bool:
    if is_low_signal_title(article.title):
        return False
    if _story_ai_signal(article) < 2:
        return False
    if article.analysis.quality_score <= 55:
        return False
    if not _is_ai_pure_story(article):
        return False
    if _published_ref(article) < cutoff:
        return False
    return True


def _select_pool(
    articles: list[AnalyzedArticle],
    limit: int,
    max_per_source: int,
) -> list[AnalyzedArticle]:
    selected: list[AnalyzedArticle] = []
    source_counts: dict[str, int] = defaultdict(int)
    sorted_arts = sorted(
        articles,
        key=lambda a: (_selection_score(a), _published_ref(a)),
        reverse=True,
    )
    for art in sorted_arts:
        if source_counts[art.source] >= max_per_source:
            continue
        selected.append(art)
        source_counts[art.source] += 1
        if len(selected) >= limit:
            break
    return selected


def select_report_sections(
    articles: list[AnalyzedArticle],
    limit: int = 10,
    max_per_source: int = 2,
    max_age_days: int = 7,
    china_watch_limit: int = 3,
) -> tuple[list[AnalyzedArticle], list[AnalyzedArticle]]:
    from datetime import timedelta

    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    eligible = [art for art in articles if _is_story_eligible(art, cutoff)]

    lead_pool = [art for art in eligible if not _is_china_watch_candidate(art)]
    china_pool = [art for art in eligible if _is_china_watch_candidate(art)]

    china_cap = min(china_watch_limit, max(limit - 1, 0))
    china_watch = _select_pool(china_pool, limit=china_cap, max_per_source=1) if china_cap > 0 else []
    lead_limit = max(limit - len(china_watch), 0)
    lead_articles = _select_pool(lead_pool, limit=lead_limit, max_per_source=max_per_source)

    if not lead_articles and china_watch:
        lead_articles = china_watch[:limit]
        china_watch = china_watch[limit:]

    return lead_articles, china_watch


def select_top_stories(
    articles: list[AnalyzedArticle],
    limit: int = 10,
    max_per_source: int = 2,
    max_age_days: int = 7,
) -> list[AnalyzedArticle]:
    selected, _ = select_report_sections(
        articles,
        limit=limit,
        max_per_source=max_per_source,
        max_age_days=max_age_days,
        china_watch_limit=0,
    )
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

    # 优先 refined 三段式（含任意结构化标记即视为有效）
    if analysis.refined_summary and "【" in analysis.refined_summary:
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


def _format_pub_meta(article: AnalyzedArticle) -> str:
    ref_dt = article.published_at or article.fetched_at
    if not ref_dt:
        return "时间未知"
    if ref_dt.tzinfo is None:
        ref_dt = ref_dt.replace(tzinfo=timezone.utc)
    return ref_dt.strftime("%Y-%m-%d %H:%M %Z")


def _source_domain(article: AnalyzedArticle) -> str:
    try:
        host = urlparse(article.link).netloc.lower()
    except Exception:
        host = ""
    return host.removeprefix("www.") or article.source.lower()


# ---------------------------------------------------------------------------
# HTML 模板
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 全局导读（Executive Summary）
# ---------------------------------------------------------------------------

_INSIGHT_PROMPT = """\
你是AI科技媒体主编，只输出JSON，不要任何其他内容。

以下是本周精选 {n} 条 AI 新闻：
{news_list}

请输出一段”本周行业洞察”：
{{
  “insight”: “2-3句话，共90-140汉字。从宏观视角串联这些新闻，提炼本周AI行业主线。要求：①至少提及一个明确事件、公司或数字；②只基于已提供新闻做审慎判断，不得引入未提及事实；③避免”重塑格局、颠覆行业”等夸张表述。”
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

    lead_articles, china_watch = select_report_sections(
        analysis_data,
        limit=top_n,
        max_per_source=2,
        max_age_days=max_age_days,
        china_watch_limit=min(3, top_n),
    )
    displayed_articles = lead_articles + china_watch

    sentiment_text_map = {
        "positive": ("↑ 正向", "#10b981"),
        "neutral":  ("→ 中性", "#f59e0b"),
        "negative": ("↓ 负向", "#ef4444"),
    }

    def _article_ctx(article: AnalyzedArticle) -> dict:
        title, _ = get_display_title(article, max_length=100)
        sent_text, sent_color = sentiment_text_map.get(article.analysis.sentiment, ("→ 中性", "#f59e0b"))
        is_proxy = (
            article.source_type.value == "x_rss"
            or bool(getattr(article, "requires_proxy", False))
        )
        return {
            "title":         clean_html_tags(title),
            "link":          article.link,
            "icon":          _get_source_icon(article),
            "source":        article.source,
            "source_domain": _source_domain(article),
            "pub_str":       _format_pub_meta(article),
            "sent_text":     sent_text,
            "sent_color":    sent_color,
            "score":         article.analysis.quality_score,
            "brief_html":    _format_brief_html(build_brief(article)),
            "keywords":      article.analysis.keywords[:3],
            "requires_proxy": is_proxy,
        }

    source_stats = _build_source_stats(analysis_data, displayed_articles)
    lead_ctx = [_article_ctx(article) for article in lead_articles]
    china_ctx = [_article_ctx(article) for article in china_watch]

    templates_dir = Path(__file__).parent.parent / "templates"
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("mobile_report.html.j2")
    return template.render(
        top_n=top_n,
        display_top_n=len(displayed_articles),
        report_date=report_date,
        executive_summary=executive_summary,
        lead_articles=lead_ctx,
        china_watch=china_ctx,
        source_stats=source_stats,
    )


# ---------------------------------------------------------------------------
# PDF 导出（WeasyPrint）
# ---------------------------------------------------------------------------

def export_pdf(html_path: Path, pdf_path: Path) -> bool:
    """使用 WeasyPrint 将 HTML 转为 PDF，返回是否成功。
    依赖系统库：macOS → brew install pango；Ubuntu → apt install libpango-1.0-0
    """
    try:
        import weasyprint
    except ImportError:
        logger.warning("weasyprint 未安装，跳过 PDF 生成。可运行: pip install weasyprint")
        return False
    try:
        weasyprint.HTML(filename=str(html_path)).write_pdf(str(pdf_path))
        logger.info("PDF 导出成功: %s", pdf_path)
        return True
    except Exception as e:
        logger.error("PDF 渲染失败（系统库缺失或 weasyprint 错误）: %s", e)
        return False


async def generate_report(
    articles: list[AnalyzedArticle],
    cfg: Config,
    executive_summary: str = "",
) -> tuple[str, Path | None]:
    """生成报告 HTML 并尝试导出 PDF。

    返回 ``(html_content, pdf_path)``：
    - ``html_content``  始终为渲染好的 HTML 字符串，用于直接作为邮件正文。
    - ``pdf_path``      PDF 生成成功时为文件路径，否则为 None（不中断主流程）。
    executive_summary 由调用方传入（避免重复调用 LLM）。
    """
    report_date = format_date(datetime.now(timezone.utc).isoformat())
    html_content = generate_html(
        articles, report_date,
        top_n=cfg.top_report_limit,
        max_age_days=cfg.max_article_age_days,
        executive_summary=executive_summary,
    )

    date_str = datetime.now().strftime("%Y%m%d")
    pdf_path = cfg.reports_dir / f"AI新闻周报_TOP{cfg.top_report_limit}移动版_{date_str}.pdf"
    tmp_html = cfg.reports_dir / "_tmp_mobile_report.html"

    pdf_ok = False
    try:
        tmp_html.write_text(html_content, encoding="utf-8")
        logger.info("正在渲染 PDF，请稍候...")
        pdf_ok = export_pdf(tmp_html, pdf_path)
    finally:
        if tmp_html.exists():
            tmp_html.unlink()

    if pdf_ok and pdf_path.exists():
        logger.info("PDF 生成成功: %s (%.1f KB)", pdf_path, pdf_path.stat().st_size / 1024)
        return html_content, pdf_path

    logger.warning("PDF 生成跳过或失败，邮件将不含 PDF 附件")
    return html_content, None
