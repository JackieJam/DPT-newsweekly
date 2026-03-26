# 项目对比分析：AI新闻日报 vs Follow Builders Skill

> 生成日期：2026-03-25

---

## 一、整体定位对比

| 维度 | 你的项目（AI新闻日报） | Follow Builders Skill |
|------|----------------------|----------------------|
| **核心目标** | 从大量新闻源中筛选 Top10 AI 新闻，生成日报 | 追踪 25 位 AI 构建者的动态，生成人物视角摘要 |
| **内容性质** | 广播式新闻（事件驱动） | 人物视角内容（观点/产品驱动） |
| **输出物** | PDF 报告 + Obsidian Markdown | 纯文本 digest |
| **投递方式** | 邮件附件（QQ SMTP） | Telegram / Email / stdout |
| **部署环境** | Ubuntu 服务器（systemd timer） | GitHub Actions + 本地 Node.js |
| **编程语言** | Python | Node.js |
| **LLM** | 本地 Ollama（离线，免费） | Claude 云端（在线，需 API） |

---

## 二、数据流架构对比

### 你的项目：单体串行 Pipeline

```
[Ubuntu 服务器]
cron/systemd
    │
    ▼
Stage 1: 并发抓取
  RSS/Atom (19 个源) + Nitter RSS (30+ X账号)
    │ news_YYYYMMDD.json
    ▼
Stage 2: 清洗
  AI关键词过滤 → Jaccard去重 → LLM辅助去重 → 分类
    │ cleaned_YYYYMMDD.json
    ▼
Stage 3: 分析
  启发式评分(全量) → LLM深度分析(Top N) → 排名归一化
    │ analyzed_YYYYMMDD.json
    ▼
Stage 3.5: 润色
  LLM三段式标题/摘要润色
    │
    ▼
Stage 4: 生成报告
  select_top_stories → LLM行业洞察 → Jinja2 HTML → WeasyPrint PDF
  + Obsidian Markdown
    │
    ▼
Stage 5: 发送邮件
  SMTP + PDF 附件
```

**特点**：所有步骤在本地服务器串行执行，每次运行约需 10-30 分钟（LLM 分析是瓶颈）。

---

### Follow Builders：生产消费分离架构

```
[GitHub Actions — 集中式，每日 UTC 06:00]
    ├── X API v2 (25 builder 推文)
    ├── Supadata API (YouTube 字幕)
    └── HTML 抓取 (Anthropic/Claude Blog)
         │ 推送到 GitHub 仓库
         ▼
    feed-x.json / feed-podcasts.json / feed-blogs.json（公开 URL）

[用户本地 — 按需或定时]
    prepare-digest.js
    ├── 拉取 feed JSON（HTTP，秒级）
    ├── 拉取最新 prompts（GitHub）
    └── 读取用户 config.json
         │ JSON blob
         ▼
    Claude LLM（只做 remix，不联网）
         │
         ▼
    deliver.js → Telegram / stdout
```

**特点**：数据生成与用户消费完全解耦，用户端执行时间 < 2 分钟。

---

## 三、核心模块异同详解

### 3.1 数据源获取

| 方面 | 你的项目 | Follow Builders |
|------|---------|----------------|
| X/Twitter | **Nitter RSS**（第三方代理，不稳定，需预检） | **X API v2**（官方，稳定，需 Bearer Token） |
| 新闻媒体 | **19 个 RSS/Atom**（TechCrunch、MIT、ArXiv 等） | 无（非新闻媒体定向） |
| 播客 | 无 | **YouTube 字幕**（Supadata API，完整转录文本） |
| 博客 | 无（通过 RSS） | **HTML 直接爬取**（Anthropic/Claude Blog，无 RSS 支持） |
| 并发控制 | `asyncio.Semaphore(max_concurrent)` | 顺序执行 + 手动 300ms 延迟 |
| 失败处理 | 跳过失败源，记录日志 | 记录 non-fatal errors，继续执行 |

**你的项目痛点**：Nitter 实例不稳定，代码中有 `discover_nitter_instances` 和 `probe_x_feed_backend` 来动态探活。Follow Builders 用官方 API 彻底规避了这个问题。

---

### 3.2 去重机制

| 方面 | 你的项目 | Follow Builders |
|------|---------|----------------|
| 去重范围 | **单次运行内**（同批抓取的文章间去重） | **跨运行持久化**（state-feed.json 记录已见 ID） |
| 算法 | Jaccard 相似度（快速） + LLM 辅助（模糊边界） | 精确 ID/URL 匹配（无模糊） |
| 副作用 | LLM 去重消耗 Ollama 调用次数 | 零成本 |
| 状态持久化 | 无（每次重跑都重新去重） | 有（7天自动清理） |

