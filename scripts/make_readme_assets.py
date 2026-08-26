"""README용 SVG 자산 생성 (assets/).

라이트·다크 두 벌이 필요한데 손으로 관리하면 반드시 어긋난다. 기하는 한 번만
쓰고 팔레트만 바꿔 두 파일을 찍어낸다.

GitHub는 SVG를 <img>로 렌더하므로 외부 폰트를 못 불러온다. 시스템 폰트 스택만
쓰고, 배경은 칠하지 않아 문서 배경에 얹히게 한다.

    .venv\\Scripts\\python.exe scripts\\make_readme_assets.py
"""

from __future__ import annotations

from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
ASSETS.mkdir(exist_ok=True)

SANS = "system-ui,-apple-system,'Segoe UI','Malgun Gothic','Apple SD Gothic Neo',sans-serif"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"

# 아티팩트 설명자료와 같은 팔레트를 쓴다. 두 산출물이 따로 놀면 안 된다.
LIGHT = {
    "ink": "#14191e",
    "mute": "#5b6873",
    "faint": "#8996a1",
    "rule": "#ccd3d9",
    "signal": "#0e6e78",
    "fail": "#a8412c",
}
DARK = {
    "ink": "#e3e9ed",
    "mute": "#97a4ae",
    "faint": "#6d7c87",
    "rule": "#3c4750",
    "signal": "#4cbcc5",
    "fail": "#e5806a",
}


def _head(w: int, h: int, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w}" height="{h}" role="img" aria-label="{title}">\n'
        f"  <title>{title}</title>\n"
    )


def _marker(name: str, color: str) -> str:
    return (
        f'  <defs><marker id="{name}" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker></defs>\n'
    )


def _box(x, y, w, h, c, sw=1.5, dash="") -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" '
        f'stroke="{c}" stroke-width="{sw}"{d}/>\n'
    )


def _txt(x, y, s, size, c, *, font=SANS, weight=400, anchor="start", ls=0) -> str:
    a = f' text-anchor="{anchor}"' if anchor != "start" else ""
    l = f' letter-spacing="{ls}"' if ls else ""
    w = f' font-weight="{weight}"' if weight != 400 else ""
    return (
        f'  <text x="{x}" y="{y}" font-family="{font}" font-size="{size}" '
        f'fill="{c}"{w}{a}{l}>{s}</text>\n'
    )


def _line(x1, y1, x2, y2, c, sw=1.5, marker=None, dash="") -> str:
    m = f' marker-end="url(#{marker})"' if marker else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'  <line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" '
        f'stroke-width="{sw}"{m}{d}/>\n'
    )


# ─────────────────────────────────────────────────────────────── 히어로


def hero(p: dict) -> str:
    W, H = 900, 296
    s = _head(W, H, "file-analyzer — 폴더의 비정형 문서를 읽어 구조를 세고 LLM에 재료를 넘기는 MCP 서버")
    s += _marker("h", p["mute"])

    s += _txt(40, 62, "file-analyzer", 38, p["ink"], font=MONO, weight=700, ls=-1)
    s += _txt(
        40, 92,
        "폴더를 지정하면 그 안의 비정형 문서를 읽어 구조를 세고, 요약 재료를 넘긴다.",
        14.5, p["mute"],
    )
    s += _line(40, 118, 860, 118, p["rule"], 1)

    # ① 입력
    s += _txt(40, 146, "지정한 폴더", 11.5, p["faint"], font=MONO, ls=1.1)
    s += _box(40, 158, 236, 62, p["rule"])
    s += _txt(58, 184, "pdf · docx · pptx · xlsx", 13.5, p["ink"], font=MONO)
    s += _txt(58, 206, "svg · png · md · csv · hwpx", 13.5, p["ink"], font=MONO)

    s += _line(286, 189, 322, 189, p["mute"], 1.5, "h")

    # ② 서버
    s += _txt(332, 146, "MCP 서버", 11.5, p["faint"], font=MONO, ls=1.1)
    s += _box(332, 158, 212, 62, p["signal"], 2)
    s += _txt(350, 184, "도구 9개 · 읽기 전용", 13.5, p["ink"], weight=600)
    s += _txt(350, 206, "결정적 계산 — 세면 되는 것만", 12, p["mute"])

    s += _line(554, 189, 622, 189, p["mute"], 1.5, "h")
    s += _txt(588, 180, "status · stage", 10.5, p["faint"], font=MONO, anchor="middle")
    s += _txt(588, 206, "next_actions", 10.5, p["faint"], font=MONO, anchor="middle")

    # ③ LLM
    s += _txt(632, 146, "LLM", 11.5, p["faint"], font=MONO, ls=1.1)
    s += _box(632, 158, 228, 62, p["rule"])
    s += _txt(650, 184, "요약 · 판단 · 출처 표시", 13.5, p["ink"], weight=600)
    s += _txt(650, 206, "확률적 판단 — 서버는 하지 않는다", 12, p["mute"])

    s += _line(40, 250, 860, 250, p["rule"], 1)
    s += _txt(
        40, 274,
        "하네스 엔지니어링 — 기능을 늘리는 일이 아니라, 모델이 응답만 보고 다음에 무엇을 해야 하는지 알 수 있게 만드는 일.",
        12.5, p["mute"],
    )
    return s + "</svg>\n"


