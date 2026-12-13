from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from typing import List, Optional

from . import __version__, clinic, orders
from .core import Ledger, read_csv, read_docs, render


def _write(text: str, out: Optional[str]) -> None:
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)


def cmd_clinic(a: argparse.Namespace) -> int:
    staff = [r["name"] for r in read_csv(a.staff)]
    decisions = clinic.route(read_docs(a.docs), read_csv(a.patients), staff,
                             Ledger(a.ledger), auto_score=a.auto_score)
    text = (json.dumps([asdict(d) for d in decisions], indent=2) + "\n"
            if a.format == "json" else render(decisions, "Clinic inbox"))
    _write(text, a.out)
    return 0


def cmd_orders(a: argparse.Namespace) -> int:
    decisions = orders.route(read_docs(a.docs), read_csv(a.customers), read_csv(a.prices),
                             Ledger(a.ledger), price_tolerance=a.tolerance)
    text = (json.dumps([asdict(d) for d in decisions], indent=2) + "\n"
            if a.format == "json" else render(decisions, "Order inbox"))
    _write(text, a.out)
    if a.erp:
        with open(a.erp, "w", encoding="utf-8") as fh:
            json.dump(orders.erp_drafts(decisions), fh, indent=2)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="inbox-router")
    p.add_argument("--version", action="version", version=f"inbox-router {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("clinic", help="results, letters and referrals to patient and doctor")
    c.add_argument("--docs", required=True, help="JSON or JSONL documents (text already OCRed)")
    c.add_argument("--patients", required=True, help="CSV: id,first,last,dob,medicare,usual_doctor")
    c.add_argument("--staff", required=True, help="CSV with a name column")
    c.add_argument("--auto-score", type=float, default=0.5)
    c.set_defaults(func=cmd_clinic)

    o = sub.add_parser("orders", help="purchase orders to checked ERP drafts")
    o.add_argument("--docs", required=True)
    o.add_argument("--customers", required=True, help="CSV: id,name,email_domains")
    o.add_argument("--prices", required=True, help="CSV: sku,price,pack_size,customer_id")
    o.add_argument("--tolerance", type=float, default=0.01, help="price tolerance, 0.01 = 1%%")
    o.add_argument("--erp", help="write ERP draft orders (JSON) here")
    o.set_defaults(func=cmd_orders)

    for s in (c, o):
        s.add_argument("--ledger", help="JSONL audit log; also stops repeats across runs")
        s.add_argument("--format", choices=("md", "json"), default="md")
        s.add_argument("--out")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
