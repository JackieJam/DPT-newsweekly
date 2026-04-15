"""
邮件发送 — QQ SMTP（SSL 465 / TLS 587）。

正文直接内嵌 HTML 报告（mobile_report.html.j2 渲染结果），
PDF 附件为可选备份。
"""

from __future__ import annotations

import smtplib
from datetime import datetime, timedelta
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from src.models import Config
from src.utils.logging import get_logger

logger = get_logger(__name__)


def send_report(
    html_body: str,
    cfg: Config,
    pdf_path: Path | None = None,
) -> bool:
    """发送邮件。

    - ``html_body``：报告 HTML 字符串，直接作为邮件正文（打开即读，无需跳转）。
    - ``pdf_path``：可选 PDF 附件路径；传 None 则不附加。
    """
    if not cfg.email_sender or not cfg.email_password or not cfg.email_recipient:
        logger.error("邮件配置不完整（EMAIL_SENDER / EMAIL_PASSWORD / EMAIL_RECIPIENT）")
        return False

    msg = MIMEMultipart()
    msg["From"] = cfg.email_sender
    msg["To"] = cfg.email_recipient
    _today = datetime.now()
    _week_start = _today - timedelta(days=6)
    msg["Subject"] = (
        f"AI新闻周报 - {_week_start.strftime('%Y年%m月%d日')} ~ {_today.strftime('%m月%d日')}"
    )

    # 正文：直接内嵌报告 HTML
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    # 可选 PDF 附件
    if pdf_path and pdf_path.exists():
        with open(pdf_path, "rb") as f:
            part = MIMEApplication(f.read(), Name=pdf_path.name)
        part["Content-Disposition"] = f'attachment; filename="{pdf_path.name}"'
        msg.attach(part)
        logger.info("添加 PDF 附件: %s", pdf_path.name)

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
