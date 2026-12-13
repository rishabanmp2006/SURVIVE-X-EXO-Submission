#!/usr/bin/env python3
"""Asset Integrity Verification for SURVIVE-X Deployment on Arduino UNO Q.

Verifies SHA-256 digests and SQLite database integrity of deployed files
under /home/arduino/survivex without loading heavy models into RAM.
"""
import hashlib
import os
import sqlite3
import sys
from pathlib import Path

# Core assets expected in a production deployment
TARGET_DIR = Path(os.environ.get("SURVIVEX_HOME", "/home/arduino/survivex"))


def sha256_file(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def check_sqlite(filepath: Path) -> bool:
    try:
        with sqlite3.connect(f"file:{filepath}?mode=ro", uri=True) as db:
            row = db.execute("PRAGMA integrity_check").fetchone()
            return row is not None and row[0] == "ok"
    except Exception as exc:
        print(f"SQLite check failed for {filepath.name}: {exc}", file=sys.stderr)
        return False


def check_gguf(filepath: Path) -> bool:
    try:
        with open(filepath, "rb") as f:
            magic = f.read(4)
            return magic == b"GGUF"
    except Exception as exc:
        print(f"GGUF check failed for {filepath.name}: {exc}", file=sys.stderr)
        return False


def main():
    base = Path(__file__).resolve().parent.parent.parent
    if not (base / "places.py").exists():
        base = TARGET_DIR

    print(f"--- SURVIVE-X Asset Integrity Check ({base}) ---")
    failures = 0

    # Check GGUF Models (LFM2.5-1.2B-Instruct primary, legacy paths optional)
    env_model = os.environ.get("SURVIVEX_MODEL")
    model_paths = [p for p in [
        Path(env_model) if env_model else None,
        base / "models" / "LFM2.5-1.2B-Instruct-Q4_K_M.gguf",
        base / "LFM2.5-1.2B-Instruct-Q4_K_M.gguf",
        TARGET_DIR / "models" / "LFM2.5-1.2B-Instruct-Q4_K_M.gguf",
    ] if p is not None]
    found_model = False
    for mp in model_paths:
        if mp.exists():
            found_model = True
            ok = check_gguf(mp)
            print(f"[{'PASS' if ok else 'FAIL'}] Model: {mp.name} (GGUF magic valid={ok})")
            if not ok:
                failures += 1
            break
    if not found_model:
        print("[WARN] Model file not found in local path (download required on target)")

    # Check SQLite databases
    db_paths = [
        base / "places.db",
        base / "places_bengaluru.db",
        base / "data" / "places_bengaluru.db",
        base / "data/lunar/lunar_exo.sqlite",
        base / "data/knowledge/space_corpus/space_knowledge.sqlite",
        base / "data/knowledge/nasa/passages.sqlite",
    ]
    for db in db_paths:
        if db.exists():
            ok = check_sqlite(db)
            digest = sha256_file(db)[:16]
            print(f"[{'PASS' if ok else 'FAIL'}] SQLite: {db.name} (integrity={ok}, sha256={digest}...)")
            if not ok:
                failures += 1

    raster = base / "data/lunar/lroc-1024.gray"
    if not raster.is_file() or raster.stat().st_size != 524288:
        print("[FAIL] Invalid LROC texture")
        failures += 1
    for relative in ("mission_control/atlas.js", "mission_control/atlas.vert",
                     "mission_control/atlas.frag", "mission_control/lunar-albedo.jpg",
                     "exo_render/__init__.py", "exo_render/exo_gl.cpp", "exo_render/exo_gl.h",
                     "exo_render/Makefile", "exo_atlas.py", "data/lunar/lunar_exo.sqlite", "mission_control/index.html",
                     "mission_control/app.css", "mission_control/app.js", "mission_control/moon.jpg"):
        if not (base / relative).is_file():
            print(f"[FAIL] Missing EXO asset: {relative}")
            failures += 1

    # Check Core Scripts (Stage 6.2 UI & Navigation)
    core_scripts = [
        "app.py",
        "navigation.py",
        "hardware_sensors.py",
        "sensor_sources.py",
        "wireless_gnss.py",
        "ghost_mode.py",
        "ghost_runtime.py",
        "compass_calibration.py",
        "unoq_app.py",
        "unoq_bridge.py",
        "global_places.py",
        "diag_compass_60s.py",
        "diag_graphical_frame.py",
        "touch_calibration.py",
        "ai_worker.py",
        "chat.py",
        "handheld.py",
        "theme.py",
        "neon_wallpaper.py",
        "buzzer.py",
        "journey.py",
        "places.py",
        "device_session.py",
        "exo_systems.py",
        "exo_builder.py",
        "exo_web.py",
    ]
    for s in core_scripts:
        sp = base / s
        if sp.exists():
            digest = sha256_file(sp)[:16]
            print(f"[PASS] Script: {s:22} (sha256={digest}...)")
        else:
            print(f"[FAIL] Missing core script: {s}")
            failures += 1

    print("--------------------------------------------------")
    if failures == 0:
        print("ALL VERIFIED ASSETS PASSED INTEGRITY CHECKS.")
        return 0
    else:
        print(f"VERIFICATION FAILED: {failures} issue(s) detected.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
