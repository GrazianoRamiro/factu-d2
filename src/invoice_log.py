"""Local CSV record of every invoice sent to ARCA (approved or rejected).

It's written right after ARCA answers, so it works offline and is the source
the Google Sheet is synced from.
"""

import csv
import datetime
from pathlib import Path

from env import config

FIELDS = [
    "timestamp", "env", "sales_point", "type", "number", "doc", "amount",
    "result", "cae", "cae_due", "issue_date", "period_from", "period_to", "messages",
]


def _path():
    return Path(config["INVOICES_LOG"])


def _rotate_if_outdated(path):
    """Older versions of the log had fewer columns; keep them aside."""
    with path.open(newline="") as f:
        header = next(csv.reader(f), [])
    if header != FIELDS:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.stem}.{stamp}.old{path.suffix}")
        path.rename(backup)
        print(f"  (old log format moved to {backup.name})")


def append(row):
    path = _path()
    if path.exists():
        _rotate_if_outdated(path)

    new_file = not path.exists()
    with path.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in FIELDS})


def read():
    path = _path()
    if not path.exists():
        return []
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and set(FIELDS) - set(rows[0].keys()):
        return []  # old format, nothing syncable
    return rows
