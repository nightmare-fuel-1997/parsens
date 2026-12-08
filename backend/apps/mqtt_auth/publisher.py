"""Outbound MQTT publisher with hard 1.5 KB STM32 packet buffer safety guard."""

from __future__ import annotations

import json
import logging
import os
import socket
import threading

logger = logging.getLogger(__name__)

QOS_AT_LEAST_ONCE = 1
DEFAULT_TIMEOUT_SEC = 5.0
DEFAULT_MAX_PACKET_BYTES = 1024  # Safe ceiling below 1536 B STM32 UART/AT buffer

_client_lock = threading.Lock()
_client = None
_client_config = None
_client_injected = False


class PacketTooLargeError(ValueError):
    """Raised before publishing when an MQTT packet exceeds `mqtt_max_packet_bytes`."""


def get_max_packet_bytes() -> int:
    """Resolve `mqtt_max_packet_bytes` from Django cache/SystemConfiguration or fallback 1024."""
    try:
        from django.core.cache import cache

        cached = cache.get("sys_cfg:mqtt_max_packet_bytes")
        if cached is not None:
            return int(cached)
        from apps.system_config.models import SystemConfiguration

        raw = (
            SystemConfiguration.objects.filter(key="mqtt_max_packet_bytes")
            .values_list("value", flat=True)
            .first()
        )
        if raw is not None:
            val = max(256, min(1536, int(str(raw).strip())))
            cache.set("sys_cfg:mqtt_max_packet_bytes", val, timeout=60)
            return val
    except Exception:
        pass
    return DEFAULT_MAX_PACKET_BYTES


def serialize_payload(payload) -> bytes:
    """Serialize compact UTF-8 JSON (ensure_ascii=False) or convert raw str/bytes."""
    if isinstance(payload, (dict, list)):
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str)
        return text.encode("utf-8")
    if isinstance(payload, bytes):
        return payload
    return str(payload).encode("utf-8")


def estimate_wire_bytes(topic: str, payload_bytes: bytes, qos: int = QOS_AT_LEAST_ONCE) -> int:
    """Estimate MQTT 3.1.1 PUBLISH packet size on the wire (fixed + var header + payload)."""
    topic_len = len(str(topic).encode("utf-8"))
    packet_id_len = 2 if qos > 0 else 0
    return 2 + 2 + topic_len + packet_id_len + len(payload_bytes)


def _config() -> dict:
    base_client_id = os.environ.get("PUBLISHER_CLIENT_ID", "parsense-backend").strip() or "parsense-backend"
    return {
        "host": os.environ.get("MQTT_HOST", "").strip(),
        "port": int(os.environ.get("MQTT_PORT", "1883")),
        "tls": os.environ.get("MQTT_TLS", "").strip().lower() in {"1", "true", "yes"},
        "tls_ca": os.environ.get("MQTT_TLS_CA", "").strip() or None,
        "tls_insecure": os.environ.get("MQTT_TLS_INSECURE", "").strip().lower() in {"1", "true", "yes"},
        "username": os.environ.get("PUBLISHER_USERNAME", "").strip() or None,
        "password": os.environ.get("PUBLISHER_PASSWORD", ""),
        "client_id": f"{base_client_id}-{socket.gethostname()}-{os.getpid()}"[:64],
    }


def _build_client():
    import paho.mqtt.client as mqtt

    cfg = _config()
    if not cfg["host"]:
        logger.debug("MQTT_HOST unset — publisher disabled")
        return None

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=cfg["client_id"],
        clean_session=True,
        protocol=mqtt.MQTTv311,
    )
    if cfg["username"]:
        client.username_pw_set(cfg["username"], cfg["password"])

    if cfg["tls"]:
        import ssl

        context = ssl.create_default_context(cafile=cfg["tls_ca"])
        if cfg["tls_insecure"]:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        client.tls_set_context(context)

    connected_evt = threading.Event()

    def _on_connect(_c, _ud, _flags, reason_code, _props):
        if reason_code == 0:
            connected_evt.set()

    client.on_connect = _on_connect

    try:
        client.connect(cfg["host"], cfg["port"], keepalive=60)
    except OSError as exc:
        logger.warning("publisher cannot reach %s:%s (%s)", cfg["host"], cfg["port"], exc)
        return None
    client.loop_start()
    if not connected_evt.wait(timeout=3.0):
        logger.warning("publisher timed out waiting for CONNACK from %s:%s", cfg["host"], cfg["port"])
        _shutdown(client)
        return None
    return client


def get_client():
    global _client, _client_config
    with _client_lock:
        if _client_injected:
            return _client
        cfg = _config()
        if _client is not None:
            if _client_config == cfg:
                try:
                    if _client.is_connected():
                        return _client
                except Exception:
                    pass
            _shutdown(_client)
            _client = None
        _client = _build_client()
        _client_config = cfg
        return _client


def _shutdown(client) -> None:
    try:
        client.loop_stop()
        client.disconnect()
    except Exception:
        pass


def set_client(client) -> None:
    """Test hook to inject a fake MQTT client (or None)."""
    global _client, _client_config, _client_injected
    with _client_lock:
        if _client is not None and _client is not client and not _client_injected:
            _shutdown(_client)
        _client = client
        _client_injected = client is not None
        _client_config = _config() if client is not None else None


def reset() -> None:
    set_client(None)


def publish(
    topic: str,
    payload,
    *,
    retain: bool = False,
    qos: int = QOS_AT_LEAST_ONCE,
    timeout: float = DEFAULT_TIMEOUT_SEC,
    max_packet_bytes: int | None = None,
) -> bool:
    """Validate STM32 packet size ceiling BEFORE publishing; return True on broker PUBACK."""
    payload_bytes = serialize_payload(payload)
    wire_bytes = estimate_wire_bytes(topic, payload_bytes, qos=qos)
    ceiling = max_packet_bytes if max_packet_bytes is not None else get_max_packet_bytes()
    if wire_bytes > ceiling:
        raise PacketTooLargeError(
            f"MQTT packet size {wire_bytes}B exceeds safety ceiling {ceiling}B for topic={topic}"
        )

    client = get_client()
    if client is None:
        return False

    try:
        info = client.publish(topic, payload_bytes, qos=qos, retain=retain)
    except Exception:
        logger.exception("publish raised for topic=%s", topic)
        return False

    if getattr(info, "rc", None) not in (None, 0):
        logger.warning("publish rejected locally for topic=%s (rc=%s)", topic, info.rc)
        return False

    try:
        info.wait_for_publish(timeout=timeout)
    except (ValueError, RuntimeError) as exc:
        logger.warning("publish not acknowledged for topic=%s (%s)", topic, exc)
        return False
    except Exception:
        logger.exception("publish wait raised for topic=%s", topic)
        return False

    try:
        return bool(info.is_published())
    except Exception:
        return True
