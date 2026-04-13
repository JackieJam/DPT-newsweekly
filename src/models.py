"""
Pydantic v2 数据模型 — 项目全程唯一的数据载体。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Annotated, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# 枚举
# ---------------------------------------------------------------------------

class SourceType(str, Enum):
    rss = "rss"
    atom = "atom"
    x_rss = "x_rss"


# ---------------------------------------------------------------------------
# 文章模型
# ---------------------------------------------------------------------------

class Article(BaseModel):
    title: str
    link: str
    summary: str = ""
    source: str
    source_type: SourceType
    language: str = "en"
    published_at: Optional[datetime] = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    heat_index: int = 1

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        v = re.sub(r"<[^>]+>", "", v)
        v = re.sub(r"&amp;", "&", v)
        v = re.sub(r"&lt;", "<", v)
        v = re.sub(r"&gt;", ">", v)
        v = re.sub(r"&nbsp;", " ", v)
        v = re.sub(r"&#39;", "'", v)
        v = re.sub(r"&quot;", '"', v)
        return re.sub(r"\s+", " ", v).strip() or "无标题"

    @field_validator("link")
    @classmethod
    def normalize_link(cls, v: str) -> str:
        from src.utils.url import normalize_external_link
        return normalize_external_link(v)


class ArticleAnalysis(BaseModel):
    quality_score: Annotated[int, Field(ge=0, le=100)] = 0
    improved_summary: str = ""
    zh_title: Optional[str] = None       # 中文标题（由 analyzer 翻译）
    sentiment: str = "neutral"
    keywords: list[str] = Field(default_factory=list)
    ai_subfields: list[str] = Field(default_factory=list)
    entities: dict[str, list[str]] = Field(default_factory=dict)
    refined_title: Optional[str] = None
    refined_summary: Optional[str] = None

    @model_validator(mode="after")
    def validate_refined_format(self) -> "ArticleAnalysis":
        valid_labels = ("【核心突破】", "【事件摘要】")
        if self.refined_summary and not any(label in self.refined_summary for label in valid_labels):
            self.refined_summary = None
        return self


class AnalyzedArticle(Article):
    analysis: ArticleAnalysis = Field(default_factory=ArticleAnalysis)
    categories: list[str] = Field(default_factory=list)
    is_retweet: bool = False
    is_reply: bool = False


# ---------------------------------------------------------------------------
# 数据源配置
# ---------------------------------------------------------------------------

class SourceConfig(BaseModel):
    name: str
    url: str
    type: SourceType
    language: str = "en"
    username: Optional[str] = None
    requires_proxy: bool = False   # True = 国内需代理才能访问，摘要将生成更长版本


# ---------------------------------------------------------------------------
# 全局 Config（全程唯一传递对象）
# ---------------------------------------------------------------------------

class Config(BaseModel):
    # LLM — Ollama（本地模式）
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "glm-4.7-flash:q8_0"
    llm_max_workers: int = 5

    # LLM — 路由与 API 模式（默认 ollama，Ubuntu 设为 api）
    llm_backend: str = "ollama"           # "ollama" | "api"
    api_base_url: str = "https://api.deepseek.com/v1"
    api_model: str = "deepseek-chat"
    api_key: str = ""                     # 从 .env LLM_API_KEY 读取，不进版本控制

    # Fetch
    max_articles_per_source: int = 20
    max_concurrent: int = 16
    request_timeout: tuple[int, int] = (5, 15)
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    )

    # Pipeline
    top_analyze_limit: int = 30
    top_refine_limit: int = 15
    top_report_limit: int = 10
    jaccard_dedup_threshold: float = 0.6
    jaccard_llm_threshold_low: float = 0.4
    max_article_age_days: int = 7       # 只保留最近 N 天内发布的文章

    # Nitter
    nitter_instances: list[str] = Field(default_factory=list)
    x_rss_base_url: str = ""
    x_rss_path_template: str = "/twitter/user/{username}"
    x_rss_probe_username: str = "OpenAI"

    # Email
    smtp_server: str = "smtp.qq.com"
    smtp_port: int = 465
    email_sender: str = ""
    email_password: str = ""
    email_recipient: str = ""

    # Paths
    project_root: Path = Path(".")
    data_dir: Path = Path("data")
    reports_dir: Path = Path("reports")
    logs_dir: Path = Path("logs")

    @property
    def ollama_api_url(self) -> str:
        return f"{self.ollama_base_url}/api/chat"
