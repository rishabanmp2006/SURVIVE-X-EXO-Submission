"""Scoped offline FTS5 & mission-document retrieval for SURVIVE-X: EXO V2.

Enforces strict corpus isolation:
- SPACE_KNOWLEDGE retrieves ONLY from migrated NASA/space SQLite corpora (?mode=ro).
- MISSION_SCOPED retrieves ONLY from active mission documents & mission package data.
Works completely without any loaded LLM.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_SPACE_DB = ROOT_DIR / "data" / "knowledge" / "space_corpus" / "space_knowledge.sqlite"
DEFAULT_NASA_DB = ROOT_DIR / "data" / "knowledge" / "nasa" / "passages.sqlite"

STOPWORDS = {
    "a", "about", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "explain", "for", "from", "how", "i", "in", "is", "it", "me", "my", "of", "on",
    "or", "please", "should", "tell", "that", "the", "their", "this", "to", "what",
    "when", "where", "which", "who", "why", "will", "with", "would", "you", "your",
}


@dataclass(frozen=True)
class RetrievedPassage:
    evidence_id: str
    corpus_scope: str  # "SPACE_KNOWLEDGE" | "MISSION_SCOPED"
    doc_id: str
    title: str
    page_num: int | None
    section_heading: str
    issuing_organization: str
    passage_id: str
    text: str
    score: float

    def citation_label(self) -> str:
        loc = f" p.{self.page_num}" if self.page_num else ""
        sec = f" ({self.section_heading})" if self.section_heading else ""
        return f"[{self.doc_id}{loc}]{sec}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RetrievalResult:
    corpus_scope: str
    query: str
    normalized_terms: list[str]
    passages: list[RetrievedPassage] = field(default_factory=list)
    latency_ms: float = 0.0
    total_candidates: int = 0
    evidence_available: bool = False
    corpus_available: bool = True
    notice: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "corpus_scope": self.corpus_scope,
            "query": self.query,
            "normalized_terms": self.normalized_terms,
            "passages": [p.to_dict() for p in self.passages],
            "latency_ms": self.latency_ms,
            "total_candidates": self.total_candidates,
            "evidence_available": self.evidence_available,
            "corpus_available": self.corpus_available,
            "notice": self.notice,
        }


def normalize_query(query: str) -> tuple[list[str], list[str]]:
    """Return (all_tokens, content_tokens) safely stripped of FTS5 syntax chars."""
    clean = unicodedata.normalize("NFKC", query or "").strip()
    tokens = re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", clean)
    norm_tokens: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        for part in [tok, *tok.split("-")]:
            p = part.casefold()
            if len(p) >= 2 and p not in seen:
                seen.add(p)
                norm_tokens.append(p)
    content_tokens = [t for t in norm_tokens if t not in STOPWORDS]
    if not content_tokens:
        content_tokens = norm_tokens
    return norm_tokens, content_tokens


def _build_fts_queries(content_tokens: list[str]) -> list[str]:
    if not content_tokens:
        return []
    safe = [f'"{t}"' for t in content_tokens[:10]]
    queries: list[str] = []
    if len(safe) >= 2:
        queries.append(" ".join(safe[:4]))
        queries.append(" AND ".join(safe[:6]))
    queries.append(" OR ".join(safe[:10]))
    return queries


def _near_duplicate(a: str, b: str) -> bool:
    wa = set(re.findall(r"[a-z0-9]{3,}", a.casefold()))
    wb = set(re.findall(r"[a-z0-9]{3,}", b.casefold()))
    if not wa or not wb:
        return a.strip() == b.strip()
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.85


def _token_overlap_ratio(query_tokens: list[str], title: str, section: str, text: str) -> float:
    if not query_tokens:
        return 0.0
    hay = f"{title} {section} {text}".casefold()
    hits = sum(1 for tok in query_tokens if re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", hay))
    if hits == 0:
        hits = sum(1 for tok in query_tokens if tok in hay)
    return hits / len(query_tokens)


class MissionEvidenceIndex:
    """Index one approved version in memory with its original passages."""
    def __init__(self, documents, package):
        self.entries = self._passages(documents, package)
        self.terms: dict[str, set[int]] = {}
        for i, (_, title, heading, body) in enumerate(self.entries):
            _, tokens = normalize_query(f"{title} {heading} {body}")
            for token in tokens:
                self.terms.setdefault(token, set()).add(i)

    @staticmethod
    def _passages(mission_docs, mission_pkg):
        entries: list[tuple[str, str, str, str]] = []
        for doc in mission_docs or []:
            doc_id = str(doc.get("doc_id", "MISSION-DOC"))
            title = str(doc.get("title", doc_id))
            for sec in doc.get("sections", []):
                heading = str(sec.get("heading", ""))
                body = str(sec.get("body", "")).strip()
                if body:
                    entries.append((doc_id, title, heading, body))

        if mission_pkg:
            mid = str(mission_pkg.get("mission_id", "MISSION"))
            if mission_pkg.get("description"):
                entries.append((f"{mid}:BRIEF", str(mission_pkg.get("title", mid)), "Mission Brief", str(mission_pkg["description"])))
            if mission_pkg.get("objectives"):
                entries.append((f"{mid}:OBJ", str(mission_pkg.get("title", mid)), "Objectives", " ".join(mission_pkg["objectives"])))
            if mission_pkg.get("required_equipment"):
                entries.append((f"{mid}:EQUIP", str(mission_pkg.get("title", mid)), "Required Equipment", ", ".join(mission_pkg["required_equipment"])))
            for t in mission_pkg.get("tasks", []):
                tid = str(t.get("task_id", ""))
                entries.append((tid, str(t.get("title", tid)), str(t.get("phase_id", "")), str(t.get("instructions", ""))))
            for c in mission_pkg.get("contingency_procedures", []):
                cid = str(c.get("contingency_id", ""))
                entries.append((cid, str(c.get("title", cid)), str(c.get("trigger_condition", "")), "\n".join(c.get("steps", []))))

        return entries

    def candidates(self, terms):
        matches = set()
        for term in terms:
            matches.update(self.terms.get(term, ()))
        # Preserve scoped matching for inflected terms and terms absent from the index.
        if not matches:
            return enumerate(self.entries)
        return ((index, self.entries[index]) for index in sorted(matches))


class ScopedRetrievalEngine:
    """Disk-backed read-only FTS5 retrieval for Space Knowledge + scoped Mission Docs."""

    def __init__(
        self,
        *,
        space_db_path: Path | str = DEFAULT_SPACE_DB,
        nasa_db_path: Path | str = DEFAULT_NASA_DB,
    ):
        self.space_db_path = Path(space_db_path)
        self.nasa_db_path = Path(nasa_db_path)
        self._summary_revision = self._summary = None

    def _open_ro(self, path: Path) -> sqlite3.Connection | None:
        if not path.is_file():
            return None
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def get_space_corpus_summary(self) -> dict[str, Any]:
        try:
            st = self.space_db_path.stat()
            revision = (st.st_ino, st.st_mtime_ns, st.st_size)
        except OSError:
            revision = None
        if revision is not None and revision == self._summary_revision:
            return self._summary
        conn = self._open_ro(self.space_db_path)
        if conn is None:
            return {"available": False, "document_count": 0, "passage_count": 0, "documents": []}
        try:
            with contextlib.closing(conn):
                docs = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT doc_id, title, issuing_organization, publication_date,
                               source_url, doc_version, topic, page_count
                        FROM documents
                        ORDER BY doc_id ASC
                        """
                    ).fetchall()
                ]
                passage_count = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
                self._summary = {
                    "available": True,
                    "document_count": len(docs),
                    "passage_count": int(passage_count),
                    "documents": docs,
                }
                self._summary_revision = revision
                return self._summary
        except sqlite3.Error:
            return {"available": False, "document_count": 0, "passage_count": 0, "documents": []}

    def search_space(self, query: str, *, limit: int = 4, max_chars: int = 1600) -> RetrievalResult:
        t0 = time.monotonic()
        _, content_tokens = normalize_query(query)
        if not content_tokens:
            return RetrievalResult(
                corpus_scope="SPACE_KNOWLEDGE",
                query=query,
                normalized_terms=[],
                latency_ms=(time.monotonic() - t0) * 1000.0,
                evidence_available=False,
                corpus_available=self.space_db_path.is_file(),
                notice="Enter a space operations or science question.",
            )

        conn = self._open_ro(self.space_db_path)
        if conn is None:
            return RetrievalResult(
                corpus_scope="SPACE_KNOWLEDGE",
                query=query,
                normalized_terms=content_tokens,
                latency_ms=(time.monotonic() - t0) * 1000.0,
                evidence_available=False,
                corpus_available=False,
                notice="Offline space knowledge database is unavailable.",
            )

        candidates: list[RetrievedPassage] = []
        seen_ids: set[str] = set()
        try:
            with contextlib.closing(conn):
                for fts_q in _build_fts_queries(content_tokens):
                    sql = """
                        SELECT p.passage_id, p.doc_id, d.title, p.page_num, p.section_heading,
                               d.issuing_organization, p.text,
                               bm25(passages_fts, 1.0, 2.5, 1.5, 1.0) AS rank_score
                        FROM passages_fts
                        JOIN passages p ON p.passage_id = passages_fts.passage_id
                        JOIN documents d ON d.doc_id = p.doc_id
                        WHERE passages_fts MATCH ?
                        ORDER BY rank_score ASC
                        LIMIT 24
                    """
                    try:
                        rows = conn.execute(sql, (fts_q,)).fetchall()
                    except sqlite3.OperationalError:
                        continue
                    for r in rows:
                        pid = str(r["passage_id"])
                        if pid in seen_ids:
                            continue
                        seen_ids.add(pid)
                        overlap = _token_overlap_ratio(
                            content_tokens, str(r["title"]), str(r["section_heading"]), str(r["text"])
                        )
                        if overlap <= 0.0:
                            continue
                        bm25_val = abs(float(r["rank_score"] or 0.0))
                        score = round(overlap * 10.0 + min(bm25_val, 20.0) * 0.15, 4)
                        candidates.append(
                            RetrievedPassage(
                                evidence_id=f"SPACE:{pid}",
                                corpus_scope="SPACE_KNOWLEDGE",
                                doc_id=str(r["doc_id"]),
                                title=str(r["title"]),
                                page_num=int(r["page_num"]) if r["page_num"] is not None else None,
                                section_heading=str(r["section_heading"] or ""),
                                issuing_organization=str(r["issuing_organization"] or "NASA"),
                                passage_id=pid,
                                text=str(r["text"]).strip(),
                                score=score,
                            )
                        )
                    if len(candidates) >= limit * 3:
                        break
        except sqlite3.Error as exc:
            return RetrievalResult(
                corpus_scope="SPACE_KNOWLEDGE",
                query=query,
                normalized_terms=content_tokens,
                latency_ms=(time.monotonic() - t0) * 1000.0,
                evidence_available=False,
                corpus_available=False,
                notice=f"Space knowledge lookup failed: {exc}",
            )

        # Require meaningful term grounding to avoid false-positive OR matches on unrelated topics
        min_ratio = 0.34 if len(content_tokens) >= 2 else 1.0
        grounded = [
            c for c in candidates
            if _token_overlap_ratio(content_tokens, c.title, c.section_heading, c.text) >= min_ratio
        ]
        grounded.sort(key=lambda c: (-c.score, c.doc_id, c.passage_id))

        selected: list[RetrievedPassage] = []
        used_chars = 0
        for cand in grounded:
            if any(_near_duplicate(cand.text, prev.text) for prev in selected):
                continue
            clipped = cand.text[: max(120, max_chars - used_chars)]
            if not clipped:
                break
            selected.append(
                RetrievedPassage(
                    evidence_id=cand.evidence_id,
                    corpus_scope=cand.corpus_scope,
                    doc_id=cand.doc_id,
                    title=cand.title,
                    page_num=cand.page_num,
                    section_heading=cand.section_heading,
                    issuing_organization=cand.issuing_organization,
                    passage_id=cand.passage_id,
                    text=clipped,
                    score=cand.score,
                )
            )
            used_chars += len(clipped)
            if len(selected) >= max(1, limit) or used_chars >= max_chars:
                break

        latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return RetrievalResult(
            corpus_scope="SPACE_KNOWLEDGE",
            query=query,
            normalized_terms=content_tokens,
            passages=selected,
            latency_ms=latency_ms,
            total_candidates=len(candidates),
            evidence_available=bool(selected),
            corpus_available=True,
            notice="" if selected else "No supporting passage found in offline space knowledge corpus.",
        )

    def search_mission_documents(
        self,
        query: str,
        mission_docs: list[dict[str, Any]],
        mission_pkg: dict[str, Any] | None = None,
        *,
        limit: int = 4,
        evidence_index: MissionEvidenceIndex | None = None,
    ) -> RetrievalResult:
        """Search ONLY the active mission's documents and structured mission records."""
        t0 = time.monotonic()
        _, content_tokens = normalize_query(query)
        if not content_tokens:
            return RetrievalResult(
                corpus_scope="MISSION_SCOPED",
                query=query,
                normalized_terms=[],
                latency_ms=(time.monotonic() - t0) * 1000.0,
                evidence_available=False,
                notice="Enter a mission-specific question.",
            )

        corpus = evidence_index if evidence_index is not None else MissionEvidenceIndex(mission_docs, mission_pkg)
        scored: list[RetrievedPassage] = []
        min_ratio = 0.34 if len(content_tokens) >= 2 else 1.0
        for idx, (doc_id, title, heading, body) in corpus.candidates(content_tokens):
            ratio = _token_overlap_ratio(content_tokens, title, heading, body)
            if ratio < min_ratio:
                continue
            pid = f"M-{idx}-{hashlib.sha256(body.encode('utf-8')).hexdigest()[:8]}"
            scored.append(
                RetrievedPassage(
                    evidence_id=f"MISSION:{doc_id}:{pid}",
                    corpus_scope="MISSION_SCOPED",
                    doc_id=doc_id,
                    title=title,
                    page_num=int(page.group(1)) if (page := re.match(r"^Page ([0-9]+)", heading)) else None,
                    section_heading=heading,
                    issuing_organization="Active Mission Package",
                    passage_id=pid,
                    text=body,
                    score=round(ratio * 10.0, 4),
                )
            )

        scored.sort(key=lambda p: (-p.score, p.doc_id, p.passage_id))
        selected = scored[: max(1, limit)]
        return RetrievalResult(
            corpus_scope="MISSION_SCOPED",
            query=query,
            normalized_terms=content_tokens,
            passages=selected,
            latency_ms=round((time.monotonic() - t0) * 1000.0, 2),
            total_candidates=len(scored),
            evidence_available=bool(selected),
            notice="" if selected else "No supporting information found in active mission documents.",
        )
