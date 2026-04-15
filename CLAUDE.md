# AI 新闻周报 v2 — Ubuntu 部署版

## 项目概述
每日自动抓取 AI 领域 RSS 和 X（Twitter）内容，经 LLM 三阶段分析润色后，生成移动端 PDF + Obsidian Markdown，通过邮件发送至收件人。

**核心功能：**
- 39 个数据源（17 RSS + 22 X账号）
- 五阶段 Pipeline：抓取 → 清洗去重 → LLM 分析 → 精华润色 → PDF/Markdown 报告  
- 双 LLM 模式：本地 Ollama（macOS/GPU）或云端 API（DeepSeek，Ubuntu 无 GPU）
- systemd 定时任务：每天 07:00 自动运行，开机补跑

## 技术栈
- **语言**: Python 3.11+
- **包管理**: uv（禁止手动 pip install）
- **依赖声明**: PEP 723 格式（在脚本顶部）
- **LLM**: Ollama（本地）或 DeepSeek API（云端）
- **PDF 生成**: WeasyPrint + Jinja2
- **邮件**: SMTP（QQ/Foxmail 授权码）
- **数据源**: RSS + X（通过 Nitter 或自建 RSSHub）
- **部署**: systemd（Ubuntu）、Docker Compose（RSSHub）

## 开发规范

### 代码结构
```
├── main.py                    # 唯一入口（PEP 723，uv run 直接执行）
├── config/                    # 配置文件
├── src/                       # 源代码
│   ├── models.py             # Pydantic v2 数据模型
│   ├── config.py             # 配置加载器
│   ├── sources/              # 插件化数据源
│   ├── pipeline/             # 处理阶段
│   ├── llm/                  # LLM 客户端
│   ├── delivery/             # SMTP 邮件
│   └── utils/                # 工具函数
├── deploy/                   # 部署文件
├── tests/                    # 单元测试
└── data/, reports/, logs/    # 运行时目录（不进 git）
```

### 依赖管理
- 所有 Python 脚本**必须**使用 PEP 723 格式声明依赖
- 执行脚本必须用 `uv run <script>.py`，禁止 `python <script>.py`
- 禁止手动创建虚拟环境（`python -m venv`）
- 禁止手动运行 `pip install`

**示例：**
```python
# /// script
# requires-python = ">=3.11"
# dependencies = ["pydantic>=2.0", "aiohttp", "feedparser"]
# ///
```

### 配置管理
- 机密配置（API Key、密码）放在 `.env`，**绝对不进版本控制**
- 非机密参数放在 `config/settings.toml`
- 环境变量优先级：`.env` > `settings.toml` > 系统环境变量

### 测试要求
- 使用 `pytest` 框架
- 覆盖率目标：80%+
- 测试驱动开发（TDD）流程：
  1. 写测试（RED）
  2. 运行测试（应失败）
  3. 写最小实现（GREEN）
  4. 运行测试（应通过）
  5. 重构（IMPROVE）

### Git 规范
- commit message 用英文，遵循 conventional commits
- 禁止提交 `.env`、`data/`、`reports/`、`logs/`、`__pycache__/`
- 禁止 force push 到 main 分支
- 提交前运行验证：`uv run pytest`、`uv run black src/`、`uv run ruff check src/`

### 安全规范
- 所有用户输入必须验证
- 使用参数化查询防止 SQL 注入
- 错误消息不得泄露敏感信息
- 所有 API 端点必须实施速率限制

## 部署流程

### Ubuntu 部署
1. 安装 uv：`curl -LsSf https://astral.sh/uv/install.sh | sh`
2. 安装 Pango：`sudo apt install libpango-1.0-0 libpangoft2-1.0-0`
3. 复制配置：`cp .env.example .env` 并填写
4. 启动 RSSHub（可选）：`cd deploy/rsshub && docker compose up -d`
5. 配置 systemd：修改 `deploy/ai-daily.service` 中的用户名路径
6. 启用定时任务：`sudo systemctl enable --now ai-daily.timer`

### 运行命令
```bash
# 完整流程（默认7天）
uv run main.py

# 日报模式（只保留当天）
uv run main.py --days 1

# 调试模式（不发邮件）
uv run main.py --skip-email

# 仅重新生成报告（已有分析数据）
uv run main.py --skip-fetch --skip-clean --skip-analyze --skip-refine --skip-email
```

### 系统监控
```bash
# 查看定时任务状态
systemctl status ai-daily.timer

# 查看运行日志
journalctl -u ai-daily.service --since today

# 查看项目日志
tail -f logs/main.log
```

## 数据流程
```
Stage 1: 抓取 → data/news_YYYYMMDD.json（39源，600+篇）
Stage 2: 清洗 → data/cleaned_YYYYMMDD.json（AI过滤+去重，200-320篇）
Stage 3: 分析 → data/analyzed_YYYYMMDD.json（LLM评分+摘要）
Stage 4: 润色 → analyzed_*.json 原地更新（TOP15精华润色）
Stage 5: 报告 → reports/AI新闻日报_TOP10移动版_YYYYMMDD.pdf
Stage 6: 发信 → 邮件附件发送
```

## 维护指南

### 新增数据源
1. RSS源：编辑 `config/news_sources.json`
2. X账号：编辑 `config/x_sources.json`
3. 系统自动识别新增源，无需修改代码

### 故障排查
1. **无邮件**：检查 `.env` 中的邮箱配置
2. **PDF乱码**：`sudo apt install fonts-noto-cjk`
3. **X抓取失败**：切换自建 RSSHub 或更新 Nitter 实例
4. **LLM超时**：检查网络或切换 API 模式
5. **定时任务不触发**：检查时区 `timedatectl set-timezone Asia/Shanghai`

### 版本升级
1. Mac 开发机：提交代码 → 推送 GitHub
2. Ubuntu 服务器：`git pull --ff-only`
3. 如需更新 systemd 配置：`sudo cp deploy/ai-daily.service /etc/systemd/system/`
4. 重启定时任务：`sudo systemctl restart ai-daily.timer`

## 设计原则
1. **可审计性**：所有操作有日志，决策可追溯
2. **风险可见**：异常必须暴露，不得隐藏
3. **配置外置**：代码与配置分离，环境相关配置不进代码
4. **失败优雅**：单点故障不影响整体流程
5. **可扩展性**：新增数据源无需修改核心代码