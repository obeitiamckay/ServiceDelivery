import base64
import email
import html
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
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    EmailChannel,
    EmailOutbox,
    EmailTemplate,
    ServiceCatalog,
    SystemSetting,
    Ticket,
    TicketAttachment,
    TicketComment,
    User,
)
from app.services.media_storage import MediaStorageService
from app.services.ticket_service import TicketService

TICKET_REF_RE = re.compile(r"\[((?:INC|SOL)-\d{4,})\]", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")

_DEFAULT_ALLOWED_EXT = {
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "pdf",
    "txt",
    "csv",
    "doc",
    "docx",
    "xls",
    "xlsx",
    "log",
}
_DEFAULT_BLOCKED_EXT = {
    "exe",
    "bat",
    "cmd",
    "sh",
    "ps1",
    "msi",
    "dll",
    "vbs",
    "js",
    "jar",
    "scr",
    "com",
    "pif",
    "php",
    "html",
    "htm",
    "svg",
}
_BLOCKED_MIME_TYPES = {
    "application/x-msdownload",
    "application/x-executable",
    "application/x-sh",
    "application/x-bat",
    "text/javascript",
    "application/javascript",
    "image/svg+xml",
    "text/html",
    "application/x-httpd-php",
}

_GRAPH_WELL_KNOWN_FOLDERS = {
    "inbox": "Inbox",
    "bandeja de entrada": "Inbox",
    "drafts": "Drafts",
    "sentitems": "SentItems",
    "deleteditems": "DeletedItems",
    "junkemail": "JunkEmail",
    "archive": "Archive",
}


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


class M365GraphMailClient:
    """Microsoft 365 Exchange Online client using Microsoft Graph API (OAuth2 client_credentials)."""

    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        timeout: float = 20.0,
    ) -> None:
        self.tenant_id = (tenant_id or "").strip()
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.timeout = timeout
        self._access_token: str | None = None

    def _get_access_token(self) -> str:
        if self._access_token:
            return self._access_token
        if not self.tenant_id or not self.client_id or not self.client_secret:
            raise ValueError(
                "Faltan credenciales de Microsoft 365 OAuth2 (Tenant ID, Client ID y Client Secret)."
            )
        token_url = (
            f"https://login.microsoftonline.com/{quote(self.tenant_id, safe='')}/oauth2/v2.0/token"
        )
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                token_url,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "scope": "https://graph.microsoft.com/.default",
                    "grant_type": "client_credentials",
                },
            )
        if resp.status_code != 200:
            err_code = ""
            err_desc = ""
            try:
                body = resp.json()
                err_code = body.get("error", "")
                err_desc = body.get("error_description", "")
            except Exception:
                err_desc = resp.text[:300]
            short_desc = err_desc.split("\r\n")[0].split("\n")[0][:240]
            raise RuntimeError(
                f"Error obteniendo token OAuth2 de Entra ID ({resp.status_code} {err_code}): {short_desc}"
            )
        token = resp.json().get("access_token")
        if not token:
            raise RuntimeError("Microsoft Entra ID no devolvió access_token.")
        self._access_token = str(token)
        return self._access_token

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        hdrs = {
            "Authorization": f"Bearer {self._get_access_token()}",
            "Accept": "application/json",
        }
        if extra:
            hdrs.update(extra)
        return hdrs

    @staticmethod
    def _graph_error_message(resp: httpx.Response, context: str) -> str:
        code = ""
        msg = ""
        try:
            err = resp.json().get("error") or {}
            code = err.get("code", "")
            msg = err.get("message", "")
        except Exception:
            msg = resp.text[:240]
        if resp.status_code == 403:
            return (
                f"{context}: Acceso denegado por Microsoft Graph ({code or '403'}). "
                "Verifica que la app tenga el permiso de aplicación 'Mail.ReadWrite' "
                "con consentimiento de administrador otorgado (y si usas ApplicationAccessPolicy, "
                f"que incluya este buzón). Detalle: {msg}"
            )
        if resp.status_code == 404:
            return f"{context}: Buzón o carpeta no encontrados en Exchange Online ({code or '404'}): {msg}"
        return f"{context}: HTTP {resp.status_code} {code}: {msg}"

    def _resolve_folder_id(
        self, client: httpx.Client, mailbox_enc: str, folder: str
    ) -> str:
        raw = (folder or "INBOX").strip()
        wk = _GRAPH_WELL_KNOWN_FOLDERS.get(raw.lower())
        if wk:
            return wk
        # Look up custom folder by displayName
        url = (
            f"https://graph.microsoft.com/v1.0/users/{mailbox_enc}/mailFolders"
            f"?$filter=displayName eq '{raw.replace(chr(39), chr(39)*2)}'&$select=id,displayName"
        )
        resp = client.get(url, headers=self._headers())
        if resp.status_code == 200:
            items = resp.json().get("value") or []
            if items:
                return str(items[0]["id"])
        return quote(raw, safe="")

    def test_mailbox(self, mailbox: str, folder: str = "INBOX") -> dict[str, Any]:
        mb = (mailbox or "").strip()
        if not mb:
            raise ValueError("Debe indicar la dirección del buzón M365 (ej. hdesk1@mayszl.com).")
        mailbox_enc = quote(mb, safe="")
        with httpx.Client(timeout=self.timeout) as client:
            folder_id = self._resolve_folder_id(client, mailbox_enc, folder)
            url = (
                f"https://graph.microsoft.com/v1.0/users/{mailbox_enc}/mailFolders/{folder_id}"
                "?$select=id,displayName,unreadItemCount,totalItemCount"
            )
            resp = client.get(url, headers=self._headers())
            if resp.status_code != 200:
                raise RuntimeError(self._graph_error_message(resp, f"Prueba de buzón {mb}"))
            data = resp.json()
            return {
                "mailbox": mb,
                "folder": data.get("displayName") or folder,
                "unread_count": int(data.get("unreadItemCount") or 0),
                "total_count": int(data.get("totalItemCount") or 0),
            }

    def fetch_unread_messages(
        self, mailbox: str, folder: str = "INBOX", top: int = 25
    ) -> list[dict[str, Any]]:
        mb = (mailbox or "").strip()
        if not mb:
            raise ValueError("El canal M365 no tiene buzón configurado.")
        mailbox_enc = quote(mb, safe="")
        with httpx.Client(timeout=self.timeout) as client:
            folder_id = self._resolve_folder_id(client, mailbox_enc, folder)
            url = (
                f"https://graph.microsoft.com/v1.0/users/{mailbox_enc}/mailFolders/{folder_id}/messages"
                f"?$filter=isRead eq false&$orderby=receivedDateTime asc&$top={int(top)}"
                "&$select=id,subject,from,body,bodyPreview,hasAttachments,internetMessageHeaders,receivedDateTime"
            )
            resp = client.get(
                url,
                headers=self._headers({"Prefer": 'outlook.body-content-type="text"'}),
            )
            if resp.status_code != 200:
                raise RuntimeError(self._graph_error_message(resp, f"Lectura de buzón {mb}"))

            messages: list[dict[str, Any]] = []
            for item in resp.json().get("value") or []:
                msg_id = str(item.get("id") or "")
                from_obj = (item.get("from") or {}).get("emailAddress") or {}
                sender_email = str(from_obj.get("address") or "").strip().lower()
                sender_name = str(from_obj.get("name") or "").strip()
                subject = str(item.get("subject") or "Solicitud por correo").strip()

                body_obj = item.get("body") or {}
                raw_content = str(body_obj.get("content") or "")
                content_type = str(body_obj.get("contentType") or "text").lower()
                if content_type == "html":
                    body_text = html.unescape(_HTML_TAG_RE.sub(" ", raw_content))
                    body_text = re.sub(r"[ \t]+", " ", body_text)
                    body_text = re.sub(r"\n{3,}", "\n\n", body_text).strip()
                else:
                    body_text = raw_content.strip()
                if not body_text:
                    body_text = str(item.get("bodyPreview") or "").strip() or "(Sin cuerpo de texto)"

                hdr_map: dict[str, str] = {}
                for h in item.get("internetMessageHeaders") or []:
                    hname = str(h.get("name") or "").strip().lower()
                    if hname:
                        hdr_map[hname] = str(h.get("value") or "")

                attachments: list[tuple[str, str, bytes]] = []
                if item.get("hasAttachments") and msg_id:
                    att_url = (
                        f"https://graph.microsoft.com/v1.0/users/{mailbox_enc}/messages/{quote(msg_id, safe='')}/attachments"
                    )
                    att_resp = client.get(att_url, headers=self._headers())
                    if att_resp.status_code == 200:
                        for att in att_resp.json().get("value") or []:
                            odata_type = str(att.get("@odata.type") or "")
                            if odata_type == "#microsoft.graph.fileAttachment" and att.get("contentBytes"):
                                try:
                                    raw_bytes = base64.b64decode(att["contentBytes"])
                                except Exception:
                                    continue
                                attachments.append(
                                    (
                                        str(att.get("name") or "adjunto.bin"),
                                        str(att.get("contentType") or "application/octet-stream"),
                                        raw_bytes,
                                    )
                                )

                messages.append(
                    {
                        "id": msg_id,
                        "sender_email": sender_email,
                        "sender_name": sender_name,
                        "subject": subject,
                        "body_text": body_text,
                        "headers": hdr_map,
                        "attachments": attachments,
                    }
                )
            return messages

    def mark_as_read(self, mailbox: str, message_id: str) -> None:
        mb = (mailbox or "").strip()
        if not mb or not message_id:
            return
        mailbox_enc = quote(mb, safe="")
        url = (
            f"https://graph.microsoft.com/v1.0/users/{mailbox_enc}/messages/{quote(message_id, safe='')}"
        )
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.patch(
                url,
                headers=self._headers({"Content-Type": "application/json"}),
                json={"isRead": True},
            )
            if resp.status_code not in (200, 204):
                raise RuntimeError(self._graph_error_message(resp, f"Marcar leído {message_id}"))


