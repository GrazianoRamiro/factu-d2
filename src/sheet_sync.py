"""Copies approved invoices from the local log to a Google Sheet tab.

Idempotent: invoices already in the sheet (matched by invoice number) are
skipped, so it can run after every batch and be retried at any time.
"""

import datetime
from pathlib import Path

import invoice_log
from env import config
from errors import InvoicingError

HEADERS = ["Issue date", "Period from", "Period to", "Invoice number", "Type",
           "Recipient", "Amount", "CAE", "CAE due", "Synced at", "Source"]
KEY_COLUMN = 4  # "Invoice number"
SOURCE = "Web service"  # the history imported by hand uses "Web portal"
INVOICE_TYPES = {"11": "Factura C", "6": "Factura B", "1": "Factura A"}


def is_configured():
    return bool(config["GSHEET_ID"])


def _iso(yyyymmdd):
    s = str(yyyymmdd or "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else s


def invoice_number(row):
    return f"{int(row['sales_point']):05d}-{int(row['number']):08d}"


def to_sheet_row(row, synced_at):
    doc = str(row["doc"]).strip()
    return [
        _iso(row["issue_date"]),
        _iso(row["period_from"]),
        _iso(row["period_to"]),
        "'" + invoice_number(row),  # leading ' keeps it as text
        INVOICE_TYPES.get(str(row["type"]), row["type"]),
        "Consumidor Final" if doc in ("", "0") else "'" + doc,
        float(row["amount"]),
        "'" + row["cae"],
        _iso(row["cae_due"]),
        synced_at,
        SOURCE,
    ]


def _open_worksheet(tab):
    import gspread  # only needed when syncing

    credentials = Path(config["GOOGLE_SERVICE_ACCOUNT"])
    if not credentials.exists():
        raise FileNotFoundError(
            f"Google service account key not found at {credentials}. "
            "Set GOOGLE_SERVICE_ACCOUNT in .env."
        )

    spreadsheet = gspread.service_account(filename=str(credentials)).open_by_key(config["GSHEET_ID"])
    try:
        return spreadsheet.worksheet(tab)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(tab, rows=1000, cols=len(HEADERS))
        worksheet.append_row(HEADERS)
        worksheet.freeze(rows=1)
        return worksheet


def sync(env="prod", tab=None):
    """Appends approved `env` invoices missing from the sheet. Returns how many."""
    real_tab = config["GSHEET_TAB"]
    if env != "prod" and (tab or real_tab).strip().lower() == real_tab.strip().lower():
        raise InvoicingError(
            f"Test invoices can't go to '{real_tab}'. Choose another tab, "
            'for example: --tab "Invoices test"'
        )
    tab = tab or real_tab
    pending = [r for r in invoice_log.read() if r["env"] == env and r["result"] == "A"]
    if not pending:
        return 0

    worksheet = _open_worksheet(tab)
    in_sheet = set(worksheet.col_values(KEY_COLUMN))

    synced_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    seen = set()
    new_rows = []
    for row in pending:
        key = invoice_number(row)
        if key in in_sheet or key in seen:
            continue
        seen.add(key)
        new_rows.append(to_sheet_row(row, synced_at))

    if new_rows:
        worksheet.append_rows(new_rows, value_input_option="USER_ENTERED")
    return len(new_rows)


def sync_quietly(env):
    """Used after issuing: a sync failure must never hide that invoices were issued."""
    if not is_configured() or env != "prod":
        return  # test invoices never go to the sheet automatically
    try:
        count = sync(env)
        if count:
            print(f"Synced {count} invoice(s) to the Google Sheet.")
    except Exception as e:
        print(f"\nWarning: couldn't sync to the Google Sheet ({e}).")
        print("The invoices were issued and are in the local log. Retry with: python3 sync_sheet.py")
