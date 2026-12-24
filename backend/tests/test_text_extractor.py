from io import BytesIO

import pytest
from pypdf import PdfWriter

from app.ai_modules.life_doc.text_extractor import ExtractError, extract_text


def test_extract_text_decodes_utf8_and_cp949():
    assert extract_text("memo.txt", "안녕하세요".encode("utf-8")) == "안녕하세요"
    assert extract_text("memo.txt", "안녕하세요".encode("cp949")) == "안녕하세요"


def test_extract_text_accepts_markdown_and_extensionless_text():
    assert extract_text("guide.md", b"# Guide") == "# Guide"
    assert extract_text("README", b"plain text") == "plain text"


def test_extract_text_rejects_unrecognized_encoding_and_file_type():
    with pytest.raises(ExtractError, match="텍스트 인코딩"):
        extract_text("memo.txt", b"\x81")
    with pytest.raises(ExtractError, match="파일만 지원"):
        extract_text("memo.csv", b"a,b")


def test_extract_text_wraps_invalid_pdf_errors():
    with pytest.raises(ExtractError, match="PDF를 읽지 못했습니다"):
        extract_text("broken.pdf", b"not a pdf")


def test_extract_text_rejects_scanned_pdf_without_text():
    buffer = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(buffer)

    with pytest.raises(ExtractError, match="PDF에서 글자를 찾지 못했습니다"):
        extract_text("scan.pdf", buffer.getvalue())
