"""Purchase orders from email to a checked draft order for the ERP.

Finds the customer from the sender, the PO number, the lines and the ship
date, then checks every line against the price list: unknown parts, prices
that differ from the agreed price, and quantities that break pack sizes.
A clean order becomes a draft for the ERP; anything else waits for a person.
The same PO from the same customer is never entered twice.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional, Sequence

from .core import (AUTO, DUPLICATE, REVIEW, UNMATCHED, Candidate, Decision, Doc,
                   Ledger, decide, fingerprint, norm, similarity)

PO_RE = re.compile(r"(?:p\.?o\.?|purchase order)\s*(?:no\.?|number|num|#)?\s*[:#\-]?\s*"
                   r"([A-Z0-9][A-Z0-9\-]{2,})", re.I)
DATE_RE = re.compile(r"(?:ship by|need by|needed by|required by|deliver by|due)\s*[:\-]?\s*"
                     r"(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})", re.I)
NUM_RE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?")
SKU_LIKE = re.compile(r"\b[A-Z]{2,}-?\d{2,}[A-Z0-9\-]*\b")


def parse_date(s: str) -> Optional[str]:
    if "-" in s:
        return s
    m, d, y = (int(x) for x in s.split("/"))
    try:
        return dt.date(y, m, d).isoformat()
    except ValueError:
        return None


def customer_candidates(doc: Doc, customers: Sequence[dict]) -> List[Candidate]:
    domain = doc.sender.rsplit("@", 1)[-1].lower().strip(" >") if "@" in doc.sender else ""
    out = []
    for c in customers:
        cand = Candidate(c["id"], 0.0)
        domains = [x.strip().lower() for x in c.get("email_domains", "").split(";") if x.strip()]
        if domain and domain in domains:
            cand.score += 0.6
            cand.identifiers.add("domain")
            cand.evidence.append(f"Sender domain {domain} is on file.")
        if c.get("name") and norm(c["name"]) in norm(doc.text):
            cand.score += 0.3
            cand.identifiers.add("name")
            cand.evidence.append("Customer name appears in the order.")
        elif c.get("name"):
            sim = similarity(c["name"], doc.sender.split("@")[0])
            if sim > 0.8:
                cand.score += 0.1
        if cand.score:
            out.append(cand)
    return out


def price_for(sku: str, customer_id: str, prices: Sequence[dict]) -> Optional[dict]:
    rows = [p for p in prices if p["sku"].upper() == sku.upper()]
    specific = [p for p in rows if p.get("customer_id") == customer_id]
    general = [p for p in rows if not p.get("customer_id")]
    return (specific or general or [None])[0]


def extract_lines(text: str, prices: Sequence[dict]) -> List[Dict[str, object]]:
    known = {p["sku"].upper() for p in prices}
    lines = []
    for raw in text.splitlines():
        tokens = SKU_LIKE.findall(raw.upper())
        if not tokens:
            continue
        sku = next((t for t in tokens if t in known), tokens[0])
        rest = raw.upper().split(sku, 1)[1] if sku in raw.upper() else raw
        nums = [n for n in NUM_RE.findall(rest)]
        qty = price = None
        for n in nums:
            val = float(n.replace("$", "").replace(",", ""))
            if qty is None and "$" not in n and "." not in n:
                qty = val
            elif price is None and ("$" in n or "." in n):
                price = val
        if qty is None:
            continue
        lines.append({"sku": sku, "qty": qty, "unit_price": price, "known": sku in known})
    return lines


def route(docs: Sequence[Doc], customers: Sequence[dict], prices: Sequence[dict],
          ledger: Optional[Ledger] = None, price_tolerance: float = 0.01,
          auto_score: float = 0.6, margin: float = 0.2) -> List[Decision]:
    ledger = ledger or Ledger()
    out: List[Decision] = []
    for doc in docs:
        fp = fingerprint(doc)
        m = PO_RE.search(doc.text)
        po = m.group(1).upper() if m else ""
        cands = customer_candidates(doc, customers)
        d = decide(doc.id, cands, auto_score=auto_score, margin=margin,
                   required=[{"domain"}, {"name"}])
        key = f"{d.entity_id}|{po}" if d.entity_id and po else ""
        prior = ledger.seen(fp, key)
        if prior:
            d = Decision(doc.id, DUPLICATE, d.entity_id,
                         reasons=[f"Same order as {prior} (PO {po or 'none'})."],
                         fingerprint=fp)
            out.append(d)
            ledger.record(d)
            continue
        lines = extract_lines(doc.text, prices) if d.entity_id else []
        problems: List[str] = []
        total = 0.0
        for ln in lines:
            ref = price_for(str(ln["sku"]), d.entity_id, prices)
            if ref is None:
                problems.append(f"{ln['sku']} is not on the price list.")
                continue
            listed = float(ref["price"])
            ln["list_price"] = listed
            unit = ln["unit_price"] if ln["unit_price"] is not None else listed
            if ln["unit_price"] is not None and abs(unit - listed) > listed * price_tolerance:
                problems.append(f"{ln['sku']} at ${unit:,.2f}, price list says ${listed:,.2f}.")
            pack = int(float(ref.get("pack_size") or 1))
            if pack > 1 and ln["qty"] % pack:
                problems.append(f"{ln['sku']} qty {ln['qty']:g} is not a multiple of {pack}.")
            total += unit * float(ln["qty"])
        if d.entity_id and not po:
            problems.append("No PO number found.")
        if d.entity_id and not lines:
            problems.append("No order lines found.")
        dm = DATE_RE.search(doc.text)
        ship_by = parse_date(dm.group(1)) if dm else None
        if d.status == AUTO and problems:
            d.status = REVIEW
        d.reasons += problems
        d.fields = {"po": po, "lines": lines, "ship_by": ship_by, "total": round(total, 2),
                    "dedupe_key": key, "source": doc.id}
        d.fingerprint = fp
        d.destination = {AUTO: "ERP draft order", REVIEW: "order desk to check",
                         UNMATCHED: "order desk to identify customer"}[d.status]
        if ship_by and d.status != AUTO:
            try:
                days = (dt.date.fromisoformat(ship_by) - dt.date.today()).days
                if days <= 2:
                    d.priority = "high"
                    d.reasons.append(f"Ships by {ship_by}.")
            except ValueError:
                pass
        out.append(d)
        ledger.record(d)
    return out


def erp_drafts(decisions: Sequence[Decision]) -> List[dict]:
    """Draft orders ready for ERP import, only for orders that passed every check."""
    return [{"customer_id": d.entity_id, "po": d.fields["po"], "ship_by": d.fields["ship_by"],
             "lines": [{"sku": l["sku"], "qty": l["qty"],
                        "unit_price": l["unit_price"] if l["unit_price"] is not None
                        else l["list_price"]} for l in d.fields["lines"]],
             "total": d.fields["total"], "source_doc": d.doc_id}
            for d in decisions if d.status == AUTO]
