import re


def normalize_phone(text: str, country_code: str = "254") -> str:
    """'+254 700 000 000', '0700000000' and '254700000000' are all '254700000000', so a customer is recognised however it was typed."""
    digits = re.sub(r"\D", "", text or "")
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = country_code + digits[1:]
    return digits
