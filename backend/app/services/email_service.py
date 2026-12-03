import email
import io
import re
import smtplib
import ssl
from collections.abc import Callable
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    EmailChannel,
    EmailOutbox,
    Ticket,
    TicketAttachment,
    TicketComment,
    User,
)
from app.services.media_storage import MediaStorageService
from app.services.ticket_service import TicketService

TICKET_REF_RE = re.compile(r"\[((?:INC|SOL)-\d{4,})\]", re.IGNORECASE)


def default_smtp_factory(channel: EmailChannel) -> smtplib.SMTP:
    client = smtplib.SMTP(channel.smtp_host, channel.smtp_port, timeout=15)
    if channel.smtp_use_tls:
        ctx = ssl.create_default_context()
        client.starttls(context=ctx)
    client.login(channel.smtp_username, channel.smtp_password)
    return client


class EmailService:
    def __init__(
        self,
        db: Session,
        smtp_factory: Callable[[EmailChannel], Any] = default_smtp_factory,
    ) -> None:
        self.db = db
        self.smtp_factory = smtp_factory

    def dispatch_outbox(self) -> dict[str, int]:
        pending = list(
            self.db.scalars(select(EmailOutbox).where(EmailOutbox.status == "pending"))
        )
        sent = 0
        failed = 0
        for item in pending:
            channel = self.db.scalar(
                select(EmailChannel).where(
                    EmailChannel.is_active.is_(True),
                    (EmailChannel.catalog_id == item.catalog_id)
                    | (EmailChannel.catalog_id.is_(None)),
                )
            )
            if channel is None:
                continue
            msg = EmailMessage()
            msg["From"] = channel.from_address
            msg["To"] = ", ".join(item.to_addresses)
            msg["Subject"] = item.subject
            msg.set_content(item.body_text)

            try:
                smtp = self.smtp_factory(channel)
                try:
                    smtp.send_message(msg)
                finally:
                    smtp.quit()
                item.status = "sent"
                item.sent_at = datetime.now(timezone.utc)
                sent += 1
            except Exception as exc:
                item.status = "failed"
                item.error_message = str(exc)
                failed += 1
        self.db.flush()
        return {"sent": sent, "failed": failed}

    def process_raw_email(self, channel: EmailChannel, raw_bytes: bytes) -> dict[str, Any]:
        msg = email.message_from_bytes(raw_bytes)

        # Loop prevention
        auto_sub = (msg.get("Auto-Submitted") or "").lower()
        if auto_sub and auto_sub != "no":
            return {"action": "ignored_auto_reply"}
        if msg.get("X-Auto-Response-Suppress"):
            return {"action": "ignored_auto_reply"}

        _, sender_email = parseaddr(msg.get("From") or "")
        sender_email = sender_email.strip().lower()
        if not sender_email or sender_email == channel.from_address.lower():
            return {"action": "ignored_self_or_empty"}

        subject = (msg.get("Subject") or "Solicitud por correo").strip()

        # Extract plain text body + attachments
        body_parts: list[str] = []
        attachments: list[tuple[str, str, bytes]] = []
        if msg.is_multipart():
            for part in msg.walk():
                disp = str(part.get("Content-Disposition") or "")
                ctype = part.get_content_type()
                if "attachment" in disp.lower() or (
                    part.get_filename() and not ctype.startswith("text/plain")
                ):
                    payload = part.get_payload(decode=True) or b""
                    attachments.append(
                        (part.get_filename() or "adjunto.bin", ctype, payload)
                    )
                elif ctype == "text/plain" and "attachment" not in disp.lower():
                    payload = part.get_payload(decode=True) or b""
                    body_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
        else:
            payload = msg.get_payload(decode=True) or b""
            body_parts.append(payload.decode(msg.get_content_charset() or "utf-8", errors="replace"))

        body_text = "\n".join(body_parts).strip() or "(Sin cuerpo de texto)"

        # Find or create requester user
        requester = self.db.scalar(
            select(User).where((User.upn == sender_email) | (User.email == sender_email))
        )
        if requester is None:
            requester = User(
                username=sender_email.split("@")[0],
                upn=sender_email,
                email=sender_email,
                display_name=sender_email,
                auth_source="ldap",
            )
            self.db.add(requester)
            self.db.flush()

        ticket_svc = TicketService(self.db)
        storage = MediaStorageService(self.db)

        match = TICKET_REF_RE.search(subject)
        if match:
            ticket_num = match.group(1).upper()
            ticket = self.db.scalar(select(Ticket).where(Ticket.ticket_number == ticket_num))
            if ticket is not None:
                self.db.add(
                    TicketComment(
                        ticket_id=ticket.id,
                        author_id=requester.id,
                        body=body_text,
                        is_internal=False,
                    )
                )
                if ticket.status_code == "espera_usuario":
                    ticket_svc.transition_status(
                        ticket, target_status_code="en_progreso", actor=requester
                    )
                action = "comment_added"
            else:
                ticket = None
        else:
            ticket = None

        if ticket is None:
            if channel.catalog_id is None:
                return {"action": "no_target_catalog"}
            ticket = ticket_svc.create_ticket(
                catalog_id=channel.catalog_id,
                ticket_type="incidente",
                title=subject[:255],
                description=body_text,
                requester=requester,
            )
            action = "ticket_created"

        for fname, mime, data in attachments:
            media = storage.store_stream(
                io.BytesIO(data),
                filename=fname,
                mime_type=mime,
                catalog_id=ticket.catalog_id,
            )
            self.db.add(
                TicketAttachment(
                    ticket_id=ticket.id,
                    media_id=media.id,
                    uploaded_by_id=requester.id,
                )
            )

        self.db.flush()
        return {"action": action, "ticket_number": ticket.ticket_number, "ticket_id": str(ticket.id)}
