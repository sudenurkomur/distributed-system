"""Read listener tables in known lab containers without emitting scan traffic."""

from ipaddress import IPv4Interface
import json
import subprocess
from uuid import uuid4

NETWORKS = {
    "iot_edge_net": {**{f"edge-{slot}-1": 8081 for slot in ("01", "02", "03")},
                     **{f"plc-simulator-{slot}-1": 5020 for slot in ("01", "02", "03")}},
    "edge_fog_net": {"mqtt-broker-1": 1883,
                     **{f"edge-{slot}-1": 8081 for slot in ("01", "02", "03")}},
}


def tcp_listeners(table):
    ports = set()
    for row in table.splitlines()[1:]:
        fields = row.split()
        if len(fields) < 4 or fields[3] != "0A":
            continue
        address, port = fields[1].rsplit(":", 1)
        # Linux writes IPv4 addresses in little-endian order.
        if len(address) == 8 and address.endswith("7F"):
            continue
        if address == "00000000000000000000000001000000":
            continue
        ports.add(int(port, 16))
    return ports


def inspect_network(project, network, allowed):
    raw = subprocess.check_output(["docker", "network", "inspect", f"{project}_{network}"],
                                  text=True, timeout=10)
    info = json.loads(raw)[0]
    if not info["Internal"]:
        raise RuntimeError("Lab network must be internal")
    by_subnet = {}
    for container, item in (info.get("Containers") or {}).items():
        name = item["Name"]
        prefix = f"{project}-"
        service = name.removeprefix(prefix)
        if not name.startswith(prefix) or service not in allowed:
            continue
        address = IPv4Interface(item["IPv4Address"])
        ports = set()
        readable = False
        for table in ("/proc/net/tcp", "/proc/net/tcp6"):
            result = subprocess.run(["docker", "exec", container, "cat", table],
                                    capture_output=True, text=True, timeout=8)
            if result.returncode == 0:
                readable = True
                ports.update(tcp_listeners(result.stdout))
        if not readable:
            raise RuntimeError(f"Unable to read listeners for {service}")
        by_subnet.setdefault(str(address.network), []).extend({
            "host": str(address.ip), "port": port, "service": service.removesuffix("-1"),
            "expected": port == allowed[service],
        } for port in sorted(ports))
    return by_subnet


def refresh(project, query):
    reports = []
    for network, allowed in NETWORKS.items():
        for subnet, findings in inspect_network(project, network, allowed).items():
            identity = str(uuid4())
            query(project, """
                BEGIN;
                INSERT INTO security_scans (scan_id, target_subnet, started_at, ended_at, status)
                VALUES (:'id'::uuid, :'subnet'::cidr, now(), now(), 'LOCAL_LISTENERS');
                INSERT INTO security_findings (scan_id, host, port, protocol, service, expected, severity)
                SELECT :'id'::uuid, row.host::inet, row.port, 'tcp', row.service, row.expected,
                       CASE WHEN row.expected THEN 'INFO' ELSE 'WARNING' END
                FROM jsonb_to_recordset(:'findings'::jsonb)
                     AS row(host text, port int, service text, expected boolean);
                COMMIT;
            """, id=identity, subnet=subnet, findings=json.dumps(findings))
            reports.append({"scan_id": identity, "findings_count": len(findings)})
    return {"reports": reports}
