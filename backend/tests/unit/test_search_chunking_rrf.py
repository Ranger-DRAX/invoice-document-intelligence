"""Unit tests for document chunking and Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

from app.schemas.document_text import DocumentText, PageText, SheetText
from app.search.chunking import chunk_document_text
from app.search.hybrid import reciprocal_rank_fusion


def test_chunk_by_page_and_split_long_pages() -> None:
    """Short pages stay single chunks; long pages split into ~500-token overlapping chunks."""
    long_text = " ".join(f"word{i}" for i in range(1100))
    doc = DocumentText(
        source_type="pdf_digital",
        pages=[
            PageText(page_no=1, method="text_layer", text="Invoice INV-1 Total 100.00"),
            PageText(page_no=2, method="text_layer", text="   "),  # blank skipped
            PageText(page_no=3, method="text_layer", text=long_text),
        ],
    )
    chunks = chunk_document_text(doc, max_tokens=500, overlap_tokens=50)
    assert len(chunks) == 4  # 1 from page 1 + 3 from 1100-word page 3
    assert chunks[0].page_no == 1
    assert chunks[1].page_no == 3
    assert chunks[2].page_no == 3
    assert chunks[3].page_no == 3
    assert [c.chunk_no for c in chunks] == [0, 1, 2, 3]


def test_chunk_spreadsheets_includes_sheet_name() -> None:
    """Spreadsheet sheets produce chunks labeled with sheet name."""
    doc = DocumentText(
        source_type="spreadsheet",
        sheets=[SheetText(name="LineItems", header_row=0, text="Item | Qty\nGloves | 5")],
    )
    chunks = chunk_document_text(doc)
    assert len(chunks) == 1
    assert "[Sheet: LineItems]" in chunks[0].text


def test_reciprocal_rank_fusion_merges_and_rewards_overlap() -> None:
    """Documents appearing high in both keyword and semantic lists rank first."""
    keyword = ["doc-a", "doc-b", "doc-c"]
    semantic = ["doc-b", "doc-d", "doc-a"]
    merged = reciprocal_rank_fusion(keyword, semantic, k=60)

    scores = dict(merged)
    # doc-a: 1/61 + 1/63, doc-b: 1/62 + 1/61 -> doc-b slightly ahead of doc-a, both ahead of c/d
    assert merged[0][0] in {"doc-a", "doc-b"}
    assert set(x[0] for x in merged[:2]) == {"doc-a", "doc-b"}
    assert scores["doc-b"] > scores["doc-c"]
    assert scores["doc-a"] > scores["doc-d"]
