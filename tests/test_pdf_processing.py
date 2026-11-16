from hashlib import sha256
from io import BytesIO
from uuid import UUID

from pypdf import PdfReader, PdfWriter
from PIL import Image
import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from backend.app.pdf_processing import chunk_pages, extract_pages, PageText, PDFInputError
from conftest import make_pdf


def test_pages_keep_pdf_numbering_including_empty_pages(tokenizer):
    content = make_pdf(["replica page one", "", "storage page three"])
    pages = extract_pages(content)
    chunks = chunk_pages(pages, sha256(content).hexdigest(), tokenizer)
    assert [p.page_number for p in pages] == [1, 2, 3]
    assert [p.page_number for p in chunks] == [1, 3]
    assert chunks[0].text == "replica page one"
    assert chunks[1].text == "storage page three"
    assert all(UUID(p.passage_id).version == 5 for p in chunks)


def test_long_page_chunks_preserve_text_overlap_and_fit_model(tokenizer):
    text = " ".join(f"microservices {i}." for i in range(250))
    chunks = chunk_pages([PageText(7, text)], "hash", tokenizer)
    assert len(chunks) > 3
    assert all(chunk.page_number == 7 and chunk.text in text for chunk in chunks)
    assert all(len(tokenizer.encode(chunk.text)) <= 256 for chunk in chunks)
    # Every numbered section survives, including text beyond the model's first window.
    assert all(any(f"{i}." in chunk.text for chunk in chunks) for i in range(250))
    for left, right in zip(chunks, chunks[1:]):
        left_end = text.index(left.text) + len(left.text)
        right_start = text.index(right.text)
        assert right_start < left_end
    assert [c.passage_id for c in chunks] == [c.passage_id for c in chunk_pages([PageText(7, text)], "hash", tokenizer)]


def test_passages_never_combine_pages(tokenizer):
    chunks = chunk_pages([PageText(1, "replica " * 500), PageText(2, "storage " * 500)], "hash", tokenizer)
    assert all("storage" not in chunk.text for chunk in chunks if chunk.page_number == 1)
    assert all("replica" not in chunk.text for chunk in chunks if chunk.page_number == 2)


@pytest.mark.parametrize("content,status", [(b"", 400), (b"not a pdf", 400), (b"%PDF-1.7\ngarbage", 400)])
def test_bad_pdf_has_useful_error(content, status):
    with pytest.raises(PDFInputError) as error:
        extract_pages(content)
    assert error.value.status_code == status
    assert str(error.value)


def test_image_only_pdf_is_rejected():
    image = BytesIO()
    Image.new("RGB", (20, 20), "navy").save(image, format="PNG")
    output = BytesIO()
    pdf = canvas.Canvas(output, invariant=1)
    pdf.drawImage(ImageReader(image), 50, 400, width=200, height=200)
    pdf.showPage()
    pdf.save()
    with pytest.raises(PDFInputError, match="OCR"):
        extract_pages(output.getvalue())


def test_encrypted_pdf_is_rejected():
    writer = PdfWriter()
    writer.append(PdfReader(BytesIO(make_pdf(["private notes"]))))
    writer.encrypt("password")
    output = BytesIO()
    writer.write(output)
    with pytest.raises(PDFInputError, match="encrypted"):
        extract_pages(output.getvalue())


def test_page_and_passage_limits(tokenizer):
    with pytest.raises(PDFInputError, match="at most"):
        extract_pages(make_pdf(["page one", "page two"]), max_pages=1)
    with pytest.raises(PDFInputError, match="passages"):
        chunk_pages([PageText(1, "cloud " * 1000)], "hash", tokenizer, max_passages=1)


def test_sample_regeneration_preserves_bytes_and_topic_pages(tmp_path, sample_pdf):
    from scripts.generate_sample_pdf import generate
    path = tmp_path / "regenerated.pdf"
    generate(path)
    assert path.read_bytes() == sample_pdf
    pages = extract_pages(path.read_bytes())
    assert len(pages) == 4
    for page, topic in zip(pages, ["Replication", "Containers", "Event streaming", "Persistent storage"], strict=True):
        assert topic in page.text
