"""Periodic background worker executed every minute by systemd timer."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.logging import setup_logging
from app.db.models import CmdbOracleDbConfig, EmailChannel
from app.db.session import SessionLocal
from app.services.analytics_service import AnalyticsService
from app.services.cmdb_import_service import OracleCmdbService
from app.services.email_service import EmailService
from app.services.sla_engine import SlaEngine

logger = logging.getLogger("servicedelivery-worker")


def run_once() -> dict[str, int]:
    setup_logging("servicedelivery-worker", "servicedelivery-worker.jsonl")
    db = SessionLocal()
    try:
        sla_res = SlaEngine(db).evaluate_all()
        email_svc = EmailService(db)
        channels = list(
            db.scalars(
                select(EmailChannel).where(
                    EmailChannel.is_active.is_(True),
                    (EmailChannel.inbound_protocol == "m365_graph")
                    | (EmailChannel.imap_host.is_not(None)),
                )
            )
        )
        imap_processed = 0
        for ch in channels:
            try:
                res = email_svc.poll_inbound_channel(ch)
                imap_processed += res["processed"]
            except Exception:
                logger.exception(
                    "Error polling inbound email channel %s (%s)",
                    ch.name,
                    ch.inbound_protocol,
                    extra={"context": {"channel_id": str(ch.id)}},
                )

        outbox_res = email_svc.dispatch_outbox()
        reports_queued = AnalyticsService(db).run_scheduled_reports()

        # Scheduled read-only Oracle DB CMDB syncs
        oracle_synced = 0
        now_utc = datetime.now(timezone.utc)
        ora_configs = list(
            db.scalars(
                select(CmdbOracleDbConfig).where(
                    CmdbOracleDbConfig.is_active.is_(True),
                    CmdbOracleDbConfig.auto_sync_enabled.is_(True),
                )
            )
        )
        ora_svc = OracleCmdbService()
        for ocfg in ora_configs:
            interval = max(15, int(ocfg.sync_interval_minutes or 360))
            due = (
                ocfg.last_sync_at is None
                or (now_utc - ocfg.last_sync_at) >= timedelta(minutes=interval)
            )
            if not due:
                continue
            try:
                res_ora = ora_svc.sync_from_oracle(db, ocfg)
                oracle_synced += res_ora.get("created", 0) + res_ora.get("updated", 0)
            except Exception:
                logger.exception(
                    "Error syncing Oracle CMDB config %s",
                    ocfg.name,
                    extra={"context": {"config_id": str(ocfg.id)}},
                )

        db.commit()
        summary = {
            **sla_res,
            "imap_processed": imap_processed,
            "emails_sent": outbox_res["sent"],
            "reports_queued": reports_queued,
            "oracle_cmdb_synced": oracle_synced,
        }
        logger.info("Worker cycle completed", extra={"context": summary})
        return summary
    except Exception:
        logger.exception("Unhandled error in worker cycle")
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run_once()
