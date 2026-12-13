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
    "a", "about", "an", "and", "another", "any", "application", "applications", "are", "as", "at",
    "be", "become", "becomes", "between", "by", "can", "could", "describe", "detail", "details",
    "difference", "different", "do", "does", "during", "each", "explain", "for", "from", "had",
    "happen", "happens", "has", "have", "here", "how", "i", "in", "into", "is", "it", "keep",
    "keeps", "list", "main", "major", "make", "makes", "many", "me", "more", "most", "much",
    "my", "need", "needs", "of", "on", "only", "operate", "operates", "or", "other", "overview",
    "part", "please", "provide", "provides", "purpose", "should", "some", "such", "tell", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this", "through", "to",
    "type", "types", "under", "use", "used", "using", "very", "was", "way", "ways", "well",
    "were", "what", "when", "where", "which", "while", "who", "why", "will", "with", "work",
    "works", "would", "you", "your",
}

_PLURAL_MAP = {
    "astronauts": "astronaut",
    "batteries": "battery",
    "blackouts": "blackout",
    "cells": "cell",
    "communications": "communication",
    "craters": "crater",
    "hazards": "hazard",
    "levels": "level",
    "methods": "method",
    "missions": "mission",
    "operations": "operation",
    "panels": "panel",
    "rovers": "rover",
    "removed": "remove",
    "removal": "remove",
    "maintains": "maintain",
    "maintaining": "maintain",
    "generates": "generate",
    "generating": "generate",
    "navigation": "navigate",
    "navigating": "navigate",
    "operating": "operate",
    "samples": "sample",
    "spacecrafts": "spacecraft",
    "spacesuits": "spacesuit",
    "storms": "storm",
    "systems": "system",
    "temperatures": "temperature",
}

_DOMAIN_EXPANSIONS = {
    "co2": ("carbon", "dioxide"),
    "carbon": ("co2",),
    "electricity": ("power", "electric", "electrical", "solar"),
    "power": ("electrical", "solar", "battery"),
    "spacesuit": ("xeva", "suit", "xemu"),
    "communication": ("communications", "telecom", "radio", "data"),
    "communicate": ("communication", "communications", "radio", "voice"),
    "blackout": ("conjunction", "attenuation", "loss", "delay"),
    "temperature": ("thermal", "heat", "cold", "temperatures"),
    "extreme": ("thermal", "temperature", "temperatures"),
    "pressure": ("pressurized", "oxygen", "atmosphere"),
    "iva": ("intravehicular",),
    "eva": ("extravehicular", "xeva"),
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
    raw_content = [t for t in norm_tokens if t not in STOPWORDS]
    content_tokens: list[str] = []
    seen_c: set[str] = set()
    for t in (raw_content or norm_tokens):
        base = _PLURAL_MAP.get(t, t)
        if base not in seen_c:
            seen_c.add(base)
            content_tokens.append(base)
    return norm_tokens, content_tokens


def _expand_terms(content_tokens: list[str]) -> list[str]:
    expanded = list(content_tokens)
    seen = set(expanded)
    for tok in content_tokens:
        for alt in _DOMAIN_EXPANSIONS.get(tok, ()):
            if alt not in seen:
                seen.add(alt)
                expanded.append(alt)
    return expanded


def _build_fts_queries(content_tokens: list[str]) -> list[str]:
    if not content_tokens:
        return []
    core = [f'"{t}"' for t in content_tokens[:8]]
    expanded = [f'"{t}"' for t in _expand_terms(content_tokens)[:12]]
    queries: list[str] = []
    if len(core) >= 2:
        queries.append(" AND ".join(core[:6]))
        queries.append(" ".join(core[:4]))
    queries.append(" OR ".join(expanded))
    return queries


def _clean_passage_header(text: str) -> str:
    clean = re.sub(r'^Title:\s*[^\n"]+\s*"This document does not contain export control information"\s*', "", text.strip(), flags=re.I)
    clean = re.sub(r'"This document does not contain export control information"', "", clean, flags=re.I)
    return re.sub(r"\s+", " ", clean).strip()


def _noise_penalty(title: str, section: str, text: str) -> float:
    cleaned = _clean_passage_header(text)
    if len(cleaned) < 75:
        return 8.0
    if text.count("..") >= 4 or re.search(r"\.{5,}\s*\d+", text):
        return 8.0
    # Downrank bibliography / author affiliation rosters, acronym glossaries, and table-of-contents dumps
    initials = len(re.findall(r"\b[A-Z]\.", cleaned))
    if initials >= 6 and cleaned.count(",") >= 6:
        return 7.0
    caps_tokens = len(re.findall(r"\b[A-Z]{2,}\b", cleaned))
    periods = cleaned.count(".")
    if caps_tokens >= 8 and periods <= 1:
        return 6.5
    low = cleaned.casefold()
    if low.startswith("upon completion of this chapter"):
        return 3.5
    if low.startswith("this chapter offers a broad view"):
        return 3.0
    if "space policy directive" in low:
        return 4.5
    return 0.0


def _best_snippet(text: str, search_tokens: list[str], budget_chars: int) -> str:
    cleaned = _clean_passage_header(text)
    if not cleaned:
        cleaned = re.sub(r"\s+", " ", text or "").strip()
    if len(cleaned) <= budget_chars:
        return cleaned
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip()) >= 20]
    if not sentences:
        return cleaned[:budget_chars]
    scored = []
    for idx, sent in enumerate(sentences):
        low = sent.casefold()
        hits = sum(1 for tok in search_tokens if re.search(rf"(?<![a-z0-9]){re.escape(tok)}", low))
        if re.search(r"\b[A-Z]\.", sent) and sent.count(",") >= 4:
            hits -= 2
        scored.append((hits, -idx, idx, sent))
    best_idx = max(scored)[2]
    chosen = [sentences[best_idx]]
    total = len(chosen[0])
    for nxt in range(best_idx + 1, len(sentences)):
        if total + 1 + len(sentences[nxt]) > budget_chars:
            break
        chosen.append(sentences[nxt])
        total += 1 + len(sentences[nxt])
    if total < budget_chars - 60 and best_idx > 0:
        prev_s = sentences[best_idx - 1]
        if total + 1 + len(prev_s) <= budget_chars:
            chosen.insert(0, prev_s)
    snippet = " ".join(chosen)
    if len(snippet) > budget_chars:
        snippet = snippet[: max(80, budget_chars - 3)].rstrip() + "..."
    return snippet


