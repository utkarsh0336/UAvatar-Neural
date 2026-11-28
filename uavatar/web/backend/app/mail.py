"""Verified TLS mail delivery, with a local .eml outbox for development."""
import os
import smtplib
import ssl
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage

from app.core.config import get_settings
from app.core.errors import ApiError


def send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from or "UAvatar <no-reply@uavatar.local>", to, subject
    msg["Date"] = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    msg.set_content(body)
    if s.smtp_configured:
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=8) as connection:
                connection.starttls(context=ssl.create_default_context())
                connection.login(s.smtp_username, s.smtp_password)
                connection.send_message(msg)
        except (OSError, smtplib.SMTPException):
            raise ApiError(503, "MAIL_UNAVAILABLE", "Email delivery is temporarily unavailable.") from None
        return
    if s.secure_cookies:
        raise ApiError(503, "MAIL_UNAVAILABLE", "Email delivery is temporarily unavailable.")
    os.makedirs(s.mail_outbox_dir, exist_ok=True)
    path = os.path.join(s.mail_outbox_dir, f"{datetime.now():%Y%m%d-%H%M%S-%f}-{uuid.uuid4().hex[:8]}.eml")
    with open(path, "wb") as f:
        f.write(bytes(msg))
