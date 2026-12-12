"""Temporary interactive virtual 320x240 handheld + Mission Control launcher for Mac.

Reuses SURVIVEXApp, PygameDisplayAdapter, and MissionControl on a single isolated
application instance backed by a temporary directory (never touches production data).
"""
from __future__ import annotations

import argparse
import socket
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pygame
import navigation as nav
from app import Action, PygameDisplayAdapter, SURVIVEXApp, Screen
from exo_web import MissionControl


def _free_port(preferred: int = 8766) -> int:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]


def _map_pygame_event(ev, ui: SURVIVEXApp, scale: int) -> tuple[Action, str | None]:
    if ev.type == pygame.QUIT:
        return Action.QUIT, None
    if ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
        if ev.type == pygame.MOUSEMOTION and not ev.buttons[0]:
            return Action.NONE, None
        px = max(0, min(319, int(ev.pos[0] // scale)))
        py = max(0, min(239, int(ev.pos[1] // scale)))
        phase = "down" if ev.type == pygame.MOUSEBUTTONDOWN else ("up" if ev.type == pygame.MOUSEBUTTONUP else "move")
        ui.handheld.contact(phase, px, py)
        return Action.NONE, None
    if ev.type != pygame.KEYDOWN:
        return Action.NONE, None

    # Text-entry mode forwards printable characters cleanly
    if ui.handheld.editor or ui.current_screen == getattr(Screen, "PIN_LOCK", None):
        if ev.key == pygame.K_ESCAPE:
            return Action.BACK, None
        if ev.key == pygame.K_RETURN or ev.key == pygame.K_KP_ENTER:
            return Action.SELECT, None
        if ev.key == pygame.K_BACKSPACE:
            return Action.BACKSPACE, None
        if ev.unicode and ev.unicode.isprintable():
            return Action.CHAR_INPUT, ev.unicode

    mapping = {
        pygame.K_UP: Action.UP,
        pygame.K_DOWN: Action.DOWN,
        pygame.K_LEFT: Action.LEFT,
        pygame.K_RIGHT: Action.RIGHT,
        pygame.K_RETURN: Action.SELECT,
        pygame.K_KP_ENTER: Action.SELECT,
        pygame.K_ESCAPE: Action.BACK,
        pygame.K_h: Action.HOME,
        pygame.K_q: Action.ENC_CCW,
        pygame.K_e: Action.ENC_CW,
        pygame.K_SPACE: Action.ENC_PRESS,
        pygame.K_p: Action.ENC_PRESS,
    }
    return mapping.get(ev.key, Action.NONE), None


def main() -> int:
    parser = argparse.ArgumentParser(description="Interactive Virtual EXO Handheld + Mission Control")
    parser.add_argument("--scale", type=int, default=3, choices=[2, 3, 4], help="Window scale factor (default 3 = 960x720)")
    parser.add_argument("--port", type=int, default=8766, help="Preferred localhost Mission Control port (default 8766)")
    parser.add_argument("--with-luna01", action="store_true", help="Preload baseline LUNA-01 instead of clean empty mission state")
    args = parser.parse_args()

    port = _free_port(args.port)
    with tempfile.TemporaryDirectory(prefix="exo_virtual_") as folder:
        tmp = Path(folder)
        display = PygameDisplayAdapter(scale=args.scale, title="SURVIVE-X EXO — Virtual Handheld (320x240)")
        ui = SURVIVEXApp(
            storage_path=str(tmp / "waypoints.json"),
            handheld=True,
            pin_path=str(tmp / "exo_pin.json"),
            boot_sequence=False,
            clean_mission=not args.with_luna01,
        )
        ui.sensor_mode = nav.SensorMode.SIMULATED
        ui.sim_lat, ui.sim_lon, ui.sim_accuracy_m = 12.97160, 77.59460, 3.5
        ui.sim_gps_timestamp = time.time()
        ui.sim_has_fix = True

        mc = MissionControl(ui, port, "127.0.0.1")
        ui.mission_control = mc
        ui.pairing = mc.pairing
        mc.start()
        code = mc.pairing.issue("control")

        print("\n=== SURVIVE-X EXO — TEMPORARY VIRTUAL HANDHELD + MISSION CONTROL ===")
        print(f"Isolated DB Dir     : {tmp}")
        print(f"Mission Control URL : http://127.0.0.1:{port}/")
        print(f"Pairing Code (120s) : {code}  (channel: control)")
        print("Handheld Controls   :")
        print("  Arrow Keys : Joystick Up / Down / Left / Right")
        print("  Enter      : Joystick SELECT (short press)")
        print("  H          : Joystick HOME (long press)")
        print("  Escape     : BACK")
        print("  Q / E      : Encoder CCW / CW")
        print("  Space / P  : Encoder Press")
        print("  Mouse      : Click / drag on 320x240 display")
        print("Stop                : Close window or press Ctrl+C\n", flush=True)

        clock = pygame.time.Clock()
        try:
            dirty = True
            while ui.running:
                for ev in pygame.event.get():
                    action, char = _map_pygame_event(ev, ui, args.scale)
                    if action == Action.QUIT:
                        ui.running = False
                        break
                    if action != Action.NONE:
                        ui.handle_action(action, char=char)
                    dirty = True
                dirty = ui.tick() or dirty
                if dirty:
                    ui.render(display)
                    dirty = False
                clock.tick(30)
        except KeyboardInterrupt:
            pass
        finally:
            mc.close()
            ui.close()
            display.close()
            print("\nStopped temporary virtual handheld and Mission Control.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
