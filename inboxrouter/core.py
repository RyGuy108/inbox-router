"""Shared engine: fingerprint, score candidates, decide, keep an audit trail.

A clinic filing a pathology result and a manufacturer keying a purchase
order face the same risk: a document filed against the wrong record looks
fine until someone acts on it. So the engine only files on its own when one
candidate clearly wins on enough independent evidence and nothing
contradicts it. Everything else goes to a person with the reasons attached.
"""

from __future__ import annotations

import csv
import datetime as dt
import difflib
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set

AUTO, REVIEW, UNMATCHED, DUPLICATE = "auto", "review", "unmatched", "duplicate"


@dataclass
class Doc:
    id: str
    sender: str
    subject: str
    body: str
    received: str = ""

    @property
    def text(self) -> str:
        return f"{self.subject}\n{self.body}"

    @classmethod
    def from_dict(cls, d: dict) -> "Doc":
        return cls(str(d["id"]), d.get("from", d.get("sender", "")),
                   d.get("subject", ""), d.get("body", ""), d.get("received", ""))


@dataclass
class Candidate:
    entity_id: str
    score: float
    identifiers: Set[str] = field(default_factory=set)
    evidence: List[str] = field(default_factory=list)
    conflicts: List[str] = field(default_factory=list)


@dataclass
class Decision:
    doc_id: str
    status: str
    entity_id: str = ""
    destination: str = ""
    priority: str = "normal"
    reasons: List[str] = field(default_factory=list)
    fields: Dict[str, object] = field(default_factory=dict)
    fingerprint: str = ""


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9@.\s]", " ", str(text).lower()).split())


def fingerprint(doc: Doc) -> str:
    """Same content from the same sender gives the same fingerprint."""
    payload = f"{norm(doc.sender)}\n{norm(doc.body)}"
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def similarity(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, " ".join(sorted(a.split())),
                                   " ".join(sorted(b.split()))).ratio()


def decide(doc_id: str, candidates: Sequence[Candidate], *, auto_score: float,
           margin: float, required: Iterable[Set[str]]) -> Decision:
    """Auto only when one candidate clears the score, beats the runner-up by
    the margin, carries one of the required identifier sets and has no
    conflicting identifier."""
    ranked = sorted(candidates, key=lambda c: -c.score)
    if not ranked or ranked[0].score <= 0:
        return Decision(doc_id, UNMATCHED, reasons=["No record matched."])
    top = ranked[0]
    runner = ranked[1].score if len(ranked) > 1 else 0.0
    reasons = list(top.evidence)
    ok = True
    if top.conflicts:
        ok = False
        reasons += [f"Conflict: {c}" for c in top.conflicts]
    if top.score < auto_score:
        ok = False
        reasons.append(f"Score {top.score:.2f} below {auto_score:.2f}.")
    if top.score - runner < margin:
        ok = False
        reasons.append(f"Close to another record ({ranked[1].entity_id}, "
                       f"{runner:.2f}).")
    sets = [set(s) for s in required]
    if sets and not any(s <= top.identifiers for s in sets):
        ok = False
        need = " or ".join("+".join(sorted(s)) for s in sets)
        reasons.append(f"Needs {need}; has {'+'.join(sorted(top.identifiers)) or 'none'}.")
    return Decision(doc_id, AUTO if ok else REVIEW, top.entity_id, reasons=reasons)


class Ledger:
    """Append-only JSONL audit log that also remembers what was already seen."""

    def __init__(self, path: Optional[str] = None):
        self.path = path
        self.fingerprints: Dict[str, str] = {}
        self.keys: Dict[str, str] = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        rec = json.loads(line)
                        self._remember(rec)

    def _remember(self, rec: dict) -> None:
        if rec.get("status") == DUPLICATE:
            return
        if rec.get("fingerprint"):
            self.fingerprints.setdefault(rec["fingerprint"], rec["doc_id"])
        key = rec.get("fields", {}).get("dedupe_key")
        if key:
            self.keys.setdefault(key, rec["doc_id"])

    def seen(self, fp: str, key: str = "") -> Optional[str]:
        return self.fingerprints.get(fp) or (self.keys.get(key) if key else None)

    def record(self, decision: Decision) -> None:
        rec = asdict(decision)
        rec["logged_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        self._remember(rec)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")


def read_csv(path: str) -> List[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def read_docs(path: str) -> List[Doc]:
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    if path.endswith(".jsonl"):
        items = [json.loads(l) for l in raw.splitlines() if l.strip()]
    else:
        items = json.loads(raw)
    return [Doc.from_dict(d) for d in items]


def render(decisions: Sequence[Decision], title: str) -> str:
    counts: Dict[str, int] = {}
    for d in decisions:
        counts[d.status] = counts.get(d.status, 0) + 1
    lines = [f"# {title}", "",
             ", ".join(f"{k}: {counts.get(k, 0)}" for k in (AUTO, REVIEW, UNMATCHED, DUPLICATE)),
             "", "| Doc | Status | Record | Route to | Priority | Why |",
             "|---|---|---|---|---|---|"]
    order = {REVIEW: 0, UNMATCHED: 1, DUPLICATE: 2, AUTO: 3}
    for d in sorted(decisions, key=lambda d: (d.priority != "high", order[d.status], d.doc_id)):
        why = " ".join(d.reasons).replace("|", "/")
        lines.append(f"| {d.doc_id} | {d.status} | {d.entity_id} | {d.destination} | "
                     f"{d.priority} | {why} |")
    return "\n".join(lines) + "\n"
