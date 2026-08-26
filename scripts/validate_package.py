"""하네스 규약 정적 검사기.

pytest는 "동작"을 검사한다. 이 스크립트는 **선언**을 검사한다 — 새 도구에
`annotations`나 `@guard`를 붙이는 걸 잊었을 때, 도메인 모듈이 하네스를
거꾸로 import했을 때처럼 실행해 봐도 티가 안 나는 규약 위반을 잡는다.

    .venv\\Scripts\\python.exe scripts\\validate_package.py
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "doc_mcp"
sys.stdout.reconfigure(encoding="utf-8")

#: 도메인 모듈은 하네스를 import하면 안 된다 (AGENTS.md §2)
DOMAIN_MODULES = ("extract", "structure", "index", "images", "paths")
HARNESS_MODULES = ("server", "harness")

#: 하네스 규약 예외 — 이미지 블록을 반환해야 하므로 Pydantic 모델을 못 쓴다
MODEL_RETURN_EXEMPT = {"read_image"}

problems: list[str] = []
notes: list[str] = []


def fail(msg: str) -> None:
    problems.append(msg)


def note(msg: str) -> None:
    notes.append(msg)


def _decorator_names(node: ast.FunctionDef) -> list[str]:
    out = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name):
            out.append(target.id)
        elif isinstance(target, ast.Attribute):
            out.append(target.attr)
    return out


def _tool_call(node: ast.FunctionDef) -> ast.Call | None:
    for dec in node.decorator_list:
        if (
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "tool"
        ):
            return dec
    return None


# --------------------------------------------------------------- 1. 도구 선언


def check_tools() -> None:
    tree = ast.parse((SRC / "server.py").read_text(encoding="utf-8"))
    tools = 0

    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        call = _tool_call(node)
        if call is None:
            continue
        tools += 1
        name = node.name
        kwargs = {kw.arg for kw in call.keywords}

        if "name" not in kwargs:
            fail(f"{name}: @mcp.tool(name=...)이 없다")
        if "annotations" not in kwargs:
            fail(f"{name}: @mcp.tool(annotations=read_only(...))이 없다")
        else:
            ann = next(kw.value for kw in call.keywords if kw.arg == "annotations")
            is_read_only = (
                isinstance(ann, ast.Call)
                and isinstance(ann.func, ast.Name)
                and ann.func.id == "read_only"
            )
            if not is_read_only:
                fail(f"{name}: 이 서버의 도구는 전부 read_only(...)여야 한다")

        if "guard" not in _decorator_names(node):
            fail(f"{name}: @guard가 없다 — 오류가 스택트레이스로 샌다")

        if not ast.get_docstring(node):
            fail(f"{name}: docstring이 없다")

        ret = node.returns
        ret_name = getattr(ret, "id", None) or getattr(ret, "attr", None)
        if name in MODEL_RETURN_EXEMPT:
            note(f"{name}: 모델 반환 예외 (이미지 블록)")
        elif not (ret_name and ret_name.endswith("Response")):
            fail(f"{name}: BaseResponse 계열 모델을 반환해야 한다 (현재: {ret_name})")

        for arg in node.args.args + node.args.kwonlyargs:
            ann_src = ast.unparse(arg.annotation) if arg.annotation else ""
            if not ann_src.startswith("Annotated["):
                fail(f"{name}.{arg.arg}: Annotated[..., Field(description=)]가 아니다")
            elif "description=" not in ann_src:
                fail(f"{name}.{arg.arg}: Field에 description이 없다")

    if tools == 0:
        fail("server.py에서 도구를 하나도 찾지 못했다")
    else:
        note(f"도구 {tools}개 선언 확인")


# ------------------------------------------------------------- 2. 의존 방향


def check_layering() -> None:
    for mod in DOMAIN_MODULES:
        path = SRC / f"{mod}.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                target = node.module.lstrip(".")
                if target in HARNESS_MODULES:
                    fail(
                        f"{mod}.py가 {target}를 import한다 — 도메인은 하네스를 "
                        "모르는 상태여야 단독 테스트가 가능하다"
                    )
    note(f"의존 방향 확인 (도메인 {len(DOMAIN_MODULES)}개)")


# ------------------------------------------------------------- 3. 오류 코드


def check_failure_codes() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from doc_mcp.harness import FAILURE_CODES

    tree = ast.parse((SRC / "server.py").read_text(encoding="utf-8"))
    used: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "ToolFailure"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            used.add(node.args[0].value)

    unknown = used - set(FAILURE_CODES)
    if unknown:
        fail(f"FAILURE_CODES에 없는 코드를 쓴다: {sorted(unknown)}")

    unused = set(FAILURE_CODES) - used
    if unused:
        note(f"등록됐지만 아직 안 쓰는 코드: {sorted(unused)}")
    note(f"오류 코드 {len(used)}종 사용")


# --------------------------------------------------------- 4. 문서 · 샘플


def check_docs_and_samples() -> None:
    for name in ("AGENTS.md", "CLAUDE.md", "README.md"):
        if not (ROOT / name).exists():
            fail(f"{name}이 없다")

    docs = ROOT / "docs"
    if not docs.is_dir():
        fail("docs/ 샘플 폴더가 없다")
        return
    exts = {p.suffix.lower() for p in docs.iterdir() if p.is_file()}
    required = {".pdf", ".docx", ".pptx", ".xlsx", ".svg", ".png", ".md"}
    missing = required - exts
    if missing:
        fail(
            f"샘플이 없는 포맷: {sorted(missing)} — "
            "scripts/make_samples.py를 실행하세요"
        )
    else:
        note(f"샘플 포맷 {len(required)}종 확인")


# ------------------------------------------------------------ 5. 등록 설정


def check_mcp_json() -> None:
    cfg_path = ROOT / ".mcp.json"
    if not cfg_path.exists():
        fail(".mcp.json이 없다")
        return
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    def here(value: str) -> Path:
        """상대경로는 프로젝트 루트 기준. 공개 저장소라 절대경로를 쓰지 않는다."""
        p = Path(value)
        return p if p.is_absolute() else ROOT / p

    for name, entry in cfg.get("mcpServers", {}).items():
        raw_command = entry.get("command", "")
        if Path(raw_command).is_absolute():
            fail(
                f".mcp.json[{name}]: command가 절대경로다 — {raw_command}. "
                "다른 사람이 클론하면 동작하지 않는다. 루트 기준 상대경로를 쓰세요"
            )
        if not here(raw_command).exists():
            fail(f".mcp.json[{name}]: command 경로가 없다 — {raw_command}")

        pythonpath = entry.get("env", {}).get("PYTHONPATH", "")
        if not pythonpath:
            fail(f".mcp.json[{name}]: PYTHONPATH가 없으면 -m doc_mcp.server가 안 먹는다")
        elif not (here(pythonpath) / "doc_mcp" / "server.py").exists():
            fail(f".mcp.json[{name}]: PYTHONPATH가 src를 가리키지 않는다 — {pythonpath}")

        args = entry.get("args", [])
        if "--root" in args:
            target = args[args.index("--root") + 1]
            if not here(target).is_dir():
                fail(f".mcp.json[{name}]: --root 폴더가 없다 — {target}")
    note(f".mcp.json 서버 {len(cfg.get('mcpServers', {}))}개 확인")



# ------------------------------------------------------- 6. README 자산 동기화


def check_readme_assets() -> None:
    """assets/*.svg가 생성기 출력과 일치하는지.

    라이트·다크 두 벌은 손으로 고치면 반드시 어긋난다. 생성기를 다시 돌려
    현재 파일과 대조한다.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import make_readme_assets as gen
    except Exception as exc:
        fail(f"make_readme_assets.py를 불러올 수 없다: {exc}")
        return

    stale = []
    for name, fn in gen.BUILDERS.items():
        for theme, palette in (("light", gen.LIGHT), ("dark", gen.DARK)):
            target = ROOT / "assets" / f"{name}-{theme}.svg"
            if not target.exists():
                fail(f"assets/{name}-{theme}.svg가 없다")
                continue
            if target.read_text(encoding="utf-8") != fn(palette):
                stale.append(target.name)
    if stale:
        fail(
            f"assets가 생성기와 다르다: {stale} — "
            "scripts/make_readme_assets.py를 다시 실행하세요"
        )
    else:
        note(f"README 자산 {len(gen.BUILDERS) * 2}개 동기화 확인")

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name in gen.BUILDERS:
        for theme in ("light", "dark"):
            if f"assets/{name}-{theme}.svg" not in readme:
                fail(f"README가 assets/{name}-{theme}.svg를 참조하지 않는다")


def main() -> int:
    check_tools()
    check_layering()
    check_failure_codes()
    check_docs_and_samples()
    check_mcp_json()
    check_readme_assets()

    for n in notes:
        print(f"  · {n}")
    if problems:
        print(f"\n규약 위반 {len(problems)}건:")
        for p in problems:
            print(f"  ✗ {p}")
        return 1
    print("\n하네스 규약 위반 없음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
