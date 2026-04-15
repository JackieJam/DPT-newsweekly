"""
Stage 3 — 三阶段 LLM 分析。
阶段1: 启发式评分（全量）
阶段2: LLM 深度分析（Top N）
阶段3: 重排序
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from src.llm.ollama_client import chat_json
from src.models import AnalyzedArticle, ArticleAnalysis, Config
from src.utils.logging import get_logger
from src.utils.text import clean_html_tags, strip_social_prefix

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# 领域标签词表 — 只从此表匹配，杜绝频率提取带来的噪音标签
# ---------------------------------------------------------------------------

_DOMAIN_TAGS: dict[str, list[str]] = {
    # 模型类型
    "大语言模型":  ["large language model", "大语言模型", "chatgpt", "gpt-", "claude", "gemini",
                   "llama", "mistral", "qwen", "deepseek", "grok", "语言模型", " llm "],
    "多模态":      ["multimodal", "多模态", "vision-language", "text-to-image", "text-to-video",
                   "image-to-text", "omni model", "图文理解", "vision model"],
    "计算机视觉":  ["computer vision", "图像识别", "目标检测", "image recognition", "object detection",
                   "semantic segmentation", "计算机视觉"],
    "图像生成":    ["image generation", "图像生成", "文生图", "midjourney", "dall-e",
                   "stable diffusion", "flux model", "imagen"],
    "视频生成":    ["video generation", "视频生成", "text-to-video", "sora", "runway ml",
                   "kling ai", "veo ", "gen-3"],
    "语音技术":    ["speech recognition", "text-to-speech", "语音识别", "语音合成",
                   "whisper", "voice cloning", "声音克隆", "audio model"],
    "具身智能":    ["embodied intelligence", "具身智能", "humanoid robot", "physical ai",
                   "dexterous manipulation", "embodied ai"],
    "机器人":      ["robotics", " robot ", "机器人", "figure ai", "boston dynamics",
                   "unitree", "optimus robot"],
    "AI智能体":    ["ai agent", " agent ", "智能体", "agentic", "multi-agent", "mcp server",
                   "tool use", "function calling", "workflow automation", "copilot"],
    "强化学习":    ["reinforcement learning", "强化学习", "rlhf", " dpo ", "reward model",
                   " ppo ", " grpo ", "preference optimization"],
    "推理能力":    ["chain-of-thought", "chain of thought", "reasoning model", "推理能力",
                   "逻辑推理", "extended thinking", "思维链", "deep research", " o1 ", " r1 "],
    # 应用方向
    "代码生成":    ["code generation", "代码生成", "coding assistant", "github copilot",
                   "cursor ide", "devin", "swe-bench", "code model", "programmer"],
    "搜索与RAG":   ["retrieval-augmented", "retrieval augmented", " rag ", "知识库",
                   "向量数据库", "vector database", "perplexity", "ai search", "ai搜索"],
    "自动驾驶":    ["self-driving", "autonomous driving", "自动驾驶", "robotaxi",
                   " fsd ", "waymo", "tesla autopilot"],
    # 行业动态
    "开源发布":    ["open source", "open-source", "开源", "open weights", "openly released",
                   "open model"],
    "模型评测":    ["benchmark", "评测", "leaderboard", "排行榜", "mmlu", "humaneval",
                   "lmsys arena", "评估体系", " evals"],
    "融资动态":    ["raised $", "raises $", "funding round", "raises funding", "series a",
                   "series b", "series c", "融资", "估值", "投资轮", "valuation at"],
    "行业竞争":    ["outperforms", "surpasses", "beats ", "竞争格局", "超越",
                   "market share", "race to "],
    # 技术专题
    "AI安全":      ["ai safety", "alignment", "对齐", "jailbreak", "ai ethics",
                   "伦理", "安全风险", "responsible ai", "hallucination", "幻觉"],
    "模型效率":    ["quantization", "distillation", "pruning", "量化", "蒸馏",
                   "剪枝", "efficient model", "轻量化", "edge ai", "小模型"],
    "模型训练":    ["pretraining", "fine-tuning", "finetuning", "训练数据", "微调",
                   "预训练", "synthetic data", "合成数据", "training pipeline"],
    # 政策法规
    "监管政策":    ["ai regulation", "ai policy", "eu ai act", "executive order",
                   "监管政策", "立法", "compliance"],
    "版权争议":    ["copyright", "版权", "lawsuit against", "intellectual property",
                   "ip dispute", "著作权"],
}


def _map_to_domain_tags(text: str, max_n: int = 5) -> list[str]:
    """将文本映射到预设领域标签词表，返回匹配的规范标签，不超过 max_n 个。"""
    tl = text.lower()
    return [
        tag for tag, triggers in _DOMAIN_TAGS.items()
        if any(tr in tl for tr in triggers)
    ][:max_n]


_AI_SUBFIELDS: dict[str, list[str]] = {
    "llm": ["llm", "large language model", "大语言模型", "gpt", "chatgpt", "claude", "gemini"],
    "computer_vision": ["computer vision", "cv", "图像识别", "人脸识别", "目标检测", "图像生成"],
    "nlp": ["nlp", "natural language processing", "自然语言处理", "文本生成", "机器翻译"],
    "robotics": ["robotics", "robot", "机器人", "自动驾驶", "self-driving", "autonomous"],
    "reinforcement_learning": ["reinforcement learning", "rl", "强化学习"],
    "generative_ai": ["generative ai", "genai", "生成式ai", "diffusion", "stable diffusion", "midjourney"],
    "multimodal": ["multimodal", "多模态", "vision-language", "图文", "audio-visual"],
    "agents": ["agent", "ai agent", "智能体", "autonomous agent"],
    "reasoning": ["reasoning", "推理", "逻辑推理", "chain of thought", "cot"],
    "alignment": ["alignment", "对齐", "安全", "safety", "伦理", "ethics"],
    "efficiency": ["efficiency", "高效", "轻量化", "quantization", "蒸馏", "distillation"],
}

_ENTITY_PATTERNS = {
    "companies": [
        r"\b(OpenAI|Anthropic|Google|Microsoft|Meta|Facebook|Amazon|AWS|NVIDIA|Tesla|DeepMind)\b",
        r"\b(华为|腾讯|阿里巴巴|百度|字节跳动|小米|商汤|旷视|依图|云从)\b",
    ],
    "products": [
        r"\b(GPT-\d+|ChatGPT|Claude|Gemini|DALL-E|Midjourney|Stable Diffusion|Whisper|BERT|ResNet)\b",
        r"\b(文心一言|通义千问|混元|星火|智谱|昆仑|盘古)\b",
    ],
}

_POSITIVE_KWS = [
    "breakthrough", "advance", "improve", "success", "achieve", "win",
    "innovative", "突破", "进步", "成功", "创新", "领先",
]
_NEGATIVE_KWS = [
    "risk", "danger", "problem", "issue", "fail", "loss", "warn",
    "风险", "危险", "问题", "失败", "警告", "担忧",
]


# ---------------------------------------------------------------------------
# 启发式分析（Stage 1）
# ---------------------------------------------------------------------------

def _identify_subfields(text: str) -> list[str]:
    tl = text.lower()
    return list({
        sf for sf, kws in _AI_SUBFIELDS.items()
        if any(kw in tl for kw in kws)
    })


def _extract_entities(text: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {"companies": [], "products": []}
    for etype, patterns in _ENTITY_PATTERNS.items():
        for pat in patterns:
            for m in re.findall(pat, text, re.IGNORECASE):
                entity = m if isinstance(m, str) else m[0]
                if entity not in result[etype]:
                    result[etype].append(entity)
    return result


def _heuristic_score(title: str, summary: str, subfields: list[str], keywords: list[str]) -> int:
    # 各维度比例归一，总分上限 55（为 LLM 分析层的 56-100 留出空间）
    title_s    = min(len(title), 80) / 80 * 15        # 0-15
    summary_s  = min(len(summary), 400) / 400 * 18   # 0-18
    keyword_s  = min(len(keywords), 4) / 4 * 12      # 0-12（领域标签，通常 1-4 个）
    subfield_s = min(len(subfields), 4) / 4 * 10     # 0-10
    return min(int(title_s + summary_s + keyword_s + subfield_s), 55)


def _analyze_heuristic(article: AnalyzedArticle) -> ArticleAnalysis:
    title = clean_html_tags(strip_social_prefix(article.title))
    summary = article.summary
    full = f"{title} {summary}"

    keywords = _map_to_domain_tags(full)
    subfields = _identify_subfields(full)
    entities = _extract_entities(full)
    score = _heuristic_score(title, summary, subfields, keywords)

    # 情感
    tl = full.lower()
    pos = sum(1 for kw in _POSITIVE_KWS if kw in tl)
    neg = sum(1 for kw in _NEGATIVE_KWS if kw in tl)
    sentiment = "positive" if pos > neg else ("negative" if neg > pos else "neutral")

    return ArticleAnalysis(
        quality_score=score,
        improved_summary=summary,
        sentiment=sentiment,
        keywords=keywords,
        ai_subfields=subfields,
        entities=entities,
    )


# ---------------------------------------------------------------------------
# LLM 深度分析（Stage 2）
# ---------------------------------------------------------------------------

_ANALYZE_PROMPT = """你是谨慎的 AI 科技媒体编辑，只输出 JSON，不要其他任何内容。

