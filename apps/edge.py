"""Publish validated EV telemetry and apply bounded charger commands."""

from collections import deque
from datetime import datetime, timedelta, timezone
import os
from threading import Lock
from time import monotonic

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from apps.lab_io import post, serve
from apps.soh import Estimator
from packages.mqtt_contracts import Allocation, StopCommand, Telemetry


class Edge:
    def __init__(self, slot, broker):
        self.device_id = f"EV-{slot}"
        self.edge_id = f"EDGE-{slot}"
        self.plc = f"http://plc-simulator-{slot}:5020/command"
        self.broker = broker
        self.lock = Lock()
        self.telemetry = None
        self.seen = deque(maxlen=512)
        self.last_issued = datetime.min.replace(tzinfo=timezone.utc)
        self.last_sample = 0.0
        self.estimator = Estimator(os.environ.get("SOH_MODEL_DIR", "models/soh"))

    def receive_telemetry(self, body):
        message = Telemetry.model_validate(body)
        now = datetime.now(timezone.utc)
        if message.device_id != self.device_id or message.edge_id != self.edge_id:
            raise ValueError("device mapping mismatch")
        if abs((message.timestamp_utc - now).total_seconds()) > 10:
            raise ValueError("telemetry outside freshness window")
        with self.lock:
            if self.telemetry and message.timestamp_utc <= self.telemetry.timestamp_utc:
                raise ValueError("duplicate or out-of-order telemetry")
            message = self.estimator.enrich(message)
            info = self.broker.publish(
                f"ev/{self.device_id}/telemetry", message.model_dump_json(), qos=1
            )
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise OSError("MQTT unavailable")
            self.telemetry = message
            self.last_sample = monotonic()
            if message.temperature_c >= 45:
                self.command(0, now)
        return {"accepted": True}

    def command(self, power, expiry):
        return post(self.plc, {"power_kw": float(power), "valid_until": expiry.isoformat()})

    def allocation(self, payload):
        message = Allocation.model_validate_json(payload)
        now = datetime.now(timezone.utc)
        with self.lock:
            if (
                message.device_id != self.device_id
                or message.allocation_id in self.seen
                or message.issued_at <= self.last_issued
                or not message.is_valid_at(now)
                or self.telemetry is None
                or monotonic() - self.last_sample > 5
                or self.telemetry.temperature_c >= 45
            ):
                return
            power = min(message.allocated_power_kw, self.telemetry.requested_power_kw, 15)
            self.command(power, min(message.valid_until, now + timedelta(seconds=10)))
            self.seen.append(message.allocation_id)
            self.last_issued = message.issued_at

    def stop(self, payload):
        message = StopCommand.model_validate_json(payload)
        now = datetime.now(timezone.utc)
        with self.lock:
            if message.device_id == self.device_id and self.last_issued < message.issued_at <= now:
                self.command(0, now)
                self.last_issued = message.issued_at


def main():
    slot = os.environ["EV_SLOT"]
    broker = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"edge-{slot}")
    broker.username_pw_set(os.environ["MQTT_USERNAME"], os.environ["MQTT_PASSWORD"])
    broker.reconnect_delay_set(min_delay=1, max_delay=15)
    edge = Edge(slot, broker)
    allocation_topic = f"fog/allocation/{edge.device_id}"
    command_topic = f"fog/command/{edge.device_id}"

    def connected(client, _userdata, _flags, reason_code, _properties):
        if not reason_code.is_failure:
            client.subscribe([(allocation_topic, 1), (command_topic, 2)])

    def received(_client, _userdata, message):
        if message.retain:
            return
        try:
            if message.topic == allocation_topic:
                edge.allocation(message.payload)
            elif message.topic == command_topic:
                edge.stop(message.payload)
        except (ValidationError, OSError) as error:
            print(f"MQTT message not applied: {error}", flush=True)

    broker.on_connect = connected
    broker.on_message = received
    broker.connect_async("mqtt-broker", 1883, keepalive=15)
    broker.loop_start()
    serve(8081, {"/telemetry": edge.receive_telemetry})


if __name__ == "__main__":
    main()
