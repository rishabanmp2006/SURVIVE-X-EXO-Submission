"""An exercise owns a separate SQLite store. No positioning feed or live ECHO contacts."""
from types import SimpleNamespace
import uuid
from exo_aegis import AegisOrchestrator
from exo_systems import MissionSystems, resource_reading

class Exercise:
    training = True

    def __init__(self, ui, path):
        self.mission_mgr = ui.mission_mgr
        self.systems = MissionSystems(path)
        self.simulator = SimpleNamespace(sim_blackout=self.systems.get("offline",False))
        self.aegis = AegisOrchestrator(self)

    def record(self, kind, remaining):
        config = self.mission_mgr.package["resource_config"][kind]
        reading = resource_reading(kind, remaining, config["capacity"], config["rate"],
                                   "L" if kind=="oxygen" else "Wh","Simulated",
                                   config["warning"],config["critical"])
        reading["unit"] = "units"
        self.systems.record(self.mission_mgr.active_mission_id,kind,reading)

    def action(self, action, device, receipt=None):
        if action == "warning":
            self.record("oxygen",39)
        elif action == "refill":
            self.record("oxygen",120)
        elif action in ("blackout","restore"):
            self.simulator.sim_blackout = action=="blackout"
            self.systems.set("offline",self.simulator.sim_blackout,"Echo Link",action)
            state = self.aegis.evaluate()
            if state.get("incident_id"):
                self.aegis._append_timeline(state["incident_id"],"LINK_LOST" if self.simulator.sim_blackout
                                            else "LINK_RESTORED",action,source="ECHO",is_simulated=True)
        elif action == "ack":
            if self.simulator.sim_blackout or not receipt or receipt != self.aegis.evaluate().get("report_id"):
                raise ValueError("Reconnect and receive the current report first.")
            if self.systems.get("offer:"+device) != receipt:
                raise ValueError("Open the receiver before acknowledging.")
            self.systems.acknowledge(receipt,device,"control")
        elif action not in ("status","start"):
            raise ValueError("Unknown training action.")
        st = self.aegis.evaluate()
        report = None
        if not self.simulator.sim_blackout and st.get("report_id"):
            for msg in self.systems.messages(device,"control"):
                if msg["id"] == st["report_id"] and not msg["acknowledged"]:
                    report = msg["packet"]
                    self.systems.offered([msg["id"]],device,"control")
                    self.systems.set("offer:"+device,msg["id"],"Echo Link","Report offered")
                    break
        return dict(active=True,offline=self.simulator.sim_blackout,report=report,
                    state=st.get("state"),delivery=st.get("echo_state"),title=st.get("title"),
                    events=self.aegis.reconstruct()["events"])

def dispatch(ui, action, device, receipt=None):
    current = getattr(ui,"exercise",None)
    if action == "reset":
        ui.exercise = None
        return dict(active=False)
    if action == "start":
        live = ui.systems.get("aegis:state") or {}
        if live.get("incident_id") and live.get("state")!="Resolved":
            raise ValueError("Review the live incident before starting training.")
        if current or ui.mission_mgr.active_mission_id!="LUNA-07":
            raise ValueError("Activate the signed LUNA-07 package and reset any previous exercise.")
        from exo_builder import validate
        validate(ui.mission_mgr.bundle)
        folder = ui.systems.path.parent / "exercises"
        folder.mkdir(exist_ok=True,mode=0o700)
        current = Exercise(ui,folder/(uuid.uuid4().hex+".sqlite"))
        current.record("oxygen",120)
        current.record("power",100)
        ui.exercise = current
    if not current:
        if action != "status":
            raise ValueError("Start an expedition first.")
        return dict(active=False)
    return current.action(action,device,receipt)
