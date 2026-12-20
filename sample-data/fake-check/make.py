"""Draws the sample payment proofs and receipts in this folder. All names are invented.

Run from the repository root: apps/api/.venv/bin/python sample-data/fake-check/make.py
Each file carries a small "SAMPLE" mark. PayNest is a made-up payment app.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
INK, SOFT, GREEN, LINE = (24, 28, 36), (110, 116, 128), (18, 135, 84), (228, 231, 236)


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def sample_mark(draw: ImageDraw.ImageDraw, width: int) -> None:
    draw.rounded_rectangle((width - 118, 14, width - 14, 42), 6, outline=(200, 60, 60), width=2)
    draw.text((width - 104, 18), "SAMPLE", fill=(200, 60, 60), font=font(18))


def proof(
    name: str,
    *,
    amount: str,
    when: str,
    sender: str,
    receiver: str,
    reference: str,
    note: str = "",
) -> None:
    width, height = 640, 1040
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, 64), fill=(246, 247, 249))
    draw.text((28, 20), "PayNest", fill=INK, font=font(26))
    sample_mark(draw, width)
    draw.ellipse((width // 2 - 46, 120, width // 2 + 46, 212), fill=(225, 245, 235))
    draw.line((width // 2 - 20, 166, width // 2 - 4, 184, width // 2 + 24, 148), fill=GREEN, width=7)
    draw.text((width // 2, 250), "Transfer successful", fill=INK, font=font(30), anchor="mm")
    draw.text((width // 2, 320), amount, fill=INK, font=font(52), anchor="mm")
    y = 410
    for label, value in (
        ("Date", when),
        ("From", sender),
        ("To", receiver),
        ("Transaction ID", reference),
        ("Purpose", note or "Invoice payment"),
    ):
        draw.line((28, y - 18, width - 28, y - 18), fill=LINE, width=2)
        draw.text((28, y), label, fill=SOFT, font=font(22))
        draw.text((width - 28, y), value, fill=INK, font=font(22), anchor="ra")
        y += 74
    draw.text((width // 2, height - 60), "Made-up data for testing", fill=SOFT, font=font(18), anchor="mm")
    image.save(HERE / name, optimize=True)


def main() -> None:
    # Souk Traders pays the November bill. The bank shows it on 5 December.
    proof(
        "21-paynest-souk-paid.png",
        amount="Rs 22,963.60",
        when="4 Dec 2026, 6:12 PM",
        sender="Souk Traders",
        receiver="Northstar Labs",
        reference="55120983",
        note="Invoice NL-2026-001",
    )
    # The same transaction ID sent again for another amount.
    proof(
        "22-paynest-souk-reused-id.png",
        amount="Rs 15,000",
        when="15 Dec 2026, 11:40 AM",
        sender="Souk Traders",
        receiver="Northstar Labs",
        reference="55120983",
        note="Advance",
    )


if __name__ == "__main__":
    main()
