"""What kind of cost something is, in plain words, guessed from the vendor's name and the text.

Only for grouping on Home ("By type"). Nothing is decided from it. Unknown is "Other".
"""

import re

# The first group whose word appears wins, so the more specific groups come first.
KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("AI tools", ("modelyard", "openai", "anthropic", "api usage", "model", "ai")),
    ("Hosting", ("cloud", "hosting", "server", "aws", "azure", "vercel", "render", "harbor")),
    ("Code hosting", ("codevault", "github", "gitlab", "bitbucket")),
    ("Video calls", ("vidcall", "zoom", "meetline", "webex", "video")),
    ("Design tool", ("pixelbench", "figma", "sketch", "framer", "design")),
    ("SMS", ("textloom", "sms", "message")),
    ("Travel", ("ride", "zipway", "uber", "careem", "taxi", "flight", "airline", "hotel")),
    ("Meals", ("grill", "restaurant", "cafe", "tea", "food", "karahi", "bbq", "pizza", "lunch")),
    ("Office", ("internet", "print", "stationery", "rent", "electric", "office", "cable")),
)
OTHER = "Other"


def kind_of(*texts: str | None) -> str:
    words = " ".join(text.lower() for text in texts if text)
    for kind, hints in KINDS:
        # A word's start, and short hints only as whole words: "ai" must not match "airport".
        if any(
            re.search(rf"\b{re.escape(hint)}{r'\b' if len(hint) <= 3 else ''}", words)
            for hint in hints
        ):
            return kind
    return OTHER
