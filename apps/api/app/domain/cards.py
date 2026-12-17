"""Card numbers must never be stored. Keep the last four digits at most."""

import re

# Groups as printed on cards, or any long run of digits. The checksum is not used: a number with
# one digit misread would fail it and still give most of the card away.
_CARD = re.compile(
    r"(?:\d{4}[ -]){3}\d+"  # 4111 1111 1111 1111
    r"|\d{4}[ -]\d{6}[ -]\d{4,}"  # 3782 822463 10005
    r"|\d{13,}"
)


def mask_card_numbers(text: str) -> str:
    return _CARD.sub(lambda found: f"•••• {re.sub(r'\D', '', found[0])[-4:]}", text)
