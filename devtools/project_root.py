#!/usr/bin/env python3
"""
devtools/project_root.py — Windows/macOS 공용 프로젝트 루트 자동 감지기 & 모듈 로더
어느 폴더에서 실행해도 devtools 폴더 자체가 아닌 실제 백엔드 프로젝트 루트를 자동 탐색합니다.
"""

from __future__ import annotations

import sys
from pathlib import Path

DEVTOOLS_DIR = Path(__file__).resolve().parent
PARENT_ROOT = DEVTOOLS_DIR.parent
PROJECT_MARKERS = ("app", "src", "migrations", "alembic", "alembic.ini", "requirements.txt", "pyproject.toml", "main.py")


def ensure_import_paths(root: Path | None = None) -> Path:
    """codemap.py / codemap_xray.py / devtools 모듈을 위치에 관계없이 import 가능하게 설정"""
    resolved_root = resolve_project_root(root)
    for p in (str(resolved_root), str(PARENT_ROOT), str(DEVTOOLS_DIR)):
        if p not in sys.path:
            sys.path.insert(0, p)

    try:
        import codemap
        codemap.IGNORE_DIRS.update({"devtools", "__MACOSX", "uploads", "logs"})
    except ImportError:
        pass
    return resolved_root


def _looks_like_devtools_dir(path: Path) -> bool:
    if path.name.lower() == "devtools":
        return True
    return (path / "run_studio.py").is_file() and (path / "audit_engine.py").is_file()


def _has_project_marker(path: Path) -> bool:
    return any((path / m).exists() for m in PROJECT_MARKERS)


def resolve_project_root(target: str | Path | None = None) -> Path:
    """입력 경로 또는 현재 위치에서 실제 백엔드 프로젝트 루트 경로를 안전하게 결정"""
    if target is None or str(target).strip() == "":
        cand = PARENT_ROOT
        # 이 스튜디오 저장소(devtools + samples)만 받아서 그대로 실행한 경우: 학습용 샘플 백엔드를 엽니다.
        # devtools 폴더를 내 백엔드 프로젝트 안에 넣어 쓴 경우(app/ 또는 main.py 존재)는 기존처럼 상위 폴더를 분석합니다.
        sample = PARENT_ROOT / "samples" / "mini-library"
        if sample.is_dir() and not (PARENT_ROOT / "app").exists() and not (PARENT_ROOT / "main.py").exists():
            return sample
    else:
        cand = Path(target).expanduser().resolve()

    # 사용자가 devtools 폴더 안에서 '.' 또는 devtools 경로를 넘겼을 때 상위 프로젝트 루트로 자동 교정
    if _looks_like_devtools_dir(cand) and _has_project_marker(cand.parent):
        return cand.parent

    # 하위 폴더(예: app/routers)에서 실행한 경우에도 프로젝트 마커가 있는 상위를 탐색
    if not _has_project_marker(cand):
        for ancestor in cand.parents:
            if _has_project_marker(ancestor) and not _looks_like_devtools_dir(ancestor):
                return ancestor
            if ancestor == PARENT_ROOT:
                return PARENT_ROOT

    return cand


if __name__ == "__main__":
    detected = ensure_import_paths(Path.cwd())
    print(f"[project_root] 현재 작업 폴더: {Path.cwd()}")
    print(f"[project_root] 자동 감지된 프로젝트 루트: {detected}")