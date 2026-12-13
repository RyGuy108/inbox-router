import os
import tempfile
import unittest

from inboxrouter.core import (AUTO, REVIEW, UNMATCHED, Candidate, Decision, Doc, Ledger,
                              decide, fingerprint, similarity)

REQ = [{"name", "dob"}]


class CoreTests(unittest.TestCase):
    def test_fingerprint_ignores_spacing_and_case(self):
        a = Doc("1", "x@y.com", "s", "Hello   World")
        b = Doc("2", "X@Y.com", "other subject", "hello world")
        self.assertEqual(fingerprint(a), fingerprint(b))
        self.assertNotEqual(fingerprint(a), fingerprint(Doc("3", "z@y.com", "", "hello world")))

    def test_similarity_order_insensitive(self):
        self.assertEqual(similarity("Citizen Jane", "jane citizen"), 1.0)
        self.assertEqual(similarity("", "x"), 0.0)
        self.assertLess(similarity("Jane Citizen", "Bob Smith"), 0.6)

    def test_decide_auto(self):
        c = Candidate("A", 0.8, {"name", "dob"})
        self.assertEqual(decide("d", [c], auto_score=0.5, margin=0.1, required=REQ).status, AUTO)

    def test_decide_needs_identifier_set(self):
        c = Candidate("A", 0.9, {"name"})
        d = decide("d", [c], auto_score=0.5, margin=0.1, required=REQ)
        self.assertEqual(d.status, REVIEW)
        self.assertIn("Needs", d.reasons[-1])

    def test_decide_close_call_goes_to_review(self):
        cands = [Candidate("A", 0.8, {"name", "dob"}), Candidate("B", 0.75, {"name", "dob"})]
        d = decide("d", cands, auto_score=0.5, margin=0.1, required=REQ)
        self.assertEqual((d.status, d.entity_id), (REVIEW, "A"))

    def test_decide_conflict_blocks(self):
        c = Candidate("A", 0.9, {"name", "dob"}, conflicts=["Medicare number differs."])
        self.assertEqual(decide("d", [c], auto_score=0.5, margin=0.1, required=REQ).status,
                         REVIEW)

    def test_decide_nothing(self):
        self.assertEqual(decide("d", [], auto_score=0.5, margin=0.1, required=REQ).status,
                         UNMATCHED)

    def test_ledger_persists_across_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "log.jsonl")
            Ledger(path).record(Decision("d1", AUTO, "A", fingerprint="fp1",
                                         fields={"dedupe_key": "A|PO1"}))
            again = Ledger(path)
            self.assertEqual(again.seen("fp1"), "d1")
            self.assertEqual(again.seen("other", "A|PO1"), "d1")
            self.assertIsNone(again.seen("other", "A|PO2"))


if __name__ == "__main__":
    unittest.main()
