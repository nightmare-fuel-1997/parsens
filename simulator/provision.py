"""Dev helper: generate deterministic local SensorPack twin manifest JSON."""

from __future__ import annotations

import argparse
import json
import sys
import uuid


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate a Parsense simulator manifest JSON")
    parser.add_argument("--org-id", default=str(uuid.uuid4()))
    parser.add_argument("--units", type=int, default=2)
    parser.add_argument("--out", default="-")
    args = parser.parse_args(argv)

    manifest = {
        "org_id": args.org_id,
        "units": [
            {
                "unit_id": f"SP-DEV-{idx:03d}",
                "hardware_id": f"HW-STM32-{idx:06d}",
                "has_pressure": idx % 2 == 0,
            }
            for idx in range(1, args.units + 1)
        ],
    }
    text = json.dumps(manifest, indent=2)
    if args.out == "-":
        print(text)
    else:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
