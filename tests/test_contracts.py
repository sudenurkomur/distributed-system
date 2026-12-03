from datetime import datetime, timezone
import unittest
from uuid import uuid4

from pydantic import ValidationError

from packages.mqtt_contracts import Allocation, TOPICS, Telemetry


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.telemetry = {
            "schema_version": "1.0",
            "correlation_id": str(uuid4()),
            "message_id": str(uuid4()),
            "sequence_number": 12,
            "device_id": "EV-01",
            "device_type": "EV_BATTERY_CHARGING_CONTROLLER",
            "edge_id": "EDGE-01",
            "timestamp_utc": "2026-01-01T00:00:00Z",
            "voltage_v": 3.87,
            "current_a": 2.1,
            "temperature_c": 31.2,
            "soc_percent": 32,
            "estimated_soh_percent": 87,
            "requested_power_kw": 12,
            "max_allowed_power_kw": 15,
            "charging_state": "REQUESTING",
            "data_source": "SYNTHETIC_DEMO",
        }
        self.allocation = {
            "schema_version": "1.0",
            "correlation_id": str(uuid4()),
            "allocation_id": str(uuid4()),
            "device_id": "EV-01",
            "allocated_power_kw": 12,
            "station_capacity_kw": 30,
            "total_allocated_kw": 28,
            "algorithm_version": "weighted-fair-v1",
            "reason_codes": ["LOW_SOC_PRIORITY"],
            "issued_at": "2026-01-01T00:00:00Z",
            "valid_until": "2026-01-01T00:00:05Z",
        }

    def test_telemetry_json_round_trip(self):
        message = Telemetry.model_validate(self.telemetry)
        self.assertEqual(message, Telemetry.model_validate_json(message.model_dump_json()))

    def test_telemetry_rejects_missing_fields(self):
        del self.telemetry["sequence_number"]
        with self.assertRaises(ValidationError):
            Telemetry.model_validate(self.telemetry)

    def test_telemetry_rejects_invalid_values(self):
        for field, value in {
            "device_id": "EDGE-01",
            "timestamp_utc": "2026-01-01T00:00:00",
            "soc_percent": 101,
            "requested_power_kw": 16,
            "sequence_number": -1,
            "current_a": float("inf"),
        }.items():
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Telemetry.model_validate(dict(self.telemetry, **{field: value}))

    def test_allocation_caps_and_validity(self):
        message = Allocation.model_validate(self.allocation)
        for second, valid in [(0, True), (4, True), (5, False)]:
            instant = datetime(2026, 1, 1, 0, 0, second, tzinfo=timezone.utc)
            self.assertEqual(message.is_valid_at(instant), valid)
        self.assertEqual(message, Allocation.model_validate_json(message.model_dump_json()))

    def test_allocation_rejects_invalid_totals_and_windows(self):
        for changes in [
            {"total_allocated_kw": 31},
            {"allocated_power_kw": 29},
            {"station_capacity_kw": 31},
            {"valid_until": self.allocation["issued_at"]},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                Allocation.model_validate(dict(self.allocation, **changes))

    def test_only_status_is_retained(self):
        self.assertEqual([name for name, (_, _, retained) in TOPICS.items() if retained], ["status"])
