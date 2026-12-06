"""Mail for approved findings. Drafts an .eml in the outbox; sends over SMTP only when a host is set.

Mail goes to the role's team list (MAIL_QA_TESTER, …), never to an individual picked by the agent.
"""
from __future__ import annotations

import smtplib
from email.message import EmailMessage
from pathlib import Path


def draft_mail(settings, finding: dict, note: str = "") -> Path:
    to = settings.roles_mail.get(finding["audience"], settings.roles_mail["QA Lead"])
    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg["Subject"] = f"[QA Sentinel] {finding['severity'].upper()}: {finding['title']}"
    body = [f"{finding['detail']}", "", f"Suggested action: {finding['suggestion'] or '—'}",
            f"Target: {finding['target'] or '—'}"]
    if note:
        body += ["", f"Note from the QA lead: {note}"]
    body += ["", "This finding was approved by a QA lead in QA Sentinel. Fix it in Azure DevOps;",
             "the next agent run closes it automatically once it no longer reproduces."]
    msg.set_content("\n".join(body))
    settings.outbox.mkdir(parents=True, exist_ok=True)
    path = settings.outbox / f"finding-{finding['id']}.eml"
    path.write_bytes(bytes(msg))
    if settings.smtp_host:
        with smtplib.SMTP(settings.smtp_host) as s:
            s.send_message(msg)
    return path
