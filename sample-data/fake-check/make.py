"""Draws the sample payment proofs and receipts in this folder. All names are invented.

Run from the repository root: apps/api/.venv/bin/python sample-data/fake-check/make.py
Each file carries a small "SAMPLE" mark. PayNest is a made-up payment app.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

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
    edited_amount: str = "",
) -> None:
    """A payment app's "transfer successful" screen. edited_amount covers the amount with a white
    box and types another one over it, a little off, then saves it from an editing program."""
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
    details = PngInfo()
    if edited_amount:
        draw.rectangle((90, 284, width - 90, 356), fill="white")
        draw.text((width // 2 + 9, 326), edited_amount, fill=(40, 40, 46), font=font(47), anchor="mm")
        details.add_text("Software", "Adobe Photoshop 27.1 (Macintosh)")
    image.save(HERE / name, optimize=True, pnginfo=details)


def receipt(
    name: str,
    *,
    shop: str,
    when: str,
    number: str,
    lines: list[tuple[str, str]],
    tax: str,
    total: str,
    changed_total: bool = False,
) -> None:
    """A shop's printed receipt. changed_total draws the total's digits as if pasted in later:
    another font size, slightly off the line, and the file saved by an editing program."""
    width, height = 620, 860
    image = Image.new("RGB", (width, height), (252, 251, 247))
    draw = ImageDraw.Draw(image)
    sample_mark(draw, width)
    draw.text((width // 2, 70), shop, fill=INK, font=font(34), anchor="mm")
    draw.text((width // 2, 112), "Shahrah-e-Faisal, Karachi", fill=SOFT, font=font(20), anchor="mm")
    draw.text((40, 170), f"Receipt {number}", fill=INK, font=font(22))
    draw.text((width - 40, 170), when, fill=INK, font=font(22), anchor="ra")
    y = 240
    for text, amount in lines:
        draw.text((40, y), text, fill=INK, font=font(24))
        draw.text((width - 40, y), amount, fill=INK, font=font(24), anchor="ra")
        y += 50
    draw.line((40, y, width - 40, y), fill=LINE, width=2)
    y += 24
    draw.text((40, y), "Sales tax", fill=INK, font=font(24))
    draw.text((width - 40, y), tax, fill=INK, font=font(24), anchor="ra")
    y += 60
    draw.text((40, y), "TOTAL PKR", fill=INK, font=font(30))
    if changed_total:
        draw.rectangle((width - 260, y - 6, width - 30, y + 40), fill=(246, 246, 240))
        # Pasted in by hand: a bigger size, off the line, and uneven gaps between the digits.
        x = width - 250
        for index, char in enumerate(total):
            size = 30 if index < 3 else 38
            draw.text((x, y + (0 if index < 3 else 9)), char, fill=(52, 52, 60), font=font(size))
            x += int(font(size).getlength(char)) + (1 if index < 3 else 4 + index % 3 * 3)
    else:
        draw.text((width - 40, y), total, fill=INK, font=font(30), anchor="ra")
    draw.text((width // 2, height - 80), "Paid by card. Thank you!", fill=SOFT, font=font(20), anchor="mm")
    draw.text((width // 2, height - 50), "Made-up data for testing", fill=SOFT, font=font(16), anchor="mm")
    details = PngInfo()
    if changed_total:
        details.add_text("Software", "Adobe Photoshop 27.1 (Macintosh)")
    image.save(HERE / name, pnginfo=details, optimize=True)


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
    # Harbor Health pays the December invoice for Harbor Clinics, as made in the demo: Modelyard
    # Rs 86,520 and 40% of Cloudharbor (Rs 74,042.80), with a 10% fee. The bank shows it on
    # 16 December.
    proof(
        "25-paynest-harbor-paid.png",
        amount="Rs 176,619.08",
        when="16 Dec 2026, 10:05 AM",
        sender="Harbor Health",
        receiver="Northstar Labs",
        reference="77310452",
        note="December invoice",
    )
    # The same screen with the amount typed over and another ID: no bank row shows it.
    proof(
        "26-paynest-harbor-edited.png",
        amount="Rs 176,619.08",
        edited_amount="Rs 276,619.08",
        when="16 Dec 2026, 10:05 AM",
        sender="Harbor Health",
        receiver="Northstar Labs",
        reference="77310482",
        note="December invoice",
    )
    # Bought with a team member's own money: a pay-back request. Nothing wrong with it.
    receipt(
        "27-hafeez-hardware-own-money.png",
        shop="Hafeez Hardware",
        when="12 Dec 2026",
        number="HH-7731",
        lines=[("Extension cable 5m", "Rs 1,450"), ("HDMI adapter", "Rs 1,600")],
        tax="Rs 0",
        total="Rs 3,050",
    )
    # Items and tax come to Rs 12,818, but the total says Rs 14,818.
    receipt(
        "23-gulshan-total-wrong.png",
        shop="Gulshan Stationers",
        when="11 Dec 2026",
        number="GS-40417",
        lines=[("Printer paper x5", "Rs 4,250"), ("Toner cartridge", "Rs 6,800")],
        tax="Rs 1,768",
        total="Rs 14,818",
    )
    # The total's digits drawn in later, and the file saved by an editing program.
    receipt(
        "24-printhub-changed-total.png",
        shop="PrintHub Karachi",
        when="13 Dec 2026",
        number="PH-2291",
        lines=[("Business cards x500", "Rs 7,500"), ("Flyers x200", "Rs 4,000")],
        tax="Rs 2,070",
        total="Rs 18,570",
        changed_total=True,
    )


if __name__ == "__main__":
    main()
