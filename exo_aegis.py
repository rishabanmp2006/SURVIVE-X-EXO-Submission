"""AEGIS — Autonomous Emergency Guidance and Incident Support.

Upgrades Contingency Mode into a deterministic, persistent, multi-anomaly
incident orchestrator correlating Position Integrity, Resource Guard,
Navigation/Radar, Offline Procedures, ECHO Outbox, Black Box, and Mission Control.
"""
from collections import Counter
from enum import Enum
import json
import time
from typing import Any, Optional
import uuid

from exo_position import PositionState
from navigation import finite_number


def return_guidance(vector):
    distance, bearing = vector.get("distance_m"), vector.get("bearing_deg")
    span = f"{distance:.0f}m" if finite_number(distance) and distance >= 0 else "Distance unavailable"
    course = f"{bearing:.0f} deg" if finite_number(bearing) else "bearing unavailable"
    return f"{span} @ {course}"


class IncidentState(str, Enum):
    DETECTED = "Detected"
    AWAITING_VERIFICATION = "Awaiting operator verification"
    PROCEDURE_SELECTED = "Procedure selected"
    RESPONSE_IN_PROGRESS = "Response in progress"
    REPORT_PREPARED = "Report prepared"
    QUEUED_OR_TRANSMITTED = "Queued or transmitted"
    ACKNOWLEDGED = "Acknowledged"
    RESOLVED = "Resolved"


class EchoDeliveryState(str, Enum):
    NONE = "Not prepared"
    DRAFT = "Draft"
    QUEUED_LOCALLY = "Queued locally"
    TRANSMISSION_ATTEMPTED = "Transmission attempted"
    DELIVERED_ACKNOWLEDGED = "Delivered / Acknowledged"
    FAILED = "Failed"


_SEVERITY_RANK = {"CRITICAL": 3, "HIGH": 2, "ELEVATED": 1, "INFO": 0}


