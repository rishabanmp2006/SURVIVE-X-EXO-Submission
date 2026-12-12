"""Back up and overlay an application-only release without touching runtime data."""
import argparse
import json
from pathlib import Path
import shutil


def check_relative(relative):
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise ValueError("Invalid bundle path")
    if len(relative.parts) == 1:
        return relative.suffix in (".py", ".md", ".txt") and not relative.name.startswith(".")
    if relative.parts[0] == "exo_render":
        return relative.suffix in (".cpp", ".h", ".py") or relative.name == "Makefile"
    prefixes = ("deploy/unoq/", "mission_control/", "data/lunar/", "data/missions/",
                "data/knowledge/", "tests/", "wokwi/", "tools/")
    return relative.as_posix().startswith(prefixes)


def checked(root, relative):
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"Bundle path contains a symlink: {relative}")
    return path


def bundle_files(source):
    return sorted(p.relative_to(source) for p in source.rglob("*") if p.is_file()
                  and check_relative(p.relative_to(source))
                  and "__pycache__" not in p.parts and p.suffix != ".pyc"
                  and not p.name.startswith(".") and not p.name.endswith(("-wal", "-shm")))


def backup_code(source, target, backup):
    paths = bundle_files(source)
    if not paths or not (source / "unoq_app.py").is_file():
        raise ValueError("Application bundle is incomplete.")
    backup.mkdir(parents=True)
    manifest = {}
    for relative in paths:
        staged = checked(source, relative)
        live = checked(target, relative)
        saved = backup / "code" / relative
        manifest[str(relative)] = live.is_file()
        if live.exists():
            if not live.is_file():
                raise ValueError(f"Cannot replace non-file: {relative}")
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(live, saved)
    (backup / "bundle.json").write_text(json.dumps(manifest, indent=2))


def apply_code(source, target, backup):
    manifest = json.loads((backup / "bundle.json").read_text())
    for item in manifest:
        relative = Path(item)
        if not check_relative(relative):
            raise ValueError("Invalid bundle manifest")
        live = checked(target, relative)
        live.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(checked(source, relative), live)


def rollback_code(target, backup):
    manifest = json.loads((backup / "bundle.json").read_text())
    for item, existed in manifest.items():
        relative = Path(item)
        if not check_relative(relative):
            raise ValueError("Invalid bundle manifest")
        live = checked(target, relative)
        if existed:
            shutil.copy2(backup / "code" / relative, live)
        else:
            live.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "apply", "rollback"))
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("backup", type=Path)
    args = parser.parse_args()
    if args.action == "backup":
        backup_code(args.source, args.target, args.backup)
    elif args.action == "apply":
        apply_code(args.source, args.target, args.backup)
    else:
        rollback_code(args.target, args.backup)
