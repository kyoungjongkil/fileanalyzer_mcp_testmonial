"""파일 '구조' 분석.

요약은 LLM이 한다. 이 모듈은 LLM이 셀 수 없는 것 — 페이지 수, 헤딩 트리,
슬라이드 구성, 시트 크기, SVG 레이어 — 을 결정적으로 계산해서 넘긴다.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .extract import ExtractError, RASTER_EXTS


def _stat(path: Path) -> dict[str, Any]:
    st = path.stat()
    return {
        "file": path.name,
        "ext": path.suffix.lower(),
        "size_bytes": st.st_size,
        "size_human": _human(st.st_size),
        "modified": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
    }


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024
    return f"{n}"


# --------------------------------------------------------------------------- PDF


def _pdf(path: Path) -> dict[str, Any]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ExtractError("pypdf 미설치 (uv pip install pypdf)") from exc

    reader = PdfReader(str(path))
    info: dict[str, Any] = {"kind": "pdf", "encrypted": reader.is_encrypted}

    meta = reader.metadata or {}
    info["metadata"] = {
        k.lstrip("/"): str(v)
        for k, v in meta.items()
        if v is not None and str(v).strip()
    }

    pages = []
    total_chars = 0
    for i, page in enumerate(reader.pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        total_chars += len(text)
        box = page.mediabox
        images = 0
        try:
            res = page.get("/Resources") or {}
            xobj = res.get("/XObject")
            if xobj is not None:
                xobj = xobj.get_object()
                images = sum(
                    1 for v in xobj.values() if v.get_object().get("/Subtype") == "/Image"
                )
        except Exception:
            pass
        pages.append(
            {
                "page": i,
                "chars": len(text),
                "images": images,
                "size_pt": [round(float(box.width), 1), round(float(box.height), 1)],
                "first_line": next((ln.strip() for ln in text.splitlines() if ln.strip()), ""),
            }
        )

    info["page_count"] = len(pages)
    info["total_chars"] = total_chars
    info["pages"] = pages

    # 목차(북마크)
    try:
        outline = _pdf_outline(reader.outline, reader)
    except Exception:
        outline = []
    info["outline"] = outline

    avg = total_chars / max(len(pages), 1)
    if avg < 50:
        info["warning"] = (
            "페이지당 평균 텍스트가 매우 적습니다. 스캔 이미지 PDF일 가능성이 높습니다 "
            "— 텍스트 추출로는 내용을 얻을 수 없고 OCR이 필요합니다."
        )
    return info


def _pdf_outline(items, reader, depth: int = 0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if depth > 4:
        return out
    for item in items or []:
        if isinstance(item, list):
            out.extend(_pdf_outline(item, reader, depth + 1))
            continue
        title = getattr(item, "title", None)
        if not title:
            continue
        entry: dict[str, Any] = {"level": depth, "title": str(title)}
        try:
            entry["page"] = reader.get_destination_page_number(item) + 1
        except Exception:
            pass
        out.append(entry)
    return out


# -------------------------------------------------------------------------- DOCX

_HEADING_RE = re.compile(r"(?:heading|제목)\s*(\d+)", re.I)


def _docx(path: Path) -> dict[str, Any]:
    try:
        import docx
    except ImportError as exc:
        raise ExtractError("python-docx 미설치 (uv pip install python-docx)") from exc

    d = docx.Document(str(path))
    cp = d.core_properties
    info: dict[str, Any] = {
        "kind": "docx",
        "metadata": {
            k: (v.isoformat(timespec="seconds") if hasattr(v, "isoformat") else str(v))
            for k, v in (
                ("title", cp.title),
                ("author", cp.author),
                ("last_modified_by", cp.last_modified_by),
                ("created", cp.created),
                ("modified", cp.modified),
                ("revision", cp.revision),
            )
            if v
        },
    }

    headings: list[dict[str, Any]] = []
    para_count = 0
    chars = 0
    for p in d.paragraphs:
        text = p.text.strip()
        if text:
            para_count += 1
            chars += len(text)
        style = (p.style.name or "") if p.style is not None else ""
        m = _HEADING_RE.search(style)
        if m and text:
            headings.append({"level": int(m.group(1)), "title": text})
        elif style.lower() in {"title", "제목"} and text:
            headings.append({"level": 0, "title": text})

    info["outline"] = headings
    info["paragraphs"] = para_count
    info["total_chars"] = chars
    info["sections"] = len(d.sections)
    info["tables"] = [
        {"index": i, "rows": len(t.rows), "cols": len(t.columns)}
        for i, t in enumerate(d.tables, 1)
    ]
    try:
        info["inline_images"] = len(d.inline_shapes)
    except Exception:
        info["inline_images"] = None
    return info


# -------------------------------------------------------------------------- PPTX


def _pptx(path: Path) -> dict[str, Any]:
    try:
        from pptx import Presentation
        from pptx.util import Emu
    except ImportError as exc:
        raise ExtractError("python-pptx 미설치 (uv pip install python-pptx)") from exc

    prs = Presentation(str(path))
    info: dict[str, Any] = {
        "kind": "pptx",
        "slide_size": [
            round(Emu(prs.slide_width).inches, 2),
            round(Emu(prs.slide_height).inches, 2),
        ],
        "slide_count": len(prs.slides),
    }

    slides = []
    for i, slide in enumerate(prs.slides, 1):
        title = ""
        if slide.shapes.title is not None:
            title = slide.shapes.title.text.strip()
        kinds: dict[str, int] = {}
        chars = 0
        for shape in slide.shapes:
            name = str(shape.shape_type).split(" (")[0].lower()
            kinds[name] = kinds.get(name, 0) + 1
            if shape.has_text_frame:
                chars += len(shape.text_frame.text)
        notes = ""
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        slides.append(
            {
                "slide": i,
                "layout": slide.slide_layout.name,
                "title": title,
                "shapes": kinds,
                "text_chars": chars,
                "notes_chars": len(notes),
            }
        )
    info["slides"] = slides
    return info


# -------------------------------------------------------------------------- XLSX


def _xlsx(path: Path) -> dict[str, Any]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ExtractError("openpyxl 미설치 (uv pip install openpyxl)") from exc

    wb = load_workbook(str(path), read_only=True, data_only=True)
    sheets = []
    try:
        for ws in wb.worksheets:
            header = []
            for row in ws.iter_rows(min_row=1, max_row=1, values_only=True):
                header = ["" if v is None else str(v) for v in row]
                break
            sheets.append(
                {
                    "name": ws.title,
                    "max_row": ws.max_row,
                    "max_col": ws.max_column,
                    "header_row": header,
                }
            )
    finally:
        wb.close()
    return {"kind": "xlsx", "sheet_count": len(sheets), "sheets": sheets}


# --------------------------------------------------------------------------- SVG

_NS_RE = re.compile(r"\{.*?\}")


def _svg(path: Path) -> dict[str, Any]:
    raw = path.read_bytes().decode("utf-8", errors="replace")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ExtractError(f"SVG 파싱 실패: {exc}") from exc

    counts: dict[str, int] = {}
    texts: list[str] = []
    layers: list[str] = []
    embedded = 0
    for el in root.iter():
        tag = _NS_RE.sub("", el.tag)
        counts[tag] = counts.get(tag, 0) + 1
        if tag in {"text", "tspan", "title", "desc"}:
            t = "".join(el.itertext()).strip()
            if t:
                texts.append(t)
        if tag == "g":
            label = (
                el.get("id")
                or el.get("{http://www.inkscape.org/namespaces/inkscape}label")
                or ""
            )
            if label:
                layers.append(label)
        if tag == "image":
            embedded += 1

    return {
        "kind": "svg",
        "width": root.get("width"),
        "height": root.get("height"),
        "viewBox": root.get("viewBox"),
        "element_counts": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
        "total_elements": sum(counts.values()),
        "layers": layers,
        "embedded_images": embedded,
        "text_nodes": texts[:100],
        "text_node_count": len(texts),
    }


# ------------------------------------------------------------------------ RASTER


def _raster(path: Path) -> dict[str, Any]:
    try:
        from PIL import Image as PILImage
    except ImportError as exc:
        raise ExtractError("Pillow 미설치 (uv pip install pillow)") from exc

    with PILImage.open(path) as im:
        info: dict[str, Any] = {
            "kind": "raster_image",
            "format": im.format,
            "mode": im.mode,
            "width": im.width,
            "height": im.height,
            "megapixels": round(im.width * im.height / 1_000_000, 2),
            "has_alpha": im.mode in {"RGBA", "LA", "PA"} or "transparency" in im.info,
            "dpi": im.info.get("dpi"),
            "n_frames": getattr(im, "n_frames", 1),
        }
        # PNG tEXt 청크 / 일반 텍스트성 메타
        text_meta = {
            k: str(v)[:300]
            for k, v in im.info.items()
            if isinstance(v, str) and k.lower() not in {"transparency"}
        }
        if text_meta:
            info["embedded_text"] = text_meta
        try:
            exif = im.getexif()
            if exif:
                from PIL.ExifTags import TAGS

                info["exif"] = {
                    TAGS.get(k, str(k)): str(v)[:200] for k, v in list(exif.items())[:20]
                }
        except Exception:
            pass

    info["note"] = (
        "이미지 안의 글자·도표는 서버가 읽지 못합니다. "
        "read_image 도구로 이미지를 직접 전달받아 눈으로 확인하세요."
    )
    return info


# ------------------------------------------------------------------------ 기타


def _markdown(path: Path) -> dict[str, Any]:
    from .extract import extract_text

    text = extract_text(path)
    outline = [
        {"level": len(m.group(1)), "title": m.group(2).strip()}
        for m in re.finditer(r"^(#{1,6})\s+(.+)$", text, flags=re.M)
    ]
    return {
        "kind": "markdown",
        "lines": text.count("\n") + 1,
        "total_chars": len(text),
        "outline": outline,
    }


def _hwpx(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
    return {
        "kind": "hwpx",
        "sections": sum(1 for n in names if n.startswith("Contents/section")),
        "embedded_binaries": sum(1 for n in names if n.startswith("BinData/")),
        "entries": len(names),
    }


def _generic_text(path: Path) -> dict[str, Any]:
    from .extract import extract_text

    text = extract_text(path)
    return {
        "kind": "text",
        "lines": text.count("\n") + 1,
        "total_chars": len(text),
        "preview": text[:500],
    }


_ANALYZERS = {
    ".pdf": _pdf,
    ".docx": _docx,
    ".pptx": _pptx,
    ".xlsx": _xlsx,
    ".xlsm": _xlsx,
    ".svg": _svg,
    ".md": _markdown,
    ".markdown": _markdown,
    ".hwpx": _hwpx,
}


def analyze(path: Path) -> dict[str, Any]:
    ext = path.suffix.lower()
    fn = _ANALYZERS.get(ext)
    if fn is None:
        fn = _raster if ext in RASTER_EXTS else _generic_text
    result = _stat(path)
    result.update(fn(path))
    return result
