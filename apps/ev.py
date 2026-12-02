"""Emit distinct synthetic EV telemetry profiles."""

from datetime import datetime, timezone
import os
import time
from uuid import uuid4

from apps.lab_io import post
from packages.mqtt_contracts import Telemetry

PROFILES = {"01": (23, 96, 28, 15), "02": (68, 81, 39, 10), "03": (46, 94, 31, 14)}


def main():
    slot = os.environ["EV_SLOT"]
    soc, soh, temperature, power = PROFILES[slot]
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
            voltage_v=3.87,
            current_a=2.1,
            temperature_c=temperature + (9 if slot == "02" and sequence % 10 >= 8 else 0),
            soc_percent=soc,
            estimated_soh_percent=soh,
            current_capacity_ah=soh / 50,
            nominal_capacity_ah=2,
            requested_power_kw=power,
            max_allowed_power_kw=power,
            charging_state="REQUESTING",
            data_source="SYNTHETIC_DEMO",
        )
        try:
            post(f"http://edge-{slot}:8081/telemetry", message.model_dump(mode="json"))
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
