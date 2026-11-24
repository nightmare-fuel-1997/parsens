"""STM32 + 4G self-contained Sensor Pack digital twin for Parsense v1.0.

Enforces the exact firmware constraints:
  - Hard 1,536 byte total buffer ceiling (server safe ceiling 1,024 B)
  - Direct `d/{unit_id}/{cfg,cmd,rep,ack}` & `{org_id}/p/{unit_id}/{t,live,st}` topics
  - Monotonic `cv` guard on `cfg`
  - Auto-RoC live burst state machine (`STARTED` -> `ACTIVE` -> `SETTLING` -> `ENDED`)
  - Optional `pressure` metric (only emitted if sensor equipped)
  - No battery/offline buffer (outages lose readings cleanly)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

MAX_HARDWARE_BUFFER_BYTES = 1536
SAFE_PACKET_BYTES = 1024

DEFAULT_ROC = {
    "en": True,
    "th": {"temp": 0.8, "humidity": 4.0, "pressure": 1.5},
    "ex": 0.3,
    "hold": 30,
    "max_s": 180,
    "cool": 600,
}


def compact_json(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def mqtt_wire_bytes(topic: str, payload_bytes: bytes, qos: int = 1) -> int:
    return 2 + 2 + len(topic.encode("utf-8")) + (2 if qos > 0 else 0) + len(payload_bytes)


class FirmwareBufferOverflow(ValueError):
    """Raised if an outbound or inbound packet exceeds the 1.5 KB STM32 UART buffer."""


@dataclass
class SensorPackTwin:
    """In-memory deterministic twin of one STM32+4G environmental sensor pack."""

    unit_id: str
    fw_version: str = "1.0.4"
    has_pressure: bool = False
    org_id: str | None = None
    applied_cv: int = 0
    interval_sec: int = 60
    roc: dict = field(default_factory=lambda: json.loads(json.dumps(DEFAULT_ROC)))
    rssi: int = -67
    csq: int = 23
    ram_free: int = 14200
    uptime_sec: int = 0
    reboots: int = 0
    live_state: str = "IDLE"
    live_session_id: str | None = None
    live_started_ts: int | None = None
    last_baseline: dict[str, float] = field(default_factory=lambda: {"temp": 24.0, "humidity": 55.0})
    fault_metrics: set[str] = field(default_factory=set)

    def _assert_budget(self, topic: str, payload: dict, qos: int = 1) -> bytes:
        raw = compact_json(payload)
        size = mqtt_wire_bytes(topic, raw, qos=qos)
        if size > MAX_HARDWARE_BUFFER_BYTES:
            raise FirmwareBufferOverflow(f"packet size {size}B > {MAX_HARDWARE_BUFFER_BYTES}B")
        return raw

    def connect_status_packet(self, status: str = "ONLINE") -> tuple[str, bytes]:
        if not self.org_id:
            raise RuntimeError("unit has no org_id bound yet; cannot emit tenant status")
        topic = f"{self.org_id}/p/{self.unit_id}/st"
        doc = {"uid": self.unit_id, "st": status}
        return topic, self._assert_budget(topic, doc, qos=1)

    def on_cfg_message(self, raw_payload: bytes, *, now_ts: int | None = None) -> tuple[str, bytes] | None:
        """Apply retained `d/{uid}/cfg` atomically when `cv > applied_cv` (or re-ACK same cv)."""
        topic_cfg = f"d/{self.unit_id}/cfg"
        if mqtt_wire_bytes(topic_cfg, raw_payload) > MAX_HARDWARE_BUFFER_BYTES:
            raise FirmwareBufferOverflow("incoming cfg exceeds STM32 1.5KB buffer")

        doc = json.loads(raw_payload.decode("utf-8"))
        cv = int(doc.get("cv", 0))
        ts = int(now_ts if now_ts is not None else time.time())
        rep_topic = f"d/{self.unit_id}/rep"

        if cv < self.applied_cv:
            return None
        if cv > self.applied_cv:
            if doc.get("org"):
                self.org_id = str(doc["org"])
            if doc.get("intv"):
                self.interval_sec = max(15, int(doc["intv"]))
            if isinstance(doc.get("roc"), dict):
                self.roc = doc["roc"]
            self.applied_cv = cv

        rep_doc = {
            "v": 1,
            "uid": self.unit_id,
            "cv": self.applied_cv,
            "st": "APPLIED",
            "err": None,
            "ts": ts,
        }
        return rep_topic, self._assert_budget(rep_topic, rep_doc, qos=1)

    def on_cmd_message(self, raw_payload: bytes, *, now_ts: int | None = None) -> list[tuple[str, bytes]]:
        """Process `d/{uid}/cmd` returning `ACK` and terminal (`SUCCESS`/`FAILED`/`EXPIRED`) packets."""
        cmd_topic = f"d/{self.unit_id}/cmd"
        if mqtt_wire_bytes(cmd_topic, raw_payload) > MAX_HARDWARE_BUFFER_BYTES:
            raise FirmwareBufferOverflow("incoming cmd exceeds STM32 1.5KB buffer")

        doc = json.loads(raw_payload.decode("utf-8"))
        cid = str(doc["cid"])
        act = str(doc["act"]).upper()
        params = doc.get("p") or {}
        exp = int(doc.get("exp", 0))
        ts = int(now_ts if now_ts is not None else time.time())
        ack_topic = f"d/{self.unit_id}/ack"

        if exp and ts > exp:
            expired_doc = {"v": 1, "uid": self.unit_id, "cid": cid, "st": "EXPIRED", "res": {}, "err": "ttl_expired"}
            return [(ack_topic, self._assert_budget(ack_topic, expired_doc))]

        out: list[tuple[str, bytes]] = []
        ack_doc = {"v": 1, "uid": self.unit_id, "cid": cid, "st": "ACK", "res": {}}
        out.append((ack_topic, self._assert_budget(ack_topic, ack_doc)))

        if act == "DIAG":
            res_doc = {
                "v": 1,
                "uid": self.unit_id,
                "cid": cid,
                "st": "SUCCESS",
                "res": {
                    "rssi": self.rssi,
                    "csq": self.csq,
                    "up": self.uptime_sec,
                    "fw": self.fw_version,
                    "ram": self.ram_free,
                    "sens_ok": len(self.fault_metrics) == 0,
                },
            }
        elif act == "SET_ROC":
            if isinstance(params.get("roc"), dict):
                self.roc = params["roc"]
            if params.get("cv"):
                self.applied_cv = max(self.applied_cv, int(params["cv"]))
            res_doc = {"v": 1, "uid": self.unit_id, "cid": cid, "st": "SUCCESS", "res": {"cv": self.applied_cv}}
        elif act == "REBOOT":
            self.reboots += 1
            self.uptime_sec = 0
            res_doc = {"v": 1, "uid": self.unit_id, "cid": cid, "st": "SUCCESS", "res": {"reboots": self.reboots}}
        elif act in {"REFRESH_CFG", "PROVISION"}:
            res_doc = {"v": 1, "uid": self.unit_id, "cid": cid, "st": "SUCCESS", "res": {"cv": self.applied_cv}}
        else:
            res_doc = {"v": 1, "uid": self.unit_id, "cid": cid, "st": "FAILED", "res": {}, "err": "unknown_action"}

        out.append((ack_topic, self._assert_budget(ack_topic, res_doc)))
        return out

    def build_telemetry_packet(
        self,
        *,
        temp: float = 24.5,
        humidity: float = 56.0,
        pressure: float | None = 1013.2,
        now_ts: int | None = None,
    ) -> tuple[str, bytes]:
        """Emit 1-minute average telemetry on `{org}/p/{uid}/t`."""
        if not self.org_id:
            raise RuntimeError("unit not bound to an organization")
        ts = int(now_ts if now_ts is not None else time.time())
        metrics: dict[str, float] = {}
        errs: list[str] = []

        if "temp" in self.fault_metrics:
            errs.append("temp")
        else:
            metrics["temp"] = round(float(temp), 2)

        if "humidity" in self.fault_metrics:
            errs.append("humidity")
        else:
            metrics["humidity"] = round(float(humidity), 2)

        if self.has_pressure and pressure is not None:
            if "pressure" in self.fault_metrics:
                errs.append("pressure")
            else:
                metrics["pressure"] = round(float(pressure), 2)

        doc: dict = {"v": 1, "uid": self.unit_id, "ts": ts, "m": metrics}
        if errs:
            doc["err"] = errs
        topic = f"{self.org_id}/p/{self.unit_id}/t"
        return topic, self._assert_budget(topic, doc, qos=1)

    def build_live_packet(
        self,
        *,
        state: str,
        trig: str,
        delta: float,
        window_sec: int = 10,
        temp: float = 28.5,
        humidity: float = 55.0,
        pressure: float | None = None,
        now_ts: int | None = None,
    ) -> tuple[str, bytes]:
        """Emit Auto-RoC live burst frame (`STARTED`, `ACTIVE`, `SETTLING`, `ENDED`)."""
        if not self.org_id:
            raise RuntimeError("unit not bound to an organization")
        ts = int(now_ts if now_ts is not None else time.time())
        if state == "STARTED" or self.live_session_id is None:
            self.live_session_id = f"s{ts % 10000}"
            self.live_started_ts = ts
        self.live_state = state

        metrics = {"temp": round(float(temp), 2), "humidity": round(float(humidity), 2)}
        if self.has_pressure and pressure is not None:
            metrics["pressure"] = round(float(pressure), 2)

        doc = {
            "v": 1,
            "uid": self.unit_id,
            "ts": ts,
            "sid": self.live_session_id,
            "st": state,
            "trig": trig,
            "d": round(float(delta), 2),
            "w": int(window_sec),
            "m": metrics,
        }
        if state == "ENDED":
            self.live_state = "IDLE"
            self.live_session_id = None
        topic = f"{self.org_id}/p/{self.unit_id}/live"
        return topic, self._assert_budget(topic, doc, qos=1)
