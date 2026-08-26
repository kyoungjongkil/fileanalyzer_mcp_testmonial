"""폴더 스캔 · 텍스트 캐시 · 키워드 검색.

큰 폴더에서 매 호출마다 PDF를 다시 파싱하면 느리다. mtime/size가 그대로면
캐시된 텍스트를 재사용한다.
"""

from __future__ import annotations

import math
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .extract import (
    ExtractError,
    IMAGE_EXTS,
    RASTER_EXTS,
    SUPPORTED_EXTS,
    TEXT_EXTS,
    extract_text,
)

SKIP_DIRS = {
    ".git", ".svn", ".hg", ".venv", "venv", "node_modules", "__pycache__",
    ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".ipynb_checkpoints",
}
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_FILES = 5000


def log(msg: str) -> None:
    """stdio 서버라 stdout은 프로토콜 전용이다. 로그는 반드시 stderr로."""
    print(f"[doc-mcp] {msg}", file=sys.stderr, flush=True)


@dataclass
class Entry:
    rel: str
    path: Path
    ext: str
    size: int
    mtime: float
    text: str | None = None          # 텍스트 추출 결과 (이미지는 None)
    error: str | None = None         # 추출 실패 사유
    indexable: bool = True


@dataclass
class ScanResult:
    root: Path
    entries: dict[str, Entry] = field(default_factory=dict)
    skipped: list[dict[str, str]] = field(default_factory=list)
    scanned_at: float = 0.0
    elapsed: float = 0.0
    truncated: bool = False


class DocIndex:
    def __init__(self) -> None:
        self._cache: dict[str, Entry] = {}
        self.result: ScanResult | None = None

    # ------------------------------------------------------------------ scan
    def scan(self, root: Path, extract: bool = True) -> ScanResult:
        started = time.time()
        res = ScanResult(root=root)
        count = 0

        for path in sorted(_walk(root)):
            if count >= MAX_FILES:
                res.truncated = True
                break
            ext = path.suffix.lower()
            if ext not in SUPPORTED_EXTS:
                res.skipped.append({"file": _rel(path, root), "reason": f"미지원 확장자 {ext or '(없음)'}"})
                continue
            try:
                st = path.stat()
            except OSError as exc:
                res.skipped.append({"file": _rel(path, root), "reason": f"stat 실패: {exc}"})
                continue
            if st.st_size > MAX_FILE_BYTES:
                res.skipped.append({"file": _rel(path, root), "reason": f"용량 초과 {st.st_size}B"})
                continue

            rel = _rel(path, root)
            count += 1
            key = str(path)
            cached = self._cache.get(key)
            if cached and cached.mtime == st.st_mtime and cached.size == st.st_size:
                res.entries[rel] = cached
                continue

            entry = Entry(
                rel=rel, path=path, ext=ext, size=st.st_size, mtime=st.st_mtime,
                indexable=ext in TEXT_EXTS,
            )
            if extract and entry.indexable:
                try:
                    entry.text = extract_text(path)
                except ExtractError as exc:
                    entry.error = str(exc)
                    log(f"추출 실패 {rel}: {exc}")
                except Exception as exc:  # 파일 하나가 전체 스캔을 멈추지 않게
                    entry.error = f"{type(exc).__name__}: {exc}"
                    log(f"추출 실패 {rel}: {entry.error}")
            self._cache[key] = entry
            res.entries[rel] = entry

        res.scanned_at = started
        res.elapsed = time.time() - started
        self.result = res
        return res

    # ------------------------------------------------------------- inventory
    def inventory(self) -> dict[str, Any]:
        res = self._require()
        by_ext: dict[str, dict[str, Any]] = {}
        for e in res.entries.values():
            slot = by_ext.setdefault(e.ext, {"count": 0, "bytes": 0, "failed": 0, "chars": 0})
            slot["count"] += 1
            slot["bytes"] += e.size
            if e.error:
                slot["failed"] += 1
            if e.text:
                slot["chars"] += len(e.text)

        failures = [
            {"file": e.rel, "error": e.error} for e in res.entries.values() if e.error
        ]
        return {
            "root": str(res.root),
            "file_count": len(res.entries),
            "total_bytes": sum(e.size for e in res.entries.values()),
            "by_ext": dict(sorted(by_ext.items(), key=lambda kv: -kv[1]["count"])),
            # svg는 이미지지만 텍스트로 검색된다. 여기서 세는 것은 "검색 불가"이므로 래스터만.
            "image_files": sum(1 for e in res.entries.values() if e.ext in RASTER_EXTS),
            "extraction_failures": failures,
            "skipped_count": len(res.skipped),
            "skipped_sample": res.skipped[:20],
            "truncated": res.truncated,
            "scan_seconds": round(res.elapsed, 2),
        }

    def entries(self) -> list[Entry]:
        return list(self._require().entries.values())

    def get(self, rel: str) -> Entry | None:
        return self._require().entries.get(rel.replace("\\", "/"))

    def _require(self) -> ScanResult:
        if self.result is None:
            raise RuntimeError("아직 스캔되지 않았습니다. set_folder 를 먼저 호출하세요.")
        return self.result

    # ---------------------------------------------------------------- search
    def search(self, query: str, limit: int = 8, snippet_chars: int = 400,
               per_file: int = 2) -> list[dict[str, Any]]:
        res = self._require()
        tokens = _tokenize(query)
        if not tokens:
            raise ValueError("검색어에서 유효한 토큰을 찾지 못했습니다.")

        docs = [e for e in res.entries.values() if e.text]
        n = len(docs) or 1
        df = {t: sum(1 for e in docs if t in e.text.lower()) for t in tokens}

        # 한글 조사 때문에 안 걸리는 경우 뒤 1글자를 떼고 한 번 더 본다.
        for t in list(tokens):
            if df[t] == 0 and len(t) >= 3 and _is_hangul(t):
                stem = t[:-1]
                hits = sum(1 for e in docs if stem in e.text.lower())
                if hits:
                    tokens.append(stem)
                    df[stem] = hits

        scored = []
        for e in docs:
            low = e.text.lower()
            score = 0.0
            matched = []
            for t in tokens:
                tf = low.count(t)
                if not tf:
                    continue
                idf = math.log(1 + n / (1 + df[t]))
                score += (1 + math.log(tf)) * idf
                matched.append(t)
            if score > 0:
                scored.append((score, e, matched))

        scored.sort(key=lambda x: -x[0])
        out = []
        for score, e, matched in scored[:limit]:
            out.append(
                {
                    "file": e.rel,
                    "score": round(score, 3),
                    "matched_terms": matched,
                    "snippets": _snippets(e.text, matched, per_file, snippet_chars),
                }
            )
        return out


