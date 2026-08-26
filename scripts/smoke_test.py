"""MCP 없이 도구 함수를 직접 호출해 응답 계약을 눈으로 보는 스크립트.

pytest가 계약을 자동 검사하지만, 모델이 실제로 무엇을 받는지 사람이 읽어봐야
하네스가 제대로 안내하고 있는지 판단할 수 있다. 특히 next_actions의 문구가
행동을 유도하는지 확인하는 용도다.

    .venv\\Scripts\\python.exe scripts\\smoke_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.stdout.reconfigure(encoding="utf-8")

from doc_mcp import server as S  # noqa: E402
from doc_mcp.harness import ToolFailure  # noqa: E402

DOCS = ROOT / "docs"


def head(title: str) -> None:
    print(f"\n{'=' * 74}\n[{title}]\n{'-' * 74}")


def show(res, *fields: str) -> None:
    print(f"status={res.status}  stage={res.stage}")
    for f in fields:
        value = getattr(res, f)
        text = str(value)
        print(f"  {f} = {text[:200]}{'...' if len(text) > 200 else ''}")
    for a in res.next_actions:
        mark = "!" if a.blocking else "-"
        print(f"  {mark} next: {a.tool} — {a.why}")


def main() -> None:
    head("set_folder")
    show(S.set_folder(folder=str(DOCS)), "file_count", "image_files",
         "extraction_failures", "truncated")

    head("list_documents")
    res = S.list_documents()
    print(f"status={res.status}  count={res.count}  truncated={res.truncated}")
    for f in res.files:
        print(f"  {f.kind:5} {f.path}  ({f.chars}자)")

    head("analyze_structure: 생산계획.pptx")
    st = S.analyze_structure(path="생산계획.pptx")
    show(st, "kind", "warning")
    print(f"  slide_count = {st.structure.get('slide_count')}")

    head("extract_content: 회의록.md (절단 확인)")
    show(S.extract_content(path="회의록.md", max_chars=120, with_line_numbers=True),
         "total_chars", "next_start", "truncated", "content")

    head("search_documents: '적용률 정의'")
    sr = S.search_documents(query="적용률 정의")
    show(sr, "hit_count", "searched_files", "skipped_images")
    for hit in sr.results[:2]:
        print(f"    {hit.file} (score {hit.score}) L{hit.snippets[0].line}")

    head("search_documents: 없는 키워드 (회복 안내 확인)")
    show(S.search_documents(query="존재하지않는키워드zzz"), "hit_count")

    head("build_digest (limit_files=2 — 절단 정직성 확인)")
    show(S.build_digest(limit_files=2, chars_per_file=120), "file_count", "truncated")

    head("오류 계약")
    for label, call in [
        ("루트 밖 경로", lambda: S.extract_content(path="../pyproject.toml")),
        ("없는 파일", lambda: S.extract_content(path="없는파일.md")),
        ("이미지 아님", lambda: S.read_image(path="공정흐름도.svg")),
    ]:
        try:
            call()
            print(f"  ✗ {label}: 차단되지 않았다!")
        except ToolFailure as exc:
            first = exc.render().splitlines()
            print(f"  ✓ {label}: {first[0]}")
            print(f"      {first[1]}")

    head("read_image")
    img = S.read_image(path="불량률추이.png")
    print(f"  {len(img.data)} bytes PNG → LLM에 이미지 블록으로 전달")


if __name__ == "__main__":
    main()
