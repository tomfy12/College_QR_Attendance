from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def inr(value):
    if value is None or value == "":
        return "₹0"
    amount = Decimal(value).quantize(Decimal("0.01"))
    sign = "-" if amount < 0 else ""
    whole, dec = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        last_three = whole[-3:]
        rest = whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        whole_fmt = ",".join(reversed(groups)) + "," + last_three
    else:
        whole_fmt = whole
    return f"{sign}₹{whole_fmt}" if dec == "00" else f"{sign}₹{whole_fmt}.{dec}"
