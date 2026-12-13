"""Build the analog expedition package from its operator document."""
import base64
import json
from pathlib import Path
import subprocess
import sys

def build(path, key):
    title, *blocks = path.read_text().split("\n## ")
    sections = []
    for block in blocks:
        heading, body = block.strip().split("\n",1)
        sections.append(dict(heading=heading,body=body.strip()))
    pid, name = heading.split(" — ")
    proc = dict(contingency_id=pid,title=name,trigger_condition="Communication blackout",
                steps=[s.split(". ",1)[1] for s in sections[-1]["body"].splitlines()],
                doc_refs=["FIELD-07"])
    mission = dict(mission_id="LUNA-07", title="SHACKLETON EXPEDITION", revision=1,
                   schema_version="exo-mission-v2", safety_notice=title.strip().split("\n")[-1],
                   description="Invented analog training mission", objectives=[sections[0]["body"]],
                   tasks=[], phases=[], waypoints=[], required_equipment=[], contingency_procedures=[proc],
                   resource_config=dict(oxygen=dict(capacity=120,rate=0,warning=100*40/120,critical=100*25/120),
                                        power=dict(capacity=100,rate=0,warning=30,critical=15)))
    package = dict(mission=mission,documents=[dict(doc_id="FIELD-07",title="Expedition brief",sections=sections)])
    raw = json.dumps(package,sort_keys=True,separators=(",",":")).encode()
    sig = subprocess.check_output(["openssl","dgst","-sha256","-sign",key],input=raw)
    package["training_signature"] = base64.b64encode(sig).decode()
    path.with_suffix(".json").write_text(json.dumps(package,indent=2))

if __name__ == "__main__":
    build(Path(sys.argv[1]),sys.argv[2])
