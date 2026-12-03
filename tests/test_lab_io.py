"""Verify TLS, hostname validation and JSON handling on a loopback listener."""
import json
from pathlib import Path
import shutil
from subprocess import DEVNULL, run
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from apps import lab_io


class LabTransportTests(TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(TemporaryDirectory()))
        script = Path(__file__).resolve().parents[1] / "scripts/bootstrap-lab-tls.sh"
        run(["sh", str(script)], cwd=directory, check=True, stdout=DEVNULL, stderr=DEVNULL)
        tls = directory / ".lab-tls"
        shutil.move(tls / "edge-01", tls / "server")
        cls.enterClassContext(patch.object(lab_io, "TLS_DIRECTORY", tls))
        cls.addClassCleanup(lab_io.client_context.cache_clear)

        def fail(_):
            raise OSError("dependency offline")

        server_type = lab_io.ThreadingHTTPServer

        def listener(_address, handler):
            server = server_type(("127.0.0.1", 0), handler)
            cls.server = server
            cls.url = f"https://localhost:{server.server_port}"
            return server

        with patch.object(lab_io, "ThreadingHTTPServer", side_effect=listener):
            cls.thread = Thread(target=lab_io.serve, args=(0, {"/echo": lambda body: body, "/offline": fail}), daemon=True)
            cls.thread.start()
            # Only use the listener after its socket has been wrapped.
            for _ in range(50):
                try:
                    with urlopen(cls.url + "/health", timeout=0.2, context=lab_io.client_context()):
                        break
                except (AttributeError, OSError):
                    from time import sleep
                    sleep(0.02)
            else:
                raise RuntimeError("TLS server did not start")
        cls.addClassCleanup(cls.thread.join, 2)
        cls.addClassCleanup(cls.server.shutdown)

    def test_health_and_json_round_trip(self):
        self.assertEqual(lab_io.post(self.url + "/echo", {"watts": 100}), {"watts": 100})
        with urlopen(self.url + "/health", context=lab_io.client_context()) as response:
            self.assertEqual(json.load(response), {"status": "ok"})

    def test_plaintext_and_wrong_hostname_are_rejected(self):
        with self.assertRaises(URLError):
            lab_io.post(self.url.replace("localhost", "127.0.0.1") + "/echo", {})
        with self.assertRaises(OSError):
            urlopen(self.url.replace("https:", "http:") + "/health", timeout=1).close()

    def test_unknown_route_and_unavailable_dependency(self):
        for path, status in [("/missing", 404), ("/offline", 503)]:
            with self.subTest(path=path), self.assertRaises(HTTPError) as failure:
                lab_io.post(self.url + path, {})
            self.assertEqual(failure.exception.code, status)
        with self.assertRaises(HTTPError) as failure:
            urlopen(self.url + "/missing", context=lab_io.client_context()).close()
        self.assertEqual(failure.exception.code, 404)

    def test_rejects_invalid_and_oversized_json(self):
        for body in [b"", b"?", b" " * 8193]:
            with self.subTest(length=len(body)), self.assertRaises(HTTPError) as failure:
                request = Request(self.url + "/echo", data=body)
                urlopen(request, context=lab_io.client_context()).close()
            self.assertEqual(failure.exception.code, 422)
