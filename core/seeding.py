"""Deterministic demo data for openGRC (KAN-57).

No database access in this module. build_plan(seed) returns the same plan
for the same seed, because Faker is seeded once and every draw happens in a
fixed order. The seed_demo command writes the plan to the database.
"""
from __future__ import annotations

import csv
import hashlib
import io
import uuid
from dataclasses import dataclass
from datetime import date

from faker import Faker

DEFAULT_SEED = 42
ROWS_PER_CONTROL = 25
PLANT_INDEX = 7  # 0-based row that carries the planted problem
AUDIT_START = date(2026, 7, 1)
AUDIT_END = date(2026, 9, 30)
COLUMNS = ["record_id", "date", "subject", "amount_usd", "preparer", "approver", "note"]
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://opengrc.example/demo-seed")

KESTREL_SLUG = "kestrel-supply"
KESTREL_NAME = "Kestrel Supply Co."
KESTREL_DOMAIN = "kestrel.example"
KESTREL_PROJECT = "FY2026 Procure-to-Pay and Access Controls Audit"

BLUE_HERON_SLUG = "blue-heron-clinics"
BLUE_HERON_NAME = "Blue Heron Clinics"
BLUE_HERON_DOMAIN = "blueheron.example"
BLUE_HERON_PROJECT = "FY2026 Accounts Payable Controls Review"

KESTREL_PEOPLE = [
    ("Dana", "Whitlock", "admin"),
    ("Marcus", "Oyelaran", "project_manager"),
    ("Priya", "Venkat", "auditor"),
    ("Tom", "Reyes", "auditor"),
    ("Raj", "Malhotra", "business_user"),
    ("Lucy", "Brennan", "business_user"),
    ("Helen", "Garside", "business_user"),
    ("Kwame", "Asante", "business_user"),
    ("Sofia", "Lindqvist", "business_user"),
    ("Ben", "Hartley", "viewer"),
]

KESTREL_CONTROLS = [
    ("P2P-01", "Vendor approval before activation", "Raj", "Malhotra"),
    ("P2P-02", "Bank changes confirmed by callback", "Lucy", "Brennan"),
    ("P2P-03", "Purchase orders within authority limits", "Helen", "Garside"),
    ("P2P-04", "Three-way matching", "Lucy", "Brennan"),
    ("P2P-05", "Weekly duplicate-payment review", "Lucy", "Brennan"),
    ("P2P-06", "Two signatories for payment runs", "Helen", "Garside"),
    ("INV-01", "Monthly cycle counts", "Kwame", "Asante"),
    ("INV-02", "Approval for stock adjustments above $1,000", "Kwame", "Asante"),
    ("ITGC-01", "Quarterly access reviews", "Sofia", "Lindqvist"),
    ("ITGC-02", "Leaver access removed within two business days", "Sofia", "Lindqvist"),
    ("ITGC-03", "No user can both create vendors and approve payments", "Sofia", "Lindqvist"),
]


def _plant_duplicate(rows):
    prev = rows[PLANT_INDEX - 1]
    return {
        "subject": prev["subject"],
        "amount_usd": prev["amount_usd"],
        "date": prev["date"],
        "note": "Same vendor, amount and date as the row before",
    }


# control code -> (problem identifier, function returning the changed fields)
PLANTS = {
    "P2P-02": (
        "bank_change_without_callback",
        lambda rows: {
            "subject": "Harbor Freight Components Ltd (bank details)",
            "note": "Remittance account changed by email request; no callback to a known number recorded",
        },
    ),
    "P2P-04": (
        "invoice_without_goods_receipt",
        lambda rows: {"note": "Invoice matched to PO; no goods receipt on file"},
    ),
    "P2P-05": ("duplicate_payment", _plant_duplicate),
    "P2P-06": (
        "single_signatory_payment_run",
        lambda rows: {
            "approver": "Helen Garside",
            "note": "Payment run released with one signatory; second signature field empty",
        },
    ),
    "INV-02": (
        "adjustment_over_limit_unapproved",
        lambda rows: {
            "amount_usd": "4820.00",
            "approver": "",
            "note": "Stock adjustment above $1,000 with no approval recorded",
        },
    ),
    "ITGC-02": (
        "leaver_access_active",
        lambda rows: {"note": "Account still active 9 business days after last working day"},
    ),
    "ITGC-03": (
        "vendor_create_and_approve_same_user",
        lambda rows: {
            "preparer": "Sofia Lindqvist",
            "approver": "Sofia Lindqvist",
            "note": "Vendor created and payment approved by the same user",
        },
    ),
}


