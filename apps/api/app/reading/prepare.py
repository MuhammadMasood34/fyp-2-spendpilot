"""Opens a file safely and makes the pictures a model will see.

The type comes from the file's own bytes, never from its name. Pages and pixels are counted before
anything is drawn, so a small file cannot unpack into an enormous picture.
"""

import io
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

from app.domain.cards import mask_card_numbers

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10
MAX_PIXELS = 60_000_000  # An iPhone's largest photo has 48 million.
LONGEST_SIDE = 1600
MAX_TEXT = 20_000
# Fewer letters than this is a scanner's watermark, not the document's own text.
MIN_TEXT = 50

PDF, JPEG, PNG, WEBP = "application/pdf", "image/jpeg", "image/png", "image/webp"
EXTENSIONS = {PDF: "pdf", JPEG: "jpg", PNG: "png", WEBP: "webp"}

HEIC_MESSAGE = (
    "This photo is in HEIC format, which can't be read here. Use a JPEG, PNG, WebP or PDF."
)

Image.MAX_IMAGE_PIXELS = None  # Checked below, with a message people can act on.
# PDFium may only be used by one thread at a time.
_pdfium = threading.Lock()


class UnusableFile(Exception):
    """Why a file was refused, in words for the person who added it."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class FileFacts:
    content_type: str
    page_count: int


@dataclass(frozen=True)
class Prepared:
    pages: list[bytes]
    page_text: str | None
    image_hash: str
    turned: bool


@dataclass(frozen=True)
class Box:
    """Where some text is on a page, in ten-thousandths of the page's width and height."""

    page: int
    x: int
    y: int
    width: int
    height: int


def sniff(content: bytes) -> str:
    if content[:1024].lstrip().startswith(b"%PDF-"):
        return PDF
    if content.startswith(b"\xff\xd8\xff"):
        return JPEG
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return WEBP
    if content[4:8] == b"ftyp" and content[8:12] in _HEIC:
        raise UnusableFile("heic", HEIC_MESSAGE)
    raise UnusableFile("wrong_type", "This file can't be read here. Use a PDF, JPEG, PNG or WebP.")


_HEIC = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1", b"avif"}


def inspect(content: bytes) -> FileFacts:
    """Check the type, size, pages and pixels without drawing anything."""
    if not content:
        raise UnusableFile("empty", "This file is empty. Choose it again.")
    if len(content) > MAX_BYTES:
        raise UnusableFile("too_large", "This file is larger than 10 MB. Use a smaller copy.")
    content_type = sniff(content)
    if content_type == PDF:
        with _pdfium:
            document = _open_pdf(content)
            count = len(document)
            document.close()
        if count == 0:
            raise _damaged()
        if count > MAX_PAGES:
            raise UnusableFile(
                "too_many_pages",
                f"This PDF has {count} pages, and the limit is {MAX_PAGES}. Upload only the pages "
                "with the receipt.",
            )
        return FileFacts(PDF, count)
    with _open_image(content) as image:
        if image.width * image.height > MAX_PIXELS:
            raise UnusableFile("too_many_pixels", "This picture is too large. Use a smaller copy.")
    return FileFacts(content_type, 1)


def prepare(content: bytes) -> Prepared:
    if inspect(content).content_type == PDF:
        return _prepare_pdf(content)
    with _open_image(content) as image:
        turned = image.getexif().get(0x0112, 1) not in (0, 1)
        image.draft("RGB", (LONGEST_SIDE, LONGEST_SIDE))  # Reads a large JPEG at a smaller size.
        try:
            upright = _flat(ImageOps.exif_transpose(image))
        except (OSError, SyntaxError, ValueError):
            raise _damaged() from None
    upright.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
    return Prepared([_jpeg(upright)], None, image_hash(upright), turned)


def locate(content: bytes, quotes: Mapping[str, tuple[str, int]]) -> dict[str, Box]:
    """Find quotes in a PDF's text, so they can be marked on the page. Photos have none."""
    if sniff(content) != PDF:
        return {}
    found = {}
    with _pdfium:
        document = _open_pdf(content)
        for name, (quote, number) in quotes.items():
            if 1 <= number <= len(document) and quote.strip():
                box = _find(document[number - 1], number, quote)
                if box:
                    found[name] = box
        document.close()
    return found


def image_hash(image: Image.Image) -> str:
    """256 bits that stay nearly the same when a picture is resized or saved again."""
    small = image.convert("L").resize((17, 16), Image.Resampling.LANCZOS)
    pixels = small.tobytes()
    bits = 0
    for row in range(16):
        for column in range(16):
            left = pixels[row * 17 + column]
            bits = bits << 1 | (left > pixels[row * 17 + column + 1])
    return f"{bits:064x}"


def _open_pdf(content: bytes) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(content)
    except pdfium.PdfiumError as error:
        if "password" in str(error).lower():
            raise UnusableFile(
                "locked", "This PDF is locked with a password. Upload a copy without one."
            ) from None
        raise _damaged() from None


def _open_image(content: bytes) -> Image.Image:
    try:
        return Image.open(io.BytesIO(content), formats=("JPEG", "PNG", "WEBP"))
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise _damaged() from None


def _damaged() -> UnusableFile:
    return UnusableFile("damaged", "This file is damaged and can't be opened. Try another copy.")


def _prepare_pdf(content: bytes) -> Prepared:
    pages, texts, first = [], [], None
    with _pdfium:
        document = _open_pdf(content)
        try:
            for page in document:
                width, height = page.get_size()
                if width < 1 or height < 1:
                    raise _damaged()
                drawn = page.render(scale=LONGEST_SIDE / max(width, height)).to_pil()
                picture = _flat(drawn)
                first = first or image_hash(picture)
                pages.append(_jpeg(picture))
                texts.append(page.get_textpage().get_text_range())
        except pdfium.PdfiumError:
            raise _damaged() from None
        finally:
            document.close()
    text = mask_card_numbers("\n".join(texts))[:MAX_TEXT]
    enough = len(re.findall(r"[^\W_]", text)) >= MIN_TEXT
    return Prepared(pages, text if enough else None, first or "", turned=False)


def _find(page: pdfium.PdfPage, number: int, quote: str) -> Box | None:
    if page.get_rotation():
        return None
    text = page.get_textpage()
    found = text.search(" ".join(quote.split()), match_case=False).get_next()
    if found is None:
        return None
    start, count = found
    rects = [text.get_rect(index) for index in range(text.count_rects(start, count))]
    if not rects:
        return None
    width, height = page.get_size()
    left, bottom = min(r[0] for r in rects), min(r[1] for r in rects)
    right, top = max(r[2] for r in rects), max(r[3] for r in rects)

    def share(value: float, whole: float) -> int:
        return max(0, min(10_000, round(value / whole * 10_000)))

    return Box(
        page=number,
        x=share(left, width),
        y=share(height - top, height),
        width=share(right - left, width),
        height=share(top - bottom, height),
    )


def _flat(image: Image.Image) -> Image.Image:
    """RGB on white, so a transparent background does not turn black."""
    if image.mode in ("RGBA", "LA", "PA", "P"):
        layered = image.convert("RGBA")
        white = Image.new("RGBA", layered.size, "white")
        return Image.alpha_composite(white, layered).convert("RGB")
    return image.convert("RGB")


def _jpeg(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()
