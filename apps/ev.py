"""Emit distinct synthetic EV telemetry profiles."""

from datetime import datetime, timezone
from itertools import cycle
import json
from pathlib import Path
import os
import time
from uuid import uuid4

from apps.lab_io import post
from packages.mqtt_contracts import Telemetry

NASA_BATTERIES = {"01": "B0005", "02": "B0006", "03": "B0018"}
PROFILES = {"01": (23, 96, 28, 15), "02": (68, 81, 39, 10), "03": (46, 94, 31, 14)}


def nasa_replay(path, battery):
    readings = json.loads(Path(path).read_text())[battery]
    if not readings:
        raise ValueError(f"no NASA cycles for {battery}")
    return cycle(readings)


def source_fields(replay, profile, slot, sequence):
    soc, soh, temperature, _power = profile
    if replay is None:
        return {
            "voltage_v": 3.87, "current_a": 2.1,
            "temperature_c": temperature + (9 if slot == "02" and sequence % 10 >= 8 else 0),
            "soc_percent": soc, "estimated_soh_percent": soh, "current_capacity_ah": soh / 50,
            "nominal_capacity_ah": 2, "data_source": "SYNTHETIC_DEMO",
        }
    sample = next(replay)
    capacity = sample["capacity_ah"]
    nominal = sample["nominal_capacity_ah"]
    return {
        "voltage_v": sample["voltage_v"], "current_a": sample["current_a"],
        "temperature_c": sample["temperature_c"], "soc_percent": 100,
        "estimated_soh_percent": min(100, 100 * capacity / nominal),
        "current_capacity_ah": capacity, "nominal_capacity_ah": nominal,
        "data_source": "BATTERY_DATASET_REPLAY",
    }


def main():
    slot = os.environ["EV_SLOT"]
    profile = PROFILES[slot]
    power = profile[3]
    mode = os.environ.get("EV_DATA_MODE", "synthetic")
    if mode not in {"synthetic", "nasa"}:
        raise ValueError("EV_DATA_MODE must be synthetic or nasa")
    replay = nasa_replay("data/processed/nasa-replay.json", NASA_BATTERIES[slot]) if mode == "nasa" else None
    sequence = 0
    boot_id = uuid4()
    delay = 1
    while True:
        message = Telemetry(
            schema_version="1.0",
            correlation_id=uuid4(),
            message_id=uuid4(),
            boot_id=boot_id,
            sequence_number=sequence,
            device_id=f"EV-{slot}",
            device_type="EV_BATTERY_CHARGING_CONTROLLER",
            edge_id=f"EDGE-{slot}",
            timestamp_utc=datetime.now(timezone.utc),
            requested_power_kw=power,
            max_allowed_power_kw=power,
            charging_state="REQUESTING",
            **source_fields(replay, profile, slot, sequence),
        )
        try:
            post(f"https://edge-{slot}:8081/telemetry", message.model_dump(mode="json"))
        except OSError as error:
            print(f"Edge unavailable: {error}", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 15)
        else:
            delay = 1
            time.sleep(3 if slot == "03" and sequence % 5 == 0 else 1)
        sequence += 1


if __name__ == "__main__":
    main()
