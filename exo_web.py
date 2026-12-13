"""Local Mission Control API and offline assets served inside the handheld process."""
from __future__ import annotations

from concurrent.futures import CancelledError
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
from threading import Event, Lock, Thread
import time
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
import uvicorn

from exo_echo import EchoLink, CATEGORIES
from exo_builder import MAX_MISSION, MAX_UPLOAD, extract_document, validate
from exo_connectivity import local_hostname, wifi_status
from exo_pairing import COOKIE, ENDPOINTS, Pairing
from exo_systems import landmarks, resource_reading
from exo_web_runtime import BusyError, WebRuntime

ASSETS = Path(__file__).resolve().parent / "mission_control"
PAIR_AGE_SECONDS = 365 * 24 * 3600
PAIR_SOCKET_NAME = ".exo_pair.sock"


def default_pair_socket(base_dir):
    configured = os.environ.get("EXO_PAIR_SOCKET")
    if configured:
        return Path(configured)
    return Path(base_dir) / PAIR_SOCKET_NAME


def measured_system(directory):
    def file(path):
        try:
            return Path(path).read_text().strip()
        except OSError:
            return None

    def command(*args):
        try:
            return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=1.5).strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    available = file("/proc/meminfo")
    memory = None
    if available:
        values = {line.split(":")[0]: int(line.split()[1]) * 1024
                  for line in available.splitlines() if line.startswith(("MemTotal:", "MemAvailable:"))}
        if {"MemTotal", "MemAvailable"} <= values.keys():
            memory = dict(total=values["MemTotal"], used=values["MemTotal"] - values["MemAvailable"])
    temperature = {}
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        kind, reading = file(zone / "type"), file(zone / "temp")
        if kind and kind.startswith(("cpu", "soc")) and reading and reading.lstrip("-").isdigit():
            temperature[kind] = int(reading) / 1000
    disk = shutil.disk_usage(directory)
    return dict(cpu_temperature_c=temperature, memory=memory,
                storage=dict(total=disk.total, used=disk.used, free=disk.free),
                mdns=command("systemctl", "is-active", "avahi-daemon.service") == "active",
                **wifi_status(command))



