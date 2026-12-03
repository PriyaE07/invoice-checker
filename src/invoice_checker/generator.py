import json
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from faker import Faker
from pydantic import BaseModel

from invoice_checker.models import (
    AnswerKeyEntry,
    ErrorType,
    Invoice,
    InvoiceRecord,
    LineItem,
    POLine,
    PurchaseOrder,
    Vendor,
)
from invoice_checker.money import MATH_TOLERANCE, round_money

SEED = 42
VENDOR_COUNT = 10
PO_COUNT = 60

# Errors planted by changing a clean invoice, in the order they are applied.
# bad_math must come last: the others recalculate totals and would undo it.
PLANTED_ERRORS: list[ErrorType] = [
    "overcharge",
    "overbilling",
    "bank_details_changed",
    "missing_po",
    "bad_math",
]
ALL_ERRORS: list[ErrorType] = [*PLANTED_ERRORS, "duplicate"]

# 3 single-error invoices per type, plus these pairs (each type twice),
# plus 5 duplicates: every error type appears exactly 5 times.
SINGLE_ERROR_REPEATS = 3
ERROR_PAIRS: list[list[ErrorType]] = [
    ["overcharge", "bank_details_changed"],
    ["overbilling", "missing_po"],
    ["overcharge", "bad_math"],
    ["overbilling", "bank_details_changed"],
    ["missing_po", "bad_math"],
]
SAME_NUMBER_DUPLICATES = 2
NEW_NUMBER_DUPLICATES = 3
SAMPLE_CLEAN_COUNT = 2
ORDER_START = date(2026, 8, 1)
ORDER_END = date(2026, 10, 31)
PAYMENT_TERMS = ["Net 30", "Net 15", "Due on receipt"]
TAX_RATE = Decimal("0.0825")
CATALOG = {
    "Office supplies": {
        "Printer paper, case of 10 reams": Decimal("54.99"),
        "Black toner cartridge": Decimal("89.00"),
        "Ballpoint pens, box of 50": Decimal("12.50"),
        "Sticky notes, pack of 24": Decimal("18.75"),
        "File folders, box of 100": Decimal("21.00"),
    },
    "IT equipment": {
        "Laptop, 14 inch": Decimal("1149.00"),
        "Monitor, 27 inch": Decimal("279.99"),
        "Wireless keyboard": Decimal("49.99"),
        "USB-C docking station": Decimal("189.00"),
        "Ethernet cable, 10 ft": Decimal("8.49"),
    },
    "Medical supplies": {
        "Nitrile gloves, box of 100": Decimal("12.00"),
        "Face masks, box of 50": Decimal("8.00"),
        "Syringes, box of 100": Decimal("24.50"),
        "Gauze pads, pack of 200": Decimal("16.25"),
        "Alcohol prep pads, box of 200": Decimal("6.99"),
    },
    "Cleaning": {
        "Disinfectant spray, case of 12": Decimal("42.00"),
        "Mop heads, pack of 6": Decimal("27.50"),
        "Trash bags, box of 250": Decimal("31.99"),
        "Paper towels, case of 12 rolls": Decimal("38.40"),
        "Hand soap refill, 1 gallon": Decimal("14.95"),
    },
    "Food service": {
        "Coffee beans, 1 kg": Decimal("18.00"),
        "Paper cups, pack of 50": Decimal("6.50"),
        "Bottled water, case of 24": Decimal("5.99"),
        "Sugar packets, box of 1000": Decimal("11.25"),
        "Stir sticks, box of 1000": Decimal("4.75"),
    },
    "Facilities": {
        "LED light bulbs, pack of 12": Decimal("36.00"),
        "HVAC air filter, 20x25": Decimal("15.49"),
        "AA batteries, pack of 48": Decimal("22.99"),
        "Extension cord, 25 ft": Decimal("19.95"),
        "Safety cones, set of 4": Decimal("44.00"),
    },
}


def make_vendor(fake: Faker) -> Vendor:
    return Vendor(
        vendor_name=fake.company(),
        vendor_email=fake.company_email(),
        vendor_phone=fake.phone_number(),
        bank_account_last4=fake.numerify("####"),
        category=fake.random_element(list(CATALOG)),
    )


def make_vendors(fake: Faker, count: int) -> list[Vendor]:
    vendors = []
    for _ in range(count):
        vendors.append(make_vendor(fake))
    return vendors


