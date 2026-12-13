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

## See it run

These come from running the CLI on the sample documents in `examples/`. The two reports are the tool's Markdown output (`--out`), rendered as a page.

![Clinic inbox report: seven documents routed, held for review or caught as duplicates](docs/images/clinic-inbox.png)

1. **Urgent result:** a pathology result with matching Medicare number, date of birth and name files itself to Dr Nguyen and is marked high priority because it says ABNORMAL.
2. **Conflict:** name and date of birth match P005, but the Medicare number on the fax is a different valid number, so it goes to the front desk.
3. **Two Sam Taylors:** the letter has only a name, which fits two patients equally, so it waits for a person.
4. **Duplicate:** a resent fax with the same sender and content is caught.
5. **Bad check digit:** a Medicare number with one wrong digit is ignored rather than trusted, and the result still files on name and date of birth.

![Order inbox report: five emailed purchase orders checked against the price list](docs/images/order-inbox.png)

1. **Price and part checks:** HX-200 quoted below the price list and an unknown part ZZ-999 send the order to the desk.
2. **Free mail sender:** the customer's name is in the text, but a gmail.com sender is not enough to file on its own.
3. **Pack size:** 120 gaskets is not a multiple of the pack size of 50.
4. **Resent PO:** the forwarded copy of PO 4500123 is caught as a duplicate by customer and PO number.
5. **Clean order:** the one order that passes every check becomes an ERP draft.

![Terminal: one fax, the patient record, its audit log entry, the ERP draft and a second run](docs/images/audit-trail.png)

1. **Input:** the OCRed fax text for fax-0415, with its Medicare number.
2. **Record:** the patient record has a different Medicare number.
3. **Audit log:** the decision and its reasons as written to `audit.jsonl`.
4. **ERP draft:** `drafts.json` holds the checked order with customer-specific pricing for BR-115.
5. **Rerun:** running the same inbox again against the same ledger files nothing twice.

To reproduce: `pip install .`, then run the commands shown at the top of each image from the repo root.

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
