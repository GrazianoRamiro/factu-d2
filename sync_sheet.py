"""Copies approved invoices from invoices_log.csv to the Google Sheet.

  python3 sync_sheet.py                               production invoices -> GSHEET_TAB
  python3 sync_sheet.py --env homo --tab "Invoices test"   test the setup with homologación invoices
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

import sheet_sync  # noqa: E402
from env import config  # noqa: E402
from errors import InvoicingError  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default="prod", choices=["prod", "homo"])
    parser.add_argument("--tab", help=f"sheet tab (default: {config['GSHEET_TAB']}; required with --env homo)")
    args = parser.parse_args()

    if not sheet_sync.is_configured():
        sys.exit("Set GSHEET_ID in .env first.")

    try:
        count = sheet_sync.sync(args.env, args.tab)
    except InvoicingError as e:
        sys.exit(f"Error: {e}")
    print(f"Synced {count} new invoice(s) to '{args.tab or config['GSHEET_TAB']}'.")


if __name__ == "__main__":
    main()
