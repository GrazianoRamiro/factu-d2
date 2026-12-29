"""FactuD2

  python3 main.py                        anonymous invoices, asks for the total
  python3 main.py 250000                 anonymous invoices for a total of 250000
  python3 main.py 250000 --last-month    same, with last month as the service period
  python3 main.py --clients clients.csv  one invoice per row of the CSV
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from invoicing_service import InvoicingError, InvoicingService  # noqa: E402


def main():
    parser = argparse.ArgumentParser(
        description="Issue invoices in ARCA.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("amount", nargs="?", help="total to invoice anonymously")
    parser.add_argument(
        "--last-month", action="store_true", help="use last month as the service period"
    )
    parser.add_argument("--clients", metavar="CSV", help="issue named invoices from a CSV")
    args = parser.parse_args()

    try:
        if args.clients:
            InvoicingService.named_invoicing(args.clients, args.last_month)
        else:
            InvoicingService.anonymous_invoicing(args.amount, args.last_month)
    except (InvoicingError, ValueError) as e:
        sys.exit(f"\nError: {e}")
    except KeyboardInterrupt:
        sys.exit("\nAborted.")


if __name__ == "__main__":
    main()