def make_purchase_order(fake: Faker, vendor: Vendor, po_number: str) -> PurchaseOrder:
    items = CATALOG[vendor.category]
    chosen = fake.random_elements(
        list(items), length=fake.random_int(1, 4), unique=True
    )
    lines = [
        POLine(
            description=name,
            quantity_ordered=fake.random_int(1, 50),
            unit_price=items[name],
        )
        for name in chosen
    ]
    return PurchaseOrder(
        po_number=po_number,
        vendor_name=vendor.vendor_name,
        order_date=fake.date_between(start_date=ORDER_START, end_date=ORDER_END),
        lines=lines,
    )


def make_purchase_orders(
    fake: Faker, vendors: list[Vendor], count: int
) -> list[PurchaseOrder]:
    orders = []
    for i in range(count):
        vendor = fake.random_element(vendors)
        orders.append(make_purchase_order(fake, vendor, f"PO-{1001 + i}"))
    return orders


def make_line_item(po_line: POLine) -> LineItem:
    return LineItem(
        description=po_line.description,
        quantity=po_line.quantity_ordered,
        unit_price=po_line.unit_price,
        line_total=round_money(po_line.quantity_ordered * po_line.unit_price),
    )


def make_invoice_line_items(po: PurchaseOrder) -> list[LineItem]:
    return [make_line_item(po_line) for po_line in po.lines]


def calculate_totals(items: list[LineItem]) -> tuple[Decimal, Decimal, Decimal]:
    """Return (subtotal, tax, total) for a list of invoice line items."""
    subtotal = round_money(sum((item.line_total for item in items), Decimal("0")))
    tax = round_money(subtotal * TAX_RATE)
    total = round_money(subtotal + tax)
    return subtotal, tax, total


def make_invoice_date(fake: Faker, order_date: date) -> date:
    days_after_order = fake.random_int(1, 14)
    return order_date + timedelta(days=days_after_order)


def make_invoice(
    fake: Faker, po: PurchaseOrder, vendor: Vendor, invoice_number: str
) -> Invoice:
    if vendor.vendor_name != po.vendor_name:
        raise ValueError(
            f"{po.po_number} belongs to {po.vendor_name!r}, not {vendor.vendor_name!r}"
        )
    line_items = make_invoice_line_items(po)
    subtotal, tax, total = calculate_totals(line_items)
    return Invoice(
        invoice_number=invoice_number,
        vendor_name=po.vendor_name,
        po_number=po.po_number,
        invoice_date=make_invoice_date(fake, po.order_date),
        payment_terms=fake.random_element(PAYMENT_TERMS),
        line_items=line_items,
        subtotal=subtotal,
        tax=tax,
        total=total,
        currency=po.currency,
        bank_account_last4=vendor.bank_account_last4,
    )


def make_invoices(
    fake: Faker, orders: list[PurchaseOrder], vendors: list[Vendor]
) -> list[Invoice]:
    vendors_by_name = {vendor.vendor_name: vendor for vendor in vendors}
    invoices = []
    for i, po in enumerate(orders):
        vendor = vendors_by_name[po.vendor_name]
        invoices.append(make_invoice(fake, po, vendor, f"INV-{5001 + i}"))
    return invoices


# --- Planting errors -------------------------------------------------------
# Each planter takes a clean invoice and returns (broken copy, details).
# The original is never changed: model_copy makes a new Invoice.


def reprice_line(line: LineItem, quantity: int, unit_price: Decimal) -> LineItem:
    return LineItem(
        description=line.description,
        quantity=quantity,
        unit_price=unit_price,
        line_total=round_money(quantity * unit_price),
    )


def replace_line(invoice: Invoice, index: int, new_line: LineItem) -> Invoice:
    """Copy the invoice with one line swapped and all totals recalculated."""
    line_items = list(invoice.line_items)
    line_items[index] = new_line
    subtotal, tax, total = calculate_totals(line_items)
    return invoice.model_copy(
        update={
            "line_items": line_items,
            "subtotal": subtotal,
            "tax": tax,
            "total": total,
        }
    )


def pick_line_index(fake: Faker, invoice: Invoice) -> int:
    return fake.random_int(0, len(invoice.line_items) - 1)


