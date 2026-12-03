"""Foreground lab worker for role-authorized, allowlisted Compose experiments."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from time import sleep
from uuid import UUID

from inventory import refresh

PROFILES = {"delay-50", "delay-100", "delay-250", "jitter", "loss-1", "loss-5"}
SERVICES = {"fog": "fog-coordinator", "broker": "mqtt-broker", "edge": "edge-01", "database": "timescaledb"}
ROOT = Path(__file__).resolve().parents[2]


def query(project, sql, **params):
    command = ["docker", "compose", "-p", project, "exec", "-T", "timescaledb",
               "psql", "-U", "ev_lab", "-d", "ev_lab", "-Atq", "-v", "ON_ERROR_STOP=1"]
    for key, value in params.items():
        command.extend(("-v", f"{key}={value}"))
    return subprocess.run(command, cwd=ROOT, input=sql, capture_output=True, text=True,
                          check=True, timeout=15).stdout.strip()


def claim(project):
    result = query(project, """WITH picked AS (
        SELECT experiment_id FROM experiments WHERE status='QUEUED'
        ORDER BY started_at LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    UPDATE experiments SET status='RUNNING', started_at=now()
        FROM picked WHERE experiments.experiment_id=picked.experiment_id
    RETURNING json_build_object('id', experiments.experiment_id, 'scenario', scenario);
    """)
    return json.loads(result) if result else None


def execute(project, job):
    scenario = job["scenario"]
    identity = str(UUID(job["id"]))
    if scenario == "inventory":
        return refresh(project, query)
    output = ROOT / "experiment-results" / identity
    if scenario in SERVICES:
        command = ["sh", "scripts/experiments/failure.sh", project, scenario]
    elif scenario in PROFILES:
        command = [sys.executable, "scripts/experiments/rtt-report.py", "--project", project,
                   "--preset", scenario, "--probes", "10", "--output", str(output)]
    else:
        raise ValueError("Unsupported lab scenario")

    try:
        response = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True, timeout=180)
    except subprocess.SubprocessError:
        if scenario in SERVICES:
            subprocess.run(["docker", "compose", "-p", project, "start", SERVICES[scenario]],
                           cwd=ROOT, capture_output=True, timeout=30)
        raise
    return (json.loads(response.stdout.strip().splitlines()[-1]) if scenario in SERVICES
            else json.loads((output / "rtt.json").read_text())[0])


def finish(project, job, status, result):
    query(project, """UPDATE experiments SET status=:'status', ended_at=clock_timestamp(),
        parameters=:'result'::jsonb WHERE experiment_id=:'id'::uuid AND status='RUNNING';
    """, id=str(UUID(job["id"])), status=status, result=json.dumps(result))


def run(project, once=False):
    while True:
        try:
            job = claim(project)
            if job:
                try:
                    result = execute(project, job)
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                    finish(project, job, "FAILED", {"error": type(error).__name__})
                else:
                    finish(project, job, "COMPLETED", result)
        except (OSError, subprocess.SubprocessError) as error:
            print(f"Lab database or Compose unavailable: {type(error).__name__}", file=sys.stderr)
        if once:
            return
        sleep(2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="distributed-system")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    run(args.project, args.once)
