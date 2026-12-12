"""Regression checks for snapshots, receiver binding, restart and optical packets."""
import os
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from app import SURVIVEXApp
from exo_connectivity import qr_rectangles
from exo_echo import EchoLink, optical_pages
from exo_pairing import Pairing
from exo_systems import resource_reading
from tests.test_stage05_mission_control import MissionControlTests as _ServerTests


class Packets(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ui=SURVIVEXApp(storage_path=str(Path(tmp.name)/"wp.json"),handheld=True)
        self.addCleanup(self.ui.close)
        self.link=EchoLink(self.ui,lambda:"local")
        self.store=self.ui.systems
        self.pair=Pairing(self.store)
        self.control=self.pair.accept(self.pair.invite("control"))[1]

    def test_frozen_packet_and_optical_privacy(self):
        self.store.record("LUNA-01","oxygen",resource_reading("oxygen",1,10,1,"L","Simulated"))
        with self.store.transaction() as db:db.execute("UPDATE readings SET at=at-3600")
        p=self.link.preview("handheld","Emergency",category="Low resources",notes="private notes")
        self.assertEqual(p["resources"]["readings"]["oxygen"]["status"],"Stale")
        self.assertIsNone(p["resources"]["hours"])
        self.assertEqual(p["resources"]["readings"]["water"]["status"],"Unknown")
        self.store.record("LUNA-01","oxygen",resource_reading("oxygen",8,10,1,"L","Manual"))
        for _ in range(2):self.link.queue("handheld","handheld",p["id"],"control")
        msgs=self.store.messages(self.control["id"],"control")
        self.assertEqual([m["packet"] for m in msgs],[p])
        pages=optical_pages(p)
        self.assertIn(p["id"]," ".join(pages))
        self.assertIn("Simulated"," ".join(pages))
        self.assertNotIn("private notes"," ".join(pages))
        for page in pages:self.assertLessEqual(len(qr_rectangles(page)[1]),288)
        self.assertIsNone(msgs[0]["acknowledged"])

    def test_recovery_once_across_restarts_and_bound_receipt(self):
        self.link.monitor(self.control)
        old=self.store.get("echo_contact")
        with patch("exo_echo.time.time",return_value=old["at"]+self.link.timeout-1), patch("exo_echo.time.monotonic",return_value=old["monotonic"]+self.link.timeout-1):
            self.link.monitor()
            self.assertIsNone(self.link.status()["outage"])
        now=old["at"]+self.link.timeout+2
        with patch("exo_echo.time.time",return_value=now), patch("exo_echo.time.monotonic",return_value=old["monotonic"]+self.link.timeout+2):
            self.link.monitor()
            self.store.event("Mission","Task X completed")
            restarted=EchoLink(self.ui,lambda:"local")
            impostor=self.pair.accept(self.pair.invite("control"))[1]
            restarted.monitor(impostor)
            self.assertIsNone(restarted.recovery())
            restarted.monitor(self.control)
            restarted.monitor(self.control)
            packet=restarted.recovery()
            self.assertEqual(packet["duration_seconds"],now-old["at"])
            self.assertFalse(packet["history_complete"])
            self.assertEqual(packet["event_counts"]["Mission"],1)
            self.assertIn("Task X completed",[e["detail"] for e in packet["events"]])
            restarted.resend()
            self.assertEqual(len(self.store.messages(self.control["id"],"control")),1)
            self.assertEqual(self.store.messages(impostor["id"],"control"),[])
            with self.assertRaises(ValueError):self.store.acknowledge(packet["id"],impostor["id"],"control")
            self.store.offered([packet["id"]],self.control["id"],"control")
            self.assertIsNone(self.store.incident_report(packet["id"])["acknowledged"])
            self.store.acknowledge(packet["id"],self.control["id"],"control")
            self.assertEqual(EchoLink(self.ui,lambda:"local").recovery(),packet)

    @unittest.skipUnless(sys.platform=="darwin" and shutil.which("swift"), "Apple Vision QR decoder")
    def test_native_optical_decode(self):
        from app import PygameDisplayAdapter, Screen, pygame
        from exo_web import MissionControl
        from wokwi.display_adapter import IncrementalEncoder
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{"SDL_VIDEODRIVER":"dummy","SDL_AUDIODRIVER":"dummy"}):
            server=MissionControl(self.ui,8765)
            self.ui.mission_control=server
            self.ui.handheld.go(Screen.ECHO_LINK)
            p=self.ui.handheld
            p.echo_packet=self.link.preview("handheld","Emergency",category="Low resources")
            p.page=10
            payload=optical_pages(p.echo_packet)[0]
            self.assertTrue(IncrementalEncoder().frame(self.ui))
            display=PygameDisplayAdapter(scale=1)
            try:
                self.ui.render(display)
                image=Path(temp)/"packet.png"
                pygame.image.save(display.surface,str(image))
            finally:
                display.close()
            script=Path(temp)/"decode.swift"
            script.write_text("""import Foundation
import Vision
let request = VNDetectBarcodesRequest()
request.symbologies = [.qr]
try VNImageRequestHandler(url: URL(fileURLWithPath: CommandLine.arguments[1])).perform([request])
for match in request.results ?? [] { print(match.payloadStringValue ?? "") }
""")
            decoded=subprocess.check_output(["swift",str(script),str(image)],text=True,timeout=90)
            self.assertEqual(decoded.strip(),payload)

    def test_priority_with_ordinary_service(self):
        import uuid
        for priority in ["Normal"]*5+["Emergency"]*10:
            self.store.send(uuid.uuid4().hex,"handheld","handheld","control","test",priority)
        rows=self.store.messages(self.control["id"],"control")
        self.assertEqual([m["priority"] for m in rows[:4]],["Emergency"]*3+["Normal"])

    def test_expiry_reuse_and_revocation(self):
        key=self.pair.invite("crew")
        with patch("exo_pairing.time.monotonic",return_value=time.monotonic()+121):
            with self.assertRaises(ValueError):self.pair.accept(key)
        key=self.pair.invite("crew")
        token,device=self.pair.accept(key)
        self.assertTrue(device["guest"])
        with self.assertRaises(ValueError):self.pair.accept(key)
        self.pair.revoke(device["id"])
        self.assertIsNone(self.pair.authenticate(token))


class GuestHTTP(unittest.TestCase):
    setUp=_ServerTests.setUp
    running=_ServerTests.running
    def test_bound_endpoints(self):
        with self.running() as (_,server):
            for browser,role in ((self.control,"control"),(self.crew,"crew")):
                status,u=browser.call(self.url,"/api/invite","POST",{"key":server.pairing.invite(role)})
                self.assertEqual(status,200)
                self.assertEqual(u["channel"],role)
                self.assertEqual(browser.call(self.url,"/api/overview")[0],403)
                self.assertEqual(browser.call(self.url,"/api/session/endpoint","POST",{"endpoint":"control"})[0],403)
            self.assertEqual(self.crew.call(self.url,"/api/echo","POST",{"channel":"control","recipient":"handheld"})[0],403)
            self.assertEqual(self.control.call(self.url,"/api/echo/contact","POST",{})[0],200)

del _ServerTests
