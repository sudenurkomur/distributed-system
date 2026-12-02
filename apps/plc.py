"""Simulated charger with an independent expiry and energy accounting."""

from datetime import datetime, timezone
from math import isfinite
from threading import Lock
from time import monotonic

from apps.lab_io import serve


class Charger:
    def __init__(self):
        self.lock = Lock()
        self.power = 0.0
        self.energy = 0.0
        self.updated = monotonic()
        self.expiry = self.updated
        self.fault = False

    def apply(self, body):
        power = float(body["power_kw"])
        expiry = datetime.fromisoformat(body["valid_until"])
        if not isfinite(power) or not 0 <= power <= 15 or expiry.tzinfo is None:
            raise ValueError("invalid command")
        with self.lock:
            now = monotonic()
            self.energy += self.power * max(0, min(now, self.expiry) - self.updated) / 3600
            self.updated = now
            ttl = (expiry - datetime.now(timezone.utc)).total_seconds()
            self.expiry = now + max(0, min(ttl, 10))
            self.power = power if ttl > 0 and not self.fault else 0
            result = {"applied_power_kw": self.power, "energy_kwh": self.energy}
            print(result, flush=True)
            return result

    def set_fault(self, body):
        if type(body["enabled"]) is not bool:
            raise ValueError("expected boolean")
        with self.lock:
            now = monotonic()
            self.energy += self.power * max(0, min(now, self.expiry) - self.updated) / 3600
            self.updated = now
            self.fault = body["enabled"]
            if self.fault:
                self.power = 0.0
        return {"fault": self.fault}


if __name__ == "__main__":
    charger = Charger()
    serve(5020, {"/command": charger.apply, "/fault": charger.set_fault})
