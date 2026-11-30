# -*- coding: utf-8 -*-
"""邮件发送（标准库 smtplib，无第三方依赖）。

凭据只从环境变量读，不落仓库、不写日志：
  ALTERMATER_SMTP_HOST   默认 smtp.qiye.aliyun.com
  ALTERMATER_SMTP_PORT   默认 465（SSL）
  ALTERMATER_SMTP_USER   cs@meenova.cn
  ALTERMATER_SMTP_PASS   ******
  ALTERMATER_SMTP_FROM   默认 = USER
  ALTERMATER_ALERT_TO    告警收件人（默认 = USER）
"""

import os
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr

HOST = os.environ.get("ALTERMATER_SMTP_HOST", "smtp.qiye.aliyun.com")
PORT = int(os.environ.get("ALTERMATER_SMTP_PORT", "465"))
USER = os.environ.get("ALTERMATER_SMTP_USER", "")
PASS = os.environ.get("ALTERMATER_SMTP_PASS", "")
FROM = os.environ.get("ALTERMATER_SMTP_FROM") or USER
ALERT_TO = os.environ.get("ALTERMATER_ALERT_TO") or USER
NAME = "AlterMater"


def configured():
    return bool(HOST and USER and PASS)


def _send(to, subject, text, html=None):
    if not configured():
        raise RuntimeError("SMTP 未配置")
    msg = EmailMessage()
    msg["From"] = formataddr((NAME, FROM))
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(HOST, PORT, timeout=15, context=ctx) as s:
        s.login(USER, PASS)
        s.send_message(msg)


def send(to, subject, text, html=None):
    """同步发送；失败抛异常，调用方决定怎么处理。"""
    _send(to, subject, text, html)


def send_async(to, subject, text, html=None, on_done=None):
    """后台线程发送，不阻塞请求。"""
    def run():
        try:
            _send(to, subject, text, html)
            if on_done:
                on_done(None)
        except Exception as e:
            if on_done:
                on_done(e)
    threading.Thread(target=run, daemon=True).start()


def code_mail(code, purpose="register", minutes=10, locale="zh"):
    """验证码邮件内容。"""
    if locale.startswith("en"):
        subject = "Your AlterMater verification code"
        text = ("Your verification code is %s\n\nIt expires in %d minutes. "
                "If you didn't request this, ignore this email.\n\n— AlterMater"
                % (code, minutes))
        return subject, text, None
    subject = "AlterMater 验证码"
    text = ("你的验证码是 %s\n\n%d 分钟内有效。如果不是你本人操作，忽略此邮件即可。\n\n—— AlterMater"
            % (code, minutes))
    html = ("<div style=\"font:15px/1.7 -apple-system,'PingFang SC',sans-serif;color:#1d1d1f\">"
            "<p>你的验证码是</p>"
            "<p style=\"font-size:34px;letter-spacing:8px;font-weight:600;margin:12px 0\">%s</p>"
            "<p style=\"color:#6e6e73\">%d 分钟内有效。如果不是你本人操作，忽略此邮件即可。</p>"
            "<p style=\"color:#a1a1a6;font-size:12px;margin-top:24px\">AlterMater · 小屏</p></div>"
            % (code, minutes))
    return subject, text, html


def alert_mail(title, lines):
    subject = "[AlterMater] %s" % title
    text = "\n".join(lines) + "\n\n—— AlterMater 监控"
    html = ("<div style=\"font:14px/1.8 -apple-system,'PingFang SC',sans-serif;color:#1d1d1f\">"
            "<h3 style=\"margin:0 0 10px\">%s</h3>%s</div>"
            % (title, "".join("<p style=\"margin:4px 0\">%s</p>" % x for x in lines)))
    return subject, text, html
