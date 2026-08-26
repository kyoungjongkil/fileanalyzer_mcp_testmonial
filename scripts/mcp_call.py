"""file-analyzer MCP 서버에 stdio로 접속해 도구를 호출하는 CLI.

Claude Code가 서버에 붙는 것과 동일한 경로(MCP 프로토콜)를 탄다.
세션에 서버가 아직 등록되지 않았을 때, 또는 서버 동작을 직접 확인할 때 쓴다.

    python scripts\\mcp_call.py <폴더> <도구명> [key=value ...]

예)
    python scripts\\mcp_call.py "C:\\문서" list_documents
    python scripts\\mcp_call.py "C:\\문서" analyze_structure path=보고서.xlsx
    python scripts\\mcp_call.py "C:\\문서" extract_content path=보고서.xlsx max_chars=20000
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"


def coerce(value: str):
    """key=value 문자열을 도구 인자 타입에 맞게 변환."""
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        return int(value)
    except ValueError:
        return value


async def run(folder: str, tool: str, kwargs: dict) -> None:
    params = StdioServerParameters(
        command=str(PYTHON),
        args=["-m", "doc_mcp.server"],
        env={"PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "utf-8"},
        cwd=str(ROOT),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # 어떤 도구든 폴더 지정이 선행되어야 한다.
            res = await session.call_tool("set_folder", {"folder": folder})
            if getattr(res, "is_error", False):
                print(res.content[0].text)
                return

            # save_to 는 이 CLI 전용 옵션이라 서버로 넘기지 않는다.
            save_to = kwargs.pop("save_to", None)

            res = await session.call_tool(tool, kwargs)
            for i, block in enumerate(res.content):
                text = getattr(block, "text", None)
                if text is not None:
                    print(text)
                    continue
                # 이미지 블록은 파일로 떨궈야 사람이/도구가 볼 수 있다.
                import base64

                data = base64.b64decode(getattr(block, "data", ""))
                out = Path(save_to or f"mcp_image_{i}.png")
                out.write_bytes(data)
                print(f"[{block.type} 블록 {len(data)} bytes -> {out}]")


def main() -> None:
    if len(sys.argv) < 3:
        print(__doc__)
        raise SystemExit(1)
    folder, tool = sys.argv[1], sys.argv[2]
    kwargs = {}
    for arg in sys.argv[3:]:
        k, _, v = arg.partition("=")
        kwargs[k] = coerce(v)
    asyncio.run(run(folder, tool, kwargs))


if __name__ == "__main__":
    main()