# ------------------------------------------------------------------ helpers

_TOKEN_RE = re.compile(r"[0-9A-Za-z_]{2,}|[가-힣]{2,}")
_HANGUL_RE = re.compile(r"^[가-힣]+$")


def _is_hangul(s: str) -> bool:
    return bool(_HANGUL_RE.match(s))


def _tokenize(q: str) -> list[str]:
    seen, out = set(), []
    for t in _TOKEN_RE.findall(q.lower()):
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _walk(root: Path) -> Iterable[Path]:
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        parts = set(p.relative_to(root).parts[:-1])
        if parts & SKIP_DIRS:
            continue
        if p.name.startswith("~$") or p.name.startswith("."):
            continue
        yield p


def _snippets(text: str, tokens: list[str], count: int, width: int) -> list[dict[str, Any]]:
    low = text.lower()
    positions: list[int] = []
    for t in tokens:
        start = 0
        found = 0
        while found < count * 2:
            i = low.find(t, start)
            if i < 0:
                break
            positions.append(i)
            start = i + len(t)
            found += 1
    positions.sort()

    out: list[dict[str, Any]] = []
    last_end = -1
    half = width // 2
    for pos in positions:
        if pos < last_end:  # 이미 앞 스니펫에 포함됨
            continue
        s = max(0, pos - half)
        e = min(len(text), pos + half)
        out.append(
            {
                "line": text.count("\n", 0, pos) + 1,
                "text": ("..." if s > 0 else "") + text[s:e].strip() + ("..." if e < len(text) else ""),
            }
        )
        last_end = e
        if len(out) >= count:
            break
    return out