def plant_overcharge(fake: Faker, invoice: Invoice) -> tuple[Invoice, str]:
    index = pick_line_index(fake, invoice)
    line = invoice.line_items[index]
    percent = fake.random_int(5, 25)
    new_price = round_money(line.unit_price * (100 + percent) / 100)
    broken = replace_line(invoice, index, reprice_line(line, line.quantity, new_price))
    details = (
        f"Overcharge: '{line.description}' billed at {new_price} each, "
        f"but the PO price is {line.unit_price} (+{percent}%)."
    )
    return broken, details


def plant_overbilling(fake: Faker, invoice: Invoice) -> tuple[Invoice, str]:
    index = pick_line_index(fake, invoice)
    line = invoice.line_items[index]
    new_quantity = line.quantity + fake.random_int(1, 10)
    broken = replace_line(
        invoice, index, reprice_line(line, new_quantity, line.unit_price)
    )
    details = (
        f"Overbilling: '{line.description}' billed for {new_quantity} units, "
        f"but the PO ordered {line.quantity}."
    )
    return broken, details


def plant_bad_math(fake: Faker, invoice: Invoice) -> tuple[Invoice, str]:
    min_cents = int(MATH_TOLERANCE * 100)  # never smaller than the tolerance
    cents = fake.random_int(min_cents, 5000) * fake.random_element([1, -1])
    wrong_total = round_money(invoice.total + Decimal(cents) / 100)
    broken = invoice.model_copy(update={"total": wrong_total})
    details = (
        f"Bad math: total shows {wrong_total}, but subtotal {invoice.subtotal} "
        f"+ tax {invoice.tax} = {invoice.total}."
    )
    return broken, details


def plant_bank_details_changed(fake: Faker, invoice: Invoice) -> tuple[Invoice, str]:
    saved_digits = invoice.bank_account_last4
    new_digits = saved_digits
    while new_digits == saved_digits:
        new_digits = fake.numerify("####")
    broken = invoice.model_copy(update={"bank_account_last4": new_digits})
    details = (
        f"Bank details changed: invoice asks for payment to account ending "
        f"{new_digits}, but the vendor record has {saved_digits}."
    )
    return broken, details


def plant_missing_po(fake: Faker, invoice: Invoice) -> tuple[Invoice, str]:
    broken = invoice.model_copy(update={"po_number": None})
    details = f"Missing PO: the PO number ({invoice.po_number}) was removed."
    return broken, details


PLANTERS: dict[ErrorType, Callable[[Faker, Invoice], tuple[Invoice, str]]] = {
    "overcharge": plant_overcharge,
    "overbilling": plant_overbilling,
    "bad_math": plant_bad_math,
    "bank_details_changed": plant_bank_details_changed,
    "missing_po": plant_missing_po,
}


def plant_errors(
    fake: Faker, invoice: Invoice, errors: list[ErrorType]
) -> tuple[Invoice, str]:
    """Apply each error in PLANTED_ERRORS order, so bad_math always comes last."""
    all_details = []
    for error in PLANTED_ERRORS:
        if error in errors:
            invoice, details = PLANTERS[error](fake, invoice)
            all_details.append(details)
    return invoice, " ".join(all_details)


def make_duplicate(
    invoice: Invoice, original_id: str, new_number: str | None
) -> tuple[Invoice, str]:
    if new_number is None:
        duplicate = invoice.model_copy(deep=True)
        details = (
            f"Duplicate: exact copy of {original_id} "
            f"({invoice.invoice_number}), same invoice number."
        )
    else:
        duplicate = invoice.model_copy(update={"invoice_number": new_number}, deep=True)
        details = (
            f"Duplicate: copy of {original_id} ({invoice.invoice_number}) "
            f"sent again under a new number, {new_number}."
        )
    return duplicate, details


# --- Building the dataset --------------------------------------------------


def make_error_plans() -> list[list[ErrorType]]:
    singles = [[error] for error in PLANTED_ERRORS for _ in range(SINGLE_ERROR_REPEATS)]
    return singles + ERROR_PAIRS


class Dataset:
    """Invoices and their answer key, kept in the same order.

    sources[i] is the position of the clean invoice (and its PO) that
    record i was made from.
    """

    def __init__(self) -> None:
        self.records: list[InvoiceRecord] = []
        self.answer_key: list[AnswerKeyEntry] = []
        self.sources: list[int] = []

    def add(
        self, invoice: Invoice, errors: list[ErrorType], details: str, source: int
    ) -> None:
        invoice_id = f"DOC-{len(self.records) + 1:03d}"
        self.records.append(InvoiceRecord(invoice_id=invoice_id, invoice=invoice))
        self.answer_key.append(
            AnswerKeyEntry(
                invoice_id=invoice_id,
                invoice_number=invoice.invoice_number,
                errors=errors,
                details=details,
            )
        )
        self.sources.append(source)


