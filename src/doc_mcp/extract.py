"""파일 → 텍스트 추출.

확장자별로 추출기를 다르게 태운다. 선택 의존성(pypdf 등)이 없으면
그 포맷만 조용히 건너뛰고, 어떤 라이브러리가 없는지 이유를 남긴다.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

# 인코딩 추정 순서. Windows 한글 환경에서 cp949 파일이 흔하다.
_ENCODINGS = ("utf-8-sig", "utf-8", "cp949", "euc-kr", "latin-1")

PLAIN_EXTS = {
    ".txt", ".md", ".markdown", ".rst", ".log",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rb", ".sh", ".sql",
    ".html", ".htm", ".xml", ".css",
}
TABLE_EXTS = {".csv", ".tsv"}
RICH_EXTS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".hwpx"}
# 래스터 이미지: 서버는 글자를 못 읽는다. 이미지 자체를 LLM에게 넘긴다.
RASTER_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
# SVG는 텍스트(XML)이면서 이미지다 — 양쪽 모두에 속한다.
VECTOR_EXTS = {".svg"}
IMAGE_EXTS = RASTER_EXTS | VECTOR_EXTS

# 텍스트로 색인 가능한 확장자
TEXT_EXTS = PLAIN_EXTS | TABLE_EXTS | RICH_EXTS | VECTOR_EXTS
SUPPORTED_EXTS = TEXT_EXTS | IMAGE_EXTS


class ExtractError(Exception):
    pass


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTS


def _read_bytes_as_text(data: bytes) -> str:
    for enc in _ENCODINGS:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _plain(path: Path) -> str:
    return _read_bytes_as_text(path.read_bytes())


def _table(path: Path) -> str:
    """CSV/TSV는 행을 ` | ` 로 이어서 한 줄씩. 검색에도 읽기에도 이 형태가 낫다."""
    text = _read_bytes_as_text(path.read_bytes())
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = csv.reader(io.StringIO(text), delimiter=delim)
    out = []
    for i, row in enumerate(rows):
        out.append(" | ".join(c.strip() for c in row))
        if i > 50_000:
            out.append("... (이하 생략: 행 수 상한 50000 초과)")
            break
    return "\n".join(out)


def _pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ExtractError("pypdf 미설치 (pip install pypdf)") from exc

    reader = PdfReader(str(path))
    parts = []
    for i, page in enumerate(reader.pages, 1):
        try:
            body = page.extract_text() or ""
        except Exception as exc:  # 손상된 페이지 하나가 파일 전체를 죽이지 않게
            body = f"[페이지 추출 실패: {exc}]"
        parts.append(f"--- [p.{i}] ---\n{body}")
    return "\n".join(parts)


def _docx(path: Path) -> str:
    try:
        import docx  # python-docx
    except ImportError as exc:
        raise ExtractError("python-docx 미설치 (pip install python-docx)") from exc

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t_i, table in enumerate(d.tables, 1):
        parts.append(f"--- [표 {t_i}] ---")
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _xlsx(path: Path) -> str:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ExtractError("openpyxl 미설치 (pip install openpyxl)") from exc

    wb = load_workbook(str(path), read_only=True, data_only=True)
    parts = []
    try:
        for ws in wb.worksheets:
            parts.append(f"--- [시트: {ws.title}] ---")
            for r_i, row in enumerate(ws.iter_rows(values_only=True), 1):
                cells = ["" if v is None else str(v) for v in row]
                if not any(c.strip() for c in cells):
                    continue
                parts.append(f"{r_i}: " + " | ".join(cells))
                if r_i > 20_000:
                    parts.append("... (이하 생략: 행 수 상한 20000 초과)")
                    break
    finally:
        wb.close()
    return "\n".join(parts)


def _pptx(path: Path) -> str:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise ExtractError("python-pptx 미설치 (pip install python-pptx)") from exc

    prs = Presentation(str(path))
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        parts.append(f"--- [슬라이드 {i}] ---")
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text)
        notes = getattr(slide, "notes_slide", None)
        if slide.has_notes_slide and notes and notes.notes_text_frame.text.strip():
            parts.append(f"[발표자 노트] {notes.notes_text_frame.text}")
    return "\n".join(parts)


_TAG_RE = re.compile(r"<[^>]+>")


def _hwpx(path: Path) -> str:
    """HWPX는 zip + XML. 태그를 걷어내 본문만 남긴다.

    구형 바이너리 .hwp(v5)는 지원하지 않는다 — 별도 파서가 필요하다.
    """
    parts = []
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if n.startswith("Contents/section"))
        if not names:
            raise ExtractError("HWPX 본문(Contents/section*.xml)을 찾지 못했습니다")
        for name in names:
            xml = z.read(name).decode("utf-8", errors="replace")
            # 문단 경계를 줄바꿈으로 살려둔다.
            xml = xml.replace("</hp:p>", "\n")
            parts.append(_TAG_RE.sub("", xml))
    text = "\n".join(parts)
    return re.sub(r"\n{3,}", "\n\n", text)


def _svg(path: Path) -> str:
    """SVG는 태그를 걷어내 <text>/<title>/<desc> 본문만 남긴다."""
    raw = _read_bytes_as_text(path.read_bytes())
    texts = re.findall(
        r"<(?:text|tspan|title|desc)\b[^>]*>(.*?)</(?:text|tspan|title|desc)>",
        raw,
        flags=re.S | re.I,
    )
    body = "\n".join(_TAG_RE.sub("", t).strip() for t in texts if t.strip())
    return body or "[SVG에 텍스트 노드 없음 — analyze_structure / read_image 로 확인하세요]"


_EXTRACTORS = {
    **{e: _plain for e in PLAIN_EXTS},
    **{e: _table for e in TABLE_EXTS},
    ".pdf": _pdf,
    ".docx": _docx,
    ".xlsx": _xlsx,
    ".xlsm": _xlsx,
    ".pptx": _pptx,
    ".hwpx": _hwpx,
    ".svg": _svg,
}


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in RASTER_EXTS:
        raise ExtractError(
            f"{ext}는 이미지입니다. 텍스트 추출 대신 read_image / analyze_structure 를 쓰세요."
        )
    fn = _EXTRACTORS.get(ext)
    if fn is None:
        raise ExtractError(f"지원하지 않는 확장자: {ext or '(없음)'}")
    try:
        return fn(path)
    except ExtractError:
        raise
    except Exception as exc:
        raise ExtractError(f"{type(exc).__name__}: {exc}") from exc
