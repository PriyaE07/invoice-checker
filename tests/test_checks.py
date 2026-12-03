from datetime import date
from decimal import Decimal

from invoice_checker.checks import (
    check_bank_details,
    check_duplicates,
    check_math,
    check_po_number,
    check_prices,
    check_quantities,
    run_all_checks,
)
from invoice_checker.models import Invoice, LineItem, POLine, PurchaseOrder, Vendor

# --- Small hand-written test data ------------------------------------------
# One vendor, one PO for 10 gloves at 12.00 and 5 masks at 8.00,
# and a clean invoice that bills exactly that.


def make_vendor() -> Vendor:
    return Vendor(
        vendor_name="Acme Medical",
        vendor_email="billing@acme.example",
        bank_account_last4="1234",
        vendor_phone="555-0100",
        category="Medical supplies",
    )


def make_po(gloves_already_billed: int = 0) -> PurchaseOrder:
    return PurchaseOrder(
        po_number="PO-1",
        vendor_name="Acme Medical",
        order_date=date(2026, 9, 1),
        lines=[
            POLine(
                description="Nitrile gloves",
                quantity_ordered=10,
                unit_price=Decimal("12.00"),
                quantity_billed=gloves_already_billed,
            ),
            POLine(
                description="Face masks",
                quantity_ordered=5,
                unit_price=Decimal("8.00"),
            ),
        ],
    )


def make_line(description: str, quantity: int, unit_price: str) -> LineItem:
    price = Decimal(unit_price)
    return LineItem(
        description=description,
        quantity=quantity,
        unit_price=price,
        line_total=quantity * price,
    )


def make_invoice(**changes: object) -> Invoice:
    """A clean invoice for PO-1. Pass field=value to change one thing."""
    invoice = Invoice(
        invoice_number="INV-1",
        vendor_name="Acme Medical",
        invoice_date=date(2026, 9, 10),
        po_number="PO-1",
        line_items=[
            make_line("Nitrile gloves", 10, "12.00"),  # 120.00
            make_line("Face masks", 5, "8.00"),  # 40.00
        ],
        subtotal=Decimal("160.00"),
        tax=Decimal("13.20"),
        total=Decimal("173.20"),
        bank_account_last4="1234",
    )
    return invoice.model_copy(update=changes)


def error_types(findings: list) -> list[str]:
    return [finding.error_type for finding in findings]


# --- check_math ------------------------------------------------------------


def test_math_clean_invoice_has_no_findings():
    assert check_math(make_invoice()) == []


def test_math_wrong_total_is_flagged():
    findings = check_math(make_invoice(total=Decimal("180.00")))
    assert error_types(findings) == ["bad_math"]


def test_math_difference_of_exactly_tolerance_is_flagged():
    findings = check_math(make_invoice(total=Decimal("174.20")))  # off by 1.00
    assert error_types(findings) == ["bad_math"]


def test_math_difference_just_under_tolerance_is_not_flagged():
    findings = check_math(make_invoice(total=Decimal("174.19")))  # off by 0.99
    assert findings == []


def test_math_does_not_assume_a_tax_rate():
    # 5% tax instead of 8.25%: the numbers still add up, so it is not an error.
    invoice = make_invoice(tax=Decimal("8.00"), total=Decimal("168.00"))
    assert check_math(invoice) == []


# --- check_prices ----------------------------------------------------------


def test_prices_matching_po_have_no_findings():
    assert check_prices(make_invoice(), make_po()) == []


def test_price_above_po_is_flagged():
    lines = [
        make_line("Nitrile gloves", 10, "13.50"),
        make_line("Face masks", 5, "8.00"),
    ]
    findings = check_prices(make_invoice(line_items=lines), make_po())
    assert error_types(findings) == ["overcharge"]


# --- check_quantities ------------------------------------------------------


def test_quantities_within_po_have_no_findings():
    assert check_quantities(make_invoice(), make_po()) == []


def test_quantity_above_ordered_is_flagged():
    lines = [
        make_line("Nitrile gloves", 12, "12.00"),
        make_line("Face masks", 5, "8.00"),
    ]
    findings = check_quantities(make_invoice(line_items=lines), make_po())
    assert error_types(findings) == ["overbilling"]


