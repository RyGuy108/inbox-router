import os
import unittest

from inboxrouter import orders
from inboxrouter.core import AUTO, DUPLICATE, REVIEW, Doc, read_csv, read_docs

EX = os.path.join(os.path.dirname(__file__), "..", "examples")
PRICES = read_csv(f"{EX}/prices.csv")
CUSTOMERS = read_csv(f"{EX}/customers.csv")


def run():
    ds = orders.route(read_docs(f"{EX}/order_docs.json"), CUSTOMERS, PRICES)
    return {d.doc_id: d for d in ds}, ds


class OrderTests(unittest.TestCase):
    def test_clean_order_becomes_erp_draft_with_customer_price(self):
        r, ds = run()
        self.assertEqual(r["mail-901"].status, AUTO)
        drafts = orders.erp_drafts(ds)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0]["po"], "4500123")
        self.assertEqual(drafts[0]["total"], 40 * 12.5 + 20 * 2.95)
        self.assertEqual(drafts[0]["ship_by"], "2027-01-15")

    def test_resent_po_is_duplicate_even_with_new_wording(self):
        self.assertEqual(run()[0]["mail-902"].status, DUPLICATE)

    def test_price_and_unknown_sku(self):
        d = run()[0]["mail-903"]
        self.assertEqual(d.status, REVIEW)
        text = " ".join(d.reasons)
        self.assertIn("ZZ-999", text)
        self.assertIn("$12.50", text)

    def test_free_mail_sender_needs_review(self):
        d = run()[0]["mail-904"]
        self.assertEqual((d.status, d.entity_id), (REVIEW, "C300"))

    def test_pack_size(self):
        self.assertIn("multiple of 50", " ".join(run()[0]["mail-905"].reasons))

    def test_extract_lines_formats(self):
        lines = orders.extract_lines("HX-200 x 10 $12.50\nBR-115 qty 3\nnothing here", PRICES)
        self.assertEqual([(l["sku"], l["qty"], l["unit_price"]) for l in lines],
                         [("HX-200", 10.0, 12.5), ("BR-115", 3.0, None)])

    def test_customer_specific_price_wins(self):
        self.assertEqual(orders.price_for("BR-115", "C100", PRICES)["price"], "2.95")
        self.assertEqual(orders.price_for("BR-115", "C200", PRICES)["price"], "3.10")

    def test_missing_po_number(self):
        d = orders.route([Doc("m", "a@acmefab.com", "", "HX-200 10 @ 12.50")],
                         CUSTOMERS, PRICES)[0]
        self.assertEqual(d.status, REVIEW)
        self.assertIn("No PO number", " ".join(d.reasons))

    def test_us_date(self):
        self.assertEqual(orders.parse_date("1/15/2027"), "2027-01-15")


if __name__ == "__main__":
    unittest.main()
