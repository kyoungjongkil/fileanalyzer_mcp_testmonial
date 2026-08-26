"""서버를 stdio로 띄워 실제 MCP 프로토콜로 붙어보는 테스트.

Claude/Codex에 등록하기 전에 이게 통과해야 한다. 여기서 실패하면 등록해도
"서버 연결 실패"만 보게 된다.

pytest는 파이썬 함수를 직접 부르므로 **프로토콜 계층은 검사하지 못한다.**
outputSchema 생성, 주석(readOnly) 전달, 이미지 블록 인코딩은 여기서만 확인된다.

    .venv\\Scripts\\python.exe scripts\\mcp_client_test.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
DOCS = ROOT / "docs"

problems: list[str] = []


def check(ok: bool, msg: str) -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {msg}")
    if not ok:
        problems.append(msg)


def _out_schema(tool):
    """mcp 2.x는 output_schema, 1.x는 outputSchema."""
    return getattr(tool, "output_schema", None) or getattr(tool, "outputSchema", None)


def _in_schema(tool):
    return getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None) or {}


def _structured(result):
    """mcp 2.x는 structured_content, 1.x는 structuredContent."""
    return (
        getattr(result, "structured_content", None)
        or getattr(result, "structuredContent", None)
        or {}
    )


def _read_only(tool) -> bool:
    ann = tool.annotations
    if ann is None:
        return False
    return bool(
        getattr(ann, "read_only_hint", None) or getattr(ann, "readOnlyHint", None)
    )


async def main() -> None:
    params = StdioServerParameters(
        command=str(PYTHON),
        args=["-m", "doc_mcp.server", "--root", str(DOCS)],
        env={"PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"},
        cwd=str(ROOT),
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"\n서버 연결 OK: {init.server_info.name}\n")

            tools = (await session.list_tools()).tools
            print(f"[도구 {len(tools)}개 선언]")
            for t in tools:
                schema = "outputSchema O" if _out_schema(t) else "outputSchema X"
                print(f"  - {t.name:18} readOnly={_read_only(t)!s:<5} {schema}")

            print("\n[하네스 규약 — 프로토콜 계층]")
            check(all(_read_only(t) for t in tools), "모든 도구가 readOnly로 선언됐다")
            check(
                all(_out_schema(t) for t in tools if t.name != "read_image"),
                "read_image를 뺀 모든 도구에 outputSchema가 있다",
            )
            check(
                all(
                    "params" not in (_in_schema(t).get("properties") or {})
                    for t in tools
                ),
                "인자 스키마가 params로 중첩되지 않았다",
            )
            check(all(t.description for t in tools), "모든 도구에 설명이 있다")

            print("\n[응답 계약]")
            res = await session.call_tool("folder_status", {})
            data = _structured(res)
            check("status" in data and "stage" in data, "status·stage가 실려 온다")
            check(bool(data.get("next_actions")), "next_actions가 실려 온다")

            res = await session.call_tool(
                "extract_content", {"path": "회의록.md", "max_chars": 100}
            )
            data = _structured(res)
            check(data.get("truncated") is True, "절단이 truncated=True로 보고된다")
            check(
                bool(data.get("content_notice")),
                "본문 응답에 경계 문구(content_notice)가 붙는다",
            )

            print("\n[이미지 블록]")
            res = await session.call_tool("read_image", {"path": "불량률추이.png"})
            block = res.content[0]
            mime = getattr(block, "mime_type", None) or getattr(block, "mimeType", "?")
            check(
                block.type == "image" and mime == "image/png",
                f"이미지 블록으로 전달된다 ({mime})",
            )

            print("\n[오류 계약]")
            res = await session.call_tool(
                "extract_content", {"path": "../pyproject.toml"}
            )
            text = res.content[0].text if res.content else ""
            is_error = getattr(res, "is_error", getattr(res, "isError", None))
            check(bool(is_error), "루트 밖 접근이 오류로 표시된다")
            check("[OUTSIDE_ROOT]" in text, "원인 코드가 메시지에 들어 있다")
            check("복구 방법:" in text, "복구 방법이 메시지에 들어 있다")
            if text:
                print(f"        {text.splitlines()[0][:100]}")

    if problems:
        print(f"\n실패 {len(problems)}건")
        raise SystemExit(1)
    print("\n프로토콜 계층 규약 위반 없음")


if __name__ == "__main__":
    asyncio.run(main())
