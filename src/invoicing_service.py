import datetime
import os
import re
import sys
from collections import Counter
from decimal import Decimal

import pandas as pd

from env import config
from errors import InvoicingError
from utils import get_month_bounds

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
CONDITIONS = {"1": "Responsable Inscripto", "3": "Consumidor Final"}


def money(value):
    return f"${value:,.2f}"


def alert(text):
    """White on red in a terminal; plain text when piped or NO_COLOR is set."""
    if sys.stdout.isatty() and not os.environ.get("NO_COLOR"):
        return f"\033[1;97;41m{text}\033[0m"
    return text


def parse_amount(text):
    """Accepts 250000, 250000.50, 250000,50, $250.000, 250.000,50 or 250,000.50.

    Anything else is an error: guessing could change the amount 100 or 1000 times.
    """
    original = text
    text = str(text).strip().replace("$", "").replace(" ", "").replace("_", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d{1,2})?", text):  # Argentine format
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", text):  # decimal comma, no thousands separator
        text = text.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d{1,2})?", text):  # 250,000.50
        text = text.replace(",", "")
    elif not re.fullmatch(r"\d+(\.\d{1,2})?", text):
        raise InvoicingError(f"Not a valid amount: {original}")
    amount = Decimal(text)
    if amount <= 0:
        raise InvoicingError("The amount must be greater than 0")
    return amount.quantize(Decimal("0.01"))


def issue_invoices(invoices):
    """Issues the invoices with the backend chosen in INVOICING_BACKEND."""
    if config["INVOICING_BACKEND"] == "rpa":
        from invoicing_rpa import InvoicingRPA

        invoicer = InvoicingRPA()
        invoicer.log_in()
        for invoice in invoices:
            amount = invoice["AMOUNT"]
            whole = amount == amount.to_integral_value()
            invoicer.generate_invoice({**invoice, "AMOUNT": str(int(amount)) if whole else str(amount)})
    else:
        from invoicing_ws import InvoicingWS
        from sheet_sync import sync_quietly

        invoicer = InvoicingWS()
        invoicer.log_in()
        try:
            invoicer.generate_invoices(invoices)
        finally:
            # Also after a rejection, so the approved ones get synced
            sync_quietly(invoicer.env)


def service_period(last_month):
    today = datetime.date.today()
    if last_month:
        return today.replace(day=1) - datetime.timedelta(days=1)
    return today


def print_header(title, period_date):
    start, end = get_month_bounds(period_date)
    today = datetime.date.today()

    if config["INVOICING_BACKEND"] == "rpa":
        target = "ARCA portal (RPA)"
    else:
        target = f"ARCA web service ({config['ARCA_ENV']}), sales point {config['ARCA_SALES_POINT']}"

    print(f"\n{title}")
    print(f"  Service period : {MONTHS[start.month - 1]} {start.year}"
          f" ({start:%d/%m/%Y} - {end:%d/%m/%Y})")
    print(f"  Issue date     : {today:%d/%m/%Y}")
    print(f"  Issued through : {target}")
    if config["INVOICING_BACKEND"] != "rpa" and config["ARCA_ENV"] == "prod":
        print("  " + alert(" ** PRODUCTION: these are real invoices ** "))
    print()


def confirm(count, total):
    # Real invoices can't be deleted, so there Enter alone means no.
    # The RPA backend always works on the real portal.
    real = config["INVOICING_BACKEND"] == "rpa" or config["ARCA_ENV"] == "prod"
    options = "y/N" if real else "Y/n"
    answer = input(f"\nIssue {count} invoice(s) for {money(total)}? [{options}]: ").strip().lower()
    if not answer:
        return not real
    return answer in ("y", "yes", "s", "si")


class InvoicingService:
    @classmethod
    def anonymous_invoicing(cls, amount=None, last_month=False):
        if amount is None:
            amount = input("Total amount to invoice: ")
        total = parse_amount(amount)

        invoices = cls.calculate_invoices(total)
        period_date = service_period(last_month)

        print_header("Anonymous invoices (Consumidor Final)", period_date)
        for value, count in sorted(Counter(invoices).items(), reverse=True):
            print(f"  {count:>4} x {money(value):>16}  = {money(value * count):>16}")
        print(f"  {'-' * 44}")
        print(f"  {len(invoices):>4} invoices {'':>9}{money(total):>18}")

        if not confirm(len(invoices), total):
            print("Aborted.")
            return

        print("\nStarting...")
        issue_invoices(
            [{"AMOUNT": value, "INVOICE_DATE": period_date} for value in invoices]
        )
        print("Done!")

    @classmethod
    def named_invoicing(cls, csv_path="clients.csv", last_month=False):
        rows = pd.read_csv(csv_path, dtype={"CUIT": str, "CONDITION": str})
        rows["CUIT"] = rows["CUIT"].fillna("")
        rows["CONDITION"] = rows["CONDITION"].fillna("3")
        rows["AMOUNT"] = [parse_amount(a) for a in rows["AMOUNT"]]
        total = sum(rows["AMOUNT"])
        period_date = service_period(last_month)

        print_header(f"Named invoices from {csv_path}", period_date)
        print(f"  {'#':>3}  {'CUIT':<13} {'Condition':<22} {'Amount':>16}")
        for i, row in enumerate(rows.itertuples(), 1):
            condition = CONDITIONS.get(row.CONDITION, f"? ({row.CONDITION})")
            print(f"  {i:>3}  {row.CUIT or '(anonymous)':<13} {condition:<22} {money(row.AMOUNT):>16}")
        print(f"  {'-' * 57}")
        print(f"  {len(rows):>3}  invoices {'':<26} {money(total):>16}")

        if not confirm(len(rows), total):
            print("Aborted.")
            return

        print("\nStarting...")
        invoices = rows.to_dict("records")
        for invoice in invoices:
            invoice["INVOICE_DATE"] = period_date
        issue_invoices(invoices)
        print("Done!")

    @classmethod
    def calculate_invoices(cls, amount):
        """Splits `amount` into invoices of at most INVOICING_LIMIT each."""
        if not config["INVOICING_LIMIT"]:
            raise InvoicingError("Set INVOICING_LIMIT in .env (max amount per anonymous invoice)")
        limit = parse_amount(config["INVOICING_LIMIT"])

        full, remainder = divmod(amount, limit)
        invoices = [limit] * int(full)
        if remainder > 0:
            invoices.append(remainder)
        return invoices
