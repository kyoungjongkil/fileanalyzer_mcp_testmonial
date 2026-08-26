"""루트 폴더 관리 + 경로 안전성 검사.

MCP 서버는 LLM이 넘긴 문자열을 그대로 파일 경로로 쓰게 된다.
루트 밖으로 나가는 경로(`..`, 절대경로, symlink)를 여기서 전부 막는다.
"""

from __future__ import annotations

from pathlib import Path


class RootNotSet(Exception):
    pass


class OutsideRoot(Exception):
    pass


class FolderNotFound(Exception):
    """지정하려는 폴더가 없거나 폴더가 아니다."""


class FileNotFoundInRoot(Exception):
    """루트 안이지만 해당 파일이 없다."""


class RootState:
    """현재 지정된 문서 폴더 하나를 들고 있는다."""

    def __init__(self) -> None:
        self._root: Path | None = None

    @property
    def root(self) -> Path:
        if self._root is None:
            raise RootNotSet(
                "문서 폴더가 아직 지정되지 않았습니다. set_folder 도구로 폴더를 먼저 지정하세요."
            )
        return self._root

    @property
    def is_set(self) -> bool:
        return self._root is not None

    def set(self, folder: str) -> Path:
        p = Path(folder).expanduser()
        try:
            p = p.resolve(strict=True)
        except (OSError, FileNotFoundError) as exc:
            raise FolderNotFound(f"폴더를 찾을 수 없습니다: {folder}") from exc
        if not p.is_dir():
            raise FolderNotFound(f"폴더가 아닙니다(파일입니다): {p}")
        self._root = p
        return p

    def resolve(self, rel_path: str) -> Path:
        """루트 기준 상대경로를 절대경로로. 루트를 벗어나면 거부."""
        root = self.root
        candidate = (root / rel_path).expanduser()
        try:
            resolved = candidate.resolve(strict=True)
        except (OSError, FileNotFoundError) as exc:
            raise FileNotFoundInRoot(f"파일을 찾을 수 없습니다: {rel_path}") from exc
        # resolve() 이후에 비교해야 symlink 탈출까지 막힌다.
        if resolved != root and root not in resolved.parents:
            raise OutsideRoot(
                f"지정된 폴더 밖의 경로는 읽을 수 없습니다: {rel_path}"
            )
        return resolved
