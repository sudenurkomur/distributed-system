"""Verify the station projection through the running Compose dashboard."""
import argparse
import json
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8080")
    args = parser.parse_args()
    endpoint = args.url.rstrip("/") + "/api/v1/stations/live"
    deadline = monotonic() + 100
    while monotonic() < deadline:
        try:
            with urlopen(endpoint, timeout=4) as response:
                data = json.load(response)
        except URLError:
            sleep(1)
            continue
        stations = data["stations"]
        if data["enabled"] and len(stations) == 3 and all(station["exited"] > 0 for station in stations):
            assert {station["station_id"] for station in stations} == {"IST-01", "IST-02", "IST-03"}
            for station in stations:
                stages = [visit["stage"] for visit in station["visits"]]
                assert station["entered"] - station["exited"] == sum(stage != "waiting" for stage in stages)
                assert station["charging"] == stages.count("charging")
                assert station["simulated_power_kw"] == 7 * station["charging"]
                print(station["station_id"], "entered", station["entered"], "exited", station["exited"])
            return
        sleep(1)
    raise SystemExit("Kafka station projection did not produce a completed visit at every station")


if __name__ == "__main__":
    main()
