"""Isolated Operation BLACKOUT demonstration controller for SURVIVE-X EXO."""
from __future__ import annotations

import copy
import threading
import time
import uuid
from typing import Any, Optional

import navigation as nav
from exo_position import RECOVERY_CONFIRM_FIXES
from exo_systems import resource_reading


PRESENTATION_STAGES: list[dict[str, str]] = [
    {
        "id": "mission_setup",
        "title": "Mission Setup",
        "handheld_screen": "MISSION_AI",
        "handheld_cmd": "demo_open_mission",
        "app_label": "Mission Objectives",
        "what_it_does": "Loads the preconfigured LUNA-01 analog mission, objectives, and safety rules.",
        "say": "EXO starts every sortie with a structured mission package. Crew and Ground share the exact same objectives and approved procedures.",
        "do": "Click 'Prepare Stage 1' on Mission Control, then press Enter on the handheld to view Mission Objectives.",
        "controls": "Handheld: Enter = Open Objectives | Arrows = Browse | H = Return to Demo Guide.",
        "primary_label": "Prepare Stage 1 (Start LUNA-01 Demo)",
    },
    {
        "id": "offline_ai",
        "title": "Offline Intelligence",
        "handheld_screen": "MISSION_AI",
        "handheld_cmd": "demo_open_mission_ai",
        "app_label": "Mission AI",
        "what_it_does": "Answers crew mission questions offline from verified local documents without internet or cloud.",
        "say": "When crew need fast guidance offline, Mission AI retrieves verified procedures deterministically in milliseconds.",
        "do": "Click 'Run Offline Query' to load a supported blackout question, then open Mission AI on the handheld.",
        "controls": "Handheld: Enter = Open Mission AI | Arrows = Scroll | H = Return to Demo Guide.",
        "primary_label": "Run Offline Query",
    },
    {
        "id": "navigation",
        "title": "Navigation & Position Reliability",
        "handheld_screen": "LUNAR_NAV",
        "handheld_cmd": "lunar_nav",
        "app_label": "Navigation Radar",
        "what_it_does": "Validates every GPS fix and rejects impossible jumps before showing steering guidance.",
        "say": "Watch what happens if a corrupted 10-degree GPS jump arrives: Position Integrity quarantines it and suppresses unsafe vectors instead of misleading the crew.",
        "do": "Click 'Inject 10-Deg GPS Jump', then open Navigation Radar on the handheld to see Rejected / Suppressed guidance.",
        "controls": "Handheld: Enter = Open Radar | Arrows = Zoom/Select | H = Return to Demo Guide.",
        "primary_label": "Inject 10-Deg GPS Jump",
    },
    {
        "id": "resources",
        "title": "Resource Monitoring",
        "handheld_screen": "RESOURCE_GUARD",
        "handheld_cmd": "resources",
        "app_label": "Resources",
        "what_it_does": "Tracks Oxygen, Water, and Electrical Energy with clear manual/simulated labels and endurance estimates.",
        "say": "Resource Guard restores clean positioning and tracks life support endurance transparently using manual or simulated readings.",
        "do": "Click 'Load Demo Resources', then open Resources on the handheld to inspect Oxygen, Water, and Power.",
        "controls": "Handheld: Enter = Open Resources | Arrows = Select Resource | H = Return to Demo Guide.",
        "primary_label": "Load Demo Resources",
    },
    {
        "id": "echo_comms",
        "title": "ECHO Communication",
        "handheld_screen": "ECHO_LINK",
        "handheld_cmd": "echo",
        "app_label": "Echo Link",
        "what_it_does": "Queues crew messages and reports locally with plain-English delivery states until acknowledged.",
        "say": "ECHO never loses a message. Outgoing check-ins and reports remain queued until the receiving endpoint confirms receipt.",
        "do": "Click 'Send Test Check-in', then open Echo Link on the handheld to inspect the message queue.",
        "controls": "Handheld: Enter = Open Echo Link | Arrows = Select Message | H = Return to Demo Guide.",
        "primary_label": "Send Test Check-in",
    },
    {
        "id": "aegis_emergency",
        "title": "AEGIS Emergency Response",
        "handheld_screen": "CONTINGENCY",
        "handheld_cmd": "contingency",
        "app_label": "AEGIS Emergency",
        "what_it_does": "Guides crew step-by-step through verification, checklist confirmation, report queuing, and ground acknowledgement.",
        "say": "This is Operation BLACKOUT. During a simulated comms loss, Mission Control telemetry freezes while AEGIS guides the crew through verification, checklist steps, and local report queuing. Once we restore comms, Mission Control receives and acknowledges the report.",
        "do": "1) Click 'Trigger Simulated Blackout'. 2) On Handheld: open AEGIS -> Verify -> Checklist -> Confirm all steps -> Prepare -> Queue Report. 3) Click 'Restore Communication & Ack'.",
        "controls": "Handheld: Enter = Follow highlighted Next button | Arrows/Q/E = Move focus | H = Demo Guide.",
        "primary_label": "Trigger Simulated Blackout",
    },
    {
        "id": "black_box",
        "title": "Black Box Mission History",
        "handheld_screen": "BLACK_BOX",
        "handheld_cmd": "exo_black_box",
        "app_label": "Mission History",
        "what_it_does": "Reconstructs a readable chronological timeline of the emergency, crew actions, and communications.",
        "say": "Every action—fault detection, crew confirmations, report queuing, and ground acknowledgement—is preserved in plain English in Black Box.",
        "do": "Click 'Sync Timeline', then open Mission History on the handheld to review the reconstructed timeline.",
        "controls": "Handheld: Enter = Open Mission History | Arrows = Page | H = Return to Demo Guide.",
        "primary_label": "Sync Timeline",
    },
    {
        "id": "atlas",
        "title": "ATLAS Planetary Exploration",
        "handheld_screen": "ATLAS",
        "handheld_cmd": "atlas",
        "app_label": "EXO ATLAS",
        "what_it_does": "Displays an interactive 3D lunar globe with landing sites and coordinate inspection.",
        "say": "EXO ATLAS provides interactive 3D lunar globe exploration for mission briefing and landing site inspection.",
        "do": "Press Enter on the handheld to open EXO ATLAS, rotate the Moon with Arrow keys, and zoom with Q/E.",
        "controls": "Handheld: Arrows = Rotate Moon | Q/E = Zoom | Space = Site Menu | H = Return to Demo Guide.",
        "primary_label": "Ready ATLAS Stage",
    },
    {
        "id": "odyssey",
        "title": "ODYSSEY Mission Training",
        "handheld_screen": "ODYSSEY",
        "handheld_cmd": "odyssey",
        "app_label": "ODYSSEY",
        "what_it_does": "Runs the 3D lunar descent physics trainer using the handheld controls.",
        "say": "Finally, ODYSSEY provides interactive 3D lunar descent training using the exact same handheld controls.",
        "do": "Press Enter on the handheld to launch ODYSSEY and fly a short descent using Arrows and Q/E.",
        "controls": "Handheld: Arrows = Steer | Q/E = Throttle | Enter = Pause/Start | H = Return to Demo Guide.",
        "primary_label": "Ready ODYSSEY Stage",
    },
]


