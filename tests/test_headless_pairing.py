"""Regression tests for headless Mission Control pairing over local Unix IPC."""
from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import socket
import stat
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch

from app import SURVIVEXApp
import exo_handheld
import exo_pair_cli
from exo_web import MissionControl
from tests.test_stage05_mission_control import Client


class HeadlessPairingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.sock_path = self.dir / ".exo_pair.sock"
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"

    @contextmanager
    def running(self):
        ui = SURVIVEXApp(storage_path=str(self.dir / "waypoints.json"), handheld=True)
        server = MissionControl(ui, self.port, "127.0.0.1", pair_socket=self.sock_path)
        ui.mission_control = server
        ui.pairing = server.pairing
        server.start()
        stop = Event()

        def run():
            while not stop.wait(0.006):
                ui.tick()

        thread = Thread(target=run, daemon=True)
        thread.start()
        client = Client()
        for _ in range(50):
            try:
                status, _ = client.call(self.url, "/health")
                if status == 200 and self.sock_path.exists():
                    break
            except OSError:
                pass
            time.sleep(0.05)
        try:
            yield ui, server
        finally:
            stop.set()
            thread.join(2)
            server.close()
            ui.close()

    def test_cli_issues_single_use_code_and_pairs_browser(self):
        with self.running() as (_, server):
            mode = stat.S_IMODE(self.sock_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

            out = io.StringIO()
            with redirect_stdout(out):
                rc = exo_pair_cli.main(["--socket", str(self.sock_path)])
            self.assertEqual(rc, 0)
            output = out.getvalue()
            code = server.pairing.current_code()
            self.assertIsNotNone(code)
            self.assertRegex(code, r"^[0-9]{8}$")
            self.assertIn(code, output)
            self.assertIn("120 seconds", output)

            browser = Client()
            status, identity = browser.call(self.url, "/api/pair", "POST", {"code": code, "endpoint": "control"})
            self.assertEqual(status, 200)
            self.assertTrue(identity["can_manage"])
            self.assertEqual(identity["channel"], "control")

            # Code is single-use.
            status2, err = browser.call(self.url, "/api/pair", "POST", {"code": code, "endpoint": "control"})
            self.assertEqual(status2, 400)
            self.assertIn("inactive", err["detail"].lower())

            # Authenticated session works.
            status3, sess = browser.call(self.url, "/api/session")
            self.assertEqual(status3, 200)
            self.assertEqual(sess["id"], identity["id"])

        self.assertFalse(self.sock_path.exists())

    def test_physical_pairing_and_rate_limit_preserved(self):
        with self.running() as (ui, server):
            panel = ui.handheld
            self.assertTrue(exo_handheld.activate(panel, "exo_pair_code", ("crew",)))
            code = server.pairing.current_code()
            self.assertRegex(code, r"^[0-9]{8}$")
            self.assertEqual(panel.page, 1)

            browser = Client()
            for _ in range(5):
                status, _ = browser.call(self.url, "/api/pair", "POST", {"code": "00000000", "endpoint": "crew"})
                self.assertEqual(status, 400)
            # 6th attempt even with valid code is rejected after 5 failed attempts.
            status, err = browser.call(self.url, "/api/pair", "POST", {"code": code, "endpoint": "crew"})
            self.assertEqual(status, 400)
            self.assertIn("inactive", err["detail"].lower())

    def test_unauthorized_peer_rejected(self):
        with self.running() as (_, server):
            with patch.object(MissionControl, "_peer_authorized", return_value=False):
                with self.assertRaises(RuntimeError) as ctx:
                    exo_pair_cli.request_pairing_code(self.sock_path)
                self.assertIn("Unauthorized", str(ctx.exception))
            self.assertIsNone(server.pairing.current_code())

    def test_missing_socket_returns_error(self):
        rc = exo_pair_cli.main(["--socket", str(self.dir / "missing.sock")])
        self.assertEqual(rc, 1)

    def test_no_unauthenticated_http_issue_endpoint(self):
        with self.running():
            browser = Client()
            for path in ("/api/pair/issue", "/api/pair/code", "/api/pairing/issue"):
                status, _ = browser.call(self.url, path, "POST", {})
                self.assertIn(status, (401, 404, 405))


if __name__ == "__main__":
    unittest.main()
