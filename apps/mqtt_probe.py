"""Measure round trip through the lab broker using an isolated probe topic."""

import argparse
import json
import os
from queue import Empty, Queue
from statistics import quantiles
from threading import Event
from time import monotonic
from uuid import uuid4

import paho.mqtt.client as mqtt


def run(count):
    ready = Event()
    messages = Queue()
    topic = f"system/experiments/probe/{uuid4().hex}"
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(os.environ["MQTT_USERNAME"], os.environ["MQTT_PASSWORD"])

    def connected(broker, _userdata, _flags, reason, _properties):
        if not reason.is_failure:
            broker.subscribe(topic, qos=1)

    client.on_connect = connected
    client.on_subscribe = lambda *_: ready.set()
    client.on_message = lambda _client, _userdata, packet: messages.put(packet.payload)
    client.connect("mqtt-broker", 1883, 10)
    client.loop_start()
    results = []
    try:
        if not ready.wait(5):
            raise TimeoutError("probe subscription not available")
        for index in range(count):
            payload = str(index).encode()
            begin = monotonic()
            client.publish(topic, payload, qos=1)
            deadline = begin + 2
            try:
                while monotonic() < deadline:
                    reply = messages.get(timeout=max(0, deadline - monotonic()))
                    if reply == payload:
                        results.append((monotonic() - begin) * 1000)
                        break
            except Empty:
                continue
    finally:
        client.disconnect()
        client.loop_stop()

    cuts = quantiles(results, n=100, method="inclusive") if len(results) > 1 else None
    return {
        "probes": count,
        "received": len(results),
        "timeout_ratio": (count - len(results)) / count,
        "rtt_ms": {f"p{p}": round(cuts[p - 1], 3) if cuts else None for p in (50, 95, 99)},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=100, choices=range(2, 501), metavar="2..500")
    print(json.dumps(run(parser.parse_args().count)))
