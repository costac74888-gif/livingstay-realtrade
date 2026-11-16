"""Gunicorn lifecycle hooks for the preloaded application."""


timeout = 120
workers = 2
preload_app = True


def worker_exit(server, worker):
    """인터프리터가 executor를 닫기 전에 통계 작업의 추가 예약을 막는다."""
    from app import stop_master_stats_worker

    stop_master_stats_worker()


def post_fork(server, worker):
    """Start each fork's private cache worker without blocking worker readiness."""
    from app import (
        start_admin_notification_email_worker,
        start_badge_waitlist_worker,
        start_master_stats_worker,
    )

    try:
        start_master_stats_worker()
        start_badge_waitlist_worker()
        start_admin_notification_email_worker()
        from app import start_onbid_scheduler, _start_detached_sync
        start_onbid_scheduler(_start_detached_sync, server.log)
        from app import start_survey_scheduler
        start_survey_scheduler(server.log)
        server.log.info("worker %s started on-demand master stats service", worker.pid)
    except Exception:
        # Starting the best-effort worker must not prevent the web worker from
        # serving the cold-start COUNT summary.
        server.log.exception(
            "worker %s could not start master stats service; continuing",
            worker.pid,
        )