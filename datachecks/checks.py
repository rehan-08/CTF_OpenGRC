"""The six plain-Python data checks (architecture section 12.3).

Pure functions over rows read from CSV. Each row keeps its line number (the header
is line 1), so a flag points at the exact line. No database and no network.
"""
import csv
import io
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

SAME_AMOUNT_WINDOW = timedelta(days=7)
ACTIVE_VALUES = frozenset({"yes", "true", "1", "active"})

# The columns each check needs, per file.
REQUIRED = {
    "duplicate_payments": {"payments": ("vendor", "invoice_no", "amount", "paid_on")},
    "unknown_vendor": {"payments": ("vendor",), "vendors": ("vendor",)},
    "same_person": {"invoices": ("invoice_no", "entered_by", "approved_by")},
    "paid_before_approved": {"payments": ("invoice_no", "paid_on", "approved_on")},
    "split_purchases": {"orders": ("vendor", "order_date", "amount")},
    "leavers_with_access": {"leavers": ("user", "left_on"), "access": ("user", "active")},
}
CHECKS = tuple(REQUIRED)


class DataError(ValueError):
    """The upload cannot be checked: wrong format, a missing column, or a bad value."""


@dataclass(frozen=True, order=True)
class Flag:
    check: str
    file: str
    row: int
    reason: str


def parse_csv(data, required=()):
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DataError("The file is not UTF-8 text.") from error
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DataError("The file is empty.")
    headers = {(h or "").strip().lower() for h in reader.fieldnames}
    missing = [column for column in required if column not in headers]
    if missing:
        raise DataError(f"Missing column(s): {', '.join(missing)}.")
    rows = []
    for number, raw in enumerate(reader, start=2):
        row = {(key or "").strip().lower(): (value or "").strip() for key, value in raw.items()}
        row["_row"] = number
        rows.append(row)
    return rows


def _date(value, where):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise DataError(f"{where}: '{value}' is not a date (use YYYY-MM-DD).") from error


def _money(value, where):
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError) as error:
        raise DataError(f"{where}: '{value}' is not an amount.") from error


def duplicate_payments(payments):
    flags = set()
    first_seen = {}
    for row in payments:
        key = (row["vendor"].casefold(), row["invoice_no"].casefold())
        if key in first_seen:
            flags.add(Flag("duplicate_payments", "payments", row["_row"],
                           f"invoice {row['invoice_no']} was already paid on line {first_seen[key]}"))
        else:
            first_seen[key] = row["_row"]
    by_vendor = {}
    for row in payments:
        where = f"payments line {row['_row']}"
        by_vendor.setdefault(row["vendor"].casefold(), []).append(
            (_date(row["paid_on"], where), _money(row["amount"], where), row))
    for items in by_vendor.values():
        items.sort(key=lambda item: item[0])
        for i, (day_a, amount_a, row_a) in enumerate(items):
            for day_b, amount_b, row_b in items[i + 1:]:
                if day_b - day_a > SAME_AMOUNT_WINDOW:
                    break
                if amount_a == amount_b and row_a["_row"] != row_b["_row"]:
                    flags.add(Flag("duplicate_payments", "payments", row_b["_row"],
                                   f"same amount as line {row_a['_row']}, within 7 days"))
    return sorted(flags)


def unknown_vendor(payments, vendors):
    known = {row["vendor"].casefold() for row in vendors}
    return sorted(Flag("unknown_vendor", "payments", row["_row"],
                       f"vendor '{row['vendor']}' is not on the vendor list")
                  for row in payments if row["vendor"].casefold() not in known)


def same_person(invoices):
    return sorted(Flag("same_person", "invoices", row["_row"],
                       f"invoice {row['invoice_no']} was entered and approved by {row['entered_by']}")
                  for row in invoices
                  if row["entered_by"] and row["entered_by"].casefold() == row["approved_by"].casefold())


def paid_before_approved(payments):
    flags = []
    for row in payments:
        where = f"payments line {row['_row']}"
        paid = _date(row["paid_on"], where)
        approved = _date(row["approved_on"], where)
        if paid < approved:
            flags.append(Flag("paid_before_approved", "payments", row["_row"],
                              f"paid on {paid}, before approval on {approved}"))
    return sorted(flags)


def split_purchases(orders, approval_limit):
    groups = {}
    for row in orders:
        where = f"orders line {row['_row']}"
        day = _date(row["order_date"], where)
        groups.setdefault((row["vendor"].casefold(), day), []).append(
            (_money(row["amount"], where), row))
    flags = set()
    for (_vendor, day), items in groups.items():
        if len(items) < 2:
            continue
        amounts = [amount for amount, _ in items]
        if all(amount < approval_limit for amount in amounts) and sum(amounts) > approval_limit:
            for _, row in items:
                flags.add(Flag("split_purchases", "orders", row["_row"],
                               f"{len(items)} orders to one vendor on {day} add up past the approval limit"))
    return sorted(flags)


def leavers_with_access(leavers, access, as_of):
    left_on = {}
    for row in leavers:
        left_on[row["user"].casefold()] = _date(row["left_on"], f"leavers line {row['_row']}")
    flags = []
    for row in access:
        if row["active"].casefold() not in ACTIVE_VALUES:
            continue
        left = left_on.get(row["user"].casefold())
        if left is not None and left <= as_of:
            flags.append(Flag("leavers_with_access", "access", row["_row"],
                              f"{row['user']} left on {left} and still has active access"))
    return sorted(flags)


def run_check(check_key, files, *, approval_limit=None, as_of=None):
    if check_key not in REQUIRED:
        raise DataError(f"Unknown check '{check_key}'.")
    for name in REQUIRED[check_key]:
        if name not in files:
            raise DataError(f"Upload the {name} file for this check.")
    if check_key == "duplicate_payments":
        return duplicate_payments(files["payments"])
    if check_key == "unknown_vendor":
        return unknown_vendor(files["payments"], files["vendors"])
    if check_key == "same_person":
        return same_person(files["invoices"])
    if check_key == "paid_before_approved":
        return paid_before_approved(files["payments"])
    if check_key == "split_purchases":
        if approval_limit is None:
            raise DataError("Enter the approval limit for this check.")
        return split_purchases(files["orders"], _money(str(approval_limit), "approval limit"))
    if as_of is None:
        raise DataError("Enter the as-of date for this check.")
    return leavers_with_access(files["leavers"], files["access"], _date(str(as_of), "as-of date"))
