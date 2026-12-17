"""What each model costs, in millionths of a dollar per million tokens.

Read from https://developers.openai.com/api/docs/pricing on 17 December 2026. Whole numbers only.
"""

from dataclasses import dataclass

MILLION = 1_000_000


@dataclass(frozen=True)
class Price:
    input: int
    cached: int
    output: int

    def cost(self, *, input_tokens: int, cached_tokens: int, output_tokens: int) -> int:
        """Cost in micros, rounded up."""
        total = (
            (input_tokens - cached_tokens) * self.input
            + cached_tokens * self.cached
            + output_tokens * self.output
        )
        return -(-total // MILLION)


PRICES = {
    "gpt-6-luna": Price(input=100_000, cached=10_000, output=500_000),
    "gpt-6.1-terra": Price(input=1_000_000, cached=50_000, output=5_000_000),
}
