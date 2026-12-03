from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from uuid import uuid4

import psycopg
import test_contracts

from apps.fog import Fog
from packages.mqtt_contracts import Allocation, AppliedPower, Telemetry


class FogTests(TestCase):
    def setUp(self):
        fixtures = test_contracts.ContractTests()
        fixtures.setUp()
        self.sample = Telemetry.model_validate(dict(fixtures.telemetry, timestamp_utc=datetime.now(timezone.utc)))
        self.client = Mock()
        self.client.publish.return_value.rc = 0
        self.fog = Fog(self.client)

    def packet(self, payload, topic="ev/EV-01/telemetry", retain=False):
        return SimpleNamespace(topic=topic, payload=payload, retain=retain)

    def test_filters_wrong_retained_duplicate_and_aged_telemetry(self):
        payload = self.sample.model_dump_json()
        self.fog.receive(None, None, self.packet(payload, topic="ev/EV-02/telemetry"))
        self.fog.receive(None, None, self.packet(payload, retain=True))
        self.fog.receive(None, None, self.packet(b"invalid"))
        aged = self.sample.model_copy(update={"timestamp_utc": self.sample.timestamp_utc - timedelta(seconds=15)})
        self.fog.receive(None, None, self.packet(aged.model_dump_json()))
        self.assertEqual(self.fog.samples, {})
        for _ in range(2):
            self.fog.receive(None, None, self.packet(payload))
        self.assertEqual(self.fog.samples, {"EV-01": self.sample})

    def test_commands_are_not_published_if_persistence_fails(self):
        self.fog.samples["EV-01"] = self.sample
        with patch.object(self.fog, "persist", side_effect=psycopg.OperationalError):
            with self.assertRaises(psycopg.OperationalError):
                self.fog.cycle()
        self.client.publish.assert_not_called()

    def test_allocation_retains_correlation_and_database_arguments(self):
        self.fog.samples["EV-01"] = self.sample
        db = MagicMock()
        with patch("apps.fog.lab_database", return_value=db):
            self.fog.cycle()
        cursor = db.__enter__.return_value.cursor.return_value.__enter__.return_value
        self.assertEqual(cursor.execute.call_count, 3)
        topic, payload = self.client.publish.call_args.args
        allocation = Allocation.model_validate_json(payload)
        self.assertEqual(topic, "fog/allocation/EV-01")
        self.assertEqual(allocation.correlation_id, self.sample.correlation_id)
        self.assertEqual(allocation.allocated_power_kw, self.sample.requested_power_kw)

    def test_applied_receipt_binds_report_to_matching_unexpired_allocation(self):
        receipt = AppliedPower(
            schema_version="1.0", correlation_id=uuid4(), device_id="EV-01",
            timestamp_utc=datetime.now(timezone.utc), allocation_id=uuid4(), applied_power_kw=4,
        )
        db = MagicMock()
        with patch("apps.fog.lab_database", return_value=db):
            self.fog.receive(None, None, self.packet(receipt.model_dump_json(), topic="ev/EV-02/applied"))
            self.fog.receive(None, None, self.packet(receipt.model_dump_json(), topic="ev/EV-01/applied"))
        execute = db.__enter__.return_value.execute
        execute.assert_called_once()
        sql, args = execute.call_args.args
        self.assertIn("applied_power_kw IS NULL", sql)
        self.assertIn("BETWEEN issued_at AND valid_until", sql)
        self.assertIn("INSERT INTO network_metrics", sql)
        self.assertEqual(args[:5], (4, receipt.allocation_id, "EV-01", receipt.timestamp_utc, 4))
