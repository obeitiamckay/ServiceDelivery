import uuid
from email.message import EmailMessage

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.models import EmailChannel, EmailOutbox, Ticket, TicketAttachment, TicketComment, User
from app.db.session import SessionLocal
from app.main import app
from app.services.email_service import EmailService
from app.services.parameterization_service import ParameterizationService
from app.services.rbac_service import RbacService
from app.services.ticket_service import TicketService


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        session.execute(
            text(
                "TRUNCATE TABLE email_templates, email_channels, automation_rules, email_outbox, "
                "in_app_notifications, ticket_attachments, ticket_comments, tickets, ticket_sequences, "
                "ad_rooms, ad_computers, user_catalog_roles, ad_group_role_mappings, ad_domains, "
                "users, roles, wizard_progress, dynamic_fields, ticket_categories, "
                "ticket_priorities, ticket_statuses, catalog_schedules, "
                "lifecycle_audit_events, media_objects, service_catalogs, system_settings "
                "RESTART IDENTITY CASCADE"
            )
        )
        session.commit()
        yield session
    finally:
        session.rollback()
        session.close()


class _FakeSmtp:
    def __init__(self, sent_messages: list[EmailMessage]):
        self.sent_messages = sent_messages
        self.quit_called = False

    def send_message(self, msg: EmailMessage):
        self.sent_messages.append(msg)

    def quit(self):
        self.quit_called = True


def test_outbound_smtp_dispatch_and_inbound_email_threading(db):
    client = TestClient(app)
    cat = client.post(
        "/api/v1/catalogs",
        json={"slug": "ti", "name": "TI", "department_code": "TI"},
    ).json()
    cat_id = uuid.UUID(cat["id"])

    param = ParameterizationService(db)
    param.apply_recommended_statuses(cat_id)
    param.apply_recommended_priorities(cat_id)

    channel = EmailChannel(
        catalog_id=cat_id,
        name="Soporte TI Mail",
        smtp_host="smtp.empresa.com",
        smtp_port=587,
        smtp_use_tls=True,
        smtp_username="soporte@empresa.com",
        smtp_password="secret",
        from_address="soporte@empresa.com",
    )
    db.add(channel)
    db.flush()

    # 1) Outbound dispatch test
    db.add(
        EmailOutbox(
            catalog_id=cat_id,
            to_addresses=["supervisor@empresa.com"],
            subject="Alerta SLA",
            body_text="Seguimiento requerido",
            template_code="followup_trigger",
        )
    )
    db.commit()

    sent_msgs: list[EmailMessage] = []
    email_svc = EmailService(db, smtp_factory=lambda _ch: _FakeSmtp(sent_msgs))
    dispatch_res = email_svc.dispatch_outbox()
    db.commit()
    assert dispatch_res == {"sent": 1, "failed": 0}
    assert len(sent_msgs) == 1
    assert sent_msgs[0]["Subject"] == "Alerta SLA"

    # 2) Inbound email creates INC-0001 + stores attachment in PG17
    inbound = EmailMessage()
    inbound["From"] = "Juan Perez <jperez@empresa.com>"
    inbound["Subject"] = "No abre mi Outlook"
    inbound.set_content("Adjunto captura de pantalla del error.")
    inbound.add_attachment(
        b"PNG-FAKE-DATA", maintype="image", subtype="png", filename="error.png"
    )

    res_create = email_svc.process_raw_email(channel, inbound.as_bytes())
    db.commit()
    assert res_create["action"] == "ticket_created"
    assert res_create["ticket_number"] == "INC-0001"
    assert db.query(TicketAttachment).count() == 1

    # 3) Move ticket to espera_usuario, then reply by email -> resumes to en_progreso
    ticket = db.scalar(select(Ticket).where(Ticket.ticket_number == "INC-0001"))
    tech = User(
        username="tech1", upn="tech1@empresa.com", display_name="Tech 1", auth_source="local"
    )
    db.add(tech)
    db.flush()
    TicketService(db).transition_status(ticket, target_status_code="espera_usuario", actor=tech)
    db.commit()

    reply = EmailMessage()
    reply["From"] = "jperez@empresa.com"
    reply["Subject"] = "Re: [INC-0001] No abre mi Outlook"
    reply.set_content("Ya reinicié el equipo y sigue igual.")
    res_reply = email_svc.process_raw_email(channel, reply.as_bytes())
    db.commit()
    assert res_reply["action"] == "comment_added"
    db.refresh(ticket)
    assert ticket.status_code == "en_progreso"
    assert db.query(TicketComment).count() == 1

    # 4) Auto-reply loop prevention
    auto_reply = EmailMessage()
    auto_reply["From"] = "jperez@empresa.com"
    auto_reply["Subject"] = "Fuera de oficina"
    auto_reply["Auto-Submitted"] = "auto-replied"
    auto_reply.set_content("Estoy de vacaciones.")
    assert email_svc.process_raw_email(channel, auto_reply.as_bytes())["action"] == "ignored_auto_reply"

    # 5) Public resolution token link (Not Resolved -> En Progreso, Approve & Close -> Cerrado)
    TicketService(db).transition_status(ticket, target_status_code="resuelto", actor=tech)
    db.commit()

    r_reject = client.post(
        f"/api/v1/public/tickets/resolve/{ticket.resolution_token}?action=reject_not_resolved&comment=Aun%20falla"
    )
    assert r_reject.status_code == 200
    assert r_reject.json()["status_code"] == "en_progreso"
    db.refresh(ticket)

    TicketService(db).transition_status(ticket, target_status_code="resuelto", actor=tech)
    db.commit()
    r_approve = client.post(
        f"/api/v1/public/tickets/resolve/{ticket.resolution_token}?action=approve_close"
    )
    assert r_approve.status_code == 200
    assert r_approve.json()["status_code"] == "cerrado"


