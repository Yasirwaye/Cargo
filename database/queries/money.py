"""Money is a whole number of minor units (cents) plus a currency. Nothing here ever uses a floating-point number."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import config


def to_minor(text) -> int:
    """'1,500.50' -> 150050. Refuses more than 2 decimals, negatives and anything that is not a number."""
    try:
        value = Decimal(str(text).replace(",", "").strip())
    except InvalidOperation:
        raise ValueError("That is not an amount.") from None
    if value < 0 or value != value.quantize(Decimal("0.01")):
        raise ValueError("An amount cannot be negative and has at most 2 decimals.")
    return int((value * 100).to_integral_value())


def format_money(minor: int, currency: str) -> str:
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(minor), 100)
    return f"{currency} {sign}{whole:,}.{cents:02d}"


def parse_rate(text) -> Decimal:
    try:
        rate = Decimal(str(text).strip())
    except InvalidOperation:
        raise ValueError("That is not an exchange rate.") from None
    if rate <= 0 or rate != rate.quantize(Decimal("0.00000001")):
        raise ValueError("The exchange rate must be above zero, with at most 8 decimals.")
    return rate


def convert(amount_minor: int, rate) -> int:
    """Payment amount -> shipment currency. Rounded half up, once, and the result is STORED so it can never change later."""
    return int((Decimal(amount_minor) * parse_rate(rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def rate_for(payment_currency: str, shipment_currency: str, usd_in_kes) -> str:
    """The stored rate means: units of the SHIPMENT currency per 1 unit of the PAYMENT currency. `usd_in_kes` is what the manager sets each day."""
    if payment_currency == shipment_currency:
        return "1"
    usd_kes = parse_rate(usd_in_kes)
    if payment_currency == "USD" and shipment_currency == "KES":
        return format(usd_kes.normalize(), "f")
    if payment_currency == "KES" and shipment_currency == "USD":
        return format((Decimal(1) / usd_kes).quantize(Decimal("0.00000001")), "f")
    raise ValueError("Only KES and USD are supported.")


def check_currency(currency: str) -> str:
    if currency not in config.CURRENCIES:
        raise ValueError(f"The currency must be one of: {', '.join(config.CURRENCIES)}.")
    return currency
