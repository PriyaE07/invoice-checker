from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")

# Differences smaller than this are treated as rounding, not errors.
# Shared by the generator (planted errors are always at least this big)
# and the checker (smaller differences are not flagged).
MATH_TOLERANCE = Decimal("1.00")


def round_money(amount: Decimal) -> Decimal:
    """Round an amount to cents, with halves rounded up (0.125 -> 0.13)."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)
