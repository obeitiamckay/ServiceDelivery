"""Periodic background worker executed every minute by systemd timer."""

import logging

from sqlalchemy import select

from app.db.models import EmailChannel
from app.db.session import SessionLocal
from app.services.analytics_service import AnalyticsService
from app.services.email_service import EmailService
from app.services.sla_engine import SlaEngine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("servicedelivery.worker")


def run_once() -> dict[str, int]:
    db = SessionLocal()
    try:
        sla_res = SlaEngine(db).evaluate_all()
        email_svc = EmailService(db)
        channels = list(
            db.scalars(
                select(EmailChannel).where(
                    EmailChannel.is_active.is_(True),
                    EmailChannel.imap_host.is_not(None),
                )
            )
        )
        imap_processed = 0
        for ch in channels:
            try:
                res = email_svc.poll_imap_channel(ch)
                imap_processed += res["processed"]
            except Exception as exc:
                logger.warning("Error polling IMAP channel %s: %s", ch.name, exc)

        outbox_res = email_svc.dispatch_outbox()
        reports_queued = AnalyticsService(db).run_scheduled_reports()
        db.commit()
        summary = {
            **sla_res,
            "imap_processed": imap_processed,
            "emails_sent": outbox_res["sent"],
            "reports_queued": reports_queued,
        }
        logger.info("Worker cycle completed: %s", summary)
        return summary
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run_once()
