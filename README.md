# AI 新闻早报 v2

每日自动抓取 AI 领域 RSS 和 X（Twitter）内容，经本地 LLM 三阶段分析润色后，生成移动端 PDF + Obsidian Markdown，发送到邮箱。

## 前置条件

| 工具 | 说明 |
|------|------|
| [uv](https://docs.astral.sh/uv/) | Python 包管理器，脚本依赖自动安装 |
| [Ollama](https://ollama.com) | 本地 LLM，推荐模型 `qwen3.5:9b` |
| Pango（系统库） | WeasyPrint PDF 渲染依赖 |
| QQ/Foxmail 邮箱授权码 | 用于 SMTP 发信（见下方配置） |

安装 uv（如未安装）：
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

安装 Pango（WeasyPrint 系统依赖）：
```bash
# macOS
brew install pango

# Ubuntu / Debian
sudo apt install libpango-1.0-0 libpangoft2-1.0-0
```

拉取推荐模型（约 6 GB）：
```bash
ollama pull qwen3.5:9b
```

## 快速开始

**第一步：配置环境变量**

```bash
cp .env.example .env
```

编辑 `.env`：
```
EMAIL_SENDER=你的邮箱@foxmail.com
EMAIL_PASSWORD=你的SMTP授权码
EMAIL_RECIPIENT=收件邮箱@example.com
```

> QQ/Foxmail 授权码获取：登录 → 设置 → 账户 → POP3/SMTP 服务 → 开启并生成授权码

**第二步：运行**

```bash
uv run main.py
```

首次运行会自动安装所有 Python 依赖（约 30 秒）。完整流程约 **20-35 分钟**（取决于文章量和 LLM 速度）。

## 命令参数

```bash
uv run main.py                   # 完整流程，默认保留 7 天内新闻
uv run main.py --days 3          # 只保留 3 天内发布的新闻
uv run main.py --days 14         # 扩大到 14 天（适合周报场景）
uv run main.py --dry-run         # 仅打印当前配置，不执行
uv run main.py --skip-email      # 完整流程但不发邮件（调试 PDF 用）
uv run main.py --skip-fetch      # 跳过抓取，复用 data/news_*.json
uv run main.py --skip-clean      # 跳过清洗，复用 data/cleaned_*.json
uv run main.py --skip-analyze    # 跳过分析，复用 data/analyzed_*.json
uv run main.py --skip-refine     # 跳过润色阶段
```

**典型调试场景：**

```bash
# 只重新生成 PDF/Markdown（分析数据已有，调整样式时用）
uv run main.py --skip-fetch --skip-clean --skip-analyze --skip-refine --skip-email

# 重跑分析+润色+报告（清洗数据已有）
uv run main.py --skip-fetch --skip-clean --skip-email

# 扩大时间窗口补抓本周新闻
uv run main.py --days 7
```

## 流程说明

```
Stage 1   抓取     →  data/news_YYYYMMDD.json          (39 个源，600+ 篇原始文章)
Stage 2   清洗     →  data/cleaned_YYYYMMDD.json        (AI 过滤 + 时效过滤 + 去重，200-320 篇)
Stage 3   分析     →  data/analyzed_YYYYMMDD.json       (LLM 评分 + 中文摘要 + 中文标题翻译)
Stage 3.5 润色     →  analyzed_*.json 原地更新           (TOP15 三段式精华润色)
Stage 4   报告     →  reports/AI新闻日报_TOP10移动版_YYYYMMDD.pdf
                      reports/AI新闻日报_YYYYMMDD.md     (Obsidian 知识库格式)
Stage 5   发信     →  邮件附件发送至收件人
```

### Stage 4 双轨输出

Stage 4 调用 LLM 生成一段**今日行业洞察**（100–150 字宏观叙事），同时写入 PDF 和 Markdown：

- **PDF**：由 Jinja2 模板渲染 HTML，WeasyPrint 转换为 A4 PDF，首页顶部展示洞察框，后续为 TOP10 新闻卡片
- **Markdown**：含 YAML Frontmatter + Obsidian Callout 洞察 + Dataview 内联字段，可直接导入知识库

### 评分机制（两层架构）

```
启发式预评分（全量文章）
  ↓  按标题/摘要长度 + 23 个领域标签命中数 + AI 子领域匹配计算
  ↓  上限 55 分（保证与 LLM 层严格分离）
  ↓
LLM 深度分析（Top 50 篇）
  ↓  每篇调用 Ollama 输出：zh_title / concise_summary / sentiment / quality_score
  ↓  按 LLM 相对排名归一化到 [56, 100]
  ↓
最终 PDF 只选 score > 55 的文章（即经过 LLM 分析的近期文章）
```

**分数含义参考：**

| 分值区间 | 含义 |
|---------|------|
| 0–55 | 启发式评分，不进入报告 |
| 56–65 | LLM 分析，普通行业动态 |
| 66–79 | 有具体数据支撑的重要更新 |
| 80–90 | 重大行业进展（发布、融资、突破） |
| 91–100 | 变革性事件（极少数，如 GPT-4 发布级别） |

### 领域标签体系（23 个预设标签）

标签通过**词表匹配**（非 LLM 生成）从文章全文中自动识别，确保零噪音：

| 分类 | 标签 |
|------|------|
| 模型类型 | 大语言模型、多模态、计算机视觉、图像生成、视频生成、语音技术、具身智能、机器人、AI智能体、强化学习、推理能力 |
| 应用方向 | 代码生成、搜索与RAG、自动驾驶 |
| 行业动态 | 开源发布、模型评测、融资动态、行业竞争 |
| 技术专题 | AI安全、模型效率、模型训练 |
| 政策法规 | 监管政策、版权争议 |

## 配置说明

非机密参数在 `config/settings.toml` 中调整：

```toml
[llm]
model = "qwen3.5:9b"       # 本地 Ollama 模型名（需已 ollama pull）
max_workers = 1            # 串行处理，避免 Ollama 队列超时

[fetch]
max_articles_per_source = 20   # 每个数据源最多抓取文章数
max_concurrent = 16            # 抓取并发数
user_agent = "Feedly/1.0 ..."  # RSS 抓取用 Feedly UA（避免部分源 403）

[pipeline]
top_analyze_limit = 50     # LLM 深度分析文章数（越高覆盖越广，速度越慢）
top_refine_limit = 15      # 润色文章数
top_report_limit = 10      # PDF/Markdown 展示 TOP N
max_article_age_days = 7   # 默认时效窗口（可被 --days 参数覆盖）
```

机密参数（邮箱密码等）只放在 `.env`，不进版本控制。

## LLM 模型选择

| 模型 | 速度 | 推荐场景 |
|------|------|---------|
| `qwen3.5:9b`（推荐） | ~5s/篇 | 日常使用，速度与质量均衡 |
| `qwen3.5:27b` | ~18s/篇 | 追求更高摘要质量 |
| `glm-4.7-flash:q8_0` | 较慢 | 备用 |

> Qwen3 系列默认开启 thinking 模式，本项目已自动关闭（`think: false`），无需手动设置。

## 输出样式

### PDF 卡片

首页包含**今日行业洞察**（LLM 生成，100–150 字宏观串联），随后每张卡片包含：

- **中文标题**（润色版 or LLM 翻译版），点击跳转原文
- **单行元数据**：发布日期 · 来源 · 情感趋势 · 质量评分
- **三段式摘要**（加粗分段）：
  - **【核心突破】** 具体事件 + 数据
  - **【关键细节】** 技术/商业细节
  - **【深远影响】** 行业连锁影响
- **领域标签**（来自 23 标签词表，精准匹配）

### Obsidian Markdown

输出文件 `reports/AI新闻日报_YYYYMMDD.md` 格式：

```markdown
---
date: 2026-03-20
title: "AI新闻日报 2026-03-20"
tags: [ai-daily, 大语言模型, 融资动态]
---

# 🔥 AI 新闻日报 · 2026-03-20

> [!abstract]+ 今日行业洞察
> 今日 AI 行业围绕...

## 1. [GPT-5 系列正式发布](https://...)

source:: OpenAI Blog
date:: 2026-03-20
score:: 95
sentiment:: positive
keywords:: 大语言模型, 开源发布

【核心突破】...
```

在 Obsidian 中可用 Dataview 跨日查询：

```dataview
TABLE date, score, source, keywords
FROM "reports"
WHERE score > 80
SORT date DESC
```

## 数据源（39 个）

### RSS 源（17 个）

| 来源 | 语言 | 说明 |
|------|------|------|
| TechCrunch AI | EN | AI 专栏 |
| Wired | EN | 科技综合 |
| MIT Technology Review AI | EN | MIT AI 专栏 |
| ArXiv cs.AI | EN | 学术论文 |
| Google DeepMind Blog | EN | DeepMind 官方博客 |
| OpenAI Blog | EN | OpenAI 官方博客 |
| Google AI Blog | EN | Google AI 官方博客 |
| The Verge AI | EN | AI 资讯 |
| VentureBeat AI | EN | AI 商业资讯 |
| Microsoft AI Blog | EN | 微软 AI 官方博客 |
| NVIDIA Blog | EN | NVIDIA 官方博客 |
| AWS Machine Learning Blog | EN | AWS ML 博客 |
| Stanford AI Lab Blog | EN | 斯坦福 AI 实验室 |
| 36kr | ZH | 36氪科技资讯 |
| 量子位 | ZH | 量子位 AI 专栏 |
| 雷锋网 | ZH | 雷锋网科技资讯 |
| 虎嗅科技 | ZH | 虎嗅科技栏目 |

### X 账号（22 个，通过 Nitter 抓取）

Andrej Karpathy、Sam Altman、Greg Brockman、Yann LeCun、Andrew Ng、Fei-Fei Li、Demis Hassabis、OpenAI、Anthropic AI、Hugging Face、AI Researchers、dotey、Fan Jie Wang、Shunyu Yao、Bourne Liu、Xiaohu、Yinsen Wu、Yetone、Cat Wu、Luo Fuli、Boris Cherny、Carlos Gomez

> 通过 [nitter.net](https://nitter.net) 抓取 X RSS，使用 HTTP/1.1 强制连接（绕过 aiohttp 与 Nitter 的 HTTP/2 兼容问题）。
>
> 新增来源只需编辑 `config/x_sources.json`，格式：`{"name": "...", "username": "...", "url": "https://nitter.net/用户名/rss", "type": "x_rss", "language": "zh"}`

新增 RSS 源只需编辑 `config/news_sources.json`，格式：
```json
{"name": "来源名称", "url": "https://...", "type": "rss", "language": "zh"}
```
`type` 可选：`rss` / `atom` / `x_rss`

## 自动化（每日定时）

```bash
crontab -e
```

加入（每天 7:00 运行，保留最近 3 天新闻）：
```
0 7 * * * cd /path/to/05_AI新闻周报脚本_再开发 && /path/to/uv run main.py --days 3 >> logs/cron.log 2>&1
```

查看 `uv` 路径：`which uv`

## 运行测试

```bash
uv run --with "pytest,pytest-asyncio,pydantic>=2.0,aiohttp,feedparser,python-dateutil,python-dotenv" \
  pytest tests/ -v
```

## 目录结构

```
├── main.py              # 唯一入口（PEP 723，uv run 直接执行）
├── .env                 # 机密配置（不进 git）
├── .env.example         # 配置模板
├── config/
│   ├── settings.toml         # 非机密参数
│   ├── news_sources.json     # 17 个 RSS 源
│   ├── x_sources.json        # 22 个 X 账号
│   └── nitter_instances.json # Nitter 实例（当前仅 nitter.net）
├── src/
│   ├── models.py        # Pydantic v2 数据模型
│   ├── config.py        # 配置加载器（TOML + .env + 环境变量三层优先级）
│   ├── sources/         # 插件化数据源
│   │   ├── base.py          # BaseSource ABC
│   │   ├── rss_source.py    # RSS/Atom 实现
│   │   └── nitter_source.py # Nitter 竞速实现（HTTP/1.1 强制）
│   ├── pipeline/        # 处理阶段
│   │   ├── fetcher.py       # Stage 1：并发抓取（asyncio.Semaphore）
│   │   ├── cleaner.py       # Stage 2：AI 过滤 + 时效过滤 + Jaccard 去重
│   │   ├── analyzer.py      # Stage 3：启发式评分 + LLM 分析 + 排名归一化
│   │   ├── refiner.py       # Stage 3.5：TOP15 三段式精华润色
│   │   ├── reporter.py      # Stage 4：Jinja2 模板 → WeasyPrint PDF
│   │   └── markdown_writer.py # Stage 4b：Obsidian Markdown 输出
│   ├── templates/
│   │   └── mobile_report.html.j2  # Jinja2 HTML 模板
│   ├── llm/
│   │   └── ollama_client.py  # 异步 Ollama 客户端（自动关闭 Qwen3 thinking）
│   ├── delivery/
│   │   └── email_sender.py   # QQ SMTP 邮件发送（SSL/TLS 双模式）
│   └── utils/
│       ├── text.py      # HTML 清洗、低质量过滤、推文文本处理
│       ├── url.py       # URL 规范化（Nitter/Twitter → x.com）
│       ├── date.py      # 日期解析与格式化
│       └── logging.py   # 日志工厂（stdout + 文件双输出）
├── tests/               # 单元测试（pytest）
├── data/                # 运行时数据（不进 git）
├── reports/             # 生成的 PDF 和 Markdown（不进 git）
└── logs/                # 运行日志（不进 git）
```

## 架构说明

### 数据流

```
Article（原始抓取）
  ↓ cleaner
AnalyzedArticle（+ categories / is_retweet）
  ↓ analyzer Stage 1（启发式）
AnalyzedArticle（+ analysis.keywords / ai_subfields / entities）
  ↓ analyzer Stage 2（LLM）
AnalyzedArticle（+ analysis.improved_summary / zh_title / quality_score）
  ↓ analyzer Stage 3（归一化）
AnalyzedArticle（quality_score 映射到 [56, 100]）
  ↓ refiner
AnalyzedArticle（+ analysis.refined_title / refined_summary）
  ↓ reporter（Stage 4）
  ├── executive_summary（LLM 生成，调用一次）
  ├── PDF  ← Jinja2 → WeasyPrint
  └── Markdown ← YAML Frontmatter + Dataview 字段
```

### WeasyPrint 技术细节

WeasyPrint 是纯 Python PDF 渲染库，通过系统 Pango/Cairo 栈实现印刷级排版，替代了此前依赖 Chromium 的 Playwright 方案。优势：

- 无需浏览器进程，启动快、资源占用低
- HTML 模板与渲染逻辑分离（Jinja2 `src/templates/mobile_report.html.j2`）
- 支持中文字体（macOS 使用 PingFang SC，Linux 使用 Noto Sans CJK）
- CSS `@page` 控制页面尺寸和边距

### Nitter 技术细节

aiohttp 默认通过 ALPN 协商 HTTP/2，nitter.net 不支持 HTTP/2，导致连接超时。已在 `nitter_source.py` 中通过自定义 SSL Context 强制协商 HTTP/1.1：

```python
ssl_ctx = ssl.create_default_context()
ssl_ctx.set_alpn_protocols(["http/1.1"])
```

实际可用的 Nitter 实例较少，当前只有 `nitter.net` 返回有效数据，其他实例（nitter.toot.it 等）响应 200 但返回空 feed，已从配置中移除。

### 清洗去重策略

1. **AI 相关性**：全站 RSS 源（36kr / Wired 等）需命中 AI 关键词才保留；X 源全量通过
2. **时效性**：按 `published_at`（优先）或 `fetched_at` 过滤，默认 7 天
3. **去重**：绝对包含快速通道 → Jaccard ≥ 0.6 判重 → Jaccard 0.4–0.6 调用 LLM 语义判重