class _FakeImap:
    def __init__(self, raw_msg: bytes):
        self.raw_msg = raw_msg

    def select(self, _folder):
        return ("OK", [b"1"])

    def search(self, _charset, _criterion):
        return ("OK", [b"1"])

    def fetch(self, _num, _parts):
        return ("OK", [(b"1 (RFC822)", self.raw_msg)])

    def close(self):
        pass

    def logout(self):
        pass


def test_imap_polling_and_local_unauthenticated_smtp_relay(db):
    client = TestClient(app)
    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti-relay", "name": "TI Relay", "department_code": "TI"},
        ).json()["id"]
    )
    ParameterizationService(db).apply_recommended_statuses(cat_id)
    ParameterizationService(db).apply_recommended_priorities(cat_id)

    # Local SMTP relay (port 25, no TLS, no credentials) + Exchange/Google IMAP (port 993)
    channel = EmailChannel(
        catalog_id=cat_id,
        name="Relay Local + IMAP Nube",
        smtp_host="127.0.0.1",
        smtp_port=25,
        smtp_use_tls=False,
        smtp_username="",
        smtp_password="",
        from_address="servicedesk@empresa.local",
        imap_host="outlook.office365.com",
        imap_port=993,
        imap_use_ssl=True,
        imap_username="servicedesk@empresa.com",
        imap_password="app-password",
    )
    db.add(channel)
    db.commit()

    inbound = EmailMessage()
    inbound["From"] = "maria@empresa.com"
    inbound["Subject"] = "Solicitud desde Exchange IMAP"
    inbound.set_content("Necesito acceso a VPN.")

    email_svc = EmailService(db, imap_factory=lambda _ch: _FakeImap(inbound.as_bytes()))
    poll_res = email_svc.poll_imap_channel(channel)
    db.commit()

    assert poll_res["processed"] == 1
    assert poll_res["results"][0]["ticket_number"] == "INC-0001"

