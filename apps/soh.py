"""SOH inference with provenance checks and a capacity-ratio fallback."""

import json
import logging
from math import isfinite
from pathlib import Path

import joblib

FEATURES = ("voltage_v", "current_a", "temperature_c")
LOGGER = logging.getLogger(__name__)


def capacity_ratio(current, nominal):
    return min(100.0, max(0.0, float(100 * current / nominal)))


class Estimator:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.pointer = self.directory / "active.json"
        self.signature = None
        self.model = None
        self.metadata = {}

    def refresh(self):
        try:
            info = self.pointer.stat()
            signature = (info.st_ino, info.st_mtime_ns)
        except OSError:
            self.signature = self.model = None
            return
        if signature == self.signature:
            return
        self.signature = signature
        self.model = None
        try:
            version = json.loads(self.pointer.read_text())["model_version"]
            if not isinstance(version, str) or not version.isalnum():
                raise ValueError("invalid model version")
            directory = self.directory / version
            metadata = json.loads((directory / "metadata.json").read_text())
            if tuple(metadata["features"]) != FEATURES or metadata["model_version"] != version:
                raise ValueError("incompatible model metadata")
            model = joblib.load(directory / "model.joblib")
            if not callable(getattr(model, "predict", None)):
                raise ValueError("invalid model")
            self.model, self.metadata = model, metadata
        except Exception as error:
            LOGGER.warning("SOH artifact unavailable (%s)", type(error).__name__)

    def enrich(self, message):
        self.refresh()
        soh = message.estimated_soh_percent
        mode = "DEVICE_REPORTED"
        version = None
        if message.current_capacity_ah is not None:
            soh = capacity_ratio(message.current_capacity_ah, message.nominal_capacity_ah)
            mode = "FALLBACK_FORMULA"
        if self.model is not None and self.metadata.get("dataset_source") == message.data_source:
            try:
                value = float(self.model.predict([[message.voltage_v, abs(message.current_a), message.temperature_c]])[0])
                if isfinite(value):
                    soh = min(100.0, max(0.0, value))
                    mode, version = "MODEL_ESTIMATE", self.metadata["model_version"]
            except (TypeError, ValueError, IndexError, ArithmeticError) as error:
                LOGGER.warning("SOH prediction unavailable (%s)", type(error).__name__)
        return message.model_copy(update={
            "estimated_soh_percent": soh, "inference_mode": mode, "model_version": version,
        })
