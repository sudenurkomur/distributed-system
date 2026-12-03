"""Publish validated EV telemetry and apply bounded charger commands."""

from collections import deque
from datetime import datetime, timedelta, timezone
import os
from threading import Lock, Thread
from time import monotonic, sleep

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from apps.lab_io import post, serve
from apps.soh import Estimator
from packages.mqtt_contracts import Allocation, AppliedPower, StopCommand, SystemEvent, Telemetry


class Edge:
    def __init__(self, slot, broker):
        self.device_id = f"EV-{slot}"
        self.edge_id = f"EDGE-{slot}"
        self.plc = f"https://plc-simulator-{slot}:5020/command"
        self.broker = broker
        self.lock = Lock()
        self.telemetry = None
        self.seen = deque(maxlen=512)
        self.telemetry_ids = deque(maxlen=512)
        self.retired_boots = deque(maxlen=32)
        self.active_allocation = None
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
            self.check_telemetry_order(message)
            if message.temperature_c >= 50:
                self.command(0, now)
                self.active_allocation = None
                self.event("LOCAL_CRITICAL_TEMPERATURE", message.correlation_id)
            message = self.estimator.enrich(message).model_copy(update={"edge_received_at": now})
            self.telemetry = message
            self.telemetry_ids.append(message.message_id)
            self.last_sample = monotonic()
            info = self.broker.publish(
                f"ev/{self.device_id}/telemetry", message.model_dump_json(), qos=1
            )
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                raise OSError("MQTT unavailable")
        return {"accepted": True}

    def check_telemetry_order(self, message):
        if message.message_id in self.telemetry_ids or message.boot_id in self.retired_boots:
            raise ValueError("duplicate or previously retired telemetry")
        previous = self.telemetry
        if previous is None:
            return
        if message.timestamp_utc <= previous.timestamp_utc:
            raise ValueError("out-of-order telemetry timestamp")
        if message.boot_id == previous.boot_id:
            if message.sequence_number <= previous.sequence_number:
                raise ValueError("out-of-order telemetry sequence")
        elif previous.boot_id is not None:
            self.retired_boots.append(previous.boot_id)

    def event(self, code, correlation_id):
        event = SystemEvent(schema_version="1.0", correlation_id=correlation_id,
                            source=self.edge_id, code=code,
                            timestamp_utc=datetime.now(timezone.utc))
        self.broker.publish("system/events", event.model_dump_json(), qos=1)
        print(event.model_dump_json(), flush=True)

    def check_expiry(self, now):
        with self.lock:
            active = self.active_allocation
            if active is not None and now >= active[0]:
                # The PLC independently enforces the same expiry even during a partition.
                self.active_allocation = None
                self.event("EDGE_FALLBACK_TTL", active[1])

    def watchdog(self):
        while True:
            self.check_expiry(datetime.now(timezone.utc))
            sleep(0.2)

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
                or self.telemetry.temperature_c >= 50
            ):
                return
            safe_power = min(message.allocated_power_kw, self.telemetry.requested_power_kw, 15)
            temperature = self.telemetry.temperature_c
            thermal_cap = 6 if temperature >= 40 else 15
            if temperature >= 45:
                thermal_cap = 3
            power = min(safe_power, thermal_cap)
            expiry = min(message.valid_until, now + timedelta(seconds=10))
            result = self.command(power, expiry)
            self.active_allocation = (expiry, message.correlation_id) if result["applied_power_kw"] > 0 else None
            if result["applied_power_kw"] < power:
                self.event("LOCAL_PLC_POWER_LIMIT", message.correlation_id)
            elif power < safe_power:
                self.event("LOCAL_THERMAL_DERATING", message.correlation_id)
            self.seen.append(message.allocation_id)
            self.last_issued = message.issued_at
            receipt = AppliedPower(schema_version="1.0", correlation_id=message.correlation_id,
                                   device_id=self.device_id, timestamp_utc=datetime.now(timezone.utc),
                                   allocation_id=message.allocation_id, edge_received_at=message.edge_received_at,
                                   applied_power_kw=result["applied_power_kw"])
            self.broker.publish(f"ev/{self.device_id}/applied", receipt.model_dump_json(), qos=1)

    def stop(self, payload):
        message = StopCommand.model_validate_json(payload)
        now = datetime.now(timezone.utc)
        with self.lock:
            if message.device_id == self.device_id and self.last_issued < message.issued_at <= now:
                self.command(0, now)
                self.active_allocation = None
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
    Thread(target=edge.watchdog, daemon=True).start()
    serve(8081, {"/telemetry": edge.receive_telemetry})


if __name__ == "__main__":
    main()
