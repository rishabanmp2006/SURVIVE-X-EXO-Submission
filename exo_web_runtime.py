"""Serialize Mission Control commands with the handheld application loop."""
from concurrent.futures import Future, TimeoutError
from queue import Empty, Full, Queue
import uuid

from exo_store import VALID_LENGTHS


class BusyError(Exception):
    pass


class WebRuntime:
    def __init__(self, ui):
        self.ui = ui
        self.tasks = Queue(maxsize=16)
        self.active = None
        self.generations = {}
        self.closed = False

    def invoke(self, operation):
        future = Future()
        if self.closed:
            raise BusyError("Handheld runtime is stopping.")
        try:
            self.tasks.put_nowait((future, operation))
        except Full as exc:
            raise BusyError("Handheld runtime is busy.") from exc
        try:
            return future.result(timeout=5)
        except TimeoutError as exc:
            if future.cancel():
                raise BusyError("Handheld runtime did not accept the request.") from exc
            # Once started, wait for the definitive result of a state-changing operation.
            return future.result()

    def tick(self):
        self.finish_generation()
        for _ in range(2):
            try:
                future, operation = self.tasks.get_nowait()
            except Empty:
                break
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(operation())
                except Exception as exc:
                    future.set_exception(exc)

    def close(self):
        self.closed = True
        while True:
            try:
                future, _ = self.tasks.get_nowait()
            except Empty:
                return
            future.cancel()

    def activate(self, mid, checksum, existing):
        if getattr(self.ui,"exercise",None):
            raise ValueError("Reset training before switching missions.")
        ui = self.ui
        manager = ui.catalog.activate(mid, checksum, existing)
        ui.mission_mgr = manager
        ui.mission_conv_id = ui.ai_store.latest_conversation_id("mission", manager.active_mission_id)
        ui.mission_messages = [(m["role"], m["content"]) for m in ui.ai_store.get_messages(ui.mission_conv_id)]
        if ui.handheld and ui.current_screen.name == "MISSION_AI":
            ui.handheld.go(ui.current_screen)
        return manager.snapshot()

    def clear_mission(self):
        if getattr(self.ui,"exercise",None):
            raise ValueError("Reset training before switching missions.")
        ui = self.ui
        manager = ui.catalog.clear_active()
        ui.mission_mgr = manager
        ui.mission_conv_id = None
        ui.mission_messages = []
        if ui.handheld and ui.current_screen.name == "MISSION_AI":
            ui.handheld.go(ui.current_screen)
        return manager.snapshot()

    def conversation(self, device, mode, cid):
        row = self.ui.ai_store.get_conversation(cid, device)
        if not row or row["mode"] != mode:
            raise ValueError("Conversation unavailable.")
        return row

    def ask(self, device, mode, prompt, length, cid):
        ui = self.ui
        prompt = prompt.strip() if isinstance(prompt, str) else ""
        if (mode not in ("mission", "knowledge") or length not in VALID_LENGTHS
                or not prompt or len(prompt.encode()) > 2048 or any(c in prompt for c in ("<|", "|>"))
                or prompt.startswith("/")):
            raise ValueError("Enter a valid question and select an answer length.")
        mid = ui.mission_mgr.active_mission_id if mode == "mission" else None
        row = self.conversation(device, mode, cid) if cid is not None else None
        if row and self.active and self.generations[self.active]["conversation_id"] == cid:
            raise BusyError("This conversation already has an active generation.")
        if row and row["mission_id"] != mid:
            raise ValueError("Start a conversation for the active mission.")
        from exo_reference import science
        deterministic = ui.mission_mgr.deterministic_answer(prompt) if mode == "mission" else science(prompt)
        result = None
        if not deterministic:
            result = (ui.mission_mgr.retrieve_mission_evidence(prompt, ui.retriever, limit=2) if mode == "mission"
                      else ui.retriever.search_space(prompt, limit=2, max_chars=560))
        will_generate = result and result.evidence_available
        worker = ui.ai
        if will_generate and (self.active or ui._pending_ai_save or (worker.thread and worker.thread.is_alive())):
            raise BusyError("The shared AI worker is generating another answer.")
        if cid is None:
            cid = ui.ai_store.create_conversation(mode, prompt, mid, owner=device)
        gid = uuid.uuid4().hex
        job = dict(id=gid, conversation_id=cid, state="complete", text="", citations=[], owner=device)
        if will_generate:
            if not worker.submit_exo(prompt, mode=mode, length_mode=length,
                                     evidence_passages=result.passages, retrieval_ms=result.latency_ms,
                                     publish_history=False):
                raise BusyError("The shared AI worker is unavailable.")
            job["state"] = "running"
            self.active = gid
        elif deterministic:
            job.update(text=deterministic["answer"], citations=deterministic.get("citations", []))
        else:
            job.update(text=result.notice or "No supporting passage was found in the selected offline corpus.")
        ui.ai_store.add_message(cid, "You", prompt)
        if not will_generate:
            ui.ai_store.add_message(cid, "AI", job["text"], job["citations"])
        self.generations[gid] = job
        while len(self.generations) > 64:
            expired = next(key for key in self.generations if key != self.active)
            self.generations.pop(expired)
        return self.generation(device, gid)

    def finish_generation(self):
        if not self.active:
            return
        worker = self.ui.ai
        if worker.thread and worker.thread.is_alive():
            return
        job = self.generations[self.active]
        self.active = None
        if worker.status == "READY" and worker.last_generated:
            job.update(state="complete", text=worker.last_generated, citations=worker.last_citations)
            self.ui.ai_store.add_message(job["conversation_id"], "AI", job["text"], job["citations"])
        else:
            job.update(state="cancelled" if worker.status == "CANCELLED" else "error",
                       text="" if worker.status == "CANCELLED" else (worker.error or "Generation interrupted."))

    def generation(self, device, gid, cancel=False):
        job = self.generations.get(gid)
        if not job or job["owner"] != device:
            raise ValueError("Generation unavailable.")
        answer = {key: value for key, value in job.items() if key != "owner"}
        if self.active == gid:
            if cancel:
                self.ui.ai.cancel()
            answer["text"] = self.ui.ai.streaming_text
        return answer

    def clear(self, device, mode, cid):
        self.conversation(device, mode, cid)
        if self.active and self.generations[self.active]["conversation_id"] == cid:
            raise BusyError("Stop this generation before clearing its conversation.")
        self.ui.ai_store.clear_conversation(cid)
