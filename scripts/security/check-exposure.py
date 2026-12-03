"""Enforce a loopback-only exposure policy for the local Compose stack."""

import json
import sys

ALLOWED_PORTS = {"dashboard-api": "8000", "prometheus": "9090", "grafana": "3000"}
PRIVATE_NETWORKS = {"iot_edge_net", "edge_fog_net", "cloud_net"}


def findings(config):
    for network in PRIVATE_NETWORKS:
        if not config["networks"].get(network, {}).get("internal"):
            yield f"{network} must be internal"
    for name, service in config["services"].items():
        for port in service.get("ports", []):
            if port.get("host_ip") != "127.0.0.1" or ALLOWED_PORTS.get(name) != str(port["target"]):
                yield f"{name} has an unexpected published port"
        if service.get("privileged") or service.get("network_mode") == "host":
            yield f"{name} escapes the expected container isolation"
        if "docker.sock" in str(service.get("volumes", [])):
            yield f"{name} can access the Docker socket"


if __name__ == "__main__":
    issues = list(findings(json.load(sys.stdin)))
    for issue in issues:
        print(issue, file=sys.stderr)
    if issues:
        sys.exit(1)
    print("Compose isolation and loopback port exposure verified")
