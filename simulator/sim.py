"""MQTT 3.1.1 live simulator runner for one Parsense SensorPackTwin."""

from __future__ import annotations

import argparse
import signal
import sys
import time

from simulator.twin import SensorPackTwin


def main(argv=None) -> int:
    import paho.mqtt.client as mqtt

    parser = argparse.ArgumentParser(description="Run a Parsense STM32+4G Sensor Pack simulator")
    parser.add_argument("--unit-id", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--org-id", default=None)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--pressure", action="store_true", help="Simulate equipped pressure sensor")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args(argv)

    twin = SensorPackTwin(unit_id=args.unit_id, org_id=args.org_id, has_pressure=args.pressure)
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=args.unit_id,
        protocol=mqtt.MQTTv311,
        clean_session=True,
    )
    client.username_pw_set(args.unit_id, args.password)

    if args.org_id:
        st_topic, st_off = twin.connect_status_packet("OFFLINE")
        client.will_set(st_topic, st_off, qos=1, retain=True)

    def on_connect(c, userdata, flags, rc, props):
        if rc != 0:
            print(f"connect failed: {rc}", file=sys.stderr)
            return
        c.subscribe([(f"d/{twin.unit_id}/cfg", 1), (f"d/{twin.unit_id}/cmd", 1)])
        if twin.org_id:
            t, b = twin.connect_status_packet("ONLINE")
            c.publish(t, b, qos=1, retain=True)

    def on_message(c, userdata, msg):
        if msg.topic == f"d/{twin.unit_id}/cfg":
            res = twin.on_cfg_message(msg.payload)
            if res is not None:
                c.publish(res[0], res[1], qos=1, retain=False)
                t, b = twin.connect_status_packet("ONLINE")
                c.publish(t, b, qos=1, retain=True)
        elif msg.topic == f"d/{twin.unit_id}/cmd":
            for out_t, out_b in twin.on_cmd_message(msg.payload):
                c.publish(out_t, out_b, qos=1, retain=False)

    client.on_connect = on_connect
    client.on_message = on_message
    running = True

    def _stop(_sig, _frm):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    client.connect(args.host, args.port, keepalive=60)
    client.loop_start()
    try:
        step = 0
        while running:
            if twin.org_id:
                temp = 24.0 + (step % 5) * 0.2
                hum = 54.0 + (step % 3) * 0.5
                pres = 1013.2 if args.pressure else None
                t_topic, t_body = twin.build_telemetry_packet(temp=temp, humidity=hum, pressure=pres)
                client.publish(t_topic, t_body, qos=1)
                print(f"[{twin.unit_id}] published {t_topic}: {t_body.decode('utf-8')}")
            step += 1
            for _ in range(max(1, args.interval)):
                if not running:
                    break
                time.sleep(1)
    finally:
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
