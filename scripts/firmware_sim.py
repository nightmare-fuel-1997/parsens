"""Standalone STM32+4G wire-protocol verification & load simulator script."""

from __future__ import annotations

import argparse
import sys

from simulator.twin import MAX_HARDWARE_BUFFER_BYTES, SAFE_PACKET_BYTES, SensorPackTwin


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Verify Parsense compact MQTT packet sizes offline")
    parser.add_argument("--unit-id", default="SP-260042")
    parser.add_argument("--org-id", default="9f8c2d34-1a2b-4c3d-8e5f-0a1b2c3d4e5f")
    args = parser.parse_args(argv)

    twin = SensorPackTwin(unit_id=args.unit_id, org_id=args.org_id, has_pressure=True)
    packets = [
        twin.connect_status_packet("ONLINE"),
        twin.build_telemetry_packet(temp=24.52, humidity=58.1, pressure=1013.2),
        twin.build_live_packet(
            state="ACTIVE",
            trig="temp",
            delta=1.4,
            temp=26.8,
            humidity=57.4,
            pressure=1013.2,
        ),
    ]
    for topic, body in packets:
        total = 4 + len(topic.encode("utf-8")) + 2 + len(body)
        assert total <= SAFE_PACKET_BYTES < MAX_HARDWARE_BUFFER_BYTES
        print(f"OK {total:3d}B  {topic}  {body.decode('utf-8')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
