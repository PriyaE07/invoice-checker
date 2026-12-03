"""Rule-based checks for one invoice.

Every check returns a list of Findings: empty when nothing is wrong.
Checks never raise on a bad invoice; flagging it is their whole job.
"""

from decimal import Decimal

from invoice_checker.models import Finding, Invoice, POLine, PurchaseOrder, Vendor
from invoice_checker.money import MATH_TOLERANCE, round_money


def is_off(stated: Decimal, calculated: Decimal) -> bool:
    """True when two amounts differ by more than rounding can explain."""
    return abs(stated - calculated) >= MATH_TOLERANCE


def check_math(invoice: Invoice) -> list[Finding]:
    findings = []
    for line in invoice.line_items:
        expected = round_money(line.quantity * line.unit_price)
        if is_off(line.line_total, expected):
            findings.append(
                Finding(
                    error_type="bad_math",
                    details=(
                        f"'{line.description}': {line.quantity} x "
                        f"{line.unit_price} = {expected}, but the line "
                        f"total shows {line.line_total}."
                    ),
                )
            )

    lines_sum = sum((line.line_total for line in invoice.line_items), Decimal("0"))
    if invoice.subtotal is not None and is_off(invoice.subtotal, lines_sum):
        findings.append(
            Finding(
                error_type="bad_math",
                details=(
                    f"Line totals add up to {lines_sum}, but the subtotal "
                    f"shows {invoice.subtotal}."
                ),
            )
        )

    subtotal = invoice.subtotal if invoice.subtotal is not None else lines_sum
    tax = invoice.tax if invoice.tax is not None else Decimal("0")
    expected_total = subtotal + tax
    if is_off(invoice.total, expected_total):
        findings.append(
            Finding(
                error_type="bad_math",
                details=(
                    f"Subtotal {subtotal} + tax {tax} = {expected_total}, "
                    f"but the total shows {invoice.total}."
                ),
            )
        )
    return findings


def po_lines_by_description(po: PurchaseOrder) -> dict[str, POLine]:
    return {po_line.description: po_line for po_line in po.lines}


def check_prices(invoice: Invoice, po: PurchaseOrder) -> list[Finding]:
    po_lines = po_lines_by_description(po)
    findings = []
    for line in invoice.line_items:
        po_line = po_lines.get(line.description)
        if po_line is not None and line.unit_price > po_line.unit_price:
            findings.append(
                Finding(
                    error_type="overcharge",
                    details=(
                        f"'{line.description}' is billed at {line.unit_price} "
                        f"each, but {po.po_number} agreed {po_line.unit_price}."
                    ),
                )
            )
    return findings


def check_quantities(invoice: Invoice, po: PurchaseOrder) -> list[Finding]:
    po_lines = po_lines_by_description(po)
    findings = []
    for line in invoice.line_items:
        po_line = po_lines.get(line.description)
        if po_line is None:
            continue
        open_quantity = po_line.quantity_ordered - po_line.quantity_billed
        if line.quantity > open_quantity:
            findings.append(
                Finding(
                    error_type="overbilling",
                    details=(
                        f"'{line.description}': billed for {line.quantity}, "
                        f"but only {open_quantity} still open on {po.po_number} "
                        f"(ordered {po_line.quantity_ordered}, already billed "
                        f"{po_line.quantity_billed})."
                    ),
                )
            )
    return findings


def check_bank_details(invoice: Invoice, vendor: Vendor) -> list[Finding]:
    if invoice.bank_account_last4 is None:
        return []
    if invoice.bank_account_last4 == vendor.bank_account_last4:
        return []
    return [
        Finding(
            error_type="bank_details_changed",
            details=(
                f"Invoice asks for payment to account ending "
                f"{invoice.bank_account_last4}, but {vendor.vendor_name}'s "
                f"saved account ends {vendor.bank_account_last4}. Verify by "
                f"phone using the number on file before paying."
            ),
        )
    ]


def check_po_number(invoice: Invoice) -> list[Finding]:
    if invoice.po_number:
        return []
    return [
        Finding(
            error_type="missing_po",
            details=(
                "The invoice has no PO number, so it cannot be matched to an order."
            ),
        )
    ]


def is_duplicate(invoice: Invoice, earlier: Invoice) -> bool:
    if invoice.vendor_name != earlier.vendor_name:
        return False
    if invoice.invoice_number == earlier.invoice_number:
        return True
    both_have_po = invoice.po_number and earlier.po_number
    if both_have_po and invoice.po_number != earlier.po_number:
        return False
    return (
        invoice.total == earlier.total and invoice.invoice_date == earlier.invoice_date
    )


def check_duplicates(
    invoice: Invoice, earlier_invoices: list[Invoice]
) -> list[Finding]:
    for earlier in earlier_invoices:
        if is_duplicate(invoice, earlier):
            return [
                Finding(
                    error_type="duplicate",
                    details=(
                        f"Possible duplicate of {earlier.invoice_number} from "
                        f"{earlier.vendor_name}, dated {earlier.invoice_date}, "
                        f"total {earlier.total}."
                    ),
                )
            ]
    return []


def run_all_checks(
    invoice: Invoice,
    orders_by_number: dict[str, PurchaseOrder],
    vendors_by_name: dict[str, Vendor],
    earlier_invoices: list[Invoice],
) -> list[Finding]:
    findings = []
    findings += check_math(invoice)
    findings += check_po_number(invoice)
    findings += check_duplicates(invoice, earlier_invoices)

    vendor = vendors_by_name.get(invoice.vendor_name)
    if vendor is not None:
        findings += check_bank_details(invoice, vendor)

    po = orders_by_number.get(invoice.po_number) if invoice.po_number else None
    if po is not None:
        findings += check_prices(invoice, po)
        findings += check_quantities(invoice, po)
    return findings
