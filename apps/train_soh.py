"""Normalize battery discharge cycles and train grouped SOH baselines."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from random import Random
from uuid import uuid4

import joblib
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.io import loadmat
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, cross_val_score

from apps.soh import FEATURES, capacity_ratio

NASA = "BATTERY_DATASET_REPLAY"
SYNTHETIC = "SYNTHETIC_DEMO"


def synthetic_rows(seed):
    rng = Random(seed)
    for battery in range(9):
        slope = rng.uniform(0.003, 0.008)
        for cycle in range(45):
            capacity = 2.0 - slope * cycle + rng.uniform(-0.015, 0.015)
            yield dict(
                battery_id=f"SIM-{battery:02}", cycle_index=cycle,
                voltage_v=3.65 + capacity * 0.14 + rng.uniform(-0.02, 0.02),
                current_a=rng.uniform(1.5, 2.3), temperature_c=26 + (2 - capacity) * 20 + rng.uniform(-2, 2),
                elapsed_time_s=0.0, capacity_ah=capacity, nominal_capacity_ah=2.0,
                data_source=SYNTHETIC,
            )


def discharge_samples(readings):
    capacity = float(readings["Capacity"])
    if not np.isfinite(capacity) or capacity <= 0:
        return
    samples = zip(*(np.atleast_1d(readings[name]) for name in
                    ("Voltage_measured", "Current_measured", "Temperature_measured", "Time")))
    for voltage, current, temperature, elapsed in samples:
        if voltage > 0 and elapsed >= 0 and all(np.isfinite([voltage, current, temperature, elapsed])):
            yield {
                "voltage_v": float(voltage),
                "current_a": abs(float(current)),
                "temperature_c": float(temperature),
                "elapsed_time_s": float(elapsed),
                "capacity_ah": capacity,
            }


def nasa_rows(raw, nominal):
    for path in sorted(raw.rglob("*.mat")):
        if not path.stem.startswith("B"):
            continue
        battery = loadmat(path, simplify_cells=True)[path.stem]
        cycles = battery["cycle"]
        if isinstance(cycles, dict):
            cycles = [cycles]
        for index, cycle in enumerate(cycles):
            if cycle["type"] == "discharge":
                for sample in discharge_samples(cycle["data"]):
                    yield dict(sample, battery_id=path.stem, cycle_index=index,
                               nominal_capacity_ah=nominal, data_source=NASA)


def first_samples(rows):
    by_cycle = {}
    for row in rows:
        key = (row["battery_id"], row["cycle_index"])
        if key not in by_cycle or row["elapsed_time_s"] < by_cycle[key]["elapsed_time_s"]:
            by_cycle[key] = row
    return sorted(by_cycle.values(), key=lambda row: (row["battery_id"], row["cycle_index"]))


def train(rows, seed):
    # Use one measurement per cycle and keep all cycles of each battery on one side.
    rows = first_samples(rows)
    groups = np.array([row["battery_id"] for row in rows])
    if len(set(groups)) < 4:
        raise ValueError("training requires at least four distinct batteries")
    x = np.array([[row[name] for name in FEATURES] for row in rows])
    y = np.array([capacity_ratio(row["capacity_ah"], row["nominal_capacity_ah"]) for row in rows])
    fit, test = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=seed).split(x, y, groups))
    models = {
        "linear": LinearRegression(),
        "random_forest": RandomForestRegressor(n_estimators=50, min_samples_leaf=3, max_features=1.0, random_state=seed),
        "gradient_boosting": GradientBoostingRegressor(learning_rate=0.1, random_state=seed),
    }
    folds = GroupKFold(n_splits=min(3, len(set(groups[fit]))))
    scores = {
        name: float(-cross_val_score(model, x[fit], y[fit], groups=groups[fit], cv=folds,
                                     scoring="neg_mean_absolute_error").mean())
        for name, model in models.items()
    }
    metrics = {}
    for name, model in models.items():
        estimate = model.fit(x[fit], y[fit]).predict(x[test])
        metrics[name] = dict(cv_mae=scores[name], mae=float(mean_absolute_error(y[test], estimate)),
                             rmse=float(root_mean_squared_error(y[test], estimate)),
                             r2=float(r2_score(y[test], estimate)))
    best = min(scores, key=scores.get)
    return models[best], best, metrics, sorted(set(groups[fit])), sorted(set(groups[test]))


def write_replay(directory, samples):
    output = directory / "nasa-replay.json"
    temp = directory / f".nasa-replay-{uuid4().hex}.json"
    by_battery = {}
    for sample in samples:
        by_battery.setdefault(sample["battery_id"], []).append(sample)
    temp.write_text(json.dumps(by_battery, allow_nan=False) + "\n")
    temp.replace(output)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--mode", choices=["synthetic", "nasa"], default="synthetic")
    cli.add_argument("--raw", type=Path, default=Path("data/raw"))
    cli.add_argument("--processed", type=Path, default=Path("data/processed"))
    cli.add_argument("--models", type=Path, default=Path("models/soh"))
    cli.add_argument("--git-sha", required=True)
    cli.add_argument("--dataset-origin", default="")
    cli.add_argument("--seed", type=int, default=42)
    cli.add_argument("--nominal-capacity", type=float, default=2.0)
    args = cli.parse_args()
    if not np.isfinite(args.nominal_capacity) or args.nominal_capacity <= 0:
        cli.error("nominal capacity must be finite and positive")
    rows = list(synthetic_rows(args.seed) if args.mode == "synthetic" else nasa_rows(args.raw, args.nominal_capacity))
    model, selected, metrics, fit, test = train(rows, args.seed)
    args.processed.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), args.processed / f"{args.mode}.parquet")
    if args.mode == "nasa":
        write_replay(args.processed, first_samples(rows))
    version = uuid4().hex
    destination = args.models / version
    destination.mkdir(parents=True)
    joblib.dump(model, destination / "model.joblib")
    metadata = dict(model_version=version, training_date=datetime.now(timezone.utc).isoformat(),
                    dataset_source=rows[0]["data_source"], features=FEATURES,
                    strategy="Grouped holdout by battery; grouped CV for model selection",
                    train_batteries=fit, test_batteries=test, estimator=selected,
                    metrics=metrics[selected], git_commit_sha=args.git_sha, seed=args.seed)
    if args.dataset_origin:
        metadata["dataset_origin"] = args.dataset_origin
    for filename, value in [("metadata.json", metadata), ("metrics.json", metrics),
                            ("feature_schema.json", {"features": FEATURES})]:
        (destination / filename).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    pointer = args.models / f".active-{version}.json"
    pointer.write_text(json.dumps({"model_version": version}) + "\n")
    pointer.replace(args.models / "active.json")
    print(json.dumps(metadata, allow_nan=False))


if __name__ == "__main__":
    main()
