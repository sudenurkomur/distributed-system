from datetime import datetime, timezone
from random import Random
from unittest import TestCase
from uuid import uuid4

from apps.allocation import Candidate, allocate
from packages.mqtt_contracts import Telemetry


def candidate(index, power, temp=25, age=0, soc=50):
    return Candidate(
        Telemetry(
            schema_version="1.0", correlation_id=uuid4(), message_id=uuid4(),
            sequence_number=0, device_id=f"EV-{index:02}", edge_id=f"EDGE-{index:02}",
            device_type="EV_BATTERY_CHARGING_CONTROLLER",
            timestamp_utc=datetime.now(timezone.utc), voltage_v=4, current_a=2,
            temperature_c=temp, soc_percent=soc, estimated_soh_percent=95,
            requested_power_kw=power, max_allowed_power_kw=power,
            charging_state="REQUESTING", data_source="SYNTHETIC_DEMO",
        ),
        seconds_since_heartbeat=age,
    )


class AllocationTests(TestCase):
    def test_satisfies_safe_load_under_budget(self):
        result = allocate([candidate(1, 10), candidate(2, 14)])
        self.assertEqual([decision.watts for decision in result.values()], [10_000, 14_000])

    def test_budget_and_safety_invariants_across_generated_inputs(self):
        rng = Random(30)
        for _ in range(200):
            examples = [
                candidate(i, rng.randrange(16), rng.randrange(20, 56), rng.randrange(14), rng.randrange(101))
                for i in range(1, rng.randrange(2, 15))
            ]
            outcome = allocate(examples)
            self.assertEqual(outcome, allocate(reversed(examples)))
            self.assertLessEqual(sum(decision.watts for decision in outcome.values()), 30_000)
            for example in examples:
                telemetry = example.telemetry
                watts = outcome[telemetry.device_id].watts
                self.assertGreaterEqual(watts, 0)
                self.assertLessEqual(watts, telemetry.requested_power_kw * 1000)
                if telemetry.temperature_c >= 50 or example.seconds_since_heartbeat > 10:
                    self.assertEqual(watts, 0)
