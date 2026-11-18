"""Extract individual pages and slice original text using tokenizer offsets."""

from dataclasses import dataclass
from io import BytesIO
from uuid import NAMESPACE_URL, uuid5

from pypdf import PdfReader


class PDFInputError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str


@dataclass(frozen=True)
class Passage:
    passage_id: str
    page_number: int
    text: str


def validate_pdf_header(content: bytes) -> None:
    if not content:
        raise PDFInputError("The uploaded file is empty.", 400)
    if not content.lstrip().startswith(b"%PDF-"):
        raise PDFInputError("This is not a valid PDF. Upload a text-based PDF file.", 400)


def extract_pages(content: bytes, max_pages: int = 300) -> list[PageText]:
    validate_pdf_header(content)
    try:
        reader = PdfReader(BytesIO(content))
        if reader.is_encrypted:
            raise PDFInputError("This PDF is encrypted. Upload an unencrypted copy.")
        if len(reader.pages) > max_pages:
            raise PDFInputError(f"This checkpoint supports at most {max_pages} PDF pages.", 413)
        pages = [
            PageText(number, (page.extract_text() or "").replace("\x00", "").strip())
            for number, page in enumerate(reader.pages, start=1)
        ]
    except PDFInputError:
        raise
    except Exception as exc:
        raise PDFInputError("The PDF could not be read. It may be damaged or invalid.", 400) from exc
    if not any(page.text for page in pages):
        raise PDFInputError(
            "No extractable text was found. This PDF is blank or image-only; OCR is not supported."
        )
    return pages


def chunk_pages(
    pages: list[PageText],
    document_id: str,
    tokenizer,
    *,
    chunk_tokens: int = 220,
    overlap_tokens: int = 40,
    max_sequence_length: int = 256,
    max_passages: int = 2500,
) -> list[Passage]:
    special_tokens = tokenizer.num_special_tokens_to_add(pair=False)
    budget = min(chunk_tokens, max_sequence_length - special_tokens)
    if not 0 <= overlap_tokens < budget:
        raise ValueError("Chunk overlap must be smaller than the model's passage token budget.")
    passages = []
    for page in pages:
        if not page.text:
            continue
        encoded = tokenizer(
            page.text, add_special_tokens=False, return_offsets_mapping=True, truncation=False
        )
        offsets = encoded["offset_mapping"]
        start = 0
        page_passage = 0
        while start < len(offsets):
            end = min(start + budget, len(offsets))
            text = page.text[offsets[start][0] : offsets[end - 1][1]].strip()
            # Starting inside a WordPiece can change tokenization. Check the actual substring,
            # including special tokens, instead of trusting the original token window alone.
            while text and len(tokenizer.encode(text, add_special_tokens=True)) > max_sequence_length:
                end -= 1
                if end <= start:
                    raise PDFInputError("A passage could not fit within the model's token limit.")
                text = page.text[offsets[start][0] : offsets[end - 1][1]].strip()
            if text:
                identity = f"recall:{document_id}:{page.page_number}:{page_passage}"
                passages.append(Passage(str(uuid5(NAMESPACE_URL, identity)), page.page_number, text))
                page_passage += 1
                if len(passages) > max_passages:
                    raise PDFInputError(f"This PDF exceeds the limit of {max_passages} passages.", 413)
            if end == len(offsets):
                break
            start = max(start + 1, end - overlap_tokens)
    if not passages:
        raise PDFInputError("No indexable passages were found in this PDF.")
    return passages
