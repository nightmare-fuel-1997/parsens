"""Management command to simulate a Live Auto-RoC burst sequence for a provisioned slot."""

from __future__ import annotations

import json
import time

from django.core.management.base import BaseCommand, CommandError

from apps.devices.models import SensorSlot
from apps.tenants.context import admin_alias
from parsense.subscriber.main import get_redis_client
from parsense.subscriber.pipeline import process_live_message


class Command(BaseCommand):
    help = "Inject a synthetic Live Auto-RoC burst (`STARTED` -> `ACTIVE` -> `ENDED`) for a slot."

    def add_arguments(self, parser):
        parser.add_argument("--slot-id", type=int, required=True)
        parser.add_argument("--temp-spike", type=float, default=6.5)

    def handle(self, *args, **options):
        slot = (
            SensorSlot.objects.using(admin_alias())
            .filter(pk=options["slot_id"], active_unit__isnull=False)
            .first()
        )
        if slot is None:
            raise CommandError("Provisioned slot with active_unit not found")

        r = get_redis_client()
        now = int(time.time())
        base_temp = 24.0
        frames = [
            ("STARTED", base_temp + 1.2, 1.2),
            ("ACTIVE", base_temp + options["temp_spike"], options["temp_spike"]),
            ("SETTLING", base_temp + 0.4, 0.4),
            ("ENDED", base_temp, 0.0),
        ]
        for idx, (st, temp_val, delta) in enumerate(frames):
            payload = {
                "v": 1,
                "uid": slot.active_unit_id,
                "ts": now + idx * 10,
                "sid": f"sim-{now}",
                "st": st,
                "trig": "temp",
                "d": delta,
                "w": 10,
                "m": {"temp": round(temp_val, 2), "humidity": 55.0},
            }
            res = process_live_message(
                r,
                org_id=str(slot.org_id),
                unit_id=slot.active_unit_id,
                topic=f"{slot.org_id}/p/{slot.active_unit_id}/live",
                raw_payload=json.dumps(payload).encode("utf-8"),
                now_ts=now + idx * 10,
            )
            self.stdout.write(f"frame {st}: {res}")
