"""테스트 공용 픽스처.

샘플 문서가 없으면 만들어 둔다. 포맷별 추출은 진짜 파일이 있어야 검증된다.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


@pytest.fixture(scope="session")
def docs_dir() -> Path:
    expected = {
        "회의록.md",
        "품질점검보고서.docx",
        "생산계획.pptx",
        "생산집계.xlsx",
        "inspection.pdf",
        "공정흐름도.svg",
        "불량률추이.png",
        "첨부_협력사회신.md",
    }
    if not expected <= {p.name for p in DOCS.glob("*")}:
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "make_samples.py")],
            check=True,
            capture_output=True,
        )
    return DOCS


@pytest.fixture()
def server(docs_dir: Path):
    """폴더가 지정된 상태의 서버 모듈.

    서버는 모듈 전역 상태(roots·index)를 쓴다. 테스트마다 다시 지정해 순서
    의존성을 없앤다.
    """
    from doc_mcp import server as S

    S.set_folder(str(docs_dir))
    return S
