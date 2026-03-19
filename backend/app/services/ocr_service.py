from pathlib import Path


def extract_text(pdf_path: Path) -> str:
    """Extract text from PDF using PyMuPDF. Falls back to pytesseract for image-based pages."""
    import fitz  # PyMuPDF

    doc = fitz.open(str(pdf_path))
    pages_text = []

    for page in doc:
        page_text = page.get_text().strip()
        if page_text:
            pages_text.append(page_text)
        else:
            # Image-based page — use OCR
            page_text = _ocr_page(page)
            if page_text:
                pages_text.append(page_text)

    doc.close()
    return "\n".join(pages_text)


def _ocr_page(page) -> str:
    """Run pytesseract on a single PyMuPDF page object."""
    try:
        import pytesseract
        from PIL import Image

        pix = page.get_pixmap(dpi=300)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        return pytesseract.image_to_string(img).strip()
    except Exception as e:
        # Tesseract not installed or failed — return empty string
        return ""
