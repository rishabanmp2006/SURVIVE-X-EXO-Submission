"""Package compiled UNO Q images, original recovery tree and minimal staged overlay."""
from hashlib import sha256
from pathlib import Path
import json
import tarfile
from tempfile import TemporaryDirectory
import shutil

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build/phase15"
IMAGE = "unoq_sketch.ino.elf-zsk.bin"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_archive(folder, name):
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    manifest = folder / "SHA256SUMS"
    manifest.write_text("".join(f"{digest(p)}  {p.relative_to(folder)}\n"
                                for p in files if p != manifest))
    target = BUILD / (name + ".tar.gz")
    with tarfile.open(target, "w:gz") as archive:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                archive.add(p, str(p.relative_to(folder)), recursive=False)
    with tarfile.open(target) as archive:
        for line in manifest.read_text().splitlines():
            expected, rel = line.split("  ",1)
            if sha256(archive.extractfile(rel).read()).hexdigest()!=expected:
                raise ValueError(rel)
    print(name, target.stat().st_size, digest(target))
    return target


def main():
    for line in (BUILD/"recovery/SHA256SUMS").read_text().splitlines():
        expected, rel = line.split("  ",1)
        if digest(BUILD/"recovery"/rel)!=expected:
            raise ValueError("Changed recovery artifact: "+rel)
    if digest(BUILD/"baseline"/IMAGE)!=digest(BUILD/"default"/IMAGE):
        raise ValueError("Default image differs from pre-change rebuild")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        host = work/"host"
        for name in ("unoq_bridge.py","wokwi/display_adapter.py","tests/test_spi3.py",
                     "tests/spi3_sim.cpp","unoq_sketch/exo_spi_frame.h"):
            (host/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT/name,host/name)
        for src in (ROOT/"exo_render").iterdir():
            if src.suffix in (".cpp",".h",".py") or src.name=="Makefile":
                (host/"exo_render").mkdir(exist_ok=True)
                shutil.copy2(src,host/"exo_render"/src.name)
        archives = [write_archive(host,"spi3-host")]
        mcu = work/"mcu"
        shutil.copytree(BUILD/"recovery",mcu/"recovery")
        shutil.copytree(ROOT/"unoq_sketch",mcu/"unoq_sketch")
        for name, flag in (("baseline",0),("default",0),("headless",1),("graphics",2)):
            out = mcu/name
            out.mkdir()
            cache = BUILD/("cache-"+name)
            settings = json.loads((cache/"build.options.json").read_text())
            expected = "compiler.cpp.extra_flags=-DEXO_SPI3="+str(flag) if flag else ""
            if settings["fqbn"]!="arduino:zephyr:unoq" or settings["customBuildProperties"]!=expected:
                raise ValueError("Wrong compile flags: "+name)
            for src in [cache/"build.options.json", cache/"compile_commands.json", BUILD/(name+".log"),
                        BUILD/name/IMAGE, BUILD/name/"unoq_sketch.ino.elf", BUILD/name/"unoq_sketch.ino.map"]:
                shutil.copy2(src,out)
        archives.append(write_archive(mcu,"spi3-mcu"))
        (BUILD/"SHA256SUMS").write_text("".join(f"{digest(a)}  {a.name}\n" for a in archives))


if __name__ == "__main__":
    main()
