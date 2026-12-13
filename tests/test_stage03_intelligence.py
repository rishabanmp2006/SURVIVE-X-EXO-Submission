"""Stage 03 Tests: Mission AI, Knowledge AI, Scoped Retrieval, Memory Limits & Persistence."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import ai_worker
import app
from exo_mission import MissionManager
from exo_retrieval import ScopedRetrievalEngine
from exo_store import AIHistoryStore
from wokwi.display_adapter import TFTDisplay

MAX_CHUNKS = 350


class Stage03IntelligenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        db = app.plc.PlacesDatabase(self.root / "db")
        db.populate_synthetic_fixtures()
        db.close()
        self.ui = app.SURVIVEXApp(
            str(self.root / "wp" / "waypoints.json"),
            str(self.root / "db"),
            async_search=False,
            handheld=True,
            boot_sequence=False,
        )
        self.addCleanup(self.ui.close)
        self.h = self.ui.handheld
        self.d = app.HeadlessDisplayAdapter()
        self.now = 100.0

    def render(self):
        self.ui.render(self.d)

    def tap(self, cmd):
        x, y, w, h, _ = next(t for t in self.h.targets if t[-1] == cmd)
        cx, cy = x + w // 2, y + h // 2
        self.now += 0.5
        self.h.contact("down", cx, cy, self.now)
        self.h.contact("up", cx, cy, self.now + 0.05)
        self.render()

    def test_01_migrated_space_corpus_retrieval_and_abstention(self):
        retriever = ScopedRetrievalEngine()
        summary = retriever.get_space_corpus_summary()
        self.assertTrue(summary["available"])
        self.assertEqual(summary["document_count"], 13)
        self.assertEqual(summary["passage_count"], 1673)

        for q in (
            "What are lunar regolith dust hazards?",
            "What are CO2 limits in a space habitat?",
            "How does EVA thermal control work?",
            "lunar solar power storage",
            "deep space laser communication",
        ):
            res = retriever.search_space(q, limit=3)
            self.assertTrue(res.evidence_available, f"Expected evidence for: {q}")
            self.assertTrue(res.passages)
            self.assertTrue(all(p.doc_id.startswith("NTRS-") for p in res.passages))

        for bad_q in ("recipe for chocolate cake", "medieval castle siege tactics", "2099 warp drive coolant"):
            res = retriever.search_space(bad_q, limit=3)
            self.assertFalse(res.evidence_available, f"Should abstain on: {bad_q}")
            self.assertEqual(res.passages, [])

    def test_02_mission_guard_conditional_branch_and_restart_persistence(self):
        state_path = self.root / "mission_state.json"
        mm = MissionManager(state_path=state_path)
        snap0 = mm.snapshot()
        self.assertEqual(snap0["mission_id"], "LUNA-01")
        self.assertEqual(len(snap0["tasks"]), 23)
        self.assertEqual(snap0["progress"]["completed_tasks"], 0)
        self.assertEqual(snap0["current_task"]["task_id"], "L01-P1-01")

        # Walk deterministic chain to L01-P3-02 and record FAULT_DETECTED
        for tid, out in (
            ("L01-P1-01", "COMPLETED"),
            ("L01-P1-02", "COMPLETED"),
            ("L01-P1-03", "COMPLETED"),
            ("L01-P1-04", "COMPLETED"),
            ("L01-P2-01", "COMPLETED"),
            ("L01-P2-02", "COMPLETED"),
            ("L01-P2-03", "COMPLETED"),
            ("L01-P3-01", "COMPLETED"),
            ("L01-P3-02", "FAULT_DETECTED"),
        ):
            ok, msg = mm.complete_task(tid, out)
            self.assertTrue(ok, f"Failed {tid}: {msg}")

        snap1 = mm.snapshot()
        by_id = {t["task_id"]: t for t in snap1["tasks"]}
        self.assertEqual(by_id["L01-P3-03A"]["state"], "NOT_APPLICABLE")
        self.assertEqual(by_id["L01-P3-03B"]["state"], "AVAILABLE")
        self.assertEqual(by_id["L01-P3-02"]["active_contingency_id"], "CONT-SXP01-FAULT")

        # Reload from disk to verify persistence across restart
        mm2 = MissionManager(state_path=state_path)
        snap2 = mm2.snapshot()
        self.assertEqual(snap2["progress"]["completed_tasks"], 9)
        by_id2 = {t["task_id"]: t for t in snap2["tasks"]}
        self.assertEqual(by_id2["L01-P3-03B"]["state"], "AVAILABLE")

    def test_03_mission_deterministic_answers_and_scope_isolation(self):
        mm = self.ui.mission_mgr
        det_proc = mm.deterministic_answer("Show CONT-SXP01-FAULT procedure")
        self.assertIsNotNone(det_proc)
        self.assertEqual(det_proc["category"], "EMERGENCY_PROCEDURE")
        self.assertIn("SXP-01", det_proc["answer"])
        self.assertIn("DOC-LUNA01-FAULT", det_proc["citations"])

        det_task = mm.deterministic_answer("What are prerequisites for L01-P2-01?")
        self.assertIsNotNone(det_task)
        self.assertIn("L01-P1-04", det_task["answer"])

        det_scope = mm.deterministic_answer("Show LUNA-02 tasks")
        self.assertTrue(det_scope["abstained"])
        self.assertEqual(det_scope["category"], "MISSION_SCOPE_RESTRICTED")

        # Missing mission info must abstain rather than leaking Space Corpus
        self.assertTrue(self.ui.ask_mission_ai("What are CO2 limits in a space habitat?"))
        self.assertIn("No supporting information found in active LUNA-01 mission documents", self.ui.mission_messages[-1][1])

    def test_04_mission_ai_ui_flows_and_tft_bounds(self):
        self.h.go(app.Screen.MISSION_AI)
        self.render()
        tft = TFTDisplay(handheld=True)
        self.ui.render(tft)
        self.assertLessEqual(len(tft.ops), MAX_CHUNKS)

        # Emergency Procedures -> step-by-step Previous / Next / Exit
        self.tap("mission_procs_page")
        self.assertEqual(self.h.page, 2)
        self.tap(("open_proc", 0))
        self.assertEqual(self.h.mission_proc_step, 0)
        self.tap("proc_next")
        self.assertEqual(self.h.mission_proc_step, 1)
        self.tap("proc_prev")
        self.assertEqual(self.h.mission_proc_step, 0)
        self.tap("back")  # exits step view back to proc list
        self.assertIsNone(self.h.mission_proc_idx)
        self.tap("back")  # exits proc list back to Mission AI menu
        self.assertEqual(self.h.page, 0)

        # Mission Tasks -> complete L01-P1-01
        self.tap("mission_tasks_page")
        self.assertEqual(self.h.page, 3)
        self.tap(("complete_task_outcome", "COMPLETED"))
        self.assertEqual(self.ui.mission_mgr.snapshot()["progress"]["completed_tasks"], 1)
        self.tap("back")

        # Mission Documents -> open & scroll
        self.tap("mission_docs_page")
        self.assertEqual(self.h.page, 4)
        self.tap(("open_doc", 0))
        self.tap("doc_down")
        self.tap("back")
        self.tap("back")

        # Mission Progress
        self.tap("mission_tasks_page")
        self.tap("mission_progress_page")
        self.assertEqual(self.h.page, 5)
        self.render()
        self.tap("back")
        self.assertEqual(self.h.page, 3)
        self.tap("back")
        self.assertEqual(self.h.page, 0)

        # Ask Mission AI -> Quick question + persisted history
        self.tap("mission_ask_page")
        self.assertEqual(self.h.page, 1)
        self.tap(("mission_quick_q", "What is my current mission task?"))
        self.assertTrue(len(self.ui.mission_messages) >= 2)
        self.tap("mission_history")
        self.assertEqual(self.h.page, 6)
        self.render()

    def test_05_knowledge_ai_length_presets_history_and_worker_release(self):
        self.h.go(app.Screen.ASSISTANT_INFO)
        self.render()
        self.assertEqual(self.ui.ai_length, "balanced")
        self.tap("ai_tools")
        self.tap("ai_len")
        self.assertEqual(self.ui.ai_length, "detailed")
        self.tap("ai_len")
        self.assertEqual(self.ui.ai_length, "quick")
        self.tap("ai_len")
        self.assertEqual(self.ui.ai_length, "balanced")

        # Abstention on unsupported query in Knowledge AI
        self.assertTrue(self.ui.ask_knowledge_ai("recipe for chocolate cake"))
        self.assertIn("No supporting passage found", self.ui.knowledge_messages[-1][1])

        # History persistence across fresh AIHistoryStore instance
        store2 = AIHistoryStore(self.ui.ai_store.db_path)
        self.addCleanup(store2.close)
        convs = store2.list_conversations("knowledge")
        self.assertEqual(len(convs), 1)

        # Leaving AI mode calls worker.release() to free inference RAM
        with patch.object(self.ui.ai, "release", wraps=self.ui.ai.release) as spy_rel:
            self.h.go(app.Screen.HOME)
            spy_rel.assert_called_once()

    def test_06_shared_exclusive_worker_and_2gib_memory_ceiling(self):
        # 2 GiB memory ceiling check
        with patch("ai_worker._read_proc_rss_kb", return_value=1_050_000):
            ok, rss = ai_worker.check_memory_ceiling(12345)
            self.assertTrue(ok)
            self.assertEqual(rss, 1_050_000)
        with patch("ai_worker._read_proc_rss_kb", return_value=2_200_000):
            ok, rss = ai_worker.check_memory_ceiling(12345)
            self.assertFalse(ok)

        # Concurrent submission rejected while active generation thread is alive
        w = ai_worker.ChatWorker(server="/usr/bin/true", model=__file__)
        self.addCleanup(w.close)
        gate = threading.Event()
        t = threading.Thread(target=gate.wait, args=(2.0,), daemon=True)
        t.start()
        w.thread = t
        self.assertFalse(w.submit_exo("Explain regolith", mode="knowledge"))
        gate.set()
        t.join(timeout=1.0)


if __name__ == "__main__":
    unittest.main()