新闻标题：{title}
新闻内容：{summary}
needs_proxy: {needs_proxy}

请输出包含以下4个key的JSON：
1. "zh_title": 中文标题（如原标题是英文则翻译成中文，已是中文则原样返回，不超过30字，专业科技媒体风格）
2. "concise_summary": 中文摘要。
   - 若needs_proxy为true：写 3-4 句话，150-220 个汉字，须覆盖：①发生了什么 ②已披露的关键数字/参数/功能细节 ③背景或意义（读者无法访问原文，须能独立理解事件全貌）。
   - 若needs_proxy为false：写 2 句话，80-130 个汉字。第 1 句写发生了什么；第 2 句写已披露的关键细节或为何值得关注。
   只能使用标题和内容中明确出现的事实，不得补充未出现的数字、合作方、参数、架构、竞品结论。若原文没有给出关键数字或技术细节，可写"原文未披露具体细节"。
3. "sentiment": 严格从以下三个值中选一个："positive"、"negative"、"neutral"
4. "quality_score": 整数0-100，严格按新闻价值评分，同时考虑"AI相关性、事实密度、时效性、来源清晰度、外溢影响"：
   - 0-30：内容空洞、与 AI 关联弱、泛泛观点或宏观旁支新闻
   - 31-50：标准 PR 稿、普通融资快讯、缺少关键事实
   - 51-65：普通产品发布或公司公告，有一定细节
   - 66-80：有明确技术实质或商业影响的重要发布
   - 81-90：重大行业进展，且有清晰事实支撑
   - 91-100：极少数的行业级里程碑事件
   大多数文章应在 40-70 分。禁止为了"写得好看"抬高分数。