def test_quantity_above_open_quantity_is_flagged():
    # 8 of 10 gloves were already billed, so only 2 are still open.
    lines = [
        make_line("Nitrile gloves", 5, "12.00"),
        make_line("Face masks", 5, "8.00"),
    ]
    findings = check_quantities(make_invoice(line_items=lines), make_po(8))
    assert error_types(findings) == ["overbilling"]


# --- check_bank_details ----------------------------------------------------


def test_matching_bank_details_have_no_findings():
    assert check_bank_details(make_invoice(), make_vendor()) == []


def test_changed_bank_details_are_flagged():
    findings = check_bank_details(
        make_invoice(bank_account_last4="9999"), make_vendor()
    )
    assert error_types(findings) == ["bank_details_changed"]


def test_no_bank_details_on_invoice_is_not_an_error():
    findings = check_bank_details(make_invoice(bank_account_last4=None), make_vendor())
    assert findings == []


# --- check_po_number -------------------------------------------------------


def test_invoice_with_po_number_has_no_findings():
    assert check_po_number(make_invoice()) == []


def test_missing_po_number_is_flagged():
    findings = check_po_number(make_invoice(po_number=None))
    assert error_types(findings) == ["missing_po"]


# --- check_duplicates ------------------------------------------------------


def test_first_copy_is_not_a_duplicate():
    assert check_duplicates(make_invoice(), earlier_invoices=[]) == []


def test_second_copy_with_same_number_is_flagged():
    first = make_invoice()
    findings = check_duplicates(make_invoice(), earlier_invoices=[first])
    assert error_types(findings) == ["duplicate"]


def test_copy_with_new_number_but_same_bill_is_flagged():
    first = make_invoice()
    second = make_invoice(invoice_number="INV-2")  # same vendor, total, date, PO
    findings = check_duplicates(second, earlier_invoices=[first])
    assert error_types(findings) == ["duplicate"]


def test_two_invoices_for_same_po_with_different_amounts_are_not_duplicates():
    # A partial delivery billed in two parts: same PO, different numbers and totals.
    first = make_invoice(total=Decimal("100.00"))
    second = make_invoice(invoice_number="INV-2", total=Decimal("73.20"))
    assert check_duplicates(second, earlier_invoices=[first]) == []


def test_same_invoice_number_from_another_vendor_is_not_a_duplicate():
    first = make_invoice(vendor_name="Other Supplies Co")
    assert check_duplicates(make_invoice(), earlier_invoices=[first]) == []


# --- run_all_checks --------------------------------------------------------


def run(invoice: Invoice, earlier: list[Invoice] | None = None) -> list[str]:
    findings = run_all_checks(
        invoice,
        orders_by_number={"PO-1": make_po()},
        vendors_by_name={"Acme Medical": make_vendor()},
        earlier_invoices=earlier or [],
    )
    return error_types(findings)


def test_run_all_checks_clean_invoice_has_no_findings():
    assert run(make_invoice()) == []


def test_run_all_checks_collects_findings_from_several_checks():
    invoice = make_invoice(bank_account_last4="9999", total=Decimal("200.00"))
    assert sorted(run(invoice)) == ["bad_math", "bank_details_changed"]


def test_run_all_checks_skips_po_checks_when_po_number_is_missing():
    # Overpriced, but with no PO number there is no PO to compare against.
    lines = [
        make_line("Nitrile gloves", 10, "13.50"),
        make_line("Face masks", 5, "8.00"),
    ]
    invoice = make_invoice(
        po_number=None,
        line_items=lines,
        subtotal=Decimal("175.00"),
        total=Decimal("188.20"),
    )
    assert run(invoice) == ["missing_po"]


def test_run_all_checks_skips_po_checks_when_po_is_not_found():
    lines = [
        make_line("Nitrile gloves", 10, "13.50"),
        make_line("Face masks", 5, "8.00"),
    ]
    invoice = make_invoice(
        po_number="PO-999",
        line_items=lines,
        subtotal=Decimal("175.00"),
        total=Decimal("188.20"),
    )
    assert run(invoice) == []
