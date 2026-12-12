"""Stage Phase 1.6 separately. Never update the 1.5 archives or flash a board."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT/"build/phase16"
OLD = ROOT/"build/phase15"
IMAGE = "unoq_sketch.ino.elf-zsk.bin"
FLAGS = {
    "default": "",
    "compat": "-DEXO_SPI3=1",
    "sync": "-DEXO_SPI3=1 -DEXO_SPI_BLOCK=960 -DEXO_SPI_DEFER=0",
    "headless": "-DEXO_SPI3=1 -DEXO_SPI_BLOCK=960",
    "graphics": "-DEXO_SPI3=2 -DEXO_SPI_BLOCK=960",
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def archive(folder, name):
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    manifest = folder/"SHA256SUMS"
    manifest.write_text("".join(f"{digest(p)}  {p.relative_to(folder)}\n" for p in files))
    path = BUILD/f"spi16-{name}.tar.gz"
    with tarfile.open(path,"w:gz") as tar:
        for item in files+[manifest]:
            tar.add(item,str(item.relative_to(folder)),recursive=False)
    with tarfile.open(path) as tar:
        for item in files+[manifest]:
            if sha256(tar.extractfile(str(item.relative_to(folder))).read()).hexdigest()!=digest(item):
                raise ValueError(item)
    return path


def main():
    for line in (OLD/"SHA256SUMS").read_text().splitlines():
        expected,rel = line.split("  ",1)
        if digest(OLD/rel)!=expected:
            raise ValueError(f"Modified Phase 1.5 archive: {rel}")
    if digest(BUILD/"default"/IMAGE)!=digest(OLD/"default"/IMAGE):
        raise ValueError("Disabled firmware changed")
    with TemporaryDirectory() as tmp:
        host,mcu = Path(tmp)/"host",Path(tmp)/"mcu"
        for rel in ("unoq_bridge.py","wokwi/display_adapter.py","tests/test_spi3.py",
                    "tests/test_spi16.py","tests/spi3_sim.cpp","unoq_sketch/exo_spi_frame.h"):
            (host/rel).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/rel,host/rel)
        (host/"exo_render").mkdir()
        for src in (ROOT/"exo_render").iterdir():
            if src.suffix in (".cpp",".py",".h") or src.name=="Makefile":
                shutil.copy2(src,host/"exo_render"/src.name)
        shutil.copytree(ROOT/"unoq_sketch",mcu/"unoq_sketch")
        shutil.copy2(ROOT/"deploy/unoq/spi16_app_only.cfg",mcu)
        for name,opts in FLAGS.items():
            dest = mcu/name
            dest.mkdir()
            cache = BUILD/("cache-"+name)
            metadata = json.loads((cache/"build.options.json").read_text())
            if (metadata["fqbn"]!="arduino:zephyr:unoq" or
                    metadata["customBuildProperties"]!="compiler.cpp.extra_flags="+opts):
                raise ValueError(f"Unexpected build configuration for {name}")
            for src in (cache/"build.options.json",cache/"compile_commands.json",
                        BUILD/(name+".log"),BUILD/name/IMAGE,BUILD/name/"unoq_sketch.ino.elf",
                        BUILD/name/"unoq_sketch.ino.map"):
                shutil.copy2(src,dest)
        shutil.copy2(OLD/"SHA256SUMS",mcu/"PHASE15-SHA256SUMS")
        bundles = [archive(host,"host"),archive(mcu,"mcu")]
        (BUILD/"SHA256SUMS").write_text("".join(f"{digest(p)}  {p.name}\n" for p in bundles))


if __name__=="__main__":
    main()
