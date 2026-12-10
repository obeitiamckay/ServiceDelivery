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

    tz = ZoneInfo(schedule.timezone or "America/Panama")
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


def is_within_working_hours(dt: datetime, schedule: CatalogSchedule | None) -> bool:
    """Returns True if dt falls inside an enabled business-hours window (and not on a holiday)."""
    if schedule is None:
        return True
    tz = ZoneInfo(schedule.timezone or "America/Panama")
    local_dt = dt.astimezone(tz)
    cur_day = local_dt.date()
    for h in schedule.holidays or []:
        if isinstance(h, dict) and h.get("date"):
            try:
                if date.fromisoformat(str(h["date"])) == cur_day:
                    return False
            except ValueError:
                pass
    weekly: dict[str, Any] = schedule.weekly_hours or {}
    cfg = weekly.get(WEEKDAY_KEYS[cur_day.weekday()])
    if not isinstance(cfg, dict) or not cfg.get("enabled"):
        return False
    win_start = datetime.combine(cur_day, _parse_hhmm(cfg["start"]), tzinfo=tz)
    win_end = datetime.combine(cur_day, _parse_hhmm(cfg["end"]), tzinfo=tz)
    return win_start <= local_dt < win_end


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


def resolve_date_bounds(
    date_from: str | datetime | None,
    date_to: str | datetime | None,
    tz_name: str = "America/Panama",
) -> tuple[datetime | None, datetime | None]:
    """Resolves YYYY-MM-DD or ISO datetime bounds cleanly into the catalog/org timezone.

    Handles both plain local dates ('2026-12-09') and legacy full-day UTC strings
    ('2026-12-09T00:00:00Z' .. '2026-12-09T23:59:59Z') so a single day in America/Panama
    always evaluates as 1 working day (7.5h) instead of shifting to the prior evening.
    """
    tz = ZoneInfo(tz_name or "America/Panama")

    def _parse_one(val: str | datetime | None, *, is_end: bool) -> tuple[datetime | None, bool, date | None]:
        if val is None:
            return None, False, None
        if isinstance(val, datetime):
            dt = val if val.tzinfo else val.replace(tzinfo=tz)
            is_utc_boundary = (
                dt.utcoffset() == timedelta(0)
                and (
                    (not is_end and dt.hour == 0 and dt.minute == 0 and dt.second == 0)
                    or (is_end and dt.hour == 23 and dt.minute == 59 and dt.second == 59)
                )
            )
            return dt, is_utc_boundary, dt.date()
        raw = str(val).strip()
        if not raw:
            return None, False, None
        # Plain date YYYY-MM-DD -> local start/end of day in tz
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            d = date.fromisoformat(raw)
            boundary_time = time(23, 59, 59, 999999) if is_end else time(0, 0, 0)
            return datetime.combine(d, boundary_time, tzinfo=tz), False, d
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        is_utc_boundary = (
            dt.utcoffset() == timedelta(0)
            and (
                (not is_end and dt.hour == 0 and dt.minute == 0 and dt.second == 0)
                or (is_end and dt.hour == 23 and dt.minute == 59 and dt.second == 59)
            )
        )
        return dt, is_utc_boundary, dt.date()

    dt_from, from_is_utc_day, d_from = _parse_one(date_from, is_end=False)
    dt_to, to_is_utc_day, d_to = _parse_one(date_to, is_end=True)

    # Re-anchor legacy frontend UTC midnight/23:59:59 pairs into catalog local tz when tz != UTC
    if (tz_name or "").upper() != "UTC":
        if from_is_utc_day and to_is_utc_day and d_from is not None and d_to is not None:
            dt_from = datetime.combine(d_from, time(0, 0, 0), tzinfo=tz)
            dt_to = datetime.combine(d_to, time(23, 59, 59, 999999), tzinfo=tz)
        elif from_is_utc_day and dt_to is None and d_from is not None:
            dt_from = datetime.combine(d_from, time(0, 0, 0), tzinfo=tz)
        elif to_is_utc_day and dt_from is None and d_to is not None:
            dt_to = datetime.combine(d_to, time(23, 59, 59, 999999), tzinfo=tz)

    return dt_from, dt_to


def count_working_days(
    start_dt: datetime,
    end_dt: datetime,
    schedule: CatalogSchedule | None,
    *,
    default_timezone: str = "America/Panama",
) -> int:
    """Counts enabled working days (excluding holidays) between start_dt and end_dt inclusive."""
    if end_dt < start_dt:
        return 1
    tz = ZoneInfo((schedule.timezone if schedule and schedule.timezone else default_timezone))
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
