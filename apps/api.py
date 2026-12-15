"""Authenticated read-only API for the local EV simulation dashboard."""

import asyncio
import json
from datetime import datetime, timezone
from collections import deque
import os
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse, Response
from prometheus_client import CollectorRegistry, Gauge, generate_latest
import psycopg
from psycopg.rows import dict_row
from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

from apps.auth import Role, authenticate, credential_role
from apps.security_inventory import MAX_REPORT_BYTES, allowed_subnet, parse_report

from packages.station_stream import KEY_PREFIX, STATIONS

app = FastAPI(title="EV Edge Fog Lab")
DATABASE_UNAVAILABLE = "Database unavailable"
INVALID_CREDENTIAL = "Invalid dashboard credential"
login_window = deque()
login_lock = Lock()
DASHBOARD_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; font-src 'self'; "
    "connect-src 'self' ws://localhost:8080 ws://127.0.0.1:8080; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


@app.middleware("http")
async def protect_responses(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Request-ID"] = str(uuid4())
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path == "/" or request.url.path.startswith("/assets/"):
        response.headers["Content-Security-Policy"] = DASHBOARD_CSP
    return response


def allow_login(peer):
    with login_lock:
        now = monotonic()
        while login_window and now - login_window[0][0] >= 60:
            login_window.popleft()
        if len(login_window) >= 60 or sum(address == peer for _, address in login_window) >= 8:
            return False
        login_window.append((now, peer))
        return True


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=256)


def viewer(authorization: str = Header(default="")):
    scheme, separator, credential = authorization.partition(" ")
    role = credential_role(credential) if separator and scheme.lower() == "bearer" else None
    if role is None:
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIAL)
    return role


def operator(role: Role = Depends(viewer)):
    if role not in (Role.ADMIN, Role.OPERATOR):
        raise HTTPException(status_code=403, detail="Operator role required")
    return role


def admin(role: Role = Depends(viewer)):
    if role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Admin role required")
    return role


@app.post("/api/v1/login")
def login(credentials: Login, request: Request):
    peer = request.client.host if request.client else "local"
    if not allow_login(peer):
        raise HTTPException(status_code=429, detail="Try again later")
    result = authenticate(credentials.username, credentials.password)
    if result is None:
        raise HTTPException(status_code=401, detail=INVALID_CREDENTIAL)
    token, role = result
    return {"access_token": token, "token_type": "bearer", "role": role}


@app.get("/api/v1/session")
def session(role: Role = Depends(viewer)):
    return {"role": role}


def database(read_only=True):
    options = "-c statement_timeout=2000"
    if read_only:
        options += " -c default_transaction_read_only=on"
    return psycopg.connect(
        host="timescaledb", dbname="ev_lab", user="ev_lab",
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=2,
        options=options,
        row_factory=dict_row,
    )


def read_snapshot():
    with database() as conn:
        rows = conn.execute("""
            SELECT d.device_id, CASE WHEN d.last_seen_at < now() - interval '10 seconds'
                       THEN 'OFFLINE' ELSE d.status END AS status, d.data_source, d.last_seen_at,
                   t.soc_percent, t.soh_percent, t.temperature_c, t.requested_power_kw,
                   CASE WHEN a.valid_until > now() THEN a.applied_power_kw ELSE 0 END AS applied_power_kw,
                   CASE WHEN a.valid_until > now() THEN a.allocated_power_kw ELSE 0 END AS allocated_power_kw,
                   a.valid_until
            FROM devices d
            LEFT JOIN LATERAL (
                SELECT soc_percent, soh_percent, temperature_c, requested_power_kw
                FROM telemetry WHERE device_id = d.device_id ORDER BY time DESC LIMIT 1
            ) t ON true
            LEFT JOIN LATERAL (
                SELECT allocated_power_kw, applied_power_kw, valid_until FROM allocations
                WHERE device_id = d.device_id ORDER BY issued_at DESC LIMIT 1
            ) a ON true
            ORDER BY d.device_id
        """).fetchall()
        station = conn.execute("""
            SELECT COALESCE(sum(allocated_power_kw), 0) AS current_kw,
                   COALESCE(sum(applied_power_kw), 0) AS applied_kw
            FROM allocations
            WHERE issued_at = (SELECT max(issued_at) FROM allocations) AND valid_until > now()
        """).fetchone()
    return {"devices": rows, "station": {"capacity_kw": 30, **station}}


