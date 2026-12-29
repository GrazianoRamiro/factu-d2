"""Offline tests, ARCA and Google are faked. Run: python3 -m unittest discover tests"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import invoice_log  # noqa: E402
import invoicing_ws  # noqa: E402
import sheet_sync  # noqa: E402
import wsfe as wsfe_module  # noqa: E402
from env import config  # noqa: E402
from errors import InvoicingError  # noqa: E402
from invoicing_service import parse_amount  # noqa: E402


class FakeWSFE:
    """Issues invoices in memory. `lose_answer` drops the reply after issuing
    `issue_before_losing` of them (default: all)."""

    def __init__(self, batch=250, lose_answer=None, issue_before_losing=None, alter=None):
        self.batch, self.lose_answer = batch, lose_answer
        self.issue_before_losing, self.alter = issue_before_losing, alter or {}
        self.issued = []

    def max_per_request(self):
        return self.batch

    def last_authorized(self, *_):
        return len(self.issued)

    def request_cae(self, _sales_point, _type, details):
        if self.lose_answer:
            self.issued += details[: self.issue_before_losing]
            raise self.lose_answer
        self.issued += details
        return [self._result(d) for d in details]

    def get_invoice(self, _sales_point, _type, number):
        d = self.issued[number - 1]
        return {**self._result(d), "total": d["ImpTotal"], "doc": d["DocNro"],
                "issue_date": d["CbteFch"], **self.alter}

    @staticmethod
    def _result(d):
        return {"number": d["CbteDesde"], "result": "A", "cae": f"CAE{d['CbteDesde']}",
                "cae_due": "20270101", "observations": [], "errors": []}


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (
            mock.patch.dict(config, {
                "ARCA_ENV": "homo", "ARCA_CUIT": "20111111112", "ARCA_SALES_POINT": "1",
                "ARCA_INVOICE_TYPE": "11", "GSHEET_TAB": "Invoices",
                "INVOICES_LOG": os.path.join(folder.name, "log.csv"),
            }),
            mock.patch.object(invoicing_ws, "RECOVERY_DELAYS", (0, 0)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def issue(self, wsfe, count=3):
        """Returns (error message or None, printed output)."""
        invoicer = invoicing_ws.InvoicingWS()
        invoicer.wsfe = wsfe
        out, error = io.StringIO(), None
        with contextlib.redirect_stdout(out):
            try:
                invoicer.generate_invoices([{"AMOUNT": Decimal("100.10")}] * count)
            except InvoicingError as e:
                error = str(e)
        return error, out.getvalue()


class ParseAmount(unittest.TestCase):
    def test_accepted(self):
        for text, expected in {
            "250000": "250000", "250000.50": "250000.50", "250000,50": "250000.50",
            "1234,5": "1234.50", "$250.000": "250000", "250.000,50": "250000.50",
            "250,000": "250000", "250,000.50": "250000.50", "1.250.000": "1250000",
        }.items():
            with self.subTest(text):
                self.assertEqual(parse_amount(text), Decimal(expected))

    def test_rejected(self):
        for text in ("1234,567", "1234.567", "1,2,3", "25.00.000", "1e5", "-5", "0", "", "abc"):
            with self.subTest(text), self.assertRaises(InvoicingError):
                parse_amount(text)


class LostAnswer(Base):
    def test_recovers_and_logs_everything(self):
        for error in (TimeoutError("read timed out"), KeyboardInterrupt()):
            with self.subTest(type(error).__name__):
                wsfe = FakeWSFE(lose_answer=error)
                before = len(invoice_log.read())
                message, _ = self.issue(wsfe)
                self.assertIsNone(message)
                rows = invoice_log.read()[before:]
                self.assertEqual([r["cae"] for r in rows], ["CAE1", "CAE2", "CAE3"])
                self.assertEqual(len(wsfe.issued), 3)

    def test_nothing_issued(self):
        message, _ = self.issue(FakeWSFE(lose_answer=TimeoutError(), issue_before_losing=0))
        self.assertIn("Don't run it again yet", message)
        self.assertIn("still 0", message)
        self.assertEqual(invoice_log.read(), [])

    def test_partly_issued(self):
        message, _ = self.issue(FakeWSFE(lose_answer=TimeoutError(), issue_before_losing=2))
        self.assertIn("confirms 2 of 3", message)
        self.assertIn("$200.20 of $300.30", message)
        self.assertEqual(len(invoice_log.read()), 2)

    def test_ignores_invoices_from_elsewhere(self):
        message, _ = self.issue(FakeWSFE(lose_answer=TimeoutError(), alter={"total": 999}))
        self.assertIn("confirms 0 of 3", message)
        self.assertEqual(invoice_log.read(), [])


class ArcaErrors(unittest.TestCase):
    def request(self, code):
        error = SimpleNamespace(Code=code, Msg="message")
        response = SimpleNamespace(FeDetResp=None, Errors=SimpleNamespace(Err=[error]))
        with mock.patch.object(wsfe_module, "make_client") as make_client:
            make_client.return_value.service.FECAESolicitar.return_value = response
            wsfe_module.WSFE("wsdl", mock.MagicMock(), "20111111112").request_cae(1, 11, [{}])

    def test_internal_errors_trigger_the_check(self):
        for code in (500, 501, 502):
            with self.subTest(code), self.assertRaises(wsfe_module.IncompleteResponse):
                self.request(code)

    def test_rejections_dont(self):
        with self.assertRaises(wsfe_module.WSFEError):
            self.request(10016)


class LogFailure(Base):
    def test_every_cae_is_shown(self):
        with mock.patch.object(invoice_log, "append", side_effect=PermissionError("locked")):
            wsfe = FakeWSFE(batch=2)
            message, output = self.issue(wsfe)
        self.assertIn("CAE1", output)
        self.assertIn("CAE2", output)
        self.assertEqual(len(wsfe.issued), 2)  # stops before the next batch
        self.assertIn("$100.10 is left", message)


class SheetTab(Base):
    def test_test_invoices_never_reach_the_real_tab(self):
        with mock.patch.object(sheet_sync, "_open_worksheet") as open_worksheet:
            for tab in (None, "Invoices", " invoices "):
                with self.subTest(tab), self.assertRaises(InvoicingError):
                    sheet_sync.sync("homo", tab)
            self.assertEqual(sheet_sync.sync("homo", "Invoices test"), 0)
            self.assertEqual(sheet_sync.sync("prod"), 0)
        open_worksheet.assert_not_called()


if __name__ == "__main__":
    unittest.main()
