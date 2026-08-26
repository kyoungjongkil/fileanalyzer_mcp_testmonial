"""이미지를 LLM에게 '이미지로' 넘기기 위한 준비.

png 안의 글자·도표는 서버가 읽지 못한다. OCR을 붙이는 대신 이미지를 축소해
MCP 응답으로 실어 보내고, 멀티모달 LLM이 직접 보게 한다.
"""

from __future__ import annotations

import io
from pathlib import Path

from .extract import ExtractError, RASTER_EXTS

# 토큰 낭비를 막기 위한 기본 상한. 1568px 근처가 Claude의 실효 해상도 상한이다.
DEFAULT_MAX_DIM = 1400


def render_for_llm(path: Path, max_dim: int = DEFAULT_MAX_DIM) -> tuple[bytes, str]:
    """(이미지 바이트, 포맷) 반환. 필요하면 축소하고 알파는 흰 배경에 합성."""
    ext = path.suffix.lower()
    if ext not in RASTER_EXTS:
        raise ExtractError(
            f"{ext}는 래스터 이미지가 아닙니다. "
            "SVG는 analyze_structure / extract_content(raw=True)로 소스를 확인하세요."
        )
    try:
        from PIL import Image as PILImage
    except ImportError as exc:
        raise ExtractError("Pillow 미설치 (uv pip install pillow)") from exc

    with PILImage.open(path) as im:
        im.load()
        if im.mode in {"RGBA", "LA", "PA", "P"}:
            im = im.convert("RGBA")
            bg = PILImage.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")

        if max(im.size) > max_dim:
            ratio = max_dim / max(im.size)
            im = im.resize(
                (max(1, int(im.width * ratio)), max(1, int(im.height * ratio))),
                PILImage.LANCZOS,
            )

        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), "png"