class SnapshotCache:
    key = "ev-lab:dashboard:snapshot:v1"

    def __init__(self, shared=None):
        self.shared = shared
        self.lock = Lock()
        self.value = None
        self.expires = 0.0

    def get(self):
        with self.lock:
            if self.value is not None and monotonic() < self.expires:
                return self.value
            if self.shared is not None:
                try:
                    payload = self.shared.get(self.key)
                    if payload is not None:
                        self.value = json.loads(payload)
                        self.expires = monotonic() + 0.1
                        return self.value
                except (RedisError, ValueError):
                    pass
            self.value = read_snapshot()
            self.expires = monotonic() + 0.5
            if self.shared is not None:
                try:
                    self.shared.set(self.key, json.dumps(jsonable_encoder(self.value)), px=500)
                except RedisError:
                    pass
            return self.value


cache_password = os.environ.get("REDIS_PASSWORD")
shared_cache = Redis(host="redis", password=cache_password, socket_connect_timeout=0.15,
                     socket_timeout=0.15, retry=Retry(NoBackoff(), 0)) if cache_password else None
snapshot = SnapshotCache(shared_cache).get


@app.get("/api/v1/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/ready")
def ready():
    try:
        with database() as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error
    return {"status": "ready"}


@app.get("/api/v1/stations/live")
def live_stations():
    """Return only the public, synthetic station projection."""
    enabled = os.environ.get("STATION_STREAM_ENABLED") == "true"
    if not enabled or shared_cache is None:
        return {"enabled": enabled, "stations": []}
    try:
        records = shared_cache.mget([KEY_PREFIX + station for station in STATIONS])
    except RedisError:
        return {"enabled": enabled, "stations": []}
    return {"enabled": enabled, "stations": [json.loads(record) for record in records if record]}


@app.get("/api/v1/snapshot", dependencies=[Depends(viewer)])
def dashboard_snapshot():
    try:
        return snapshot()
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error


@app.get("/api/v1/devices", dependencies=[Depends(viewer)])
def devices():
    return dashboard_snapshot()["devices"]


@app.get("/api/v1/devices/{device_id}", dependencies=[Depends(viewer)])
def device(device_id: str):
    for record in devices():
        if record["device_id"] == device_id:
            return record
    raise HTTPException(status_code=404, detail="Unknown EV")


def query_rows(statement, params=()):
    try:
        with database() as conn:
            return conn.execute(statement, params).fetchall()
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error


@app.get("/api/v1/devices/{device_id}/telemetry", dependencies=[Depends(viewer)])
def telemetry(device_id: str, limit: int = Query(60, ge=1, le=300)):
    device(device_id)
    return query_rows("""SELECT time, voltage_v, current_a, temperature_c, soc_percent,
        soh_percent, requested_power_kw, data_source FROM telemetry
        WHERE device_id=%s ORDER BY time DESC LIMIT %s""", (device_id, limit))


@app.get("/api/v1/devices/{device_id}/allocations", dependencies=[Depends(viewer)])
def device_allocations(device_id: str, limit: int = Query(60, ge=1, le=300)):
    device(device_id)
    return query_rows("""SELECT allocation_id, issued_at, valid_until, allocated_power_kw, applied_power_kw, reason_codes
        FROM allocations WHERE device_id=%s ORDER BY issued_at DESC LIMIT %s""", (device_id, limit))


@app.get("/api/v1/station/status", dependencies=[Depends(viewer)])
def station():
    return dashboard_snapshot()["station"]


@app.get("/api/v1/station/allocations", dependencies=[Depends(viewer)])
def station_allocations(limit: int = Query(60, ge=1, le=300)):
    return query_rows("""SELECT device_id, issued_at, valid_until, allocated_power_kw, applied_power_kw, reason_codes
        FROM allocations ORDER BY issued_at DESC LIMIT %s""", (limit,))


@app.get("/api/v1/network/metrics", dependencies=[Depends(viewer)])
def network_metrics(limit: int = Query(60, ge=1, le=300)):
    return query_rows("""SELECT time, source, destination, latency_ms, rtt_ms, jitter_ms,
        packet_loss_percent FROM network_metrics ORDER BY time DESC LIMIT %s""", (limit,))


@app.get("/api/v1/experiments", dependencies=[Depends(viewer)])
def experiments(limit: int = Query(60, ge=1, le=300)):
    return query_rows("""SELECT experiment_id, scenario, parameters, started_at, ended_at, status
        FROM experiments ORDER BY started_at DESC LIMIT %s""", (limit,))


