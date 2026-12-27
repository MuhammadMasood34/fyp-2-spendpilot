"""Draw the handwritten-style sample receipt: a cash memo from an invented shop.

The year is written 2026, but its last digit is drawn so it looks like a 1, the way a hurried 6
often does. Run with the API's Python: cd apps/api && uv run python ../../sample-data/handwritten/make.py

Uses Bradley Hand from macOS to draw the picture only; no font is copied into the repository.
"""

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).parent
HAND = "/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf"
random.seed(20261227)

page = Image.new("RGB", (900, 1250), (247, 243, 228))
ink = (28, 40, 92)
draw = ImageDraw.Draw(page)
for y in range(170, 1180, 58):  # ruled memo lines
    draw.line([(40, y), (860, y)], fill=(196, 206, 222), width=2)
draw.line([(120, 150), (120, 1200)], fill=(222, 170, 170), width=2)

printed = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 34)
small = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 20)
draw.text((450, 40), "NOORANI HARDWARE STORE", font=printed, fill=(120, 30, 30), anchor="mm")
draw.text((450, 82), "Shop 14, Tariq Road, Karachi  ·  CASH MEMO", font=small, fill=(120, 30, 30), anchor="mm")
draw.text((450, 112), "SAMPLE  ·  made-up data for testing", font=small, fill=(150, 60, 60), anchor="mm")

hand = ImageFont.truetype(HAND, 44)


def write(x: int, y: int, text: str, size: int = 44) -> int:
    """Write like a hand: each letter a little up or down. Returns where the text ends."""
    font = ImageFont.truetype(HAND, size) if size != 44 else hand
    for letter in text:
        draw.text((x, y + random.randint(-3, 3)), letter, font=font, fill=ink)
        x += int(draw.textlength(letter, font=font)) + random.randint(-1, 1)
    return x


write(140, 120, "No. 1187")
end = write(500, 120, "Date 12/11/202")
# The last digit: a tall stroke with only a tiny closed foot, so it reads as a 1 more than a 6.
draw.line([(end + 14, 128), (end + 6, 168)], fill=ink, width=5)
draw.arc([(end + 2, 158), (end + 16, 172)], 120, 330, fill=ink, width=3)

rows = [
    ("Wall plugs  2 pkt", "240"),
    ("Screws 1 box", "380"),
    ("Extension board", "1450"),
]
y = 240
for item, amount in rows:
    write(140, y, item)
    write(700, y, amount)
    y += 116
draw.line([(560, y - 20), (840, y - 20)], fill=ink, width=3)
write(140, y + 10, "Total")
write(680, y + 10, "2070/-", 50)
write(140, y + 150, "Thank you", 36)

page = page.rotate(-1.2, resample=Image.Resampling.BICUBIC, fillcolor=(90, 84, 70))
page = page.filter(ImageFilter.GaussianBlur(0.6))
page.save(HERE / "13-noorani-hardware-handwritten.jpg", quality=82)
print("wrote", HERE / "13-noorani-hardware-handwritten.jpg")
