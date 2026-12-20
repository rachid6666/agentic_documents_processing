"""Deterministic, text-bearing fixture PDF using fixed PDF fonts and page coordinates."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from tools.fixture_content import (
    IMAGE_BBOX,
    PAGE_ELEMENTS,
    PAGE_HEIGHT,
    PAGE_WIDTH,
    TABLE_BBOX,
    TABLE_COLUMN_SPLIT,
)


def build_asset(path: Path) -> None:
    image = Image.new("RGB", (576, 300), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 12, 564, 288), radius=12, outline="#4a5568", width=3)
    font = ImageFont.load_default(size=18)
    draw.text((28, 24), "Annex A - reference architecture", font=font, fill="#1a202c")
    for x, label in ((35, "Original PDF"), (220, "Mapped blocks"), (405, "Markdown")):
        draw.rounded_rectangle(
            (x, 110, x + 135, 210), radius=8, fill="#edf2f7", outline="#2d3748", width=2
        )
        draw.text((x + 8, 150), label, font=ImageFont.load_default(size=16), fill="#1a202c")
    for start, end in ((170, 220), (355, 405)):
        draw.line((start, 160, end, 160), fill="#2b6cb0", width=4)
        draw.polygon(((end, 160), (end - 10, 154), (end - 10, 166)), fill="#2b6cb0")
    draw.text(
        (28, 250),
        "Persisted source fragments connect each output to the PDF.",
        font=ImageFont.load_default(size=16),
        fill="#4a5568",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    # Stored PNG blocks avoid compression differences between Windows/Linux zlib builds.
    image.save(path, "PNG", compress_level=0)


def draw_text(
    canvas: Canvas,
    text: str,
    bbox: tuple[float, float, float, float],
    *,
    size: float,
    bold: bool = False,
) -> None:
    font = "Helvetica-Bold" if bold else "Helvetica"
    x0, y0, x1, y1 = bbox
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and stringWidth(candidate, font, size) > x1 - x0:
            lines.append(current)
            current = word
        else:
            current = candidate
    lines.append(current)
    leading = size * 1.35
    if y0 + size + (len(lines) - 1) * leading + 3 > y1:
        raise ValueError(f"fixture text overflows its source box: {text}")
    canvas.setFont(font, size)
    canvas.setFillColorRGB(0.07, 0.07, 0.07)
    for index, line in enumerate(lines):
        canvas.drawString(x0, PAGE_HEIGHT - y0 - size - index * leading, line)


def draw_table(canvas: Canvas) -> None:
    x0, y0, x1, y1 = TABLE_BBOX
    row_height = (y1 - y0) / 3
    canvas.setLineWidth(0.7)
    canvas.rect(x0, PAGE_HEIGHT - y1, x1 - x0, y1 - y0)
    for row in (1, 2):
        y = PAGE_HEIGHT - y0 - row * row_height
        canvas.line(x0, y, x1, y)
    canvas.line(TABLE_COLUMN_SPLIT, PAGE_HEIGHT - y0, TABLE_COLUMN_SPLIT, PAGE_HEIGHT - y1)
    rows = (
        ("Service level", "Monthly availability"),
        ("Core API", "99.90%"),
        ("Support portal", "99.50%"),
    )
    for row, (left, right) in enumerate(rows):
        top = y0 + row * row_height + 8
        draw_text(
            canvas, left, (x0 + 8, top, TABLE_COLUMN_SPLIT - 8, top + 20), size=10, bold=row == 0
        )
        draw_text(
            canvas, right, (TABLE_COLUMN_SPLIT + 8, top, x1 - 8, top + 20), size=10, bold=row == 0
        )


def render_pdf(output: Path, asset_path: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas = Canvas(str(output), pagesize=(PAGE_WIDTH, PAGE_HEIGHT), invariant=1, pageCompression=1)
    canvas.setTitle("Synthetic infrastructure contract fixture v1")
    canvas.setAuthor("Agentic Document Correction fixture specification")
    for page_index, elements in PAGE_ELEMENTS.items():
        for element in elements:
            draw_text(
                canvas, element["text"], element["bbox"], size=element["size"], bold=element["bold"]
            )
        if page_index == 1:
            draw_table(canvas)
            x0, y0, x1, y1 = IMAGE_BBOX
            canvas.drawImage(
                ImageReader(str(asset_path)), x0, PAGE_HEIGHT - y1, width=x1 - x0, height=y1 - y0
            )
        canvas.showPage()
    canvas.save()
