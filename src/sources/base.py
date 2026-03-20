"""
数据源抽象基类。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.models import Article, SourceConfig


@dataclass
class FetchResult:
    source_name: str
    articles: list["Article"]
    success: bool
    error: str = ""
    duration: float = 0.0


class BaseSource(ABC):
    """所有数据源的抽象基类。"""

    @abstractmethod
    def can_handle(self, source_config: "SourceConfig") -> bool:
        """判断此 source 是否能处理给定配置。"""

    @abstractmethod
    async def fetch(self, source_config: "SourceConfig", cfg: object) -> FetchResult:
        """异步抓取并返回 FetchResult。"""
