"""Send short emails with SMTP. Without SMTP settings they are printed in the terminal."""

import logging
import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

from backend.config import ROOT_DIR

logger = logging.getLogger(__name__)


def send_email(to: str, subject: str, text: str) -> None:
    load_dotenv(ROOT_DIR / ".env", override=True)
    host = os.getenv("SMTP_HOST", "").strip()
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    if not (host and user and password):
        # For local use only: the person running the server reads the code here.
        logger.warning("Email is not set up. Message for %s: %s | %s", to, subject, text)
        return
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM", "").strip() or user
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    try:
        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError):
        logger.exception("Could not send email")
