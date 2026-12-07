"""Management command to preview or send a sample Agent-Ready Telegram error report."""

from __future__ import annotations

import traceback

from django.core.management.base import BaseCommand, CommandError

from apps.monitoring.error_reporting import (
    _extract_exception_info,
    _format_context_lines,
    _format_tehran_time,
    compute_fingerprint,
    format_telegram_html,
    get_error_reporting_config,
    send_telegram_message,
)


def _sample_crash_helper(slot_id: int, org_id: str) -> None:
    sample_payload = {"slot_id": slot_id, "metric": "temp", "value": 42.5}
    raise RuntimeError(f"Simulated error for slot={slot_id} org={org_id} payload={sample_payload}")


def _build_sample_payload(kind: str, cfg) -> dict:
    if kind == "frontend":
        return {
            "level": "ERROR",
            "source": "frontend",
            "service": "frontend",
            "env": cfg.env,
            "release": cfg.release,
            "fingerprint": compute_fingerprint("frontend", "react_error_boundary", "TypeError", "/slots/42"),
            "request_id": "req-demo-fe",
            "timestamp": _format_tehran_time(),
            "exc_type": "react_error_boundary: TypeError",
            "exc_msg": "Cannot read properties of undefined (reading 'latest')",
            "location": "/slots/42",
            "func": "at SlotDetailPage (SlotDetailPage.tsx:118:24)",
            "snippet": "",
            "context_text": _format_context_lines(
                {
                    "kind": "react_error_boundary",
                    "route": "/slots/42",
                    "viewport": "1440x900",
                    "breadcrumbs": [
                        {"type": "api", "detail": "GET /slots/42/ -> 200"},
                        {"type": "api", "detail": "GET /slots/42/telemetry/ -> 500"},
                    ],
                }
            ),
            "traceback": (
                "TypeError: Cannot read properties of undefined (reading 'latest')\n"
                "    at SlotDetailPage (src/pages/SlotDetailPage.tsx:118:24)\n"
                "ComponentStack:\n    in SlotDetailPage\n    in ErrorBoundary"
            ),
        }

    if kind == "log":
        return {
            "level": "ERROR",
            "source": "logging",
            "service": cfg.service,
            "env": cfg.env,
            "release": cfg.release,
            "fingerprint": compute_fingerprint("logging", "parsense.test", "test_telegram_errors.py", 64),
            "request_id": "req-demo-log",
            "timestamp": _format_tehran_time(),
            "exc_type": "Log ERROR (parsense.test)",
            "exc_msg": "Simulated ERROR log event from Parsense diagnostics",
            "location": "backend/apps/monitoring/management/commands/test_telegram_errors.py:64",
            "func": "handle",
            "snippet": ">>>   64:     logger.error('Simulated ERROR log event')",
            "context_text": _format_context_lines({"logger": "parsense.test", "kind": "log"}),
            "traceback": "",
        }

    try:
        _sample_crash_helper(42, "11111111-1111-1111-1111-111111111111")
    except RuntimeError as exc:
        info = _extract_exception_info(type(exc), exc, exc.__traceback__)
        fp = compute_fingerprint(
            cfg.service,
            "diagnostic",
            info["exc_type"],
            info["repo_path"],
            info["lineno"],
            info["func"],
        )
        return {
            "level": "ERROR",
            "source": "diagnostic",
            "service": cfg.service,
            "env": cfg.env,
            "release": cfg.release,
            "fingerprint": fp,
            "request_id": "req-demo-exc",
            "timestamp": _format_tehran_time(),
            "exc_type": info["exc_type"],
            "exc_msg": info["exc_msg"],
            "location": f"{info['repo_path']}:{info['lineno']}",
            "func": info["func"],
            "snippet": info["snippet"],
            "context_text": _format_context_lines(
                {"method": "POST", "path": "/api/v1/slots/42/commands/", "org_id": "demo-org"},
                info["locals"],
            ),
            "traceback": info["traceback"] or traceback.format_exc(),
        }
    return {}


class Command(BaseCommand):
    help = "Preview or send a sample Agent-Ready Telegram error notification."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Render the Telegram HTML payload without sending an HTTP request.",
        )
        parser.add_argument(
            "--kind",
            choices=["exception", "log", "frontend"],
            default="exception",
            help="Sample error category to render/send.",
        )

    def handle(self, *args, **options):
        cfg = get_error_reporting_config()
        payload = _build_sample_payload(options["kind"], cfg)
        rendered = format_telegram_html(payload)

        self.stdout.write(f"Rendered HTML length: {len(rendered)}/4096 chars")
        self.stdout.write(f"Endpoint: {cfg.api_base_url} | Proxy: {cfg.proxy_url or 'none'}")
        self.stdout.write("-" * 60)
        self.stdout.write(rendered)
        self.stdout.write("-" * 60)

        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS("Dry-run complete (no Telegram request sent)."))
            return

        if not cfg.bot_token or not cfg.chat_id:
            raise CommandError(
                "TELEGRAM_ERROR_BOT_TOKEN and TELEGRAM_ERROR_CHAT_ID must be configured to send."
            )

        ok, detail = send_telegram_message(rendered, cfg=cfg)
        if not ok:
            raise CommandError(f"Telegram delivery failed: {detail}")
        self.stdout.write(self.style.SUCCESS(f"Telegram test error delivered: {detail}"))
