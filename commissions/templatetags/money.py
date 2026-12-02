from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import template

register = template.Library()

_CENTS = Decimal("0.01")


@register.filter
def money(value):
    """
    Format a monetary value with exactly two decimal places (dot separator),
    independent of the active locale. Returns the original value unchanged when
    it is not a valid number.
    """

    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return value

    return format(amount.quantize(_CENTS, rounding=ROUND_HALF_UP), "f")