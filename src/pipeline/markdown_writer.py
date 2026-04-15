"""
Stage 4b — Obsidian Markdown 输出。

生成含 YAML Frontmatter 的 Markdown 文件，兼容 Dataview 插件。
每篇文章使用 Dataview 内联字段（source::、score:: 等），
可在 Obsidian 中通过 TABLE 查询跨日检索。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from src.models import AnalyzedArticle, Config
from src.pipeline.reporter import build_brief, get_display_title, select_report_sections
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags

logger = get_logger(__name__)


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").strip()


def _yaml_str(text: str) -> str:
    """转义用于 YAML 字符串值的文本（加双引号包裹）。"""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").strip() + '"'


def _format_pub_meta(article: AnalyzedArticle) -> str:
    ref_dt = article.published_at or article.fetched_at
    if not ref_dt:
        return ""
    if ref_dt.tzinfo is None:
        ref_dt = ref_dt.replace(tzinfo=timezone.utc)
    return ref_dt.strftime("%Y-%m-%d %H:%M %Z")


def _source_domain(article: AnalyzedArticle) -> str:
    try:
        host = urlparse(article.link).netloc.lower()
    except Exception:
        host = ""
    return host.removeprefix("www.") or article.source.lower()


def write_obsidian_md(
    articles: list[AnalyzedArticle],
    cfg: Config,
    executive_summary: str = "",
    date_str: str | None = None,
) -> Path:
    """生成 Obsidian Markdown 文件，返回文件路径。"""
    if date_str is None:
        date_str = datetime.now().strftime("%Y%m%d")

    lead_articles, china_watch = select_report_sections(
        articles,
        limit=cfg.top_report_limit,
        max_per_source=2,
        max_age_days=cfg.max_article_age_days,
    )
    top_articles = lead_articles + china_watch

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sources = list(dict.fromkeys(a.source for a in top_articles))

    # 聚合标签（各文章 keywords 合并去重，最多 8 个）
    all_kws: list[str] = list(dict.fromkeys(
        kw for a in top_articles for kw in a.analysis.keywords[:2]
    ))[:8]

    lines: list[str] = []

    # ── YAML Frontmatter ──────────────────────────────────────────────────
    lines.append("---")
    lines.append(f"date: {today}")
    lines.append(f"title: {_yaml_str(f'AI新闻周报 {today}')}")
    lines.append(f"total: {len(top_articles)}")
    lines.append("tags:")
    lines.append("  - ai-weekly")
    for kw in all_kws:
        # 过滤含 YAML 特殊字符的关键词，防止 frontmatter 解析异常
        safe_kw = re.sub(r'[:{}\[\]#&*!|>\'"%@`,]', "", kw).strip()
        if safe_kw:
            lines.append(f"  - {safe_kw}")
    lines.append(f"sources: [{', '.join(_yaml_str(s) for s in sources[:5])}]")
    lines.append("---")
    lines.append("")

    # ── 标题 ──────────────────────────────────────────────────────────────
    lines.append(f"# 🔥 AI 新闻周报 · {today}")
    lines.append("")
    lines.append(f"> 本期实际入选 {len(top_articles)} 条；全球主榜 {len(lead_articles)} 条，中国观察 {len(china_watch)} 条。")
    lines.append("")

    # ── 行业洞察（Obsidian callout 格式）────────────────────────────────
    if executive_summary:
        lines.append("> [!abstract]+ 本周行业洞察")
        # 按句号分行，提升可读性
        for sentence in re.split(r"(?<=。)", executive_summary):
            sentence = sentence.strip()
            if sentence:
                lines.append(f"> {sentence}")
        lines.append("")

    def _write_article_block(article: AnalyzedArticle, index_label: str) -> None:
        title, _ = get_display_title(article)
        title_plain = clean_html_tags(title)

        # 纯文本摘要（去除 HTML 标签）
        brief_plain = _strip_html(build_brief(article))

        pub_str = _format_pub_meta(article)

        kws = article.analysis.keywords[:3]
        score = article.analysis.quality_score
        sentiment = article.analysis.sentiment
        source = article.source
        source_domain = _source_domain(article)

        # 章节标题带链接
        if article.link:
            lines.append(f"## {index_label}. [{title_plain}]({article.link})")
        else:
            lines.append(f"## {index_label}. {title_plain}")
        lines.append("")

        # Dataview 内联字段（每字段独占一行，方便 Dataview TABLE 查询）
        lines.append(f"source:: {source}")
        lines.append(f"domain:: {source_domain}")
        lines.append(f"date:: {pub_str}")
        lines.append(f"score:: {score}")
        lines.append(f"sentiment:: {sentiment}")
        if kws:
            lines.append(f"keywords:: {', '.join(kws)}")
        lines.append("")

        # 正文摘要
        lines.append(brief_plain)
        lines.append("")
        lines.append("---")
        lines.append("")

    # ── 文章列表 ──────────────────────────────────────────────────────────
    if lead_articles:
        lines.append("## 全球主榜")
        lines.append("")
        for i, article in enumerate(lead_articles, 1):
            _write_article_block(article, str(i))

    if china_watch:
        lines.append("## 中国AI观察")
        lines.append("")
        for i, article in enumerate(china_watch, 1):
            _write_article_block(article, f"中{i}")

    # ── 页脚 ──────────────────────────────────────────────────────────────
    lines.append(f"*由 AI 主编团队自动生成 · {today}*")

    out_file = cfg.reports_dir / f"AI新闻周报_{date_str}.md"
    out_file.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Obsidian Markdown 已保存: %s", out_file)
    return out_file
