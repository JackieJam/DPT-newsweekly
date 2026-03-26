# Follow Builders Skill — 运行逻辑分析报告

> 生成日期：2026-03-25
> 分析对象：`~/.claude/skills/follow-builders`

---

## 一、整体架构概览

Follow Builders 是一个"AI 行业构建者动态追踪"技能，核心理念是：**追踪真正在做事的 builder，而非转发信息的 influencer**。

整个系统分为三层：

```
┌─────────────────────────────────────────────────┐
│         Layer 1: 中央内容生成层 (GitHub Actions)   │
│  generate-feed.js → feed-x.json                 │
│                   → feed-podcasts.json           │
│                   → feed-blogs.json              │
│  每日 UTC 06:00 自动运行，结果推送至 GitHub 仓库     │
└─────────────────────────────┬───────────────────┘
                              │ HTTP 拉取（raw.githubusercontent.com）
┌─────────────────────────────▼───────────────────┐
│         Layer 2: 本地数据准备层                    │
│  prepare-digest.js                               │
│  - 拉取三个 feed JSON                            │
│  - 拉取最新 prompt 文件（GitHub > 用户自定义 > 本地）│
│  - 读取用户配置 ~/.follow-builders/config.json    │
│  - 输出一个完整 JSON blob 到 stdout               │
└─────────────────────────────┬───────────────────┘
                              │ JSON stdin
┌─────────────────────────────▼───────────────────┐
│         Layer 3: LLM 内容加工与投递层              │
│  Claude (LLM) 读取 JSON → 按 prompt 规则 remix   │
│  deliver.js → Telegram / Email / stdout          │
└─────────────────────────────────────────────────┘
```

**设计核心原则：LLM 只负责创意加工，不负责数据获取。** 所有联网操作都在 Node.js 脚本中完成，Claude 只读取已结构化的 JSON，然后输出自然语言。

---

## 二、数据来源（default-sources.json）

### X/Twitter 追踪账号（25 人）

覆盖 AI 领域的研究员、创始人、投资人和产品负责人：

| 类别 | 代表人物 |
|------|---------|
| AI 研究员 | Andrej Karpathy, Amanda Askell |
| 创始人/CEO | Sam Altman, Amjad Masad (Replit), Aaron Levie (Box), Guillermo Rauch (Vercel) |
| 投资人 | Garry Tan (YC), Matt Turck |
| 产品/工程 | Kevin Weil, Josh Woodward, Alex Albert |
| 社区 | Swyx, Dan Shipper, Zara Zhang |
| 官方账号 | Google Labs, Claude AI |

### Podcast 来源（5 个 YouTube 频道/播放列表）

- Latent Space
- Training Data
- No Priors
- Unsupervised Learning (Redpoint AI)
- Data Driven NYC

### Blog 来源（2 个）

- Anthropic Engineering (`anthropic.com/engineering`)
- Claude Blog (`claude.com/blog`)

---

## 三、中央内容生成层（generate-feed.js + GitHub Actions）

这是整个系统的**数据基础设施**，运行在 GitHub Actions 上，用户完全无需关心。

### 触发方式

- **自动**：每天 UTC 06:00 通过 cron 触发
- **手动**：支持 `workflow_dispatch`，可选 `all / tweets-only / podcasts-only / blogs-only`

### 三类数据的获取逻辑

#### 1. X/Twitter 推文（X API v2）

```
批量查询用户 ID（最多 100 个/次）
  → 逐用户拉取最近 24h 内的推文（排除转推和回复）
  → 每人最多保留 3 条新推文
  → 去重（比对 state-feed.json 中已见 tweet ID）
  → 写入 feed-x.json
```

- 使用 `X_BEARER_TOKEN` 鉴权
- 支持长推文（`note_tweet.text` 字段）
- 记录 likes / retweets / replies 数据

#### 2. Podcast（Supadata API + YouTube）

