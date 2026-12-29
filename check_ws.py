"""Checks the ARCA web service setup without issuing any invoice.

Usage: python3 check_ws.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from env import config  # noqa: E402
from invoicing_ws import InvoicingWS  # noqa: E402


def main():
    ws = InvoicingWS()
    ws.log_in()

    status = ws.wsfe.dummy()
    print(f"Server status: {status}")

    last = ws.wsfe.last_authorized(ws.sales_point, ws.invoice_type)
    print(f"Last authorized invoice (type {ws.invoice_type}, sales point {ws.sales_point}): {last}")
    print(f"Max invoices per request: {ws.wsfe.max_per_request()}")
    print(f"\nAll good. Environment: {config['ARCA_ENV']}")


if __name__ == "__main__":
    main()
