from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def qty(value):
    """
    Format a quantity/weight Decimal without unnecessary trailing zeros and
    without locale grouping/decimal commas:

        10.000 -> 10
        1.000  -> 1
        0.500  -> 0.5
        1.250  -> 1.25

    The numeric value is never rounded or changed; only the string form is
    simplified. Non-numeric values are returned unchanged.
    """

    if value is None:
        return ""

    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return value

    if number == number.to_integral_value():
        return str(number.to_integral_value())

    return format(number.normalize(), "f")