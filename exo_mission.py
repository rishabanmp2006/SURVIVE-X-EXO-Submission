"""Deterministic Mission Core, Guard V2, and atomic local persistence for SURVIVE-X: EXO V2.

Critical emergency procedures and checklists are strictly deterministic:
- Exact verbatim steps from mission JSON (no LLM improvisation).
- Preserves task dependencies, conditional branches, outcomes, and progress across restarts.
- Compatible with Stage 05 Web Mission Builder local JSON schema.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from exo_retrieval import MissionEvidenceIndex, RetrievalResult, ScopedRetrievalEngine

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_MISSION_PATH = ROOT_DIR / "data" / "missions" / "luna-01.json"
DEFAULT_MISSION_DOCS_PATH = ROOT_DIR / "data" / "missions" / "luna-01-docs.json"
DEFAULT_MISSION_STATE_PATH = ROOT_DIR / "exo_mission_state.json"


@dataclass(frozen=True)
class TaskEvaluation:
    task_id: str
    is_applicable: bool
    state: str  # LOCKED | AVAILABLE | IN_PROGRESS | COMPLETED | FAILED | NOT_APPLICABLE
    unmet_prerequisites: list[str]
    locked_reason: str
    active_contingency_id: str | None


class MissionManager:
    """Manages active mission package, deterministic Mission Guard, documents, and persistence."""

    def __init__(
        self,
        mission_path: Path | str = DEFAULT_MISSION_PATH,
        docs_path: Path | str = DEFAULT_MISSION_DOCS_PATH,
        state_path: Path | str = DEFAULT_MISSION_STATE_PATH,
        *, bundle=None,
    ):
        self.mission_path = Path(mission_path)
        self.docs_path = Path(docs_path)
        self.state_path = Path(state_path)
        self.package: dict[str, Any] = {}
        self.documents: list[dict[str, Any]] = []
        self.task_records: dict[str, dict[str, Any]] = {}
        self.active_mission_id: str = "LUNA-01"
        self.bundle = bundle
        self.load()

    @property
    def has_active_mission(self) -> bool:
        return bool(self.active_mission_id and self.package.get("mission_id"))

    @classmethod
    def empty(cls, state_path: Path | str = DEFAULT_MISSION_STATE_PATH) -> "MissionManager":
        return cls(state_path=state_path, bundle={"mission": None, "documents": []})

    def load(self) -> None:
        if self.bundle is not None:
            if not self.bundle.get("mission"):
                self.package = {
                    "schema_version": "exo-mission-v2",
                    "mission_id": "",
                    "title": "No active mission",
                    "safety_notice": "No active mission deployed.",
                    "objectives": [],
                    "required_equipment": [],
                    "waypoints": [],
                    "phases": [],
                    "tasks": [],
                    "contingency_procedures": [],
                    "resource_config": {},
                }
                self.documents = []
                self.active_mission_id = ""
                self.evidence_index = MissionEvidenceIndex([], self.package)
                self.task_records = {}
                return
            self.package = self.bundle["mission"]
            self.documents = self.bundle.get("documents", [])
        else:
            self.package = json.loads(self.mission_path.read_text(encoding="utf-8"))
            self.documents = (json.loads(self.docs_path.read_text(encoding="utf-8")).get("documents", [])
                              if self.docs_path.is_file() else [])
        self.active_mission_id = str(self.package.get("mission_id", "LUNA-01"))
        self.evidence_index = MissionEvidenceIndex(self.documents, self.package)

        saved_tasks: dict[str, dict[str, Any]] = {}
        if self.state_path.is_file():
            try:
                saved = json.loads(self.state_path.read_text(encoding="utf-8"))
                if saved.get("mission_id") == self.active_mission_id:
                    saved_tasks = dict(saved.get("tasks", {}))
            except (OSError, ValueError):
                saved_tasks = {}

        self.task_records = {}
        for t in self.package.get("tasks", []):
            tid = str(t["task_id"])
            prev = saved_tasks.get(tid, {})
            self.task_records[tid] = {
                "state": str(prev.get("state", "LOCKED")),
                "selected_outcome": prev.get("selected_outcome"),
                "updated_at": prev.get("updated_at"),
            }
        self._recompute_guard()

    def save(self) -> None:
        payload = {
            "mission_id": self.active_mission_id,
            "version": self.package.get("version", "2.0.0"),
            "revision": self.package.get("revision", 1),
            "updated_at": time.time(),
            "tasks": self.task_records,
        }
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.state_path.parent, prefix=".mission_state_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.state_path)
        except Exception:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _recompute_guard(self) -> dict[str, TaskEvaluation]:
        tasks = self.package.get("tasks", [])
        outcomes = {
            tid: rec["selected_outcome"]
            for tid, rec in self.task_records.items()
            if rec.get("selected_outcome")
        }

        forced_na: set[str] = set()
        forced_locked: set[str] = set()
        contingency_for_task: dict[str, str] = {}

        for t in tasks:
            chosen = outcomes.get(t["task_id"])
            if not chosen:
                continue
            for rule in t.get("conditional_rules", []):
                if rule.get("when_outcome") == chosen:
                    forced_na.update(rule.get("mark_not_applicable_tasks", []))
                    forced_locked.update(rule.get("keep_locked_tasks", []))
                    if rule.get("activate_contingency_id"):
                        contingency_for_task[t["task_id"]] = rule["activate_contingency_id"]

        applicable: dict[str, bool] = {}
        reasons: dict[str, str] = {}
        for t in tasks:
            tid = t["task_id"]
            if tid in forced_na:
                applicable[tid] = False
                reasons[tid] = "Excluded by active conditional branch outcome"
                continue
            cond = t.get("activation_condition")
            if cond:
                src = cond.get("task_id")
                req_out = cond.get("outcome")
                actual_out = outcomes.get(src)
                if actual_out is not None and actual_out != req_out:
                    applicable[tid] = False
                    reasons[tid] = f"Branch inactive: {src} recorded {actual_out} (requires {req_out})"
                    continue
            applicable[tid] = True

        changed = True
        while changed:
            changed = False
            for t in tasks:
                tid = t["task_id"]
                if not applicable[tid]:
                    continue
                for pre in t.get("prerequisites", []):
                    if not applicable.get(pre, True):
                        applicable[tid] = False
                        reasons[tid] = f"Prerequisite {pre} is NOT_APPLICABLE"
                        changed = True
                        break

        evals: dict[str, TaskEvaluation] = {}
        for t in tasks:
            tid = t["task_id"]
            rec = self.task_records[tid]
            cur = rec["state"]
            if not applicable[tid]:
                rec["state"] = "NOT_APPLICABLE"
                evals[tid] = TaskEvaluation(tid, False, "NOT_APPLICABLE", [], reasons.get(tid, ""), t.get("contingency_id"))
                continue

            if cur in ("COMPLETED", "FAILED", "IN_PROGRESS"):
                evals[tid] = TaskEvaluation(
                    tid, True, cur, [], "", contingency_for_task.get(tid) or t.get("contingency_id")
                )
                continue

            if tid in forced_locked:
                rec["state"] = "LOCKED"
                evals[tid] = TaskEvaluation(tid, True, "LOCKED", [], "Locked by conditional branch rule", t.get("contingency_id"))
                continue

            unmet = [
                pre for pre in t.get("prerequisites", [])
                if self.task_records.get(pre, {}).get("state") != "COMPLETED"
            ]
            any_list = t.get("any_prerequisite_of", [])
            if any_list and not any(self.task_records.get(p, {}).get("state") == "COMPLETED" for p in any_list):
                unmet.extend([p for p in any_list if p not in unmet])

            cond = t.get("activation_condition")
            cond_unmet = False
            if cond:
                if outcomes.get(cond.get("task_id")) != cond.get("outcome"):
                    cond_unmet = True

            if unmet or cond_unmet:
                rec["state"] = "LOCKED"
                why = f"Requires: {', '.join(unmet)}" if unmet else f"Requires {cond['task_id']} == {cond['outcome']}"
                evals[tid] = TaskEvaluation(tid, True, "LOCKED", unmet, why, t.get("contingency_id"))
            else:
                rec["state"] = "AVAILABLE"
                evals[tid] = TaskEvaluation(tid, True, "AVAILABLE", [], "", t.get("contingency_id"))

        return evals

    def snapshot(self) -> dict[str, Any]:
        evals = self._recompute_guard()
        tasks_out: list[dict[str, Any]] = []
        current_task = None
        for t in self.package.get("tasks", []):
            tid = t["task_id"]
            ev = evals[tid]
            rec = self.task_records[tid]
            merged = dict(t)
            merged["state"] = ev.state
            merged["selected_outcome"] = rec.get("selected_outcome")
            merged["locked_reason"] = ev.locked_reason
            merged["active_contingency_id"] = ev.active_contingency_id
            tasks_out.append(merged)
            if current_task is None and ev.state in ("IN_PROGRESS", "AVAILABLE"):
                current_task = merged

        applicable = [t for t in tasks_out if t["state"] != "NOT_APPLICABLE"]
        completed = [t for t in applicable if t["state"] == "COMPLETED"]
        pct = round((len(completed) / len(applicable)) * 100) if applicable else 0
        return {
            "mission_id": self.active_mission_id,
            "title": self.package.get("title", self.active_mission_id),
            "version": self.package.get("version", "2.0.0"),
            "revision": self.package.get("revision", 1),
            "safety_notice": self.package.get("safety_notice", ""),
            "required_equipment": list(self.package.get("required_equipment", [])),
            "waypoints": list(self.package.get("waypoints", [])),
            "contingency_procedures": list(self.package.get("contingency_procedures", [])),
            "phases": list(self.package.get("phases", [])),
            "tasks": tasks_out,
            "current_task": current_task,
            "progress": {
                "completed_tasks": len(completed),
                "applicable_tasks": len(applicable),
                "percent": pct,
            },
        }

    def complete_task(self, task_id: str, outcome: str | None = None) -> tuple[bool, str]:
        snap = self.snapshot()
        task = next((t for t in snap["tasks"] if t["task_id"] == task_id), None)
        if not task:
            return False, f"Unknown task {task_id}"
        if task["state"] in ("LOCKED", "NOT_APPLICABLE"):
            return False, task["locked_reason"] or f"Task {task_id} is {task['state']}"
        expected = task.get("expected_outcomes") or ["COMPLETED"]
        chosen = outcome or expected[0]
        if expected and chosen not in expected:
            return False, f"Outcome must be one of: {', '.join(expected)}"
        if task["state"] == "COMPLETED":
            if task["selected_outcome"] == chosen:
                return True, f"{task_id} already completed ({chosen})"
            return False, "The task outcome is already recorded."
        self.task_records[task_id]["state"] = "COMPLETED"
        self.task_records[task_id]["selected_outcome"] = chosen
        self.task_records[task_id]["updated_at"] = time.time()
        self._recompute_guard()
        self.save()
        return True, f"{task_id} completed ({chosen})"

    def reset_progress(self) -> None:
        for tid in self.task_records:
            self.task_records[tid] = {"state": "LOCKED", "selected_outcome": None, "updated_at": None}
        self._recompute_guard()
        self.save()

    def emergency_procedures(self) -> list[dict[str, Any]]:
        refs = {doc["doc_id"] for doc in self.documents if doc.get("trust")=="reference"}
        return [proc for proc in self.package.get("contingency_procedures", [])
                if not refs.intersection(proc.get("doc_refs", []))]

    def match_procedures(
        self,
        question: str,
        *,
        anomalies: list[str] | None = None,
    ) -> dict[str, Any]:
        """Deterministic procedure ranking and ambiguity detection (no LLM)."""
        t0 = time.perf_counter()
        state = self.snapshot()
        contingencies = state["contingency_procedures"]
        q = (question or "").casefold()
        tokens = set(re.findall(r"[a-z0-9-]+", q))
        anomaly_tokens = {a.casefold() for a in (anomalies or [])}
        all_text = q + " " + " ".join(anomaly_tokens)

        alias_groups: dict[str, tuple[tuple[str, float], ...]] = {
            "CONT-COMM-BLACKOUT": (
                ("blackout", 4.0),
                ("comm_blackout", 4.0),
                ("communication outage", 4.0),
                ("communications outage", 4.0),
                ("comm loss", 3.5),
                ("lost contact", 3.5),
                ("earth link", 3.0),
                ("downlink", 3.0),
                ("no signal", 2.5),
                ("offline logging", 2.5),
                ("black box", 2.0),
                ("comms", 1.5),
                ("outage", 2.0),
                ("disconnected", 1.5),
            ),
            "CONT-SXP01-FAULT": (
                ("sxp-01", 3.5),
                ("sxp01", 3.5),
                ("sensor fault", 3.5),
                ("fault_detected", 4.0),
                ("equipment fault", 3.0),
                ("equipment anomaly", 3.0),
                ("bus connector", 3.0),
                ("thermal shield", 3.0),
                ("isolation", 2.5),
                ("diagnostic", 1.5),
            ),
            "CONT-SXP01-STOW": (
                ("stow", 4.0),
                ("stowage", 4.0),
                ("unrecoverable", 4.0),
                ("diagnostic_failed", 4.5),
                ("abort instrument", 3.5),
                ("protective return case", 3.5),
            ),
        }

        doc_ids = {d.get("doc_id") for d in getattr(self, "documents", ()) if isinstance(d, dict) and d.get("doc_id") and d.get("trust") != "reference"}
        ranked: list[dict[str, Any]] = []
        for proc in contingencies:
            pid = proc["contingency_id"]
            title_low = proc["title"].casefold()
            trig_low = proc.get("trigger_condition", "").casefold()
            score = 0.0
            matched_terms: list[str] = []

            if pid.casefold() in q:
                score += 10.0
                matched_terms.append(pid)
            if title_low in q:
                score += 8.0
                matched_terms.append(proc["title"])

            for phrase, weight in alias_groups.get(pid, ()):
                if phrase in all_text:
                    score += weight
                    matched_terms.append(phrase)

            for w in tokens:
                if len(w) >= 4 and (w in title_low or w in trig_low):
                    score += 0.6
                    matched_terms.append(w)

            if score > 0:
                refs = list(proc.get("doc_refs", []))
                is_approved = bool(refs and all(r in doc_ids for r in refs))
                source_kind = "APPROVED_MISSION_PACKAGE" if is_approved else "BUNDLED_DEMONSTRATION"
                if any(doc.get("trust")=="reference" and doc.get("doc_id") in refs for doc in self.documents):
                    source_kind = "UNVERIFIED REFERENCE"
                if self.bundle and self.bundle.get("training_signature"):
                    source_kind = "TRAINING ONLY"
                    is_approved = False
                ranked.append({
                    "contingency_id": pid,
                    "title": proc["title"],
                    "trigger_condition": proc.get("trigger_condition", ""),
                    "steps": list(proc.get("steps", [])),
                    "doc_refs": refs,
                    "citations": [f"MISSION:{state['mission_id']}:{pid}"] + refs,
                    "source": source_kind,
                    "approved": is_approved,
                    "score": round(score, 2),
                    "matched_terms": sorted(set(matched_terms)),
                })

        ranked.sort(key=lambda item: (-item["score"], item["contingency_id"]))
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        if not ranked:
            return {
                "matches": [],
                "top": None,
                "ambiguous": False,
                "match_ms": elapsed_ms,
                "missing_info": ["No loaded procedure keywords or anomaly triggers matched."],
            }

        top = ranked[0]
        ambiguous = len(ranked) > 1 and (top["score"] - ranked[1]["score"]) < 1.5 and top["score"] < 8.0
        missing_info = []
        if top["trigger_condition"]:
            missing_info.append(f"Verify trigger: {top['trigger_condition']}")
        if ambiguous:
            missing_info.append("Multiple procedures scored closely; operator confirmation required.")

        return {
            "matches": ranked,
            "top": top,
            "ambiguous": ambiguous,
            "match_ms": elapsed_ms,
            "missing_info": missing_info,
        }

    def deterministic_answer(self, question: str) -> dict[str, Any] | None:
        """Exact deterministic lookup for critical procedures, tasks, progress, and scope checks."""
        t0 = time.perf_counter()
        state = self.snapshot()
        q = (question or "").casefold()

        # Mission scope restriction
        ids = re.findall(r"\bLUNA-\d+(?:-[A-Z0-9]+)*\b", question or "", re.I)
        revs = re.findall(r"\brev(?:ision)?\s*(\d+)\b", question or "", re.I)
        if (
            any(i.upper() != state["mission_id"].upper() for i in ids)
            or any(int(r) != int(state["revision"]) for r in revs)
            or re.search(r"\b(superseded|obsolete|previous revision)\b", q)
        ):
            return {
                "deterministic": True,
                "category": "MISSION_SCOPE_RESTRICTED",
                "answer": f"Only active mission {state['mission_id']} rev {state['revision']} is loaded.",
                "citations": [],
                "abstained": True,
                "lookup_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }
        imported = any(d.get("trust")=="reference" for d in self.documents)
        if self.bundle and (self.bundle.get("training_signature") or
                            (imported and not re.search(r"\b(task|tasks|progress|objective|objectives|procedure|procedures)\b",q)) or
                            (self.documents and not self.package.get("tasks") and not self.package.get("contingency_procedures"))):
            from exo_reference import reference
            answer = reference(question, self.package, self.documents)
            if self.bundle.get("training_signature"):
                answer["answer"] = "Training / " + answer["answer"]
            else:
                answer["answer"] = "Unverified reference / " + answer["answer"]
            answer["lookup_ms"] = round((time.perf_counter()-t0)*1000,3)
            return answer


        tasks = state["tasks"]
        contingencies = state["contingency_procedures"]

        # Exact contingency lookup
        named_cont = [c for c in contingencies if c["contingency_id"].casefold() in q or c["title"].casefold() in q]
        if len(named_cont) == 1:
            c = named_cont[0]
            if c not in self.emergency_procedures():
                return dict(deterministic=True,category="REFERENCE",source="UNVERIFIED REFERENCE",
                            answer="Unverified reference only / "+c["title"]+"\n"+"\n".join(c["steps"]),
                            citations=c.get("doc_refs",[]),abstained=False,lookup_ms=round((time.perf_counter()-t0)*1000,3))
            ref = f"MISSION:{state['mission_id']}:{c['contingency_id']}"
            return {
                "deterministic": True,
                "category": "EMERGENCY_PROCEDURE",
                "procedure_id": c["contingency_id"],
                "source": "APPROVED_MISSION_PACKAGE",
                "answer": f"{c['title']}\nTrigger: {c['trigger_condition']}\n" + "\n".join(c["steps"]),
                "citations": [ref] + list(c.get("doc_refs", [])),
                "abstained": False,
                "lookup_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }

        # Natural-language contingency/blackout/fault ranking
        is_proc_intent = bool(re.search(
            r"\b(?:emergency|contingenc(?:y|ies)|procedure|blackout|outage|comm(?:s)?\s+(?:lost|down)|lost\s+contact|sensor\s+fault|sxp-?01|stow(?:age)?)\b",
            q,
        ))
        if is_proc_intent:
            ranked = self.match_procedures(question or "")
            top = ranked["top"]
            if top and not ranked["ambiguous"] and top["score"] >= 2.0:
                return {
                    "deterministic": True,
                    "category": "EMERGENCY_PROCEDURE",
                    "procedure_id": top["contingency_id"],
                    "source": top["source"],
                    "answer": (
                        f"{top['title']} ({top['contingency_id']} · {top['source']})\n"
                        f"Trigger: {top['trigger_condition']}\n" + "\n".join(top["steps"])
                    ),
                    "citations": top["citations"],
                    "abstained": False,
                    "match_ms": ranked["match_ms"],
                    "alternatives": ranked["matches"][1:],
                }
            if ranked["matches"]:
                opts = ", ".join(f"{m['contingency_id']} ({m['title']})" for m in ranked["matches"])
                return {
                    "deterministic": True,
                    "category": "PROCEDURE_AMBIGUOUS",
                    "answer": f"Ambiguous procedure match. Operator selection required: {opts}",
                    "citations": [],
                    "abstained": True,
                    "match_ms": ranked["match_ms"],
                    "alternatives": ranked["matches"],
                }
            if contingencies or not self.documents:
                return {"deterministic": True, "category": "PROCEDURE_LOOKUP",
                        "answer": "Select an approved procedure by exact title or ID. "
                                  + (", ".join(c["contingency_id"] for c in contingencies)
                                     if contingencies else "No approved procedure is available."),
                        "citations": [], "abstained": True,
                        "match_ms": ranked["match_ms"]}

        # Exact task lookup
        refs = [t for t in tasks if re.search(r"(?<![\w-])" + re.escape(t["task_id"]) + r"(?![\w-])", question or "", re.I)]
        if not refs:
            refs = [t for t in tasks if t["title"].casefold() in q]
        unknown_task_ids = [
            i for i in re.findall(r"\bL\d+-P\d+-\w+\b", question or "", re.I)
            if i.upper() not in {t["task_id"].upper() for t in tasks}
        ]
        if unknown_task_ids:
            return {
                "deterministic": True,
                "category": "UNSUPPORTED",
                "answer": f"Task {', '.join(unknown_task_ids)} does not exist in {state['mission_id']}.",
                "citations": [],
                "abstained": True,
            }

        cur = state.get("current_task")
        task = refs[0] if len(refs) == 1 else None
        if not task and re.search(r"\b(current|next(?: eligible)?)\s+(?:mission\s+)?(?:task|step)\b|\bwhat should i do next\b", q):
            task = cur

        if task:
            tid = task["task_id"]
            ref = f"MISSION:{state['mission_id']}:{tid}"
            if re.search(r"prerequisit|predecessor|depend|must finish|before", q):
                pres = ", ".join(task.get("prerequisites", [])) or "None"
                body = f"{tid} ({task['title']}) prerequisites: {pres}"
                if task.get("any_prerequisite_of"):
                    body += f"\nAt least one of: {', '.join(task['any_prerequisite_of'])}"
            elif "lock" in q:
                body = f"{tid} state: {task['state']}. {task.get('locked_reason') or 'Task is unlocked.'}"
            elif "equipment" in q:
                body = f"{tid} equipment: {', '.join(task.get('required_equipment', [])) or 'None specified'}"
            elif "outcome" in q:
                body = f"{tid} outcomes: {', '.join(task.get('expected_outcomes', []))}. Recorded: {task.get('selected_outcome') or 'None'}"
            else:
                body = f"{tid} — {task['title']} [{task['state']}]\n{task['instructions']}"
            return {
                "deterministic": True,
                "category": "MISSION_TASK",
                "answer": body,
                "citations": [ref],
                "abstained": False,
            }

        if "progress" in q:
            p = state["progress"]
            return {
                "deterministic": True,
                "category": "MISSION_PROGRESS",
                "answer": f"{state['mission_id']}: {p['completed_tasks']}/{p['applicable_tasks']} applicable tasks complete ({p['percent']}%).",
                "citations": [f"MISSION:{state['mission_id']}:PROGRESS"],
                "abstained": False,
            }
        if "waypoint" in q and not re.search(r"task|step", q):
            lines = [f"{w['waypoint_id']} {w['name']} ({w['lunar_lat']:.4f}, {w['lunar_lon']:.4f})" for w in state["waypoints"]]
            return {
                "deterministic": True,
                "category": "MISSION_WAYPOINTS",
                "answer": "\n".join(lines),
                "citations": [f"MISSION:{state['mission_id']}:WAYPOINTS"],
                "abstained": False,
            }
        if "equipment" in q and ("mission" in q or "luna-01" in q or "required" in q):
            return {
                "deterministic": True,
                "category": "MISSION_EQUIPMENT",
                "answer": f"{state['mission_id']} required equipment:\n- " + "\n- ".join(state["required_equipment"]),
                "citations": [f"MISSION:{state['mission_id']}:EQUIPMENT"],
                "abstained": False,
            }
        return None

    def retrieve_mission_evidence(self, question: str, retriever: ScopedRetrievalEngine, *, limit: int = 4) -> RetrievalResult:
        return retriever.search_mission_documents(question, self.documents, self.package, limit=limit,
                                                  evidence_index=self.evidence_index)
