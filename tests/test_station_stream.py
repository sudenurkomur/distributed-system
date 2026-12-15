from datetime import datetime, timedelta, timezone
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from apps import api
from packages.station_events import KEY_PREFIX, STATIONS, sample


class StationStreamTests(TestCase):
    def test_lifecycle_totals_and_power(self):
        station = STATIONS[0]
        events = {}
        for second in range(130):
            state, transitions = sample(station, second, 0)
            self.assertEqual(state.entered - state.exited,
                             sum(visit.stage != "waiting" for visit in state.visits))
            self.assertEqual(state.simulated_power_kw, state.charging * 7)
            for kind, vehicle, visit in transitions:
                self.assertTrue(vehicle.startswith(station))
                events.setdefault(visit, []).append(kind)
        first = f"{station}-EV-01:0"
        self.assertEqual(events[first],
                         ["vehicle_entered", "charging_started", "charging_stopped", "vehicle_exited"])

    def test_stations_are_staggered(self):
        self.assertEqual([sample(station, 8, index * 4)[0].visits[0].stage
                          for index, station in enumerate(STATIONS)], ["charging", "arriving", "waiting"])

    def test_endpoint_reads_only_configured_station_projection_keys(self):
        with patch.dict(api.os.environ, {"STATION_STREAM_ENABLED": "false"}):
            self.assertEqual(api.live_stations(), {"enabled": False, "stations": []})

        with patch.dict(api.os.environ, {"STATION_STREAM_ENABLED": "true"}), patch.object(api, "shared_cache") as cache:
            cache.mget.return_value = [sample(STATIONS[0], 12, 0)[0].model_dump_json(), None, None]
            result = api.live_stations()
            self.assertTrue(result["enabled"])
            self.assertEqual(result["stations"][0]["station_id"], STATIONS[0])
            cache.mget.assert_called_once_with([KEY_PREFIX + station for station in STATIONS])
            cache.mget.side_effect = api.RedisError("offline")
            self.assertEqual(api.live_stations(), {"enabled": True, "stations": []})

    def test_events_publish_by_station_and_only_fresh_snapshots_are_projected(self):
        from apps.station_stream import publish_batch, update_projection

        producer = Mock()
        producer.flush.return_value = 0
        publish_batch(producer, "test-session", 1)
        self.assertEqual({call.kwargs["key"] for call in producer.produce.call_args_list}, set(STATIONS))
        records = [json.loads(call.kwargs["value"]) for call in producer.produce.call_args_list]
        self.assertEqual(len({event["event_id"] for event in records}), len(records))
        enter, snapshot = records[:2]
        self.assertEqual(enter["type"], "vehicle_entered")
        cache = Mock()
        update_projection(cache, enter)
        cache.set.assert_not_called()
        update_projection(cache, snapshot)
        self.assertEqual(cache.set.call_args.args[0], KEY_PREFIX + STATIONS[0])
        self.assertGreater(cache.set.call_args.kwargs["ex"], 0)
        cache.reset_mock()
        snapshot["timestamp"] = (datetime.now(timezone.utc) - timedelta(seconds=20)).isoformat()
        update_projection(cache, snapshot)
        cache.set.assert_not_called()
        producer.flush.return_value = 1
        with self.assertRaises(RuntimeError):
            publish_batch(producer, "test-session", 2)
