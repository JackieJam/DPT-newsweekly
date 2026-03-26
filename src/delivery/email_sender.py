"""
邮件发送 — QQ SMTP（SSL 465 / TLS 587），附件为 PDF。
"""

from __future__ import annotations

import smtplib
from datetime import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from src.models import Config
from src.utils.logging import get_logger

logger = get_logger(__name__)


def _build_html_body(pdf_path: Path | None) -> str:
    now = datetime.now().strftime("%Y年%m月%d日 %H:%M:%S")
    pdf_info = f"<li>移动端PDF精华报告: {pdf_path.name} ({pdf_path.stat().st_size / 1024:.1f} KB)</li>" if pdf_path else ""
    return f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8">
<style>
body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
.container {{ max-width: 800px; margin: 0 auto; padding: 20px; }}
.header {{ background: #2563eb; color: white; padding: 20px; border-radius: 8px; text-align: center; }}
.stats {{ background: #e0e7ff; padding: 15px; border-radius: 8px; margin: 15px 0; }}
.footer {{ color: #64748b; font-size: 0.9em; margin-top: 30px; border-top: 1px solid #e5e7eb; padding-top: 15px; }}
</style>
</head><body>
<div class="container">
    <div class="header">
        <h1>📰 AI新闻日报 - 自动发送</h1>
        <p>{now}</p>
    </div>
    <div class="stats">
        <h3>📁 附件报告</h3>
        <ul>{pdf_info}</ul>
    </div>
    <div class="footer">
        <p>本邮件由 AI新闻日报 v2 自动化系统发送</p>
        <p>© 2026 AI新闻日报项目</p>
    </div>
</div>
</body></html>"""


def send_report(pdf_path: Path | None, cfg: Config) -> bool:
    """发送邮件，将 PDF 作为附件。"""
    if not cfg.email_sender or not cfg.email_password or not cfg.email_recipient:
        logger.error("邮件配置不完整（EMAIL_SENDER / EMAIL_PASSWORD / EMAIL_RECIPIENT）")
        return False

    msg = MIMEMultipart()
    msg["From"] = cfg.email_sender
    msg["To"] = cfg.email_recipient
    msg["Subject"] = f"AI新闻日报 - {datetime.now().strftime('%Y年%m月%d日')}"

    msg.attach(MIMEText(_build_html_body(pdf_path), "html", "utf-8"))

    if pdf_path and pdf_path.exists():
        with open(pdf_path, "rb") as f:
            part = MIMEApplication(f.read(), Name=pdf_path.name)
        part["Content-Disposition"] = f'attachment; filename="{pdf_path.name}"'
        msg.attach(part)
        logger.info("添加附件: %s", pdf_path.name)

    try:
        logger.info("连接 SMTP: %s:%s", cfg.smtp_server, cfg.smtp_port)
        if cfg.smtp_port == 587:
            with smtplib.SMTP(cfg.smtp_server, cfg.smtp_port) as server:
                server.starttls()
                server.login(cfg.email_sender, cfg.email_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP_SSL(cfg.smtp_server, cfg.smtp_port) as server:
                server.login(cfg.email_sender, cfg.email_password)
                server.send_message(msg)
        logger.info("邮件发送成功 → %s", cfg.email_recipient)
        return True
    except Exception as e:
        logger.error("邮件发送失败: %s", e)
        return False
