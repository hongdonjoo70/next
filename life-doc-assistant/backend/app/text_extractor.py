"""업로드 파일에서 텍스트 추출 (PDF / TXT)."""
import io


class ExtractError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise ExtractError("PDF 처리를 위해 pypdf가 필요합니다") from e
        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception as e:
            raise ExtractError(f"PDF를 읽지 못했습니다: {e}") from e
        if not text.strip():
            raise ExtractError("PDF에서 글자를 찾지 못했습니다. 스캔본이면 아직 지원하지 않습니다(OCR 미구현).")
        return text
    if name.endswith((".txt", ".md")) or "." not in name:
        for enc in ("utf-8", "cp949"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        raise ExtractError("텍스트 인코딩을 인식하지 못했습니다")
    raise ExtractError("PDF 또는 텍스트(.txt) 파일만 지원합니다")
