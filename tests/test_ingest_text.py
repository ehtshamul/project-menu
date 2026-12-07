"""Text cleaning and chunking behave on real OCR artefacts."""

from fpsc.ingest import chunking, cleaning


def test_dehyphenates_line_breaks():
    assert "classification" in cleaning.clean_text("classi-\nfication is important")


def test_removes_page_numbers():
    cleaned = cleaning.clean_text("Some text here\n42\nMore text follows")
    assert "\n42\n" not in cleaned
    assert "Some text here" in cleaned


def test_merges_wrapped_lines():
    cleaned = cleaning.clean_text("The library is a place\nof learning and research.")
    assert "The library is a place of learning and research." in cleaned


def test_keeps_paragraph_breaks():
    cleaned = cleaning.clean_text("First paragraph line.\n\nSecond paragraph line.")
    assert "First paragraph line." in cleaned
    assert "Second paragraph line." in cleaned


def test_garbled_ratio():
    assert cleaning.garbled_ratio("normal text") < 0.05
    assert cleaning.garbled_ratio("@@@@@@@@") == 1.0


def test_quality_flags():
    assert "low_confidence" in cleaning.quality_flags("long enough text " * 10, 20)
    assert "short_text" in cleaning.quality_flags("tiny", 95)
    assert "garbled" in cleaning.quality_flags("@@@@" * 40, 95)
    assert cleaning.quality_flags("A reasonable page of text. " * 10, 95) == []


def test_chunking_bounds_and_coverage():
    text = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(20))
    chunks = chunking.chunk_text(text, size=600, overlap=80)
    assert chunks
    assert all(len(chunk.text) <= 700 for chunk in chunks)
    assert chunks[0].text.startswith("Paragraph 0")
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_chunking_splits_oversized_paragraph():
    chunks = chunking.chunk_text("word " * 1000, size=500, overlap=50)
    assert len(chunks) > 1
    assert all(len(chunk.text) <= 520 for chunk in chunks)
