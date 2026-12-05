#!/usr/bin/env python3
"""
devtools/frontend_loader.py — 화면 파일(HTML/CSS/JS) 로더

화면은 devtools/frontend/ 폴더의 진짜 파일들입니다.
  index.html      화면 뼈대(HTML) 한 장. 단계별 기능은 <!-- @tier xray --> ... <!-- @end --> 로 표시
  css/*.css       스타일 (map → xray → studio 순서)
  js/*.js         동작 (map → xray → studio 순서, 뒤 파일이 앞 파일의 함수를 확장)

세 가지 실행 단계(tier):
  map     codemap.py 단독 실행 — 기본 지도만
  xray    codemap_xray.py 단독 실행 — + 파일 트리, 함수 해부실
  studio  run_studio.py — + 심층분석, 진단, API테스트, DB이력, 에러 점멸

예전에는 파이썬이 "</style>", "</body>", 특정 버튼 문자열을 찾아 끼워넣었습니다(3겹 str.replace).
그 문자열이 바뀌면 아무 에러 없이 기능이 빠지는 위험이 있어서, 이제는 index.html에 모든 화면 요소를
직접 적어 두고 "이 단계에서 안 쓰는 블록만 지우는" 방식으로 바꿨습니다. 표시가 어긋나면 바로 에러를 냅니다.
"""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"

# 단계별로 켜지는 기능 블록
TIER_FEATURES: dict[str, frozenset[str]] = {
    "map": frozenset(),
    "xray": frozenset({"xray"}),
    "studio": frozenset({"xray", "studio"}),
}
TIER_BLOCK_RE = re.compile(r"<!-- @tier (\w+) -->(.*?)<!-- @end -->\n?", re.S)

# /static/ 으로 내려줄 수 있는 파일: 폴더와 확장자를 모두 허용 목록으로 제한합니다.
STATIC_DIRS = ("css", "js")
STATIC_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


def load_frontend(rel_path: str) -> str:
    """frontend/ 아래 파일을 UTF-8 텍스트로 읽습니다. 파일이 없으면 어떤 파일이 빠졌는지 알려줍니다."""
    target = (FRONTEND_DIR / rel_path).resolve()
    target.relative_to(FRONTEND_DIR)  # frontend 폴더 밖 파일은 읽지 않음
    if not target.is_file():
        raise FileNotFoundError(f"화면 파일이 없습니다: {target} (devtools/frontend 폴더를 함께 복사했는지 확인하세요)")
    return target.read_text(encoding="utf-8")


def render_page(tier: str) -> str:
    """index.html에서 해당 단계(tier)에 필요 없는 블록을 지운 최종 HTML을 돌려줍니다."""
    if tier not in TIER_FEATURES:
        raise ValueError(f"알 수 없는 화면 단계: {tier} (map / xray / studio 중 하나)")
    html = load_frontend("index.html")
    if html.count("<!-- @tier ") != html.count("<!-- @end -->"):
        raise ValueError("index.html의 <!-- @tier --> 와 <!-- @end --> 개수가 맞지 않습니다.")
    features = TIER_FEATURES[tier]

    def keep_or_drop(m: re.Match) -> str:
        name = m.group(1)
        if name not in TIER_FEATURES["studio"]:
            raise ValueError(f"index.html에 알 수 없는 기능 블록 이름: {name}")
        return m.group(2) + ("\n" if m.group(0).endswith("\n") else "") if name in features else ""

    out = TIER_BLOCK_RE.sub(keep_or_drop, html)
    if "@tier" in out or "@end" in out:
        raise ValueError("index.html의 기능 블록 표시가 겹쳐 있거나 닫히지 않았습니다.")
    return out


def read_static(url_path: str) -> tuple[bytes, str] | None:
    """'/static/js/map.js' 같은 요청 경로를 안전하게 파일로 바꿔 (내용, Content-Type)을 돌려줍니다.
    허용되지 않은 경로(폴더 탈출, 숨김 파일, 허용 안 된 확장자)는 None."""
    if not url_path.startswith("/static/"):
        return None
    rel = urllib.parse.unquote(url_path[len("/static/"):])
    if not rel or "\\" in rel or "\x00" in rel or rel.startswith("/"):
        return None
    parts = rel.split("/")
    if parts[0] not in STATIC_DIRS or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return None
    ctype = STATIC_TYPES.get(Path(rel).suffix.lower())
    if not ctype:
        return None
    target = (FRONTEND_DIR / rel).resolve()
    try:
        target.relative_to(FRONTEND_DIR)  # 심볼릭 링크 등으로 밖을 가리키는 경우도 차단
    except ValueError:
        return None
    if not target.is_file():
        return None
    return target.read_bytes(), ctype


def send_static(handler, url_path: str) -> bool:
    """BaseHTTPRequestHandler에서 /static/ 요청을 처리합니다. 처리했으면 True."""
    if not url_path.startswith("/static/"):
        return False
    found = read_static(url_path)
    if found is None:
        handler.send_error(404)
        return True
    body, ctype = found
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Cache-Control", "no-cache")  # 파일을 고치면 새로고침만으로 반영
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)
    return True
