import contextlib
import io
import json
import os
import tempfile
import unittest

from inboxrouter.cli import main

EX = os.path.join(os.path.dirname(__file__), "..", "examples")


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = main(list(args))
    return code, buf.getvalue()


class CliTests(unittest.TestCase):
    def test_clinic_twice_with_ledger_marks_repeats(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "log.jsonl")
            args = ["clinic", "--docs", f"{EX}/clinic_docs.json", "--patients",
                    f"{EX}/patients.csv", "--staff", f"{EX}/staff.csv", "--ledger", ledger]
            code, out = run(*args)
            self.assertEqual(code, 0)
            self.assertIn("auto: 3", out)
            _, out2 = run(*args, "--format", "json")
            self.assertTrue(all(d["status"] == "duplicate" for d in json.loads(out2)))

    def test_orders_writes_erp_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            erp = os.path.join(tmp, "erp.json")
            code, out = run("orders", "--docs", f"{EX}/order_docs.json", "--customers",
                            f"{EX}/customers.csv", "--prices", f"{EX}/prices.csv", "--erp", erp)
            self.assertEqual(code, 0)
            with open(erp) as fh:
                self.assertEqual(json.load(fh)[0]["customer_id"], "C100")


if __name__ == "__main__":
    unittest.main()
