from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def round_money(amount: Decimal) -> Decimal:
    """Round an amount to cents, with halves rounded up (0.125 -> 0.13)."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)
