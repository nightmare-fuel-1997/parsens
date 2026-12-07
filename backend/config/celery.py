"""Celery application for Parsense v1.0."""

import os

from celery import Celery
from celery.signals import task_failure

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

app = Celery("parsense")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@task_failure.connect
def _report_celery_task_failure(
    sender=None,
    task_id=None,
    exception=None,
    args=None,
    kwargs=None,
    **_extra,
):
    if exception is None:
        return
    try:
        from apps.monitoring.error_reporting import report_exception

        req = getattr(sender, "request", None)
        di = getattr(req, "delivery_info", None) or {}
        ctx = {
            "task_name": getattr(sender, "name", None) or str(sender),
            "task_id": task_id,
            "queue": di.get("routing_key") or di.get("exchange"),
            "retries": getattr(req, "retries", None),
            "hostname": getattr(req, "hostname", None),
            "args": args,
            "kwargs": kwargs,
        }
        report_exception(exception, source="celery", context=ctx, request_id=str(task_id or "-"))
    except Exception:
        pass
