from decimal import ROUND_HALF_UP, Decimal

from invoice_checker.models import LineItem

CENT = Decimal("0.01")
TAX_RATE = Decimal("0.0825")


def round_money(amount: Decimal) -> Decimal:
    """Round an amount to cents, with halves rounded up (0.125 -> 0.13)."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_totals(items: list[LineItem]) -> tuple[Decimal, Decimal, Decimal]:
    """Return (subtotal, tax, total) for a list of invoice line items."""
    subtotal = round_money(sum((item.line_total for item in items), Decimal("0")))
    tax = round_money(subtotal * TAX_RATE)
    total = round_money(subtotal + tax)
    return subtotal, tax, total
