"""Inbound clinic documents (results, letters, referrals) to the right patient
and doctor.

Reads faxes, emails and scans that have already been turned into text, pulls
out the patient's identifiers, matches them to the practice's patient list
and picks the doctor. A document files itself only when name and date of
birth (or name and a valid Medicare number) agree and nothing disagrees.
Critical or abnormal results jump the queue either way.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional, Sequence

from .core import (AUTO, DUPLICATE, REVIEW, UNMATCHED, Candidate, Decision, Doc,
                   Ledger, decide, fingerprint, norm, similarity)

DOC_TYPES = [
    ("pathology result", r"patholog|haematolog|biochem|full blood count|\bfbc\b|hba1c|lipid"),
    ("imaging report", r"radiolog|x-?ray|ultrasound|\bct\b|\bmri\b|imaging"),
    ("discharge summary", r"discharge summary|discharged|admission"),
    ("referral", r"referral|refer(red)? to|please see"),
    ("specialist letter", r"specialist|consultant|clinic letter|thank you for referring"),
]
URGENT = re.compile(r"\bcritical\b|\burgent\b|\babnormal\b|review today|phoned to", re.I)

NAME_RE = re.compile(r"(?:patient|pt|name|re)\s*[:\-]\s*(?P<name>[A-Za-z' ,\-]{3,60})", re.I)
DOB_RE = re.compile(r"(?:d\.?o\.?b\.?|date of birth|born)\s*[:\-]?\s*"
                    r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", re.I)
MEDICARE_RE = re.compile(r"medicare(?:\s*(?:no|number|#))?\.?\s*[:\-]?\s*"
                         r"((?:\d[\s\-]?){10,11})", re.I)
DOCTOR_RE = re.compile(r"(?i:dear|attn|attention|to|for)[ \t]*:?[ \t]*(?i:dr)\.?[ \t]+"
                       r"([A-Z][a-zA-Z'\-]+(?:[ \t]+[A-Z][a-zA-Z'\-]+)?)")


def medicare_valid(number: str) -> bool:
    """Check digit on a 10 or 11 digit Medicare card number."""
    digits = re.sub(r"\D", "", number)
    if len(digits) not in (10, 11) or digits[0] not in "23456":
        return False
    weights = (1, 3, 7, 9, 1, 3, 7, 9)
    return sum(int(d) * w for d, w in zip(digits[:8], weights)) % 10 == int(digits[8])


def parse_name(raw: str) -> str:
    raw = raw.strip().split("\n")[0]
    raw = re.split(r"\s{2,}|\b(?:dob|d\.o\.b|date of birth|medicare)\b", raw,
                   flags=re.I)[0].strip(" ,-")
    if "," in raw:
        last, first = [p.strip() for p in raw.split(",", 1)]
        raw = f"{first} {last}"
    return " ".join(w.capitalize() for w in raw.split())


def parse_dob(text: str) -> Optional[str]:
    m = DOB_RE.search(text)
    if not m:
        return None
    d, mth, y = (int(g) for g in m.groups())
    if y < 100:
        y += 1900 if y > dt.date.today().year % 100 else 2000
    try:
        return dt.date(y, mth, d).isoformat()
    except ValueError:
        return None


def extract(doc: Doc) -> Dict[str, object]:
    text = doc.text
    fields: Dict[str, object] = {}
    m = NAME_RE.search(text)
    if m:
        fields["name"] = parse_name(m.group("name"))
    dob = parse_dob(text)
    if dob:
        fields["dob"] = dob
    m = MEDICARE_RE.search(text)
    if m:
        number = re.sub(r"\D", "", m.group(1))[:10]
        fields["medicare"] = number
        fields["medicare_valid"] = medicare_valid(number)
    m = DOCTOR_RE.search(text)
    if m:
        fields["addressed_to"] = m.group(1)
    low = text.lower()
    fields["type"] = next((t for t, pat in DOC_TYPES if re.search(pat, low)), "other")
    fields["urgent"] = bool(URGENT.search(text))
    return fields


def score_patient(fields: Dict[str, object], p: dict) -> Candidate:
    c = Candidate(p["id"], 0.0)
    full = f"{p.get('first', '')} {p.get('last', '')}"
    if fields.get("medicare"):
        if not fields.get("medicare_valid"):
            c.evidence.append("Medicare number fails its check digit, so it was ignored.")
        elif re.sub(r"\D", "", p.get("medicare", ""))[:10] == fields["medicare"]:
            c.score += 0.45
            c.identifiers.add("medicare")
            c.evidence.append("Medicare number matches.")
        elif p.get("medicare"):
            c.conflicts.append("Medicare number differs.")
    if fields.get("dob"):
        if p.get("dob") == fields["dob"]:
            c.score += 0.3
            c.identifiers.add("dob")
            c.evidence.append("Date of birth matches.")
        elif p.get("dob"):
            c.conflicts.append("date of birth differs.")
    if fields.get("name"):
        sim = similarity(str(fields["name"]), full)
        if sim >= 0.85:
            c.score += 0.25 * sim
            c.identifiers.add("name")
            c.evidence.append(f"Name matches ({sim:.2f}).")
        elif norm(p.get("last", "")) and norm(p["last"]) in norm(str(fields["name"])):
            c.score += 0.1
            c.evidence.append("Surname matches.")
    return c


def pick_doctor(fields: Dict[str, object], staff: Sequence[str],
                patient: Optional[dict]) -> str:
    addressed = str(fields.get("addressed_to", ""))
    if addressed:
        best = max(staff, key=lambda s: similarity(addressed, s), default="")
        surname_hit = [s for s in staff if norm(addressed).split()[-1] in norm(s).split()]
        if surname_hit and len(surname_hit) == 1:
            return surname_hit[0]
        if best and similarity(addressed, best) >= 0.8:
            return best
    if patient and patient.get("usual_doctor"):
        return patient["usual_doctor"]
    return ""


def route(docs: Sequence[Doc], patients: Sequence[dict], staff: Sequence[str],
          ledger: Optional[Ledger] = None, auto_score: float = 0.5,
          margin: float = 0.15) -> List[Decision]:
    ledger = ledger or Ledger()
    by_id = {p["id"]: p for p in patients}
    out: List[Decision] = []
    for doc in docs:
        fp = fingerprint(doc)
        fields = extract(doc)
        prior = ledger.seen(fp)
        if prior:
            d = Decision(doc.id, DUPLICATE, reasons=[f"Same document as {prior}."],
                         fields=fields, fingerprint=fp)
            out.append(d)
            ledger.record(d)
            continue
        cands = [c for c in (score_patient(fields, p) for p in patients)
                 if c.score > 0.15 or c.conflicts and c.score > 0]
        d = decide(doc.id, cands, auto_score=auto_score, margin=margin,
                   required=[{"name", "dob"}, {"name", "medicare"}])
        d.fields, d.fingerprint = fields, fp
        patient = by_id.get(d.entity_id) if d.entity_id else None
        doctor = pick_doctor(fields, staff, patient)
        kind = fields["type"]
        if d.status == AUTO:
            d.destination = f"{doctor or 'duty doctor'} inbox, {kind}"
        elif d.status == REVIEW:
            d.destination = "front desk to confirm patient"
        else:
            d.destination = "front desk to identify patient"
        if fields["urgent"]:
            d.priority = "high"
            d.reasons.append("Marked urgent, critical or abnormal: "
                             f"{doctor or 'duty doctor'} to see today.")
        out.append(d)
        ledger.record(d)
    return out
