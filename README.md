# AI 新闻早报 v2 — Ubuntu 部署版

每日自动抓取 AI 领域 RSS 和 X（Twitter）内容，经 LLM 三阶段分析润色后，生成移动端 PDF + Obsidian Markdown，通过邮件发送至收件人。

## 功能概览

- **39 个数据源**：17 个 RSS 源（中英文）+ 22 个 X 账号（通过 Nitter 或外部 X RSS 后端抓取）
- **五阶段 Pipeline**：抓取 → 清洗去重 → LLM 分析 → 精华润色 → PDF/Markdown 报告
- **双 LLM 模式**：本地 Ollama（macOS/有 GPU）或云端 API（DeepSeek，适合 Ubuntu 无 GPU）
- **报告更稳健**：主榜优先可信来源与 AI 强相关事件，自动区分“全球主榜 / 中国 AI 观察”
- **systemd 定时**：每天 07:00 自动运行，开机补跑，随机延迟避免并发

---

## 前置条件

| 工具 | 说明 |
|------|------|
| [uv](https://docs.astral.sh/uv/) | Python 包管理器，依赖自动安装，无需手动 pip |
| Pango（系统库） | WeasyPrint PDF 渲染依赖 |
| QQ/Foxmail 邮箱授权码 | 用于 SMTP 发信 |
| DeepSeek API Key（Ubuntu 推荐）| 或本地 Ollama + `qwen3.5:9b` |

```bash
# 安装 uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# 安装 Pango（WeasyPrint 系统依赖）
sudo apt install libpango-1.0-0 libpangoft2-1.0-0
```

---

## 快速开始

### 第一步：克隆项目

```bash
git clone <repo-url> ~/AINews-Ubuntu-
cd ~/AINews-Ubuntu-
```

### 第二步：配置环境变量

```bash
cp .env.example .env
nano .env
```

填写以下内容：

```env
# 邮件（必填）
EMAIL_SENDER=你的邮箱@foxmail.com
EMAIL_PASSWORD=你的SMTP授权码
EMAIL_RECIPIENT=收件邮箱@example.com

# LLM 后端（Ubuntu 无 GPU 推荐用 API 模式）
LLM_BACKEND=api
LLM_API_KEY=sk-xxxxxxxxxxxxxxxx
LLM_API_BASE_URL=https://api.deepseek.com/v1
LLM_API_MODEL=deepseek-chat

# 可选但推荐：把 X/Twitter 改走你自己的 RSSHub
# 同机 Ubuntu 部署时直接写本机地址即可
# X_RSS_BASE_URL=http://127.0.0.1:1200
# X_RSS_PATH_TEMPLATE=/twitter/user/{username}
# X_RSS_PROBE_USERNAME=OpenAI
```

> QQ/Foxmail 授权码：登录 → 设置 → 账户 → POP3/SMTP 服务 → 开启并生成授权码

### 第三步：测试运行

```bash
cd ~/AINews-Ubuntu-
/home/$USER/.local/bin/uv run main.py --days 1 --skip-email
```

首次运行会自动安装 Python 依赖（约 30 秒）。完整流程约 **20–35 分钟**。

---

## 方案 1：自建 RSSHub（推荐保住 X/Twitter 信号）

如果你的 Ubuntu 机器对公共 Nitter 镜像经常 timeout / 403，建议直接切到仓库内置的 RSSHub 方案。项目代码已经支持外部 X RSS 后端，你只需要：

1. 启动 `deploy/rsshub/` 里的 RSSHub
2. 在项目根目录 `.env` 里填写 `X_RSS_*`
3. 继续使用原来的 `uv run main.py ...` 或 `systemd` 定时任务

### 第一步：准备 RSSHub 容器配置

前提：Ubuntu 已安装 Docker Engine 和 Compose Plugin。

```bash
cd ~/AINews-Ubuntu-/deploy/rsshub
cp .env.example .env
nano .env
```

最少先填这一个：

```env
TWITTER_AUTH_TOKEN=你的_X_auth_token
```

如果你的 X 账号启用了额外验证，或只填 `TWITTER_AUTH_TOKEN` 后 RSSHub 仍报认证错误，再补：

```env
TWITTER_USERNAME=你的登录名
TWITTER_PASSWORD=你的登录密码
TWITTER_AUTHENTICATION_SECRET=你的_2FA_secret
```

### 第二步：启动 RSSHub

```bash
cd ~/AINews-Ubuntu-/deploy/rsshub
sudo docker compose up -d
sudo docker compose ps
curl -f http://127.0.0.1:1200/healthz
curl -f http://127.0.0.1:1200/twitter/user/OpenAI | head
```

如果上面最后一条能看到 XML / RSS 内容头部，说明 RSSHub 基本可用。

> 如果你已经把当前用户加入了 `docker` 组，可去掉命令前面的 `sudo`。
>
> 对“本机 Ubuntu + 仅本机访问 RSSHub”这个场景，`deploy/rsshub/docker-compose.yml` 里应保持：
>
> ```yaml
> LISTEN_INADDR_ANY: 1
> ```
>
> 同时端口映射依然绑定在 `127.0.0.1:1200`，这样宿主机可访问、外部机器不可直接访问。

### 第三步：把本项目切到外部 X RSS 后端

编辑项目根目录 `.env`：

```bash
nano ~/AINews-Ubuntu-/.env
```

加入这三项：

```env
X_RSS_BASE_URL=http://127.0.0.1:1200
X_RSS_PATH_TEMPLATE=/twitter/user/{username}
X_RSS_PROBE_USERNAME=OpenAI
```

如果你在 RSSHub 那边启用了 `ACCESS_KEY`，把路径模板改成带查询参数的版本：

```env
X_RSS_PATH_TEMPLATE=/twitter/user/{username}?key=你的_ACCESS_KEY
```

### 第四步：验证项目侧是否接通

```bash
cd ~/AINews-Ubuntu-
uv run main.py --days 1 --skip-email
```

日志里如果出现 “`X RSS 后端预检通过`”，就说明项目已经不再依赖公共 Nitter。

> `systemd` 不需要改单独的环境变量加载逻辑。因为本项目启动时会从工作目录自动读取项目根 `.env`，所以你原有的 `uv run main.py ...` 和 timer/service 命令可以保持不变。

---

## 当前部署纪要（2026-03-23）

以下状态已经在一台 Ubuntu 服务器上实测打通，可作为后续排障基线：

- Ubuntu 项目目录：`/home/jackiecloud/AINews-Ubuntu-`
- X/Twitter 已切换到本机 RSSHub：`http://127.0.0.1:1200`
- RSSHub 已通过 `TWITTER_AUTH_TOKEN` 成功抓到 `OpenAI` 时间线
- 项目根 `.env` 已启用：
  - `LLM_BACKEND=api`
  - `LLM_API_BASE_URL=https://api.deepseek.com/v1`
  - `LLM_API_MODEL=deepseek-chat`
  - `X_RSS_BASE_URL=http://127.0.0.1:1200`
- Stage 1 抓取已验证成功：日志出现 `X RSS 后端预检通过：external:http://127.0.0.1:1200`
- Ubuntu 上 Docker 已可用；若后续再次出现 `docker pull` 超时，优先检查 Docker daemon 代理配置
- `ai-daily.service` 实际已验证为：
  - `WorkingDirectory=/home/jackiecloud/AINews-Ubuntu-`
  - `ExecStart=/home/jackiecloud/.local/bin/uv run main.py --days 1`
  - `StandardOutput=append:/home/jackiecloud/AINews-Ubuntu-/logs/systemd.log`
- `ai-daily.timer` 实际已验证为 `active (waiting)`，并会在每天 `07:00` 到 `07:05` 之间自动触发一次

Ubuntu 机器上的两个 `.env` 文件职责不同：

- 项目根 `.env`：给新闻脚本本身使用，放邮件、LLM、`X_RSS_*`
- `deploy/rsshub/.env`：给 RSSHub 容器使用，放 `TWITTER_AUTH_TOKEN`

### 最终收尾 Checklist

如果你想快速确认“这一整套 Ubuntu 部署现在是不是已经收尾完成”，按下面顺序检查即可。

1. Mac 开发机推送最新模板与文档

```bash
cd "/Users/jackie_m/Documents/Obsidian_Local/10_Project_2026/05_AI新闻周报脚本_再开发/UPGithub-AI新闻TOP10推送ubuntu部署版"
git add README.md deploy/ai-daily.service deploy/rsshub/docker-compose.yml
git commit -m "Update Ubuntu deployment docs and templates"
git push origin main
```

2. Ubuntu 服务器拉取最新代码

```bash
cd /home/jackiecloud/AINews-Ubuntu-
git restore deploy/ai-daily.service
git pull --ff-only
```

`git restore deploy/ai-daily.service` 的作用：

- 把仓库里的模板文件恢复成 Git 当前版本
- 用来解决 `git pull` 时“本地修改将被覆盖”的冲突
- 它只影响仓库里的 `deploy/ai-daily.service`
- 不会改动真正生效的 `/etc/systemd/system/ai-daily.service`

3. 如需把仓库模板同步到真正生效的 systemd 配置

```bash
cd /home/jackiecloud/AINews-Ubuntu-
sudo cp deploy/ai-daily.service /etc/systemd/system/ai-daily.service
sudo sed -i 's/YOUR_USERNAME/jackiecloud/g' /etc/systemd/system/ai-daily.service
sudo systemctl daemon-reload
sudo systemctl restart ai-daily.timer
```

4. 检查 systemd / timer 是否正常

```bash
systemctl cat ai-daily.service
systemctl status ai-daily.timer --no-pager
systemctl list-timers ai-daily.timer --all --no-pager
```

期望看到：

- `WorkingDirectory=/home/jackiecloud/AINews-Ubuntu-`
- `ExecStart=/home/jackiecloud/.local/bin/uv run main.py --days 1`
- `StandardOutput=append:/home/jackiecloud/AINews-Ubuntu-/logs/systemd.log`
- `ai-daily.timer` 显示 `active (waiting)`
- 下一次触发在每天 `07:00` 到 `07:05`

5. 检查 RSSHub 是否正常

```bash
curl -f http://127.0.0.1:1200/healthz
curl -f http://127.0.0.1:1200/twitter/user/OpenAI | head
```

6. 检查项目配置是否正常

```bash
cd /home/jackiecloud/AINews-Ubuntu-
uv run main.py --dry-run | grep -E "llm_backend|api_base_url|api_model|x_rss_base_url"
```

期望至少看到：

```text
"llm_backend": "api"
"x_rss_base_url": "http://127.0.0.1:1200"
```

7. 手动验证一次全流程

```bash
cd /home/jackiecloud/AINews-Ubuntu-
uv run main.py --days 1 --skip-email
```

期望看到：

- `X RSS 后端预检通过`
- `润色完成，成功 ...`
- `PDF 生成成功`
- `===== 全流程完成 =====`

8. 单独测试发邮件

如果定时任务显示已经成功跑完，但你没有收到邮件，优先检查是不是 `.env` 里还保留了模板值，例如：

- `EMAIL_SENDER=your_email@qq.com`
- `EMAIL_RECIPIENT=recipient@example.com`

先确认当前邮件配置：

```bash
grep -E "^(EMAIL_SENDER|EMAIL_RECIPIENT)=" /home/jackiecloud/AINews-Ubuntu-/.env
grep "^EMAIL_PASSWORD=" /home/jackiecloud/AINews-Ubuntu-/.env | sed 's/=.*/=<hidden>/'
```

然后可单独测试一次发信，不必重跑整套日报：

```bash
cd /home/jackiecloud/AINews-Ubuntu-
uv run --with python-dotenv --with pydantic python - <<'PY'
from pathlib import Path
from src.config import load_config
from src.delivery.email_sender import send_report

cfg = load_config(Path("."))
pdfs = sorted(cfg.reports_dir.glob("AI新闻日报_TOP10移动版_*.pdf"), reverse=True)
print("latest_pdf:", pdfs[0] if pdfs else None)
print("send_result:", send_report(pdfs[0] if pdfs else None, cfg))
PY
```

期望看到：

- `邮件发送成功`
- `send_result: True`

如果这里成功，而收件箱仍没有看到邮件，请继续检查垃圾邮件、收件规则、企业邮箱拦截。

---

## Mac 与 Ubuntu 分工

推荐长期采用下面的工作方式，避免以后 `git pull` 覆盖本机手工修改：

- Mac 开发机：改代码、改 README、提交 Git、推送 GitHub
- Ubuntu 服务器：只负责 `git pull --ff-only`、启动容器、跑定时任务，不作为主要开发环境
- 能进入仓库版本控制的内容：Python 代码、README、`deploy/rsshub/docker-compose.yml`、`.env.example`
- 只留在本机、不要提交 GitHub 的内容：项目根 `.env`、`deploy/rsshub/.env`、Docker 代理配置、`/etc/systemd/system/ai-daily.service`

Mac 开发机标准流程：

```bash
git status
git add <files>
git commit -m "Your change summary"
git push origin main
```

Ubuntu 服务器标准流程：

```bash
cd /home/jackiecloud/AINews-Ubuntu-
git pull --ff-only
```

如果 Ubuntu 上 `git status` 显示仓库里某个模板文件被你手工改过，请先判断它是不是“只该存在于系统里”的文件。例如 `deploy/ai-daily.service` 只是模板，真正生效的是 `/etc/systemd/system/ai-daily.service`。

如果 `git pull` 被 `deploy/ai-daily.service` 这类模板文件的本地修改挡住，优先恢复模板，再拉远端：

```bash
cd /home/jackiecloud/AINews-Ubuntu-
git restore deploy/ai-daily.service
git pull --ff-only
```

然后如果你希望把仓库里的新模板同步到真正生效的 systemd 配置，再执行：

```bash
sudo cp deploy/ai-daily.service /etc/systemd/system/ai-daily.service
sudo sed -i 's/YOUR_USERNAME/jackiecloud/g' /etc/systemd/system/ai-daily.service
sudo systemctl daemon-reload
sudo systemctl restart ai-daily.timer
```

---

## 日常操作手册

### 1. Ubuntu 拉取最新代码

```bash
cd /home/jackiecloud/AINews-Ubuntu-
git pull --ff-only
```

如需确认这次更新是否碰到了 RSSHub 配置：

```bash
git diff HEAD@{1} HEAD -- deploy/rsshub/
```

- 没有输出：通常不需要重建 RSSHub
- 有输出：说明 `deploy/rsshub/` 变了，建议重建一次 RSSHub

如果 `git pull` 提示某个模板文件会被本地修改覆盖，例如：

- `deploy/ai-daily.service`
- `deploy/rsshub/docker-compose.yml`

先判断该文件是不是“仓库模板、系统另有实际生效副本”。若是模板文件，优先恢复模板再 pull：

```bash
git restore deploy/ai-daily.service
git pull --ff-only
```

不要对项目根 `.env`、`deploy/rsshub/.env` 这样本机专属配置使用 `git restore`，因为它们本来就不应被版本控制覆盖。

### 2. 检查 RSSHub 是否健康

```bash
curl -f http://127.0.0.1:1200/healthz
curl -f http://127.0.0.1:1200/twitter/user/OpenAI | head
```

- `healthz` 返回 `ok`：RSSHub 正常
- 第二条能看到 XML / RSS 头部：X 抓取链路正常

### 3. 何时需要重建 RSSHub

只有以下情况才需要：

- 你修改了 `deploy/rsshub/docker-compose.yml`
- 你修改了 `deploy/rsshub/.env`
- 你升级了 RSSHub 镜像
- `healthz` 检查失败

重建命令：

```bash
cd /home/jackiecloud/AINews-Ubuntu-/deploy/rsshub
sudo docker compose up -d --force-recreate
```

### 4. 手动跑一次日报脚本

```bash
cd /home/jackiecloud/AINews-Ubuntu-
uv run main.py --days 1 --skip-email
```

重点看两类日志：

- 如果出现 `X RSS 后端预检通过`，说明 X 已走 RSSHub
- 如果出现 `Cannot connect to host localhost:11434`，说明当前 LLM 仍在走 Ollama，需检查项目根 `.env` 中的 `LLM_BACKEND=api`

### 5. 快速检查当前配置是否生效

```bash
cd /home/jackiecloud/AINews-Ubuntu-
uv run main.py --dry-run | grep -E "llm_backend|api_base_url|api_model|x_rss_base_url|x_rss_path_template|x_rss_probe_username"
```

Ubuntu 当前期望至少看到：

```text
"llm_backend": "api"
"x_rss_base_url": "http://127.0.0.1:1200"
```

### 6. 查看 systemd 与项目日志

```bash
systemctl status ai-daily.timer --no-pager
systemctl list-timers ai-daily.timer --all --no-pager
journalctl -u ai-daily.service -n 80 --no-pager
journalctl -u ai-daily.service --since today --no-pager
journalctl -u ai-daily.service -f --no-pager
tail -f /home/jackiecloud/AINews-Ubuntu-/logs/main.log
```

判断标准：

- 如果最近日志尾部出现 `Deactivated successfully` 和 `Finished ai-daily.service`，说明这次运行成功
- 如果看到的是更早之前的 `status=209/STDOUT` 或 `status=2/INVALIDARGUMENT`，先别紧张，那通常只是旧失败记录；重点看最新几条

如需确认 systemd 当前真正生效的 service 内容，可执行：

```bash
systemctl cat ai-daily.service
```

你当前 Ubuntu 上期望看到的核心字段应类似：

```ini
WorkingDirectory=/home/jackiecloud/AINews-Ubuntu-
ExecStart=/home/jackiecloud/.local/bin/uv run main.py --days 1
StandardOutput=append:/home/jackiecloud/AINews-Ubuntu-/logs/systemd.log
```

### 7. 如果 Docker 又拉不动镜像

先确认 Docker 是否还带着代理环境变量：

```bash
sudo systemctl show --property=Environment docker --no-pager
```

如果没有看到 `HTTP_PROXY` / `HTTPS_PROXY`，检查机器本地的 Docker 代理配置文件：

```bash
/etc/systemd/system/docker.service.d/http-proxy.conf
```

这个文件是 Ubuntu 机器本地配置，不进 Git。

---

## 命令参数

```bash
uv run main.py                   # 完整流程，默认保留 7 天内新闻
uv run main.py --days 1          # 只保留当天发布的新闻（推荐日报场景）
uv run main.py --days 3          # 保留最近 3 天（适合偶尔漏跑补回）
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
# 只重新生成 PDF/Markdown（调整样式时用，分析数据已有）
uv run main.py --skip-fetch --skip-clean --skip-analyze --skip-refine --skip-email

# 重跑分析+润色+报告（清洗数据已有）
uv run main.py --skip-fetch --skip-clean --skip-email
```

---

## Ubuntu Systemd 定时部署

### 安装

```bash
cd ~/AINews-Ubuntu-

# 将 YOUR_USERNAME 替换为实际用户名
sed -i 's/YOUR_USERNAME/'"$USER"'/g' deploy/ai-daily.service

# 复制到 systemd 目录并启用
sudo cp deploy/ai-daily.service /etc/systemd/system/
sudo cp deploy/ai-daily.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ai-daily.timer
```

### 查看状态

```bash
# 查看 timer 下次触发时间
systemctl status ai-daily.timer --no-pager

# 更直观看下一次触发时间
systemctl list-timers ai-daily.timer --all --no-pager

# 查看上次运行日志
journalctl -u ai-daily.service -n 50 --no-pager

# 查看项目自身日志
tail -f ~/AINews-Ubuntu-/logs/main.log
```

Ubuntu 实战检查标准：

- `ai-daily.timer` 应显示 `active (waiting)`
- `Next` 应落在每天 `07:00` 到 `07:05` 之间
- 这 0-5 分钟浮动来自 `RandomizedDelaySec=300`

### 手动触发（测试用）

```bash
sudo systemctl start --no-block ai-daily.service
journalctl -u ai-daily.service -f --no-pager
```

> `ai-daily.service` 是 `Type=oneshot`。如果直接执行 `systemctl start ai-daily.service`，终端会一直等到整套流程跑完才返回，看起来像“卡住”，其实是正常现象。更推荐使用 `--no-block`。

### 修改抓取天数

```bash
# 修改 service 文件（默认 --days 1）
sudo sed -i 's/--days [0-9]*/--days 1/' /etc/systemd/system/ai-daily.service
sudo systemctl daemon-reload
```

### Timer 配置说明

| 配置项 | 值 | 说明 |
|--------|-----|------|
| `OnCalendar` | `*-*-* 07:00:00` | 每天 07:00 触发（服务器时区） |
| `Persistent` | `true` | 开机时若错过触发，立即补跑 |
| `RandomizedDelaySec` | `300` | 随机延迟 0–5 分钟，实际触发在 07:00–07:05 |

> **注意时区**：如服务器时区为 UTC，北京时间 07:00 对应 UTC 23:00（前一天）。
> 检查时区：`timedatectl`；修改时区：`sudo timedatectl set-timezone Asia/Shanghai`

### Service 路径注意事项

安装到 `/etc/systemd/system/ai-daily.service` 后，建议确认以下三项路径都指向同一个项目目录：

- `WorkingDirectory`
- `ExecStart`
- `StandardOutput`

例如 Ubuntu 当前项目目录是 `/home/jackiecloud/AINews-Ubuntu-`，则更一致的写法应类似：

```ini
WorkingDirectory=/home/jackiecloud/AINews-Ubuntu-
ExecStart=/home/jackiecloud/.local/bin/uv run main.py --days 1
StandardOutput=append:/home/jackiecloud/AINews-Ubuntu-/logs/systemd.log
```

如果 `StandardOutput` 仍指向旧目录（例如 `/home/jackiecloud/ai-daily/logs/systemd.log`），虽然有时仍能运行，但长期会让日志路径混乱，建议改回项目目录。

---

## LLM 模式配置

### 模式一：云端 API（Ubuntu 无 GPU 推荐）

`.env` 中设置：

```env
LLM_BACKEND=api
LLM_API_KEY=sk-xxxxxxxxxxxxxxxx
LLM_API_BASE_URL=https://api.deepseek.com/v1
LLM_API_MODEL=deepseek-chat
```

或通过 `config/settings.toml`：

```toml
[llm]
backend = "api"

[llm.api]
base_url = "https://api.deepseek.com/v1"
model = "deepseek-chat"
```

### 模式二：本地 Ollama（macOS / 有 GPU）

```bash
ollama pull qwen3.5:9b
```

`.env` 中不设置 `LLM_BACKEND`，或设为 `ollama`（默认值）。

| 模型 | 速度 | 说明 |
|------|------|------|
| `qwen3.5:9b`（推荐） | ~5s/篇 | 速度与质量均衡 |
| `qwen3.5:27b` | ~18s/篇 | 摘要质量更高 |

> Qwen3 系列默认开启 thinking 模式，本项目已自动关闭（`think: false`），无需手动设置。

---

## 流程说明

```
Stage 1   抓取     →  data/news_YYYYMMDD.json          （39 个源，600+ 篇原始文章）
Stage 2   清洗     →  data/cleaned_YYYYMMDD.json        （AI 过滤 + 时效过滤 + 去重，200-320 篇）
Stage 3   分析     →  data/analyzed_YYYYMMDD.json       （LLM 评分 + 中文摘要 + 中文标题翻译）
Stage 3.5 润色     →  analyzed_*.json 原地更新           （TOP15 三段式精华润色）
Stage 4   报告     →  reports/AI新闻日报_TOP10移动版_YYYYMMDD.pdf
                      reports/AI新闻日报_YYYYMMDD.md     （Obsidian 知识库格式，按实际入选条数展示）
Stage 5   发信     →  邮件附件发送至收件人
```

### 评分机制（两层架构）

```
启发式预评分（全量文章）
  ↓  按标题/摘要长度 + 23 个领域标签命中数 + AI 子领域匹配计算
  ↓  上限 55 分（与 LLM 层严格分离）
  ↓
LLM 深度分析（Top 50 篇）
  ↓  每篇输出：zh_title / concise_summary / sentiment / quality_score
  ↓  按 LLM 相对排名归一化到 [56, 100]
  ↓
最终报告只选 score > 55 的文章（即经过 LLM 分析的近期文章）
```

| 分值区间 | 含义 |
|---------|------|
| 0–55 | 启发式评分，不进入报告 |
| 56–65 | LLM 分析，普通行业动态 |
| 66–79 | 有具体数据支撑的重要更新 |
| 80–90 | 重大行业进展（发布、融资、突破） |
| 91–100 | 变革性事件（极少数） |

### 去重策略

1. **绝对包含**：标题长度 >20 且完全包含，直接判重
2. **Jaccard ≥ 0.6**：词集交并比判重
3. **Jaccard 0.4–0.6**：调用 LLM 语义判断是否同一事件

> 去重仅在**单次运行内**生效，无跨天记忆。使用 `--days 1` 可避免连续两天报告内容重叠。

---

## 配置文件说明

`config/settings.toml` 包含所有非机密参数：

```toml
[llm]
model = "qwen3.5:9b"       # 本地 Ollama 模型名
max_workers = 1            # 串行处理，避免 Ollama 队列超时
backend = "ollama"         # 本机保持 ollama；Ubuntu 改为 "api"

[fetch]
max_articles_per_source = 20   # 每个数据源最多抓取文章数
max_concurrent = 16            # 抓取并发数

[pipeline]
top_analyze_limit = 50     # LLM 深度分析文章数
top_refine_limit = 15      # 润色文章数
top_report_limit = 10      # PDF/Markdown 展示 TOP N
max_article_age_days = 7   # 默认时效窗口（可被 --days 参数覆盖）
```

机密参数（邮箱密码、API Key）只放在 `.env`，不进版本控制。

---

## 数据源（39 个）

### RSS 源（17 个）

| 来源 | 语言 |
|------|------|
| TechCrunch AI、Wired、MIT Technology Review AI、The Verge AI、VentureBeat AI | EN |
| ArXiv cs.AI、Google DeepMind Blog、OpenAI Blog、Google AI Blog | EN |
| Microsoft AI Blog、NVIDIA Blog、AWS Machine Learning Blog、Stanford AI Lab Blog | EN |
| 36kr、量子位、雷锋网、虎嗅科技 | ZH |

### X 账号（22 个，可通过 Nitter 或外部 X RSS 后端抓取）

Andrej Karpathy、Sam Altman、Greg Brockman、Yann LeCun、Andrew Ng、Fei-Fei Li、Demis Hassabis、OpenAI、Anthropic AI、Hugging Face 等 22 个账号

建议在 `config/x_sources.json` 中保留 `username` 字段。这样切换到外部 RSSHub 时，不必再依赖 `url` 里的 Nitter 域名结构。

**新增数据源：**

```json
// config/news_sources.json（RSS）
{"name": "来源名称", "url": "https://...", "type": "rss", "language": "zh"}

// config/x_sources.json（X 账号）
{"name": "用户名", "username": "用户名", "url": "https://nitter.net/用户名/rss", "type": "x_rss", "language": "zh"}
```

---

## 输出格式

### PDF

首页：**今日行业洞察**（LLM 生成，100–150 字宏观串联）

每张新闻卡片包含：
- 中文标题（润色版），点击跳转原文
- 单行元数据：发布日期 · 来源 · 情感趋势 · 质量评分
- 三段式摘要：**【核心突破】** **【关键细节】** **【深远影响】**
- 领域标签（23 标签词表精准匹配）

### Obsidian Markdown

输出至 `reports/AI新闻日报_YYYYMMDD.md`，支持 Dataview 跨日查询：

```dataview
TABLE date, score, source, keywords
FROM "reports"
WHERE score > 80
SORT date DESC
```

---

## 目录结构

```
├── main.py                    # 唯一入口（PEP 723，uv run 直接执行）
├── .env                       # 机密配置（不进 git）
├── .env.example               # 配置模板
├── deploy/
│   ├── ai-daily.service       # systemd service 文件
│   ├── ai-daily.timer         # systemd timer 文件
│   └── rsshub/                # RSSHub 最小部署模板
├── config/
│   ├── settings.toml          # 非机密参数
│   ├── news_sources.json      # 17 个 RSS 源
│   ├── x_sources.json         # 22 个 X 账号
│   └── nitter_instances.json  # Nitter 实例列表
├── src/
│   ├── models.py              # Pydantic v2 数据模型
│   ├── config.py              # 配置加载器（TOML + .env + 环境变量三层优先级）
│   ├── sources/               # 插件化数据源（新增来源只需 append 注册表）
│   ├── pipeline/              # 处理阶段（fetcher / cleaner / analyzer / refiner / reporter）
│   ├── llm/                   # Ollama 异步客户端 + API 路由
│   ├── delivery/              # SMTP 邮件发送
│   └── utils/                 # 文本清洗、URL 规范化、日期工具、日志工厂
├── tests/                     # 单元测试（pytest）
├── data/                      # 运行时数据（不进 git）
├── reports/                   # 生成的 PDF 和 Markdown（不进 git）
└── logs/                      # 运行日志（不进 git）
```

---

## 常见问题

**Q：Nitter 抓取为空？**
Nitter 实例可用性波动很大。项目启动时会先预检 `config/nitter_instances.json` 中的镜像，并自动跳过“返回 200 但不是 RSS”的假站点页面；如果当前机器一个实例都连不通，会整批跳过 X/Twitter 源，避免主流程长时间卡住。

**Q：我不想丢 X/Twitter 这个信号源怎么办？**
建议切到自建 RSS 后端，而不是继续依赖公共 Nitter。项目现已支持通过环境变量把 `x_sources.json` 中的账号直接改走外部 RSS 服务：

```env
X_RSS_BASE_URL=http://127.0.0.1:1200
X_RSS_PATH_TEMPLATE=/twitter/user/{username}
X_RSS_PROBE_USERNAME=OpenAI
```

同机 Ubuntu 最简单的做法是直接用仓库里的 `deploy/rsshub/` 启动本地 RSSHub。这样 `x_sources.json` 和 `main.py` 都不用改，定时任务也不用改；只要你的 RSSHub 或私有代理可用，项目会在启动时先做预检，再抓取对应账号。

**Q：PDF 中文乱码？**
Ubuntu 需安装中文字体：
```bash
sudo apt install fonts-noto-cjk
```

**Q：时区不对，定时触发时间偏移？**
```bash
timedatectl                            # 查看当前时区
sudo timedatectl set-timezone Asia/Shanghai  # 设为北京时间
```

**Q：如何查看上次运行是否成功？**
```bash
journalctl -u ai-daily.service --since today
```

**Q：定时任务显示跑了，但我没收到邮件怎么办？**
先不要怀疑 timer。优先检查：

1. `journalctl -u ai-daily.service --since today --no-pager`
2. `/home/jackiecloud/AINews-Ubuntu-/logs/main.log`
3. `/home/jackiecloud/AINews-Ubuntu-/logs/systemd.log`
4. 项目根 `.env` 中的 `EMAIL_SENDER` / `EMAIL_RECIPIENT` 是否还是模板值

如果报告文件已经生成，而日志里出现 `邮件发送失败`，通常问题只在 SMTP 配置；可按“单独测试发邮件”小节直接补测。
