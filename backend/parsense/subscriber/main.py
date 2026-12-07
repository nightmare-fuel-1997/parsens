"""Parsense MQTT 3.1.1 Subscriber Daemon (`python -m parsense.subscriber`).

Uses `manual_ack=True`: sends PUBACK strictly AFTER atomic Redis Lua persistence
or Dead-Letter Queue quarantine.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import ssl
import time

import django
import redis

logger = logging.getLogger("parsense.subscriber")

_RUNNING = True
_redis_client = None


def get_redis_client():
    global _redis_client
    if _redis_client is None:
        url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=5,
            health_check_interval=30,
        )
    return _redis_client


def _setup_django():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")
    django.setup()


def handle_message(msg, *, redis_client=None, now_ts: int | None = None) -> str:
    """Process one inbound MQTT message; returns outcome (`OK`, `DUPLICATE`, `DLQ`, `IGNORED`)."""
    from django.db import close_old_connections

    close_old_connections()

    from parsense.subscriber.diagnostics import (
        dispatch_command_ack,
        dispatch_reported_message,
        handle_status_message,
    )
    from parsense.subscriber.dlq import write_dlq
    from parsense.subscriber.pipeline import process_live_message, process_telemetry_message
    from parsense.subscriber.topics import parse_topic

    r = redis_client or get_redis_client()
    parsed_topic = parse_topic(msg.topic)
    if parsed_topic is None:
        write_dlq(r, reason="unrecognized_topic", topic=msg.topic, payload_raw=msg.payload)
        return "DLQ"

    kind = parsed_topic["kind"]
    unit_id = parsed_topic["unit_id"]
    org_id = parsed_topic.get("org_id", "")

    if kind == "telemetry":
        return process_telemetry_message(
            r, org_id=org_id, unit_id=unit_id, topic=msg.topic, raw_payload=msg.payload, now_ts=now_ts
        )
    if kind == "live":
        return process_live_message(
            r, org_id=org_id, unit_id=unit_id, topic=msg.topic, raw_payload=msg.payload, now_ts=now_ts
        )

    try:
        body = json.loads(msg.payload.decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("non-object json")
    except (UnicodeDecodeError, ValueError):
        write_dlq(r, reason="invalid_json", topic=msg.topic, payload_raw=msg.payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    if kind == "status":
        handle_status_message(r, org_id, unit_id, body)
        return "OK"
    if kind == "reported":
        dispatch_reported_message(unit_id, body)
        return "OK"
    if kind == "ack":
        dispatch_command_ack(unit_id, body)
        return "OK"
    return "IGNORED"


def run():
    import paho.mqtt.client as mqtt

    _setup_django()
    from parsense.subscriber.topics import SUBSCRIPTIONS

    host = os.environ.get("MQTT_HOST", "emqx")
    port = int(os.environ.get("MQTT_PORT", "1883"))
    username = (
        os.environ.get("SUBSCRIBER_USERNAME") or os.environ.get("MQTT_USERNAME") or ""
    ).strip()
    password = os.environ.get("SUBSCRIBER_PASSWORD") or os.environ.get("MQTT_PASSWORD") or ""
    client_id = os.environ.get("SUBSCRIBER_CLIENT_ID", "subscriber-01")
    use_tls = os.environ.get("MQTT_TLS", "").strip().lower() in {"1", "true", "yes"}

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=False,
        protocol=mqtt.MQTTv311,
        manual_ack=True,
    )
    if username:
        client.username_pw_set(username, password)

    if use_tls:
        ca = os.environ.get("MQTT_TLS_CA", "").strip() or None
        ctx = ssl.create_default_context(cafile=ca)
        if os.environ.get("MQTT_TLS_INSECURE", "").strip().lower() in {"1", "true", "yes"}:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        client.tls_set_context(ctx)

    def _on_connect(c, userdata, flags, reason_code, properties):
        if reason_code == 0:
            logger.info("Connected to MQTT broker %s:%s", host, port)
            c.subscribe(list(SUBSCRIPTIONS))
        else:
            logger.error("MQTT connect refused: reason=%s", reason_code)

    def _on_message(c, userdata, msg):
        try:
            handle_message(msg)
            if msg.qos > 0:
                c.ack(msg.mid, msg.qos)
        except Exception as exc:
            try:
                from apps.monitoring.error_reporting import report_exception, sanitize_text

                raw_preview = (
                    msg.payload[:300].decode("utf-8", errors="replace")
                    if isinstance(msg.payload, (bytes, bytearray))
                    else str(msg.payload)[:300]
                )
                report_exception(
                    exc,
                    source="mqtt",
                    context={
                        "client_id": client_id,
                        "topic": msg.topic,
                        "qos": msg.qos,
                        "mid": msg.mid,
                        "payload_preview": sanitize_text(raw_preview, max_len=240),
                    },
                )
            except Exception:
                pass
            logger.exception("Unhandled error handling topic=%s — leaving unacked for redelivery", msg.topic)

    client.on_connect = _on_connect
    client.on_message = _on_message

    def _stop(signum, frame):
        global _RUNNING
        _RUNNING = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    try:
        client.connect_async(host, port, keepalive=60)
        client.loop_start()
        try:
            while _RUNNING:
                if hasattr(signal, "pause"):
                    signal.pause()
                else:
                    time.sleep(0.5)
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
            client.loop_stop()
    except Exception as exc:
        try:
            from apps.monitoring.error_reporting import report_exception

            report_exception(
                exc,
                source="mqtt",
                level="CRITICAL",
                context={"client_id": client_id, "phase": "daemon_loop", "host": host, "port": port},
                sync=True,
            )
        except Exception:
            pass
        raise
