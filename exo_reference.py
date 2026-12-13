"""Extract short, attributable statements from offline field references."""
from functools import lru_cache
from pathlib import Path
import re

IGNORE = set("a an the who at with why what when how much many do does is are was be it so for in of on to and or my our we must have has there some about tell me please involved purpose collect checkin explain current used use using work works happen happens during".split())
ALIASES = dict(lunar="moon", spacesuits="spacesuit", communications="communication",
               comms="communication", delayed="delay", craters="crater", nights="night",
               temperatures="temperature", planets="planet", rovers="rover",
               astronauts="astronaut", storms="storm", blackouts="blackout", samples="sample",
               dangerous="hazard", hazards="hazard", risks="hazard", dusts="dust",
               check="checkin", often="interval", long="duration", duration="duration",
               designation="name", spacecrafts="spacecraft", causes="cause")

def terms(text):
    words = re.findall(r"[a-z0-9]+(?:-[0-9]+)?", text.casefold().replace("check-in","check"))
    return {ALIASES.get(w,w) for w in words if w not in IGNORE}

@lru_cache(maxsize=1)
def library():
    rows = Path(__file__).with_name("science_reference.tsv").read_text().splitlines()
    return [line.split("\t") for line in rows if line and not line.startswith("#")]

def science(question):
    query = terms(question)
    if not query:
        return None
    ranked = []
    for topic, text, source, url in library():
        tags = terms(topic)
        overlap = query & tags
        extra = (query - tags) & terms(text)
        if len(overlap) < 2 and not (query & {"microgravity","spacesuit","shackleton"} & tags):
            continue
        if len(overlap | extra) / len(query) < .8:
            continue
        ranked.append((len(overlap)*3 + len(extra), text, source, url))
    if ranked:
        _, text, source, url = max(ranked)
        return dict(answer=text, citations=[source], url=url)

def reference(question, mission, documents):
    q = terms(question)
    mid = mission["mission_id"]
    def result(text, source=mid):
        return dict(answer=text, citations=[source], deterministic=True, category="REFERENCE",
                    abstained=False, lookup_ms=0)
    if q in ({"mission"}, {"mission","name"}, {"mission","title"}):
        return result(mid+" / "+mission["title"])
    q.discard("mission")
    if "procedure" in q or "steps" in q:
        for proc in mission.get("contingency_procedures", []):
            key = q - {"procedure","steps"}
            if key and key <= terms(proc["title"]+" "+proc["contingency_id"]):
                return result(proc["title"]+"\n"+"\n".join(f"{i}. {step}" for i,step in
                    enumerate(proc["steps"],1)),proc["contingency_id"])
    ranked = []
    if q:
        for doc in documents:
            for section in doc["sections"]:
                for sentence in re.split(r"\n|(?<=[.!?])\s+",section["body"]):
                    heading = section["heading"]
                    words = terms(heading+" "+sentence)
                    hits = q & words
                    context = terms(mission["title"])
                    if hits and (q - words - context) <= {"name","member","members","size","target"}:
                        ranked.append((len(hits),-len(words),sentence,doc["doc_id"]+" / "+heading))
    if ranked:
        _,_,text,source = max(ranked)
        return result(text,source)
    return dict(result("Not specified in the active mission documents. No supporting information found."),abstained=True)
