#!/usr/bin/env bash
# ============================================================
# AI 新闻日报 — Ubuntu 一键部署脚本
# 用法：bash setup_ubuntu.sh
# ============================================================
set -euo pipefail

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[✅]${NC} $*"; }
warn() { echo -e "${YELLOW}[⚠️ ]${NC} $*"; }
fail() { echo -e "${RED}[❌]${NC} $*"; exit 1; }

echo ""
echo "════════════════════════════════════════"
echo "  AI 新闻日报 Ubuntu 部署脚本"
echo "════════════════════════════════════════"
echo ""

# ── 1. 系统依赖 ──────────────────────────────────────────────
echo "▶ 安装 WeasyPrint 系统依赖..."
sudo apt-get update -qq
sudo apt-get install -y -qq \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libgdk-pixbuf2.0-0 \
    libcairo2 \
    fonts-noto-cjk \
    fonts-noto-cjk-extra \
    2>/dev/null && ok "系统依赖安装完成" || fail "系统依赖安装失败"

# ── 2. uv ────────────────────────────────────────────────────
if command -v uv &>/dev/null || [ -f "$HOME/.local/bin/uv" ]; then
    ok "uv 已安装：$(uv --version 2>/dev/null || $HOME/.local/bin/uv --version)"
else
    echo "▶ 安装 uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
    ok "uv 安装完成：$(uv --version)"
fi

UV="$(command -v uv 2>/dev/null || echo "$HOME/.local/bin/uv")"

# ── 3. .env 配置 ──────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ -f ".env" ]; then
    warn ".env 文件已存在，跳过创建（如需重置请删除后重新运行）"
else
    cp .env.example .env
    echo ""
    warn "已创建 .env 文件，请编辑以下必填项后再运行脚本："
    echo ""
    echo "    nano $SCRIPT_DIR/.env"
    echo ""
    echo "  必填项："
    echo "    EMAIL_SENDER      你的 QQ/Foxmail 邮箱"
    echo "    EMAIL_PASSWORD    SMTP 授权码（非登录密码）"
    echo "    EMAIL_RECIPIENT   收件邮箱"
    echo "    LLM_API_KEY       DeepSeek API Key（platform.deepseek.com 获取）"
    echo ""
    echo "  填写完成后重新运行本脚本，或直接执行："
    echo "    $UV run main.py --dry-run"
    echo ""
    exit 0
fi

# ── 4. 验证 .env 中关键字段 ────────────────────────────────────
source .env 2>/dev/null || true
missing=()
[ -z "${EMAIL_SENDER:-}"    ] && missing+=("EMAIL_SENDER")
[ -z "${EMAIL_PASSWORD:-}"  ] && missing+=("EMAIL_PASSWORD")
[ -z "${EMAIL_RECIPIENT:-}" ] && missing+=("EMAIL_RECIPIENT")
[ -z "${LLM_API_KEY:-}"     ] && missing+=("LLM_API_KEY")

if [ ${#missing[@]} -gt 0 ]; then
    fail ".env 中以下字段未填写：${missing[*]}"
fi
ok ".env 配置验证通过"

# ── 5. 创建运行时目录 ──────────────────────────────────────────
mkdir -p data reports logs
ok "运行时目录已创建（data/ reports/ logs/）"

# ── 6. 冒烟测试 ───────────────────────────────────────────────
echo "▶ 运行 --dry-run 验证配置..."
$UV run main.py --dry-run && ok "--dry-run 通过，配置读取正常" || fail "--dry-run 失败，请检查 .env 和 settings.toml"

# ── 7. systemd 部署提示 ────────────────────────────────────────
echo ""
echo "════════════════════════════════════════"
ok "环境配置完成！"
echo "════════════════════════════════════════"
echo ""
echo "下一步：配置 systemd 定时任务（每天自动运行）"
echo ""
echo "  1. 编辑服务文件，将 YOUR_USERNAME 替换为你的用户名："
echo "     nano $SCRIPT_DIR/deploy/ai-daily.service"
echo ""
echo "  2. 安装 systemd 服务："
echo "     sudo cp $SCRIPT_DIR/deploy/ai-daily.service /etc/systemd/system/"
echo "     sudo cp $SCRIPT_DIR/deploy/ai-daily.timer   /etc/systemd/system/"
echo "     sudo systemctl daemon-reload"
echo "     sudo systemctl enable --now ai-daily.timer"
echo "     systemctl status ai-daily.timer"
echo ""
echo "  或先手动跑一次完整流程："
echo "     $UV run main.py --days 3"
echo ""
