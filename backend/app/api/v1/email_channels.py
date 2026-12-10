import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_permission
from app.db.models import EmailChannel, Ticket, User
from app.db.session import get_db
from app.services.config_audit_service import ConfigAuditService
from app.services.email_service import EmailService
from app.services.ticket_service import InvalidTicketTransitionError, TicketService

router = APIRouter()


class EmailChannelCreate(BaseModel):
    catalog_id: uuid.UUID | None = None
    name: str = Field(min_length=2, max_length=120)
    smtp_host: str
    smtp_port: int = 587
    smtp_use_tls: bool = True
    smtp_username: str = ""
    smtp_password: str = ""
    from_address: str
    inbound_protocol: Literal["none", "imap", "m365_graph"] = "imap"
    imap_host: str | None = None
    imap_port: int = 993
    imap_use_ssl: bool = True
    imap_username: str | None = None
    imap_password: str | None = None
    imap_folder: str = "INBOX"
    oauth_tenant_id: str | None = None
    oauth_client_id: str | None = None
    oauth_client_secret: str | None = None
    oauth_mailbox: str | None = None


@router.get("/email/channels")
def list_email_channels(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(EmailChannel)))
    return [
        {
            "id": str(c.id),
            "catalog_id": str(c.catalog_id) if c.catalog_id else None,
            "name": c.name,
            "smtp_host": c.smtp_host,
            "from_address": c.from_address,
            "inbound_protocol": c.inbound_protocol,
            "oauth_mailbox": c.oauth_mailbox,
            "is_active": c.is_active,
        }
        for c in rows
    ]


@router.post("/email/channels", status_code=status.HTTP_201_CREATED)
def create_email_channel(
    payload: EmailChannelCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    channel = EmailChannel(**payload.model_dump())
    db.add(channel)
    db.flush()
    ConfigAuditService(db).record(
        section="email",
        entity_type="email_channel",
        entity_id=channel.id,
        catalog_id=channel.catalog_id,
        action="create",
        actor=current_user,
        after_value={
            "name": channel.name,
            "smtp_host": channel.smtp_host,
            "from_address": channel.from_address,
            "inbound_protocol": channel.inbound_protocol,
            "imap_host": channel.imap_host,
            "oauth_tenant_id": channel.oauth_tenant_id,
            "oauth_client_id": channel.oauth_client_id,
            "oauth_mailbox": channel.oauth_mailbox,
        },
        summary=f"Canal de correo '{channel.name}' creado",
    )
    db.commit()
    return {"id": str(channel.id), "name": channel.name}


@router.post("/email/outbox/dispatch")
def dispatch_outbox(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, int]:
    res = EmailService(db).dispatch_outbox()
    db.commit()
    return res


@router.post("/email/channels/{channel_id}/poll")
def poll_imap_channel(
    channel_id: uuid.UUID,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("system.admin")),
) -> dict[str, Any]:
    channel = db.scalar(select(EmailChannel).where(EmailChannel.id == channel_id))
    if channel is None:
        raise HTTPException(status_code=404, detail="Canal de correo no encontrado")
    res = EmailService(db).poll_imap_channel(channel)
    db.commit()
    return res


@router.post("/public/tickets/resolve/{resolution_token}")
def public_resolve_ticket(
    resolution_token: str,
    action: Literal["approve_close", "reject_not_resolved"] = Query(...),
    comment: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = db.scalar(select(Ticket).where(Ticket.resolution_token == resolution_token))
    if ticket is None:
        raise HTTPException(status_code=404, detail="Enlace de resolución inválido")
    requester = db.scalar(select(User).where(User.id == ticket.requester_id))
    if requester is None:
        raise HTTPException(status_code=404, detail="Solicitante no encontrado")

    svc = TicketService(db)
    try:
        updated = svc.end_user_resolution_action(
            ticket, actor=requester, action=action, comment_body=comment
        )
        db.commit()
    except InvalidTicketTransitionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "ticket_number": updated.ticket_number,
        "status_code": updated.status_code,
    }
