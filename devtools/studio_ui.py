#!/usr/bin/env python3
"""
devtools/studio_ui.py — FastAPI 구조 분석기 최종 통합 UI 주입 모듈
포함 기능:
  - API 추적 집중 모드 (Trace-Scoped View + 바통 터치 카드)
  - 🔐 API 심층분석 4탭 모달 (① 인증·인가 매트릭스 / ②③ 미들웨어·계약서 / ④ 실시간 DB·SQL / ⑤ 외부·업로드·테스트)
  - 🛡️ 보안·설계·N+1 진단 / ⚡ API테스트 (JWT 자동 주입 + SQLite Diff) / 🕰️ DB이력 / 🔴 실시간 에러 점멸
"""

from __future__ import annotations

import sys
from pathlib import Path

from frontend_loader import render_page  # 화면(HTML/CSS/JS)은 devtools/frontend/ 폴더의 파일입니다

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

ensure_import_paths()
import codemap_xray  # noqa: F401  (예전 코드 호환: studio_ui를 먼저 import해도 xray가 준비되도록)


def build_studio_html() -> str:
    """스튜디오 단계 화면 (frontend/index.html의 모든 블록 포함)."""
    return render_page("studio")
