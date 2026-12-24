"""Exact currency conversion; all persisted and calculated amounts are paise."""

from decimal import Decimal, InvalidOperation


def rupees_to_paise(amount: str | int | Decimal) -> int:
    """Accept exact nonnegative rupees with at most two decimal places."""
    if isinstance(amount, (bool, float)):
        raise ValueError("Use an integer, decimal string, or Decimal for rupees")
    try:
        value = Decimal(amount)
        if not value.is_finite() or value < 0:
            raise ValueError("Money must be finite and nonnegative")
        paise = value * 100
        if paise != paise.to_integral_value():
            raise ValueError("Rupees cannot contain fractions of a paise")
        return int(paise)
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Invalid rupee amount") from exc


def paise_to_rupees(amount: int) -> Decimal:
    if type(amount) is not int or amount < 0:
        raise ValueError("Paise must be a nonnegative integer")
    return Decimal(amount) / 100


def format_rupees(amount: int) -> str:
    return f"₹{paise_to_rupees(amount):.2f}"
