import os
import unittest

from inboxrouter import clinic
from inboxrouter.core import AUTO, DUPLICATE, REVIEW, UNMATCHED, Doc, read_csv, read_docs

EX = os.path.join(os.path.dirname(__file__), "..", "examples")


def run():
    staff = [r["name"] for r in read_csv(f"{EX}/staff.csv")]
    return {d.doc_id: d for d in clinic.route(read_docs(f"{EX}/clinic_docs.json"),
                                              read_csv(f"{EX}/patients.csv"), staff)}


class ClinicTests(unittest.TestCase):
    def test_medicare_check_digit(self):
        self.assertTrue(clinic.medicare_valid("2123 45670 1"))
        self.assertFalse(clinic.medicare_valid("2123 45671 1"))
        self.assertFalse(clinic.medicare_valid("1123456701"))
        self.assertFalse(clinic.medicare_valid("12345"))

    def test_extract_fields(self):
        f = clinic.extract(Doc("x", "", "Pathology", "Dear Dr Walsh\nPatient: SMITH, ann\n"
                                                     "DOB: 3/4/1970\nURGENT"))
        self.assertEqual(f["name"], "Ann Smith")
        self.assertEqual(f["dob"], "1970-04-03")
        self.assertEqual(f["addressed_to"], "Walsh")
        self.assertEqual(f["type"], "pathology result")
        self.assertTrue(f["urgent"])

    def test_bad_date_is_dropped(self):
        self.assertIsNone(clinic.parse_dob("DOB: 31/02/1980"))

    def test_full_match_files_to_addressed_doctor_with_priority(self):
        d = run()["fax-0412"]
        self.assertEqual((d.status, d.entity_id), (AUTO, "P001"))
        self.assertTrue(d.destination.startswith("Dr Mai Nguyen"))
        self.assertEqual(d.priority, "high")

    def test_same_surname_different_person_by_dob(self):
        d = run()["email-0413"]
        self.assertEqual((d.status, d.entity_id), (AUTO, "P002"))
        self.assertIn("Dr Tom Walsh", d.destination)

    def test_two_people_same_name_needs_a_person(self):
        self.assertEqual(run()["scan-0414"].status, REVIEW)

    def test_contradicting_medicare_blocks_auto(self):
        d = run()["fax-0415"]
        self.assertEqual(d.status, REVIEW)
        self.assertTrue(any("Medicare" in r for r in d.reasons))

    def test_invalid_medicare_is_ignored_not_trusted(self):
        d = run()["fax-0418"]
        self.assertEqual((d.status, d.entity_id), (AUTO, "P005"))
        self.assertIn("check digit", " ".join(d.reasons))

    def test_duplicate_and_unknown(self):
        r = run()
        self.assertEqual(r["fax-0416"].status, DUPLICATE)
        self.assertEqual(r["email-0417"].status, UNMATCHED)

    def test_usual_doctor_when_not_addressed(self):
        p = {"id": "P", "usual_doctor": "Dr B"}
        self.assertEqual(clinic.pick_doctor({}, ["Dr A", "Dr B"], p), "Dr B")
        self.assertEqual(clinic.pick_doctor({"addressed_to": "A"}, ["Dr A", "Dr B"], p), "Dr A")


if __name__ == "__main__":
    unittest.main()
