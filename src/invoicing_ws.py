"""Invoicing through ARCA's WSFEv1 web service.

Drop-in replacement for InvoicingRPA: same log_in() / generate_invoice()
interface, plus generate_invoices() to send a whole batch at once.
"""

import csv
import datetime
from decimal import Decimal
from pathlib import Path

from env import arca_urls, config
from errors import InvoicingError
from utils import get_month_bounds
from wsaa import WSAA
from wsfe import WSFE

INVOICE_TYPE_C = 11
CONCEPT_SERVICES = 2
DOC_TYPE_CUIT = 80
DOC_TYPE_ANONYMOUS = 99

# CONDITION values in clients.csv (kept from the RPA version) mapped to
# ARCA's CondicionIVAReceptorId, mandatory since 1 Dec 2026.
RECIPIENT_CONDITIONS = {
    1: 1,  # Responsable Inscripto
    3: 5,  # Consumidor Final
}


def _is_blank(value):
    return value is None or str(value).strip().lower() in ("", "nan", "none")


class InvoicingWS:
    def __init__(self):
        env = config["ARCA_ENV"]
        if env not in arca_urls:
            raise InvoicingError(f"ARCA_ENV must be 'homo' or 'prod', got '{env}'")

        missing = [k for k in ("ARCA_CUIT", "ARCA_SALES_POINT") if not config[k]]
        if missing:
            raise InvoicingError(f"Missing settings in .env: {', '.join(missing)}")

        self.env = env
        self.cuit = config["ARCA_CUIT"]
        self.sales_point = int(config["ARCA_SALES_POINT"])
        self.invoice_type = int(config["ARCA_INVOICE_TYPE"])

        if self.invoice_type != INVOICE_TYPE_C:
            raise InvoicingError(
                "Only Factura C (ARCA_INVOICE_TYPE=11) is supported for now; "
                "A and B need the VAT breakdown."
            )

        self.log_path = Path(config["INVOICES_LOG"])
        self.wsfe = None

    def log_in(self):
        wsaa = WSAA(
            cert_path=config["ARCA_CERT"],
            key_path=config["ARCA_KEY"],
            wsdl=arca_urls[self.env]["wsaa"],
            cache_dir=config["ARCA_CACHE_DIR"],
            cache_key=f"{self.env}_{self.cuit}",
        )
        self.wsfe = WSFE(arca_urls[self.env]["wsfe"], wsaa, self.cuit)
        wsaa.get_ticket()  # fail early on certificate problems
        print(f"Connected to ARCA ({self.env}), CUIT {self.cuit}, sales point {self.sales_point}")

    def generate_invoice(self, invoice):
        return self.generate_invoices([invoice])[0]

    def generate_invoices(self, invoices):
        if self.wsfe is None:
            self.log_in()

        invoices = list(invoices)
        batch_size = self.wsfe.max_per_request()
        results = []

        for start in range(0, len(invoices), batch_size):
            results += self._issue_batch(invoices[start : start + batch_size])

        return results

    # --- internals -------------------------------------------------------

    def _issue_batch(self, invoices):
        last = self.wsfe.last_authorized(self.sales_point, self.invoice_type)
        today = datetime.date.today()
        details = [
            self.build_detail(invoice, last + i + 1, today)
            for i, invoice in enumerate(invoices)
        ]

        results = self.wsfe.request_cae(self.sales_point, self.invoice_type, details)

        for detail, result in zip(details, results):
            result["amount"] = detail["ImpTotal"]
            result["doc"] = detail["DocNro"]
            self._log(result)
            self._print(result)

        rejected = [r for r in results if r["result"] != "A"]
        if rejected:
            raise InvoicingError(
                f"{len(rejected)} invoice(s) rejected by ARCA, stopping. "
                "See the messages above."
            )
        return results

    def build_detail(self, invoice, number, today):
        amount = Decimal(str(invoice["AMOUNT"])).quantize(Decimal("0.01"))
        if amount <= 0:
            raise InvoicingError(f"Invalid amount: {invoice['AMOUNT']}")

        cuit = invoice.get("CUIT")
        if _is_blank(cuit):
            doc_type, doc_number = DOC_TYPE_ANONYMOUS, 0
        else:
            digits = str(cuit).strip().replace("-", "").removesuffix(".0")
            if not (digits.isdigit() and len(digits) == 11):
                raise InvoicingError(f"Invalid CUIT: {cuit}")
            doc_type, doc_number = DOC_TYPE_CUIT, int(digits)

        condition = invoice.get("CONDITION")
        condition = 3 if _is_blank(condition) else int(float(condition))
        if condition not in RECIPIENT_CONDITIONS:
            raise InvoicingError(
                f"Unknown CONDITION {condition}; use 1 (Responsable Inscripto) "
                "or 3 (Consumidor Final)"
            )

        period_date = invoice.get("INVOICE_DATE") or datetime.datetime.now()
        period_start, period_end = get_month_bounds(period_date)
        fmt = "%Y%m%d"

        return {
            "Concepto": CONCEPT_SERVICES,
            "DocTipo": doc_type,
            "DocNro": doc_number,
            "CbteDesde": number,
            "CbteHasta": number,
            "CbteFch": today.strftime(fmt),
            "ImpTotal": float(amount),
            "ImpTotConc": 0,
            "ImpNeto": float(amount),
            "ImpOpEx": 0,
            "ImpTrib": 0,
            "ImpIVA": 0,
            "FchServDesde": period_start.strftime(fmt),
            "FchServHasta": period_end.strftime(fmt),
            "FchVtoPago": today.strftime(fmt),
            "MonId": "PES",
            "MonCotiz": 1,
            "CondicionIVAReceptorId": RECIPIENT_CONDITIONS[condition],
        }

    def _print(self, r):
        number = f"{self.sales_point:05d}-{r['number']:08d}"
        if r["result"] == "A":
            print(f"  OK  {number}  ${r['amount']:,.2f}  CAE {r['cae']} (due {r['cae_due']})")
        else:
            print(f"  REJECTED  {number}  ${r['amount']:,.2f}")
        for message in r["observations"] + r["errors"]:
            print(f"      {message}")

    def _log(self, r):
        new_file = not self.log_path.exists()
        with self.log_path.open("a", newline="") as f:
            writer = csv.writer(f)
            if new_file:
                writer.writerow(
                    ["timestamp", "env", "sales_point", "type", "number", "doc",
                     "amount", "result", "cae", "cae_due", "messages"]
                )
            writer.writerow(
                [
                    datetime.datetime.now().isoformat(timespec="seconds"),
                    self.env,
                    self.sales_point,
                    self.invoice_type,
                    r["number"],
                    r["doc"],
                    f"{r['amount']:.2f}",
                    r["result"],
                    r["cae"],
                    r["cae_due"],
                    " | ".join(r["observations"] + r["errors"]),
                ]
            )