def default_m365_graph_factory(channel: EmailChannel) -> M365GraphMailClient:
    return M365GraphMailClient(
        tenant_id=channel.oauth_tenant_id or "",
        client_id=channel.oauth_client_id or "",
        client_secret=channel.oauth_client_secret or "",
    )


class EmailService:
    def __init__(
        self,
        db: Session,
        smtp_factory: Callable[[EmailChannel], Any] = default_smtp_factory,
        imap_factory: Callable[[EmailChannel], Any] = default_imap_factory,
        graph_client_factory: Callable[[EmailChannel], Any] = default_m365_graph_factory,
    ) -> None:
        self.db = db
        self.smtp_factory = smtp_factory
        self.imap_factory = imap_factory
        self.graph_client_factory = graph_client_factory

    def _effective_inbound_protocol(self, channel: EmailChannel) -> str:
        proto = (getattr(channel, "inbound_protocol", None) or "").strip().lower()
        if proto in ("none", "imap", "m365_graph"):
            if proto == "imap" and not channel.imap_host and channel.oauth_tenant_id and channel.oauth_client_id:
                return "m365_graph"
            return proto
        if getattr(channel, "oauth_tenant_id", None) and getattr(channel, "oauth_client_id", None):
            return "m365_graph"
        if channel.imap_host:
            return "imap"
        return "none"

    def test_connection(self, channel: EmailChannel) -> dict[str, Any]:
        """Tests SMTP and configured inbound protocol (IMAP or Microsoft 365 Graph OAuth2)."""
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

        protocol = self._effective_inbound_protocol(channel)
        inbound_tested = False
        inbound_ok: bool | None = None
        inbound_error: str | None = None
        inbound_details: dict[str, Any] | None = None

        if protocol == "m365_graph":
            inbound_tested = True
            inbound_ok = False
            try:
                graph = self.graph_client_factory(channel)
                mailbox = (channel.oauth_mailbox or channel.from_address or "").strip()
                inbound_details = graph.test_mailbox(mailbox, channel.imap_folder or "INBOX")
                inbound_ok = True
            except Exception as exc:
                inbound_error = str(exc)
        elif protocol == "imap" and channel.imap_host:
            inbound_tested = True
            inbound_ok = False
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
                inbound_ok = True
            except Exception as exc:
                inbound_error = str(exc)

        overall_ok = smtp_ok and (inbound_ok is not False)
        return {
            "ok": overall_ok,
            "smtp": {"ok": smtp_ok, "error": smtp_error},
            "imap": {
                "tested": inbound_tested,
                "ok": inbound_ok,
                "error": inbound_error,
            },
            "inbound": {
                "protocol": protocol,
                "tested": inbound_tested,
                "ok": inbound_ok,
                "error": inbound_error,
                "details": inbound_details,
            },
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

    def _filter_inbound_attachments(
        self, attachments: list[tuple[str, str, bytes]]
    ) -> tuple[list[tuple[str, str, bytes]], list[str]]:
        """Enforces system_settings.attachment_policy on inbound email attachments."""
        if not attachments:
            return [], []
        sys_cfg = self.db.scalar(select(SystemSetting).where(SystemSetting.id == 1))
        policy = (sys_cfg.attachment_policy or {}) if sys_cfg else {}
        max_bytes = max(1, int(policy.get("max_file_mb", 10))) * 1024 * 1024
        allowed = {
            str(x).lower().lstrip(".")
            for x in policy.get("allowed_extensions", _DEFAULT_ALLOWED_EXT)
        }
        blocked = {
            str(x).lower().lstrip(".")
            for x in policy.get("blocked_extensions", _DEFAULT_BLOCKED_EXT)
        }

        safe_items: list[tuple[str, str, bytes]] = []
        skipped_notes: list[str] = []
        for fname, mime, data in attachments:
            clean_name = (fname or "adjunto.bin").strip()
            ext = clean_name.rsplit(".", 1)[-1].lower().strip() if "." in clean_name else ""
            norm_mime = (mime or "").split(";")[0].strip().lower()
            if not ext or ext in blocked or norm_mime in _BLOCKED_MIME_TYPES:
                skipped_notes.append(f"{clean_name} (tipo bloqueado por seguridad)")
                continue
            if allowed and ext not in allowed:
                skipped_notes.append(f"{clean_name} (extensión .{ext} no permitida)")
                continue
            if len(data) > max_bytes:
                skipped_notes.append(f"{clean_name} (excede límite de tamaño)")
                continue
            safe_items.append((clean_name, mime or "application/octet-stream", data))
        return safe_items, skipped_notes

    def process_parsed_email(
        self,
        channel: EmailChannel,
        *,
        sender_email: str,
        sender_name: str = "",
        subject: str = "",
        body_text: str = "",
        headers: dict[str, str] | None = None,
        attachments: list[tuple[str, str, bytes]] | None = None,
    ) -> dict[str, Any]:
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}

        # Loop prevention
        auto_sub = (hdrs.get("auto-submitted") or "").strip().lower()
        if auto_sub and auto_sub != "no":
            return {"action": "ignored_auto_reply"}
        if hdrs.get("x-auto-response-suppress"):
            return {"action": "ignored_auto_reply"}
        precedence = (hdrs.get("precedence") or "").strip().lower()
        if precedence in ("auto_reply", "junk"):
            return {"action": "ignored_auto_reply"}

        clean_sender = (sender_email or "").strip().lower()
        own_addresses = {
            (channel.from_address or "").strip().lower(),
            (getattr(channel, "oauth_mailbox", None) or "").strip().lower(),
        }
        own_addresses.discard("")
        if not clean_sender or clean_sender in own_addresses:
            return {"action": "ignored_self_or_empty"}

        clean_subject = (subject or "Solicitud por correo").strip()
        clean_body = (body_text or "").strip() or "(Sin cuerpo de texto)"

        safe_attachments, skipped_attachments = self._filter_inbound_attachments(attachments or [])
        if skipped_attachments:
            clean_body = (
                f"{clean_body}\n\n[Adjuntos omitidos por política de seguridad: "
                + ", ".join(skipped_attachments)
                + "]"
            )

        # Find or create requester user
        requester = self.db.scalar(
            select(User).where((User.upn == clean_sender) | (User.email == clean_sender))
        )
        if requester is None:
            requester = User(
                username=clean_sender.split("@")[0],
                upn=clean_sender,
                email=clean_sender,
                display_name=sender_name.strip() or clean_sender,
                auth_source="ldap",
            )
            self.db.add(requester)
            self.db.flush()

        ticket_svc = TicketService(self.db)
        storage = MediaStorageService(self.db)

        match = TICKET_REF_RE.search(clean_subject)
        if match:
            ticket_num = match.group(1).upper()
            ticket = self.db.scalar(select(Ticket).where(Ticket.ticket_number == ticket_num))
            if ticket is not None:
                self.db.add(
                    TicketComment(
                        ticket_id=ticket.id,
                        author_id=requester.id,
                        body=clean_body,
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
            target_catalog_id = channel.catalog_id
            if target_catalog_id is None:
                first_cat = self.db.scalar(
                    select(ServiceCatalog).where(ServiceCatalog.is_active.is_(True))
                )
                if first_cat is None:
                    return {"action": "no_target_catalog"}
                target_catalog_id = first_cat.id
            ticket = ticket_svc.create_ticket(
                catalog_id=target_catalog_id,
                ticket_type="incidente",
                title=clean_subject[:255],
                description=clean_body,
                requester=requester,
            )
            action = "ticket_created"

        for fname, mime, data in safe_attachments:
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
        return {
            "action": action,
            "ticket_number": ticket.ticket_number,
            "ticket_id": str(ticket.id),
            "attachments_saved": len(safe_attachments),
            "attachments_skipped": len(skipped_attachments),
        }

    def process_raw_email(self, channel: EmailChannel, raw_bytes: bytes) -> dict[str, Any]:
        msg = email.message_from_bytes(raw_bytes)
        headers = {k.lower(): str(v) for k, v in msg.items()}
        sender_name, sender_email = parseaddr(msg.get("From") or "")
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
                    body_parts.append(
                        payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    )
        else:
            payload = msg.get_payload(decode=True) or b""
            body_parts.append(
                payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
            )

        body_text = "\n".join(body_parts).strip() or "(Sin cuerpo de texto)"
        return self.process_parsed_email(
            channel,
            sender_email=sender_email,
            sender_name=sender_name,
            subject=subject,
            body_text=body_text,
            headers=headers,
            attachments=attachments,
        )

    def poll_m365_graph_channel(self, channel: EmailChannel) -> dict[str, Any]:
        mailbox = (channel.oauth_mailbox or channel.from_address or "").strip()
        graph = self.graph_client_factory(channel)
        messages = graph.fetch_unread_messages(mailbox, channel.imap_folder or "INBOX")
        processed = 0
        results: list[dict[str, Any]] = []
        for item in messages:
            res = self.process_parsed_email(
                channel,
                sender_email=item.get("sender_email", ""),
                sender_name=item.get("sender_name", ""),
                subject=item.get("subject", ""),
                body_text=item.get("body_text", ""),
                headers=item.get("headers") or {},
                attachments=item.get("attachments") or [],
            )
            if item.get("id"):
                graph.mark_as_read(mailbox, str(item["id"]))
            results.append(res)
            processed += 1
        channel.last_polled_at = datetime.now(timezone.utc)
        self.db.flush()
        return {"protocol": "m365_graph", "mailbox": mailbox, "processed": processed, "results": results}

    def poll_inbound_channel(self, channel: EmailChannel) -> dict[str, Any]:
        protocol = self._effective_inbound_protocol(channel)
        if protocol == "m365_graph":
            return self.poll_m365_graph_channel(channel)
        if protocol == "none" or not channel.imap_host:
            return {"protocol": "none", "processed": 0, "results": []}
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
        return {"protocol": "imap", "processed": processed, "results": results}

    def poll_imap_channel(self, channel: EmailChannel) -> dict[str, Any]:
        """Backward-compatible entry point that dispatches to IMAP or Microsoft 365 Graph."""
        return self.poll_inbound_channel(channel)