# ─────────────────────────────────────────────────────────── 계층 구조


def layers(p: dict) -> str:
    W, H = 900, 330
    s = _head(W, H, "server.py와 harness.py가 도메인 모듈을 단방향으로 import하며, 역방향 import는 금지된다")
    s += _marker("l", p["mute"])
    s += _marker("x", p["fail"])

    s += _txt(212, 30, "하네스 계층 — 모델이 도구를 어떻게 쓰게 만들 것인가", 11.5, p["faint"], font=MONO)

    s += _box(212, 44, 648, 56, p["signal"], 2)
    s += _txt(232, 70, "server.py", 14, p["ink"], font=MONO, weight=700)
    s += _txt(232, 89, "도구 규약 · 응답 계약 · 오류 매핑 · 읽기 전용 주석 · 경계 문구", 12.5, p["mute"])

    s += _box(212, 122, 648, 56, p["signal"], 2)
    s += _txt(232, 148, "harness.py", 14, p["ink"], font=MONO, weight=700)
    s += _txt(232, 167, "WORKFLOW_STAGES · NextAction · ToolFailure · truncate · number_lines", 12.5, p["mute"])

    s += _txt(212, 218, "도메인 계층 — MCP를 전혀 모른다. 그래서 단독으로 테스트된다", 11.5, p["faint"], font=MONO)

    s += _box(212, 232, 648, 66, p["rule"])
    s += _txt(232, 258, "paths · extract · structure · index · images", 14, p["ink"], font=MONO, weight=700)
    s += _txt(232, 277, "경로 안전 · 텍스트 추출 · 구조 계산 · 스캔과 검색 · 이미지 축소", 12.5, p["mute"])

    # 정방향
    s += _line(560, 100, 560, 122, p["mute"], 1.5, "l")
    s += _line(560, 178, 560, 232, p["mute"], 1.5, "l")
    s += _txt(574, 208, "import", 11, p["faint"], font=MONO)

    # 금지된 역방향
    s += _line(330, 232, 330, 180, p["fail"], 1.5, "x", dash="4 4")
    s += f'  <line x1="320" y1="196" x2="340" y2="216" stroke="{p["fail"]}" stroke-width="2"/>\n'
    s += f'  <line x1="340" y1="196" x2="320" y2="216" stroke="{p["fail"]}" stroke-width="2"/>\n'
    s += _txt(310, 211, "금지", 11, p["fail"], font=MONO, anchor="end")

    # 좌측 라벨
    s += _line(190, 44, 190, 178, p["rule"], 1)
    s += _txt(174, 106, "하네스", 12, p["mute"], font=MONO, anchor="end")
    s += _txt(174, 124, "HARNESS", 10, p["faint"], font=MONO, anchor="end", ls=1)
    s += _line(190, 232, 190, 298, p["rule"], 1)
    s += _txt(174, 262, "도메인", 12, p["mute"], font=MONO, anchor="end")
    s += _txt(174, 280, "DOMAIN", 10, p["faint"], font=MONO, anchor="end", ls=1)

    s += _txt(40, 322, "도메인이 하네스를 import하면 도메인만 따로 테스트할 수 없게 된다 — validate_package.py가 AST로 이 방향을 검사한다.", 12, p["mute"])
    return s + "</svg>\n"


BUILDERS = {"hero": hero, "layers": layers}


def main() -> None:
    for name, fn in BUILDERS.items():
        for theme, palette in (("light", LIGHT), ("dark", DARK)):
            target = ASSETS / f"{name}-{theme}.svg"
            target.write_text(fn(palette), encoding="utf-8")
            print(f"  {target.relative_to(ASSETS.parent)}  ({target.stat().st_size}B)")


if __name__ == "__main__":
    main()
