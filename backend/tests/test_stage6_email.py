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


class _FakeGraphMailClient:
    def __init__(self, messages: list[dict], *, fail_test: bool = False):
        self.messages = messages
        self.fail_test = fail_test
        self.marked_read: list[tuple[str, str]] = []

    def test_mailbox(self, mailbox: str, folder: str = "INBOX"):
        if self.fail_test:
            raise RuntimeError("Error obteniendo token OAuth2 de Entra ID (401 invalid_client)")
        return {
            "mailbox": mailbox,
            "folder": folder,
            "unread_count": len(self.messages),
            "total_count": 42,
        }

    def fetch_unread_messages(self, mailbox: str, folder: str = "INBOX", top: int = 25):
        return list(self.messages)

    def mark_as_read(self, mailbox: str, message_id: str):
        self.marked_read.append((mailbox, message_id))


def test_m365_graph_oauth2_test_connection_and_polling(db):
    client = TestClient(app)
    cat_id = uuid.UUID(
        client.post(
            "/api/v1/catalogs",
            json={"slug": "ti-m365", "name": "TI M365", "department_code": "TI"},
        ).json()["id"]
    )
    ParameterizationService(db).apply_recommended_statuses(cat_id)
    ParameterizationService(db).apply_recommended_priorities(cat_id)

    channel = EmailChannel(
        catalog_id=cat_id,
        name="SMTP Relay + M365 Graph",
        smtp_host="maysvmsmtp01.mayszl.mayszl.com",
        smtp_port=225,
        smtp_use_tls=False,
        smtp_username="",
        smtp_password="",
        from_address="hdesk1@mayszl.com",
        inbound_protocol="m365_graph",
        imap_folder="INBOX",
        oauth_tenant_id="11111111-2222-3333-4444-555555555555",
        oauth_client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        oauth_client_secret="super-secret-value",
        oauth_mailbox="hdesk1@mayszl.com",
    )
    db.add(channel)
    db.commit()

    fake_graph = _FakeGraphMailClient(
        messages=[
            {
                "id": "graph-msg-1",
                "sender_email": "ana.gomez@mayszl.com",
                "sender_name": "Ana Gomez",
                "subject": "Impresora piso 2 sin red",
                "body_text": "La impresora no imprime desde esta mañana.",
                "headers": {},
                "attachments": [
                    ("captura.png", "image/png", b"PNG-BYTES"),
                    ("malware.exe", "application/x-msdownload", b"MZ-BAD"),
                ],
            },
            {
                "id": "graph-msg-2",
                "sender_email": "hdesk1@mayszl.com",
                "sender_name": "HelpDesk",
                "subject": "Bucle propio",
                "body_text": "Debe ignorarse",
                "headers": {},
                "attachments": [],
            },
        ]
    )

    sent_msgs: list[EmailMessage] = []
    svc = EmailService(
        db,
        smtp_factory=lambda _ch: _FakeSmtp(sent_msgs),
        graph_client_factory=lambda _ch: fake_graph,
    )

    # 1) Connection test reports both SMTP & M365 Graph details
    test_res = svc.test_connection(channel)
    assert test_res["ok"] is True
    assert test_res["smtp"]["ok"] is True
    assert test_res["inbound"]["protocol"] == "m365_graph"
    assert test_res["inbound"]["ok"] is True
    assert test_res["inbound"]["details"]["unread_count"] == 2

    # 2) Poll M365 Graph: creates ticket with safe png, blocks .exe, ignores self-mail, marks read
    poll_res = svc.poll_inbound_channel(channel)
    db.commit()
    assert poll_res["protocol"] == "m365_graph"
    assert poll_res["processed"] == 2
    assert poll_res["results"][0]["action"] == "ticket_created"
    assert poll_res["results"][0]["ticket_number"] == "INC-0001"
    assert poll_res["results"][0]["attachments_saved"] == 1
    assert poll_res["results"][0]["attachments_skipped"] == 1
    assert poll_res["results"][1]["action"] == "ignored_self_or_empty"
    assert len(fake_graph.marked_read) == 2

    ticket = db.scalar(select(Ticket).where(Ticket.ticket_number == "INC-0001"))
    assert ticket is not None
    assert "malware.exe" in ticket.description
    assert db.query(TicketAttachment).count() == 1

    # 3) Reply via Graph API threads comment and resumes espera_usuario -> en_progreso
    tech = User(
        username="techm365",
        upn="techm365@mayszl.com",
        display_name="Tech M365",
        auth_source="local",
    )
    db.add(tech)
    db.flush()
    TicketService(db).transition_status(ticket, target_status_code="espera_usuario", actor=tech)
    db.commit()

    reply_graph = _FakeGraphMailClient(
        messages=[
            {
                "id": "graph-msg-3",
                "sender_email": "ana.gomez@mayszl.com",
                "sender_name": "Ana Gomez",
                "subject": "RE: [INC-0001] Impresora piso 2 sin red",
                "body_text": "Ya conecté el cable de red, favor revisar.",
                "headers": {},
                "attachments": [],
            }
        ]
    )
    svc_reply = EmailService(db, graph_client_factory=lambda _ch: reply_graph)
    res_reply = svc_reply.poll_inbound_channel(channel)
    db.commit()
    assert res_reply["results"][0]["action"] == "comment_added"
    db.refresh(ticket)
    assert ticket.status_code == "en_progreso"

    # 4) Failed Graph auth test returns ok=False clearly
    failing_svc = EmailService(
        db,
        smtp_factory=lambda _ch: _FakeSmtp(sent_msgs),
        graph_client_factory=lambda _ch: _FakeGraphMailClient([], fail_test=True),
    )
    fail_res = failing_svc.test_connection(channel)
    assert fail_res["ok"] is False
    assert fail_res["inbound"]["ok"] is False
    assert "OAuth2" in (fail_res["inbound"]["error"] or "")