def _near_duplicate(a: str, b: str) -> bool:
    wa = set(re.findall(r"[a-z0-9]{3,}", a.casefold()))
    wb = set(re.findall(r"[a-z0-9]{3,}", b.casefold()))
    if not wa or not wb:
        return a.strip() == b.strip()
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.85


def _token_overlap_ratio(query_tokens: list[str], title: str, section: str, text: str, *, allow_expand: bool = True) -> float:
    if not query_tokens:
        return 0.0
    hay = f"{title} {section} {text}".casefold()
    hits = 0
    for tok in query_tokens:
        variants = (tok, *_DOMAIN_EXPANSIONS.get(tok, ())) if allow_expand else (tok,)
        if any(re.search(rf"(?<![a-z0-9]){re.escape(v)}s?(?![a-z0-9])", hay) for v in variants):
            hits += 1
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

        search_tokens = _expand_terms(content_tokens)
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
                        raw_text = str(r["text"]).strip()
                        title = str(r["title"])
                        sec = str(r["section_heading"] or "")
                        overlap = _token_overlap_ratio(content_tokens, title, sec, raw_text)
                        if overlap <= 0.0:
                            continue
                        penalty = _noise_penalty(title, sec, raw_text)
                        if penalty >= 7.0:
                            continue
                        bm25_val = abs(float(r["rank_score"] or 0.0))
                        # Prefer body-matched substantive passages over title-only hits
                        body_overlap = _token_overlap_ratio(content_tokens, "", "", _clean_passage_header(raw_text))
                        score = round(overlap * 9.0 + body_overlap * 4.0 + min(bm25_val, 20.0) * 0.12 - penalty, 4)
                        candidates.append(
                            RetrievedPassage(
                                evidence_id=f"SPACE:{pid}",
                                corpus_scope="SPACE_KNOWLEDGE",
                                doc_id=str(r["doc_id"]),
                                title=title,
                                page_num=int(r["page_num"]) if r["page_num"] is not None else None,
                                section_heading=sec,
                                issuing_organization=str(r["issuing_organization"] or "NASA"),
                                passage_id=pid,
                                text=raw_text,
                                score=score,
                            )
                        )
                    if len(candidates) >= limit * 4:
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

        min_ratio = 0.45 if len(content_tokens) >= 2 else 1.0
        grounded = [
            c for c in candidates
            if _token_overlap_ratio(content_tokens, c.title, c.section_heading, c.text) >= min_ratio
            and c.score >= 3.5
        ]

        # Supplement from secondary NASA technical handbook corpus (Basics of Space Flight / NASA TM)
        # whenever the primary NTRS corpus lacks strong exact-term matches.
        strong_primary = [
            c for c in grounded
            if c.score >= 8.0 and _token_overlap_ratio(content_tokens, c.title, c.section_heading, c.text, allow_expand=False) >= 0.65
        ]
        if len(strong_primary) < max(1, limit) and self.nasa_db_path.is_file():
            nasa_conn = self._open_ro(self.nasa_db_path)
            if nasa_conn is not None:
                try:
                    with contextlib.closing(nasa_conn):
                        for fts_q in _build_fts_queries(content_tokens):
                            nsql = """
                                SELECT ref, doc_id, title, page, section, body,
                                       bm25(passage, 2.0, 1.5, 1.0) AS rank_score
                                FROM passage
                                WHERE passage MATCH ?
                                ORDER BY rank_score ASC
                                LIMIT 16
                            """
                            try:
                                nrows = nasa_conn.execute(nsql, (fts_q,)).fetchall()
                            except sqlite3.OperationalError:
                                continue
                            for r in nrows:
                                pid = str(r["ref"])
                                if pid in seen_ids:
                                    continue
                                seen_ids.add(pid)
                                raw_text = str(r["body"]).strip()
                                title = str(r["title"])
                                sec = str(r["section"] or "")
                                overlap = _token_overlap_ratio(content_tokens, title, sec, raw_text)
                                if overlap < min_ratio:
                                    continue
                                penalty = _noise_penalty(title, sec, raw_text)
                                if penalty >= 7.0:
                                    continue
                                bm25_val = abs(float(r["rank_score"] or 0.0))
                                body_overlap = _token_overlap_ratio(content_tokens, "", "", raw_text)
                                score = round(overlap * 8.5 + body_overlap * 4.5 + min(bm25_val, 20.0) * 0.12 - penalty, 4)
                                if score < 4.5:
                                    continue
                                grounded.append(
                                    RetrievedPassage(
                                        evidence_id=f"NASA:{pid}",
                                        corpus_scope="SPACE_KNOWLEDGE",
                                        doc_id=str(r["doc_id"]),
                                        title=title,
                                        page_num=int(r["page"]) if r["page"] is not None else None,
                                        section_heading=sec,
                                        issuing_organization="NASA",
                                        passage_id=pid,
                                        text=raw_text,
                                        score=score,
                                    )
                                )
                            if len(grounded) >= limit * 3:
                                break
                except sqlite3.Error:
                    pass

        grounded.sort(key=lambda c: (-c.score, c.doc_id, c.passage_id))

        selected: list[RetrievedPassage] = []
        used_chars = 0
        per_passage_cap = max(160, max_chars // max(1, min(limit, 2)))
        for cand in grounded:
            snippet = _best_snippet(cand.text, search_tokens, min(per_passage_cap, max_chars - used_chars))
            if not snippet or any(_near_duplicate(snippet, prev.text) for prev in selected):
                continue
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
                    text=snippet,
                    score=cand.score,
                )
            )
            used_chars += len(snippet)
            if len(selected) >= max(1, limit) or used_chars >= max_chars:
                break

        latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        return RetrievalResult(
            corpus_scope="SPACE_KNOWLEDGE",
            query=query,
            normalized_terms=content_tokens,
            passages=selected,
            latency_ms=latency_ms,
            total_candidates=len(candidates) + len(grounded),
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
