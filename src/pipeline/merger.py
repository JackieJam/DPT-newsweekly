"""
多次抓取结果合并 — 用于「半周跑 + 周报汇总」模式。

工作流：
  周一 06:00  uv run main.py --skip-email       # 前半周数据，存档不发邮件
  周四 18:00  uv run main.py --weekly-report     # 后半周数据 + 合并两次 + 发周报

合并规则：
  1. URL 精确去重（去掉 query string 后比较）
  2. 标题 Jaccard 模糊去重（阈值 0.6，处理同一事件不同 URL 的情况）
  3. 跨运行重复出现：heat_index += 2（比单次内 +1 权重更高，代表持续热度）
  4. 保留 quality_score 更高的那份分析结果
"""

from __future__ import annotations

import json
import re

from src.models import AnalyzedArticle, Config
from src.utils.logging import get_logger

logger = get_logger(__name__)


def _tokenize(text: str) -> set[str]:
    """将文本拆分为词元集合。
    CJK 字符逐字拆分（无空格分词），ASCII 词组按 \\w+ 拆分。
    避免中文标题因无空格被 re.findall(r'\\w+') 视为单个巨型 token 导致 Jaccard 全为 0。
    """
    # 匹配单个 CJK 字符，或连续的 ASCII/数字词
    tokens = re.findall(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]|[a-z0-9]+", text.lower())
    return set(tokens)


def _jaccard(s1: str, s2: str) -> float:
    t1 = _tokenize(s1)
    t2 = _tokenize(s2)
    if not t1 or not t2:
        return 0.0
    return len(t1 & t2) / len(t1 | t2)


def _url_key(url: str) -> str:
    """去掉 query string 和末尾斜杠，作为去重键。"""
    return url.strip().lower().split("?")[0].rstrip("/")


def load_recent_analyzed_runs(cfg: Config, n: int = 2) -> list[list[AnalyzedArticle]]:
    """加载最近 n 次分析结果文件，按时间倒序（最新在前）。"""
    candidates = sorted(cfg.data_dir.glob("analyzed_????????.json"), reverse=True)
    runs: list[list[AnalyzedArticle]] = []
    for f in candidates[:n]:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            articles = [AnalyzedArticle(**a) for a in data["articles"]]
            runs.append(articles)
            logger.info("加载历史运行数据: %s (%d 篇)", f.name, len(articles))
        except Exception as e:
            logger.warning("加载 %s 失败，跳过: %s", f.name, e)
    return runs


def merge_runs(
    runs: list[list[AnalyzedArticle]],
    jaccard_threshold: float = 0.6,
) -> list[AnalyzedArticle]:
    """合并多次运行结果，返回去重 + 热度累积后的文章列表。

    只有 1 次运行时直接返回，不做额外处理。
    """
    if not runs:
        return []
    if len(runs) == 1:
        logger.info("只有 1 次运行数据，跳过合并")
        return runs[0]

    # merged: url_key → AnalyzedArticle
    merged: dict[str, AnalyzedArticle] = {}

    for run_idx, run in enumerate(runs):
        for article in run:
            uk = _url_key(article.link) if article.link else ""
            title_lower = article.title.strip().lower()

            # ── 1. URL 精确匹配 ──────────────────────────────────────────
            if uk and uk in merged:
                existing = merged[uk]
                new_heat = existing.heat_index + 2  # 跨运行 +2
                if article.analysis.quality_score > existing.analysis.quality_score:
                    merged[uk] = article.model_copy(update={"heat_index": new_heat})
                else:
                    merged[uk] = existing.model_copy(update={"heat_index": new_heat})
                continue

            # ── 2. 标题模糊匹配 ──────────────────────────────────────────
            found = False
            for existing_key, existing in merged.items():
                if _jaccard(title_lower, existing.title.lower()) >= jaccard_threshold:
                    new_heat = existing.heat_index + 2
                    if article.analysis.quality_score > existing.analysis.quality_score:
                        merged[existing_key] = article.model_copy(update={"heat_index": new_heat})
                    else:
                        merged[existing_key] = existing.model_copy(update={"heat_index": new_heat})
                    found = True
                    break

            if not found:
                key = uk or title_lower
                if key:
                    merged[key] = article.model_copy()

    result = list(merged.values())
    result.sort(key=lambda a: a.analysis.quality_score, reverse=True)

    total_input = sum(len(r) for r in runs)
    logger.info(
        "合并完成: %d 次运行 / 合计 %d 篇 → 去重后 %d 篇",
        len(runs), total_input, len(result),
    )
    return result
