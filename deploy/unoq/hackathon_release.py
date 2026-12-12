"""Checksummed host-only EXO overlay with an exact per-file rollback."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

RUNTIME = (
    "app.py", "handheld.py", "exo_atlas.py", "exo_planets.py", "exo_odyssey.py",
    "exo_pair_cli.py", "unoq_bridge.py", "wokwi/display_adapter.py",
    "exo_render/atlas_stream.py", "exo_render/__init__.py", "exo_render/exo_gl.cpp",
    "exo_render/libexo_gl.so", "exo_render/Makefile", "exo_render/exo_gl.h",
    "exo_render/odyssey_scene.h", "exo_render/lunar_terrain.py", "exo_render/odyssey_bench.py", "mission_control/planet.frag", "data/planets/SOURCES.txt",
    *(f"data/planets/{name}.rgb" for name in
      ("mercury","venus","earth","mars","jupiter","saturn","uranus","neptune")),
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def path(root, name):
    for part in Path(name).parts:
        root = root/part
        if root.is_symlink():
            raise ValueError(f"Symlink in runtime path: {root}")
    return root


def verify(stage):
    sums = {}
    for manifest in ("SHA256SUMS", "NATIVE-SHA256SUMS"):
        for line in (stage/manifest).read_text().splitlines():
            value, name = line.split("  ",1)
            if name in RUNTIME:
                sums[name] = value
    for name in RUNTIME:
        if digest(path(stage,name))!=sums[name]:
            raise ValueError(f"Release checksum mismatch: {name}")


def replace(src, dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as next_file:
        pending = Path(next_file.name)
    try:
        shutil.copy2(src,pending)
        pending.replace(dest)
    finally:
        pending.unlink(missing_ok=True)


def rollback(target, backup):
    manifest = json.loads((backup/"original.json").read_text())
    if set(manifest)!=set(RUNTIME):
        raise ValueError("Rollback manifest does not match release")
    for name, expected in manifest.items():
        if expected is not None and digest(path(backup,name))!=expected:
            raise ValueError(f"Rollback checksum mismatch: {name}")
    for name, expected in manifest.items():
        dest = path(target,name)
        if expected is None:
            dest.unlink(missing_ok=True)
        else:
            replace(path(backup,name),dest)
    for name, expected in manifest.items():
        dest = path(target,name)
        assert (digest(dest) if dest.exists() else None)==expected


def install(stage, target, backup):
    verify(stage)
    if not (target/"unoq_app.py").is_file():
        raise ValueError("Missing installed EXO application")
    backup.mkdir(parents=True,exist_ok=False)
    original = {}
    for name in RUNTIME:
        live = path(target,name)
        if live.exists():
            saved = path(backup,name)
            saved.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(live,saved)
            original[name] = digest(saved)
        else:
            original[name] = None
    (backup/"original.json").write_text(json.dumps(original,indent=2))
    try:
        for name in RUNTIME:
            replace(path(stage,name),path(target,name))
        verify_overlay(stage,target)
    except BaseException:
        rollback(target,backup)
        raise


def verify_overlay(stage,target):
    for name in RUNTIME:
        if digest(path(stage,name))!=digest(path(target,name)):
            raise ValueError(f"Installed checksum mismatch: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("install","rollback"))
    parser.add_argument("stage",type=Path)
    parser.add_argument("target",type=Path)
    parser.add_argument("backup",type=Path)
    args = parser.parse_args()
    if args.action=="install":
        install(args.stage,args.target,args.backup)
    else:
        rollback(args.target,args.backup)


if __name__=="__main__":
    main()
