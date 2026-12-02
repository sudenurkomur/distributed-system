"""Run nonoverlapping Fog allocation cycles and persist decisions before publishing."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from threading import Lock
from time import monotonic, sleep
from uuid import uuid4

import paho.mqtt.client as mqtt
import psycopg
from pydantic import ValidationError

from apps.allocation import Candidate, allocate
from packages.mqtt_contracts import Allocation, Telemetry

CYCLE_SECONDS = 5
COMMAND_TTL = 4


class Fog:
    def __init__(self, client):
        self.client = client
        self.lock = Lock()
        self.samples = {}
        self.wait_started = {}

    def ingest(self, _client, _userdata, packet):
        try:
            message = Telemetry.model_validate_json(packet.payload)
        except ValidationError:
            return
        if packet.retain or packet.topic != f"ev/{message.device_id}/telemetry":
            return
        now = datetime.now(timezone.utc)
        if abs((now - message.timestamp_utc).total_seconds()) > 10:
            return
        with self.lock:
            existing = self.samples.get(message.device_id)
            if existing is None or message.timestamp_utc > existing.timestamp_utc:
                self.samples[message.device_id] = message

    def cycle(self):
        with self.lock:
            samples = self.samples.copy()
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=COMMAND_TTL)
        candidates = []
        for device, sample in samples.items():
            if sample.requested_power_kw:
                self.wait_started.setdefault(device, issued_at)
            else:
                self.wait_started.pop(device, None)
            age = (issued_at - sample.timestamp_utc).total_seconds()
            wait = (issued_at - self.wait_started.get(device, issued_at)).total_seconds()
            candidates.append(Candidate(sample, age, wait))
        if not candidates:
            return

        decisions = allocate(candidates)
        total = Decimal(sum(decision.watts for decision in decisions.values())) / 1000
        if total > 30:
            raise RuntimeError("station budget violation")
        messages = [
            Allocation(
                schema_version="1.0",
                correlation_id=samples[device].correlation_id,
                allocation_id=uuid4(),
                device_id=device,
                allocated_power_kw=Decimal(decision.watts) / 1000,
                station_capacity_kw=30,
                total_allocated_kw=total,
                algorithm_version="weighted-fair-v1",
                reason_codes=list(decision.reasons),
                issued_at=issued_at,
                valid_until=expires_at,
            )
            for device, decision in decisions.items()
        ]
        self.persist(messages, decisions, samples)
        for message in messages:
            if not message.is_valid_at(datetime.now(timezone.utc)):
                break
            info = self.client.publish(
                f"fog/allocation/{message.device_id}", message.model_dump_json(), qos=1
            )
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                break
            if message.allocated_power_kw:
                self.wait_started[message.device_id] = issued_at
        print(f"Fog cycle recorded {len(messages)} decisions, total={total} kW", flush=True)

    @staticmethod
    def persist(messages, decisions, samples):
        with psycopg.connect(
            host="timescaledb", dbname="ev_lab", user="ev_lab",
            password=os.environ["POSTGRES_PASSWORD"], connect_timeout=2,
            options="-c statement_timeout=2000",
        ) as connection, connection.cursor() as cursor:
            for message in messages:
                sample = samples[message.device_id]
                cursor.execute(
                    """INSERT INTO devices
                       (device_id, device_type, edge_id, status, data_source, last_seen_at)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (device_id) DO UPDATE SET
                       status = EXCLUDED.status, last_seen_at = EXCLUDED.last_seen_at
                       WHERE devices.last_seen_at <= EXCLUDED.last_seen_at""",
                    (sample.device_id, sample.device_type, sample.edge_id, sample.charging_state.value,
                     sample.data_source, sample.timestamp_utc),
                )
                cursor.execute(
                    """INSERT INTO telemetry
                       (time, device_id, sequence_number, voltage_v, current_a, temperature_c,
                        soc_percent, soh_percent, requested_power_kw, message_id, correlation_id, data_source)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    (sample.timestamp_utc, sample.device_id, sample.sequence_number, sample.voltage_v,
                     sample.current_a, sample.temperature_c, sample.soc_percent, sample.estimated_soh_percent,
                     sample.requested_power_kw, sample.message_id, sample.correlation_id, sample.data_source),
                )
                cursor.execute(
                    """INSERT INTO allocations
                       (allocation_id, device_id, requested_power_kw, allocated_power_kw,
                        priority_score, reason_codes, issued_at, valid_until, algorithm_version)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (message.allocation_id, sample.device_id, sample.requested_power_kw,
                     message.allocated_power_kw, decisions[sample.device_id].score,
                     message.reason_codes, message.issued_at, message.valid_until,
                     message.algorithm_version),
                )


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fog-coordinator")
    client.username_pw_set(os.environ["MQTT_USERNAME"], os.environ["MQTT_PASSWORD"])
    client.reconnect_delay_set(min_delay=1, max_delay=15)
    fog = Fog(client)

    def connected(broker, _userdata, _flags, reason_code, _properties):
        if not reason_code.is_failure:
            broker.subscribe("ev/+/telemetry", qos=1)

    client.on_connect = connected
    client.on_message = fog.ingest
    client.connect_async("mqtt-broker", 1883, keepalive=15)
    client.loop_start()
    while True:
        begin = monotonic()
        if client.is_connected():
            try:
                fog.cycle()
            except psycopg.Error as error:
                print(f"Fog persistence unavailable: {type(error).__name__}", flush=True)
        sleep(max(0, CYCLE_SECONDS - (monotonic() - begin)))


if __name__ == "__main__":
    main()