class BlackoutDemoController:
    """Drives real AEGIS, Position Integrity, Radar, and local ECHO outbox logic
    using explicitly tagged simulated telemetry while preserving live user data.
    """

    def __init__(self, ui: Any):
        self.ui = ui
        self._lock = threading.RLock()
        self.active = False
        self.sim_blackout = False
        self.phase = "IDLE"
        self.sim_time = 0.0
        self.last_action = "None"
        self._backup: Optional[dict[str, Any]] = None
        self._blackout_frozen: Optional[dict[str, Any]] = None
        self._demo_incident_ids: set[str] = set()
        self._demo_msg_ids: set[str] = set()
        self.presentation_active = False
        self.stage_idx = 0
        self.last_result = "LUNA-01: Emergency Return ready."
        self._recover_backup()

    def _recover_backup(self) -> None:
        saved = self.ui.systems.get("aegis:sim_backup") if getattr(self.ui, "systems", None) else None
        if isinstance(saved, dict) and saved.get("active"):
            self._backup = saved.get("backup")
            self._blackout_frozen = saved.get("blackout_frozen")
            self._demo_incident_ids = set(saved.get("demo_incident_ids") or [])
            self.active = True
            self.sim_blackout = bool(saved.get("sim_blackout", False))
            self.phase = str(saved.get("phase", "RECOVERED"))
            self.last_action = str(saved.get("last_action", "Recovered active demo after restart"))

    def _persist_backup(self) -> None:
        if not getattr(self.ui, "systems", None):
            return
        with self.ui.systems.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._backup is None:
                self.ui.systems._write(db, "aegis:sim_backup", None)
            else:
                b = dict(self._backup)
                mode = b.get("sensor_mode")
                if hasattr(mode, "name"):
                    b["sensor_mode_name"] = mode.name
                    b.pop("sensor_mode", None)
                self.ui.systems._write(db, "aegis:sim_backup", {
                    "active": self.active,
                    "sim_blackout": self.sim_blackout,
                    "phase": self.phase,
                    "last_action": self.last_action,
                    "backup": b,
                    "blackout_frozen": self._blackout_frozen,
                    "demo_incident_ids": sorted(self._demo_incident_ids),
                })

    def _ensure_started(self) -> None:
        if not self.active:
            self.start_mission()

    def _track_current_incident(self) -> None:
        st = self.ui.systems.get("aegis:state")
        if st and st.get("incident_id"):
            self._demo_incident_ids.add(st["incident_id"])
            self._persist_backup()

    def _feed_sim_fix(
        self,
        lat: float,
        lon: float,
        *,
        has_fix: bool = True,
        accuracy_m: float = 3.5,
        timestamp: Optional[float] = None,
    ) -> None:
        ts = self.sim_time if timestamp is None else timestamp
        self.ui.sim_lat = lat
        self.ui.sim_lon = lon
        self.ui.sim_gps_timestamp = ts
        self.ui.sim_has_fix = has_fix
        self.ui.sim_accuracy_m = accuracy_m if has_fix else None
        self.ui.navigation_state()
        if hasattr(self.ui, "radar"):
            self.ui.radar.snapshot()

    def start_mission(self) -> dict[str, Any]:
        with self._lock:
            if not self.active:
                mid = self.ui.mission_mgr.package["mission_id"]
                with self.ui.systems.transaction() as db:
                    row = db.execute("SELECT MAX(id) FROM events").fetchone()
                    max_event_id = int(row[0] or 0) if row else 0
                self._backup = {
                    "sensor_mode": self.ui.sensor_mode,
                    "sim_lat": getattr(self.ui, "sim_lat", 0.0),
                    "sim_lon": getattr(self.ui, "sim_lon", 0.0),
                    "sim_gps_timestamp": getattr(self.ui, "sim_gps_timestamp", 0.0),
                    "sim_has_fix": getattr(self.ui, "sim_has_fix", True),
                    "sim_accuracy_m": getattr(self.ui, "sim_accuracy_m", None),
                    "radar_pos": self.ui.radar.config().get("position") if hasattr(self.ui, "radar") else None,
                    "nav": self.ui.systems.nav(self.ui.mission_mgr.package),
                    "aegis_state": self.ui.systems.get("aegis:state"),
                    "incident": self.ui.systems.get("incident"),
                    "max_event_id": max_event_id,
                    "mission_id": mid,
                }
                self._demo_incident_ids.clear()

            self.active = True
            self.sim_blackout = False
            self.phase = "NOMINAL"
            self.last_action = "Simulated analog mission started"
            self.sim_time = time.time() - 7.0
            self.ui.sensor_mode = nav.SensorMode.SIMULATED
            if hasattr(self.ui, "position_integrity"):
                self.ui.position_integrity.reset()
            if hasattr(self.ui, "radar"):
                self.ui.radar.last = None
                self.ui.radar.start = None
                self.ui.radar.last_stamp = None
            # Ensure local Earth base waypoint for analog RTB calculation without touching Moon waypoints
            nav_cfg = self.ui.systems.nav(self.ui.mission_mgr.package)
            if not nav_cfg.get("base") or nav_cfg["base"].get("body") != "Earth":
                self.ui.systems.update_nav(
                    self.ui.mission_mgr.package["mission_id"],
                    "base",
                    {"name": "Analog Hab Base (SIM)", "lat": 12.9735, "lon": 77.5960, "body": "Earth", "source": "Simulated", "category": "Base"},
                )
            self._feed_sim_fix(12.97160, 77.59460, accuracy_m=3.5)
            self.ui.aegis.evaluate()
            self._persist_backup()
            return self.status()

    def trigger_blackout(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            pkg = self.ui.mission_mgr.package
            mid = pkg["mission_id"]
            if self._blackout_frozen is None:
                self._blackout_frozen = copy.deepcopy({
                    "frozen_at": time.time(),
                    "aegis": self.ui.aegis.evaluate(),
                    "aegis_timeline": self.ui.aegis.reconstruct(),
                    "resources": self.ui.systems.resources(mid, config=pkg.get("resource_config")),
                    "navigation": self.ui.radar.snapshot(),
                    "events": self.ui.systems.events(limit=12),
                    "echo_messages": self.ui.systems.conversation("control", 0),
                })
            self.sim_blackout = True
            self.phase = "COMM_BLACKOUT"
            self.last_action = "Simulated communication blackout triggered"
            self.ui.aegis.evaluate()
            self._track_current_incident()
            return self.status()

    def mc_frozen_snapshot(self) -> Optional[dict[str, Any]]:
        if self.sim_blackout and self._blackout_frozen is not None:
            return self._blackout_frozen
        return None

    def inject_gps_jump(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.sim_time = min(time.time(), self.sim_time + 1.0)
            self.phase = "GPS_JUMP_REJECTED"
            self.last_action = "Injected 10-degree impossible GPS jump"
            self._feed_sim_fix(22.97160, 87.59460, accuracy_m=4.0)
            self.ui.aegis.evaluate()
            self._track_current_incident()
            return self.status()

    def simulate_gps_loss(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.sim_time = min(time.time(), self.sim_time + 1.0)
            self.phase = "GPS_LOST"
            self.last_action = "Simulated GPS signal loss"
            self._feed_sim_fix(12.97160, 77.59460, has_fix=False)
            self.ui.aegis.evaluate()
            self._track_current_incident()
            return self.status()

    def inject_equipment_fault(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.phase = "EQUIPMENT_FAULT"
            self.last_action = "Injected simulated SXP-01 equipment fault"
            self.ui.aegis.flag_anomaly(
                "EQUIPMENT_FAULT",
                "Simulated SXP-01 thermal/sensor anomaly",
                severity="HIGH",
                source="SIM_OPERATION_BLACKOUT",
                is_simulated=True,
            )
            self._track_current_incident()
            return self.status()

    def inject_low_resources(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.phase = "LOW_RESOURCES"
            self.last_action = "Simulated low oxygen and critical power"
            mid = self.ui.mission_mgr.package["mission_id"]
            self.ui.systems.record(mid, "oxygen", resource_reading("oxygen", 18, 100, 6.0, "L", "Simulated"))
            self.ui.systems.record(mid, "power", resource_reading("power", 8, 100, 10.0, "Wh", "Simulated"))
            self.ui.aegis.evaluate()
            self._track_current_incident()
            return self.status()

    def restore_conditions(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.restore_positioning()
            self.restore_communication()
            mid = self.ui.mission_mgr.package["mission_id"]
            self.ui.systems.record(mid, "oxygen", resource_reading("oxygen", 82, 100, 4.0, "L", "Simulated"))
            self.ui.systems.record(mid, "power", resource_reading("power", 74, 100, 8.0, "Wh", "Simulated"))
            self.phase = "CONDITIONS_RESTORED"
            self.last_action = "Simulated positioning, comms, and resources restored (crew resolution still required)"
            self.ui.aegis.evaluate()
            return self.status()

    def restore_positioning(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.phase = "POSITION_RESTORED"
            self.last_action = "Restoring positioning with consistent fixes"
            for i in range(RECOVERY_CONFIRM_FIXES + 1):
                self.sim_time = min(time.time(), self.sim_time + 1.0)
                self._feed_sim_fix(12.97162 + i * 0.00001, 77.59462 + i * 0.00001, accuracy_m=3.2)
            self.ui.aegis.evaluate()
            return self.status()

    def restore_communication(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.sim_blackout = False
            self._blackout_frozen = None
            self.phase = "COMM_RESTORED"
            self.last_action = "Communication restored and queued simulated reports acknowledged"
            # Acknowledge only simulated demo reports in the local ECHO outbox
            for rid in list(self._demo_incident_ids):
                try:
                    self.ui.systems.acknowledge(rid, "Mission Control (SIM)", "control")
                except Exception:
                    pass
            self.ui.aegis.evaluate()
            return self.status()

    def reset_demo(self) -> dict[str, Any]:
        with self._lock:
            self.sim_blackout = False
            demo_ids = list(self._demo_incident_ids)
            msg_ids = list(self._demo_msg_ids)
            with self.ui.systems.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                for rid in demo_ids:
                    db.execute("DELETE FROM echo_reports WHERE id=?", (rid,))
                    db.execute("DELETE FROM messages WHERE id=?", (rid,))
                    db.execute("DELETE FROM state WHERE key=?", (f"aegis:timeline:{rid}",))
                for mid in msg_ids:
                    db.execute("DELETE FROM messages WHERE id=?", (mid,))
                if self._backup is not None:
                    clauses = [
                        "detail LIKE '%[SIM%]%'",
                        "detail LIKE '%SIM_OPERATION_BLACKOUT%'",
                        "detail LIKE '%Analog Hab Base (SIM)%'",
                        "detail LIKE 'Position rejected: Implausible jump: 1,533,344.9m%'",
                        "detail LIKE 'Lunar guidance stopped%'",
                    ]
                    params: list[Any] = [self._backup["max_event_id"]]
                    for rid in demo_ids:
                        clauses.append("detail LIKE ?")
                        params.append(f"%{rid[:8]}%")
                    db.execute(
                        f"DELETE FROM events WHERE id > ? AND ({' OR '.join(clauses)})",
                        tuple(params),
                    )
                    self.ui.systems._write(db, "aegis:state", self._backup["aegis_state"])
                    self.ui.systems._write(db, "incident", self._backup["incident"])
                    self.ui.systems._write(db, "aegis:sim_backup", None)
            if self._backup is not None:
                mode_val = self._backup.get("sensor_mode") or (
                    getattr(nav.SensorMode, self._backup["sensor_mode_name"])
                    if self._backup.get("sensor_mode_name") else nav.SensorMode.SIMULATED
                )
                self.ui.sensor_mode = mode_val
                self.ui.sim_lat = self._backup["sim_lat"]
                self.ui.sim_lon = self._backup["sim_lon"]
                self.ui.sim_gps_timestamp = self._backup["sim_gps_timestamp"]
                self.ui.sim_has_fix = self._backup["sim_has_fix"]
                self.ui.sim_accuracy_m = self._backup["sim_accuracy_m"]
                if hasattr(self.ui, "radar"):
                    self.ui.radar.configure("position", self._backup["radar_pos"])
                    self.ui.radar.last = None
                    self.ui.radar.start = None
                    self.ui.radar.last_stamp = None
                old_nav = self._backup["nav"]
                mid = self._backup["mission_id"]
                if old_nav.get("base"):
                    self.ui.systems.update_nav(mid, "base", old_nav["base"])
                if old_nav.get("target"):
                    self.ui.systems.update_nav(mid, "target", old_nav["target"])
                else:
                    self.ui.systems.clear_target(mid)
            if hasattr(self.ui, "position_integrity"):
                self.ui.position_integrity.reset()
            self._backup = None
            self._blackout_frozen = None
            self._demo_incident_ids.clear()
            self._demo_msg_ids.clear()
            self.active = False
            self.phase = "IDLE"
            self.stage_idx = 0
            self.last_action = "Demonstration reset to pre-demo live state"
            self.last_result = "Demonstration reset cleanly."
            self.ui.aegis.evaluate()
            return self.status()

    def start_presentation(self) -> dict[str, Any]:
        with self._lock:
            self.start_mission()
            self.presentation_active = True
            self.stage_idx = 0
            self.last_result = "Guided Demo started at Stage 1: Mission Setup."
            if getattr(self.ui, "handheld", None):
                self.ui.handheld.go(self.ui.handheld.screens.HOME)
                self.ui.handheld.overlay = "demo_guide"
                self.ui.handheld.focus = 0
            return self.status()

    def exit_presentation(self) -> dict[str, Any]:
        with self._lock:
            self.presentation_active = False
            self.last_result = "Exited Guided Presentation Mode."
            if getattr(self.ui, "handheld", None) and self.ui.handheld.overlay == "demo_guide":
                self.ui.handheld.overlay = None
                self.ui.handheld.focus = 0
            return self.status()

    def set_presentation_stage(self, idx: int) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.presentation_active = True
            self.stage_idx = max(0, min(len(PRESENTATION_STAGES) - 1, int(idx)))
            st = PRESENTATION_STAGES[self.stage_idx]
            self.last_result = f"Moved to Stage {self.stage_idx + 1}/9: {st['title']}."
            return self.status()

    def run_presentation_action(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_started()
            self.presentation_active = True
            sid = PRESENTATION_STAGES[self.stage_idx]["id"]
            if sid == "mission_setup":
                self.start_mission()
                self.last_result = "LUNA-01 analog mission is active with preconfigured objectives."
            elif sid == "offline_ai":
                q = "What should we do during a communication blackout?"
                ans = self.ui.mission_mgr.deterministic_answer(q)
                self.ui.mission_messages = [("You", q), ("AI", ans)]
                self.last_result = "Offline Mission AI answered the blackout question deterministically."
            elif sid == "navigation":
                self.inject_gps_jump()
                self.last_result = "10-degree GPS jump injected and rejected; Radar guidance suppressed."
            elif sid == "resources":
                self.restore_positioning()
                mid = self.ui.mission_mgr.package["mission_id"]
                self.ui.systems.record(mid, "oxygen", resource_reading("oxygen", 78, 100, 4.0, "L", "Simulated"))
                self.ui.systems.record(mid, "water", resource_reading("water", 14, 20, 0.5, "L", "Simulated"))
                self.ui.systems.record(mid, "power", resource_reading("power", 64, 100, 8.0, "Wh", "Simulated"))
                self.last_result = "Position restored and simulated Oxygen, Water, and Power readings loaded."
            elif sid == "echo_comms":
                msg_id = uuid.uuid4().hex
                self._demo_msg_ids.add(msg_id)
                self.ui.systems.send(msg_id, "handheld", "handheld", "control", "Crew check-in: LUNA-01 demo nominal", "Normal")
                self.last_result = "Safe test check-in queued in Echo Link."
            elif sid == "aegis_emergency":
                if not self.sim_blackout:
                    self.trigger_blackout()
                    self.last_result = "Simulated blackout active. Complete crew steps on the handheld, then restore comms."
                else:
                    self.restore_communication()
                    self.last_result = "Communication restored and simulated report acknowledged."
            elif sid == "black_box":
                if self.sim_blackout:
                    self.restore_communication()
                self.last_result = "Black Box timeline synced and ready for review on the handheld."
            elif sid == "atlas":
                self.last_result = "EXO ATLAS 3D lunar globe ready on the handheld."
            elif sid == "odyssey":
                self.last_result = "ODYSSEY 3D lunar descent trainer ready on the handheld."
            return self.status()

    def presentation_state(self) -> dict[str, Any]:
        stage = PRESENTATION_STAGES[self.stage_idx]
        primary_lbl = stage["primary_label"]
        if stage["id"] == "aegis_emergency" and self.sim_blackout:
            primary_lbl = "Restore Communication & Ack (Simulated)"
        return {
            "active": self.presentation_active,
            "stage_index": self.stage_idx,
            "total_stages": len(PRESENTATION_STAGES),
            "stage": dict(stage, primary_label=primary_lbl),
            "stages": [{"index": i, "id": s["id"], "title": s["title"]} for i, s in enumerate(PRESENTATION_STAGES)],
            "last_result": self.last_result,
        }

    def status(self) -> dict[str, Any]:
        pos_rep = self.ui.position_report() if hasattr(self.ui, "position_report") else None
        return {
            "active": self.active,
            "simulated_only": True,
            "sim_blackout": self.sim_blackout,
            "phase": self.phase,
            "last_action": self.last_action,
            "sensor_mode": getattr(self.ui.sensor_mode, "name", str(self.ui.sensor_mode)),
            "position_state": pos_rep.state.value if pos_rep is not None else "UNKNOWN",
            "guidance_allowed": pos_rep.guidance_allowed if pos_rep is not None else False,
            "demo_incident_ids": sorted(self._demo_incident_ids),
            "presentation": self.presentation_state(),
        }
