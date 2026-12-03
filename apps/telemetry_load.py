"""Bounded telemetry workload for the isolated Docker lab broker and Fog."""

import argparse
from datetime import datetime, timezone
import json
import os
from queue import Empty, Queue
from statistics import quantiles
from threading import Event
from time import monotonic
from uuid import uuid4

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from packages.mqtt_contracts import Allocation, Telemetry


def payload(slot):
    identifier = uuid4()
    return Telemetry(schema_version="1.0", message_id=identifier, correlation_id=identifier,
                     device_id=f"EV-{slot}", edge_id=f"EDGE-{slot}", sequence_number=0,
                     device_type="EV_BATTERY_CHARGING_CONTROLLER", timestamp_utc=datetime.now(timezone.utc),
                     voltage_v=3.8, current_a=2.1, temperature_c=28, soc_percent=30,
                     estimated_soh_percent=95, requested_power_kw=3, max_allowed_power_kw=3,
                     charging_state="REQUESTING", data_source="SYNTHETIC_DEMO")


def verify_load(count):
    ready, responses = Event(), Queue()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(os.environ["MQTT_USERNAME"], os.environ["MQTT_PASSWORD"])

    def connected(broker, _data, _flags, reason, _properties):
        if not reason.is_failure:
            broker.subscribe("fog/allocation/+", qos=1)

    client.on_connect = connected
    client.on_subscribe = lambda *_: ready.set()
    client.on_message = lambda _client, _data, packet: responses.put(packet.payload)
    client.connect("mqtt-broker", 1883, 10)
    client.loop_start()
    try:
        if not ready.wait(5):
            raise TimeoutError("Allocation subscription did not start")
        sent = {}
        for slot in range(101, 101 + count):
            message = payload(slot)
            sent[message.correlation_id] = monotonic()
            publication = client.publish(f"ev/{message.device_id}/telemetry", message.model_dump_json(), qos=1)
            if publication.rc != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError("Telemetry could not be queued")
        received = []
        deadline = monotonic() + 16
        while sent and monotonic() < deadline:
            try:
                response = Allocation.model_validate_json(responses.get(timeout=max(0, deadline - monotonic())))
            except Empty:
                break
            except ValidationError:
                continue
            started = sent.pop(response.correlation_id, None)
            if started is not None:
                received.append((monotonic() - started) * 1000)
        if sent:
            raise RuntimeError(f"Only {len(received)}/{count} EVs received a correlated allocation")
        cuts = quantiles(received, n=100, method="inclusive")
        return {"devices": count, "correlated_allocations": len(received),
                "round_trip_p95_ms": round(cuts[94], 2)}
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--devices", type=int, choices=(3, 10, 50, 100), required=True)
    print(json.dumps(verify_load(parser.parse_args().devices)))