class MissionControl:
    def __init__(self, ui, port, host="0.0.0.0", pair_socket=None):
        self.ui = ui
        self.runtime = WebRuntime(ui)
        self.pairing = Pairing(ui.systems)
        self.port = port
        self.host = host
        self.pair_socket_path = Path(pair_socket) if pair_socket else default_pair_socket(ui.systems.path.parent)
        self.local_hostname = local_hostname()
        self.measurements = {}
        self.next_measurement = 0
        self.measurement_lock = Lock()
        self.extracting = Lock()
        self.wifi_lock = Lock()
        self.wifi_busy = False
        self.wifi_result = ""
        self.wifi_password = None
        self.wifi_password_until = 0
        self.thread = None
        self.monitor = None
        self.stop_monitor = Event()
        self.server = None
        self._pair_socket = None
        self._pair_thread = None
        self._stop_pair_ipc = Event()
        self.echo_link = EchoLink(ui,self.dashboard_address)
        self.app = self._app()

    def dashboard_address(self):
        interface = self.measurements.get("wifi_interface")
        ip = next((item["address"] for item in self.measurements.get("addresses", [])
                   if item["interface"] == interface), None)
        return f"http://{ip}:{self.port}" if ip else None

    def stable_address(self):
        if self.local_hostname and self.measurements.get("mdns") and self.dashboard_address():
            return f"http://{self.local_hostname}:{self.port}"
        return None

    def set_wifi(self, action):
        if action not in ("start", "stop", "credentials"):
            return
        with self.wifi_lock:
            if self.wifi_busy:
                return
            self.wifi_busy = True
            self.wifi_password = None
            self.wifi_result = "Working…"
        Thread(target=self._wifi_command, args=(action,), name="mission-control-wifi", daemon=True).start()

    def _wifi_command(self, action):
        script = ASSETS.parent / "deploy/unoq/hotspot_v2.sh"
        try:
            output = subprocess.check_output(["bash", str(script), action], text=True,
                                             stderr=subprocess.DEVNULL, timeout=60,
                                             env=os.environ | {"EXO_WIFI_INTERFACE":
                                                 self.measurements.get("wifi_interface") or ""})
            if action == "credentials":
                password = output.split("Password: ", 1)[1].strip()
                if not password:
                    raise ValueError("Empty password")
                with self.wifi_lock:
                    self.wifi_password = password
                    self.wifi_password_until = time.monotonic() + 25
                    self.wifi_result = ""
            else:
                with self.measurement_lock:
                    self.next_measurement = 0
                self._measure()
                result = ("Hotspot enabled" if action == "start" else
                          "Existing Wi-Fi restored" if "Dashboard:" in output else "Hotspot stopped")
                self.ui.systems.event("System", result)
                with self.wifi_lock:
                    self.wifi_result = result
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            with self.wifi_lock:
                self.wifi_result = "Wi-Fi action failed. See local device status."
        finally:
            with self.wifi_lock:
                self.wifi_busy = False

    def wifi_panel(self, *, hide_password=False):
        with self.wifi_lock:
            if hide_password or time.monotonic() >= self.wifi_password_until:
                self.wifi_password = None
            profile = next((line.partition(":")[2] for line in self.measurements.get("wifi", [])
                            if line.startswith("GENERAL.CONNECTION:")), "")
            return self.wifi_password, self.wifi_result, profile

    def _measure(self):
        with self.measurement_lock:
            if time.monotonic() >= self.next_measurement:
                self.measurements = measured_system(self.ui.systems.path.parent)
                self.next_measurement = time.monotonic() + 5
            return self.measurements

    def _monitor(self):
        while not self.stop_monitor.is_set():
            try:
                self._measure()
                self.runtime.invoke(self.echo_link.monitor)
            except (OSError, ValueError, BusyError, CancelledError):
                pass
            self.stop_monitor.wait(5)

    @staticmethod
    def _peer_authorized(conn):
        allowed = {os.geteuid(), 0}
        if hasattr(socket, "SO_PEERCRED"):
            cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _, uid, _ = struct.unpack("3i", cred)
            return uid in allowed
        return True

    def _handle_pair_ipc(self, conn):
        try:
            conn.settimeout(2.0)
            if not self._peer_authorized(conn):
                conn.sendall(b'{"ok":false,"error":"Unauthorized local peer."}\n')
                return
            raw = conn.recv(256)
            if not raw:
                return
            req = json.loads(raw.decode("utf-8").strip())
            if not isinstance(req, dict) or req.get("action") != "issue":
                raise ValueError("Unsupported pairing IPC action.")
            channel = req.get("channel", "control")
            code = self.pairing.issue(channel)
            remaining = max(0, int(round(self.pairing.expires - time.monotonic())))
            payload = {
                "ok": True,
                "code": code,
                "channel": channel,
                "expires_in": remaining,
                "expires_at": time.time() + remaining,
            }
            conn.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            try:
                conn.sendall((json.dumps({"ok": False, "error": str(exc)}) + "\n").encode("utf-8"))
            except OSError:
                pass

    def _pair_ipc_loop(self):
        sock = self._pair_socket
        while not self._stop_pair_ipc.is_set() and sock is not None:
            try:
                conn, _ = sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                self._handle_pair_ipc(conn)

    def _start_pair_ipc(self):
        if not hasattr(socket, "AF_UNIX") or not self.pair_socket_path:
            return
        self.pair_socket_path.parent.mkdir(parents=True, exist_ok=True)
        self.pair_socket_path.unlink(missing_ok=True)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o177)
        try:
            sock.bind(str(self.pair_socket_path))
        finally:
            os.umask(old_umask)
        os.chmod(self.pair_socket_path, 0o600)
        sock.listen(4)
        sock.settimeout(0.5)
        self._pair_socket = sock
        self._stop_pair_ipc.clear()
        self._pair_thread = Thread(target=self._pair_ipc_loop, name="mission-control-pair-ipc", daemon=True)
        self._pair_thread.start()

    def start(self):
        config = uvicorn.Config(self.app, host=self.host, port=self.port, log_level="warning",
                                access_log=False, limit_concurrency=32,
                                timeout_keep_alive=5, timeout_graceful_shutdown=2)
        self.server = uvicorn.Server(config)
        self.thread = Thread(target=self.server.run, name="mission-control-http", daemon=True)
        self.thread.start()
        self.monitor = Thread(target=self._monitor, name="mission-control-system", daemon=True)
        self.monitor.start()
        self._start_pair_ipc()

    def close(self):
        self.runtime.close()
        self.stop_monitor.set()
        self._stop_pair_ipc.set()
        if self._pair_socket:
            try:
                self._pair_socket.close()
            except OSError:
                pass
            self._pair_socket = None
        if self._pair_thread:
            self._pair_thread.join(3)
        if self.pair_socket_path:
            try:
                self.pair_socket_path.unlink(missing_ok=True)
            except OSError:
                pass
        if self.server:
            self.server.should_exit = True
        if self.thread:
            self.thread.join(3)
        if self.monitor:
            self.monitor.join(3)

    def _app(self):
        ui, shared, runtime = self.ui, self.ui.systems, self.runtime
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.middleware("http")
        async def security(request, call_next):
            host_text = request.headers.get("host", "")
            try:
                parsed = urlsplit("//" + host_text)
                host = parsed.hostname
                if parsed.username or parsed.path or parsed.query or parsed.fragment:
                    raise ValueError("Bad host")
                if host not in ("localhost", self.local_hostname) or not host:
                    ipaddress.ip_address(host or "")
            except ValueError:
                return JSONResponse({"detail": "Use the device's local IP address."}, status_code=400)
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                origin = request.headers.get("origin")
                if request.headers.get("x-exo-request") != "1" or (
                        origin and origin != f"{request.url.scheme}://{host_text}"):
                    return JSONResponse({"detail": "Same-origin Mission Control request required."}, status_code=403)
            response = await call_next(request)
            response.headers.update({
                "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; img-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            })
            return response

        @app.exception_handler(ValueError)
        async def invalid(_, exc):
            return JSONResponse({"detail": str(exc)}, status_code=400)

        @app.exception_handler(BusyError)
        async def busy(_, exc):
            return JSONResponse({"detail": str(exc)}, status_code=409)

        async def body(request, limit=MAX_MISSION + 8192):
            result = bytearray()
            async for chunk in request.stream():
                if len(result) + len(chunk) > limit:
                    raise HTTPException(413, "Request exceeds size limit.")
                result.extend(chunk)
            return bytes(result)

        async def data(request, limit=MAX_MISSION + 8192):
            from exo_builder import record
            try:
                return record(json.loads(await body(request, limit)))
            except (UnicodeError, RecursionError) as exc:
                raise ValueError("Invalid JSON object.") from exc

        def device(request, control=False):
            identity = self.pairing.authenticate(request.cookies.get(COOKIE))
            if not identity:
                raise HTTPException(401, "Pair this browser from the handheld System screen.")
            path = request.url.path
            if identity.get("guest") and path != "/api/session" and not (path == "/api/echo" or path.startswith("/api/echo/")):
                raise HTTPException(403, "Communication-only terminal.")
            if control and not identity["can_manage"]:
                raise HTTPException(403, "This action requires a browser with management access.")
            return identity

        def mission():
            return ui.mission_mgr.package  # Active packages are replaced atomically on the application loop.

        async def run(operation):
            return await run_in_threadpool(runtime.invoke, operation)

        @app.get("/")
        def index_page():
            return FileResponse(ASSETS / "index.html")

        @app.get("/e")
        def terminal():
            return FileResponse(ASSETS / "terminal.html")

        @app.post("/api/invite")
        async def accept_invite(request: Request):
            fields = await data(request, 512)
            token, identity = self.pairing.accept(fields.get("key"))
            return paired_response(request, token, identity)

        @app.get("/assets/{name}")
        def asset(name: str):
            if name not in {"app.css", "app.js", "atlas.js", "atlas.vert", "atlas.frag", "terminal.js", "report.js", "lunar-albedo.jpg", "moon.jpg"}:
                raise HTTPException(404)
            return FileResponse(ASSETS / name)

        @app.get("/api/atlas")
        def atlas(request: Request):
            device(request)
            from exo_atlas import catalogue
            return catalogue()

        @app.get("/health")
        def health():
            return {"status": "running", "application": "SURVIVE-X: EXO"}

        def paired_response(request, token, identity):
            response = JSONResponse(identity)
            response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                                secure=request.url.scheme == "https", max_age=PAIR_AGE_SECONDS)
            return response

        @app.post("/api/pair")
        async def pair(request: Request):
            fields = await data(request, 2048)
            token, identity = await run_in_threadpool(self.pairing.pair, fields.get("code"),
                                                      fields.get("name"), fields.get("endpoint"))
            return paired_response(request, token, identity)

        @app.get("/api/session")
        def session(request: Request):
            return device(request)

        @app.post("/api/session/endpoint")
        async def select_endpoint(request: Request):
            identity = device(request)
            fields = await data(request, 2048)
            endpoint = fields.get("endpoint")
            self.pairing.select_endpoint(identity["id"], endpoint)
            return dict(identity, channel=endpoint)

        @app.post("/api/session/handoff")
        def issue_handoff(request: Request):
            identity = device(request)
            address = self.stable_address()
            if not address:
                raise ValueError("Stable local address unavailable.")
            return {"address": address, "key": self.pairing.issue_handoff(identity["id"])}

        @app.post("/api/session/redeem")
        async def redeem_handoff(request: Request):
            if request.url.hostname != self.local_hostname:
                raise HTTPException(403, "Use the stable local address to continue.")
            fields = await data(request, 2048)
            token, identity = await run_in_threadpool(self.pairing.redeem_handoff, fields.get("key"))
            return paired_response(request, token, identity)

        @app.get("/api/system")
        def system(request: Request):
            device(request)
            worker = ui.ai
            sensors = ui.live_sensors
            compass = sensors.compass() if sensors else None
            gps = sensors.gps() if sensors else None
            return dict(self._measure(), application="Running", dashboard=self.dashboard_address(), stable_dashboard=self.stable_address(),
                        devices=self.pairing.devices(),
                        compass=dict(available=bool(compass and compass.validate()[0]),
                                     calibrated=bool(compass and compass.is_calibrated)),
                        earth_gnss=bool(gps and gps.has_fix),
                        worker=dict(status=worker.status, model=Path(worker.model).name,
                                    config=worker._server_config(), rss_kb=worker.last_rss_kb,
                                    peak_rss_kb=worker.peak_rss_kb, metrics=worker.last_metrics,
                                    rss_watchdog_kb=worker.memory_limit_kb,
                                    service_memory_max=os.environ.get("EXO_SERVICE_MEMORY_MAX")))

        @app.delete("/api/devices/{identity}")
        def revoke(request: Request, identity: str):
            device(request, control=True)
            self.pairing.revoke(identity)
            return {"revoked": identity}

        @app.get("/api/overview")
        async def overview(request: Request):
            device(request)
            frozen = ui.simulator.mc_frozen_snapshot() if hasattr(ui, "simulator") else None
            snapshot, docs, package = await run(lambda: (ui.mission_mgr.snapshot(), ui.mission_mgr.documents, ui.mission_mgr.package))
            sim_state = await run(lambda: ui.simulator.status()) if hasattr(ui, "simulator") else None
            if frozen is not None:
                nav = frozen["navigation"]
                aegis_state = frozen["aegis"]
                aegis_tl = frozen["aegis_timeline"]
                res_data = frozen["resources"]
                ev_data = frozen["events"]
                echo_st = {"state": "Simulated blackout (last received telemetry)", "last_contact": frozen["frozen_at"],
                           "outage": {"simulated": True, "started": frozen["frozen_at"], "restored": None}, "pending": 0}
                crew_telemetry = {
                    "telemetry_source": "simulated_frozen_snapshot",
                    "blackout_frozen": True,
                    "frozen_at": frozen["frozen_at"],
                    "sensor_mode": "SIMULATED",
                    "heading_deg": nav.get("heading"),
                    "heading_reference": nav.get("reference"),
                    "pin_enabled": bool(getattr(ui, "pin_mgr", None) and ui.pin_mgr.enabled),
                    "last_telemetry_at": frozen["frozen_at"],
                    "gps_status": (nav.get("integrity") or {}).get("state", "UNAVAILABLE"),
                }
                return dict(mission=snapshot, documents=docs, navigation=nav, resources=res_data,
                            events=ev_data, aegis=aegis_state, aegis_timeline=aegis_tl,
                            simulator=sim_state, echo=echo_st, crew_telemetry=crew_telemetry,
                            blackout_frozen=True, frozen_at=frozen["frozen_at"])
            nav = await run(lambda: ui.radar.snapshot())
            aegis_state = await run(lambda: ui.aegis.evaluate()) if hasattr(ui, "aegis") else None
            aegis_tl = await run(lambda: ui.aegis.reconstruct()) if hasattr(ui, "aegis") else None
            echo_st = await run(lambda: self.echo_link.status())
            nav_st = await run(lambda: ui.navigation_state())
            sensors_obj = getattr(ui, "live_sensors", None)
            gnss_diag = sensors_obj.diagnostics() if (sensors_obj is not None and hasattr(sensors_obj, "diagnostics")) else None
            w_recv = getattr(ui, "wireless_receiver", None)
            crew_telemetry = {
                "telemetry_source": "shared_local_state",
                "blackout_frozen": False,
                "sensor_mode": getattr(ui.sensor_mode, "name", str(ui.sensor_mode)),
                "gps_source": ui.active_gps_source_label() if hasattr(ui, "active_gps_source_label") else "Live GNSS",
                "gnss_sources": gnss_diag,
                "wireless_receiver": w_recv.get_diagnostics() if w_recv is not None else None,
                "heading_deg": nav.get("heading"),
                "heading_reference": nav.get("reference"),
                "pin_enabled": bool(getattr(ui, "pin_mgr", None) and ui.pin_mgr.enabled),
                "last_telemetry_at": (nav.get("integrity") or {}).get("timestamp") or echo_st.get("last_contact"),
                "gps_status": nav_st.integrity.state.value if getattr(nav_st, "integrity", None) else ("FIX" if nav_st.has_position else "NO_FIX"),
            }
            return dict(mission=snapshot, documents=docs, navigation=nav,
                        resources=shared.resources(snapshot["mission_id"], config=package.get("resource_config")),
                        events=shared.events(limit=12), aegis=aegis_state, aegis_timeline=aegis_tl,
                        simulator=sim_state, echo=echo_st, crew_telemetry=crew_telemetry, blackout_frozen=False)

        @app.post("/api/task")
        async def complete_task(request: Request):
            device(request, control=True)
            fields = await data(request, 2048)

            def complete():
                if fields.get("mission_id") != ui.mission_mgr.active_mission_id:
                    raise ValueError("The active mission changed. Refresh the checklist.")
                ok, message = ui.mission_mgr.complete_task(fields.get("task_id"), fields.get("outcome"))
                if not ok:
                    raise ValueError(message)
                shared.event("Mission", message)
                return {"message": message}
            return await run(complete)

        @app.get("/api/missions")
        def missions(request: Request):
            device(request)
            return ui.catalog.list()

        @app.get("/api/missions/{mid}")
        def mission_draft(request: Request, mid: str, approved: bool = False):
            device(request, control=True)
            bundle = ui.catalog.approved(mid) if approved else ui.catalog.draft(mid)
            return {"bundle": bundle, "checksum": validate(bundle)}

        @app.post("/api/missions")
        async def draft(request: Request):
            device(request, control=True)
            fields = await data(request)
            checksum = await run_in_threadpool(ui.catalog.save, fields.get("bundle"), fields.get("expected"))
            return {"checksum": checksum}

        @app.post("/api/missions/validate")
        async def preview(request: Request):
            device(request, control=True)
            fields = await data(request)
            bundle = fields.get("bundle")
            checksum = await run_in_threadpool(validate, bundle)
            return {"checksum": checksum, "mission": bundle["mission"],
                    "documents": [dict(id=d["doc_id"], title=d["title"]) for d in bundle.get("documents", [])]}

        @app.post("/api/missions/clear")
        async def clear_active_mission(request: Request):
            device(request, control=True)
            return await run(runtime.clear_mission)

        @app.post("/api/missions/{mid}/activate")
        async def activate_mission(request: Request, mid: str):
            device(request, control=True)
            fields = await data(request, 2048)
            if fields.get("reviewed") is not True:
                raise ValueError("Explicit procedure review is required.")
            return await run(lambda: runtime.activate(mid, fields.get("checksum"), fields.get("approved") is True))

        @app.post("/api/documents/extract")
        async def upload(request: Request, filename: str):
            device(request, control=True)
            raw = await body(request, MAX_UPLOAD)
            if not self.extracting.acquire(blocking=False):
                raise BusyError("Another document is being extracted.")
            try:
                return await run_in_threadpool(extract_document, filename, raw)
            finally:
                self.extracting.release()

        @app.get("/api/radar")
        async def radar(request: Request, q: str = ""):
            device(request)
            return await run(lambda: ui.radar.snapshot(q[:80]))

        @app.post("/api/radar")
        async def radar_change(request: Request):
            device(request, control=True)
            fields = await data(request, 4096)
            def update():
                ui.radar.change(fields.get("action"), fields)
                return ui.radar.snapshot()
            return await run(update)

        @app.get("/api/navigation")
        def navigation(request: Request, q: str = ""):
            device(request)
            return dict(shared.nav(mission()), landmarks=landmarks(q[:80]) if q else [])

        @app.post("/api/navigation")
        async def change_navigation(request: Request):
            device(request, control=True)
            fields = await data(request, 4096)
            def update():
                package = mission()
                shared.update_nav(package["mission_id"], fields.get("action"), fields)
                return shared.nav(package)
            return await run(update)

        @app.get("/api/resources")
        def resources(request: Request):
            device(request)
            current = mission()
            return shared.resources(current["mission_id"], history=30, config=current.get("resource_config"))

        @app.post("/api/resources")
        async def reading(request: Request):
            device(request, control=True)
            fields = await data(request, 4096)
            kind = fields.get("kind")
            reading = resource_reading(kind, fields.get("quantity"), fields.get("capacity"),
                                       fields.get("rate"), fields.get("unit"), fields.get("source"),
                                       fields.get("warning", 25), fields.get("critical", 10))
            await run(lambda: shared.record(mission()["mission_id"], kind, reading))
            return {"recorded": True}

        @app.get("/api/echo")
        def echo(request: Request, offset: int = 0):
            user = device(request)
            if not 0 <= offset <= 1_000_000:
                raise ValueError("Invalid message page.")
            messages = shared.messages(user["id"], user["channel"], limit=51, offset=offset)
            return {"messages": messages[:50], "more": len(messages) > 50, "devices": [] if user.get("guest") else self.pairing.devices()}

        @app.post("/api/echo")
        async def send(request: Request):
            user = device(request)
            fields = await data(request, 8192)
            channel = fields.get("channel", user["channel"])
            if user.get("guest") and channel != user["channel"]:
                raise HTTPException(403, "Invitation endpoint is fixed.")
            if channel not in ENDPOINTS or fields.get("recipient") == channel:
                raise ValueError("Choose the other endpoint or the handheld.")
            shared.send(fields.get("id"), user["id"], channel,
                        fields.get("recipient"), fields.get("body"), fields.get("priority", "Normal"))
            return {"queued": fields["id"]}

        @app.post("/api/echo/contact")
        async def contact(request: Request):
            user = device(request)
            await run(lambda: self.echo_link.monitor(user))
            return dict(self.echo_link.status(), timeline=shared.events("Echo Link",60), categories=CATEGORIES)

        @app.post("/api/echo/preview")
        async def preview(request: Request):
            user, fields = device(request), await data(request,4096)
            kind = fields.get("type")
            if kind not in ("Emergency","Mission status"):
                raise ValueError("Choose mission status or emergency.")
            return await run(lambda: self.echo_link.preview(user["id"],kind,category=fields.get("category"),
                             notes=fields.get("notes",""),crew=fields.get("crew","")))

        @app.post("/api/echo/queue")
        async def enqueue(request: Request):
            user, fields = device(request), await data(request,1024)
            await run(lambda: self.echo_link.queue(user["id"],user["channel"],fields.get("id"),fields.get("recipient")))
            return {"queued":fields.get("id")}

        @app.post("/api/echo/received")
        async def received(request: Request):
            user, fields = device(request), await data(request,4096)
            ids = fields.get("ids")
            if not isinstance(ids,list) or len(ids)>50 or not all(isinstance(i,str) for i in ids):
                raise ValueError("Invalid receive batch.")
            shared.offered(ids,user["id"],user["channel"])
            return {"received":len(ids)}

        @app.post("/api/echo/{message_id}/ack")
        def acknowledge(request: Request, message_id: str):
            user = device(request)
            shared.acknowledge(message_id, user["id"], user["channel"])
            return {"acknowledged": message_id}

        @app.get("/api/events")
        def events(request: Request, category: str | None = None, export: bool = False):
            device(request)
            timeline = shared.events(category)
            if export:
                return JSONResponse(timeline, headers={"Content-Disposition": 'attachment; filename="exo-black-box.json"'})
            return timeline

        @app.get("/api/aegis")
        async def aegis_status(request: Request, incident_id: str | None = None):
            device(request)
            if not hasattr(ui, "aegis"):
                return {"incident_id": None, "state": "Unavailable", "timeline": {"events": []}}
            frozen = ui.simulator.mc_frozen_snapshot() if hasattr(ui, "simulator") else None
            if frozen is not None and not incident_id:
                return dict(frozen["aegis"], timeline=frozen["aegis_timeline"],
                            blackout_frozen=True, frozen_at=frozen["frozen_at"])
            st, tl = await run(lambda: (ui.aegis.evaluate(), ui.aegis.reconstruct(incident_id)))
            return dict(st, timeline=tl, blackout_frozen=False)

        @app.post("/api/aegis/action")
        async def aegis_action(request: Request):
            identity = device(request, control=True)
            fields = await data(request, 2048)
            act = fields.get("action")
            if not hasattr(ui, "aegis"):
                raise ValueError("AEGIS orchestrator unavailable.")
            if act in ("confirm_step", "verify"):
                raise HTTPException(403, "Crew verification and checklist confirmations must be performed on the handheld.")
            if act == "select_procedure":
                return await run(lambda: ui.aegis.select_procedure(fields.get("procedure_id", "")))
            if act == "prepare_report":
                return await run(lambda: ui.aegis.prepare_report(notes=fields.get("notes", ""), crew=fields.get("crew", "")))
            if act == "queue_report":
                return await run(lambda: ui.aegis.queue_report(recipient=fields.get("recipient", "control")))
            if act == "acknowledge":
                def _ack():
                    st = ui.aegis.evaluate()
                    rid = fields.get("message_id") or st.get("report_id")
                    if not rid:
                        raise ValueError("No queued incident report to acknowledge.")
                    shared.acknowledge(rid, identity["id"], "control")
                    return ui.aegis.evaluate()
                return await run(_ack)
            if act == "send_instruction":
                text = (fields.get("instruction") or "").strip()
                if not text:
                    raise ValueError("Enter a crew instruction.")
                prio = fields.get("priority", "Emergency")
                def _send_inst():
                    import uuid
                    shared.send(uuid.uuid4().hex, identity["id"], identity["channel"], "handheld", text, prio)
                    return ui.aegis.evaluate()
                return await run(_send_inst)
            if act == "resolve":
                return await run(lambda: ui.aegis.resolve_incident(fields.get("note", "")))
            if act == "flag_anomaly":
                return await run(lambda: ui.aegis.flag_anomaly(
                    fields.get("kind", "EQUIPMENT_FAULT"),
                    fields.get("detail", "Operator flagged anomaly"),
                    severity=fields.get("severity", "HIGH"),
                    is_simulated=bool(fields.get("is_simulated", True)),
                ))
            raise ValueError("Unknown AEGIS action.")

        @app.post("/api/exercise")
        async def exercise(request: Request):
            from exo_training import dispatch
            receiver = device(request, control=True)
            fields = await data(request, 2048)
            return await run(lambda: dispatch(ui, fields.get("action"), receiver["id"], fields.get("receipt")))

        @app.get("/api/simulator")
        async def simulator_status(request: Request):
            device(request)
            if not hasattr(ui, "simulator"):
                return {"active": False, "simulated_only": True, "phase": "UNAVAILABLE"}
            return await run(lambda: ui.simulator.status())

        @app.post("/api/simulator/action")
        async def simulator_action(request: Request):
            device(request, control=True)
            fields = await data(request, 2048)
            act = fields.get("action")
            sim = getattr(ui, "simulator", None)
            if sim is None:
                raise ValueError("Mission simulator unavailable.")
            actions = {
                "start_mission": sim.start_mission,
                "trigger_blackout": sim.trigger_blackout,
                "inject_gps_jump": sim.inject_gps_jump,
                "simulate_gps_loss": sim.simulate_gps_loss,
                "inject_equipment_fault": sim.inject_equipment_fault,
                "inject_low_resources": sim.inject_low_resources,
                "restore_positioning": sim.restore_positioning,
                "restore_communication": sim.restore_communication,
                "restore_conditions": sim.restore_conditions,
                "reset_demo": sim.reset_demo,
                "start_presentation": sim.start_presentation,
                "exit_presentation": sim.exit_presentation,
                "run_stage_action": sim.run_presentation_action,
            }
            if act == "set_stage":
                sim_res = await run(lambda: sim.set_presentation_stage(int(fields.get("stage_index", 0))))
            elif act == "prev_stage":
                sim_res = await run(lambda: sim.set_presentation_stage(sim.stage_idx - 1))
            elif act == "next_stage":
                sim_res = await run(lambda: sim.set_presentation_stage(sim.stage_idx + 1))
            elif act in actions:
                sim_res = await run(actions[act])
            else:
                raise ValueError("Unknown simulator action.")
            aegis_st, tl, nav = await run(lambda: (ui.aegis.evaluate(), ui.aegis.reconstruct(), ui.radar.snapshot()))
            return {"ok": True, "simulator": sim_res, "aegis": aegis_st, "timeline": tl, "navigation": nav}

        @app.get("/api/ai/{mode}/conversations")
        async def conversations(request: Request, mode: str):
            user = device(request)
            if mode not in {"mission", "knowledge"}:
                raise ValueError("Unknown AI mode.")
            return await run(lambda: ui.ai_store.list_conversations(mode, owner=user["id"], limit=40,
                                mission_id=ui.mission_mgr.active_mission_id if mode == "mission" else None))

        @app.get("/api/ai/{mode}/conversations/{cid}")
        async def messages(request: Request, mode: str, cid: int):
            user = device(request)
            return await run(lambda: (runtime.conversation(user["id"], mode, cid),
                                      ui.ai_store.get_messages(cid))[1])

        @app.delete("/api/ai/{mode}/conversations/{cid}")
        async def clear(request: Request, mode: str, cid: int):
            user = device(request)
            await run(lambda: runtime.clear(user["id"], mode, cid))
            return {"cleared": cid}

        @app.post("/api/ai/{mode}/ask")
        async def ask(request: Request, mode: str):
            user = device(request)
            fields = await data(request, 8192)
            cid = fields.get("conversation_id")
            if cid is not None and type(cid) is not int:
                raise ValueError("Invalid conversation ID.")
            return await run(lambda: runtime.ask(user["id"], mode, fields.get("prompt"),
                                                 fields.get("length", "balanced"), cid))

        @app.post("/api/generations/{gid}/stop")
        async def stop(request: Request, gid: str):
            user = device(request)
            return await run(lambda: runtime.generation(user["id"], gid, cancel=True))

        @app.get("/api/generations/{gid}")
        async def stream(request: Request, gid: str):
            import asyncio
            user = device(request)
            initial = await run(lambda: runtime.generation(user["id"], gid))

            async def updates():
                job, previous = initial, None
                while True:
                    if job != previous:
                        yield "data: " + json.dumps(job) + "\n\n"
                        previous = job
                    if job["state"] != "running":
                        return
                    await asyncio.sleep(.2)
                    if not await run_in_threadpool(self.pairing.authenticate, request.cookies.get(COOKIE)):
                        return
                    job = await run(lambda: runtime.generation(user["id"], gid))
            return StreamingResponse(updates(), media_type="text/event-stream",
                                     headers={"X-Accel-Buffering": "no"})

        return app
