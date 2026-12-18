"""Bank text with the parts that change from one charge to the next left out.

A confirmed charge teaches its text to its vendor. Compared exactly, "PDL4662 HOLDINGS" teaches
nothing about "PDL4663 HOLDINGS". Cleaned, both are "holdings". The owner's rules of 18 December
2026: leave out reference numbers, generic words, city names and two-letter country codes, and
keep the result only if at least four letters that identify the vendor remain.
"""

import re

from app.domain.vendors import clean_name

ENOUGH_LETTERS = 4

# How a payment was made, not who was paid.
_GENERIC = frozenset(
    {"atm", "card", "cards", "pos", "purchase", "purchases", "payment", "payments", "pmt"}
    | {"transfer", "trf", "ibft", "ift", "debit", "credit", "cr", "dr", "online", "ecom"}
    | {"intl", "international", "ref", "txn", "trx", "transaction", "withdrawal", "cash"}
    | {"visa", "mastercard", "paypak", "unionpay", "contactless", "www", "com", "net", "org"}
    | {"subscription", "subscriptions", "order", "usage", "monthly", "recurring", "autopay"}
    | {"bill", "billing", "fee", "charge", "charges", "the", "and", "of"}
)

# Cities a statement may print after the shop's name, for the places this product starts in.
_CITIES = frozenset(
    {"karachi", "khi", "lahore", "lhr", "lhe", "islamabad", "isb", "rawalpindi", "rwp"}
    | {"peshawar", "quetta", "multan", "faisalabad", "hyderabad", "sialkot", "gujranwala"}
    | {"singapore", "dubai", "sharjah", "abudhabi", "riyadh", "jeddah", "doha", "london"}
    | {"dublin", "amsterdam", "berlin", "paris", "toronto", "seattle", "sydney", "nyc", "sf"}
    | {"delhi", "mumbai", "bangalore", "bengaluru"}
)
_TWO_WORD_CITIES = ("new york", "san francisco", "los angeles", "abu dhabi", "hong kong")


def cleaned(text: str) -> str | None:
    """The words that identify the vendor, or None when too little is left to mean anything."""
    plain = f" {clean_name(text)} "
    for city in _TWO_WORD_CITIES:
        plain = plain.replace(f" {city} ", " ")
    words = [
        word
        for word in plain.split()
        if not re.search(r"\d", word)  # a reference number
        and word not in _GENERIC
        and word not in _CITIES
        and len(word) != 2  # a country code
    ]
    letters = sum(char.isalpha() for word in words for char in word)
    return " ".join(words) if letters >= ENOUGH_LETTERS else None
