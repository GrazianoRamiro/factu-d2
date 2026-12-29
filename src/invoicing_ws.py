"""Invoicing through ARCA's WSFEv1 web service.

Drop-in replacement for InvoicingRPA: same log_in() / generate_invoice()
interface, plus generate_invoices() to send a whole batch at once.
"""

import datetime
import time
from decimal import Decimal

import invoice_log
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

# Seconds to wait before each check of what ARCA issued after a lost answer
RECOVERY_DELAYS = (0, 5, 15)


class UnknownOutcome(InvoicingError):
    """The answer was lost and ARCA doesn't confirm every invoice (yet)."""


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
        self.issued = Decimal(0)

        try:
            for start in range(0, len(invoices), batch_size):
                results += self._issue_batch(invoices[start : start + batch_size])
        except Exception as e:
            if not self.issued:
                raise
            # Rerunning the same command would duplicate what was issued
            total = sum(Decimal(str(i["AMOUNT"])) for i in invoices)
            message = f"{e}\n\nIssued in this run: ${self.issued:,.2f} of ${total:,.2f}."
            if self.issued == total:
                message += " Nothing is missing, so don't run it again."
            elif not isinstance(e, UnknownOutcome):
                message += f" Don't repeat the full amount: ${total - self.issued:,.2f} is left."
            raise InvoicingError(message) from e

        return results

    # --- internals -------------------------------------------------------

    def _issue_batch(self, invoices):
        last = self.wsfe.last_authorized(self.sales_point, self.invoice_type)
        today = datetime.date.today()
        details = [
            self.build_detail(invoice, last + i + 1, today)
            for i, invoice in enumerate(invoices)
        ]

        lost_answer = "incomplete answer"
        try:
            results = self.wsfe.request_cae(self.sales_point, self.invoice_type, details)
        except InvoicingError:
            raise  # ARCA said no, nothing was issued
        except (Exception, KeyboardInterrupt) as e:
            # Timeout, dropped connection, Ctrl+C...: ARCA may have issued them
            lost_answer = str(e) or type(e).__name__
            results = self._recover(details, last, lost_answer)

        unlogged = 0
        for detail, result in zip(details, results):
            result["amount"] = detail["ImpTotal"]
            result["doc"] = detail["DocNro"]
            if result["result"] == "A":
                self.issued += Decimal(str(result["amount"]))
            self._print(result)  # first, so the CAE is shown even if the log fails
            try:
                self._log(detail, result)
            except Exception as e:
                unlogged += 1
                print(f"      NOT SAVED to the log: {e}")

        if len(results) < len(details):
            raise UnknownOutcome(
                f"The connection failed while issuing invoices {last + 1} to "
                f"{last + len(details)} ({lost_answer}).\n"
                f"ARCA confirms {len(results)} of {len(details)}; the rest may still be processing.\n"
                "Don't run it again yet. Wait a few minutes and run: python3 check_ws.py\n"
                f"If the last authorized invoice is still {last + len(results)}, the rest weren't "
                "issued. If it's higher, look in Mis Comprobantes before issuing anything else."
            )

        if unlogged:
            raise InvoicingError(
                f"{unlogged} invoice(s) couldn't be saved to {config['INVOICES_LOG']}, so they "
                "won't reach the Google Sheet either. Copy the CAEs above by hand."
            )

        rejected = [r for r in results if r["result"] != "A"]
        if rejected:
            raise InvoicingError(
                f"{len(rejected)} invoice(s) rejected by ARCA, stopping. "
                "See the messages above."
            )
        return results

    def _recover(self, details, last, error):
        """After a lost answer, asks ARCA which of `details` it issued.
        Returns their results in order; fewer than `details` if some are missing."""
        print(f"\nNo answer from ARCA ({error}). Checking what was issued, don't close this...")
        found = []
        for delay in RECOVERY_DELAYS:
            try:
                time.sleep(delay)
                newest = self.wsfe.last_authorized(self.sales_point, self.invoice_type)
                while len(found) < len(details) and last + len(found) < newest:
                    detail = details[len(found)]
                    result = self.wsfe.get_invoice(
                        self.sales_point, self.invoice_type, detail["CbteDesde"]
                    )
                    if not self._is_same(detail, result):
                        return found  # issued by something else, not by this run
                    found.append(result)
            except Exception as e:
                print(f"  Couldn't check: {e}")
            except KeyboardInterrupt:
                break  # still log and report what was found
            if len(found) == len(details):
                break
        return found

    @staticmethod
    def _is_same(detail, result):
        return (
            result["result"] == "A"
            and round(Decimal(str(result["total"])), 2) == round(Decimal(str(detail["ImpTotal"])), 2)
            and int(result["doc"]) == detail["DocNro"]
            and result["issue_date"] == detail["CbteFch"]
        )

    def _log(self, detail, result):
        invoice_log.append(
            {
                **result,
                "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
                "env": self.env,
                "sales_point": self.sales_point,
                "type": self.invoice_type,
                "amount": f"{result['amount']:.2f}",
                "issue_date": detail["CbteFch"],
                "period_from": detail["FchServDesde"],
                "period_to": detail["FchServHasta"],
                "messages": " | ".join(result["observations"] + result["errors"]),
            }
        )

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