def add_base_invoices(fake: Faker, dataset: Dataset, invoices: list[Invoice]) -> None:
    """Add every clean invoice, planting errors in randomly chosen ones."""
    plans = make_error_plans()
    positions = fake.random_sample(list(range(len(invoices))), length=len(plans))
    plan_at = dict(zip(positions, plans, strict=True))
    for position, clean in enumerate(invoices):
        errors = plan_at.get(position, [])
        invoice, details = plant_errors(fake, clean, errors)
        if not errors:
            details = f"Clean: matches {clean.po_number}."
        dataset.add(invoice, errors, details, source=position)


def add_duplicates(fake: Faker, dataset: Dataset, invoices: list[Invoice]) -> None:
    """Resend some clean invoices: the first few keep their number."""
    clean_positions = [
        i for i, entry in enumerate(dataset.answer_key) if not entry.errors
    ]
    count = SAME_NUMBER_DUPLICATES + NEW_NUMBER_DUPLICATES
    originals = fake.random_sample(clean_positions, length=count)
    for n, position in enumerate(originals):
        if n < SAME_NUMBER_DUPLICATES:
            new_number = None
        else:
            new_number = f"INV-{5001 + len(invoices) + n - SAME_NUMBER_DUPLICATES}"
        original_id = dataset.records[position].invoice_id
        duplicate, details = make_duplicate(invoices[position], original_id, new_number)
        dataset.add(duplicate, ["duplicate"], details, source=position)


def build_dataset(fake: Faker, invoices: list[Invoice]) -> Dataset:
    dataset = Dataset()
    add_base_invoices(fake, dataset, invoices)
    add_duplicates(fake, dataset, invoices)
    return dataset


# --- Saving ----------------------------------------------------------------


def save_json(items: list[BaseModel], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = [item.model_dump(mode="json") for item in items]
    path.write_text(json.dumps(data, indent=2))


def choose_sample(dataset: Dataset) -> list[int]:
    """A few clean invoices, one of each error type, and every original
    that a chosen duplicate copies."""
    key = dataset.answer_key
    chosen = [i for i, entry in enumerate(key) if not entry.errors][:SAMPLE_CLEAN_COUNT]
    for error in ALL_ERRORS:
        chosen.append(next(i for i, entry in enumerate(key) if error in entry.errors))
    chosen += [dataset.sources[i] for i in chosen]
    return sorted(set(chosen))


def save_dataset(
    folder: Path,
    vendors: list[Vendor],
    orders: list[PurchaseOrder],
    dataset: Dataset,
    chosen: list[int],
) -> None:
    po_positions = sorted({dataset.sources[i] for i in chosen})
    save_json(vendors, folder / "vendors.json")
    save_json([orders[i] for i in po_positions], folder / "purchase_orders.json")
    save_json([dataset.records[i] for i in chosen], folder / "invoices.json")
    save_json([dataset.answer_key[i] for i in chosen], folder / "answer_key.json")


def print_summary(dataset: Dataset) -> None:
    key = dataset.answer_key
    clean = sum(1 for entry in key if not entry.errors)
    two_errors = sum(1 for entry in key if len(entry.errors) == 2)
    print(f"Invoices: {len(key)}  clean: {clean}  with two errors: {two_errors}")
    for error in ALL_ERRORS:
        count = sum(1 for entry in key if error in entry.errors)
        print(f"  {error:<22}{count}")


def main() -> None:
    Faker.seed(SEED)
    fake = Faker()
    vendors = make_vendors(fake, VENDOR_COUNT)
    orders = make_purchase_orders(fake, vendors, PO_COUNT)
    invoices = make_invoices(fake, orders, vendors)
    dataset = build_dataset(fake, invoices)

    everything = list(range(len(dataset.records)))
    save_dataset(Path("data/generated"), vendors, orders, dataset, everything)
    sample = choose_sample(dataset)
    save_dataset(Path("data/sample"), vendors, orders, dataset, sample)

    print_summary(dataset)
    print(f"Saved all to data/generated/ and {len(sample)} invoices to data/sample/")
