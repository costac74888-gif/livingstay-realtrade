"""Pure KST schedule policy. Importing this module cannot start a collector."""
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
SCHEDULE_DESCRIPTION = "한국시간 실거래 매일 02:00 · 기타 자료 요일별 주간 03:00 · 일요일 실패·보류 복구"
DAILY = ("transactions", "rural_hanok_trades")
WEEKLY = {
    0: ("building_registry", "title_info", "building_geocode"),
    1: ("building_permits",),
    2: ("lodging_source_review", "lodging_promotion"),
    3: ("brokers", "broker_geocode", "realty", "stores"),
    4: ("tourism_monthly", "rone_rental"),
    5: ("gocamping_web", "tourapi_photos"),
}
LABELS = {
    "daily": "실거래 매일 02:00",
    "weekly": "기타 자료 요일별 매주 03:00",
    "lodging_source_review": "숙박 원본·승인 확인",
    "tourapi_photos": "건물사진 누락 보완",
}
RETRYABLE = frozenset({"failed", "partial", "deferred", "waiting_quota", "cancelled", "stale"})
ALL_STAGES = tuple(dict.fromkeys(DAILY + tuple(s for group in WEEKLY.values() for s in group)))


def local_now(now=None):
    now = now or datetime.now(KST)
    if now.tzinfo is None:
        raise ValueError("timezone-aware datetime required")
    return now.astimezone(KST)


def parse_time(value):
    """New evidence is offset-aware; legacy collector times were UTC."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (dt.replace(tzinfo=ZoneInfo("UTC")) if dt.tzinfo is None else dt).astimezone(KST)
    except (ValueError, TypeError):
        return None


def progress_outcome(message):
    """Recognize explicit incomplete results across the entire child stream."""
    if (
        re.search(r"일일.{0,35}(?:도달|소진)", message)
        or re.search(r"429실패\s*[1-9][\d,]*", message)
        or any(word in message for word in (
            "waiting_quota", "provider_daily_cap", "quota_exhausted",
            "공유 API 일일 배정 소진", "HTTP 429", "429 Client Error",
        ))
    ):
        return "waiting_quota"
    if (
        "RTMS 조회 실패 (" in message
        or "실패큐 등록 (" in message
        or "조회 실패 (확인 완료로 저장하지 않음)" in message
        or re.search(r"(?:실패|오류)\s*[:=]?\s*[1-9][\d,]*\s*건", message)
    ):
        return "partial"
    return None


def scheduled_at(bundle, now=None):
    now = local_now(now)
    return now.replace(hour=2 if bundle == "daily" else 3, minute=0, second=0, microsecond=0)


def next_run(bundle, now=None, weekday=None):
    now = local_now(now)
    candidate = scheduled_at(bundle, now)
    if candidate <= now:
        candidate += timedelta(days=1)
    while weekday is not None and candidate.weekday() != weekday:
        candidate += timedelta(days=1)
    return candidate.isoformat()


def cadence(stage):
    if stage in DAILY:
        return "매일 02:00"
    for day, keys in WEEKLY.items():
        if stage in keys:
            return f"매주 {'월화수목금토일'[day]} 03:00"
    return "기존 수동·승인 정책 유지"


def selected_stages(bundle, now=None, previous=None):
    now = local_now(now)
    if bundle == "daily":
        return list(DAILY)
    if bundle != "weekly":
        raise ValueError("unknown bundle")
    if now.weekday() != 6:
        return list(WEEKLY[now.weekday()])
    # Sunday is not a second full scan, nor permission to retry unapproved data.
    return [key for key in ALL_STAGES
            if key not in DAILY and (previous or {}).get(key, {}).get("state") in RETRYABLE]


def monitoring_alerts(records, enabled_at, now=None):
    now = local_now(now)
    activated = parse_time(enabled_at)
    if activated is None:
        return []
    alerts = []
    for bundle in ("daily", "weekly"):
        due = scheduled_at(bundle, now)
        # Do not raise historical missed-run alerts on a newly enabled setup.
        if due < activated or now < due + timedelta(minutes=30):
            continue
        record = records.get(bundle) or {}
        started = parse_time(record.get("started_at"))
        if not started or started < due:
            alerts.append({"code": f"missing:{bundle}:{due.date()}",
                           "label": f"{LABELS[bundle]} 예약 시작이 30분 이상 지연됐습니다."})
    daily = records.get("daily") or {}
    success = parse_time(daily.get("last_success_at"))
    if now - (success or activated) > timedelta(hours=24):
        alerts.append({"code": f"trades_stale:{now.date()}",
                       "label": "필수 실거래 동기화가 24시간 넘게 성공하지 못했습니다."})
    return alerts