@app.get("/api/v1/experiments/{experiment_id}", dependencies=[Depends(viewer)])
def experiment(experiment_id: UUID):
    records = query_rows("""SELECT experiment_id, scenario, parameters, started_at, ended_at, status
        FROM experiments WHERE experiment_id=%s""", (experiment_id,))
    if not records:
        raise HTTPException(status_code=404, detail="Unknown experiment")
    return records[0]


@app.post("/api/v1/experiments/baseline/start", dependencies=[Depends(operator)])
def start_baseline():
    experiment_id = uuid4()
    begin = datetime.now(timezone.utc)
    try:
        with database(read_only=False) as conn:
            samples = []
            for _ in range(5):
                started = monotonic()
                conn.execute("SELECT 1").fetchone()
                samples.append((monotonic() - started) * 1000)
            conn.execute("""INSERT INTO experiments
                (experiment_id, scenario, parameters, started_at, ended_at, status, git_commit_sha)
                VALUES (%s, 'API_DATABASE_BASELINE', %s, %s, now(), 'COMPLETED', %s)""",
                (experiment_id, json.dumps({"samples": len(samples)}), begin,
                 os.environ.get("LAB_GIT_SHA", "unknown")))
            for elapsed in samples:
                conn.execute("""INSERT INTO network_metrics (time, source, destination, rtt_ms, experiment_id)
                    VALUES (clock_timestamp(), 'dashboard-api', 'timescaledb', %s, %s)""",
                    (elapsed, experiment_id))
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error
    return {"experiment_id": experiment_id, "samples_ms": samples}


LabScenario = Literal["fog", "broker", "edge", "database", "delay-50", "delay-100", "delay-250",
                      "jitter", "loss-1", "loss-5"]


@app.post("/api/v1/experiments/{scenario}/start", dependencies=[Depends(operator)], status_code=202)
def queue_experiment(scenario: LabScenario):
    return queue_job(scenario)


@app.post("/api/v1/security/inventory/refresh", dependencies=[Depends(admin)], status_code=202)
def refresh_security_inventory():
    return queue_job("inventory")


def queue_job(scenario):
    if os.environ.get("LAB_EXPERIMENT_WORKER") != "enabled":
        raise HTTPException(status_code=503, detail="Yerel deney çalıştırıcısı kapalı")
    experiment_id = uuid4()
    try:
        with database(read_only=False) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(581104)")
            active = conn.execute("""SELECT 1 FROM experiments
                WHERE status IN ('QUEUED', 'RUNNING') LIMIT 1""").fetchone()
            if active:
                raise HTTPException(status_code=409, detail="Bir deney zaten sırada veya çalışıyor")
            conn.execute("""INSERT INTO experiments
                (experiment_id, scenario, parameters, started_at, status, git_commit_sha)
                VALUES (%s, %s, '{}'::jsonb, now(), 'QUEUED', %s)""",
                (experiment_id, scenario, os.environ.get("LAB_GIT_SHA", "unknown")))
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error
    return {"experiment_id": experiment_id, "status": "QUEUED"}


@app.get("/api/v1/security/scans", dependencies=[Depends(admin)])
def security_scans(limit: int = Query(60, ge=1, le=300)):
    return query_rows("""SELECT scan_id, target_subnet::text, started_at, ended_at, status
        FROM security_scans ORDER BY started_at DESC LIMIT %s""", (limit,))


@app.get("/api/v1/security/scans/{scan_id}", dependencies=[Depends(admin)])
def security_scan(scan_id: UUID):
    scans = query_rows("""SELECT scan_id, target_subnet::text, started_at, ended_at, status
        FROM security_scans WHERE scan_id=%s""", (scan_id,))
    if not scans:
        raise HTTPException(status_code=404, detail="Unknown report")
    findings = query_rows("""SELECT host::text, port, protocol, service, expected, severity
        FROM security_findings WHERE scan_id=%s ORDER BY host, port""", (scan_id,))
    return {**scans[0], "findings": findings}


