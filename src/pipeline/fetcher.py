"""
Stage 1 — 异步并发抓取所有数据源。
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

from src.models import Article, Config, SourceConfig, SourceType
from src.sources.base import BaseSource, FetchResult
from src.sources.nitter_source import NitterSource, discover_nitter_instances, probe_x_feed_backend
from src.sources.rss_source import RSSSource
from src.utils.logging import get_logger

logger = get_logger(__name__)

# 插件注册表：新增来源只需 append，主流程零改动
SOURCE_REGISTRY: list[type[BaseSource]] = [NitterSource, RSSSource]


def _load_sources(config_dir: Path) -> list[SourceConfig]:
    """从 config/ 下所有 *_sources.json 加载数据源配置。"""
    sources: list[SourceConfig] = []
    for json_file in config_dir.glob("*_sources.json"):
        try:
            raw: list[dict] = json.loads(json_file.read_text(encoding="utf-8"))
            for item in raw:
                try:
                    sc = SourceConfig(
                        name=item["name"],
                        url=item["url"],
                        type=SourceType(item.get("type", "rss")),
                        language=item.get("language", "en"),
                        username=item.get("username"),
                    )
                    sources.append(sc)
                except Exception as e:
                    logger.warning("跳过无效数据源配置 %s: %s", item.get("name", "?"), e)
        except Exception as e:
            logger.error("加载配置文件 %s 失败: %s", json_file.name, e)
    logger.info("共加载 %d 个数据源", len(sources))
    return sources


def _pick_handler(source_config: SourceConfig) -> BaseSource:
    for cls in SOURCE_REGISTRY:
        handler = cls()
        if handler.can_handle(source_config):
            return handler
    raise ValueError(f"没有找到处理 {source_config.type} 的 Source 实现")


async def _fetch_one(source_config: SourceConfig, cfg: Config, sem: asyncio.Semaphore) -> FetchResult:
    async with sem:
        try:
            handler = _pick_handler(source_config)
            return await handler.fetch(source_config, cfg)
        except Exception as e:
            logger.error("抓取任务内部异常 [%s]: %s", source_config.name, e)
            return FetchResult(
                source_name=source_config.name,
                articles=[],
                success=False,
                error=str(e),
            )


async def fetch_all(cfg: Config) -> list[Article]:
    """并发抓取所有数据源，返回去时间排序的 Article 列表。"""
    config_dir = cfg.project_root / "config"
    sources = _load_sources(config_dir)

    x_sources = [s for s in sources if s.type == SourceType.x_rss]
    # 创建 cfg 副本用于传递 nitter_instances，避免修改调用方持有的 Config 对象
    effective_cfg = cfg
    if x_sources:
        ok, detail = await probe_x_feed_backend(cfg)
        if ok and cfg.x_rss_base_url:
            logger.info("X RSS 后端预检通过：%s", detail)
        elif ok:
            working_instances = await discover_nitter_instances(cfg)
            effective_cfg = cfg.model_copy(update={"nitter_instances": working_instances})
            logger.info("Nitter 预检通过：%d 个可用实例：%s", len(working_instances), ", ".join(working_instances))
        else:
            logger.warning("X/Twitter 预检失败：%s，已跳过全部 X/Twitter 源", detail)
            sources = [s for s in sources if s.type != SourceType.x_rss]

    sem = asyncio.Semaphore(cfg.max_concurrent)

    tasks = [_fetch_one(sc, effective_cfg, sem) for sc in sources]
    results: list[FetchResult] = await asyncio.gather(*tasks, return_exceptions=True)

    all_articles: list[Article] = []
    success_count = 0
    for result in results:
        if isinstance(result, Exception):
            logger.error("抓取任务意外异常（已兜底）: %s", result)
        elif isinstance(result, FetchResult):
            all_articles.extend(result.articles)
            if result.success:
                success_count += 1
            else:
                logger.warning("抓取源失败: %s - %s", result.source_name, result.error)

    logger.info(
        "抓取汇总: 成功 %d/%d 源，共 %d 篇文章",
        success_count, len(sources), len(all_articles),
    )

    # 按发布时间降序排列
    all_articles.sort(
        key=lambda a: a.published_at or a.fetched_at,
        reverse=True,
    )
    return all_articles


def save_articles(articles: list[Article], cfg: Config) -> Path:
    """序列化并保存到 data/news_YYYYMMDD.json。"""
    date_str = datetime.now().strftime("%Y%m%d")
    out_file = cfg.data_dir / f"news_{date_str}.json"

    payload = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "total_articles": len(articles),
        "articles": [a.model_dump(mode="json") for a in articles],
    }
    out_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("文章已保存到: %s", out_file)
    return out_file


def load_articles(cfg: Config) -> list[Article]:
    """从最新的 data/news_YYYYMMDD.json 加载。"""
    candidates = sorted(cfg.data_dir.glob("news_????????.json"), reverse=True)
    if not candidates:
        raise FileNotFoundError("未找到 news_YYYYMMDD.json，请先运行 fetch 阶段")
    data = json.loads(candidates[0].read_text(encoding="utf-8"))
    articles = [Article(**a) for a in data["articles"]]
    logger.info("从 %s 加载了 %d 篇文章", candidates[0].name, len(articles))
    return articles
