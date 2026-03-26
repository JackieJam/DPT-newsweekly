"""
统一配置加载器。
优先级: 环境变量 > .env > settings.toml 默认值
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import tomllib
from dotenv import load_dotenv

from src.models import Config


def load_config(project_root: Path | None = None) -> Config:
    """加载并返回全局 Config 对象。"""
    if project_root is None:
        project_root = Path(__file__).parent.parent

    # 加载 .env（不覆盖已有环境变量）
    env_file = project_root / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    # 读取 settings.toml
    toml_file = project_root / "config" / "settings.toml"
    toml: dict = {}
    if toml_file.exists():
        with open(toml_file, "rb") as f:
            toml = tomllib.load(f)

    llm = toml.get("llm", {})
    llm_api = llm.get("api", {})          # [llm.api] 子表
    fetch = toml.get("fetch", {})
    pipeline = toml.get("pipeline", {})
    x_cfg = toml.get("x", {})
    email = toml.get("email", {})
    paths = toml.get("paths", {})

    # 加载 nitter 实例列表
    nitter_file = project_root / "config" / "nitter_instances.json"
    nitter_instances: list[str] = []
    if nitter_file.exists():
        with open(nitter_file, encoding="utf-8") as f:
            nitter_instances = json.load(f)

    # 解析路径
    data_dir = project_root / paths.get("data_dir", "data")
    reports_dir = project_root / paths.get("reports_dir", "reports")
    logs_dir = project_root / paths.get("logs_dir", "logs")

    # 确保运行时目录存在
    for d in (data_dir, reports_dir, logs_dir):
        d.mkdir(parents=True, exist_ok=True)

    return Config(
        # LLM — Ollama（环境变量优先）
        ollama_base_url=os.environ.get("OLLAMA_BASE_URL", llm.get("base_url", "http://localhost:11434")),
        ollama_model=os.environ.get("OLLAMA_MODEL", llm.get("model", "glm-4.7-flash:q8_0")),
        llm_max_workers=int(os.environ.get("LLM_MAX_WORKERS", llm.get("max_workers", 5))),
        # LLM — 路由与 API 模式
        llm_backend=os.environ.get("LLM_BACKEND", llm.get("backend", "ollama")),
        api_base_url=os.environ.get("LLM_API_BASE_URL", llm_api.get("base_url", "https://api.deepseek.com/v1")),
        api_model=os.environ.get("LLM_API_MODEL", llm_api.get("model", "deepseek-chat")),
        api_key=os.environ.get("LLM_API_KEY", ""),
        # Fetch
        max_articles_per_source=fetch.get("max_articles_per_source", 20),
        max_concurrent=fetch.get("max_concurrent", 16),
        request_timeout=(
            fetch.get("request_timeout_connect", 5),
            fetch.get("request_timeout_read", 15),
        ),
        user_agent=fetch.get(
            "user_agent",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
        ),
        # Pipeline
        top_analyze_limit=pipeline.get("top_analyze_limit", 30),
        top_refine_limit=pipeline.get("top_refine_limit", 15),
        top_report_limit=pipeline.get("top_report_limit", 10),
        jaccard_dedup_threshold=pipeline.get("jaccard_dedup_threshold", 0.6),
        jaccard_llm_threshold_low=pipeline.get("jaccard_llm_threshold_low", 0.4),
        max_article_age_days=int(pipeline.get("max_article_age_days", 7)),
        # Nitter
        nitter_instances=nitter_instances,
        x_rss_base_url=os.environ.get("X_RSS_BASE_URL", x_cfg.get("rss_base_url", "")),
        x_rss_path_template=os.environ.get("X_RSS_PATH_TEMPLATE", x_cfg.get("rss_path_template", "/twitter/user/{username}")),
        x_rss_probe_username=os.environ.get("X_RSS_PROBE_USERNAME", x_cfg.get("probe_username", "OpenAI")),
        # Email
        smtp_server=email.get("smtp_server", "smtp.qq.com"),
        smtp_port=int(email.get("smtp_port", 465)),
        email_sender=os.environ.get("EMAIL_SENDER", ""),
        email_password=os.environ.get("EMAIL_PASSWORD", ""),
        email_recipient=os.environ.get("EMAIL_RECIPIENT", ""),
        # Paths
        project_root=project_root,
        data_dir=data_dir,
        reports_dir=reports_dir,
        logs_dir=logs_dir,
    )