```
遍历所有 podcast 源（频道/播放列表）
  → 通过 Supadata API 获取最新视频列表
  → 检查前 2 条视频，跳过已见的
  → 过滤 72h 内发布的视频，按发布时间升序排列
  → 选取最旧的一个未见视频（确保按时间顺序逐一消费）
  → 调用 Supadata API 获取完整字幕/转录文本
  → 写入 feed-podcasts.json（每次最多 1 个 episode）
```

- 使用 `SUPADATA_API_KEY` 鉴权
- 72 小时回溯窗口，防止遗漏周末内容

#### 3. Blog（HTML 抓取）

```
对每个 blog 源：
  → 抓取 index 页面 HTML
  → 解析文章列表（Anthropic 用 Next.js __NEXT_DATA__，Claude Blog 用正则）
  → 过滤已见 URL + 72h 内发布 + 最多 3 篇
  → 逐篇抓取全文
  → Anthropic 文章：提取 Sanity CMS portable text
  → Claude Blog：提取 Webflow rich text 容器
  → 写入 feed-blogs.json
```

### 去重机制（state-feed.json）

- 维护三个 Map：`seenTweets`、`seenVideos`、`seenArticles`，key 为 ID/URL，value 为时间戳
- 每次运行后将新内容标记为已见，并 commit 到仓库
- 7 天自动过期清理，防止文件无限增长
- 保证同一内容在用户面前**只出现一次**

---

## 四、本地数据准备层（prepare-digest.js）

用户发出 `/ai` 指令或 cron 触发时，首先运行此脚本。

### 执行流程

```
1. 读取 ~/.follow-builders/config.json（语言、推送方式等）
2. 并行拉取三个 feed：
   - feed-x.json        (X 推文)
   - feed-podcasts.json (播客)
   - feed-blogs.json    (博客)
3. 加载 prompt 文件（三级优先级）：
   优先级 1：~/.follow-builders/prompts/<file>（用户自定义）
   优先级 2：GitHub 最新版本（自动获取最新改进）
   优先级 3：skill 目录本地副本（离线 fallback）
4. 组装完整 JSON blob 输出到 stdout
```

### 输出的 JSON 结构

```json
{
  "status": "ok",
  "generatedAt": "ISO8601时间戳",
  "config": { "language": "en/zh/bilingual", "delivery": {...} },
  "podcasts": [...],   // 最多1个episode，含完整transcript
  "x": [...],          // 有新推文的builder列表
  "blogs": [...],      // 新博客文章
  "stats": { "podcastEpisodes": 1, "xBuilders": 12, "totalTweets": 28, "blogPosts": 2 },
  "prompts": {
    "digest_intro": "...",
    "summarize_podcast": "...",
    "summarize_tweets": "...",
    "summarize_blogs": "...",
    "translate": "..."
  }
}
```

---

## 五、LLM 内容加工层（Claude）

这是 Claude 的工作范围，**严格限定为内容 remix，禁止任何联网行为**。

### 处理顺序

```
1. 读取 JSON 中的 config.language 决定输出语言
2. X/Twitter 部分（优先处理）：
   - 用 bio 字段确定作者身份（不猜测）
   - 按 summarize-tweets prompt 规则生成摘要
   - 每条推文必须附带 JSON 中的 url 字段
3. Podcast 部分：
   - 按 summarize-podcast prompt 规则生成 200-400 字 remix
   - 必须包含直接引语、核心观点、反直觉洞见
4. Blog 部分：
   - 按 summarize-blogs prompt 规则处理
5. 按 digest-intro 规则组装最终 digest：
   顺序：OFFICIAL BLOGS → X/TWITTER → PODCASTS
6. 语言处理：
   - en：全英文
   - zh：全中文翻译
   - bilingual：逐段英中交替（不是先英后中）
```

### 硬性规则（来自 prompt 约束）

- 无 URL = 不收录，宁缺毋滥
- 不虚构任何内容，不猜测作者观点
- 不在正文中写 `@handle`（Telegram 会识别为用户链接）
- 使用 `bio` 字段推断作者角色，不靠名字猜测职位

---

## 六、投递层（deliver.js）

支持三种投递方式：

