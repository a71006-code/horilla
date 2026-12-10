from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import template

register = template.Library()


def _to_decimal(value):
    if value in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def format_accounting(value, symbol=""):
    """Format numeric value in US accounting style: $25,000.00 / ($1,234.56) / $0.00."""
    dec = _to_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if dec == Decimal("0.00"):
        return f"{symbol}0.00"
    formatted = f"{abs(dec):,.2f}"
    if dec < 0:
        return f"({symbol}{formatted})"
    return f"{symbol}{formatted}"


@register.filter(name="acct_currency")
def acct_currency(value, symbol="$"):
    return format_accounting(value, symbol=symbol or "$")


@register.filter(name="acct_number")
def acct_number(value):
    return format_accounting(value, symbol="")


@register.filter(name="acct_int")
def acct_int(value):
    try:
        return f"{int(round(float(value or 0))):,}"
    except (ValueError, TypeError):
        return "0"


@register.filter(name="paid_amount")
def paid_amount(installment):
    paid = [
        deduction.amount for deduction in installment if deduction.installment_payslip()
    ]

    return sum(paid)


@register.filter(name="balance_amount")
def balance_amount(amount, installment):
    balance = amount - paid_amount(installment)
    return balance
