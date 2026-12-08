"""Tests for Agent-Ready Telegram error reporting (backend + frontend ingest)."""

from __future__ import annotations

import json
import logging
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from django.core.management import call_command
from django.test import override_settings

from apps.monitoring import error_reporting as er


@pytest.fixture(autouse=True)
def _reset_memory_limiter():
    with er._MEM_LOCK:
        er._MEM_FP_EXPIRY.clear()
        er._MEM_FP_SUPPRESSED.clear()
        er._MEM_RATE_COUNTS.clear()
    yield
    with er._MEM_LOCK:
        er._MEM_FP_EXPIRY.clear()
        er._MEM_FP_SUPPRESSED.clear()
        er._MEM_RATE_COUNTS.clear()


def _enabled_cfg(**overrides):
    base = dict(
        enabled=True,
        bot_token="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
        chat_id="-100123456789",
        thread_id=None,
        api_base_url="https://api.telegram.org",
        proxy_url="",
        dedup_sec=60,
        max_per_min=20,
        timeout_sec=3.0,
        env="test",
        service="daphne",
        release="v1.0-test",
    )
    base.update(overrides)
    return er.ErrorReportingConfig(**base)


def test_secret_redaction_strips_tokens_passwords_and_urls():
    raw = (
        "Bearer eyJhbGciOiJIUzI1NiJ9.abc.xyz "
        "postgres://parsense:supersecret@db:5432/parsense "
        "https://app.example/ws?token=jwt123&foo=bar "
        "bot1234567:AAHsecretTokenValue12345"
    )
    cleaned = er.sanitize_text(raw)
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
    assert "supersecret" not in cleaned
    assert "jwt123" not in cleaned
    assert "AAHsecretTokenValue12345" not in cleaned
    assert "Bearer [REDACTED]" in cleaned
    assert "postgres://[REDACTED]@db:5432/parsense" in cleaned
    assert "token=[REDACTED]" in cleaned
    assert "bot[REDACTED]" in cleaned

    nested = er.sanitize_value(
        {
            "username": "ali",
            "password": "my-secret-password",
            "code": "123456",
            "phone_number": "+989123456789",
            "metric_code": "temp",
            "nested": {"refresh_token": "tok-123", "slot_id": 7},
        }
    )
    assert nested["username"] == "ali"
    assert nested["password"] == "[REDACTED]"
    assert nested["code"] == "[REDACTED]"
    assert nested["phone_number"] == "[REDACTED]"
    assert nested["metric_code"] == "temp"
    assert nested["nested"]["refresh_token"] == "[REDACTED]"
    assert nested["nested"]["slot_id"] == 7

    repr_cleaned = er.sanitize_text(
        "{'new_password': 'pw1', 'code': '654321'} https://x/?access_token=abc_tok"
    )
    assert "pw1" not in repr_cleaned
    assert "654321" not in repr_cleaned
    assert "abc_tok" not in repr_cleaned


def test_format_telegram_html_escaping_expansion_keeps_well_formed_tags():
    msg = er.format_telegram_html(
        {
            "level": "ERROR",
            "source": "http",
            "service": "daphne",
            "env": "production",
            "release": "v1.0",
            "fingerprint": "abc123",
            "request_id": "req-1",
            "timestamp": "1405/09/07 10:00:00 IRST",
            "exc_type": "ValueError",
            "exc_msg": '"' * 900,
            "location": "backend/apps/telemetry/views.py:10",
            "func": "boom",
        }
    )
    assert len(msg) <= 4096
    assert msg.count("<code>") == msg.count("</code>")
    assert msg.count("<b>") == msg.count("</b>")


def test_format_telegram_html_includes_agent_context_and_respects_4096_limit():
    def _boom(slot_id: int, password: str):
        local_flag = "sensor-ok"
        assert password  # keep local referenced
        raise ValueError(f"Bad telemetry on slot={slot_id} local={local_flag}")

    secret_val = "".join(["sec", "ret", "-", "pw"])
    try:
        _boom(19, secret_val)
    except ValueError as exc:
        info = er._extract_exception_info(type(exc), exc, exc.__traceback__)

    html_msg = er.format_telegram_html(
        {
            "level": "ERROR",
            "source": "http",
            "service": "daphne",
            "env": "production",
            "release": "vps-01",
            "fingerprint": "a1b2c3d4e5",
            "request_id": "req-999",
            "timestamp": "1405/09/07 10:00:00 IRST",
            "exc_type": info["exc_type"],
            "exc_msg": "<script>alert(1)</script> " + ("x" * 2000),
            "location": f"{info['repo_path']}:{info['lineno']}",
            "func": info["func"],
            "snippet": info["snippet"],
            "context_text": er._format_context_lines({"method": "POST", "path": "/api/v1/slots/"}, info["locals"]),
            "traceback": info["traceback"] + ("\n  extra_frame:1 in f()\n    pass" * 120),
            "suppressed": 3,
            "dedup_sec": 60,
        }
    )
    assert len(html_msg) <= 4096
    assert "<b>[ERROR]</b>" in html_msg
    assert "FP:</b> <code>a1b2c3d4e5</code>" in html_msg
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_msg
    assert "&gt;&gt;&gt;" in html_msg
    assert "+3 suppressed in last 60s" in html_msg
    assert "[REDACTED]" in html_msg
    assert "secret-pw" not in html_msg