| 方式 | 配置要求 | 说明 |
|------|---------|------|
| `stdout` | 无 | 直接在终端输出，默认方式 |
| `telegram` | `TELEGRAM_BOT_TOKEN` + `delivery.chatId` | 自动分割超过 4000 字符的消息 |
| `email` | `RESEND_API_KEY` + `delivery.email` | 通过 Resend API 发送 |

输入来源支持：`stdin` / `--message` flag / `--file` flag

---

## 七、调度机制

### OpenClaw 平台（持久化 Agent）

使用 `openclaw cron add` 创建定时任务，支持多 channel 精确投递：

```bash
openclaw cron add \
  --name "AI Builders Digest" \
  --cron "0 8 * * *" \
  --tz "Asia/Shanghai" \
  --session isolated \
  --channel telegram \
  --to "<chat_id>" \
  --exact
```

### 非持久化环境（Claude Code / Cursor）

- 有 Telegram/Email：用系统 `crontab` 调用 `prepare-digest.js | deliver.js`（绕过 LLM，发送原始 JSON）
- 无推送需求：纯按需模式，用户输入 `/ai` 触发

---

## 八、用户配置文件（~/.follow-builders/config.json）

```json
{
  "platform": "openclaw | other",
  "language": "en | zh | bilingual",
  "timezone": "Asia/Shanghai",
  "frequency": "daily | weekly",
  "deliveryTime": "08:00",
  "weeklyDay": "Monday",
  "delivery": {
    "method": "stdout | telegram | email",
    "chatId": "...",
    "email": "..."
  },
  "onboardingComplete": true
}
```

所有配置均可通过自然语言对话修改，无需手动编辑文件。

---

## 九、Prompt 定制机制

用户可以自定义任意 prompt，系统自动优先加载：

```bash
# 将 prompt 复制到用户目录后修改
~/.follow-builders/prompts/summarize-tweets.md    # 调整推文摘要风格
~/.follow-builders/prompts/summarize-podcast.md  # 调整播客摘要长度/风格
~/.follow-builders/prompts/digest-intro.md       # 调整整体格式
~/.follow-builders/prompts/translate.md          # 调整翻译风格
```

中央 GitHub 仓库的 prompt 更新不会覆盖用户自定义版本。

---

## 十、完整数据流图

```
GitHub Actions (每日 UTC 06:00)
    │
    ├── X API v2 ──────────────────────────────┐
    │                                          │
    ├── Supadata API (YouTube 字幕) ────────────┤
    │                                          ▼
    └── HTTP 抓取 (Anthropic/Claude Blog) → feed-*.json → 推送至 GitHub 仓库
                                                │
                                    (用户输入 /ai 或 cron 触发)
                                                │
                                         prepare-digest.js
                                         └── 拉取 feed-*.json
                                         └── 加载 prompts
                                         └── 读取 config.json
                                         └── 输出 JSON blob
                                                │
                                          Claude LLM
                                          └── 阅读 JSON
                                          └── 按 prompt remix
                                          └── 语言处理
                                          └── 输出 digest 文本
                                                │
                                           deliver.js
                                    ┌──────┴──────┐
                                 Telegram      Email      stdout
```

---

## 十一、设计亮点总结

| 设计决策 | 好处 |
|---------|------|
| 内容生成与用户交互分离（GitHub Actions vs 本地 Agent） | 用户不需要 API key；源码集中维护，用户自动获得更新 |
| LLM 只做 remix，不做联网 | 可预测、可复现；避免幻觉来源于错误的 URL 访问 |
| 三级 prompt 优先级 | 用户可个性化，同时受益于中央改进 |
| state-feed.json 去重机制 | 同一内容永不重复推送，保证信息新鲜度 |
| 最多 1 个 podcast/次，按时序消费 | 高产频道不会淹没用户，内容按时间顺序逐一展示 |
| 多平台投递支持 | 适配 OpenClaw / Claude Code / Cursor 等不同运行环境 |

---

*分析基于 `/Users/jackie_m/.claude/skills/follow-builders` 目录下的源代码，版本为 main 分支当前状态。*