**关键差异**：你的项目每次运行后不记忆"已处理过什么"，同一篇文章在第二天仍可能被抓到并处理。Follow Builders 的状态机制确保了**内容不重复推送**。

---

### 3.3 LLM 使用方式

| 使用场景 | 你的项目 | Follow Builders |
|---------|---------|----------------|
| 去重判断 | ✅ 用 LLM（模糊边界时） | ❌ 不用 |
| 内容分析/评分 | ✅ 用 LLM（每篇 Top N 文章） | ❌ 不用 |
| 标题翻译/润色 | ✅ 用 LLM（两个阶段） | ❌ 不用 |
| 内容 Remix/摘要 | ✅ 用 LLM（生成摘要） | ✅ 用 LLM（这是唯一职责） |
| 行业洞察生成 | ✅ 用 LLM（executive summary） | ❌ 不用 |
| **总计调用次数/次运行** | **~50-80 次**（Top 50 分析 + 润色 + 洞察） | **1 次**（整体 remix） |

**Follow Builders 的哲学**：`LLM 只做创意加工，不做数据处理`。你的项目大量用 LLM 做数据清洗工作，这是最慢的环节。

---

### 3.4 Prompt 管理

| 方面 | 你的项目 | Follow Builders |
|------|---------|----------------|
| 存储位置 | **Python 文件中的字符串常量**（`_ANALYZE_PROMPT`、`_INSIGHT_PROMPT` 等） | **独立 `.md` 文件**（`prompts/` 目录） |
| 修改方式 | 需要编辑 Python 代码，重新运行 | 直接编辑 `.md` 文件，下次运行自动生效 |
| 版本更新 | 随代码发布 | 支持三级优先级（用户自定义 > GitHub 最新 > 本地副本） |
| 多语言 | 中文 prompt，输出中文 | 支持 en/zh/bilingual，translate.md 专门处理翻译 |

---

### 3.5 文章选取与排序

| 方面 | 你的项目 | Follow Builders |
|------|---------|----------------|
| 选取机制 | **多维度打分算法**（quality×10 + source_priority×8 + AI_signal×4 + heat_index×3 + recency） | **无算法**（所有有内容的 builder 全部收录） |
| 去热门源偏差 | `max_per_source=2` 限制单源数量 | N/A |
| 中文内容特殊处理 | `china_watch` 单独分区（最多3篇） | N/A（英文为主） |
| "热度"指标 | `heat_index`（被多源报道增加热度） | 无 |

**你的项目更复杂**：因为需要从上百篇文章中筛选 10 篇，所以有精心设计的评分体系。Follow Builders 来源本身就是精选的 25 人，不需要筛选。

---

### 3.6 输出物对比

| 输出 | 你的项目 | Follow Builders |
|------|---------|----------------|
| 格式 | PDF（移动端优化）+ Obsidian Markdown | 纯文本（Markdown 风格） |
| 结构 | 导读洞察 + Top10 新闻卡片（含评分、情感、来源） + 中国观察 | BLOGS → X/TWITTER → PODCASTS 三段式 |
| 来源溯源 | 包含来源、发布时间、评分 | 每条内容必须附 URL（硬性规则） |
| 可读性 | 富文本 PDF，专业排版 | 手机屏幕友好的简洁文本 |

---

## 四、你的项目可以借鉴的 5 个设计

### 借鉴点 1：将 Prompt 从代码中抽离到 `.md` 文件

**现状**：`analyzer.py:188` 的 `_ANALYZE_PROMPT`、`reporter.py:339` 的 `_INSIGHT_PROMPT`、`refiner.py` 中的 prompt 全部硬编码在 Python 文件中。

**建议**：创建 `prompts/` 目录，每个 prompt 存为 `.md` 文件：
```
prompts/
  analyze.md        # 分析评分 prompt
  executive.md      # 行业洞察 prompt
  refine.md         # 润色 prompt
  dedup.md          # 去重判断 prompt
```

**好处**：
- 调 prompt 不需要重启服务，直接编辑文件
- 版本对比更直观（git diff 只看 .md）
- 为未来支持多语言 prompt 打基础

---

### 借鉴点 2：跨运行的持久化去重状态（state.json）

**现状**：`cleaner.py` 中的去重只在单次运行内有效。如果今天 `--skip-fetch` 复用昨天的数据，或者 ArXiv 论文在 3 天内持续被多个源转载，同一文章会被多次处理。

**建议**：参考 `state-feed.json` 模式，维护 `data/state.json`：
```json
{
  "seenUrls": {
    "https://openai.com/blog/xxx": 1742860000000
  },
  "seenTitleHashes": {
    "abc123": 1742860000000
  }
}
```
每次 Stage 1 抓取后，新文章与 state 对比，已见的直接跳过（不进入后续 LLM 分析）。7 天自动过期清理。

**好处**：LLM 分析调用次数大幅降低（不重复处理已见文章），跨天去重效果更好。

