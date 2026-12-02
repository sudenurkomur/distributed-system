"""Run lab-only broker probes and export measured results in three formats."""

import argparse
import csv
import json
from pathlib import Path
import subprocess

PRESETS = ("baseline", "delay-50", "delay-100", "delay-250", "jitter", "loss-1", "loss-5")


def sample(compose, preset, probe_count):
    forward = compose + ["exec", "-T", "fog-coordinator", "python", "-m", "apps.mqtt_probe",
                         "--count", str(probe_count)]
    if preset == "baseline":
        return json.loads(subprocess.check_output(forward, text=True))
    loader = compose + ["--profile", "experiments", "run", "--rm", "--no-deps", "netem",
                        "/netem.sh", preset, "60"]
    with subprocess.Popen(loader, stdout=subprocess.PIPE, text=True) as netem:
        line = netem.stdout.readline()
        if not line.startswith("qdisc netem"):
            netem.wait(timeout=75)
            raise RuntimeError(f"netem did not activate: {preset}")
        result = json.loads(subprocess.check_output(forward, text=True, timeout=45))
        if netem.wait(timeout=70):
            raise RuntimeError(f"netem did not terminate normally: {preset}")
        return result


def write_reports(rows, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "rtt.json").write_text(json.dumps(rows, indent=2) + "\n")
    keys = ("preset", "probes", "received", "timeout_ratio", "p50", "p95", "p99")
    flattened = [{"preset": row["preset"], "probes": row["probes"], "received": row["received"],
                  "timeout_ratio": row["timeout_ratio"], **row["rtt_ms"]} for row in rows]
    with (output / "rtt.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=keys)
        writer.writeheader()
        writer.writerows(flattened)
    markdown = ["# MQTT broker RTT (ms)", "", "| " + " | ".join(keys) + " |",
                "| " + " | ".join(["---"] * len(keys)) + " |"]
    markdown.extend("| " + " | ".join(str(row[key]) for key in keys) + " |" for row in flattened)
    (output / "rtt.md").write_text("\n".join(markdown) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="distributed-system")
    parser.add_argument("--preset", choices=PRESETS, nargs="+", default=["baseline"])
    parser.add_argument("--probes", type=int, choices=range(2, 21), default=10, metavar="2..20")
    parser.add_argument("--output", type=Path, default=Path("experiment-results"))
    args = parser.parse_args()
    compose = ["docker", "compose", "-p", args.project, "-f", "docker-compose.yml",
               "-f", "docker-compose.experiments.yml"]
    write_reports([{"preset": preset, **sample(compose, preset, args.probes)} for preset in args.preset], args.output)


if __name__ == "__main__":
    main()
