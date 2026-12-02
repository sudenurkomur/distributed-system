"""Authenticated read-only API for the local EV simulation dashboard."""

import asyncio
import json
import os
from pathlib import Path
from secrets import compare_digest
from threading import Lock
from time import monotonic

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from fastapi.responses import Response
from prometheus_client import CollectorRegistry, Gauge, generate_latest
import psycopg
from psycopg.rows import dict_row

app = FastAPI(title="EV Edge Fog Lab")
DATABASE_UNAVAILABLE = "Database unavailable"


def authorized(value):
    expected = os.environ.get("DASHBOARD_TOKEN", "")
    return len(expected) >= 32 and compare_digest(value.encode(), expected.encode())


def database():
    return psycopg.connect(
        host="timescaledb", dbname="ev_lab", user="ev_lab",
        password=os.environ["POSTGRES_PASSWORD"], connect_timeout=2,
        options="-c default_transaction_read_only=on -c statement_timeout=2000",
        row_factory=dict_row,
    )


def read_snapshot():
    with database() as conn:
        rows = conn.execute("""
            SELECT d.device_id, d.status, d.data_source, d.last_seen_at,
                   t.soc_percent, t.soh_percent, t.temperature_c,
                   CASE WHEN a.valid_until > now() THEN a.allocated_power_kw ELSE 0 END AS allocated_power_kw,
                   a.valid_until
            FROM devices d
            LEFT JOIN LATERAL (
                SELECT soc_percent, soh_percent, temperature_c
                FROM telemetry WHERE device_id = d.device_id ORDER BY time DESC LIMIT 1
            ) t ON true
            LEFT JOIN LATERAL (
                SELECT allocated_power_kw, valid_until FROM allocations
                WHERE device_id = d.device_id ORDER BY issued_at DESC LIMIT 1
            ) a ON true
            ORDER BY d.device_id
        """).fetchall()
        station = conn.execute("""
            SELECT COALESCE(sum(allocated_power_kw), 0) AS current_kw
            FROM allocations
            WHERE issued_at = (SELECT max(issued_at) FROM allocations) AND valid_until > now()
        """).fetchone()
    return {"devices": rows, "station": {"capacity_kw": 30, **station}}


class SnapshotCache:
    def __init__(self):
        self.lock = Lock()
        self.value = None
        self.expires = 0.0

    def get(self):
        with self.lock:
            if self.value is None or monotonic() >= self.expires:
                self.value = read_snapshot()
                self.expires = monotonic() + 1.0
            return self.value


snapshot = SnapshotCache().get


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


@app.get("/api/v1/snapshot")
def dashboard_snapshot(authorization: str = Header(default="")):
    scheme, separator, credential = authorization.partition(" ")
    if scheme.lower() != "bearer" or not separator or not authorized(credential):
        raise HTTPException(status_code=401, detail="Invalid dashboard token")
    try:
        return snapshot()
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail=DATABASE_UNAVAILABLE) from error


@app.websocket("/api/v1/ws")
async def socket(websocket: WebSocket):
    await websocket.accept()
    try:
        credential = await asyncio.wait_for(websocket.receive_text(), timeout=5)
        if not authorized(credential):
            await websocket.close(code=1008)
            return
        while True:
            try:
                state = await asyncio.to_thread(snapshot)
                await websocket.send_text(json.dumps(jsonable_encoder(state)))
            except psycopg.Error:
                await websocket.send_json({"error": DATABASE_UNAVAILABLE})
            await asyncio.sleep(2)
    except TimeoutError:
        await websocket.close(code=1008)
    except (WebSocketDisconnect, OSError):
        pass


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
    for metric, field in [
        ("ev_soc_percent", "soc_percent"),
        ("ev_soh_percent", "soh_percent"),
        ("ev_temperature_celsius", "temperature_c"),
    ]:
        gauge = Gauge(metric, field, ["device_id"], registry=registry)
        for device in state["devices"]:
            if device[field] is not None:
                gauge.labels(device_id=device["device_id"]).set(device[field])
    return Response(generate_latest(registry), media_type="text/plain; version=0.0.4")


if Path("/lab/frontend/dist").is_dir():
    app.mount("/", StaticFiles(directory="/lab/frontend/dist", html=True), name="dashboard")