def save_inventory(subnet, report):
    try:
        findings = parse_report(report, subnet)
    except (ValueError, KeyError) as error:
        raise HTTPException(status_code=422, detail="Invalid or out-of-scope Nmap report") from error
    scan_id = uuid4()
    try:
        with database(read_only=False) as conn:
            conn.execute("""INSERT INTO security_scans
                (scan_id, target_subnet, started_at, ended_at, status)
                VALUES (%s, %s, now(), now(), 'IMPORTED')""", (scan_id, str(subnet)))
            with conn.cursor() as cursor:
                cursor.executemany("""INSERT INTO security_findings
                    (scan_id, host, port, protocol, service, expected, severity)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                    [(scan_id, *row) for row in findings])
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error
    return {"scan_id": scan_id, "findings_count": len(findings)}


@app.post("/api/v1/security/scans/import", dependencies=[Depends(admin)], status_code=201)
async def import_security_report(request: Request, target_subnet: str = Query(max_length=32)):
    try:
        subnet = allowed_subnet(target_subnet, os.environ.get("SCAN_ALLOWED_SUBNETS", ""))
    except ValueError as error:
        raise HTTPException(status_code=422, detail="Subnet outside configured lab scope") from error
    report = bytearray()
    async for chunk in request.stream():
        if len(report) + len(chunk) > MAX_REPORT_BYTES:
            raise HTTPException(status_code=413, detail="Report exceeds 1 MiB")
        report.extend(chunk)
    return await asyncio.to_thread(save_inventory, subnet, bytes(report))


@app.get("/api/v1/model/status", dependencies=[Depends(viewer)])
def model_status():
    registry = Path(os.environ.get("SOH_MODEL_DIR", "models/soh"))
    try:
        version = json.loads((registry / "active.json").read_text())["model_version"]
        if not isinstance(version, str) or not version.isalnum():
            raise ValueError("invalid version")
        metadata = json.loads((registry / version / "metadata.json").read_text())
    except (OSError, ValueError, KeyError):
        return {"inference_mode": "FALLBACK_FORMULA", "model_version": None}
    return {"inference_mode": "MODEL_ESTIMATE", **metadata}


@app.websocket("/api/v1/ws")
async def socket(websocket: WebSocket):
    await websocket.accept()
    try:
        credential = await asyncio.wait_for(websocket.receive_text(), timeout=5)
        if credential_role(credential) is None:
            await websocket.close(code=1008)
            return
        while credential_role(credential) is not None:
            try:
                state = await asyncio.to_thread(snapshot)
                await websocket.send_text(json.dumps(jsonable_encoder(state)))
            except psycopg.Error:
                await websocket.send_json({"error": DATABASE_UNAVAILABLE})
            await asyncio.sleep(2)
        await websocket.close(code=1008)
    except TimeoutError:
        await websocket.close(code=1008)
    except (WebSocketDisconnect, OSError):
        pass


@app.get("/grafana", include_in_schema=False)
def grafana():
    port = int(os.environ.get("GRAFANA_PORT", "3001"))
    return RedirectResponse(f"http://localhost:{port}/d/ev-lab", status_code=302)


@app.get("/metrics", include_in_schema=False)
def metrics():
    try:
        state = snapshot()
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error
    registry = CollectorRegistry()
    station = state["station"]
    Gauge("station_capacity_kw", "Station capacity", registry=registry).set(station["capacity_kw"])
    Gauge("station_allocated_power_kw", "Unexpired station allocation", registry=registry).set(station["current_kw"])
    Gauge("station_applied_power_kw", "Applied power acknowledged by PLC", registry=registry).set(station.get("applied_kw", 0))
    for metric, field in [
        ("ev_soc_percent", "soc_percent"),
        ("ev_soh_percent", "soh_percent"),
        ("ev_temperature_celsius", "temperature_c"),
        ("ev_allocated_power_kw", "allocated_power_kw"),
        ("ev_requested_power_kw", "requested_power_kw"),
        ("ev_applied_power_kw", "applied_power_kw"),
    ]:
        gauge = Gauge(metric, field, ["device_id"], registry=registry)
        for device in state["devices"]:
            if device.get(field) is not None:
                gauge.labels(device_id=device["device_id"]).set(device[field])
    online = Gauge("ev_online", "EV telemetry is fresh", ["device_id"], registry=registry)
    for device in state["devices"]:
        online.labels(device_id=device["device_id"]).set(int(device["status"] != "OFFLINE"))
    return Response(generate_latest(registry), media_type="text/plain; version=0.0.4")


if Path("/lab/frontend/dist").is_dir():
    app.mount("/", StaticFiles(directory="/lab/frontend/dist", html=True), name="dashboard")
