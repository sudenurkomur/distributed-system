from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

from apps.plc import Charger


class ChargerTests(TestCase):
    def test_applies_valid_command_and_fault_shuts_it_down(self):
        charger = Charger()
        future = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat()
        command = {"power_kw": 5, "valid_until": future}
        self.assertEqual(charger.apply(command)["applied_power_kw"], 5)
        self.assertEqual(charger.set_fault({"enabled": True}), {"fault": True})
        self.assertEqual(charger.apply(command)["applied_power_kw"], 0)

    def test_expired_command_has_zero_power(self):
        charger = Charger()
        previous = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.assertEqual(charger.apply({"power_kw": 5, "valid_until": previous})["applied_power_kw"], 0)

    def test_rejects_over_limit_and_non_finite_commands(self):
        charger = Charger()
        future = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat()
        for power in (16, float("nan"), -1):
            with self.subTest(power=power), self.assertRaises(ValueError):
                charger.apply({"power_kw": power, "valid_until": future})

    def test_watchdog_stops_power_and_limits_energy_to_command_window(self):
        with patch("apps.plc.monotonic", side_effect=[100, 100, 113, 200]):
            charger = Charger()
            future = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
            charger.apply({"power_kw": 9, "valid_until": future})
            expected = {"applied_power_kw": 0.0, "energy_kwh": 0.025, "fault": False}
            self.assertEqual(charger.snapshot(), expected)
            self.assertEqual(charger.snapshot(), expected)
