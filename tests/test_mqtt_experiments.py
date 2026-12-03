"""Exercise the bounded lab measurements with deterministic broker callbacks."""

from datetime import timedelta
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from apps import mqtt_probe, telemetry_load
from packages.mqtt_contracts import Allocation, Telemetry


class LocalBroker:
    def __init__(self, reply, *, available=True, publish_rc=0):
        self.reply = reply
        self.available = available
        self.publish_rc = publish_rc
        self.subscriptions = []
        self.publications = []
        self.cleanup = []

    def username_pw_set(self, *_):
        pass

    def connect(self, *_):
        self.on_connect(self, None, None, SimpleNamespace(is_failure=not self.available), None)

    def subscribe(self, topic, qos):
        self.subscriptions.append((topic, qos))
        self.on_subscribe()

    def loop_start(self):
        pass

    def publish(self, topic, payload, qos):
        self.publications.append((topic, qos))
        for response in self.reply(payload):
            self.on_message(self, None, SimpleNamespace(payload=response))
        return SimpleNamespace(rc=self.publish_rc)

    def disconnect(self):
        self.cleanup.append("disconnect")

    def loop_stop(self):
        self.cleanup.append("stop")


class MqttExperimentTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(mqtt_probe.os.environ, {"MQTT_USERNAME": "test", "MQTT_PASSWORD": "test"}))

    def test_probe_discards_stale_replies_and_measures_each_echo(self):
        broker = LocalBroker(lambda payload: [b"stale", payload])
        with patch.object(mqtt_probe.mqtt, "Client", return_value=broker):
            result = mqtt_probe.run(3)
        self.assertEqual(result["received"], 3)
        self.assertEqual(result["timeout_ratio"], 0)
        self.assertGreaterEqual(result["rtt_ms"]["p99"], result["rtt_ms"]["p50"])
        self.assertEqual(broker.publications, broker.subscriptions * 3)
        self.assertEqual(broker.cleanup, ["disconnect", "stop"])

    def test_load_matches_correlations_and_ignores_invalid_or_unrelated_replies(self):
        def allocation(raw):
            telemetry = Telemetry.model_validate_json(raw)
            now = telemetry.timestamp_utc
            response = Allocation(
                schema_version="1.0", correlation_id=telemetry.correlation_id, allocation_id=uuid4(),
                device_id=telemetry.device_id, issued_at=now,
                valid_until=now + timedelta(seconds=10), allocated_power_kw=3,
                station_capacity_kw=30, total_allocated_kw=3, algorithm_version="test", reason_codes=["TEST"],
            ).model_dump(mode="json")
            unrelated = {**response, "correlation_id": str(uuid4())}
            return [b"invalid", json.dumps(unrelated).encode(), json.dumps(response).encode()]

        broker = LocalBroker(allocation)
        with patch.object(telemetry_load.mqtt, "Client", return_value=broker):
            result = telemetry_load.verify_load(3)
        self.assertEqual(result["correlated_allocations"], 3)
        self.assertEqual(broker.subscriptions, [("fog/allocation/+", 1)])
        self.assertEqual([topic for topic, _ in broker.publications],
                         [f"ev/EV-{slot}/telemetry" for slot in range(101, 104)])
        self.assertEqual(broker.cleanup, ["disconnect", "stop"])

    def test_probe_and_load_clean_up_when_subscription_is_unavailable(self):
        for module, measure in [(mqtt_probe, mqtt_probe.run), (telemetry_load, telemetry_load.verify_load)]:
            broker = LocalBroker(lambda _: [], available=False)
            with (
                self.subTest(module=module.__name__),
                patch.object(module.mqtt, "Client", return_value=broker),
                patch.object(module, "Event") as ready,
            ):
                ready.return_value.wait.return_value = False
                with self.assertRaises(TimeoutError):
                    measure(3)
                self.assertEqual(broker.cleanup, ["disconnect", "stop"])

    def test_load_fails_if_the_broker_cannot_queue_telemetry(self):
        broker = LocalBroker(lambda _: [], publish_rc=1)
        with patch.object(telemetry_load.mqtt, "Client", return_value=broker):
            with self.assertRaisesRegex(RuntimeError, "could not be queued"):
                telemetry_load.verify_load(3)
        self.assertEqual(broker.cleanup, ["disconnect", "stop"])
