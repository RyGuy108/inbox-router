# inbox-router

Documents arrive by fax, email and scan, and someone has to decide which
record each one belongs to. Filed against the wrong record, a document looks
fine until someone acts on it. This tool files a document on its own only
when one record clearly wins on enough independent evidence and nothing
contradicts it. Everything else goes to a person, with the reasons.

One engine, two uses:

- **Clinic inbox:** pathology results, imaging reports, discharge summaries,
  referrals and specialist letters to the right patient and doctor.
  Critical or abnormal results jump the queue.
- **Order inbox:** emailed purchase orders to checked draft orders for the
  ERP, with every line checked against the price list.

Standard library only. Python 3.9+. Input is text that has already been
OCRed; the routing is the part that needs care.

## Why

**General practice.** Australian clinics still receive much of their
correspondence by fax, email and scan, and someone files each one into the
patient record by hand. The RACGP and the Australian Digital Health Agency
both point to fax and manual handling as a source of errors and missed
results. A misfiled result is a safety problem, not just lost time.

**Small manufacturers.** Many still retype purchase orders from email and
PDF into their order system. Published benchmarks put manual order entry
error rates at a few percent, and each error costs far more to fix after it
ships than before.

## How a document is decided

1. **Fingerprint.** Same sender and same content is the same document, even
   when the subject line changes. Orders also dedupe on customer and PO
   number, so a resent PO is never entered twice.
2. **Extract.** Clinic: name, date of birth (day first), Medicare number,
   the doctor it's addressed to, document type and urgency words. Orders:
   PO number, lines (part, quantity, price) and ship date.
3. **Score every candidate record.** Each matching identifier adds to the
   score. A Medicare number only counts if its check digit is valid, so one
   bad OCR digit can't file a result to the wrong person. An identifier that
   is present on both sides and **differs** is a conflict.
4. **Decide.** Auto only when the top record clears the score, beats the
   runner-up by a margin, carries a required set of identifiers (name and
   date of birth, or name and Medicare; for orders, a known sender domain or
   the customer name) and has no conflict.
5. **Log.** Every decision goes to a JSONL audit log with its evidence. The
   same log stops repeats across runs.

Order lines are then checked against the price list: unknown parts, prices
outside a tolerance (customer-specific prices first), and quantities that
break pack sizes. A clean order is written as an ERP draft; anything else
waits for the order desk.

## Clinic

```bash
pip install .
inbox-router clinic --docs examples/clinic_docs.json \
    --patients examples/patients.csv --staff examples/staff.csv --ledger audit.jsonl
```

```
auto: 3, review: 2, unmatched: 1, duplicate: 1
```

In the example, two patients named Sam Taylor send a letter to review, a
Medicare number that disagrees with the record blocks an otherwise perfect
match, and a resent fax is caught as a duplicate.

## Orders

```bash
inbox-router orders --docs examples/order_docs.json \
    --customers examples/customers.csv --prices examples/prices.csv --erp drafts.json
```

A sender on a free mail domain never files on its own, even when the
customer's name is in the text.

## Tests

```bash
python -m unittest discover -s tests -t . -v
```
