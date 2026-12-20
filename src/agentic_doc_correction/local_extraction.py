"""Local Docling conversion with immutable JSON evidence and portable images."""

from __future__ import annotations

import base64
import importlib.util
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


def setup_issues() -> list[str]:
    if importlib.util.find_spec("docling") is None:
        return ["Install Docling in the backend environment: python -m pip install docling"]
    return []


def extract_pdf(pdf: bytes) -> dict[str, Any]:
    issues = setup_issues()
    if issues:
        raise ValueError(issues[0])
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import ImageRefMode

    options = PdfPipelineOptions()
    options.generate_picture_images = True
    options.enable_remote_services = False
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )
    with TemporaryDirectory(prefix="docling-") as directory:
        root = Path(directory)
        source = root / "original.pdf"
        source.write_bytes(pdf)
        result = converter.convert(source, raises_on_error=True)
        if result.status.value != "success":
            raise ValueError(f"Docling conversion incomplete: {result.status.value}")
        output = root / "document.md"
        result.document.save_as_markdown(
            output, artifacts_dir=Path("images"), image_mode=ImageRefMode.REFERENCED
        )
        markdown = output.read_text(encoding="utf-8")
        images = []
        for index, match in enumerate(list(re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", markdown))):
            reference = match.group(1)
            image = (root / reference).resolve()
            if not image.is_relative_to(root.resolve()) or not image.is_file():
                raise ValueError("Docling exported an unavailable image")
            name = f"docling-image-{index}{image.suffix}"
            images.append(
                {"id": name, "image_base64": base64.b64encode(image.read_bytes()).decode()}
            )
            markdown = markdown.replace(f"]({reference})", f"]({name})")
        return {
            "pages": [{"markdown": markdown, "images": images}],
            "docling_document": result.document.export_to_dict(),
            "extractor": "docling",
        }
