"""A clean one-or-more page invoice PDF, written by hand with the built-in Helvetica font.

No package: PDF text is simple enough. Text is put in Latin-1, so any other letter shows as "?".
Amounts arrive already written as text, from integer minor units.
"""

from dataclasses import dataclass

PAGE_W, PAGE_H = 595, 842  # A4 in points
LEFT, RIGHT = 56, 539
TOP, BOTTOM = 780, 80

# Helvetica widths per 1000 units, for the characters amounts and short words use most.
_WIDTHS = {" ": 278, ",": 278, ".": 278, "-": 333, "(": 333, ")": 333, "%": 889, ":": 278}
_WIDTHS |= dict.fromkeys("0123456789", 556)
_WIDTHS |= {"R": 722, "s": 500, "$": 556, "T": 611, "o": 556, "t": 278, "a": 556, "l": 222}


@dataclass(frozen=True)
class Line:
    item: str
    on: str
    amount: str


@dataclass(frozen=True)
class Invoice:
    number: str
    issued_on: str
    period: str
    seller: str
    client: str
    project: str
    lines: list[Line]
    costs: str
    fee_label: str
    fee: str
    total: str


def width(text: str, size: float, *, bold: bool = False) -> float:
    extra = 1.06 if bold else 1.0
    return sum(_WIDTHS.get(char, 556) for char in text) * size / 1000 * extra


def _plain(text: str) -> str:
    safe = text.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class _Page:
    def __init__(self) -> None:
        self.ops: list[str] = []

    def text(self, x: float, y: float, text: str, size: float = 10, *, bold: bool = False) -> None:
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size} Tf {x:.1f} {y:.1f} Td ({_plain(text)}) Tj ET")

    def right(self, x: float, y: float, text: str, size: float = 10, *, bold: bool = False) -> None:
        self.text(x - width(text, size, bold=bold), y, text, size, bold=bold)

    def rule(self, y: float, gray: float = 0.8) -> None:
        self.ops.append(f"{gray} G 0.6 w {LEFT} {y:.1f} m {RIGHT} {y:.1f} l S 0 G")


def render(invoice: Invoice) -> bytes:
    pages: list[_Page] = []
    page = _Page()
    pages.append(page)
    page.text(LEFT, TOP, "Invoice", 24, bold=True)
    page.right(RIGHT, TOP, invoice.number, 14, bold=True)
    page.right(RIGHT, TOP - 18, f"Issued {invoice.issued_on}", 10)
    y = TOP - 60
    page.text(LEFT, y, "From", 9)
    page.text(300, y, "To", 9)
    page.text(LEFT, y - 15, invoice.seller, 11, bold=True)
    page.text(300, y - 15, invoice.client, 11, bold=True)
    page.text(300, y - 30, f"Project: {invoice.project}", 10)
    page.text(300, y - 45, f"Costs in {invoice.period}", 10)
    y -= 85
    page.text(LEFT, y, "Item", 9, bold=True)
    page.text(360, y, "Date", 9, bold=True)
    page.right(RIGHT, y, "Amount", 9, bold=True)
    page.rule(y - 6, 0.3)
    y -= 24
    for line in invoice.lines:
        if y < BOTTOM + 90:
            page = _Page()
            pages.append(page)
            y = TOP
        page.text(LEFT, y, line.item[:60], 10)
        page.text(360, y, line.on, 10)
        page.right(RIGHT, y, line.amount, 10)
        page.rule(y - 7)
        y -= 22
    y -= 6
    page.text(330, y, "Costs", 10)
    page.right(RIGHT, y, invoice.costs, 10)
    y -= 18
    page.text(330, y, invoice.fee_label, 10)
    page.right(RIGHT, y, invoice.fee, 10)
    page.rule(y - 8, 0.3)
    y -= 26
    page.text(330, y, "Total", 13, bold=True)
    page.right(RIGHT, y, invoice.total, 13, bold=True)
    for number, each in enumerate(pages, start=1):
        each.text(LEFT, 40, f"{invoice.number}, page {number} of {len(pages)}", 8)
    return _document(pages)


def _document(pages: list[_Page]) -> bytes:
    objects: list[bytes] = []
    # 1 catalog, 2 pages, 3 and 4 fonts, then a page and its content for each page.
    kids = " ".join(f"{5 + 2 * index} 0 R" for index in range(len(pages)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    for name in ("Helvetica", "Helvetica-Bold"):
        objects.append(
            f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} "
            "/Encoding /WinAnsiEncoding >>".encode()
        )
    for index, page in enumerate(pages):
        content = "\n".join(page.ops).encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {6 + 2 * index} 0 R >>".encode()
        )
        objects.append(
            f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n"
    ).encode()
    return bytes(out)