def test_dedup_and_rate_limit_fallback_and_single_delivery():
    cfg = _enabled_cfg(dedup_sec=60, max_per_min=5)
    sent_texts: list[str] = []

    def _fake_send(text, _cfg=None):
        sent_texts.append(text)
        return True, "ok"

    def _raise_once():
        raise RuntimeError("duplicate boom")

    with patch.object(er, "_redis_client_for_errors", return_value=None), patch.object(
        er, "send_telegram_message", side_effect=_fake_send
    ):
        for _ in range(3):
            try:
                _raise_once()
            except RuntimeError as exc:
                res = er.report_exception(exc, source="http", sync=True, cfg=cfg)
                # Repeating report_exception on same exc instance returns already_reported
                res2 = er.report_exception(exc, source="http", sync=True, cfg=cfg)
                assert res2["reason"] == "already_reported"

    assert len(sent_texts) == 1
    assert res["sent"] is False


def test_send_telegram_message_respects_custom_base_url_thread_and_proxy():
    cfg = _enabled_cfg(
        api_base_url="https://tg-relay.example.com/",
        thread_id=77,
        proxy_url="http://127.0.0.1:8118",
    )
    fake_resp = MagicMock()
    fake_resp.status = 200
    fake_resp.read.return_value = b'{"ok":true}'
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.__exit__.return_value = False

    fake_opener = MagicMock()
    fake_opener.open.return_value = fake_resp

    with patch("urllib.request.build_opener", return_value=fake_opener) as mock_build:
        ok, _ = er.send_telegram_message("<b>hello</b>", cfg=cfg)

    assert ok is True
    assert mock_build.called
    req_obj = fake_opener.open.call_args[0][0]
    assert req_obj.full_url == f"https://tg-relay.example.com/bot{cfg.bot_token}/sendMessage"
    body = json.loads(req_obj.data.decode("utf-8"))
    assert body["chat_id"] == cfg.chat_id
    assert body["message_thread_id"] == 77
    assert body["parse_mode"] == "HTML"


def test_telegram_log_handler_ignores_self_and_forwards_errors():
    handler = er.TelegramErrorLogHandler()
    with patch.object(er, "report_message") as mock_msg:
        self_rec = logging.LogRecord(
            name="apps.monitoring.error_reporting",
            level=logging.ERROR,
            pathname=__file__,
            lineno=10,
            msg="internal error",
            args=(),
            exc_info=None,
        )
        handler.emit(self_rec)
        assert not mock_msg.called

        app_rec = logging.LogRecord(
            name="apps.devices.views",
            level=logging.ERROR,
            pathname=__file__,
            lineno=20,
            msg="device %s failed",
            args=("u-1",),
            exc_info=None,
        )
        handler.emit(app_rec)
        assert mock_msg.called


def test_telegram_log_handler_ignores_disallowed_host_noise():
    from django.core.exceptions import DisallowedHost

    handler = er.TelegramErrorLogHandler()
    exc = DisallowedHost("Invalid HTTP_HOST header: 'crypiland.ir'.")
    rec = logging.LogRecord(
        name="django.security.DisallowedHost",
        level=logging.ERROR,
        pathname=__file__,
        lineno=30,
        msg="Invalid HTTP_HOST header: 'crypiland.ir'.",
        args=(),
        exc_info=(DisallowedHost, exc, None),
    )
    with patch.object(er, "report_exception") as mock_exc, patch.object(er, "report_message") as mock_msg:
        handler.emit(rec)
        assert not mock_exc.called
        assert not mock_msg.called


@pytest.mark.django_db
def test_client_error_endpoint_accepts_valid_and_rejects_invalid(api_client):
    with patch("apps.monitoring.views.report_frontend_error", return_value={"fingerprint": "fe12345678"}) as mock_fe:
        res = api_client.post(
            "/api/v1/client-errors/",
            {
                "kind": "react_error_boundary",
                "name": "TypeError",
                "message": "Cannot read properties of undefined",
                "route": "/slots/1",
                "url": "https://app.parsense.ir/slots/1?token=secretjwt",
                "request_id": "req-abc",
            },
            format="json",
        )
        assert res.status_code == 202
        assert res.json() == {"accepted": True, "fingerprint": "fe12345678"}
        assert "X-Request-ID" in res
        assert mock_fe.called

    bad = api_client.post(
        "/api/v1/client-errors/",
        {"kind": "unknown_kind", "message": ""},
        format="json",
    )
    assert bad.status_code == 400


@override_settings(TELEGRAM_ERROR_REPORTING_ENABLED=False)
def test_management_command_dry_run():
    out = StringIO()
    call_command("test_telegram_errors", "--dry-run", "--kind", "exception", stdout=out)
    rendered = out.getvalue()
    assert "Rendered HTML length:" in rendered
    assert "Dry-run complete" in rendered