额外规则：
- 标题必须贴近原意，禁止夸张改写。
- 禁止使用"颠覆、重塑、改写格局、直接挑战、军备竞赛升级"这类高推断措辞，除非原文明确这样表述。
- 若新闻主体并非 AI 事件本身，而只是宏观背景或泛科技事件，应显著降分。"""



async def _analyze_llm(article: AnalyzedArticle, cfg: Config) -> ArticleAnalysis | None:
    title = clean_html_tags(strip_social_prefix(article.title))[:200]
    needs_proxy = (
        getattr(article.source_type, "value", "") == "x_rss"
        or bool(getattr(article, "requires_proxy", False))
    )
    proxy_str = "true" if needs_proxy else "false"
    summary_limit = 800 if needs_proxy else 400
    prompt = _ANALYZE_PROMPT.format(
        title=title,
        summary=article.summary[:summary_limit],
        needs_proxy=proxy_str,
    )
    try:
        data = await chat_json(prompt, cfg, temperature=0.2, timeout=120)
        if all(k in data for k in ["concise_summary", "sentiment", "quality_score"]):
            sentiment = data["sentiment"].lower()
            if sentiment not in {"positive", "negative", "neutral"}:
                sentiment = "neutral"
            score = min(int(float(data.get("quality_score", 40))), 100)
            # 保留启发式阶段的 keywords/subfields/entities
            prev = article.analysis
            return ArticleAnalysis(
                quality_score=score,
                improved_summary=data["concise_summary"],
                zh_title=data.get("zh_title") or None,
                sentiment=sentiment,
                keywords=prev.keywords,
                ai_subfields=prev.ai_subfields,
                entities=prev.entities,
            )
    except Exception as e:
        logger.warning("LLM 分析失败 [%s]: %s", article.title[:40], e)
    return None


# ---------------------------------------------------------------------------
# 公共入口
# ---------------------------------------------------------------------------

async def analyze(articles: list[AnalyzedArticle], cfg: Config) -> list[AnalyzedArticle]:
    """三阶段分析：启发式 → LLM Top N → 重排序。"""
    # Stage 1: 启发式（全量）
    for art in articles:
        art.analysis = _analyze_heuristic(art)

    # Stage 2: LLM 深度分析（Top N）
    # 排序兼顾启发式质量分和多源覆盖热度，避免高热度但摘要较短的文章被排除在 LLM 分析之外
    sorted_arts = sorted(
        articles,
        key=lambda a: a.analysis.quality_score + a.heat_index * 5,
        reverse=True,
    )
    top_n = sorted_arts[: cfg.top_analyze_limit]
    logger.info("开始 LLM 深度分析 Top %d 篇...", len(top_n))

    if cfg.llm_backend == "api":
        # API 模式（DeepSeek 等）：并发分析，受 llm_max_workers 控制
        logger.info("API 模式并发分析，workers=%d", cfg.llm_max_workers)
        sem = asyncio.Semaphore(cfg.llm_max_workers)

        async def _analyze_with_sem(art: AnalyzedArticle, index: int) -> tuple[AnalyzedArticle, "ArticleAnalysis | None"]:
            async with sem:
                logger.info("分析 %d/%d: %s", index, len(top_n), art.title[:50])
                return art, await _analyze_llm(art, cfg)

        pairs = await asyncio.gather(
            *[_analyze_with_sem(art, i) for i, art in enumerate(top_n, 1)],
            return_exceptions=True,
        )
        for item in pairs:
            if isinstance(item, Exception):
                logger.warning("并发分析任务异常: %s", item)
            else:
                art, result = item
                if result:
                    art.analysis = result
    else:
        # Ollama 模式：串行处理，避免本地 GPU 并发排队超时
        for i, art in enumerate(top_n, 1):
            logger.info("分析 %d/%d: %s", i, len(top_n), art.title[:50])
            result = await _analyze_llm(art, cfg)
            if result:
                art.analysis = result

    # Stage 3: 对 LLM 已分析的 top_n 做排名归一化，防止模型全堆在 100
    # 将 top_n 的分数按相对排名映射到 [50, 95]，保留内部顺序同时拉开差距
    # 对 LLM 已分析的文章做排名归一化，映射到 [56, 100]
    # 与启发式层（上限 55）形成两层隔离，同时拉开 LLM 内部差距
    llm_scored = [a for a in top_n if a.analysis.improved_summary]
    if len(llm_scored) > 1:
        llm_scored.sort(key=lambda a: a.analysis.quality_score, reverse=True)
        n = len(llm_scored)
        for rank, art in enumerate(llm_scored):
            # rank 0 → 100，rank n-1 → 56
            normalized = round(100 - (rank / (n - 1)) * 44)
            art.analysis.quality_score = normalized

    # 重排序
    articles.sort(key=lambda a: a.analysis.quality_score, reverse=True)
    logger.info("分析完成，平均质量分: %.1f", sum(a.analysis.quality_score for a in articles) / max(len(articles), 1))
    return articles


def save_analyzed(articles: list[AnalyzedArticle], cfg: Config) -> Path:
    date_str = datetime.now().strftime("%Y%m%d")
    out_file = cfg.data_dir / f"analyzed_{date_str}.json"
    payload = {
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "total": len(articles),
        "articles": [a.model_dump(mode="json") for a in articles],
    }
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("分析结果已保存: %s", out_file)
    return out_file


def load_analyzed(cfg: Config) -> list[AnalyzedArticle]:
    candidates = sorted(cfg.data_dir.glob("analyzed_????????.json"), reverse=True)
    if not candidates:
        raise FileNotFoundError("未找到 analyzed_YYYYMMDD.json，请先运行 analyze 阶段")
    data = json.loads(candidates[0].read_text(encoding="utf-8"))
    articles = [AnalyzedArticle(**a) for a in data["articles"]]
    logger.info("从 %s 加载了 %d 篇分析文章", candidates[0].name, len(articles))
    return articles