---

### 借鉴点 3：将 LLM 去重替换为纯算法去重

**现状**：`cleaner.py:112` 在 Jaccard 相似度处于模糊区间时调用 LLM 判断是否重复，这在处理大量文章时很慢。

**建议**：借鉴 Follow Builders 的做法，去重完全不用 LLM。可以将 Jaccard 阈值微调 + 增加标题 URL 域名比较，替代 LLM 去重：

```python
# 同一域名下的文章，Jaccard > 0.5 直接判重
# 不同域名，Jaccard > 0.7 才判重
# 彻底去掉 _llm_is_duplicate 调用
```

**好处**：Stage 2 清洗速度从分钟级降到秒级。

---

### 借鉴点 4：采用"生产-消费分离"架构解决 Nitter 不稳定问题

**现状**：Nitter 是第三方服务，随时可能失效。你的代码已经有 `discover_nitter_instances` 和 `probe_x_feed_backend` 来探活，但根本问题没解决。

**建议**：参考 Follow Builders 的 GitHub Actions 方案——

将 X/Twitter 数据抓取（需要 API key 或稳定访问）放到 GitHub Actions 或专用服务，生成 `feed-x.json` 推送到仓库（或对象存储）；本地 Pipeline 只拉取这个 JSON 文件，不再直接访问 Nitter。

这样即使 Nitter 挂了，只影响 GitHub Actions，本地流程不中断。

---

### 借鉴点 5：为每类内容设计专门的 Remix Prompt（而非通用摘要）

**现状**：你的 `_ANALYZE_PROMPT` 对所有文章用同一套 prompt（学术论文 ArXiv、行业新闻 TechCrunch、X 推文都一样对待）。

**建议**：参考 Follow Builders 的分类 prompt 策略：

| 内容类型 | 专用 prompt 要点 |
|---------|----------------|
| ArXiv 论文 | 翻译技术概念为通俗语言，提炼"这研究解决了什么问题" |
| 行业新闻 | 聚焦事件本身，提炼关键数字，避免夸张 |
| X/Twitter | 捕捉观点立场，区分原创 vs 转发，标注作者背景 |
| 产品发布 | 突出功能差异，与现有产品对比 |

现在 `_ANALYZE_PROMPT` 中已有部分规则，但拆分成独立文件后会更容易针对性调整。

---

## 五、不建议照搬的部分

### 不应照搬：Follow Builders 的无筛选模式

Follow Builders 能做到"25人全收录"，是因为来源本身已经是高度精选的。你的项目面对的是 19 个 RSS 源 × 每天 100+ 篇文章，必须有评分筛选逻辑。**你的多维评分体系（quality × source_priority × AI_signal × recency）是必要的，不应删除。**

### 不应照搬：GitHub Actions 公开 feed

Follow Builders 的 feed 是公开的（任何人都能访问）。你的 AI 新闻日报是个人项目，数据可能包含付费内容或有版权的 RSS 全文，不适合公开推送到 GitHub。如果借鉴生产-消费分离模式，建议使用私有存储（如本地 NAS、私有对象存储），而非公开 GitHub 仓库。

---

## 六、改造优先级建议

| 优先级 | 改造点 | 预期收益 | 难度 |
|--------|--------|---------|------|
| ⭐⭐⭐ 高 | Prompt 抽离到 `.md` 文件 | prompt 迭代效率提升 10x | 低 |
| ⭐⭐⭐ 高 | 跨运行去重 state.json | 减少 50%+ 的重复 LLM 调用 | 中 |
| ⭐⭐ 中 | 去掉 LLM 去重，纯算法实现 | Stage 2 速度提升 5-10x | 低 |
| ⭐⭐ 中 | 按文章类型分化 prompt | 摘要质量提升 | 中 |
| ⭐ 低 | X/Twitter 抓取解耦（生产分离） | 解决 Nitter 不稳定 | 高 |

---

## 七、总结

两个项目解决的是**同一领域（AI信息消费）的不同子问题**：

- **你的项目**：`广度优先` — 从海量源中精选最重要的 10 条新闻，重在筛选和排序
- **Follow Builders**：`深度优先` — 追踪特定人物的思想动态，重在内容质量和可读性

最值得借鉴的不是某个具体功能，而是 Follow Builders 的两个**设计哲学**：

1. **LLM 边界清晰**：LLM 只做人类擅长的判断（创意写作、翻译、洞察），不做机器可以做的事（过滤、去重、计数）。你的 LLM 调用次数可以减少 60% 以上，而输出质量不会降低。

2. **Prompt 是一等公民**：Prompt 应该像代码一样可以独立版本管理、独立修改、独立测试。把它从 Python 字符串里解放出来，是提升项目可维护性的最低成本改造。

---

*分析基于当前 main 分支代码，两项目实际功能以源码为准。*
