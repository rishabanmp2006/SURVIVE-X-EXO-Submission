"""AEGIS Contingency Orchestration, Offline Procedure Matching, ECHO Deduplication,
Black Box Reconstruction, and isolated 13-step Operation BLACKOUT validation.
"""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import navigation as nav
from app import Action, Screen, SURVIVEXApp
from exo_aegis import EchoDeliveryState, IncidentState
from exo_systems import resource_reading
from hardware_sensors import LiveSensors
from wokwi.display_adapter import TFTDisplay


class AegisAndBlackoutTests(unittest.TestCase):
    def test_offline_procedure_matching_ranking_ambiguity_and_latency(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                mgr = ui.mission_mgr
                for prompt in (
                    "What should we do during a communication blackout?",
                    "Earth link down and lost contact",
                    "comms outage during EVA",
                ):
                    ans = mgr.deterministic_answer(prompt)
                    self.assertIsNotNone(ans)
                    self.assertEqual(ans["category"], "EMERGENCY_PROCEDURE")
                    self.assertEqual(ans["procedure_id"], "CONT-COMM-BLACKOUT")
                    self.assertEqual(ans["source"], "APPROVED_MISSION_PACKAGE")
                    self.assertFalse(ans["abstained"])
                    self.assertLess(ans["match_ms"], 50.0)

                sxp = mgr.deterministic_answer("SXP-01 sensor fault isolation")
                self.assertEqual(sxp["procedure_id"], "CONT-SXP01-FAULT")
                self.assertFalse(sxp["abstained"])

                # Ambiguous fault query requests operator selection instead of fabricating
                amb = mgr.deterministic_answer("emergency procedure")
                self.assertTrue(amb["abstained"])
                self.assertEqual(amb["category"], "PROCEDURE_LOOKUP")
            finally:
                ui.close()

    def test_operation_blackout_13_steps_isolated_e2e(self):
        with tempfile.TemporaryDirectory() as folder:
            t = [1_700_000_000.0]
            sensors = LiveSensors(clock=lambda: t[0], monotonic=lambda: t[0] - 1_700_000_000.0)
            wp = str(Path(folder) / "wp.json")
            ui = SURVIVEXApp(
                storage_path=wp,
                live_sensors=sensors,
                live_start=True,
                live_declination=-1.1,
                handheld=True,
            )
            try:
                with patch("exo_position.time.time", side_effect=lambda: t[0]), \
                     patch("exo_aegis.time.time", side_effect=lambda: t[0]), \
                     patch("exo_systems.time.time", side_effect=lambda: t[0]), \
                     patch("exo_echo.time.time", side_effect=lambda: t[0]):
                    mid = ui.mission_mgr.package["mission_id"]

                    # 1. Normal operation: valid GNSS + base + Mission Control connected
                    sensors._gps = nav.GPSReading(
                        12.9716, 77.5946, timestamp=t[0], has_fix=True, accuracy_m=3.5,
                        sensor_mode=nav.SensorMode.LIVE_GNSS, provenance="TEST_GNSS",
                    )
                    ui.systems.update_nav(mid, "base", {
                        "name": "Habitat", "lat": 12.9740, "lon": 77.5970, "body": "Earth", "source": "Manual", "category": "Base",
                    })
                    ui.systems.record(mid, "power", resource_reading("power", 80, 100, 5, "Wh", "Simulated"))
                    control = {"id": "ctrl-1", "channel": "control", "name": "Mission Control"}
                    crew = {"id": "hh-1", "channel": "handheld", "name": "Handheld"}
                    ui.systems.set("echo_contact", {"device": "ctrl-1", "at": t[0], "event": 0, "process": "p1"}, "Echo Link", "Control connected")
                    self.assertEqual(ui.aegis.evaluate()["severity"], "NOMINAL")

                    # 2. Communication outage (heartbeat aged > 25s)
                    t[0] += 28.0
                    # 3. Simulated equipment anomaly + critical power
                    ui.systems.record(mid, "power", resource_reading("power", 8, 100, 10, "Wh", "Simulated"))
                    ui.aegis.flag_anomaly("EQUIPMENT_FAULT", "SXP-01 bus thermal anomaly", severity="HIGH", is_simulated=True)

                    # 4-5. Implausible 10-degree GPS jump -> Position Integrity Engine rejects, Radar suppresses
                    sensors._gps = nav.GPSReading(
                        22.9716, 87.5946, timestamp=t[0], has_fix=True, accuracy_m=3.5,
                        sensor_mode=nav.SensorMode.LIVE_GNSS, provenance="TEST_GNSS",
                    )
                    rad = ui.radar.snapshot()
                    self.assertFalse(rad["guidance_allowed"])
                    self.assertIsNone(rad["guidance"])
                    self.assertIsNone(rad["return"])

                    # 6-7. AEGIS correlates multi-anomaly incident & matches blackout procedure
                    st = ui.aegis.evaluate()
                    inc_id = st["incident_id"]
                    kinds = {a["kind"] for a in st["anomalies"]}
                    self.assertIn("COMM_BLACKOUT", kinds)
                    self.assertIn("EQUIPMENT_FAULT", kinds)
                    self.assertIn("POSITION_INTEGRITY", kinds)
                    self.assertIn("RESOURCE_POWER", kinds)

                    # 8. Operator verifies incident & confirms checklist steps
                    st = ui.aegis.verify_incident()
                    self.assertEqual(st["procedure"]["contingency_id"], "CONT-COMM-BLACKOUT")
                    st = ui.aegis.confirm_step(0)
                    st = ui.aegis.confirm_step(1)
                    self.assertEqual(st["checklist_done"], 2)
                    self.assertEqual(st["state"], IncidentState.RESPONSE_IN_PROGRESS.value)

                    # 9-10. Automatic structured report prepared & queued idempotently during blackout
                    st = ui.aegis.prepare_report()
                    self.assertEqual(st["echo_state"], EchoDeliveryState.DRAFT.value)
                    self.assertTrue(st["report_packet"]["is_simulated"])
                    self.assertEqual(st["report_packet"]["position_integrity"]["state"], "REJECTED")

                    st = ui.aegis.queue_report()
                    st_dup = ui.aegis.queue_report()  # Retry must NOT duplicate message row
                    self.assertEqual(st_dup["echo_state"], EchoDeliveryState.QUEUED_LOCALLY.value)
                    with ui.systems.transaction() as db:
                        msg_cnt = db.execute("SELECT COUNT(*) FROM messages WHERE id=?", (inc_id,)).fetchone()[0]
                    self.assertEqual(msg_cnt, 1)

                    # Persistence across restart: re-open SURVIVEXApp on same wp.json / systems.sqlite
                    ui.close()
                    ui2 = SURVIVEXApp(
                        storage_path=wp,
                        live_sensors=sensors,
                        live_start=True,
                        live_declination=-1.1,
                        handheld=True,
                    )
                    try:
                        # 11-12. Communication restored -> offer -> receiver ACK -> incident ACKNOWLEDGED
                        reloaded = ui2.aegis.evaluate()
                        self.assertEqual(reloaded["incident_id"], inc_id)
                        ui2.systems.offered([inc_id], "ctrl-1", "control")
                        self.assertEqual(ui2.aegis.evaluate()["echo_state"], EchoDeliveryState.TRANSMISSION_ATTEMPTED.value)
                        ui2.systems.acknowledge(inc_id, "ctrl-1", "control")
                        acked = ui2.aegis.evaluate()
                        self.assertEqual(acked["echo_state"], EchoDeliveryState.DELIVERED_ACKNOWLEDGED.value)
                        self.assertEqual(acked["state"], IncidentState.ACKNOWLEDGED.value)

                        # 13. Black Box reconstructs the incident timeline cleanly
                        tl = ui2.aegis.reconstruct(inc_id)
                        ev_kinds = [e["kind"] for e in tl["events"]]
                        for expected_kind in ("FAULT_DETECTED", "PROCEDURE_SELECTED", "CHECKLIST_STEP", "REPORT_PREPARED", "REPORT_QUEUED", "RECEIVER_ACKNOWLEDGED"):
                            self.assertIn(expected_kind, ev_kinds)
                        # Restore link contact, GNSS fix, and nominal power before resolving incident
                        t[0] += 1.0
                        ui2.systems.set("echo_contact", {"device": "ctrl-1", "at": t[0], "event": 0, "process": "p2"}, "Echo Link", "Control restored")
                        ui2.systems.record(mid, "power", resource_reading("power", 80, 100, 5, "Wh", "Simulated"))
                        sensors._gps = nav.GPSReading(
                            12.97161, 77.59461, timestamp=t[0], has_fix=True, accuracy_m=3.5,
                            sensor_mode=nav.SensorMode.LIVE_GNSS, provenance="TEST_GNSS",
                        )
                        ui2.position_integrity.reset()
                        ui2.aegis.resolve_incident("Operation BLACKOUT complete")
                        self.assertEqual(ui2.aegis.evaluate()["state"], IncidentState.RESOLVED.value)
                    finally:
                        ui2.close()
            finally:
                try:
                    ui.close()
                except Exception:
                    pass

    def test_handheld_home_aegis_carousel_and_full_joystick_encoder_navigation(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                from app import Action
                h = ui.handheld
                self.assertEqual(h.carousel_idx, 0)
                h.go(Screen.HOME)
                d_home = TFTDisplay(handheld=True)
                ui.render(d_home)
                texts = [op[5] for op in d_home.ops if op[0] == "t"]
                self.assertIn("AEGIS", texts)
                # Bottom-right pill removed; only target 0 is 'contingency'
                self.assertEqual([i for i, t in enumerate(h.targets) if t[-1] == "contingency"], [0])

                # Joystick RIGHT moves away from AEGIS, LEFT navigates back to AEGIS, SELECT opens it
                ui.handle_action(Action.RIGHT)
                self.assertEqual(h.carousel_idx, 1)
                ui.render(TFTDisplay(handheld=True))
                self.assertNotIn("contingency", [t[-1] for t in h.targets])
                ui.handle_action(Action.LEFT)
                self.assertEqual(h.carousel_idx, 0)
                ui.render(TFTDisplay(handheld=True))
                ui.handle_action(Action.SELECT)
                self.assertEqual(ui.current_screen, Screen.CONTINGENCY)

                # Inside Nominal AEGIS: navigate with joystick/encoder to Flag Anomaly and open Active Dashboard
                def render_cmds():
                    d = TFTDisplay(handheld=True)
                    ui.render(d)
                    return [t[-1] for t in h.targets]

                def focus_and_select(target_cmd):
                    cmds = render_cmds()
                    idx = cmds.index(target_cmd)
                    steps = (idx - h.focus) % len(cmds)
                    for _ in range(steps):
                        ui.handle_action(Action.ENC_CW)
                    self.assertEqual(h.focus, idx)
                    ui.handle_action(Action.SELECT)

                focus_and_select("exo_aegis_flag")
                self.assertIsNotNone(ui.aegis.evaluate()["incident_id"])
                self.assertEqual(h.focus, 0)

                # Home carousel shows ALERT badge when active
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.HOME)
                d_alert = TFTDisplay(handheld=True)
                ui.render(d_alert)
                alert_texts = [op[5] for op in d_alert.ops if op[0] == "t"]
                self.assertIn("AEGIS", alert_texts)
                self.assertIn("ALERT", alert_texts)

                # Re-enter AEGIS via short press
                ui.handle_action(Action.SELECT)
                self.assertEqual(ui.current_screen, Screen.CONTINGENCY)

                # Verify -> Checklist -> Procedure Selector -> Select Proc -> Checklist -> Confirm Step -> Prepare -> Queue -> Timeline -> Resolve
                focus_and_select("exo_aegis_verify")
                focus_and_select(("exo_page", 2))
                self.assertEqual(h.page, 2)
                focus_and_select(("exo_page", 4))
                self.assertEqual(h.page, 4)
                focus_and_select(("exo_aegis_select", "CONT-SXP01-FAULT"))
                self.assertEqual(h.page, 0)
                focus_and_select(("exo_page", 1))
                self.assertEqual(h.page, 1)
                for step_i in range(len(ui.aegis.evaluate()["checklist"])):
                    focus_and_select(("exo_aegis_step", step_i))
                    if step_i + 1 < len(ui.aegis.evaluate()["checklist"]):
                        focus_and_select(("exo_offset", step_i + 1))
                focus_and_select(("exo_page", 0))
                self.assertEqual(h.page, 0)
                focus_and_select("exo_aegis_prepare")
                focus_and_select("exo_aegis_queue")
                focus_and_select(("exo_page", 3))
                self.assertEqual(h.page, 3)
                focus_and_select(("exo_page", 0))
                ui.systems.acknowledge(ui.aegis.evaluate()["report_id"], "Mission Control (SIM)", "control")
                focus_and_select("exo_aegis_resolve")
                self.assertEqual(ui.aegis.evaluate()["state"], IncidentState.RESOLVED.value)
                self.assertEqual(h.focus, 0)

                # Joystick long press (Action.HOME) returns Home from AEGIS
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.HOME)
            finally:
                ui.close()

    def test_authenticated_home_opens_aegis_with_legacy_open_incident_and_preserves_pin_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            pin_file = Path(folder) / "exo_pin.json"
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True, pin_path=str(pin_file))
            try:
                from app import Action
                h = ui.handheld
                ui.pin_mgr.set_enabled(True)
                h.go(Screen.PIN_LOCK)
                self.assertEqual(ui.current_screen, Screen.PIN_LOCK)
                for d in "1234":
                    ui.handle_action(Action.CHAR_INPUT, d)
                self.assertEqual(ui.current_screen, Screen.HOME)

                # Simulate pre-AEGIS unclosed incident in store without aegis:state (production crash trigger)
                ui.systems.set_incident(ui.mission_mgr.package, "CONT-SXP01-FAULT")
                self.assertIsNone(ui.systems.get("aegis:state"))

                # Select AEGIS from authenticated Home carousel -> must open CONTINGENCY, not crash/re-lock
                self.assertEqual(h.carousel_idx, 0)
                ui.render(TFTDisplay(handheld=True))
                ui.handle_action(Action.SELECT)
                self.assertEqual(ui.current_screen, Screen.CONTINGENCY)
                d_aegis = TFTDisplay(handheld=True)
                ui.render(d_aegis)
                aegis_texts = " ".join(op[5] for op in d_aegis.ops if op[0] == "t")
                self.assertIn("Active Contingency Incident", aegis_texts)
                self.assertEqual(ui.aegis.evaluate()["procedure"]["contingency_id"], "CONT-SXP01-FAULT")

                # Return Home and verify PIN lock still works when explicitly locked
                ui.handle_action(Action.HOME)
                self.assertEqual(ui.current_screen, Screen.HOME)
                h.activate("quick_settings")
                h.activate("lock_device")
                self.assertEqual(ui.current_screen, Screen.PIN_LOCK)
            finally:
                ui.close()

    def test_blackout_demo_controller_end_to_end_repeatable_and_nav_rtb_consistency(self):
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            try:
                from exo_position import PositionState

                # Genuine pre-demo event & Moon base must survive reset intact
                ui.systems.event("Mission", "Genuine pre-demo log entry")
                mid = ui.mission_mgr.package["mission_id"]
                ui.systems.update_nav(mid, "base", {"name": "Mare Base", "lat": 0.67, "lon": 23.47, "body": "Moon", "source": "Mission"})

                # Verify NAV VALID + Moon base reports Off-body instead of false SUPPRESSED
                st_nom = ui.aegis.evaluate()
                self.assertEqual(st_nom["capabilities"]["return_to_base"], "Off-body (Moon base)")

                # Run two full repeatable cycles of the Operation BLACKOUT demo controller
                for _cycle in range(2):
                    s1 = ui.simulator.start_mission()
                    self.assertTrue(s1["active"])
                    self.assertEqual(s1["position_state"], PositionState.VALID.value)

                    s2 = ui.simulator.trigger_blackout()
                    self.assertTrue(s2["sim_blackout"])
                    st = ui.aegis.evaluate()
                    self.assertEqual(st["title"], "Communication Blackout")

                    s3 = ui.simulator.inject_gps_jump()
                    self.assertEqual(s3["position_state"], PositionState.REJECTED.value)
                    self.assertFalse(ui.radar.snapshot()["guidance_allowed"])

                    s4 = ui.simulator.simulate_gps_loss()
                    self.assertIn(s4["position_state"], (PositionState.UNAVAILABLE.value, PositionState.STALE.value))

                    ui.simulator.inject_equipment_fault()

                    # Handheld reflects simulated incident cleanly without '?' or old abbreviations
                    ui.handheld.go(Screen.CONTINGENCY)
                    d_aegis = TFTDisplay(handheld=True)
                    ui.render(d_aegis)
                    rendered = " ".join(op[5] for op in d_aegis.ops if op[0] == "t")
                    self.assertIn("Communication Blackout", rendered)
                    self.assertIn("Position:", rendered)
                    self.assertIn("Comms:", rendered)
                    self.assertIn("Next:", rendered)
                    self.assertNotIn("·", rendered)

                    # Operator workflow: verify -> confirm step -> prepare -> queue during blackout
                    ui.aegis.verify_incident()
                    ui.aegis.confirm_step(0)
                    ui.aegis.prepare_report(notes="Isolated demo")
                    q_st = ui.aegis.queue_report(recipient="control")
                    self.assertEqual(q_st["echo_state"], EchoDeliveryState.QUEUED_LOCALLY.value)

                    # Restore positioning & communication -> acknowledged locally
                    s5 = ui.simulator.restore_positioning()
                    self.assertEqual(s5["position_state"], PositionState.VALID.value)
                    ui.simulator.restore_communication()
                    ack_st = ui.aegis.evaluate()
                    self.assertEqual(ack_st["echo_state"], EchoDeliveryState.DELIVERED_ACKNOWLEDGED.value)

                    tl = ui.aegis.reconstruct()
                    kinds = [e["kind"] for e in tl["events"]]
                    self.assertIn("RECEIVER_ACKNOWLEDGED", kinds)

                    # Reset cleans up demo records and restores genuine pre-demo state
                    res = ui.simulator.reset_demo()
                    self.assertFalse(res["active"])
                    self.assertEqual(ui.systems.nav(ui.mission_mgr.package)["base"]["body"], "Moon")
                    ev_details = [e["detail"] for e in ui.systems.events(limit=20)]
                    self.assertIn("Genuine pre-demo log entry", ev_details)
            finally:
                ui.close()

    def test_backend_role_enforcement_and_simulator_restart_isolation(self):
        import json
        import socket
        import threading
        from urllib.error import HTTPError
        from urllib.request import HTTPCookieProcessor, Request, build_opener
        from exo_web import MissionControl
        from exo_simulator import BlackoutDemoController
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder:
            ui = SURVIVEXApp(storage_path=str(Path(folder) / "wp.json"), handheld=True)
            mc = MissionControl(ui, port, "127.0.0.1")
            ui.mission_control = mc
            mc.start()
            while not mc.server.started:
                time.sleep(0.02)
            stop_tick = threading.Event()
            def _pump():
                while not stop_tick.is_set():
                    ui.tick()
                    time.sleep(0.01)
            pump = threading.Thread(target=_pump, daemon=True)
            pump.start()
            try:
                url = f"http://127.0.0.1:{port}"
                opener = build_opener(HTTPCookieProcessor())
                def call(path, body):
                    req = Request(
                        url + path,
                        method="POST",
                        data=json.dumps(body).encode(),
                        headers={"Content-Type": "application/json", "X-EXO-Request": "1"},
                    )
                    try:
                        with opener.open(req, timeout=5) as resp:
                            return resp.status, json.loads(resp.read())
                    except HTTPError as err:
                        with err:
                            return err.code, json.loads(err.read())

                code = mc.pairing.issue("control")
                status, _ = call("/api/pair", {"code": code, "name": "Ground Ops"})
                self.assertEqual(status, 200)

                # Start simulated emergency & test restart recovery + genuine concurrent event preservation
                ui.simulator.start_mission()
                ui.simulator.trigger_blackout()
                ui.systems.event("Mission", "Genuine concurrent crew note")

                # Ground personnel CANNOT confirm crew checklist steps or verify crew incidents
                s_step, _ = call("/api/aegis/action", {"action": "confirm_step", "step_index": 0})
                self.assertEqual(s_step, 403)
                s_ver, _ = call("/api/aegis/action", {"action": "verify"})
                self.assertEqual(s_ver, 403)

                # Ground personnel CAN send instructions via ECHO
                s_inst, _ = call("/api/aegis/action", {"action": "send_instruction", "instruction": "Hold at Sector 2"})
                self.assertEqual(s_inst, 200)

                # Simulate service restart mid-demo: re-instantiate controller from persisted backup
                sim2 = BlackoutDemoController(ui)
                self.assertTrue(sim2.active)
                sim2.reset_demo()
                ev_details = [e["detail"] for e in ui.systems.events(limit=50)]
                self.assertIn("Genuine concurrent crew note", ev_details)
            finally:
                stop_tick.set()
                pump.join(timeout=1)
                mc.close()
                ui.close()


if __name__ == "__main__":
    unittest.main()
