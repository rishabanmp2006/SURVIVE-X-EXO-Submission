"""Exercise HTTP clients, shared handheld state, and the staged rollback path."""
from contextlib import contextmanager
import http.cookiejar
import json
from pathlib import Path
import socket
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from app import SURVIVEXApp
from deploy.unoq.bundle_code import apply_code, backup_code, rollback_code
from exo_web import MissionControl


def text_pdf():
    content = b"BT /F1 12 Tf 50 70 Td (Spectrometer registrar reference) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = b"%PDF-1.4\n"
    offsets = []
    for number, value in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + value + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return pdf + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref


class Client:
    def __init__(self):
        self.opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, url, path, method="GET", body=None, raw=None, header=True):
        headers = {"X-EXO-Request": "1"} if header else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
            raw = json.dumps(body).encode()
        request = Request(url + path, method=method, data=raw, headers=headers)
        try:
            with self.opener.open(request, timeout=8) as response:
                content = response.read()
                return response.status, json.loads(content) if "application/json" in response.headers["Content-Type"] else content
        except HTTPError as error:
            with error:
                return error.code, json.loads(error.read())


class MissionControlTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.control, self.crew = Client(), Client()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"

    @contextmanager
    def running(self):
        ui = SURVIVEXApp(storage_path=str(self.dir / "waypoints.json"), handheld=True)
        server = MissionControl(ui, self.port, "127.0.0.1")
        ui.mission_control = server
        ui.pairing = server.pairing
        server.start()
        stop = Event()

        def run():
            while not stop.wait(.006):
                ui.tick()

        ticker = Thread(target=run)
        ticker.start()
        try:
            deadline = time.monotonic() + 5
            while not server.server.started:
                if time.monotonic() >= deadline:
                    self.fail("Mission Control did not start.")
                time.sleep(.03)
            yield ui, server
        finally:
            stop.set()
            ticker.join(3)
            ui.close()

    def pair(self, server, client, channel):
        code = server.pairing.issue(channel)
        result, identity = client.call(self.url, "/api/pair", "POST", {"code":code,"name":channel.title()})
        self.assertEqual(result, 200, identity)
        return identity

    def test_atlas_read_only(self):
        with self.running() as (ui,server):
            self.assertEqual(self.crew.call(self.url,"/api/atlas")[0],401)
            self.pair(server,self.crew,"crew")
            before = ui.current_screen
            status, sites = self.crew.call(self.url,"/api/atlas")
            self.assertEqual(status,200)
            self.assertIn("Apollo 11",[s["name"] for s in sites])
            for ext in ("js","vert","frag"):
                self.assertEqual(self.crew.call(self.url,"/assets/atlas."+ext)[0],200)
            self.assertEqual(ui.current_screen,before)

    def test_shared_radar_search_and_restart(self):
        with self.running() as (ui,server):
            self.pair(server,self.control,"control")
            for action in ("demo","here","return"):
                status,state=self.control.call(self.url,"/api/radar","POST",{"action":action})
                self.assertEqual(status,200,state)
            self.assertEqual(ui.radar.snapshot()["target"]["body"],"Earth")
            status,state=self.control.call(self.url,"/api/radar?q=Shackleton")
            self.assertEqual(state["results"][0]["kind"],"cross-body")
        with self.running() as (ui,server):
            s=ui.radar.snapshot()
            self.assertEqual(s["base"]["lat"],s["position"]["lat"])
            self.assertEqual(s["target"]["name"],s["base"]["name"])

    def test_builder_upload_checklist_restart_and_controls(self):
        with self.running() as (ui, server):
            self.assertEqual(self.control.call(self.url, "/api/overview")[0],401)
            self.assertEqual(self.control.call(self.url, "/api/missions", "POST", {}, header=False)[0],403)
            control = self.pair(server,self.control,"control")
            crew = self.pair(server,self.crew,"crew")
            self.assertEqual(self.crew.call(self.url,"/api/missions","POST",{})[0],403)
            for path in ("/", "/assets/app.js", "/assets/app.css", "/assets/moon.jpg"):
                self.assertEqual(self.control.call(self.url,path)[0],200)
            for filename, raw in [("../x.txt",b"text"), ("x.pdf",b"not a pdf"),("x.txt",b"\xff")]:
                self.assertEqual(self.control.call(self.url,f"/api/documents/extract?filename={filename}","POST",raw=raw)[0],400)
            code, source = self.control.call(self.url,"/api/documents/extract?filename=report.pdf","POST",raw=text_pdf())
            self.assertEqual(code,200,source)
            self.assertIn("Spectrometer registrar",source["sections"][0]["body"])
            code, txt = self.control.call(self.url,"/api/documents/extract?filename=notes.txt","POST",raw=b"Annotated regolith survey results.")
            self.assertEqual(code,200,txt)
            mission = dict(mission_id="TEST-LUNAR",title="Test research mission",
                           phases=[dict(phase_id="PHASE-1",title="Survey")],
                           tasks=[dict(task_id="TASK-1",title="Test checklist",phase_id="PHASE-1",instructions="Record fixture label.")],
                           contingency_procedures=[dict(contingency_id="PROC-1",title="Fixture protocol",
                           trigger_condition="Training exercise",steps=["Record the test serial.","Close the fixture checklist."],
                           doc_refs=[source["doc_id"]])])
            bundle = dict(mission=mission,documents=[source,txt])
            save = lambda expected=None: self.control.call(self.url,"/api/missions","POST",dict(bundle=bundle,expected=expected))
            code, saved = save()
            self.assertEqual(code,200,saved)
            mission["title"] = "Revised lunar mission"
            code, updated = save(saved["checksum"])
            self.assertEqual(code,200,updated)
            self.assertEqual(save(saved["checksum"])[0],400)
            activation = "/api/missions/TEST-LUNAR/activate"
            self.assertEqual(self.control.call(self.url,activation,"POST",dict(checksum=updated["checksum"]))[0],400)
            self.assertEqual(self.control.call(self.url,activation,"POST",dict(checksum=saved["checksum"],reviewed=True))[0],400)
            self.assertEqual(self.control.call(self.url,activation,"POST",dict(checksum=updated["checksum"],reviewed=True))[0],200)
            self.assertEqual(ui.mission_mgr.active_mission_id,"TEST-LUNAR")
            self.assertTrue(ui.mission_mgr.retrieve_mission_evidence("spectrometer registrar reference",ui.retriever).evidence_available)
            self.assertTrue(all(p.doc_id != source["doc_id"] and "registrar reference" not in p.text
                                for p in ui.retriever.search_space("spectrometer registrar reference").passages))
            code, answer = self.control.call(self.url,"/api/ai/mission/ask","POST",dict(prompt="Show PROC-1 procedure"))
            self.assertEqual(code,200,answer)
            self.assertIn("Record the test serial.\nClose the fixture checklist.",answer["text"])
            self.assertIn(source["doc_id"],answer["citations"])
            self.assertEqual(self.crew.call(self.url,f"/api/ai/mission/conversations/{answer['conversation_id']}")[0],400)
            self.assertEqual(self.control.call(self.url,"/api/task","POST",dict(mission_id="TEST-LUNAR",task_id="TASK-1"))[0],200)
            self.assertEqual(ui.mission_mgr.snapshot()["progress"]["completed_tasks"],1)
            pos = dict(action="position",name="Survey crew",lat=-81,lon=120,source="Manual")
            self.assertEqual(self.control.call(self.url,"/api/navigation","POST",pos)[0],200)
            self.assertEqual(ui.systems.nav(ui.mission_mgr.package)["position"]["lat"],-81)
            ui.systems.update_nav("TEST-LUNAR","target",dict(name="Site",lat=-80,lon=120))
            self.assertEqual(self.control.call(self.url,"/api/navigation")[1]["target"]["name"],"Site")
            self.assertEqual(self.control.call(self.url,"/api/devices/"+crew["id"],"DELETE")[0],200)
            self.assertEqual(self.crew.call(self.url,"/api/system")[0],401)
            self.assertTrue(server.pairing.devices()[0]["id"] == control["id"])
        with self.running() as (ui, server):
            self.assertEqual(self.control.call(self.url,"/api/session")[0],200)
            self.assertEqual(ui.mission_mgr.snapshot()["progress"]["completed_tasks"],1)
            self.assertEqual(self.crew.call(self.url,"/api/session")[0],401)

    def test_two_client_queue_ack_and_persistence(self):
        queued = ["a"*32,"b"*32,"c"*32]
        with self.running() as (ui,server):
            control = self.pair(server,self.control,"control")
            crew = self.pair(server,self.crew,"crew")
            for identifier in queued:
                data = dict(id=identifier,recipient="control",body=f"Crew message {identifier[0]}")
                self.assertEqual(self.crew.call(self.url,"/api/echo","POST",data)[0],200)
                self.assertEqual(self.crew.call(self.url,"/api/echo","POST",data)[0],200)
            self.assertTrue(all(m["acknowledged"] is None for m in ui.systems.messages(crew["id"],"crew")))
        with self.running() as (_,server):
            result = self.control.call(self.url,"/api/echo")[1]
            self.assertEqual({m["id"] for m in result["messages"]},set(queued))
            self.assertEqual(len(result["messages"]),3)
            for identifier in queued:
                self.assertEqual(self.crew.call(self.url,f"/api/echo/{identifier}/ack","POST")[0],400)
                self.assertEqual(self.control.call(self.url,f"/api/echo/{identifier}/ack","POST")[0],200)
                self.assertEqual(self.control.call(self.url,f"/api/echo/{identifier}/ack","POST")[0],200)
            result = self.crew.call(self.url,"/api/echo")[1]
            self.assertEqual([m["acknowledged_by"] for m in result["messages"]],[control["id"]]*3)

    def test_endpoint_selection_preserves_identity_access_and_queued_sender(self):
        with self.running() as (ui,server):
            code = server.pairing.issue("crew")
            status, crew = self.crew.call(self.url, "/api/pair", "POST",
                                          {"code":code,"endpoint":"crew"})
            self.assertEqual(status,200)
            self.assertFalse(crew["can_manage"])
            self.assertTrue(crew["name"].startswith("Browser "))
            message = dict(id="d"*32, recipient="handheld", channel="crew", body="Crew check-in")
            self.assertEqual(self.crew.call(self.url,"/api/echo","POST",message)[0],200)
            status, selected = self.crew.call(self.url,"/api/session/endpoint","POST",{"endpoint":"control"})
            self.assertEqual(status,200)
            self.assertEqual(selected["id"],crew["id"])
            self.assertFalse(selected["can_manage"])
            self.assertEqual(self.crew.call(self.url,"/api/missions","POST",{})[0],403)
            self.assertEqual(self.crew.call(self.url,"/api/echo","POST",message)[0],200)
            received = ui.systems.messages("handheld","handheld")
            self.assertEqual([(item["channel"], item["body"]) for item in received],[("crew","Crew check-in")])
            key = server.pairing.issue_handoff(crew["id"])
            new_token, transferred = server.pairing.redeem_handoff(key)
            self.assertEqual(transferred["id"],crew["id"])
            self.assertEqual(transferred["channel"],"control")
            self.assertFalse(transferred["can_manage"])
            self.assertEqual(self.crew.call(self.url,"/api/session")[0],401)
            self.assertEqual(server.pairing.authenticate(new_token)["id"],crew["id"])
            with self.assertRaises(ValueError):
                server.pairing.redeem_handoff(key)

    def test_detects_active_wifi_address_and_encodes_native_qr(self):
        from exo_connectivity import wifi_status
        from app import Screen
        from wokwi.display_adapter import MAX_CHUNKS, ProtocolEncoder, TFTDisplay
        address = "10.172.110.68"
        commands = {
            ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device", "status"):
                "wlp2s0:wifi:connected\nwlan0:wifi:disconnected\neth0:ethernet:connected",
            ("ip", "-j", "-4", "addr", "show", "up", "scope", "global"):
                json.dumps([{"ifname":"eth0","addr_info":[{"local":"10.10.10.5"}]},
                            {"ifname":"wlp2s0","addr_info":[{"local":address}]}]),
        }
        measurement = wifi_status(lambda *args: commands.get(args,""))
        self.assertEqual(measurement["wifi_interface"],"wlp2s0")
        with self.running() as (ui,server):
            server.stop_monitor.set()
            server.monitor.join(3)
            server.measurements = measurement
            self.assertEqual(server.dashboard_address(),f"http://{address}:{self.port}")
            ui.handheld.go(Screen.PAIR_DEVICE)
            ui.handheld.page = 3
            display = TFTDisplay(handheld=True)
            ui.render(display)
            self.assertLessEqual(len(display.ops),MAX_CHUNKS)
            self.assertTrue(any(op[0]=="r" and op[5]==65535 for op in display.ops))
            self.assertTrue(list(ProtocolEncoder().frame(ui)))
            server.measurements = {"wifi_interface":"wlp2s0","addresses":[]}
            self.assertIsNone(server.dashboard_address())
            server.measurements = measurement | {"addresses":[{"interface":"wlp2s0","address":"10.172.110.69"}]}
            self.assertEqual(server.dashboard_address(),f"http://10.172.110.69:{self.port}")

    def test_shared_inference_exclusivity_and_stream_cancellation(self):
        with self.running() as (ui,server):
            self.pair(server,self.control,"control")
            self.pair(server,self.crew,"crew")
            release = Event()
            finish = Event()
            worker = ui.ai
            real_submit = worker.submit_exo

            def submit(prompt, **kwargs):
                def work():
                    worker.streaming_text = "Lunar"
                    time.sleep(.35)
                    worker.streaming_text = "Lunar regolith"
                    release.wait(5)
                    worker.last_generated = "Lunar regolith source answer"
                    worker.last_citations = ["TEST-RETRIEVAL"]
                    if worker.status != "CANCELLED":
                        worker.status = "READY"
                    finish.set()
                worker.status = "GENERATING"
                worker.thread = Thread(target=work)
                worker.thread.start()
                return True

            worker.submit_exo = submit
            try:
                query = dict(prompt="What are lunar regolith dust hazards?")
                code, job = self.control.call(self.url,"/api/ai/knowledge/ask","POST",query)
                self.assertEqual(code,200,job)
                self.assertEqual(self.crew.call(self.url,"/api/ai/knowledge/ask","POST",query)[0],409)
                self.assertEqual(self.crew.call(self.url,f"/api/generations/{job['id']}/stop","POST")[0],400)
                self.assertFalse(server.runtime.invoke(lambda: ui.ask_knowledge_ai(query["prompt"])))
                server.runtime.invoke(ui.cancel_handheld_ai)
                self.assertEqual(worker.status,"GENERATING")
                # Deterministic procedure lookup remains available to the other client.
                self.assertEqual(self.crew.call(self.url,"/api/ai/mission/ask","POST",
                                               dict(prompt="Show CONT-SXP01-FAULT procedure"))[0],200)
                with self.control.opener.open(self.url + f"/api/generations/{job['id']}",timeout=8) as stream:
                    first = stream.readline()
                    self.assertIn(b"Lunar",first)
                    self.assertEqual(self.control.call(self.url,f"/api/generations/{job['id']}/stop","POST")[0],200)
                    release.set()
                    self.assertTrue(finish.wait(2))
                    self.assertIn(b"cancelled",stream.read())
            finally:
                release.set()
                if worker.thread:
                    worker.thread.join(2)
                worker.submit_exo = real_submit

    def test_pairing_expiry_and_attempt_throttling(self):
        from exo_pairing import Pairing
        from exo_systems import MissionSystems
        pairing = Pairing(MissionSystems(self.dir / "pairing.sqlite"))
        with patch("exo_pairing.time.monotonic", return_value=100):
            code = pairing.issue("crew")
            wrong = "00000000" if code != "00000000" else "11111111"
            for _ in range(5):
                with self.assertRaisesRegex(ValueError, "incorrect"):
                    pairing.pair(wrong, "Crew")
            with self.assertRaisesRegex(ValueError, "inactive"):
                pairing.pair(code, "Crew")
            code = pairing.issue("crew")
        with patch("exo_pairing.time.monotonic", return_value=221):
            self.assertIsNone(pairing.current_code())
            with self.assertRaisesRegex(ValueError, "inactive"):
                pairing.pair(code, "Crew")

    def test_code_rollback_keeps_state(self):
        staged,target,backup = [self.dir / d for d in ("staged","target","backup")]
        staged.mkdir()
        target.mkdir()
        for directory, value in [(staged,"new"),(target,"old")]:
            (directory / "unoq_app.py").write_text(value)
            (directory / "exo_pin.json").write_text(value)
        (staged / "new_module.py").write_text("new")
        backup_code(staged,target,backup)
        apply_code(staged,target,backup)
        self.assertEqual((target / "unoq_app.py").read_text(),"new")
        self.assertEqual((target / "exo_pin.json").read_text(),"old")
        rollback_code(target,backup)
        self.assertEqual((target / "unoq_app.py").read_text(),"old")
        self.assertFalse((target / "new_module.py").exists())
