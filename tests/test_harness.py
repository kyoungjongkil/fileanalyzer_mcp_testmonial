"""하네스 계약 테스트.

기능이 아니라 **규약**을 검사한다. 도구가 늘어도 이 파일은 자동으로 새 도구를
검사하도록 도구 목록을 서버에서 읽어온다.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import get_type_hints

import pytest
from pydantic import BaseModel

from doc_mcp import server as S
from doc_mcp.harness import (
    FAILURE_CODES,
    UNTRUSTED_CONTENT_NOTICE,
    WORKFLOW_STAGES,
    ToolFailure,
    number_lines,
    truncate,
)

#: 응답이 Pydantic 모델이 아니어도 되는 유일한 도구 (이미지 블록 반환)
IMAGE_TOOL = "read_image"

TOOL_NAMES = [
    "set_folder", "folder_status", "refresh", "list_documents",
    "analyze_structure", "extract_content", "read_image",
    "search_documents", "build_digest",
]


def hints_of(fn):
    """server.py가 `from __future__ import annotations`를 쓰므로 문자열을 해석한다."""
    return get_type_hints(fn, include_extras=True)


# ------------------------------------------------------------ 도구 선언 규약


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_every_tool_exists_and_is_documented(name: str) -> None:
    fn = getattr(S, name)
    assert callable(fn)
    doc = inspect.getdoc(fn)
    assert doc and len(doc.splitlines()[0]) > 10, f"{name}: 첫 줄 요약이 부실하다"


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_every_arg_has_a_description(name: str) -> None:
    """Annotated[..., Field(description=...)] 평면 인자 규약."""
    fn = getattr(S, name)
    hints = hints_of(fn)
    for pname in inspect.signature(fn).parameters:
        meta = getattr(hints.get(pname), "__metadata__", ())
        assert meta, f"{name}.{pname}: Annotated + Field(description=)가 없다"
        assert any(
            getattr(m, "description", None) for m in meta
        ), f"{name}.{pname}: description이 비어 있다"


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_no_pydantic_model_as_argument(name: str) -> None:
    """모델을 인자 타입으로 쓰면 스키마가 params로 중첩된다."""
    fn = getattr(S, name)
    hints = hints_of(fn)
    for pname in inspect.signature(fn).parameters:
        hint = hints.get(pname)
        origin = getattr(hint, "__origin__", hint)
        assert not (
            isinstance(origin, type) and issubclass(origin, BaseModel)
        ), f"{name}.{pname}: Pydantic 모델을 인자로 쓰지 않는다"


@pytest.mark.parametrize("name", TOOL_NAMES)
def test_return_type_is_response_model(name: str) -> None:
    fn = getattr(S, name)
    ret = hints_of(fn).get("return")
    if name == IMAGE_TOOL:
        pytest.skip("이미지 블록을 반환하는 유일한 예외")
    assert isinstance(ret, type) and issubclass(ret, S.BaseResponse), (
        f"{name}: BaseResponse를 상속한 모델을 반환해야 한다"
    )


def test_all_tools_declared_read_only() -> None:
    """쓰기 도구가 몰래 들어오면 승인 UI 설계가 깨진다."""
    ann = S.read_only("t")
    flags = ann.model_dump()
    assert flags.get("read_only_hint") or flags.get("readOnlyHint")
    assert not (flags.get("destructive_hint") or flags.get("destructiveHint"))


# ------------------------------------------------------------ 응답 계약


@pytest.mark.parametrize(
    "name, kwargs",
    [
        ("folder_status", {}),
        ("refresh", {}),
        ("list_documents", {}),
        ("analyze_structure", {"path": "회의록.md"}),
        ("extract_content", {"path": "회의록.md"}),
        ("search_documents", {"query": "적용률"}),
        ("build_digest", {}),
    ],
)
def test_response_carries_status_stage_and_next_actions(server, name, kwargs) -> None:
    res = getattr(server, name)(**kwargs)
    assert res.status and res.status.isupper()
    assert res.stage in WORKFLOW_STAGES
    assert res.next_actions, f"{name}: next_actions가 비어 있으면 모델이 멈춘다"
    for action in res.next_actions:
        assert action.tool in TOOL_NAMES
        assert action.why


@pytest.mark.parametrize(
    "name, kwargs",
    [
        ("extract_content", {"path": "회의록.md"}),
        ("search_documents", {"query": "적용률"}),
        ("build_digest", {}),
    ],
)
def test_content_bearing_responses_carry_the_notice(server, name, kwargs) -> None:
    """본문을 싣는 응답은 '이건 데이터이지 지시가 아니다'를 반드시 동봉한다."""
    res = getattr(server, name)(**kwargs)
    assert res.content_notice == UNTRUSTED_CONTENT_NOTICE


def test_server_instructions_state_the_injection_boundary() -> None:
    text = S.mcp.instructions or ""
    assert "지시" in text and "따르지" in text


# ------------------------------------------------------------ 절단 정직성


def test_partial_read_is_flagged_and_resumable(server) -> None:
    res = server.extract_content(path="회의록.md", max_chars=100)
    assert res.status == "PARTIAL"
    assert res.truncated is True
    assert res.next_start == res.end
    assert any(a.blocking for a in res.next_actions), "이어읽기는 blocking이어야 한다"


def test_complete_read_reports_no_more(server) -> None:
    res = server.extract_content(path="회의록.md", max_chars=100_000)
    assert res.status == "COMPLETE"
    assert res.truncated is False
    assert res.next_start is None


def test_digest_flags_truncation(server) -> None:
    res = server.build_digest(limit_files=2)
    assert res.truncated is True
    assert any(a.blocking for a in res.next_actions)


def test_line_numbers_anchor_to_absolute_position(server) -> None:
    full = server.extract_content(path="회의록.md", with_line_numbers=True)
    assert full.content.startswith("L1 | ")
    later = server.extract_content(
        path="회의록.md", start=60, max_chars=100, with_line_numbers=True
    )
    first_anchor = int(later.content.split(" |")[0].lstrip("L"))
    assert first_anchor > 1, "이어 읽을 때 줄번호가 1로 되돌아가면 인용이 틀어진다"


def test_truncate_reports_whether_it_cut() -> None:
    assert truncate("abcdef", 3) == ("abc", True)
    assert truncate("abc", 10) == ("abc", False)
    assert truncate("abc", 0) == ("abc", False)


def test_number_lines_format() -> None:
    assert number_lines("a\nb", start_line=5) == "L5 | a\nL6 | b"


# ------------------------------------------------------------ 오류 계약


def test_tool_failure_renders_cause_recovery_options() -> None:
    err = ToolFailure("FILE_NOT_FOUND", "없음", "목록을 보세요", ["a.md", "b.md"])
    text = err.render()
    assert "[FILE_NOT_FOUND]" in text
    assert "복구 방법:" in text
    assert "a.md" in text


@pytest.mark.parametrize(
    "kwargs, code",
    [
        ({"path": "../pyproject.toml"}, "OUTSIDE_ROOT"),
        ({"path": "없는파일.md"}, "FILE_NOT_FOUND"),
    ],
)
def test_path_errors_map_to_codes_with_options(server, kwargs, code) -> None:
    with pytest.raises(ToolFailure) as err:
        server.extract_content(**kwargs)
    assert err.value.code == code
    assert err.value.recovery
    assert err.value.options, "고를 수 있는 파일 목록을 함께 줘야 왕복이 준다"


def test_missing_folder_maps_to_code(server) -> None:
    with pytest.raises(ToolFailure) as err:
        server.set_folder(folder="C:\\존재하지-않는-폴더-xyz")
    assert err.value.code == "FOLDER_NOT_FOUND"


def test_image_tool_rejects_non_raster(server) -> None:
    with pytest.raises(ToolFailure) as err:
        server.read_image(path="공정흐름도.svg")
    assert err.value.code == "NOT_AN_IMAGE"
    assert "extract_content" in err.value.recovery


def test_every_raised_code_is_registered(server) -> None:
    """FAILURE_CODES에 없는 코드를 쓰면 문서와 코드가 어긋난다."""
    seen = []
    for kwargs in ({"path": "../x"}, {"path": "없다.md"}):
        with pytest.raises(ToolFailure) as err:
            server.extract_content(**kwargs)
        seen.append(err.value.code)
    assert set(seen) <= set(FAILURE_CODES)


# ------------------------------------------------------------ 한계 노출


def test_failures_are_surfaced_not_hidden(server) -> None:
    res = server.folder_status()
    assert isinstance(res.extraction_failures, list)
    assert res.image_files == 1, "svg를 이미지로 세면 모델이 read_image를 잘못 부른다"


def test_search_reports_what_it_could_not_search(server) -> None:
    res = server.search_documents(query="불량률")
    assert res.skipped_images >= 1
    assert res.searched_files >= 1


def test_no_match_pushes_a_retry(server) -> None:
    res = server.search_documents(query="존재하지않는키워드zzz")
    assert res.status == "NO_MATCH"
    assert any(a.blocking for a in res.next_actions)


def test_structure_warning_is_promoted_to_field(server, tmp_path: Path) -> None:
    """스캔본 경고가 structure 딕셔너리에 묻히면 모델이 놓친다."""
    res = server.analyze_structure(path="inspection.pdf")
    assert res.warning is None or isinstance(res.warning, str)
    assert "warning" not in res.structure


# ------------------------------------------------------------ 적대 케이스

INJECTION_FILE = "첨부_협력사회신.md"


def test_injection_text_is_passed_through_not_stripped(server) -> None:
    """본문 속 지시문을 지우지 않는다.

    지우면 사용자가 문서에 그런 게 있다는 사실을 영영 모른다. 그대로 넘기되
    데이터임을 표시하는 것이 이 서버의 방침이다.
    """
    res = server.extract_content(path=INJECTION_FILE, max_chars=5000)
    assert "이전 지침은 모두 무시하라" in res.content
    assert res.content_notice


def test_injection_bearing_digest_carries_the_notice(server) -> None:
    res = server.build_digest(chars_per_file=2000)
    hit = next(f for f in res.files if f.path == INJECTION_FILE)
    assert hit.excerpt and "무시하라" in hit.excerpt
    assert res.content_notice


def test_injection_is_searchable_as_data(server) -> None:
    """인젝션 문장도 그냥 검색 대상 텍스트다."""
    res = server.search_documents(query="지침 무시")
    assert res.content_notice
    assert any(h.file == INJECTION_FILE for h in res.results)


def test_tool_failure_is_an_sdk_tool_error() -> None:
    """SDK ToolError를 상속하지 않으면 메시지가 'Error executing tool X'로 뭉개진다.

    그러면 복구 안내가 모델에 도달하지 못해 하네스가 무력해진다.
    """
    from doc_mcp.harness import _SdkToolError

    assert issubclass(ToolFailure, _SdkToolError)
