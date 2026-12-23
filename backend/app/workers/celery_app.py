from celery import Celery
from celery.signals import worker_process_init

from app.config import get_settings

celery = Celery("smm", broker=get_settings().redis_url, include=["app.workers.tasks"])
celery.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 3600, "socket_connect_timeout": 3},
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
    timezone="UTC",
    beat_schedule_filename="/tmp/smm-celerybeat",
    beat_schedule={
        "publish-due": {"task": "app.workers.tasks.publish_due", "schedule": 60.0, "options": {"expires": 55}},
        "recover": {"task": "app.workers.tasks.recover", "schedule": 300.0, "options": {"expires": 290}},
        "metrics": {"task": "app.workers.tasks.refresh_all_metrics", "schedule": 3600.0},
        "clean-up": {"task": "app.workers.tasks.remove_expired", "schedule": 3600.0},
        "tokens": {"task": "app.workers.tasks.refresh_tokens", "schedule": 21600.0},
        "insights": {"task": "app.workers.tasks.refresh_all_insights", "schedule": 86400.0},
    },
)


@worker_process_init.connect
def _fresh_connections(**_):
    from app.db import engine

    engine.dispose(close=False)
