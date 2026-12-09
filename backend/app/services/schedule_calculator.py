from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.db.models import CatalogSchedule

WEEKDAY_KEYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def compute_working_seconds(
    start_dt: datetime,
    end_dt: datetime,
    schedule: CatalogSchedule | None,
) -> int:
    """Computes exact working seconds between start_dt and end_dt using catalog schedule & holidays."""
    if end_dt <= start_dt:
        return 0
    if schedule is None:
        return int((end_dt - start_dt).total_seconds())

    tz = ZoneInfo(schedule.timezone or "America/Mexico_City")
    start_local = start_dt.astimezone(tz)
    end_local = end_dt.astimezone(tz)

    holiday_dates: set[date] = set()
    for h in schedule.holidays or []:
        if isinstance(h, dict) and h.get("date"):
            try:
                holiday_dates.add(date.fromisoformat(str(h["date"])))
            except ValueError:
                pass

    weekly: dict[str, Any] = schedule.weekly_hours or {}
    total_seconds = 0
    current_day = start_local.date()
    last_day = end_local.date()

    while current_day <= last_day:
        if current_day not in holiday_dates:
            day_key = WEEKDAY_KEYS[current_day.weekday()]
            cfg = weekly.get(day_key)
            if isinstance(cfg, dict) and cfg.get("enabled"):
                win_start = datetime.combine(current_day, _parse_hhmm(cfg["start"]), tzinfo=tz)
                win_end = datetime.combine(current_day, _parse_hhmm(cfg["end"]), tzinfo=tz)
                overlap_start = max(start_local, win_start)
                overlap_end = min(end_local, win_end)
                if overlap_end > overlap_start:
                    total_seconds += int((overlap_end - overlap_start).total_seconds())
        current_day += timedelta(days=1)

    return total_seconds


def compute_sla_seconds(
    start_dt: datetime,
    end_dt: datetime,
    schedule: CatalogSchedule | None,
    calendar_mode: str = "business_hours",
) -> int:
    """Computes elapsed SLA seconds respecting business_hours vs 24x7 calendar mode."""
    if end_dt <= start_dt:
        return 0
    if calendar_mode == "24x7":
        return max(0, int((end_dt - start_dt).total_seconds()))
    return compute_working_seconds(start_dt, end_dt, schedule)


def count_working_days(
    start_dt: datetime,
    end_dt: datetime,
    schedule: CatalogSchedule | None,
) -> int:
    """Counts enabled working days (excluding holidays) between start_dt and end_dt inclusive."""
    if end_dt < start_dt:
        return 1
    tz = ZoneInfo((schedule.timezone if schedule and schedule.timezone else "UTC"))
    start_day = start_dt.astimezone(tz).date()
    end_day = end_dt.astimezone(tz).date()

    holiday_dates: set[date] = set()
    if schedule is not None:
        for h in schedule.holidays or []:
            if isinstance(h, dict) and h.get("date"):
                try:
                    holiday_dates.add(date.fromisoformat(str(h["date"])))
                except ValueError:
                    pass

    weekly: dict[str, Any] = (schedule.weekly_hours or {}) if schedule is not None else {}
    working_days = 0
    current = start_day
    while current <= end_day:
        if current not in holiday_dates:
            if schedule is None or not weekly:
                if current.weekday() < 5:
                    working_days += 1
            else:
                cfg = weekly.get(WEEKDAY_KEYS[current.weekday()])
                if isinstance(cfg, dict) and cfg.get("enabled"):
                    working_days += 1
        current += timedelta(days=1)

    return max(1, working_days)
