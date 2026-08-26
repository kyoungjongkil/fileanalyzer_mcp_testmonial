"""도메인 로직 테스트 — 추출·구조 분석·검색·경로 안전성.

하네스 계약과 분리한다. 여기가 깨지면 파싱 문제, test_harness가 깨지면 규약 문제다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from doc_mcp.extract import RASTER_EXTS, TEXT_EXTS, ExtractError, extract_text
from doc_mcp.index import DocIndex
from doc_mcp.paths import FolderNotFound, OutsideRoot, RootNotSet, RootState
from doc_mcp.structure import analyze


# ------------------------------------------------------------------ 추출


@pytest.mark.parametrize(
    "name, must_contain",
    [
        ("회의록.md", "적용률"),
        ("품질점검보고서.docx", "품질 점검 보고서"),
        ("생산계획.pptx", "핵심 지표"),
        ("생산집계.xlsx", "월별집계"),
        ("inspection.pdf", "Quality Inspection"),
        ("공정흐름도.svg", "입고"),
    ],
)
def test_extract_each_format(docs_dir: Path, name: str, must_contain: str) -> None:
    text = extract_text(docs_dir / name)
    assert must_contain in text


def test_docx_includes_table_cells(docs_dir: Path) -> None:
    """표 안의 값이 빠지면 요약이 숫자를 놓친다."""
    text = extract_text(docs_dir / "품질점검보고서.docx")
    assert "94.1%" in text


def test_pptx_includes_speaker_notes(docs_dir: Path) -> None:
    text = extract_text(docs_dir / "생산계획.pptx")
    assert "발표자 노트" in text


def test_raster_extract_is_refused_with_guidance(docs_dir: Path) -> None:
    """이미지를 텍스트로 열려 하면, 대신 뭘 쓰라는 안내가 있어야 한다."""
    with pytest.raises(ExtractError) as err:
        extract_text(docs_dir / "불량률추이.png")
    assert "read_image" in str(err.value)


def test_raster_and_text_ext_sets_are_disjoint() -> None:
    assert not (RASTER_EXTS & TEXT_EXTS)


# ------------------------------------------------------------------ 구조


def test_pdf_structure_counts_pages(docs_dir: Path) -> None:
    st = analyze(docs_dir / "inspection.pdf")
    assert st["kind"] == "pdf"
    assert st["page_count"] == 1
    assert st["pages"][0]["chars"] > 0


def test_docx_outline_is_hierarchical(docs_dir: Path) -> None:
    st = analyze(docs_dir / "품질점검보고서.docx")
    levels = [h["level"] for h in st["outline"]]
    titles = [h["title"] for h in st["outline"]]
    assert "1.1 점검 범위" in titles
    assert max(levels) >= 2, "하위 헤딩 레벨이 잡히지 않았다"


def test_pptx_structure_reports_notes(docs_dir: Path) -> None:
    st = analyze(docs_dir / "생산계획.pptx")
    assert st["slide_count"] == 3
    assert any(s["notes_chars"] > 0 for s in st["slides"])


def test_xlsx_structure_reports_headers(docs_dir: Path) -> None:
    st = analyze(docs_dir / "생산집계.xlsx")
    assert st["sheet_count"] == 2
    assert "적용률" in st["sheets"][0]["header_row"]


def test_svg_structure_reports_layers(docs_dir: Path) -> None:
    st = analyze(docs_dir / "공정흐름도.svg")
    assert st["layers"] == ["배경", "공정단계"]
    assert st["viewBox"] == "0 0 600 200"


def test_raster_structure_warns_about_unreadable_text(docs_dir: Path) -> None:
    st = analyze(docs_dir / "불량률추이.png")
    assert st["kind"] == "raster_image"
    assert st["width"] == 640
    assert "read_image" in st["note"]


def test_scanned_pdf_gets_warning(tmp_path: Path) -> None:
    """텍스트 레이어가 없는 PDF는 조용히 빈 결과를 주면 안 된다."""
    pytest.importorskip("pypdf")
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    target = tmp_path / "scan.pdf"
    with target.open("wb") as fh:
        writer.write(fh)

    st = analyze(target)
    assert "warning" in st
    assert "스캔" in st["warning"]


# ------------------------------------------------------------------ 검색


def test_search_ranks_and_anchors(docs_dir: Path) -> None:
    idx = DocIndex()
    idx.scan(docs_dir)
    hits = idx.search("적용률 정의")
    assert hits, "적용률이 여러 문서에 있는데 검색되지 않았다"
    assert hits[0]["snippets"][0]["line"] >= 1
    assert "적용률" in hits[0]["matched_terms"]


def test_search_skips_images(docs_dir: Path) -> None:
    idx = DocIndex()
    idx.scan(docs_dir)
    assert all(not h["file"].endswith(".png") for h in idx.search("불량률"))


def test_search_strips_korean_particle(docs_dir: Path) -> None:
    """'적용률의'처럼 조사가 붙어도 찾아야 한다."""
    idx = DocIndex()
    idx.scan(docs_dir)
    assert idx.search("적용률의")


def test_empty_query_raises(docs_dir: Path) -> None:
    idx = DocIndex()
    idx.scan(docs_dir)
    with pytest.raises(ValueError):
        idx.search("!!")


def test_index_reuses_cache_when_unchanged(docs_dir: Path) -> None:
    idx = DocIndex()
    first = idx.scan(docs_dir)
    second = idx.scan(docs_dir)
    md = "회의록.md"
    assert first.entries[md] is second.entries[md], "mtime이 같은데 재파싱했다"


# ------------------------------------------------------------------ 경로 안전


def test_root_required_before_resolve() -> None:
    with pytest.raises(RootNotSet):
        RootState().resolve("아무거나.md")


def test_missing_folder_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(FolderNotFound):
        RootState().set(str(tmp_path / "없는폴더"))


def test_file_as_folder_is_rejected(docs_dir: Path) -> None:
    with pytest.raises(FolderNotFound):
        RootState().set(str(docs_dir / "회의록.md"))


@pytest.mark.parametrize(
    "attempt",
    ["../pyproject.toml", "..\\pyproject.toml", "../../CLAUDE.md"],
)
def test_path_traversal_is_blocked(docs_dir: Path, attempt: str) -> None:
    state = RootState()
    state.set(str(docs_dir))
    with pytest.raises(OutsideRoot):
        state.resolve(attempt)


def test_absolute_path_outside_root_is_blocked(docs_dir: Path) -> None:
    state = RootState()
    state.set(str(docs_dir))
    with pytest.raises(OutsideRoot):
        state.resolve(str(docs_dir.parent / "pyproject.toml"))