@dataclass(frozen=True)
class UserSpec:
    email: str
    first_name: str
    last_name: str
    role: str


@dataclass(frozen=True)
class ControlSpec:
    id: uuid.UUID
    code: str
    title: str
    owner_email: str


@dataclass(frozen=True)
class EvidenceSpec:
    id: uuid.UUID
    control_code: str
    uploader_email: str
    original_filename: str
    storage_name: str
    content: bytes
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class OrganizationSpec:
    id: uuid.UUID
    slug: str
    name: str
    project_id: uuid.UUID
    project_name: str
    users: tuple
    controls: tuple
    evidence: tuple


@dataclass(frozen=True)
class SeedPlan:
    seed: int
    organizations: tuple
    answer_key: tuple


def _uid(*parts: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, ":".join(parts))


def _email(first: str, last: str, domain: str) -> str:
    return f"{first}.{last}@{domain}".lower()


def _evidence_rows(code: str, fake: Faker, staff: list[str]) -> list[dict]:
    rows = []
    for i in range(ROWS_PER_CONTROL):
        rows.append({
            "record_id": f"{code}-{i + 1:03d}",
            "date": fake.date_between(start_date=AUDIT_START, end_date=AUDIT_END).isoformat(),
            "subject": fake.company(),
            "amount_usd": f"{fake.pyfloat(min_value=120, max_value=18000, right_digits=2):.2f}",
            "preparer": fake.random_element(staff),
            "approver": fake.random_element(staff),
            "note": "",
        })
    if code in PLANTS:
        _, change = PLANTS[code]
        rows[PLANT_INDEX].update(change(rows))
    return rows


def _to_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _build_org(fake, *, slug, name, domain, project_name, people, controls) -> OrganizationSpec:
    users = tuple(UserSpec(_email(first, last, domain), first, last, role)
                  for first, last, role in people)
    email_by_name = {(u.first_name, u.last_name): u.email for u in users}
    staff = [f"{u.first_name} {u.last_name}" for u in users]

    control_specs, evidence_specs = [], []
    for code, title, owner_first, owner_last in controls:
        owner_email = email_by_name[(owner_first, owner_last)]
        control_specs.append(ControlSpec(_uid("control", slug, code), code, title, owner_email))

        rows = _evidence_rows(code, fake, staff)
        content = _to_csv(rows)
        evidence_specs.append(EvidenceSpec(
            id=_uid("evidence", slug, code),
            control_code=code,
            uploader_email=owner_email,
            original_filename=f"{code.lower()}_fy2026_evidence.csv",
            storage_name=f"{slug}/{code}.csv",
            content=content,
            sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content),
        ))

    return OrganizationSpec(
        id=_uid("organization", slug),
        slug=slug,
        name=name,
        project_id=_uid("project", slug),
        project_name=project_name,
        users=users,
        controls=tuple(control_specs),
        evidence=tuple(evidence_specs),
    )


def build_plan(seed: int = DEFAULT_SEED) -> SeedPlan:
    fake = Faker("en_US")
    fake.seed_instance(seed)

    kestrel = _build_org(
        fake,
        slug=KESTREL_SLUG,
        name=KESTREL_NAME,
        domain=KESTREL_DOMAIN,
        project_name=KESTREL_PROJECT,
        people=KESTREL_PEOPLE,
        controls=KESTREL_CONTROLS,
    )

    bh_people = [
        (fake.first_name(), fake.last_name(), "admin"),
        (fake.first_name(), fake.last_name(), "business_user"),
    ]
    blue_heron = _build_org(
        fake,
        slug=BLUE_HERON_SLUG,
        name=BLUE_HERON_NAME,
        domain=BLUE_HERON_DOMAIN,
        project_name=BLUE_HERON_PROJECT,
        people=bh_people,
        controls=[("BH-AP-01", "Vendor master changes approved by a second person",
                   bh_people[0][0], bh_people[0][1])],
    )

    answer_key = tuple(
        {"control": code, "record_id": f"{code}-{PLANT_INDEX + 1:03d}", "problem": problem}
        for code, (problem, _) in PLANTS.items()
    )
    return SeedPlan(seed=seed, organizations=(kestrel, blue_heron), answer_key=answer_key)
