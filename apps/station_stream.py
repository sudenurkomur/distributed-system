"""Produce simulated station events and project Kafka snapshots into Redis."""

from datetime import datetime, timezone
import json
import logging
import os
import sys
from time import sleep
from uuid import uuid4

from confluent_kafka import Consumer, Producer
from redis import Redis

from packages.station_stream import KEY_PREFIX, STATE_TTL, STATIONS, TOPIC, StationState, sample

LOG = logging.getLogger(__name__)


def station_events(run_id, elapsed):
    for index, station in enumerate(STATIONS):
        state, transitions = sample(station, elapsed, index * 4)
        records = [(kind, {"vehicle_id": vehicle, "visit_id": f"{run_id}:{visit_id}"})
                   for kind, vehicle, visit_id in transitions]
        records.append(("station_snapshot", {"state": state.model_dump()}))
        for sequence, (kind, payload) in enumerate(records):
            yield {"schema_version": 1, "type": kind, "station_id": station,
                   "event_id": f"{run_id}:{station}:{elapsed}:{sequence}",
                   "timestamp": datetime.now(timezone.utc).isoformat(), **payload}


def publish_batch(producer, run_id, elapsed):
    errors = []

    def on_delivery(error, _message):
        if error is not None:
            errors.append(error)

    for event in station_events(run_id, elapsed):
        producer.produce(TOPIC, key=event["station_id"], value=json.dumps(event),
                         on_delivery=on_delivery)
    if producer.flush(6) or errors:
        raise RuntimeError(f"Kafka could not deliver station events: {errors}")


def publish(bootstrap):
    producer = Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True,
                         "message.timeout.ms": 5000})
    run_id = uuid4().hex
    elapsed = 0
    while True:
        publish_batch(producer, run_id, elapsed)
        elapsed += 1
        sleep(1)


def update_projection(redis, event):
    if event["type"] != "station_snapshot":
        return
    state = StationState.model_validate(event["state"])
    if state.station_id not in STATIONS or state.station_id != event["station_id"]:
        return
    timestamp = datetime.fromisoformat(event["timestamp"])
    remaining = STATE_TTL - (datetime.now(timezone.utc) - timestamp).total_seconds()
    if remaining >= 1:
        redis.set(KEY_PREFIX + state.station_id, state.model_dump_json(), ex=int(remaining))


def project(bootstrap):
    redis = Redis(host="redis", password=os.environ["REDIS_PASSWORD"],
                  socket_connect_timeout=2, socket_timeout=2)
    consumer = Consumer({"bootstrap.servers": bootstrap, "group.id": "station-dashboard-v1",
                         "auto.offset.reset": "earliest", "enable.auto.commit": False})
    consumer.subscribe([TOPIC])
    try:
        while True:
            message = consumer.poll(1)
            if message is None:
                continue
            if message.error():
                LOG.warning("Kafka poll: %s", message.error())
                continue
            update_projection(redis, json.loads(message.value()))
            consumer.commit(message=message, asynchronous=False)
    finally:
        consumer.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    {"producer": publish, "projector": project}[sys.argv[1]](os.environ["KAFKA_BOOTSTRAP_SERVERS"])
