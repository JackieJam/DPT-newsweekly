# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "pydantic>=2.0",
#     "aiohttp",
#     "feedparser",
#     "python-dateutil",
#     "python-dotenv",
#     "weasyprint",
#     "jinja2",
# ]
# ///

"""
AI 新闻周报 v2 — 主入口
用法:
  uv run main.py                    # 完整流程（默认抓取7天内新闻）
  uv run main.py --days 3           # 只保留3天内的新闻
  uv run main.py --days 14          # 保留14天内的新闻
  uv run main.py --dry-run          # 打印 Config，不执行
  uv run main.py --skip-fetch       # 跳过抓取（复用已有 news_*.json）
  uv run main.py --skip-clean       # 跳过清洗（复用已有 cleaned_*.json）
  uv run main.py --skip-analyze     # 跳过分析（复用已有 analyzed_*.json）
  uv run main.py --skip-refine      # 跳过润色
  uv run main.py --skip-email       # 跳过邮件发送

半周跑 + 周报汇总模式（推荐）：
  周一 06:00  uv run main.py --skip-email       # 前半周：抓取+分析，存档不发邮件
  周四 18:00  uv run main.py --weekly-report    # 后半周：抓取+分析，合并两次数据，生成周报发送
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# 确保 src 包在 sys.path 中（uv run 时 CWD 是项目根）
_ROOT = Path(__file__).parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.config import load_config
from src.utils.logging import get_logger


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="AI 新闻周报 v2")
    p.add_argument("--days", type=int, default=None, metavar="N",
                   help="只保留最近 N 天内发布的新闻（覆盖 settings.toml 中的 max_article_age_days，默认 7）")
    p.add_argument("--dry-run", action="store_true", help="打印 Config 后退出")
    p.add_argument("--skip-fetch", action="store_true", help="跳过 Stage 1 抓取")
    p.add_argument("--skip-clean", action="store_true", help="跳过 Stage 2 清洗")
    p.add_argument("--skip-analyze", action="store_true", help="跳过 Stage 3 分析")
    p.add_argument("--skip-refine", action="store_true", help="跳过 Stage 3.5 润色")
    p.add_argument("--skip-email", action="store_true", help="跳过邮件发送")
    p.add_argument("--weekly-report", action="store_true",
                   help="合并最近两次运行数据生成周报（半周跑模式的第二次调用）")
    return p.parse_args()


async def run(args: argparse.Namespace) -> None:
    cfg = load_config(_ROOT)
    if args.days is not None:
        cfg.max_article_age_days = args.days
    logger = get_logger("main", "main.log", cfg.logs_dir)
    logger.info("===== AI 新闻周报 v2 启动 ===== (新闻时效窗口: %d 天)", cfg.max_article_age_days)

    if args.dry_run:
        print(json.dumps(
            {k: str(v) if isinstance(v, Path) else v
             for k, v in cfg.model_dump().items()},
            ensure_ascii=False, indent=2,
        ))
        return

    # ── Stage 1: 抓取 ──────────────────────────────────────────────
    if not args.skip_fetch:
        from src.pipeline.fetcher import fetch_all, save_articles
        logger.info("─── Stage 1: 抓取 ───")
        articles = await fetch_all(cfg)
        save_articles(articles, cfg)
        logger.info("抓取完成，共 %d 篇", len(articles))
    else:
        logger.info("跳过 Stage 1 (--skip-fetch)")

    # ── Stage 2: 清洗 ──────────────────────────────────────────────
    if not args.skip_clean:
        from src.pipeline.cleaner import clean, load_cleaned, save_cleaned
        from src.pipeline.fetcher import load_articles
        logger.info("─── Stage 2: 清洗 ───")
        raw_articles = load_articles(cfg)
        cleaned = await clean(raw_articles, cfg)
        save_cleaned(cleaned, cfg)
        logger.info("清洗完成，共 %d 篇", len(cleaned))
    else:
        logger.info("跳过 Stage 2 (--skip-clean)")

    # ── Stage 3: 分析 ──────────────────────────────────────────────
    if not args.skip_analyze:
        from src.pipeline.analyzer import analyze, load_analyzed, save_analyzed
        from src.pipeline.cleaner import load_cleaned
        logger.info("─── Stage 3: 分析 ───")
        cleaned_arts = load_cleaned(cfg)
        analyzed = await analyze(cleaned_arts, cfg)
        save_analyzed(analyzed, cfg)
        logger.info("分析完成，共 %d 篇", len(analyzed))
    else:
        logger.info("跳过 Stage 3 (--skip-analyze)")

    # ── Stage 3.5: 润色 ─────────────────────────────────────────────
    if not args.skip_refine:
        from src.pipeline.analyzer import load_analyzed
        from src.pipeline.refiner import refine, save_refined
        logger.info("─── Stage 3.5: 润色 ───")
        analyzed_arts = load_analyzed(cfg)
        refined = await refine(analyzed_arts, cfg)
        save_refined(refined, cfg)
    else:
        logger.info("跳过 Stage 3.5 (--skip-refine)")

    # ── Stage 4: 生成报告（HTML 正文 + 可选 PDF + Obsidian Markdown）──
    from src.pipeline.analyzer import load_analyzed
    from src.pipeline.reporter import generate_executive_summary, generate_report, select_top_stories
    from src.pipeline.markdown_writer import write_obsidian_md
    logger.info("─── Stage 4: 生成报告 ───")

    if args.weekly_report:
        from src.pipeline.merger import load_recent_analyzed_runs, merge_runs
        logger.info("周报模式：合并最近两次运行数据")
        runs = load_recent_analyzed_runs(cfg, n=2)
        final_arts = merge_runs(runs)
        if not final_arts:
            logger.warning("合并结果为空，回退到当前运行数据")
            final_arts = load_analyzed(cfg)
    else:
        final_arts = load_analyzed(cfg)
    top_arts = select_top_stories(final_arts, limit=cfg.top_report_limit, max_age_days=cfg.max_article_age_days)
    executive_summary = await generate_executive_summary(top_arts, cfg)
    html_body, pdf_path = await generate_report(final_arts, cfg, executive_summary=executive_summary)
    # html_body 始终有效；pdf_path 为 None 表示 PDF 生成失败（不影响主流程）
    if pdf_path:
        logger.info("PDF 已生成: %s", pdf_path)
    else:
        logger.info("PDF 未生成（weasyprint 不可用或渲染失败），邮件将不含 PDF 附件")
    md_path = write_obsidian_md(final_arts, cfg, executive_summary=executive_summary)
    logger.info("Markdown 已生成: %s", md_path)

    # ── Stage 5: 发送邮件 ──────────────────────────────────────────
    if not args.skip_email:
        from src.delivery.email_sender import send_report
        logger.info("─── Stage 5: 发送邮件 ───")
        ok = send_report(html_body, cfg, pdf_path=pdf_path)
        if not ok:
            logger.warning("邮件发送失败（检查 .env 配置）")
    else:
        logger.info("跳过 Stage 5 (--skip-email)")

    logger.info("===== 全流程完成 =====")


def main() -> None:
    args = parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
