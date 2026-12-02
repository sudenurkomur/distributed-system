import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import joblib
from scipy.io import savemat

from apps.soh import Estimator
from apps.train_soh import FEATURES, NASA, SYNTHETIC, nasa_rows, synthetic_rows, train
import test_contracts
from packages.mqtt_contracts import Telemetry


class SohTests(TestCase):
    def telemetry(self):
        fixtures = test_contracts.ContractTests()
        fixtures.setUp()
        return Telemetry.model_validate(dict(fixtures.telemetry, current_capacity_ah=1.6, nominal_capacity_ah=2))

    def test_missing_model_uses_capacity_ratio(self):
        with TemporaryDirectory() as directory:
            result = Estimator(directory).enrich(self.telemetry())
        self.assertEqual(result.estimated_soh_percent, 80)
        self.assertEqual(result.inference_mode, "FALLBACK_FORMULA")

    def test_training_partitions_batteries_and_edge_loads_versioned_model(self):
        rows = list(synthetic_rows(42))
        self.assertEqual(rows, list(synthetic_rows(42)))
        model, winner, metrics, fit, test = train(rows, 42)
        self.assertFalse(set(fit) & set(test))
        self.assertEqual(set(metrics), {"linear", "random_forest", "gradient_boosting"})
        self.assertIn(winner, metrics)
        with TemporaryDirectory() as directory:
            registry = Path(directory)
            version = registry / "testversion"
            version.mkdir()
            joblib.dump(model, version / "model.joblib")
            (version / "metadata.json").write_text(json.dumps({
                "model_version": "testversion", "features": FEATURES, "dataset_source": SYNTHETIC,
            }))
            (registry / "active.json").write_text('{"model_version":"testversion"}')
            estimator = Estimator(registry)
            result = estimator.enrich(self.telemetry())
            self.assertEqual(result.inference_mode, "MODEL_ESTIMATE")
            self.assertEqual(result.model_version, "testversion")
            self.assertTrue(0 <= result.estimated_soh_percent <= 100)
            nasa = self.telemetry().model_copy(update={"data_source": "BATTERY_DATASET_REPLAY"})
            self.assertEqual(estimator.enrich(nasa).inference_mode, "FALLBACK_FORMULA")

    def test_nasa_import_normalizes_only_discharge_samples(self):
        with TemporaryDirectory() as directory:
            raw = Path(directory)
            savemat(raw / "B0005.mat", {
                "B0005": {"cycle": [{"type": "discharge", "data": {
                    "Voltage_measured": [4.0, 3.8],
                    "Current_measured": [-2.0, -2.1],
                    "Temperature_measured": [21.0, 22.0],
                    "Time": [0.0, 1.0], "Capacity": 1.7,
                }}]},
            })
            rows = list(nasa_rows(raw, 2.0))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["current_a"], 2.1)
        self.assertEqual(rows[1]["elapsed_time_s"], 1.0)
        self.assertEqual(rows[1]["data_source"], NASA)
        self.assertEqual(rows[1]["capacity_ah"], 1.7)
