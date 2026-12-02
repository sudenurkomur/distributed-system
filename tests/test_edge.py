from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

import test_contracts
from apps.edge import Edge
from packages.mqtt_contracts import Allocation, Telemetry


class EdgeSafetyTests(TestCase):
    def setUp(self):
        fixtures = test_contracts.ContractTests()
        fixtures.setUp()
        now = datetime.now(timezone.utc)
        self.telemetry = dict(fixtures.telemetry, timestamp_utc=now, boot_id=uuid4())
        self.allocation = dict(fixtures.allocation, issued_at=now - timedelta(seconds=1),
                               valid_until=now + timedelta(seconds=3))
        self.broker = Mock()
        self.broker.publish.return_value.rc = 0
        self.edge = Edge("01", self.broker)
        self.edge.command = Mock(return_value={"applied_power_kw": 6})

    def test_out_of_order_sample_rejected_and_new_boot_accepted(self):
        self.edge.receive_telemetry(self.telemetry)
        later = self.telemetry["timestamp_utc"] + timedelta(milliseconds=10)
        same_boot = dict(self.telemetry, timestamp_utc=later, message_id=uuid4(), sequence_number=1)
        with self.assertRaisesRegex(ValueError, "sequence"):
            self.edge.receive_telemetry(same_boot)
        new_boot = dict(same_boot, boot_id=uuid4())
        self.assertTrue(self.edge.receive_telemetry(new_boot)["accepted"])
        with self.assertRaisesRegex(ValueError, "retired"):
            self.edge.receive_telemetry(dict(same_boot, message_id=uuid4(), timestamp_utc=later + timedelta(milliseconds=1)))

    def test_commands_are_derated_deduplicated_and_expiry_logged(self):
        self.edge.receive_telemetry(dict(self.telemetry, temperature_c=44))
        message = Allocation.model_validate(self.allocation)
        for _ in range(2):
            self.edge.allocation(message.model_dump_json())
        self.edge.command.assert_called_once()
        self.assertEqual(self.edge.command.call_args.args[0], 6)
        self.edge.check_expiry(message.valid_until)
        self.edge.check_expiry(message.valid_until)
        codes = [call.args[1] for call in self.broker.publish.call_args_list if call.args[0] == "system/events"]
        self.assertEqual(len(codes), 2)
        self.assertIn("LOCAL_THERMAL_DERATING", codes[0])
        self.assertIn("EDGE_FALLBACK_TTL", codes[1])

    def test_critical_temperature_stops_even_if_mqtt_is_down(self):
        self.broker.publish.return_value.rc = 4
        with self.assertRaises(OSError):
            self.edge.receive_telemetry(dict(self.telemetry, temperature_c=51))
        self.edge.command.assert_called_once()
        self.assertEqual(self.edge.command.call_args.args[0], 0)

    def test_expired_and_stale_commands_do_not_reach_plc(self):
        self.edge.receive_telemetry(self.telemetry)
        past = datetime.now(timezone.utc) - timedelta(seconds=10)
        expired = dict(self.allocation, issued_at=past, valid_until=past+timedelta(seconds=1))
        self.edge.allocation(Allocation.model_validate(expired).model_dump_json())
        with patch("apps.edge.monotonic", return_value=self.edge.last_sample + 6):
            self.edge.allocation(Allocation.model_validate(self.allocation).model_dump_json())
        self.edge.command.assert_not_called()

    def test_old_schema_without_boot_id_is_valid(self):
        self.assertIsNone(Telemetry.model_validate(dict(self.telemetry, boot_id=None)).boot_id)
