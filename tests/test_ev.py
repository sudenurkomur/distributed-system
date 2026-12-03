"""Check telemetry sources and recovery when an Edge is unavailable."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from apps import ev


class EVTests(TestCase):
    def test_synthetic_thermal_spike_only_affects_second_slot(self):
        profile = ev.PROFILES["02"]
        self.assertEqual(ev.source_fields(None, profile, "02", 7)["temperature_c"], 39)
        self.assertEqual(ev.source_fields(None, profile, "02", 8)["temperature_c"], 48)
        self.assertEqual(ev.source_fields(None, ev.PROFILES["03"], "03", 8)["temperature_c"], 31)

    def test_nasa_source_wraps_and_uses_capacity_to_compute_soh(self):
        sample = {"capacity_ah": 1.5, "nominal_capacity_ah": 2, "voltage_v": 3.6,
                  "current_a": 1.2, "temperature_c": 25}
        with TemporaryDirectory() as directory:
            replay_file = Path(directory) / "replay.json"
            replay_file.write_text(json.dumps({"B0005": [sample], "B0006": []}))
            replay = ev.nasa_replay(replay_file, "B0005")
            fields = ev.source_fields(replay, ev.PROFILES["01"], "01", 0)
            self.assertEqual(fields["estimated_soh_percent"], 75)
            self.assertEqual(fields["data_source"], "BATTERY_DATASET_REPLAY")
            self.assertEqual(next(replay), sample)
            with self.assertRaisesRegex(ValueError, "no NASA cycles"):
                ev.nasa_replay(replay_file, "B0006")

    def test_sender_recovers_and_preserves_sequence_and_boot_identity(self):
        with (
            patch.dict(ev.os.environ, {"EV_SLOT": "03", "EV_DATA_MODE": "synthetic"}),
            patch.object(ev, "post", side_effect=[OSError("offline"), OSError("offline"), None, None]) as post,
            patch.object(ev.time, "sleep", side_effect=[None, None, None, StopIteration]) as sleep,
            self.assertRaises(StopIteration),
        ):
            ev.main()
        messages = [call.args[1] for call in post.call_args_list]
        self.assertEqual([message["sequence_number"] for message in messages], list(range(4)))
        self.assertEqual(len({message["boot_id"] for message in messages}), 1)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1, 2, 1, 1])
        self.assertEqual(post.call_args.args[0], "https://edge-03:8081/telemetry")

    def test_invalid_source_fails_before_publishing(self):
        with patch.dict(ev.os.environ, {"EV_SLOT": "01", "EV_DATA_MODE": "unknown"}):
            with self.assertRaisesRegex(ValueError, "EV_DATA_MODE"):
                ev.main()
