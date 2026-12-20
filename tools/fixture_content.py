"""Manually specified content and layout for the synthetic foundation fixture."""

from __future__ import annotations

from typing import TypedDict


class TextElement(TypedDict):
    text: str
    bbox: tuple[float, float, float, float]
    size: float
    bold: bool
    align: str


PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0

HEADER = "Synthetic Infrastructure Services GmbH — Confidential"
FOOTER_PAGE_1 = "Synthetic fixture • Page 1 of 2"
FOOTER_PAGE_2 = "Synthetic fixture • Page 2 of 2"

TITLE_MARKDOWN = "# MASTER SERVICES AGREEMENT"
SECTION_1_MARKDOWN = "## 1. Definitions"
DEFINITIONS_MARKDOWN = (
    "“Confidential Information” means non-public information disclosed by either party "
    "under this Agreement."
)
SECTION_2_RAW_MARKDOWN = "### 2. Fees and Payment"
SECTION_2_EXPECTED_MARKDOWN = "## 2. Fees and Payment"
PAYMENT_MARKDOWN = (
    "The Customer shall pay each undisputed invoice in accordance with the payment "
    "terms in this section."
)
NOTICE_PART_1 = (
    "Invoices are deemed received on the Business Day they are delivered, and payment is due within"
)
NOTICE_PART_2 = (
    "thirty (30) calendar days of receipt, unless the invoice is disputed in good faith."
)
NOTICE_MERGED = f"{NOTICE_PART_1} {NOTICE_PART_2}"
SECTION_2_1_RAW_MARKDOWN = "#### 2.1 Payment Timing"
SECTION_2_1_EXPECTED_MARKDOWN = "### 2.1 Payment Timing"
PAYMENT_TIMING_MARKDOWN = (
    "A disputed invoice must identify the disputed amount and the contractual basis "
    "for the dispute. Undisputed amounts remain payable when due."
)
TABLE_MARKDOWN = """| Service level | Monthly availability |
| --- | --- |
| Core API | 99.90% |
| Support portal | 99.50% |"""
SECTION_2_2_RAW_MARKDOWN = "#### 2.2 Service Credits"
SECTION_2_2_EXPECTED_MARKDOWN = "### 2.2 Service Credits"
SERVICE_CREDITS_MARKDOWN = (
    "If monthly availability falls below the committed service level, the Customer "
    "is entitled to the applicable service credit in Schedule 1."
)
IMAGE_RAW_MARKDOWN = "![Annex A reference architecture](images/missing-annex-a.png)"
IMAGE_EXPECTED_MARKDOWN = "![Annex A reference architecture](assets/annex-a.png)"

RAW_MARKDOWN = (
    "\n\n".join(
        [
            HEADER,
            FOOTER_PAGE_1,
            TITLE_MARKDOWN,
            SECTION_1_MARKDOWN,
            DEFINITIONS_MARKDOWN,
            SECTION_2_RAW_MARKDOWN,
            PAYMENT_MARKDOWN,
            NOTICE_PART_1,
            HEADER,
            NOTICE_PART_2,
            SECTION_2_1_RAW_MARKDOWN,
            PAYMENT_TIMING_MARKDOWN,
            TABLE_MARKDOWN,
            SECTION_2_2_RAW_MARKDOWN,
            SERVICE_CREDITS_MARKDOWN,
            IMAGE_RAW_MARKDOWN,
            FOOTER_PAGE_2,
        ]
    )
    + "\n"
)

EXPECTED_MARKDOWN = (
    "\n\n".join(
        [
            TITLE_MARKDOWN,
            SECTION_1_MARKDOWN,
            DEFINITIONS_MARKDOWN,
            SECTION_2_EXPECTED_MARKDOWN,
            PAYMENT_MARKDOWN,
            NOTICE_MERGED,
            SECTION_2_1_EXPECTED_MARKDOWN,
            PAYMENT_TIMING_MARKDOWN,
            TABLE_MARKDOWN,
            SECTION_2_2_EXPECTED_MARKDOWN,
            SERVICE_CREDITS_MARKDOWN,
            IMAGE_EXPECTED_MARKDOWN,
        ]
    )
    + "\n"
)

# These source rectangles are also used to place real text in the generated PDF.
# All values are canonical PDF points relative to the unrotated top-left CropBox.
PAGE_ELEMENTS: dict[int, list[TextElement]] = {
    0: [
        {"text": HEADER, "bbox": (54, 22, 558, 44), "size": 10, "bold": True, "align": "left"},
        {
            "text": FOOTER_PAGE_1,
            "bbox": (54, 758, 558, 780),
            "size": 9,
            "bold": False,
            "align": "left",
        },
        {
            "text": "MASTER SERVICES AGREEMENT",
            "bbox": (54, 66, 558, 96),
            "size": 20,
            "bold": True,
            "align": "left",
        },
        {
            "text": "1. Definitions",
            "bbox": (54, 114, 320, 142),
            "size": 15,
            "bold": True,
            "align": "left",
        },
        {
            "text": DEFINITIONS_MARKDOWN,
            "bbox": (54, 146, 558, 190),
            "size": 10.5,
            "bold": False,
            "align": "left",
        },
        {
            "text": "2. Fees and Payment",
            "bbox": (54, 212, 360, 242),
            "size": 15,
            "bold": True,
            "align": "left",
        },
        {
            "text": PAYMENT_MARKDOWN,
            "bbox": (54, 246, 558, 292),
            "size": 10.5,
            "bold": False,
            "align": "left",
        },
        {
            "text": NOTICE_PART_1,
            "bbox": (54, 698, 558, 742),
            "size": 10.5,
            "bold": False,
            "align": "left",
        },
    ],
    1: [
        {"text": HEADER, "bbox": (54, 22, 558, 44), "size": 10, "bold": True, "align": "left"},
        {
            "text": NOTICE_PART_2,
            "bbox": (54, 58, 558, 102),
            "size": 10.5,
            "bold": False,
            "align": "left",
        },
        {
            "text": "2.1 Payment Timing",
            "bbox": (54, 112, 320, 140),
            "size": 15,
            "bold": True,
            "align": "left",
        },
        {
            "text": PAYMENT_TIMING_MARKDOWN,
            "bbox": (54, 144, 558, 200),
            "size": 10.5,
            "bold": False,
            "align": "left",
        },
        {
            "text": "2.2 Service Credits",
            "bbox": (54, 330, 360, 358),
            "size": 15,
            "bold": True,
            "align": "left",
        },
        {
            "text": SERVICE_CREDITS_MARKDOWN,
            "bbox": (54, 362, 558, 408),
            "size": 10.5,
            "bold": False,
            "align": "left",
        },
        {
            "text": FOOTER_PAGE_2,
            "bbox": (54, 758, 558, 780),
            "size": 9,
            "bold": False,
            "align": "left",
        },
    ],
}

TABLE_BBOX = (54.0, 214.0, 558.0, 310.0)
TABLE_COLUMN_SPLIT = 330.0
IMAGE_BBOX = (162.0, 438.0, 450.0, 588.0)
