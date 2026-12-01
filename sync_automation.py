#!/usr/bin/env python3
"""Approval-gated entry point for independent scheduled deployments.

Without --execute this only prints the plan, with no DB/network/process access.
Never import app.py: scheduler startup must not start web boot tasks or DDL.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import threading
from datetime import timedelta

from sync_calendar import (
    ALL_STAGES, DAILY, WEEKLY, LABELS, cadence, local_now, monitoring_alerts,
    next_run, parse_time, scheduled_at, selected_stages, progress_outcome,
)

PREFIX = "sync_automation:"
LOCKS = {"daily": 9_482_991, "weekly": 9_482_992, "monitor": 9_482_993}


def activation():
    raw = os.environ.get("SYNC_AUTOMATION_APPROVED_AT")
    approved = parse_time(raw)
    # Activation is not legacy evidence: require an explicit timezone.
    try:
        from datetime import datetime
        if datetime.fromisoformat(raw.replace("Z", "+00:00")).tzinfo is None:
            approved = None
    except (AttributeError, TypeError, ValueError):
        approved = None
    return bool(
        os.environ.get("SYNC_AUTOMATION_ENABLED") == "1"
        and approved and approved <= local_now()
        and os.environ.get("REPLIT_DEPLOYMENT") == "1"
    ), approved


def read_records(cur):
    cur.execute("SELECT key, value, updated_at FROM app_meta WHERE key LIKE %s",
                (PREFIX + "%",))
    result = {}
    for row in cur.fetchall():
        try:
            value = json.loads(row["value"])
            if isinstance(value, dict):
                result[row["key"][len(PREFIX):]] = {**value, "heartbeat_at": row["updated_at"].isoformat()}
        except (ValueError, TypeError):
            continue
    result["stages"] = {
        key.removeprefix("stage:"): value
        for key, value in result.items() if key.startswith("stage:")
    }
    cur.execute("""SELECT objid::bigint AS lock_id FROM pg_locks
        WHERE locktype='advisory' AND granted AND classid=0 AND objsubid=1
          AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
          AND objid::bigint = ANY(%s)""", (list(LOCKS.values()),))
    active = {int(row["lock_id"]) for row in cur.fetchall()}
    for bundle in ("daily", "weekly"):
        if bundle in result:
            result[bundle]["lock_active"] = LOCKS[bundle] in active
    for item in result["stages"].values():
        if item.get("state") != "running":
            continue
        owner = result.get(item.get("bundle")) or {}
        heartbeat = parse_time(item.get("heartbeat_at"))
        if (owner.get("lock_active") is False or not heartbeat
                or local_now() - heartbeat > timedelta(minutes=5)):
            item["state"] = "stale"
    return result


def save(cur, key, value):
    cur.execute("""INSERT INTO app_meta (key,value,updated_at) VALUES (%s,%s,NOW())
        ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value,updated_at=NOW()""",
                (PREFIX + key, json.dumps(value, ensure_ascii=False)))


def overview(records=None, now=None):
    now = local_now(now)
    records = records or {}
    enabled, approved = activation()
    bundles = []
    for bundle in ("daily", "weekly"):
        record = records.get(bundle) or {}
        heartbeat = parse_time(record.get("heartbeat_at"))
        state = record.get("state", "not_started")
        if state == "running" and (
            record.get("lock_active") is False
            or not heartbeat or now - heartbeat > timedelta(minutes=5)
        ):
            state = "stale"
        bundles.append({
            **record, "key": bundle, "label": LABELS[bundle], "state": state,
            "due_at": scheduled_at(bundle, now).isoformat(),
            "next_run_at": next_run(bundle, now),
            "selected": selected_stages(bundle, now, records.get("stages")),
        })
    return {
        "timezone": "Asia/Seoul", "enabled": enabled,
        "activation_state": "approved_configured" if enabled else "awaiting_approval",
        "approved_at": approved.isoformat() if approved else None,
        "monitor": records.get("monitor"), "bundles": bundles,
        "stages": [{**(records.get("stages") or {}).get(key, {}),
                    "key": key, "cadence": cadence(key),
                    "next_run_at": next_run(
                        "daily" if key in DAILY else "weekly", now,
                        next((day for day, keys in WEEKLY.items()
                              if key in keys), None),
                    )} for key in ALL_STAGES],
        "notice": "예약 설정과 실제 실행 증빙은 별개입니다. 주간 실행은 전국 전수 완료를 보장하지 않습니다.",
    }


def normalize_result(item, code):
    """A child exit code alone cannot establish successful collection."""
    text = "\n".join(item.get("output_tail") or []) + "\n" + str(item.get("error") or "")
    if any(marker in text for marker in ("blocked_unapproved_source", "승인되지 않은", '"state": "blocked"')):
        return "awaiting_approval"
    if item.get("quota_reached") or any(
        progress_outcome(line) == "waiting_quota" for line in text.splitlines()
    ) or any(marker in text for marker in (
        "waiting_quota", "provider_daily_cap", "HTTP 429", "429 Client Error",
        "일일한도 도달", "일일 한도 도달", "일일캡 도달", "daily cap",
    )):
        return "waiting_quota"
    if any(marker in text for marker in (
        '"state": "skipped"', '"state": "waiting_source"',
        "TOURISM_DATALAB_MONTHLY_MANIFEST_URL", "원본 URL이 설정되지",
    )):
        return "waiting_source"
    errors = re.findall(r"(?:실패|오류)\s*[:=]?\s*(\d+)\s*건", text)
    if code == 0 and (item.get("collection_errors") or any(int(count) for count in errors)):
        return "partial"
    state = item.get("state")
    if state in {"deferred", "cancelled", "stale", "waiting_quota", "partial"}:
        return state
    if code == 0 and state == "done":
        return "done"
    return "failed"


def transient_retry_allowed(key, item):
    # Collectors below checkpoint/UPSERT. Never replay a promotion or an uncertain
    # database write merely because a child exited unsuccessfully.
    if key not in {"transactions", "rural_hanok_trades", "building_registry",
                   "building_permits", "brokers", "realty", "stores", "gocamping_web"}:
        return False
    text = "\n".join(item.get("output_tail") or []) + str(item.get("error") or "")
    if any(word in text.lower() for word in ("commit", "rollback", "psycopg", "ssl", "sql")):
        return False
    return any(word in text for word in ("ConnectTimeout", "ReadTimeout", "ConnectionError", "Read timed out"))


def run_stage(key, scheduler, stop):
    if key == "lodging_source_review":
        return {"state": "waiting_source", "error":
                "숙박 원본은 기존 업로드·검증·승인 경로로 확보해야 합니다. 자동 다운로드 원본을 임의 생성하지 않습니다."}
    if key == "tourapi_photos":
        # TourAPI has no verified source-wide regular budget in quota_policy.
        # Do not spend a guessed allowance or invoke an uncapped bulk backfill.
        return {"state": "waiting_source", "error":
                "TourAPI 정기 할당량 확인 전 자동 사진 호출은 보류합니다. 기존 사진은 보존합니다."}
    last = {}
    for attempt in range(1, 4):
        if stop.is_set():
            return {**last, "state": "cancelled"}
        code = scheduler.run(
            selected_stage=key, status_key=scheduler.stage_status_key(key),
            source="scheduled", orchestrated=True,
        )
        child = scheduler._read_status(scheduler.stage_status_key(key)) or {}
        item = (child.get("stages") or {}).get(key) or {}
        state = normalize_result(item, code)
        last = {k: item.get(k) for k in (
            "started_at", "finished_at", "last_success_at", "before", "after",
            "changed", "collection_current", "collection_target", "error",
            "collection_errors", "quota_reached",
        )}
        last.update(state=state, attempts=attempt)
        if code == 2:
            return {**last, "state": "deferred", "error": "공유 API 또는 동일 수집 잠금을 사용 중입니다."}
        if state != "failed" or not transient_retry_allowed(key, item) or attempt == 3:
            return last
        if stop.wait(30 * (2 ** (attempt - 1))):
            return {**last, "state": "cancelled"}
    return last


def enqueue_alerts(cur, alerts, now):
    from admin_action_center import enqueue_immediate
    active_codes = [alert["code"] for alert in alerts]
    # Resolved alerts disappear from the action center, while delivery history stays.
    cur.execute("""UPDATE app_meta SET value=jsonb_set(value::jsonb,'{active}','false')::text
        WHERE key LIKE 'sync_automation_alert:%%' AND value::jsonb->>'code' <> ALL(%s)""",
                (active_codes,))
    for alert in alerts:
        identifier = int(hashlib.sha256(("sync-calendar:" + alert["code"]).encode()).hexdigest()[:12], 16)
        payload = {**alert, "id": identifier, "active": True, "created_at": now.isoformat()}
        cur.execute("""INSERT INTO app_meta (key,value,updated_at) VALUES (%s,%s,NOW())
            ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value,updated_at=NOW()""",
                    ("sync_automation_alert:" + alert["code"], json.dumps(payload, ensure_ascii=False)))
        enqueue_immediate(cur, "sync_failure", identifier, alert["label"])


def execute(bundle):
    enabled, approved = activation()
    if not enabled:
        raise RuntimeError("예약 활성화 승인과 게시 런타임 설정이 필요합니다. 아무 수집도 실행하지 않았습니다.")
    # Import after approval check. These imports perform no DDL or app startup.
    from db import get_conn
    import scheduled_sync as scheduler
    now = local_now()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s) AS acquired", (LOCKS[bundle],))
            if not cur.fetchone()["acquired"]:
                return 2
            stop = threading.Event()
            heartbeat = None
            try:
                records = read_records(cur)
                if bundle == "monitor":
                    enqueue_alerts(cur, monitoring_alerts(records, approved.isoformat(), now), now)
                    save(cur, "monitor", {"state": "done", "checked_at": now.isoformat(), "executor": "independent-scheduled"})
                    conn.commit()
                    return 0
                due = scheduled_at(bundle, now)
                if now < due or due < approved:
                    return 0
                previous = records.get(bundle) or {}
                # Claim exactly one regular run per KST date. A second invocation
                # does not replay even a failed run; Sunday handles weekly failures.
                if previous.get("scheduled_date") == now.date().isoformat():
                    return 0
                stages = dict(records.get("stages") or {})
                keys = selected_stages(bundle, now, stages)
                record = {
                    "run_id": secrets.token_hex(8), "scheduled_date": now.date().isoformat(),
                    "scheduled_at": due.isoformat(), "started_at": now.isoformat(),
                    "state": "running", "selected": keys, "current_stage": None,
                    "executor": "independent-scheduled", "source": "scheduled",
                    "last_success_at": previous.get("last_success_at"),
                }
                save(cur, bundle, record)
                conn.commit()

                def touch():
                    while not stop.wait(30):
                        try:
                            with get_conn() as hb_conn:
                                with hb_conn.cursor() as hb:
                                    hb.execute("""UPDATE app_meta SET updated_at=NOW() WHERE key=%s
                                        AND value::jsonb->>'run_id'=%s""",
                                               (PREFIX + bundle, record["run_id"]))
                                    if record.get("current_stage"):
                                        hb.execute("""UPDATE app_meta SET updated_at=NOW()
                                            WHERE key=%s AND value::jsonb->>'run_id'=%s
                                              AND value::jsonb->>'state'='running'""",
                                            (PREFIX + "stage:" + record["current_stage"], record["run_id"]))
                                hb_conn.commit()
                        except Exception:
                            # The retained advisory connection remains ownership;
                            # a heartbeat error must not authorize a second run.
                            pass

                heartbeat = threading.Thread(target=touch, daemon=True)
                heartbeat.start()
                for key in keys:
                    record["current_stage"] = key
                    save(cur, bundle, record)
                    old = stages.get(key) or {}
                    save(cur, "stage:" + key, {
                        **old, "state": "running", "started_at": local_now().isoformat(),
                        "run_id": record["run_id"], "bundle": bundle,
                    })
                    conn.commit()
                    result = run_stage(key, scheduler, stop)
                    if result["state"] != "done":
                        result["last_success_at"] = old.get("last_success_at")
                    else:
                        result["last_success_at"] = local_now().isoformat()
                    result.update(run_id=record["run_id"], bundle=bundle)
                    stages[key] = result
                    save(cur, "stage:" + key, result)
                    save(cur, bundle, record)
                    conn.commit()
                    if result["state"] == "cancelled":
                        break
                states = [stages.get(key, {}).get("state") for key in keys]
                record.update(
                    state="done" if all(s == "done" for s in states) else "partial",
                    finished_at=local_now().isoformat(), current_stage=None,
                    completed_stages=sum(s == "done" for s in states),
                    failed_stages=sum(s in {"failed", "cancelled", "stale"} for s in states),
                    held_stages=sum(s not in {"done", "failed", "cancelled", "stale"} for s in states),
                )
                if record["state"] == "done" and keys:
                    record["last_success_at"] = record["finished_at"]
                save(cur, bundle, record)
                conn.commit()
                return 0 if record["state"] == "done" else 1
            except Exception as exc:
                # Preserve a failed receipt, not a permanently running claim.
                # An uncertain child is never blindly restarted here.
                conn.rollback()
                if bundle != "monitor" and "record" in locals():
                    record.update(state="failed", finished_at=local_now().isoformat(),
                                  error=scheduler._redact(str(exc))[:500])
                    save(cur, bundle, record)
                    conn.commit()
                raise
            finally:
                stop.set()
                if heartbeat:
                    heartbeat.join(timeout=2)
                conn.rollback()
                cur.execute("SELECT pg_advisory_unlock(%s)", (LOCKS[bundle],))
                conn.commit()


def main():
    parser = argparse.ArgumentParser(description="실거래 일일·기타 주간 예약 실행기 (기본: 계획 출력만)")
    parser.add_argument("--bundle", choices=("daily", "weekly", "monitor"), required=True)
    parser.add_argument("--execute", action="store_true", help="별도 활성화 승인 설정이 있을 때만 실행")
    args = parser.parse_args()
    if not args.execute:
        print(json.dumps(overview(), ensure_ascii=False, indent=2))
        return 0
    return execute(args.bundle)


if __name__ == "__main__":
    raise SystemExit(main())