class AegisOrchestrator:
    """Deterministic, persistent contingency lifecycle & Black Box timeline manager."""

    STATE_KEY = "aegis:state"
    TIMELINE_KEY = "aegis:timeline"

    def __init__(self, ui):
        self.ui = ui

    @property
    def store(self):
        return self.ui.systems

    def _now(self) -> float:
        return time.time()

    def _read_state(self) -> Optional[dict[str, Any]]:
        state = self.store.get(self.STATE_KEY)
        if not isinstance(state,dict) or not state.get("incident_id"):
            return None
        state.setdefault("state", IncidentState.AWAITING_VERIFICATION.value)
        state.setdefault("mission", self.ui.mission_mgr.active_mission_id)
        state.setdefault("severity", "Unknown")
        state["anomalies"] = [dict({"kind":"UNKNOWN","severity":"INFO","detail":"Details unavailable"},**a)
                              for a in state.get("anomalies") or [] if isinstance(a,dict)]
        state["checklist"] = [dict({"done":False},**c) for c in state.get("checklist") or []
                              if isinstance(c,dict) and c.get("step")]
        for field in ("checklist_total","checklist_done"):
            if not isinstance(state.get(field),int):
                state[field] = len(state["checklist"]) if field=="checklist_total" else sum(bool(x["done"]) for x in state["checklist"])
        if state.get("procedure") and not isinstance(state["procedure"],dict):
            state["procedure"] = None
        return state

    def _write_state(self, state: dict[str, Any], detail: str = "") -> None:
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            self.store._write(db, self.STATE_KEY, state)
            if detail:
                self.store._event(db, "Contingency", f"[{state['incident_id'][:8]}] {detail}")

    def _append_timeline(
        self,
        incident_id: str,
        kind: str,
        detail: str,
        *,
        source: str = "AEGIS",
        is_simulated: bool = False,
        category: str = "Contingency",
    ) -> None:
        now = self._now()
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            timeline = self.store._read(db, self.TIMELINE_KEY, [])
            if timeline:
                last = timeline[-1]
                if (
                    last.get("incident_id") == incident_id
                    and last.get("kind") == kind
                    and last.get("detail") == detail
                ):
                    return
            entry = {
                "incident_id": incident_id,
                "at": now,
                "kind": kind,
                "detail": detail,
                "source": source,
                "is_simulated": bool(is_simulated or getattr(self.ui,"training",False)),
            }
            timeline.append(entry)
            if len(timeline) > 200:
                timeline = timeline[-200:]
            self.store._write(db, self.TIMELINE_KEY, timeline)
            sim_tag = " [SIMULATED]" if is_simulated else ""
            self.store._event(db, category, f"[{incident_id[:8]}] {kind}: {detail}{sim_tag}")

    def _echo_link(self):
        mc = getattr(self.ui, "mission_control", None)
        return getattr(mc, "echo_link", None) if mc else None

    def _comm_status(self, now: float) -> tuple[str, bool, Optional[dict]]:
        sim = getattr(self.ui, "simulator", None)
        if getattr(self.ui,"training",False) and not sim.sim_blackout:
            return "Exercise link enabled", False, None
        if sim is not None and getattr(sim, "sim_blackout", False):
            return "Simulated comms blackout", True, {"state": "Simulated comms blackout", "simulated": True}
        link = self._echo_link()
        if link is not None:
            st = link.status()
            outage = st.get("outage")
            active_outage = bool(outage and outage.get("restored") is None)
            # A missing initial contact is unknown. ECHO records an outage
            # after a previously active receiver misses its heartbeat.
            offline = active_outage or bool(st.get("last_contact") and st["state"] in (
                "Mission Control offline", "Mission Control endpoint unavailable"))
            if not active_outage and not st.get("last_contact"):
                return "Awaiting receiver", False, st
            return st["state"], offline, st
        contact = self.store.get("echo_contact")
        if not contact:
            return "Mission Control not paired", False, None
        elapsed = now - float(contact.get("at", 0))
        if elapsed >= 25.0:
            return "Mission Control offline", True, {"state": "Mission Control offline", "elapsed_s": round(elapsed, 1)}
        return "Mission Control connected", False, {"state": "Mission Control connected", "elapsed_s": round(elapsed, 1)}

    def _collect_anomalies(self) -> tuple[list[dict[str, Any]], list[str], dict[str, str]]:
        now = self._now()
        anomalies: list[dict[str, Any]] = []
        missing_info: list[str] = []
        capabilities: dict[str, str] = {}

        # 1. Position Integrity Engine
        pos_rep = self.ui.position_report() if hasattr(self.ui, "position_report") else None
        if pos_rep is not None:
            if pos_rep.state in (PositionState.REJECTED, PositionState.RECOVERING):
                anomalies.append({
                    "kind": "POSITION_INTEGRITY",
                    "severity": "HIGH",
                    "detail": pos_rep.reason,
                    "source": pos_rep.provenance,
                    "is_simulated": pos_rep.is_simulated,
                    "at": now,
                })
                capabilities["navigation"] = f"SUPPRESSED ({pos_rep.state.value})"
            elif pos_rep.state in (PositionState.STALE, PositionState.UNAVAILABLE):
                if pos_rep.last_reliable is not None or pos_rep.state == PositionState.STALE:
                    anomalies.append({
                        "kind": "POSITION_LOST",
                        "severity": "ELEVATED",
                        "detail": pos_rep.reason,
                        "source": pos_rep.provenance,
                        "is_simulated": pos_rep.is_simulated,
                        "at": now,
                    })
                capabilities["navigation"] = f"UNAVAILABLE ({pos_rep.state.value})"
                missing_info.append(f"Live position: {pos_rep.reason}")
            elif pos_rep.state == PositionState.DEGRADED:
                capabilities["navigation"] = f"DEGRADED ({pos_rep.source} +/-{pos_rep.uncertainty_m or '?'}m)"
            else:
                capabilities["navigation"] = f"VALID ({pos_rep.source})"
        else:
            capabilities["navigation"] = "UNKNOWN"

        # 2. ECHO Communications
        comm_label, is_blackout, _ = self._comm_status(now)
        capabilities["echo"] = "OFFLINE (LOCAL OUTBOX)" if is_blackout else comm_label.upper()
        if is_blackout:
            anomalies.append({
                "kind": "COMM_BLACKOUT",
                "severity": "CRITICAL",
                "detail": "Mission Control heartbeat timeout / communication blackout",
                "source": "ECHO_MONITOR",
                "is_simulated": bool(getattr(self.ui,"training",False)),
                "at": now,
            })

        # 3. Resource Guard
        mission_snap = self.ui.mission_mgr.snapshot()
        res = self.store.resources(mission_snap["mission_id"], config=mission_snap.get("resource_config"))
        res_issues = []
        for rkind, rdata in res.get("readings", {}).items():
            st = rdata.get("status")
            if st in ("Critical", "Warning", "Stale"):
                res_issues.append(f"{rkind}:{st}")
                anomalies.append({
                    "kind": f"RESOURCE_{rkind.upper()}",
                    "severity": "CRITICAL" if st == "Critical" else "ELEVATED",
                    "detail": f"{rkind} {st} ({rdata.get('quantity')}/{rdata.get('capacity')} {rdata.get('unit','')})",
                    "source": rdata.get("source", "Resource Guard"),
                    "is_simulated": str(rdata.get("source", "")).lower().startswith("sim"),
                    "at": now,
                })
            elif st in ("Unavailable", "Not recorded", "Unknown"):
                missing_info.append(f"Resource {rkind}: {st}")
        capabilities["resources"] = ", ".join(res_issues) if res_issues else ("Incomplete" if any(x.startswith("Resource ") for x in missing_info) else "NOMINAL")

        # 4. Mission task outcomes (e.g., SXP-01 FAULT_DETECTED, COMM_BLACKOUT)
        for task in mission_snap.get("tasks", []):
            out = task.get("selected_outcome")
            if out in ("FAULT_DETECTED", "DIAGNOSTIC_FAILED", "COMM_BLACKOUT"):
                anomalies.append({
                    "kind": "MISSION_OUTCOME_" + out,
                    "severity": "HIGH",
                    "detail": f"Task {task['task_id']} reported {out}",
                    "source": mission_snap["mission_id"],
                    "is_simulated": True,
                    "at": now,
                })

        # 5. Radar return-to-base check
        radar_snap = self.ui.radar.snapshot() if getattr(self.ui, "radar", None) else {}
        ret_vec = radar_snap.get("return")
        if ret_vec and radar_snap.get("guidance_allowed"):
            capabilities["return_to_base"] = return_guidance(ret_vec)
        elif radar_snap.get("base"):
            if radar_snap.get("guidance_allowed"):
                body = (radar_snap.get("base") or {}).get("body", "Moon")
                capabilities["return_to_base"] = f"Off-body ({body} base)"
            else:
                capabilities["return_to_base"] = "Suppressed (no trusted fix)"
        else:
            capabilities["return_to_base"] = "No base set"
            missing_info.append("Return-to-base waypoint not set")

        return anomalies, missing_info, capabilities

    def evaluate(self) -> dict[str, Any]:
        """Correlate subsystem telemetry, update/open active incident, and compute guidance."""
        anomalies, missing_info, capabilities = self._collect_anomalies()
        current = self._read_state()
        now = self._now()

        # Sync existing delivery state if a report exists
        if current and current.get("state") != IncidentState.RESOLVED.value:
            self._merge_anomalies(current, anomalies)
            current["title"] = self._incident_title(current.get("anomalies", []), current.get("procedure"))
            current["capabilities"] = capabilities
            current["missing_info"] = missing_info
            current["updated_at"] = now
            self._sync_delivery_in_place(current)
            self._refresh_recommendation(current)
            self._write_state(current)
            return current

        if anomalies:
            return self._open_incident(anomalies, missing_info, capabilities)

        legacy = self.store.get("incident")
        if legacy and not legacy.get("closed_at"):
            legacy_proc = legacy.get("procedure") if isinstance(legacy.get("procedure"),dict) else {}
            opened = self._open_incident([{
                "kind": "LEGACY_INCIDENT",
                "severity": "HIGH",
                "detail": legacy_proc.get("title") or "Active contingency incident",
                "source": "EXO_STORE",
                "is_simulated": False,
                "at": now,
            }], missing_info, capabilities)
            if legacy_proc.get("contingency_id"):
                try:
                    return self.select_procedure(legacy_proc["contingency_id"])
                except ValueError:
                    opened["uncertainty"].append("Previous procedure unavailable")
                    self._write_state(opened)
            return opened

        return {
            "incident_id": current.get("incident_id") if current else None,
            "state": current.get("state") if current else IncidentState.RESOLVED.value,
            "severity": "NOMINAL",
            "anomalies": [],
            "missing_info": missing_info,
            "capabilities": capabilities,
            "procedure": None,
            "alternatives": [],
            "procedure_ambiguous": False,
            "checklist": [],
            "checklist_done": 0,
            "checklist_total": 0,
            "report_id": None,
            "echo_state": EchoDeliveryState.NONE.value,
            "recommended_action": "All monitored systems nominal",
            "uncertainty": [m for m in missing_info],
        }

    def flag_anomaly(
        self,
        kind: str,
        detail: str,
        *,
        severity: str = "HIGH",
        source: str = "SIMULATED_TELEMETRY",
        is_simulated: bool = True,
    ) -> dict[str, Any]:
        """Inject or operator-flag an explicit anomaly (e.g. simulated equipment fault)."""
        anomaly = {
            "kind": kind.upper(),
            "severity": severity.upper(),
            "detail": detail,
            "source": source,
            "is_simulated": bool(is_simulated),
            "at": self._now(),
        }
        anomalies, missing_info, capabilities = self._collect_anomalies()
        anomalies.append(anomaly)
        current = self._read_state()
        if current and current.get("state") != IncidentState.RESOLVED.value:
            self._merge_anomalies(current, [anomaly])
            current["capabilities"] = capabilities
            current["missing_info"] = missing_info
            current["updated_at"] = self._now()
            if not current.get("procedure"):
                self._suggest_procedure(current)
            self._refresh_recommendation(current)
            self._write_state(current)
            self._append_timeline(
                current["incident_id"], "ANOMALY_DETECTED", detail,
                source=source, is_simulated=is_simulated,
            )
            return current
        return self._open_incident(anomalies, missing_info, capabilities)

    @staticmethod
    def _incident_title(anomalies: list[dict[str, Any]], proc: Optional[dict[str, Any]] = None) -> str:
        kinds = {a.get("kind", "") for a in anomalies}
        if "COMM_BLACKOUT" in kinds:
            return "Communication Blackout"
        if "EQUIPMENT_FAULT" in kinds or "MISSION_OUTCOME_FAULT_DETECTED" in kinds:
            return "Equipment Fault"
        if "POSITION_INTEGRITY" in kinds:
            return "Position Integrity Alert"
        if "POSITION_LOST" in kinds:
            return "Position Signal Lost"
        if any(k.startswith("RESOURCE_") for k in kinds):
            return "Resource Critical Alert"
        if proc and proc.get("title"):
            return str(proc["title"])
        return "Active Contingency Incident"

    def _open_incident(
        self,
        anomalies: list[dict[str, Any]],
        missing_info: list[str],
        capabilities: dict[str, str],
    ) -> dict[str, Any]:
        now = self._now()
        inc_id = uuid.uuid4().hex
        top_sev = max(anomalies, key=lambda a: _SEVERITY_RANK.get(a.get("severity", "INFO"), 0))["severity"]
        state = {
            "incident_id": inc_id,
            "title": self._incident_title(anomalies),
            "mission": self.ui.mission_mgr.package["mission_id"],
            "state": IncidentState.AWAITING_VERIFICATION.value,
            "severity": top_sev,
            "opened_at": now,
            "updated_at": now,
            "verified_at": None,
            "resolved_at": None,
            "anomalies": anomalies,
            "missing_info": missing_info,
            "capabilities": capabilities,
            "procedure": None,
            "alternatives": [],
            "procedure_ambiguous": False,
            "checklist": [],
            "checklist_done": 0,
            "checklist_total": 0,
            "report_id": None,
            "report_packet": None,
            "echo_state": EchoDeliveryState.NONE.value,
            "recommended_action": "Verify active incident and confirm matched procedure",
            "uncertainty": list(missing_info),
        }
        self._suggest_procedure(state)
        self._refresh_recommendation(state)
        self._write_state(state)
        summary = "; ".join(a["detail"] for a in anomalies[:3])
        sim_any = any(a.get("is_simulated") for a in anomalies)
        self._append_timeline(inc_id, "FAULT_DETECTED", summary, source="AEGIS", is_simulated=sim_any)
        # Keep legacy incident key synchronized for existing components
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            self.store._write(db, "incident", {
                "id": inc_id,
                "mission": state["mission"],
                "procedure": state["procedure"],
                "opened_at": now,
                "closed_at": None,
            })
        return state

    def _merge_anomalies(self, current: dict[str, Any], new_anomalies: list[dict[str, Any]]) -> None:
        existing = {(a["kind"], a["detail"]) for a in current.get("anomalies", [])}
        added = []
        for a in new_anomalies:
            key = (a["kind"], a["detail"])
            if key not in existing:
                current.setdefault("anomalies", []).append(a)
                existing.add(key)
                added.append(a)
        if added:
            current["severity"] = max(
                current["anomalies"],
                key=lambda a: _SEVERITY_RANK.get(a.get("severity", "INFO"), 0),
            )["severity"]
            if not current.get("procedure"):
                self._suggest_procedure(current)
            for a in added:
                self._append_timeline(
                    current["incident_id"], "ANOMALY_CORRELATED", a["detail"],
                    source=a.get("source", "AEGIS"), is_simulated=bool(a.get("is_simulated")),
                )

    def _suggest_procedure(self, state: dict[str, Any]) -> None:
        kinds = [a["kind"] for a in state.get("anomalies", [])]
        details = " ".join(a["detail"] for a in state.get("anomalies", []))
        res = self.ui.mission_mgr.match_procedures(details, anomalies=kinds)
        if (res["top"] or {}).get("source")=="UNVERIFIED REFERENCE" or (
                not getattr(self.ui,"training",False) and (res["top"] or {}).get("source")=="TRAINING ONLY"):

            res = dict(res,top=None,matches=[])
        state["alternatives"] = res["matches"]
        state["procedure_ambiguous"] = bool(res["ambiguous"])
        state["procedure_match_ms"] = res["match_ms"]
        if res["top"] and not res["ambiguous"] and not state.get("procedure"):
            state["suggested_procedure"] = res["top"]
        else:
            state["suggested_procedure"] = res["top"]

    def verify_incident(self) -> dict[str, Any]:
        state = self.evaluate()
        if not state.get("incident_id") or state["state"] == IncidentState.RESOLVED.value:
            raise ValueError("No active incident to verify.")
        state["verified_at"] = self._now()
        self._write_state(state)
        self._append_timeline(state["incident_id"], "OPERATOR_VERIFIED", "Operator verified anomaly conditions", source="OPERATOR")
        if state.get("suggested_procedure") and not state.get("procedure_ambiguous") and not state.get("procedure"):
            return self.select_procedure(state["suggested_procedure"]["contingency_id"])
        state["state"] = IncidentState.AWAITING_VERIFICATION.value
        self._refresh_recommendation(state)
        self._write_state(state)
        self._append_timeline(state["incident_id"], "OPERATOR_VERIFIED", "Operator verified anomaly conditions", source="OPERATOR")
        return state

    def select_procedure(self, procedure_id: str) -> dict[str, Any]:
        state = self._read_state()
        if not state or state.get("state") == IncidentState.RESOLVED.value:
            raise ValueError("No active incident.")
        match = self.ui.mission_mgr.match_procedures(procedure_id)
        proc = next((p for p in match["matches"] if p["contingency_id"] == procedure_id), None)
        if proc and proc.get("source")=="UNVERIFIED REFERENCE":
            raise ValueError("Reference documents cannot authorize emergency procedures.")
        if proc and proc.get("source")=="TRAINING ONLY" and not getattr(self.ui,"training",False):
            raise ValueError("Use the training console for this exercise.")
        if proc is None:
            raise ValueError(f"Approved procedure '{procedure_id}' not found.")
        state["procedure"] = proc
        state["procedure_ambiguous"] = False
        state["checklist"] = [{"step": s, "done": False, "at": None} for s in proc["steps"]]
        state["checklist_done"] = 0
        state["checklist_total"] = len(proc["steps"])
        state["state"] = IncidentState.PROCEDURE_SELECTED.value
        state["updated_at"] = self._now()
        self._refresh_recommendation(state)
        self._write_state(state)
        self._append_timeline(
            state["incident_id"],
            "PROCEDURE_SELECTED",
            f"{proc['contingency_id']} ({proc['source']})",
            source="OPERATOR",
        )
        return state

    def confirm_step(self, step_index: Optional[int] = None) -> dict[str, Any]:
        state = self._read_state()
        if not state or not state.get("checklist"):
            raise ValueError("Select a procedure first.")
        checklist = state["checklist"]
        if step_index is None:
            idx = next((i for i, item in enumerate(checklist) if not item["done"]), None)
            if idx is None:
                return state
        else:
            if not 0 <= step_index < len(checklist):
                raise ValueError("Invalid checklist step.")
            idx = step_index
        if checklist[idx]["done"]:
            return state
        exercise = getattr(self.ui,"training",False) and (state.get("procedure") or {}).get("contingency_id")=="L07-COMM-01"
        if exercise:
            if any(not step["done"] for step in checklist[:idx]):
                raise ValueError("Confirm earlier steps first.")
            if idx == 6:
                self._sync_delivery_in_place(state)
                if state.get("echo_state") != EchoDeliveryState.DELIVERED_ACKNOWLEDGED.value:
                    raise ValueError("Await receiver acknowledgement.")
        checklist[idx]["done"] = True
        checklist[idx]["at"] = self._now()
        state["checklist_done"] = sum(1 for c in checklist if c["done"])
        state["state"] = IncidentState.RESPONSE_IN_PROGRESS.value
        state["updated_at"] = self._now()
        self._refresh_recommendation(state)
        self._write_state(state)
        self._append_timeline(
            state["incident_id"],
            "CHECKLIST_STEP",
            f"Step {idx + 1}/{len(checklist)} confirmed",
            source="OPERATOR",
        )
        if exercise and idx == 3:
            return self.prepare_report()
        if exercise and idx == 5:
            return self.queue_report()
        return state

    def prepare_report(self, *, notes: str = "", crew: str = "") -> dict[str, Any]:
        state = self.evaluate()
        inc_id = state.get("incident_id")
        if not inc_id or state.get("state") == IncidentState.RESOLVED.value:
            raise ValueError("No active incident for report preparation.")

        now = self._now()
        pos_rep = self.ui.position_report() if hasattr(self.ui, "position_report") else None
        proc = state.get("procedure")
        sim_flags = [a for a in state.get("anomalies", []) if a.get("is_simulated")]
        is_sim_report = bool(sim_flags) or (pos_rep is not None and pos_rep.is_simulated)
        comm_label, _, _ = self._comm_status(now)

        packet = {
            "id": inc_id,  # Stable ID prevents duplicate report rows across retries/restarts
            "incident_id": inc_id,
            "type": "Emergency",
            "category": "Communications" if any(a["kind"] == "COMM_BLACKOUT" for a in state["anomalies"]) else "Equipment fault",
            "created": now,
            "mission": state.get("mission"),
            "name": self.ui.mission_mgr.package.get("title"),
            "revision": self.ui.mission_mgr.package.get("revision"),
            "severity": state.get("severity"),
            "is_simulated": is_sim_report,
            "observed_fault": "; ".join(a["detail"] for a in state.get("anomalies", [])),
            "anomalies": state.get("anomalies", []),
            "available_state": state.get("capabilities", {}),
            "missing_or_invalid": state.get("missing_info", []),
            "position_integrity": pos_rep.to_dict() if pos_rep is not None else None,
            "procedure": {
                "id": proc.get("contingency_id") if proc else None,
                "title": proc.get("title") if proc else None,
                "source": proc.get("source") if proc else None,
                "checklist_done": state.get("checklist_done", 0),
                "checklist_total": state.get("checklist_total", 0),
                "steps": state.get("checklist", []),
            },
            "communication": comm_label,
            "crew_manual": crew or None,
            "notes": notes or ("SIMULATED TELEMETRY INCIDENT REPORT" if is_sim_report else ""),
        }

        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id, sent FROM echo_reports WHERE id=?", (inc_id,)).fetchone()
            if existing:
                db.execute("UPDATE echo_reports SET packet=? WHERE id=?", (json.dumps(packet), inc_id))
            else:
                db.execute("INSERT INTO echo_reports VALUES(?,?,?,NULL,NULL)", (inc_id, "handheld", json.dumps(packet)))
            self.store._event(db, "Echo Link", f"[{inc_id[:8]}] AEGIS incident report prepared")

        state["report_id"] = inc_id
        state["report_packet"] = packet
        if state["state"] not in (IncidentState.QUEUED_OR_TRANSMITTED.value, IncidentState.ACKNOWLEDGED.value):
            state["state"] = IncidentState.REPORT_PREPARED.value
            state["echo_state"] = EchoDeliveryState.DRAFT.value
        state["updated_at"] = now
        self._sync_delivery_in_place(state)
        self._refresh_recommendation(state)
        self._write_state(state)
        self._append_timeline(
            inc_id,
            "REPORT_PREPARED",
            f"Prepared structured report {inc_id[:8]} ({'SIMULATED' if is_sim_report else 'LIVE'})",
            source="AEGIS",
            is_simulated=is_sim_report,
        )
        return state

    def queue_report(self, *, recipient: str = "control") -> dict[str, Any]:
        state = self._read_state()
        if not state or not state.get("incident_id") or state.get("state") == IncidentState.RESOLVED.value:
            raise ValueError("No active incident.")
        if not state.get("report_id"):
            state = self.prepare_report()
        rid = state["report_id"]
        packet = state["report_packet"]
        sim_prefix = "[SIMULATED] " if packet.get("is_simulated") else ""
        body = f"{sim_prefix}AEGIS Emergency · {packet['mission']} · {packet['category']} · {rid[:8]}"[:999]

        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            existing_msg = db.execute("SELECT id FROM messages WHERE id=?", (rid,)).fetchone()
            if not existing_msg:
                self.store._send(db, rid, "handheld", "handheld", recipient, body, "Emergency")
                self.store._event(db, "Echo Link", f"[{rid[:8]}] Emergency report queued · {recipient}")
            contact = self.store._read(db, "echo_contact", {}) if recipient == "control" else {}
            db.execute(
                "UPDATE echo_reports SET sent=?, intended=? WHERE id=? AND sent IS NULL",
                (self._now(), contact.get("device"), rid),
            )

        state["state"] = IncidentState.QUEUED_OR_TRANSMITTED.value
        state["echo_state"] = EchoDeliveryState.QUEUED_LOCALLY.value
        state["updated_at"] = self._now()
        self._sync_delivery_in_place(state)
        self._refresh_recommendation(state)
        self._write_state(state)
        self._append_timeline(rid, "REPORT_QUEUED", f"Queued idempotently for {recipient}", source="ECHO")
        return state

    def _sync_delivery_in_place(self, state: dict[str, Any]) -> None:
        rid = state.get("report_id")
        if not rid:
            state["echo_state"] = EchoDeliveryState.NONE.value
            return
        with self.store.transaction() as db:
            msg = db.execute("SELECT acknowledged, acknowledged_by FROM messages WHERE id=?", (rid,)).fetchone()
            att = db.execute("SELECT attempts, at FROM echo_attempts WHERE id=?", (rid,)).fetchone()
            rep = db.execute("SELECT sent FROM echo_reports WHERE id=?", (rid,)).fetchone()

        prev_echo = state.get("echo_state")
        if msg and msg["acknowledged"] is not None:
            state["echo_state"] = EchoDeliveryState.DELIVERED_ACKNOWLEDGED.value
            if state["state"] != IncidentState.RESOLVED.value:
                state["state"] = IncidentState.ACKNOWLEDGED.value
            if prev_echo != EchoDeliveryState.DELIVERED_ACKNOWLEDGED.value:
                self._append_timeline(
                    rid,
                    "RECEIVER_ACKNOWLEDGED",
                    f"Acknowledged by {msg['acknowledged_by'] or 'control'}",
                    source="ECHO",
                )
        elif att and att["attempts"] > 0:
            state["echo_state"] = EchoDeliveryState.TRANSMISSION_ATTEMPTED.value
        elif msg or (rep and rep["sent"] is not None):
            state["echo_state"] = EchoDeliveryState.QUEUED_LOCALLY.value
        elif rep:
            state["echo_state"] = EchoDeliveryState.DRAFT.value

    def resolve_incident(self, note: str = "") -> dict[str, Any]:
        state = self._read_state()
        if not state or state.get("state") == IncidentState.RESOLVED.value:
            raise ValueError("No active incident to resolve.")
        now = self._now()
        state["state"] = IncidentState.RESOLVED.value
        state["resolved_at"] = now
        state["updated_at"] = now
        state["recommended_action"] = "Incident resolved"
        self._write_state(state)
        with self.store.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            inc = self.store._read(db, "incident")
            if inc and not inc.get("closed_at"):
                inc["closed_at"] = now
                self.store._write(db, "incident", inc)
        self._append_timeline(
            state["incident_id"],
            "INCIDENT_RESOLVED",
            note or "Operator closed incident",
            source="OPERATOR",
        )
        return state

    def _refresh_recommendation(self, state: dict[str, Any]) -> None:
        st = state["state"]
        if st == IncidentState.DETECTED.value or (st == IncidentState.AWAITING_VERIFICATION.value and not state.get("verified_at")):
            state["recommended_action"] = "Verify incident & confirm procedure"
        elif state.get("procedure_ambiguous") and not state.get("procedure"):
            state["recommended_action"] = "Select matching procedure"
        elif not state.get("procedure"):
            state["recommended_action"] = "Select contingency procedure"
        elif state.get("checklist_done", 0) < state.get("checklist_total", 0):
            nxt = state.get("checklist_done", 0) + 1
            state["recommended_action"] = f"Confirm step {nxt}/{state['checklist_total']}"
        elif not state.get("report_id"):
            state["recommended_action"] = "Prepare emergency report"
        elif state.get("echo_state") == EchoDeliveryState.DRAFT.value:
            state["recommended_action"] = "Queue report in ECHO outbox"
        elif state.get("echo_state") in (EchoDeliveryState.QUEUED_LOCALLY.value, EchoDeliveryState.TRANSMISSION_ATTEMPTED.value):
            state["recommended_action"] = "Await link & receiver ACK"
        elif st == IncidentState.ACKNOWLEDGED.value:
            state["recommended_action"] = "Resolved? Close incident"
        else:
            state["recommended_action"] = "Review Black Box timeline"

    def reconstruct(self, incident_id: Optional[str] = None) -> dict[str, Any]:
        """Reconstruct ordered Black Box timeline for the current or specified incident."""
        state = self._read_state() or {}
        target_id = incident_id or state.get("incident_id")
        raw_timeline = self.store.get(self.TIMELINE_KEY, [])
        items = [dict({"kind":"Event","detail":"Details unavailable"},**e) for e in raw_timeline or []
                 if isinstance(e,dict) and (not target_id or e.get("incident_id") == target_id)
                 and isinstance(e.get("at",0),(int,float))]
        items.sort(key=lambda e: (float(e.get("at", 0.0)), e.get("kind", "")))
        return {
            "incident_id": target_id,
            "state": state.get("state") if state.get("incident_id") == target_id else None,
            "severity": state.get("severity") if state.get("incident_id") == target_id else None,
            "echo_state": state.get("echo_state") if state.get("incident_id") == target_id else None,
            "event_count": len(items),
            "counts": dict(Counter(e["kind"] for e in items)),
            "events": items,
        }
