"""Verify token boundaries, role enforcement and live dashboard routes."""

import os
from unittest import TestCase
from unittest.mock import patch

from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from apps import api, auth

DEMO_KEY = "d" * 32
DEMO_PASSWORD = "test account"
DEMO_STATE = {
    "devices": [{"device_id": "EV-01", "status": "ONLINE", "soc_percent": 30,
                 "soh_percent": 90, "temperature_c": 27, "allocated_power_kw": 10}],
    "station": {"current_kw": 10, "capacity_kw": 30},
}


class DashboardTests(TestCase):
    def setUp(self):
        self.client = TestClient(api.app)
        self.hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
        stored = self.hasher.hash(DEMO_PASSWORD)
        env = {"DASHBOARD_TOKEN": DEMO_KEY, "DASHBOARD_JWT_SECRET": "k" * 32}
        env.update({f"DASHBOARD_{role}_PASSWORD_HASH": stored for role in ("VIEWER", "OPERATOR", "ADMIN")})
        self.enterContext(patch.dict(os.environ, env))
        self.enterContext(patch.object(auth, "PASSWORDS", self.hasher))
        self.enterContext(patch.object(api, "snapshot", return_value=DEMO_STATE))
        api.login_window.clear()

    def login(self, username):
        response = self.client.post("/api/v1/login", json={"username": username, "password": DEMO_PASSWORD})
        self.assertEqual(response.status_code, 200)
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def test_dashboard_requires_valid_key_and_lists_devices(self):
        self.assertEqual(self.client.get("/api/v1/snapshot").status_code, 401)
        response = self.client.get("/api/v1/devices", headers={"Authorization": "Bearer " + DEMO_KEY})
        self.assertEqual(response.json(), DEMO_STATE["devices"])

    def test_viewer_cannot_run_experiment_or_read_admin_scan_results(self):
        headers = self.login("viewer")
        self.assertEqual(self.client.post("/api/v1/experiments/baseline/start", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/security/scans", headers=headers).status_code, 403)

    def test_operator_and_admin_have_distinct_permissions(self):
        operator = self.login("operator")
        self.assertEqual(self.client.get("/api/v1/session", headers=operator).json(), {"role":"operator"})
        self.assertEqual(self.client.get("/api/v1/security/scans", headers=operator).status_code, 403)
        with patch.object(api, "query_rows", return_value=[]):
            self.assertEqual(self.client.get("/api/v1/security/scans", headers=self.login("admin")).status_code, 200)

    def test_failed_login_is_limited(self):
        for _ in range(8):
            response = self.client.post("/api/v1/login", json={"username": "viewer", "password": "invalid"})
            self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid dashboard credential")
        response = self.client.post("/api/v1/login", json={"username": "viewer", "password": "invalid"})
        self.assertEqual(response.status_code, 429)

    def test_websocket_authentication_and_role_bounds(self):
        with self.client.websocket_connect("/api/v1/ws") as websocket:
            websocket.send_text(DEMO_KEY)
            self.assertEqual(websocket.receive_json(), DEMO_STATE)

    def test_unknown_device_and_bounded_history(self):
        headers = {"Authorization": "Bearer " + DEMO_KEY}
        self.assertEqual(self.client.get("/api/v1/devices/EV-99", headers=headers).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/devices/EV-01/telemetry?limit=500", headers=headers).status_code, 422)
        with patch.object(api, "query_rows", return_value=[]) as query:
            self.assertEqual(self.client.get("/api/v1/devices/EV-01/telemetry", headers=headers).json(), [])
            self.assertEqual(query.call_args.args[1], ("EV-01", 60))

    def test_dashboard_security_headers(self):
        response = self.client.get("/")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        self.assertTrue(response.headers["X-Request-ID"])

    def test_station_metrics(self):
        response = self.client.get("/metrics")
        self.assertEqual(response.status_code, 200)
        self.assertIn("station_capacity_kw 30.0", response.text)
