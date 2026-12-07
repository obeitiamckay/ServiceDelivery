import email
import imaplib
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
    EmailTemplate,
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
    if channel.smtp_username and channel.smtp_password:
        client.login(channel.smtp_username, channel.smtp_password)
    return client


def default_imap_factory(channel: EmailChannel) -> imaplib.IMAP4:
    if not channel.imap_host:
        raise ValueError("El canal no tiene imap_host configurado")
    client: imaplib.IMAP4
    if channel.imap_use_ssl:
        client = imaplib.IMAP4_SSL(channel.imap_host, channel.imap_port)
    else:
        client = imaplib.IMAP4(channel.imap_host, channel.imap_port)
    if channel.imap_username and channel.imap_password:
        client.login(channel.imap_username, channel.imap_password)
    return client


class EmailService:
    def __init__(
        self,
        db: Session,
        smtp_factory: Callable[[EmailChannel], Any] = default_smtp_factory,
        imap_factory: Callable[[EmailChannel], Any] = default_imap_factory,
    ) -> None:
        self.db = db
        self.smtp_factory = smtp_factory
        self.imap_factory = imap_factory

    def test_connection(self, channel: EmailChannel) -> dict[str, Any]:
        """Tests SMTP (and IMAP if configured) connectivity for a channel."""
        smtp_ok = False
        smtp_error: str | None = None
        try:
            smtp = self.smtp_factory(channel)
            try:
                if hasattr(smtp, "noop"):
                    smtp.noop()
            finally:
                smtp.quit()
            smtp_ok = True
        except Exception as exc:
            smtp_error = str(exc)

        imap_tested = bool(channel.imap_host)
        imap_ok: bool | None = None
        imap_error: str | None = None
        if imap_tested:
            imap_ok = False
            try:
                imap = self.imap_factory(channel)
                try:
                    imap.select(channel.imap_folder or "INBOX")
                finally:
                    try:
                        imap.close()
                    except Exception:
                        pass
                    imap.logout()
                imap_ok = True
            except Exception as exc:
                imap_error = str(exc)

        overall_ok = smtp_ok and (imap_ok is not False)
        return {
            "ok": overall_ok,
            "smtp": {"ok": smtp_ok, "error": smtp_error},
            "imap": {"tested": imap_tested, "ok": imap_ok, "error": imap_error},
        }

    def render_template(
        self,
        template_code: str,
        context: dict[str, Any],
        *,
        catalog_id: Any = None,
        fallback_subject: str = "",
        fallback_body: str = "",
    ) -> tuple[str, str]:
        """Renders an EmailTemplate from DB (catalog-specific first, then global), falling back safely."""
        tmpl = None
        if catalog_id is not None:
            tmpl = self.db.scalar(
                select(EmailTemplate).where(
                    EmailTemplate.catalog_id == catalog_id,
                    EmailTemplate.template_code == template_code,
                    EmailTemplate.is_active.is_(True),
                )
            )
        if tmpl is None:
            tmpl = self.db.scalar(
                select(EmailTemplate).where(
                    EmailTemplate.catalog_id.is_(None),
                    EmailTemplate.template_code == template_code,
                    EmailTemplate.is_active.is_(True),
                )
            )

        subject = tmpl.subject_template if tmpl else fallback_subject
        body = tmpl.body_template if tmpl else fallback_body
        for key, val in context.items():
            placeholder = "{{" + str(key) + "}}"
            sval = "" if val is None else str(val)
            subject = subject.replace(placeholder, sval)
            body = body.replace(placeholder, sval)
        return subject, body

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

    def poll_imap_channel(self, channel: EmailChannel) -> dict[str, Any]:
        imap = self.imap_factory(channel)
        processed = 0
        results: list[dict[str, Any]] = []
        try:
            imap.select(channel.imap_folder or "INBOX")
            status_code, data = imap.search(None, "UNSEEN")
            if status_code == "OK" and data and data[0]:
                for msg_num in data[0].split():
                    fetch_status, msg_data = imap.fetch(msg_num, "(RFC822)")
                    if fetch_status == "OK" and msg_data and isinstance(msg_data[0], tuple):
                        raw_bytes = msg_data[0][1]
                        results.append(self.process_raw_email(channel, raw_bytes))
                        processed += 1
            channel.last_polled_at = datetime.now(timezone.utc)
            self.db.flush()
        finally:
            try:
                imap.close()
            except Exception:
                pass
            imap.logout()
        return {"processed": processed, "results": results}
