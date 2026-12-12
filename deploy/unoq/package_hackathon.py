"""Assemble the host-only USB release."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory

from hackathon_release import RUNTIME

ROOT = Path(__file__).resolve().parents[2]
SUPPORT = ("deploy/unoq/hackathon_release.py", "deploy/unoq/HACKATHON_USB.txt",
           "deploy/unoq/ODYSSEY_3D_USB.txt",
           "tests/test_hackathon.py","tests/test_odyssey_3d.py","exo_render/spi3.py",
           "mission_control/atlas.vert", "mission_control/atlas.frag",
           "data/lunar/lroc-1024.gray")

if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"build/hackathon")
    out = parser.parse_args().output
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as work:
        stage = Path(work)
        names = sorted(set(RUNTIME+SUPPORT)-{"exo_render/libexo_gl.so"})
        sums = []
        for name in names:
            dest = stage/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(ROOT/name,dest)
            sums.append(f"{sha256(dest.read_bytes()).hexdigest()}  {name}\n")
        (stage/"SHA256SUMS").write_text("".join(sums))
        output = out/"exo-hackathon-host.tar.gz"
        with tarfile.open(output,"w:gz") as archive:
            for name in names+["SHA256SUMS"]:
                archive.add(stage/name,name,recursive=False)
        (out/"SHA256SUMS").write_text(f"{sha256(output.read_bytes()).hexdigest()}  {output.name}\n")
