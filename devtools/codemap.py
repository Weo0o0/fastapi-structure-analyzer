#!/usr/bin/env python3
"""
codemap.py — Python 백엔드(FastAPI / SQLAlchemy / Alembic) 동적 시각 코드 지도 & 원리 학습 도우미
위치: devtools/codemap.py (단독 실행 시 기본 지도 단계 화면)

핵심 기능:
  - 구역 레인 지도 / 자유 캔버스 / DB 테이블 관계도(ERD) 3모드 전환
  - API 1개 클릭 시 요청 경로 애니메이션 추적 (진입 → 입구 → 스키마 → 로직 → DB)
  - 코드 보기 탭 내 파이썬·FastAPI 초보자 줄별 한글 주석 오버레이 (기존 유지)
  - [NEW] 파일별 '🧠 원리·의도' 탭 (설계 의도 · 실제 실행 순서 · 핵심 원리 카드 · What-If 역발상)
  - [NEW] 내 프로젝트 실제 코드로 배우는 '📖 파이썬 원리 도감' 모달
  - 수업 전 기준점(스냅샷) 저장 & NEW/수정 파일 집중 필터
  - 파일 저장(Cmd+S) 시 2초 내 실시간 자동 갱신

사용 방법:
  python devtools/codemap.py <백엔드 폴더>          # 브라우저 지도 (http://127.0.0.1:8765)
  python devtools/codemap.py <백엔드 폴더> --cli    # 터미널 요약
"""

from __future__ import annotations

import argparse
import ast
import datetime
import hashlib
import io
import json
import os
import re
import sys
import tokenize
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import local_guard  # Host 헤더 검사(DNS 리바인딩 차단) 공용 도우미
from frontend_loader import render_page, send_static  # 화면(HTML/CSS/JS)은 devtools/frontend/ 폴더의 파일입니다
from typing import Any

IGNORE_DIRS = {
    ".venv", "venv", "env", "__pycache__", ".git", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "node_modules", ".idea", ".vscode",
    "dist", "build", "egg-info",
}
IGNORE_FILES = {"codemap.py", "logclean.py"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}


def _inside_root(p: Path, root_res: Path) -> bool:
    return p.resolve().is_relative_to(root_res)

SECRET_RE = re.compile(
    r"((?:password|passwd|pwd|secret|api_?key|token|private_?key)\s*=\s*['\"])([^'\"]+)(['\"])",
    re.I,
)
DB_URI_RE = re.compile(
    r"((?:postgres(?:ql)?|mysql|mariadb|redis|mongodb(?:\+srv)?)://[^:\s/@]+:)([^@\s]+)(@)",
    re.I,
)

ROLE_META: dict[str, dict[str, Any]] = {
    "ENTRY":     {"lane": 0, "label": "서버 진입",   "color": "#E040FB", "desc": "FastAPI 앱을 만들고 각 라우터를 연결하는 시작 파일"},
    "CONFIG":    {"lane": 0, "label": "설정·인증",   "color": "#BA68C8", "desc": "환경변수, 보안 인증, 공통 의존성(Depends) 관리"},
    "ROUTER":    {"lane": 1, "label": "API 입구",    "color": "#00E5FF", "desc": "HTTP 요청(GET/POST 등)을 가장 먼저 받는 안내 창구"},
    "SCHEMA":    {"lane": 2, "label": "검사표",      "color": "#FFD600", "desc": "요청·응답 JSON 형식을 검사하는 Pydantic 문지기"},
    "SERVICE":   {"lane": 3, "label": "핵심 로직",   "color": "#FF9100", "desc": "비즈니스 규칙과 실제 DB CRUD 작업을 처리하는 주방"},
    "UTIL":      {"lane": 3, "label": "보조 모듈",   "color": "#94A3B8", "desc": "공통 계산이나 도우미 함수를 모아둔 모듈"},
    "INIT":      {"lane": 3, "label": "패키지 묶음", "color": "#64748B", "desc": "폴더를 파이썬 패키지로 묶어 내보내는 초기화 파일"},
    "TEST":      {"lane": 3, "label": "테스트",      "color": "#38BDF8", "desc": "API와 로직 동작을 자동 검증하는 테스트 파일"},
    "MODEL":     {"lane": 4, "label": "DB 테이블",   "color": "#00E676", "desc": "데이터베이스 표 구조를 정의한 SQLAlchemy 모델"},
    "DB_CONFIG": {"lane": 4, "label": "DB 연결",     "color": "#26A69A", "desc": "DB 엔진·세션 생성 및 get_db 연결 관리"},
    "MIGRATION": {"lane": 4, "label": "마이그레이션", "color": "#69F0AE", "desc": "Alembic 테이블 구조 변경 이력 관리 파일"},
    "ERROR":     {"lane": 3, "label": "문법 오류",   "color": "#FF5252", "desc": "작성 중 문법 오류가 있어 수정이 필요한 파일"},
}

LANES = [
    {"id": 0, "title": "1. 서버 진입 · 설정",     "sub": "앱 조립 / 환경설정",   "color": "#E040FB"},
    {"id": 1, "title": "2. API 입구 (라우터)",    "sub": "URL 요청 수신 창구",   "color": "#00E5FF"},
    {"id": 2, "title": "3. 입출력 검사표 (스키마)", "sub": "JSON 검증 · 응답 틀", "color": "#FFD600"},
    {"id": 3, "title": "4. 핵심 로직 · 보조",     "sub": "CRUD · 서비스 처리",   "color": "#FF9100"},
    {"id": 4, "title": "5. DB 테이블 · 연결",     "sub": "모델 · 세션 · 이력",   "color": "#00E676"},
]


def safe_unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def mask_code_secrets(source: str) -> str:
    out = DB_URI_RE.sub(r"\1[MASKED]\3", source)
    out = SECRET_RE.sub(r"\1[MASKED]\3", out)
    return out


def format_mtime(ts: float) -> tuple[str, str]:
    now = datetime.datetime.now().timestamp()
    diff = max(0, now - ts)
    dt = datetime.datetime.fromtimestamp(ts)
    if diff < 300:
        return dt.strftime("방금 %H:%M"), "just"
    if diff < 3600:
        return f"{int(diff // 60)}분 전", "recent"
    if dt.date() == datetime.date.today():
        return dt.strftime("오늘 %H:%M"), "today"
    return dt.strftime("%m/%d %H:%M"), "old"


def get_base_names(node: ast.ClassDef) -> list[str]:
    names = []
    for b in node.bases:
        s = safe_unparse(b)
        if s:
            names.append(s.split(".")[-1])
    return names


def extract_str_literal(node: ast.AST | None) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def parse_column_call(call: ast.Call) -> dict[str, Any]:
    col_type = ""
    flags: list[str] = []
    fk_target = ""

    for arg in call.args:
        text = safe_unparse(arg)
        if "ForeignKey" in text:
            m = re.search(r"ForeignKey\(\s*['\"]([^'\"]+)['\"]", text)
            fk_target = m.group(1) if m else text
            flags.append(f"FK→{fk_target}")
        elif not col_type:
            col_type = text

    for kw in call.keywords:
        val = safe_unparse(kw.value)
        if kw.arg == "primary_key" and val == "True":
            flags.append("PK")
        elif kw.arg == "unique" and val == "True":
            flags.append("UNIQUE")
        elif kw.arg == "nullable" and val == "False":
            flags.append("NOT NULL")
        elif kw.arg == "index" and val == "True":
            flags.append("INDEX")
        elif kw.arg == "default":
            flags.append(f"default={val}")

    return {"type": col_type, "flags": flags, "fk": fk_target}


AUTH_ACTION_KO = {
    "login": "아이디·비밀번호를 확인하고 접근 토큰(JWT 등)을 발급합니다(로그인).",
    "refresh": "만료가 가까운 토큰 대신 새 접근 토큰을 다시 발급합니다(토큰 재발급).",
    "logout": "로그아웃을 처리합니다(토큰/세션 무효화).",
    "signup": "새 계정을 만듭니다(회원가입).",
}


def auth_action_kind(method: str, path: str, func_name: str) -> str:
    """로그인/토큰/회원가입 계열 API인지 판별합니다. 아니면 빈 문자열."""
    if method.upper() != "POST":
        return ""
    text = f"{path} {func_name}".lower()
    if re.search(r"refresh", text):
        return "refresh"
    if re.search(r"logout|signout|sign_out", text):
        return "logout"
    if re.search(r"signup|sign_up|register", text):
        return "signup"
    if re.search(r"login|signin|sign_in|oauth|(^|[/_ ])token\b", text):
        return "login"
    return ""


def describe_endpoint_ko(method: str, path: str, func_name: str, doc: str) -> str:
    if doc:
        return doc.splitlines()[0].strip()
    # 로그인·토큰 API는 "데이터 생성"이 아니라 "인증 후 토큰 발급"이므로 따로 설명합니다.
    auth_kind = auth_action_kind(method, path, func_name)
    if auth_kind:
        return f"{func_name}() 함수가 {path} 요청을 받아 {AUTH_ACTION_KO[auth_kind]}"
    m_map = {
        "GET": "데이터를 조회(읽기)합니다.",
        "POST": "새 데이터를 등록(생성)하거나 작업을 실행합니다.",
        "PUT": "기존 데이터 전체를 수정합니다.",
        "PATCH": "기존 데이터의 일부 필드만 수정합니다.",
        "DELETE": "대상 데이터를 삭제합니다.",
    }
    return f"{func_name}() 함수가 {path} 요청을 받아 {m_map.get(method, '처리합니다.')}"


DB_ENGINE_CALLS = {"create_engine", "create_async_engine", "sessionmaker", "async_sessionmaker"}
DECLARATIVE_BASES = {"DeclarativeBase", "DeclarativeBaseNoMeta", "AsyncAttrs"}
SETTINGS_BASES = {"BaseSettings"}


def has_db_engine_call(tree: ast.AST) -> bool:
    """create_engine(...) / sessionmaker(...)를 "실제로 호출"하는지 AST로 확인합니다.
    (문서 문자열·주석에 글자로만 적힌 경우는 세지 않습니다)"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = safe_unparse(node.func).split(".")[-1]
            if name in DB_ENGINE_CALLS:
                return True
    return False


# 경로 단어 판별용: 폴더명/파일명을 _ . - / 로 쪼갠 "단어"가 정확히 일치할 때만 인정합니다.
# (예전 부분 문자열 방식은 author.py→auth, score.py→core, report.py→repo, latest.py→test 로 오분류)
SERVICE_WORDS = {"crud", "service", "services", "repo", "repos", "repository", "repositories",
                 "controller", "controllers", "handler", "handlers", "usecase", "usecases"}
CONFIG_WORDS = {"config", "configs", "setting", "settings", "auth", "security", "deps",
                "dependency", "dependencies", "core"}
DB_FILE_STEMS = {"database", "db", "session", "engine", "db_session", "databases"}


def _path_words(low_path: str) -> set[str]:
    stem = low_path[:-3] if low_path.endswith(".py") else low_path
    return {w for w in re.split(r"[/_.\-]+", stem) if w}


def _is_test_path(low_path: str) -> bool:
    parts = low_path.split("/")
    name = parts[-1]
    return (
        name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py"
        or any(d in ("tests", "test") for d in parts[:-1])
    )


def _is_abstract_class(node: ast.ClassDef) -> bool:
    """`__abstract__ = True`가 적힌 공통 부모 클래스인지 확인합니다."""
    for item in node.body:
        if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__abstract__" for t in item.targets):
            return isinstance(item.value, ast.Constant) and item.value.value is True
    return False


def classify_role(rel_path: str, file_info: dict[str, Any]) -> str:
    low = rel_path.lower().replace("\\", "/")
    name = Path(low).name
    if file_info["syntax_error"]:
        return "ERROR"
    if "migrations/" in low or "alembic/" in low:
        return "MIGRATION"
    if _is_test_path(low):
        return "TEST"
    # main.py라도 FastAPI 앱이 없고 하위 폴더(scripts/ 등)에 있으면 서버 진입점이 아닙니다.
    if file_info["has_fastapi_app"] or (name == "main.py" and "/" not in low):
        return "ENTRY"
    if file_info["endpoints"]:
        return "ROUTER"
    if file_info["models"]:
        return "MODEL"
    # 엔진·세션 공장·Base 정의만 있는 파일(database.py 등)은 "DB 연결" 담당입니다.
    if file_info.get("has_db_engine") or file_info.get("declarative_bases"):
        return "DB_CONFIG"
    # BaseSettings(.env 읽는 설정 클래스)만 있는 파일은 API 스키마가 아니라 설정 파일입니다.
    if file_info.get("settings_classes") and not file_info["schemas"]:
        return "CONFIG"
    if file_info["schemas"]:
        return "SCHEMA"
    words = _path_words(low)
    stem = name[:-3] if name.endswith(".py") else name
    if stem in DB_FILE_STEMS or "db" in low.split("/")[:-1]:
        return "DB_CONFIG"
    if words & SERVICE_WORDS:
        return "SERVICE"
    if words & CONFIG_WORDS:
        return "CONFIG"
    if name == "__init__.py":
        return "INIT"
    return "UTIL"


# ---------------------------------------------------------------------------
# 기존 기능 유지: 파이썬·FastAPI 초보자용 줄별 한글 번역 오버레이
# ---------------------------------------------------------------------------
def _session_dependency_lines(source: str) -> set[int]:
    """DB 세션을 빌려주는 의존성 함수(get_db 등) 안의 yield 줄 번호만 모읍니다."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    lines: set[int] = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        fn_src = safe_unparse(fn)
        looks_like_session = bool(
            re.search(r"(get_)?(db|session)\b", fn.name, re.I)
            or re.search(r"SessionLocal|sessionmaker|\bSession\(|AsyncSession|\.close\(\)", fn_src)
        )
        if not looks_like_session:
            continue
        for node in ast.walk(fn):
            if isinstance(node, (ast.Yield, ast.YieldFrom)):
                lines.add(node.lineno)
    return lines


def _code_only_lines(source: str) -> dict[int, str]:
    """줄 번호 → "문자열·주석을 공백으로 지운 코드" 사전을 만듭니다 (tokenize 사용).

    예) print("db.commit()")  # Depends(  →  print(            )
    이렇게 해야 문자열/주석/독스트링 안에 우연히 적힌 키워드로 힌트가 붙는 오탐을 막을 수 있습니다.
    """
    lines = source.splitlines()
    chars = [list(l) for l in lines]
    blank_types = {tokenize.COMMENT}
    for name in ("FSTRING_MIDDLE", "TSTRING_MIDDLE"):  # 3.12+ f-string 안의 글자 부분
        if hasattr(tokenize, name):
            blank_types.add(getattr(tokenize, name))
    string_types = {tokenize.STRING}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type not in blank_types and tok.type not in string_types:
                continue
            (sr, sc), (er, ec) = tok.start, tok.end
            for r in range(sr, er + 1):
                if r - 1 >= len(chars):
                    break
                row = chars[r - 1]
                c0 = sc if r == sr else 0
                c1 = ec if r == er else len(row)
                for c in range(c0, min(c1, len(row))):
                    row[c] = " "
            if tok.type in string_types and sc + 1 < len(chars[sr - 1]):
                # 문자열은 빈 문자열 "" 로 남겨 둡니다 (if "x" not in ... 이 "if not ..."처럼 보이지 않도록)
                chars[sr - 1][sc] = chars[sr - 1][sc + 1] = '"'
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return {i: l for i, l in enumerate(lines, start=1)}  # 문법이 깨진 파일은 예전처럼 원문 기준
    return {i: "".join(row) for i, row in enumerate(chars, start=1)}


def _class_line_kinds(source: str) -> dict[int, tuple[str, str, str]]:
    """class 줄 번호 → (종류, 클래스명, 부모 목록) — 부모 이름을 AST로 "정확히" 비교합니다.
    (예전 정규식은 BaseSettings·BaseHTTPMiddleware도 'Base'가 들어 있다고 DB 모델로 오인)"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    model_parents = {"Base", "SQLModel", "Model"}
    declarative: set[str] = set()
    out: dict[int, tuple[str, str, str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        bases = get_base_names(node)
        body_names = {t.id for item in node.body if isinstance(item, (ast.Assign, ast.AnnAssign))
                      for t in (item.targets if isinstance(item, ast.Assign) else [item.target]) if isinstance(t, ast.Name)}
        has_cols = any(
            isinstance(item, (ast.Assign, ast.AnnAssign)) and isinstance(item.value, ast.Call)
            and safe_unparse(item.value.func).split(".")[-1] in ("Column", "mapped_column")
            for item in node.body
        )
        if any(b in DECLARATIVE_BASES for b in bases) and "__tablename__" not in body_names and not has_cols:
            kind = "declarative"
            declarative.add(node.name)
        elif any(b in SETTINGS_BASES for b in bases):
            kind = "settings"
        elif "__tablename__" in body_names or has_cols or any(b in model_parents or b in declarative for b in bases):
            kind = "model"
        elif any(b == "BaseModel" or b.endswith("Schema") for b in bases):
            kind = "schema"
        else:
            kind = "class"
        out[node.lineno] = (kind, node.name, ", ".join(bases))
    return out


# DB 세션처럼 보이는 변수(db, session, self.db, async_session, conn ...)의 메서드 호출만 DB 동작으로 봅니다.
_DB_RECV = r"\b\w*(?:db|session|conn|connection)"
DB_ADD_RE = re.compile(_DB_RECV + r"\.add\(", re.I)
DB_DELETE_RE = re.compile(_DB_RECV + r"\.delete\(", re.I)
DB_COMMIT_RE = re.compile(_DB_RECV + r"\.commit\(", re.I)
DB_ROLLBACK_RE = re.compile(_DB_RECV + r"\.rollback\(", re.I)
DB_REFRESH_RE = re.compile(_DB_RECV + r"\.refresh\(", re.I)
SELECT_CALL_RE = re.compile(r"(?<![\w.])select\(")  # selectors.select( 같은 남의 select는 제외


def explain_python_lines(source: str) -> dict[str, str]:
    hints: dict[str, str] = {}
    method_ko = {
        "get": "조회(GET)", "post": "생성/등록(POST)", "put": "전체 수정(PUT)",
        "patch": "일부 수정(PATCH)", "delete": "삭제(DELETE)",
    }

    session_yield_lines = _session_dependency_lines(source)
    code_lines = _code_only_lines(source)
    class_kinds = _class_line_kinds(source)

    for lineno, raw in enumerate(source.splitlines(), start=1):
        s = raw.strip()  # 원문: 경로·테이블명 같은 "값"을 꺼낼 때 사용
        c = code_lines.get(lineno, raw).strip()  # 문자열·주석을 지운 코드: 키워드 "판별"에 사용
        if not s or s.startswith("#") or not c:
            continue  # 빈 줄·주석·여러 줄 문자열(독스트링) 내부는 힌트 없음

        msg = ""
        m_dec = re.match(r"@[\w.]+\.(get|post|put|patch|delete)\((.*)", s, re.I) if c.startswith("@") else None
        if m_dec:
            mtype = method_ko.get(m_dec.group(1).lower(), m_dec.group(1).upper())
            rest = m_dec.group(2)
            m_path = re.search(r"['\"]([^'\"]*)['\"]", rest)
            path_txt = f" '{m_path.group(1)}'" if m_path else ""
            extras = []
            if "response_model=" in rest:
                extras.append("응답 모양을 지정한 스키마로 필터링")
            if "status_code=" in rest:
                extras.append("성공 시 반환할 HTTP 상태코드 지정")
            extra_txt = f" ({', '.join(extras)})" if extras else ""
            msg = f"🚪 API 주소표: {path_txt} 경로로 오는 {mtype} 요청을 바로 아래 함수로 연결합니다{extra_txt}."
        elif "FastAPI(" in c:
            msg = "🚀 백엔드 서버 본체(FastAPI 앱 인스턴스)를 생성합니다."
        elif "APIRouter(" in c:
            m_pre = re.search(r"prefix\s*=\s*['\"]([^'\"]+)['\"]", s)
            pre_txt = f" 공통 앞주소 '{m_pre.group(1)}'가 붙은" if m_pre else ""
            msg = f"🧭 라우터 생성:{pre_txt} 기능별 API 묶음(안내 창구)을 만듭니다."
        elif ".include_router(" in c:
            msg = "🔌 라우터 연결: 다른 파일에 나눠둔 API 창구를 메인 FastAPI 서버에 합칩니다."
        elif "CORSMiddleware" in c:
            msg = "🌐 CORS 문지기 설정: 다른 포트/도메인의 프론트엔드 요청을 허용할 출처 목록을 지정합니다."
        elif "HTTPException(" in c:
            m_sc = re.search(r"status_code\s*=\s*([0-9A-Za-z_.]+)", s)
            sc_txt = f" ({m_sc.group(1)})" if m_sc else ""
            msg = f"🚨 의도적 오류 응답: 실행을 멈추고 클라이언트에게 HTTP 에러 상태코드{sc_txt}와 안전 메시지를 JSON으로 반환합니다."
        elif lineno in class_kinds and class_kinds[lineno][2]:
            kind, cname, bases = class_kinds[lineno]
            if kind == "declarative":
                msg = f"🧬 공통 부모 '{cname}': 실제 테이블이 아니라, 모든 DB 모델 클래스가 물려받는 SQLAlchemy 기본 틀입니다."
            elif kind == "settings":
                msg = f"⚙️ 설정 클래스 '{cname}': .env 파일·환경변수 값을 읽어 타입까지 검사해 주는 Pydantic 설정 틀입니다."
            elif kind == "schema":
                msg = f"📋 Pydantic 스키마 '{cname}': API로 들어오거나 나가는 JSON 형식을 자동 검사하는 문지기 틀입니다."
            elif kind == "model":
                msg = f"🗄️ DB 모델 '{cname}': 데이터베이스의 표(테이블) 한 개를 파이썬 클래스로 정의한 설계도입니다."
            else:
                msg = f"📦 클래스 '{cname}': 관련 데이터와 함수를 하나로 묶은 설계도({bases} 상속)입니다."
        elif c.startswith("__tablename__"):
            m_tb = re.search(r"['\"]([^'\"]+)['\"]", s)
            tb = m_tb.group(1) if m_tb else ""
            msg = f"🏷️ 실제 데이터베이스 안에 만들어질 테이블 이름을 '{tb}'로 지정합니다."
        elif "Column(" in c or "mapped_column(" in c:
            tags = []
            if "primary_key=True" in s:
                tags.append("PK 기본키=주민번호")
            if "ForeignKey(" in s:
                m_fk = re.search(r"ForeignKey\(\s*['\"]([^'\"]+)['\"]", s)
                tags.append(f"FK 외래키→{m_fk.group(1) if m_fk else '다른표'}")
            if "unique=True" in s:
                tags.append("중복 금지")
            if "nullable=False" in s:
                tags.append("빈 값(NULL) 금지")
            tag_txt = f" [{', '.join(tags)}]" if tags else ""
            msg = f"🧱 DB 컬럼 정의: 테이블의 세로 열 항목을 정의합니다{tag_txt}."
        elif "relationship(" in c:
            msg = "🔗 ORM 객체 관계: SQL JOIN을 직접 쓰지 않고 파이썬 속성처럼 연결된 다른 테이블 데이터를 꺼냅니다."
        elif "selectinload(" in c or "joinedload(" in c:
            msg = "⚡ N+1 쿼리 최적화: 연관된 다른 테이블 데이터를 반복 조회하지 않고 한 번에 미리 불러옵니다."
        elif re.match(r"(async\s+)?def\s+(\w+)\s*\(", c):
            m_fn = re.match(r"(async\s+)?def\s+(\w+)\s*\(", s)
            is_async = bool(m_fn.group(1))
            fname = m_fn.group(2)
            async_txt = "비동기(진동벨 방식: 대기 중 다른 요청도 동시 처리) " if is_async else ""
            dep_txt = " + Depends로 DB 세션/인증을 자동 주입받습니다." if "Depends(" in c else "."
            msg = f"⚙️ {async_txt}함수 '{fname}' 정의{dep_txt}"
        elif "Depends(" in c:
            msg = "💉 의존성 주입(Depends): 본 로직 실행 전에 DB 세션 열기나 로그인 인증 검사를 자동으로 실행해 넘겨줍니다."
        elif "create_engine(" in c or "create_async_engine(" in c:
            msg = "🔌 DB 엔진 생성: 파이썬 서버와 실제 데이터베이스를 이어주는 물리적 연결 통로를 설정합니다."
        elif "sessionmaker(" in c or "async_sessionmaker(" in c:
            msg = "🏭 DB 세션 공장: 요청이 올 때마다 독립된 DB 작업창(Session)을 찍어내는 설정입니다."
        elif re.search(r"\byield\b", c):
            if lineno in session_yield_lines:
                msg = "🔄 세션 대여(yield): 요청 처리 동안 DB 세션을 빌려주고, 응답이 끝나면 자동으로 닫아 누수를 막습니다."
            else:
                msg = "🔁 yield: 값을 하나 내보내고 함수를 잠시 멈춥니다(제너레이터). 다음 값을 요청받으면 멈춘 곳부터 이어서 실행합니다."
        elif DB_COMMIT_RE.search(c):
            msg = "💾 DB 확정 저장(commit): 지금까지 추가·수정한 변경사항을 실제 DB 파일에 영구 반영합니다."
        elif DB_ROLLBACK_RE.search(c):
            msg = "↩️ DB 되돌리기(rollback): 에러가 발생해 방금 하던 DB 변경을 취소하고 원래 상태로 복구합니다."
        elif DB_REFRESH_RE.search(c):
            msg = "🔄 DB 최신값 반영(refresh): 방금 저장되며 DB가 자동 발급한 id·시간 값을 파이썬 객체에 다시 채웁니다."
        elif DB_ADD_RE.search(c):
            msg = "➕ DB 저장 대기열에 새 행(레코드) 객체를 올립니다 (commit 호출 시 최종 저장)."
        elif DB_DELETE_RE.search(c):
            msg = "🗑️ DB에서 해당 행(레코드) 삭제를 예약합니다 (commit 호출 시 최종 삭제)."
        elif ".query(" in c or SELECT_CALL_RE.search(c):
            msg = "🔍 DB 조회 쿼리(SELECT): 테이블에서 조건에 맞는 데이터를 검색합니다."
        elif "op.create_table(" in c or "op.add_column(" in c or "op.drop_" in c:
            msg = "🛠️ Alembic 마이그레이션 명령: DB 테이블이나 컬럼 구조를 안전하게 변경(추가/삭제)합니다."
        elif s.startswith("from ") and " import " in s:
            m_imp = re.match(r"from\s+([\w.]+)\s+import\s+(.+)", s)
            if m_imp:
                msg = f"📥 모듈 가져오기: '{m_imp.group(1)}' 위치에서 필요한 부품({m_imp.group(2)[:42]})을 불러옵니다."
        elif s.startswith("import "):
            msg = f"📥 외부/내부 라이브러리 '{s[7:].strip()[:40]}'를 현재 파일에서 쓸 수 있게 불러옵니다."
        elif re.match(r"if\s+not\s+\w+", c):
            msg = "🛡️ 방어 분기: 조회 결과가 없거나(None) 조건에 맞지 않을 때 에러를 띄우거나 예외 처리합니다."
        elif c.startswith("return "):
            msg = "📤 결과 반환: 처리한 데이터를 호출한 곳(또는 클라이언트 JSON 응답)으로 돌려줍니다."

        if msg:
            hints[str(lineno)] = msg

    return hints


# ---------------------------------------------------------------------------
# [NEW] 코드 원리 & 개발자 설계 의도 자동 분석기 (비전공자 눈높이)
# ---------------------------------------------------------------------------
ROLE_DESIGN_INTENT: dict[str, dict[str, str]] = {
    "ENTRY": {
        "headline": "식당 정문을 열고 모든 창구를 한 곳에 연결하는 총괄 매니저",
        "analogy": "식당의 '오픈 스위치 + 안내판' 역할입니다. 손님(브라우저)이 들어왔을 때 어떤 부서(라우터)로 보낼지 전체 지도를 들고 있습니다.",
        "why_separate": "API 수십 개를 main.py 한 파일에 몰아넣으면 수천 줄짜리 스파게티 코드가 됩니다. 그래서 main.py는 '앱 생성 + 라우터 합체(include_router)'만 맡기고 실제 기능은 다른 파일로 쪼개 관리합니다.",
    },
    "ROUTER": {
        "headline": "손님 주문을 가장 먼저 받아 담당 부서에 넘기는 안내 창구(웨이터)",
        "analogy": "식당 홀의 '웨이터'입니다. 손님이 '책 등록해 주세요(POST /books)'라고 주문하면 주문서를 받아 주방(로직/DB)으로 전달하고, 완성된 요리를 JSON 접시에 담아 돌려줍니다.",
        "why_separate": "URL 주소와 HTTP 메서드(GET/POST/PUT/DELETE)를 다루는 창구 코드와 실제 DB 처리 코드를 분리해 두면, 나중에 주소만 바꾸거나 똑같은 로직을 다른 곳에서 재사용하기 쉬워집니다.",
    },
    "SCHEMA": {
        "headline": "입구에서 손님 주문서가 정상인지 걸러내는 검문소(문지기)",
        "analogy": "식당 입구의 '주문서 체크리스트'입니다. 숫자여야 할 가격 칸에 글자가 들어오거나 필수 제목이 빠졌으면 주방까지 가기 전에 입구에서 바로 422 에러로 정중히 돌려보냅니다.",
        "why_separate": "DB 테이블 모양(Model)과 손님에게 주고받는 JSON 모양(Schema)을 분리해야 안전합니다. 예를 들어 DB에는 비밀번호 해시가 있지만, 응답 Schema에서 빼두면 실수로 비밀번호가 유출되는 사고를 원천 차단합니다.",
    },
    "MODEL": {
        "headline": "데이터베이스 냉장고 창고의 선반 구조를 정하는 설계도",
        "analogy": "엑셀 시트의 '열 제목과 규칙표'입니다. SQL을 손으로 일일이 쓰지 않고도 파이썬 클래스만 적으면 DB 테이블과 1:1로 자동 연결(ORM)되도록 설계합니다.",
        "why_separate": "데이터의 뼈대(테이블 구조)는 프로젝트 전체에서 가장 중요하고 여러 파일이 함께 참조합니다. 한곳에 모아두어야 컬럼을 추가하거나 Alembic으로 마이그레이션할 때 실수가 줄어듭니다.",
    },
    "SERVICE": {
        "headline": "실제 규칙 검사·계산·DB 저장을 수행하는 핵심 주방",
        "analogy": "식당의 '주방 셰프'입니다. 웨이터(라우터)는 주문을 받기만 하고, 재료 손질·중복 검사·DB 저장 같은 진짜 요리는 이 파일이 전담합니다.",
        "why_separate": "라우터 안에 복잡한 if문과 DB 쿼리가 뒤섞이면 코드를 읽기도 테스트하기도 힘들어집니다. 핵심 규칙을 별도 함수로 빼두면 재사용과 버그 수정이 훨씬 빨라집니다.",
    },
    "DB_CONFIG": {
        "headline": "데이터베이스 창고 열쇠를 빌려주고 회수하는 연결 관리자",
        "analogy": "창고 앞 '열쇠 보관함'입니다. 요청이 올 때마다 작업용 열쇠(Session)를 하나씩 빌려주고, 일이 끝나면 자동으로 반납받아 창고 문이 열려 있는 사고(연결 누수)를 막습니다.",
        "why_separate": "API 함수마다 DB 주소를 적고 연결·종료 코드를 복붙하면 유지보수가 불가능합니다. 한 파일에 모아두고 FastAPI의 Depends(get_db)로 깔끔하게 빌려 쓰는 패턴을 씁니다.",
    },
    "CONFIG": {
        "headline": "프로젝트 공통 설정·비밀키·인증 규칙을 관리하는 중앙 제어실",
        "analogy": "식당의 '관리실 및 출입증 발급처'입니다. 비밀번호·DB 주소 같은 민감 설정을 코드에 박지 않고 .env에서 읽어오거나, 로그인 토큰이 진짜인지 검사하는 공통 규칙을 둡니다.",
        "why_separate": "설정값이나 인증 로직이 여러 파일에 흩어져 있으면 보안 구멍이 생기기 쉽습니다. 한곳에서 통제해야 환경(개발/운영)을 바꿀 때도 한 번에 전환할 수 있습니다.",
    },
    "MIGRATION": {
        "headline": "데이터베이스 테이블 구조 변경 이력을 기록하는 공사 일지",
        "analogy": "운영 중인 식당 냉장고를 통째로 부수지 않고 '3번 선반에 칸 하나 추가'처럼 안전하게 개조하는 설계 변경서입니다.",
        "why_separate": "개발 중 컬럼을 추가할 때마다 DB를 지우고 새로 만들면 기존 데이터가 전부 날아갑니다. Alembic 마이그레이션 파일로 변경 내역을 버전 관리하면 이전 상태로 되돌리기(downgrade)도 가능합니다.",
    },
    "INIT": {
        "headline": "폴더 안의 파이썬 파일들을 하나의 꾸러미(패키지)로 묶는 표지판",
        "analogy": "서류철의 '목차 표지'입니다. 다른 파일에서 `from app import ...`처럼 폴더 이름으로 부품을 깔끔하게 꺼내 쓸 수 있게 연결해 줍니다.",
        "why_separate": "파일이 많아질 때 긴 경로를 매번 적지 않고 폴더 대표 입구에서 필요한 클래스·함수만 정리해 내보내기 위해 사용합니다.",
    },
    "TEST": {
        "headline": "코드를 수정해도 기존 기능이 망가지지 않았는지 확인하는 자동 점검표",
        "analogy": "요리가 손님에게 나가기 전 맛과 온도를 체크하는 '품질 검수원'입니다.",
        "why_separate": "매번 브라우저나 Swagger에서 손으로 눌러 확인하면 실수가 생깁니다. 테스트 파일로 분리해 두면 명령어 한 줄로 전체 API를 몇 초 만에 검증할 수 있습니다.",
    },
    "UTIL": {
        "headline": "여러 파일에서 공통으로 꺼내 쓰는 도구 상자",
        "analogy": "주방 곳곳에서 함께 쓰는 '계량컵·타이머'처럼 자주 반복되는 작은 계산이나 변환 함수를 모아둔 파일입니다.",
        "why_separate": "똑같은 코드를 여러 파일에 복사해 두면 나중에 수정할 때 하나를 빼먹어 버그가 생깁니다. 공통 도구를 한곳에 모아두는 '중복 제거(DRY)' 원칙 때문입니다.",
    },
    "ERROR": {
        "headline": "현재 문법 오류가 있어 파이썬이 끝까지 읽지 못한 파일",
        "analogy": "레시피 문장에 괄호나 콜론(:)이 빠져서 요리사가 읽다가 멈춘 상태입니다.",
        "why_separate": "표시된 줄 번호 주변의 괄호 짝, 들여쓰기(스페이스 4칸), 콜론(:) 누락을 먼저 고치면 전체 원리 분석이 즉시 복구됩니다.",
    },
}

CONCEPT_CATALOG: list[dict[str, Any]] = [
    {
        "id": "decorator_api",
        "pattern": re.compile(r"@[\w.]+\.(get|post|put|patch|delete)\("),
        "title": "데코레이터 (@router.get / @app.post)",
        "tag": "FastAPI 입구",
        "analogy": "일반 파이썬 함수 위에 '이 URL 주소로 손님이 오면 이 함수를 실행해!'라고 붙여두는 마법 주소표 스티커입니다.",
        "why": "개발자가 직접 'if url == /books and method == POST:' 같은 거대한 분기문을 쓰지 않고, 함수 바로 위에 주소만 선언하면 FastAPI가 자동으로 연결하고 Swagger(/docs) 문서까지 만들어 줍니다.",
        "how": [
            "① 서버가 켜질 때 파이썬이 `@router.get(...)` 줄을 읽고 내부 라우팅 지도표에 '(주소, 메서드) → 이 함수'를 등록합니다.",
            "② 실제 손님 요청이 들어오면 FastAPI가 지도표를 보고 일치하는 함수를 자동으로 찾아 호출합니다.",
            "③ 함수의 반환값(dict·모델 객체)을 FastAPI가 JSON 문자열로 변환해 HTTP 응답으로 돌려줍니다.",
        ],
    },
    {
        "id": "depends",
        "pattern": re.compile(r"\bDepends\("),
        "title": "의존성 주입 (Depends)",
        "tag": "FastAPI 핵심 원리",
        "analogy": "요리사(API 함수)가 요리를 시작하기 전에, 보조 셰프가 자동으로 신선한 도마와 칼(DB 세션·로그인 유저 정보)을 책상 위에 올려주고 끝나면 설거지까지 해주는 시스템입니다.",
        "why": "모든 API마다 'DB 연결 열기 → 로그인 토큰 검사 → 끝나면 DB 닫기'를 매번 복붙하면 코드가 지저분해지고 실수로 닫기를 빼먹어 서버가 뻗습니다. 공통 준비 작업을 `Depends()` 한 단어로 위임합니다.",
        "how": [
            "① 손님 요청이 API 함수에 도착하기 직전, FastAPI가 인자 목록에서 `Depends(함수)`를 먼저 발견합니다.",
            "② 지정된 준비 함수(예: `get_db`)를 먼저 실행해 결과물(예: 열린 DB 세션)을 받아옵니다.",
            "③ 그 결과물을 API 함수의 매개변수(`db`)에 자동으로 꽂아준 뒤 본문을 실행하고, 응답이 끝나면 뒷정리까지 마무리합니다.",
        ],
    },
    {
        "id": "yield_lifecycle",
        "pattern": re.compile(r"\byield\b"),
        "title": "제너레이터 대여와 자동 뒷정리 (yield)",
        "tag": "파이썬 핵심 원리",
        "analogy": "`return`은 물건을 아예 주고 함수를 끝내버리지만, `yield`는 '잠깐 빌려줄게, 다 쓰면 나한테 다시 돌려줘!' 하고 일시 정지해 기다리는 대여 창구입니다.",
        "why": "DB 연결은 무한정이 아니라서 요청이 끝날 때마다 반드시 닫아야 합니다. `try: yield db finally: db.close()` 패턴을 쓰면 API 도중 에러가 터져도 100% 안전하게 연결이 회수됩니다.",
        "how": [
            "① 요청 시작 시 `yield` 앞부분 코드가 실행되어 DB 세션을 생성합니다.",
            "② `yield db` 지점에서 함수가 잠시 멈추고 `db` 객체를 API 함수에게 빌려줍니다.",
            "③ API 처리가 끝나거나 에러가 나면 멈췄던 지점 다음 줄(`finally: db.close()`)이 자동 재개되어 연결을 닫습니다.",
        ],
    },
    {
        "id": "pydantic_schema",
        "pattern": re.compile(r"\b(BaseModel|BaseSettings|Field)\b"),
        "title": "Pydantic 스키마와 타입 검증 (BaseModel)",
        "tag": "데이터 검문소",
        "analogy": "공항 입국 심사대의 '자동 여권 판독기'입니다. 이름(str)·가격(int) 같은 규칙을 적어두면, 조건에 안 맞는 이상한 데이터는 코드 본문에 닿기도 전에 자동으로 걸러냅니다.",
        "why": "파이썬은 원래 변수에 아무 타입이나 넣을 수 있어 실수가 잦습니다. 개발자는 `if type(price) != int:` 같은 지루한 검사 코드를 100줄 쓰는 대신, `BaseModel` 설계도 하나로 검증·타입 변환·문서화를 한 번에 해결합니다.",
        "how": [
            "① 클라이언트가 보낸 JSON 텍스트를 FastAPI가 받아 해당 `BaseModel` 클래스에 넘깁니다.",
            "② Pydantic이 각 필드의 필수 여부와 자료형(str, int 등)을 자동으로 검사하고 파이썬 객체로 변환합니다.",
            "③ 하나라도 규칙에 어긋나면 함수 본문을 실행하지 않고 즉시 `422 Unprocessable Entity` 에러로 어디가 틀렸는지 알려줍니다.",
        ],
    },
    {
        "id": "response_model",
        "pattern": re.compile(r"response_model\s*="),
        "title": "응답 모델 분리 (response_model)",
        "tag": "보안 · 출력 설계",
        "analogy": "주방 장부(DB)에는 원가와 직원 비밀번호까지 다 적혀 있지만, 손님에게는 깔끔한 '영수증 양식(response_model)'에 적힌 항목만 골라 인쇄해 주는 필터입니다.",
        "why": "DB 객체를 그대로 반환하면 해시된 비밀번호나 내부 관리 컬럼이 실수로 노출될 수 있습니다. 출력 전용 스키마를 지정해 보안 유출을 막고 프론트엔드와의 응답 약속을 고정합니다.",
        "how": [
            "① API 함수가 DB 모델 객체나 딕셔너리를 `return` 합니다.",
            "② FastAPI가 반환값을 `response_model` 스키마에 대입해 허용된 필드만 남기고 나머지 필드는 자동 제거합니다.",
            "③ 정리된 데이터만 최종 JSON으로 변환해 클라이언트에 전송합니다.",
        ],
    },
    {
        "id": "orm_model",
        "pattern": re.compile(r"__tablename__|Column\(|mapped_column\(|DeclarativeBase"),
        "title": "SQLAlchemy ORM (파이썬 클래스 ↔ DB 테이블)",
        "tag": "DB 핵심 원리",
        "analogy": "파이썬과 SQL 사이를 통역해 주는 '동시통역사'입니다. 개발자가 파이썬 객체로 `Book(title='...')`을 다루면, 뒤에서 통역사가 안전한 SQL 문장(`INSERT INTO books ...`)으로 바꿔 DB에 전달합니다.",
        "why": "SQL 문자열을 직접 이어 붙이면 오타가 나기 쉽고 SQL 인젝션 해킹 위험도 커집니다. ORM을 쓰면 파이썬 문법과 자동완성의 도움을 받으며 안전하게 DB를 다룰 수 있습니다.",
        "how": [
            "① `class Book(Base):`처럼 모델 클래스를 정의하면 SQLAlchemy가 이 클래스를 실제 DB 테이블과 연결(매핑)합니다.",
            "② 클래스의 속성(`title`, `price`) 하나하나가 DB 표의 세로 열(컬럼)에 대응됩니다.",
            "③ 코드에서 객체를 조회·추가·수정하면 SQLAlchemy가 파라미터 바인딩이 적용된 안전한 SQL을 자동 생성해 실행합니다.",
        ],
    },
    {
        "id": "fk_relation",
        "pattern": re.compile(r"ForeignKey\(|relationship\("),
        "title": "테이블 관계 연결 (ForeignKey & relationship)",
        "tag": "관계형 DB 원리",
        "analogy": "주문서(자식 표)에 고객 이름·전화번호를 매번 다 적는 대신 '고객번호 3번(ForeignKey)'만 적어두고, 필요할 때 고객 명부(부모 표)를 바로 펼쳐보는 연결 고리입니다.",
        "why": "데이터를 한 표에 중복 저장하면 나중에 이름 하나 바꿀 때 수백 곳을 고쳐야 합니다. 표를 역할별로 쪼개고 외래키(FK)로 연결해 데이터 중복과 꼬임을 막습니다.",
        "how": [
            "① `ForeignKey('users.id')`는 DB 차원에서 '실제로 존재하는 users.id 값만 들어올 수 있다'는 강력한 잠금 규칙을 겁니다.",
            "② `relationship(...)`은 파이썬 코드에서 `book.author`처럼 점(`.`) 하나로 연결된 상대 테이블 객체를 바로 꺼내 쓰게 해주는 편의 다리입니다.",
            "③ 두 설정이 맞물려 데이터 무결성(DB)과 코드 가독성(파이썬)을 동시에 챙깁니다.",
        ],
    },
    {
        "id": "transaction",
        "pattern": re.compile(r"\.(commit|rollback|refresh|add)\("),
        "title": "DB 트랜잭션 (add → commit → refresh)",
        "tag": "데이터 안전 원리",
        "analogy": "쇼핑몰 장바구니(`add`)에 물건을 담고, 최종 결제 버튼(`commit`)을 눌러야 주문이 확정되며, 영수증 번호를 다시 받아오는(`refresh`) 3단계 흐름입니다.",
        "why": "송금처럼 여러 DB 작업이 묶여 있을 때 중간에 에러가 나면 절반만 저장되는 대참사가 납니다. 메모리에 모아두었다가 문제가 없을 때만 한꺼번에 확정(`commit`)하거나 통째로 취소(`rollback`)합니다.",
        "how": [
            "① `db.add(obj)`는 아직 실제 DB 파일에 쓰지 않고 세션 장바구니(대기열)에만 올려둡니다.",
            "② `db.commit()`을 호출하는 순간 실제 DB에 INSERT/UPDATE가 영구 반영됩니다.",
            "③ `db.refresh(obj)`는 DB가 자동으로 매긴 번호(`id`)나 생성시각을 파이썬 객체에 다시 동기화합니다.",
        ],
    },
    {
        "id": "http_exception",
        "pattern": re.compile(r"\bHTTPException\("),
        "title": "의도적 오류 중단 (raise HTTPException)",
        "tag": "에러 설계 원리",
        "analogy": "요리 중 재료가 떨어졌을 때 주방이 불타버리게(500 크래시) 두지 않고, 즉시 비상벨(`raise`)을 눌러 손님에게 '죄송합니다, 품절입니다(404)'라고 정중히 안내하는 장치입니다.",
        "why": "파이썬의 일반 `return`은 정상 200 OK 응답을 보냅니다. 프론트엔드가 '실패했다'는 사실을 상태코드(400·401·403·404)로 정확히 알 수 있게 하려면 `raise HTTPException(...)`으로 흐름을 끊어야 합니다.",
        "how": [
            "① `raise` 키워드가 실행되면 그 아래 줄 코드는 전부 건너뛰고 함수가 즉시 중단됩니다.",
            "② FastAPI의 전역 예외 처리기가 `HTTPException`을 가로채 지정한 `status_code`를 HTTP 헤더에 담습니다.",
            "③ `detail` 문자열만 안전하게 `{\"detail\": \"...\"}` JSON으로 감싸 클라이언트에 돌려줍니다(내부 코드 경로는 숨김).",
        ],
    },
    {
        "id": "async_await",
        "pattern": re.compile(r"\basync\s+def\b|\bawait\b"),
        "title": "비동기 처리 (async def & await)",
        "tag": "파이썬 성능 원리",
        "analogy": "카페 진동벨 시스템입니다. 아메리카노가 나오는 동안(`await`) 직원이 멍하니 서 있지 않고, 진동벨을 준 뒤 다음 손님 주문을 바로 받아 처리 효율을 높입니다.",
        "why": "백엔드 서버는 DB 응답이나 외부 API 응답을 기다리는 시간이 대부분입니다. `async/await`을 쓰면 한 요청이 기다리는 틈에 서버가 수십~수백 개의 다른 요청을 동시에 처리할 수 있습니다.",
        "how": [
            "① `async def`는 '이 함수는 중간에 기다릴 때 자리를 양보할 수 있는 비동기 함수'라는 선언입니다.",
            "② `await 작업`을 만나면 응답이 올 때까지 CPU를 다른 손님 요청에게 잠시 넘겨줍니다.",
            "③ 기다리던 결과가 도착하면 멈췄던 바로 그 줄부터 이어서 나머지 코드를 마무리합니다.",
        ],
    },
    {
        "id": "type_hints",
        "pattern": re.compile(r"def\s+\w+\([^)]*:\s*[A-Za-z]|->\s*[A-Za-z\[]"),
        "title": "파이썬 타입 힌트 (book_id: int, -> BookOut)",
        "tag": "파이썬 기초 문법",
        "analogy": "택배 상자 겉면에 붙이는 '취급주의: 정수(int) 전용' 라벨입니다. 사람과 FastAPI가 이 변수에 어떤 종류의 값이 들어와야 하는지 한눈에 약속하는 문법입니다.",
        "why": "일반 파이썬에서는 참고용 메모에 가깝지만, **FastAPI에서는 타입 힌트가 실제 동작을 결정하는 핵심 엔진**입니다. `: int`라고 적어두면 URL의 `'42'` 문자열을 자동으로 숫자 `42`로 바꾸고, `'abc'`가 오면 자동 거절합니다.",
        "how": [
            "① `변수명: 타입` 형태로 입력값이 어떤 자료형(int, str, 스키마 등)이어야 하는지 선언합니다.",
            "② `) -> 반환타입:` 형태로 이 함수가 끝날 때 어떤 모양의 결과를 돌려줄지 표시합니다.",
            "③ FastAPI와 에디터(VS Code)가 이 표식을 읽어 자동 검증, 자동완성, `/docs` API 문서를 생성합니다.",
        ],
    },
    {
        "id": "class_inherit",
        "pattern": re.compile(r"^class\s+\w+\([^)]+\)\s*:", re.M),
        "title": "클래스와 상속 (class Book(Base):)",
        "tag": "파이썬 기초 문법",
        "analogy": "괄호 안의 부모 클래스(`Base`, `BaseModel`)가 이미 만들어둔 초능력(DB 연동 기능, JSON 검사 기능)을 그대로 물려받아, 내 서비스에 필요한 필드만 몇 줄 덧붙이는 방식입니다.",
        "why": "개발자가 DB 연결·JSON 파싱 엔진을 바닥부터 짜려면 수만 줄이 필요합니다. 프레임워크가 만든 부모 클래스를 괄호 안에 넣어 상속받으면 단 5줄 만에 완성된 기능을 얻습니다.",
        "how": [
            "① `class 자식(부모):`에서 괄호 안의 클래스가 기능을 물려주는 '부모'입니다.",
            "② 자식 클래스 안에는 내가 추가로 필요한 데이터 항목(컬럼/필드)이나 메서드만 적습니다.",
            "③ 실행 시 파이썬이 자식에게 없는 기능을 부모 클래스에서 자동으로 찾아 실행해 줍니다.",
        ],
    },
    {
        "id": "import_module",
        "pattern": re.compile(r"^from\s+[\w.]+\s+import\s+", re.M),
        "title": "모듈 분리와 가져오기 (from ... import ...)",
        "tag": "파이썬 구조 원리",
        "analogy": "레고 블록을 색깔별 서랍(폴더/파일)에 나눠 담아두고, 조립할 때 `from 서랍 import 필요한블록`으로 꺼내 쓰는 방식입니다.",
        "why": "프로그램이 커지면 기능별로 파일을 쪼개야 관리할 수 있습니다. 각 파일은 독립된 공간이므로, 다른 파일의 클래스나 함수를 쓰려면 파일 맨 위에서 명시적으로 가져와야 합니다.",
        "how": [
            "① 파이썬이 `from app.models import Book`을 만나면 `app/models.py` 파일을 찾아 읽습니다.",
            "② 그 안에서 `Book` 이름만 현재 파일로 연결해 바로 사용할 수 있게 합니다.",
            "③ 만약 `ImportError`가 나면 파일 이름 오타, 변수 이름 오타, 혹은 두 파일이 서로를 import하는 '순환 참조'를 의심하면 됩니다.",
        ],
    },
    {
        "id": "alembic_mig",
        "pattern": re.compile(r"\bop\.(create_table|add_column|drop_table|drop_column|alter_column)\b"),
        "title": "Alembic 마이그레이션 (upgrade & downgrade)",
        "tag": "DB 버전 관리",
        "analogy": "DB 테이블 구조를 바꿀 때 남기는 '타임머신 공사 기록'입니다. 앞으로 적용(`upgrade`)하는 방법과, 문제 시 이전으로 되돌리는(`downgrade`) 방법을 쌍으로 적어둡니다.",
        "why": "모델 파일(`models.py`)만 수정한다고 이미 만들어진 실제 DB 표가 자동으로 바뀌지 않습니다. 코드의 모델과 실제 DB의 차이를 안전하게 동기화하기 위해 마이그레이션을 씁니다.",
        "how": [
            "① `alembic revision --autogenerate`가 내 `models.py`와 현재 DB 표를 비교해 변경점 스크립트를 생성합니다.",
            "② `alembic upgrade head`를 실행하면 `upgrade()` 함수 안의 `op.*` 명령이 실제 DB에 반영됩니다.",
            "③ 문제가 생기면 `alembic downgrade -1`로 직전 버전의 DB 구조로 안전하게 되돌립니다.",
        ],
    },
]

WHAT_IF_RULES: list[dict[str, Any]] = [
    {
        "pattern": re.compile(r"\.commit\("),
        "trigger": "db.commit()을 빼먹었다면?",
        "consequence": "함수 실행은 200 OK로 성공한 것처럼 보이지만, 변경사항이 메모리에만 머물다 사라져 실제 DB에는 데이터가 전혀 저장되지 않습니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"\.refresh\("),
        "trigger": "db.refresh()를 빼먹었다면?",
        "consequence": "DB가 방금 자동으로 매겨준 번호(id)나 생성시각(created_at)이 파이썬 객체에 채워지지 않아, 응답 JSON이 비어 있거나 오류가 날 수 있습니다.",
        "level": "med",
    },
    {
        "pattern": re.compile(r"response_model\s*="),
        "trigger": "response_model 지정을 빼먹었다면?",
        "consequence": "DB 모델에 들어 있는 민감 정보(비밀번호 해시, 내부 관리 필드)까지 클라이언트 응답 JSON으로 그대로 유출될 보안 위험이 생깁니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"\bHTTPException\("),
        "trigger": "HTTPException 예외 처리를 빼먹었다면?",
        "consequence": "없는 데이터를 조회하거나 권한이 없을 때 깔끔한 404/401 안내 대신, 서버가 `NoneType` 오류로 500 크래시를 내며 뻗어버립니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"\byield\b"),
        "trigger": "yield 대신 return으로 DB 세션을 넘겼다면?",
        "consequence": "요청이 끝난 뒤 `db.close()` 뒷정리 코드가 실행되지 않아, 요청이 쌓일수록 DB 연결이 고갈되어 서버 전체가 멈추는 '커넥션 누수'가 발생합니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"\bDepends\("),
        "trigger": "Depends 없이 함수마다 직접 DB를 열었다면?",
        "consequence": "API 수십 개마다 똑같은 연결·인증 코드를 복붙해야 하고, 그중 한 군데만 수정·닫기를 누락해도 장애와 보안 구멍이 생깁니다.",
        "level": "med",
    },
    {
        "pattern": re.compile(r"ForeignKey\("),
        "trigger": "ForeignKey 제약 없이 숫자 ID만 저장했다면?",
        "consequence": "존재하지 않는 회원 ID나 이미 삭제된 책 ID가 그대로 저장되어, 나중에 조회할 때 짝을 못 찾는 '유령 데이터'가 쌓입니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"nullable\s*=\s*False"),
        "trigger": "nullable=False를 빼먹었다면?",
        "consequence": "제목 없는 책이나 이메일 없는 회원처럼 필수 값이 비어 있는(NULL) 불량 데이터가 DB에 쌓여, 화면 렌더링 시 예기치 않은 에러를 유발합니다.",
        "level": "med",
    },
    {
        "pattern": re.compile(r"unique\s*=\s*True"),
        "trigger": "unique=True를 빼먹었다면?",
        "consequence": "동일한 이메일이나 ISBN 번호가 여러 줄 중복 등록되어, 로그인이나 단건 조회 시 어떤 데이터가 진짜인지 꼬여버립니다.",
        "level": "med",
    },
    {
        "pattern": re.compile(r"CORSMiddleware"),
        "trigger": "CORSMiddleware 설정을 빼먹었다면?",
        "consequence": "백엔드 코드가 100% 정상이어도 브라우저 보안 정책 때문에 다른 포트(예: 3000/5173)의 프론트엔드 요청이 전부 빨간 CORS 에러로 차단됩니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"\bif\s+not\s+\w+|\bis\s+None\b"),
        "trigger": "if not / is None 방어 검사를 빼먹었다면?",
        "consequence": "DB에 해당 데이터가 없을 때 결과로 `None`이 돌아오고, 다음 줄에서 `.title` 같은 속성에 접근하려다 `AttributeError` 500 서버 오류가 터집니다.",
        "level": "high",
    },
    {
        "pattern": re.compile(r"\bBaseModel\b"),
        "trigger": "BaseModel 스키마 없이 일반 dict로 요청을 받았다면?",
        "consequence": "숫자 자리에 글자가 오거나 필수 키가 빠져도 입구에서 못 막고, 한참 뒤 DB 저장 단계에서야 원인을 알기 힘든 서버 에러로 터집니다.",
        "level": "med",
    },
]


def _find_first_line(lines: list[str], pattern: re.Pattern) -> int:
    for idx, raw in enumerate(lines, start=1):
        s = raw.strip()
        if s and not s.startswith("#") and pattern.search(s):
            return idx
    return 0


def analyze_file_principles(rel_path: str, role: str, source: str, finfo: dict[str, Any] | None = None) -> dict[str, Any]:
    lines = source.splitlines()
    intent = ROLE_DESIGN_INTENT.get(role, ROLE_DESIGN_INTENT["UTIL"]).copy()

    # 이 파일의 실제 협력 관계 한 줄 요약 추가
    if finfo:
        in_names = [Path(e["from"]).name for e in finfo.get("in_links", [])]
        out_names = [Path(e["to"]).name for e in finfo.get("out_links", [])]
        collab_parts = []
        if in_names:
            collab_parts.append(f"⬅️ {', '.join(in_names[:4])} 파일이 이 파일을 불러 씁니다.")
        else:
            collab_parts.append("⬅️ 다른 내부 파일에 불리지 않는 최상위 시작점(또는 독립 모듈)입니다.")
        if out_names:
            collab_parts.append(f"➡️ 내부적으로 {', '.join(out_names[:4])} 파일의 부품을 가져다 씁니다.")
        intent["collaboration"] = " ".join(collab_parts)
    else:
        intent["collaboration"] = ""

    # 1) 이 파일의 실제 실행 순서 시뮬레이션 생성
    exec_flow: list[dict[str, Any]] = []
    if role == "ROUTER" or (finfo and finfo.get("endpoints")):
        ep = finfo["endpoints"][0] if (finfo and finfo.get("endpoints")) else None
        dec_ln = _find_first_line(lines, re.compile(r"@[\w.]+\.(get|post|put|patch|delete)\(")) or (ep["line"] if ep else 1)
        fn_ln = ep["line"] if ep else (_find_first_line(lines, re.compile(r"(async\s+)?def\s+")) or dec_ln)
        dep_ln = _find_first_line(lines, re.compile(r"\bDepends\("))
        guard_ln = _find_first_line(lines, re.compile(r"\bHTTPException\(|\bif\s+not\s+"))
        db_ln = _find_first_line(lines, re.compile(r"\.(commit|add|query|delete|execute)\(|\bselect\("))
        ret_ln = _find_first_line(lines, re.compile(r"^return\b"))

        ep_label = f"{ep['method']} {ep['full_path']}" if ep else "HTTP 요청"
        exec_flow.append({"step": 1, "title": f"주소 매칭 ({ep_label})", "desc": "손님 요청이 도착하면 FastAPI가 데코레이터(@) 주소표를 보고 이 함수를 선택합니다.", "line": dec_ln})
        exec_flow.append({"step": 2, "title": "입력값 자동 검문 & 타입 변환", "desc": "함수 괄호 안의 타입 힌트와 Pydantic 스키마로 요청 값을 검사합니다(틀리면 여기서 422 즉시 거절).", "line": fn_ln})
        if dep_ln:
            exec_flow.append({"step": 3, "title": "Depends 사전 준비 실행", "desc": "본문이 시작되기 직전 Depends(...) 함수가 먼저 돌아 DB 세션이나 인증 정보를 주입합니다.", "line": dep_ln})
        if db_ln:
            exec_flow.append({"step": len(exec_flow) + 1, "title": "핵심 로직 및 DB 작업 수행", "desc": "함수 본문이 실행되며 DB 조회·저장·수정 작업을 처리합니다.", "line": db_ln})
        if guard_ln:
            exec_flow.append({"step": len(exec_flow) + 1, "title": "예외 방어 분기 확인", "desc": "데이터가 없거나 조건 위반 시 HTTPException으로 안전하게 중단하고 에러 코드를 돌려줍니다.", "line": guard_ln})
        exec_flow.append({"step": len(exec_flow) + 1, "title": "JSON 응답 반환 & 세션 자동 정리", "desc": "return 값을 JSON(response_model 기준)으로 변환해 응답하고, 빌려 쓴 DB 세션을 자동 반납합니다.", "line": ret_ln or fn_ln})

    elif role == "MODEL":
        cls_ln = _find_first_line(lines, re.compile(r"^class\s+")) or 1
        tb_ln = _find_first_line(lines, re.compile(r"__tablename__")) or cls_ln
        col_ln = _find_first_line(lines, re.compile(r"Column\(|mapped_column\(|Mapped\[")) or cls_ln
        fk_ln = _find_first_line(lines, re.compile(r"ForeignKey\(|relationship\("))
        exec_flow = [
            {"step": 1, "title": "앱 시작 시 클래스 설계도 등록", "desc": "서버나 Alembic이 켜질 때 파이썬이 이 모델 클래스를 읽어 SQLAlchemy 메타데이터에 등록합니다.", "line": cls_ln},
            {"step": 2, "title": "실제 DB 테이블 이름 연결", "desc": "__tablename__ 문자열과 실제 데이터베이스 안의 표 이름을 1:1로 묶습니다.", "line": tb_ln},
            {"step": 3, "title": "컬럼 타입·제약조건 매핑", "desc": "PK, NOT NULL, UNIQUE 같은 규칙을 DB 스키마와 파이썬 객체 속성에 연결합니다.", "line": col_ln},
        ]
        if fk_ln:
            exec_flow.append({"step": 4, "title": "외래키(FK) 및 객체 관계 연결", "desc": "다른 테이블과의 연결 고리를 맺어 데이터 정합성과 연관 조회를 가능하게 합니다.", "line": fk_ln})

    elif role == "SCHEMA":
        cls_ln = _find_first_line(lines, re.compile(r"^class\s+")) or 1
        exec_flow = [
            {"step": 1, "title": "요청/응답 시점에 자동 호출", "desc": "이 파일은 직접 실행되지 않고, 라우터 함수의 매개변수나 response_model로 지정될 때 자동 작동합니다.", "line": cls_ln},
            {"step": 2, "title": "필드명·타입·필수 여부 검문", "desc": "클라이언트가 보낸 JSON을 필드 정의와 대조해 통과하면 파이썬 객체로 변환, 실패하면 422 자동 반환합니다.", "line": cls_ln},
            {"step": 3, "title": "안전한 출력 모양 필터링", "desc": "응답 시 지정된 필드만 남기고 민감한 DB 컬럼은 걸러내 JSON으로 직렬화합니다.", "line": cls_ln},
        ]

    elif role == "DB_CONFIG":
        eng_ln = _find_first_line(lines, re.compile(r"create_(?:async_)?engine\(")) or 1
        ses_ln = _find_first_line(lines, re.compile(r"(?:async_)?sessionmaker\(")) or eng_ln
        yld_ln = _find_first_line(lines, re.compile(r"\byield\b")) or ses_ln
        exec_flow = [
            {"step": 1, "title": "DB 엔진(물리 통로) 1회 생성", "desc": "서버가 켜질 때 DB 접속 주소로 커넥션 풀(엔진)을 딱 한 번 만들어 둡니다.", "line": eng_ln},
            {"step": 2, "title": "세션 공장(SessionLocal) 준비", "desc": "손님 요청마다 독립된 작업창을 찍어낼 공장을 세팅합니다.", "line": ses_ln},
            {"step": 3, "title": "요청마다 세션 대여 → 종료 시 자동 반납", "desc": "Depends(get_db)가 호출되면 yield로 세션을 빌려주고, 응답이 끝나는 순간 finally에서 안전하게 닫습니다.", "line": yld_ln},
        ]

    elif role == "ENTRY":
        app_ln = _find_first_line(lines, re.compile(r"FastAPI\(")) or 1
        cors_ln = _find_first_line(lines, re.compile(r"CORSMiddleware|add_middleware"))
        inc_ln = _find_first_line(lines, re.compile(r"include_router\(")) or app_ln
        exec_flow = [
            {"step": 1, "title": "FastAPI 서버 본체 생성", "desc": "Uvicorn이 이 파일을 실행하면 가장 먼저 `app = FastAPI()` 본체가 메모리에 올라갑니다.", "line": app_ln},
        ]
        if cors_ln:
            exec_flow.append({"step": 2, "title": "보안 문지기(미들웨어) 장착", "desc": "모든 요청이 라우터에 닿기 전 통과할 CORS 출처 검사 등의 관문을 등록합니다.", "line": cors_ln})
        exec_flow.append({"step": len(exec_flow) + 1, "title": "분리된 라우터 파일 합체", "desc": "각 기능 폴더에 나눠둔 APIRouter들을 `include_router`로 메인 서버 주소표에 통합합니다.", "line": inc_ln})
        exec_flow.append({"step": len(exec_flow) + 1, "title": "요청 수신 대기 시작", "desc": "조립이 끝나면 서버가 포트(예: 8000)를 열고 손님 요청을 실시간으로 받기 시작합니다.", "line": app_ln})

    else:
        imp_ln = _find_first_line(lines, re.compile(r"^(from|import)\s+")) or 1
        fn_ln = _find_first_line(lines, re.compile(r"^(async\s+)?def\s+|^class\s+")) or imp_ln
        ret_ln = _find_first_line(lines, re.compile(r"^return\b")) or fn_ln
        exec_flow = [
            {"step": 1, "title": "필요한 외부·내부 부품 불러오기", "desc": "파일 상단의 import로 이 모듈이 사용할 DB 모델·도구를 메모리에 준비합니다.", "line": imp_ln},
            {"step": 2, "title": "다른 파일(라우터 등)에서 함수 호출", "desc": "평소엔 대기하다가 라우터나 상위 로직이 이 파일의 함수를 호출할 때 실행됩니다.", "line": fn_ln},
            {"step": 3, "title": "가공·DB 처리 후 결과 반환", "desc": "맡은 작업을 마친 뒤 처리된 객체나 값을 호출한 곳으로 돌려줍니다.", "line": ret_ln},
        ]

    # 2) 이 파일에서 실제 발견된 핵심 원리 카드 자동 수집
    detected_concepts: list[dict[str, Any]] = []
    for item in CONCEPT_CATALOG:
        matched_lines = []
        for idx, raw in enumerate(lines, start=1):
            s = raw.strip()
            if s and not s.startswith("#") and item["pattern"].search(s):
                matched_lines.append(idx)
        if matched_lines:
            detected_concepts.append({
                "id": item["id"],
                "title": item["title"],
                "tag": item["tag"],
                "analogy": item["analogy"],
                "why": item["why"],
                "how": item["how"],
                "lines": matched_lines[:6],
            })

    # 3) What-If 역발상 사고 카드 자동 수집
    what_ifs: list[dict[str, Any]] = []
    for rule in WHAT_IF_RULES:
        ln = _find_first_line(lines, rule["pattern"])
        if ln:
            what_ifs.append({
                "trigger": rule["trigger"],
                "consequence": rule["consequence"],
                "level": rule["level"],
                "line": ln,
                "snippet": lines[ln - 1].strip()[:90],
            })

    return {
        "design_intent": intent,
        "execution_flow": exec_flow,
        "concepts": detected_concepts,
        "what_ifs": what_ifs,
    }


# ---------------------------------------------------------------------------
# [NEW] 내 프로젝트 실제 코드로 만드는 파이썬·백엔드 원리 도감 (6대 핵심)
# ---------------------------------------------------------------------------
GLOSSARY_CHAPTERS: list[dict[str, Any]] = [
    {
        "id": "type_hint",
        "num": "01",
        "title": "타입 힌트 (: int, -> Book)",
        "badge": "파이썬 기초 + FastAPI 핵심",
        "color": "#00E5FF",
        "analogy": "택배 상자 겉면에 붙이는 '정수(int) 전용 / 문자열(str) 전용' 라벨",
        "why": "파이썬은 원래 변수에 아무 값이나 넣을 수 있지만, FastAPI에서는 이 라벨을 보고 요청 데이터 검증과 타입 변환, Swagger(/docs) 문서 생성까지 자동으로 처리합니다.",
        "points": [
            "`book_id: int` → 이 자리에는 정수만 들어온다는 약속 (URL의 `'5'`를 자동으로 숫자 `5`로 변환)",
            "`Optional[str] = None` 또는 `str | None = None` → 값이 안 들어와도 괜찮은 선택 항목",
            "`) -> list[BookOut]:` → 이 함수가 끝날 때 책 목록 모양으로 결과를 돌려준다는 약속",
        ],
        "pattern": re.compile(r"def\s+\w+\([^)]*:\s*[A-Za-z]|->\s*[A-Za-z\[]"),
    },
    {
        "id": "def_async",
        "num": "02",
        "title": "함수 정의 (def) & 비동기 (async def)",
        "badge": "동작 단위",
        "color": "#FF9100",
        "analogy": "`def`는 '요리 레시피 1개', `async def`는 커피 나올 동안 다음 손님도 받는 '카페 진동벨 레시피'",
        "why": "반복되는 작업을 이름 붙인 상자(`def`)로 묶어 재사용합니다. 네트워크·DB 응답을 기다리는 작업이 많을 때는 `async def`와 `await`을 써서 서버가 놀지 않고 여러 요청을 동시에 처리하게 만듭니다.",
        "points": [
            "`def 함수이름(재료):` 아래에 **띄어쓰기 4칸(들여쓰기)**으로 들어간 줄들이 전부 이 함수의 본문입니다.",
            "`return 결과`를 만나면 함수를 끝내고 결과를 호출한 곳으로 돌려줍니다.",
            "`async def` 안에서는 오래 기다리는 작업 앞에 `await`을 붙여야 진동벨 방식이 작동합니다.",
        ],
        "pattern": re.compile(r"^(async\s+)?def\s+\w+\("),
    },
    {
        "id": "decorator",
        "num": "03",
        "title": "데코레이터 (@router.get, @app.post)",
        "badge": "FastAPI 문법",
        "color": "#E040FB",
        "analogy": "함수 머리 위에 붙이는 '이 URL 주소로 손님이 오면 이 함수를 실행하라'는 마법 스티커",
        "why": "일반 파이썬 함수는 누군가 직접 이름을 불러줘야 실행되지만, `@router.get('/books')` 스티커를 붙여두면 FastAPI가 웹 주소와 함수를 자동으로 연결해 줍니다.",
        "points": [
            "기호 `@`는 바로 아래 줄에 있는 함수를 감싸서 특별한 능력을 덧붙이라는 파이썬 문법입니다.",
            "GET(조회), POST(생성), PUT/PATCH(수정), DELETE(삭제) 메서드에 따라 스티커 이름이 달라집니다.",
            "`response_model=...` 옵션을 함께 적어두면 응답 JSON에 민감 정보가 새는 것을 막아줍니다.",
        ],
        "pattern": re.compile(r"^@[\w.]+\.(get|post|put|patch|delete)\("),
    },
    {
        "id": "class_inherit",
        "num": "04",
        "title": "클래스와 상속 (class Book(Base):)",
        "badge": "설계도 · ORM · 스키마",
        "color": "#00E676",
        "analogy": "붕어빵 틀(`class`)을 만들 때, 괄호 안의 부모(`Base`, `BaseModel`) 초능력을 공짜로 물려받는 것",
        "why": "백엔드에서 클래스는 크게 두 곳에서 씁니다. ① DB 표 설계도(SQLAlchemy `Base` 상속) ② JSON 입출력 검사표(Pydantic `BaseModel` 상속). 덕분에 복잡한 기능을 단 몇 줄로 구현합니다.",
        "points": [
            "`class User(Base):` → DB 테이블을 만드는 설계도 (내부에 `__tablename__`, `Column` 등 작성)",
            "`class UserCreate(BaseModel):` → API로 들어오는 JSON을 검사하는 문지기 설계도",
            "괄호 안에 적힌 이름이 부모 클래스이며, 부모가 가진 기능을 자식 클래스가 그대로 물려받습니다.",
        ],
        "pattern": re.compile(r"^class\s+\w+\([^)]+\)\s*:"),
    },
    {
        "id": "import_pkg",
        "num": "05",
        "title": "파일 분리와 가져오기 (from ... import ...)",
        "badge": "프로젝트 구조",
        "color": "#FFD600",
        "analogy": "레고 부품을 역할별 서랍(파일)에 정리해 두고 필요할 때 꺼내 조립하는 규칙",
        "why": "코드가 수백~수천 줄이 되면 한 파일에서 관리할 수 없습니다. 라우터·스키마·모델·DB 설정을 파일로 나누고 `import`로 연결해야 에러 위치도 빨리 찾고 협업도 가능해집니다.",
        "points": [
            "`from app.models import Book` → `app/models.py` 파일에서 `Book` 클래스만 꺼내옵니다.",
            "`ImportError: cannot import name 'X'`가 뜨면 ① 이름 오타(예: model vs models) ② 파일 위치 불일치 ③ 순환 참조를 먼저 확인하세요.",
            "`__init__.py`는 해당 폴더를 파이썬 패키지로 묶어주는 표지판 파일입니다.",
        ],
        "pattern": re.compile(r"^from\s+[\w.]+\s+import\s+"),
    },
    {
        "id": "depends_yield",
        "num": "06",
        "title": "의존성 주입(Depends) & 대여(yield)",
        "badge": "DB 연결 · 인증 핵심",
        "color": "#26A69A",
        "analogy": "요리 전 도마·칼(DB 세션)을 자동으로 세팅해 주고, 끝나면 설거지까지 해주는 보조 셰프",
        "why": "DB 연결이나 로그인 인증처럼 여러 API가 공통으로 쓰는 준비·정리 코드를 매번 복붙하지 않고, `Depends()` 한 줄로 안전하게 재사용하기 위해 탄생한 FastAPI의 대표 원리입니다.",
        "points": [
            "`db: Session = Depends(get_db)` → API 실행 전 `get_db()`를 먼저 실행해 열린 DB 세션을 넘겨줍니다.",
            "`yield db` → 세션을 잠깐 빌려주고 멈춰 있다가, API 응답이 끝나면 `finally: db.close()`를 자동 실행합니다.",
            "이 구조 덕분에 요청 도중 에러가 터져도 DB 연결이 열려 방치되는 장애를 원천 차단합니다.",
        ],
        "pattern": re.compile(r"\bDepends\(|\byield\b"),
    },
]


def build_project_glossary(root: Path) -> list[dict[str, Any]]:
    py_files: list[Path] = []
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
            and not (Path(dirpath) / d).is_symlink()
        )
        for fn in sorted(filenames):
            if fn.endswith(".py") and fn not in IGNORE_FILES:
                p = Path(dirpath) / fn
                if _inside_root(p, root_res):
                    py_files.append(p)

    file_contents: list[tuple[str, list[str]]] = []
    for p in py_files:
        rel = p.relative_to(root).as_posix()
        safe = mask_code_secrets(p.read_text(encoding="utf-8", errors="replace"))
        file_contents.append((rel, safe.splitlines()))

    result = []
    for ch in GLOSSARY_CHAPTERS:
        examples = []
        matched_files: list[str] = []
        used_files: set[str] = set()
        for rel, lines in file_contents:
            if rel in used_files:
                continue
            for idx, raw in enumerate(lines, start=1):
                s = raw.strip()
                if s and not s.startswith("#") and ch["pattern"].search(s):
                    matched_files.append(rel)
                    if len(examples) < 5:
                        examples.append({"file": rel, "line": idx, "code": s[:110]})
                    used_files.add(rel)
                    break
        result.append({
            "id": ch["id"],
            "num": ch["num"],
            "title": ch["title"],
            "badge": ch["badge"],
            "color": ch["color"],
            "analogy": ch["analogy"],
            "why": ch["why"],
            "points": ch["points"],
            "examples": examples,
            "matched_files": matched_files,
        })
    return result


# ---------------------------------------------------------------------------
# AST 기반 프로젝트 스캐너 (파일 블록 + 관계선 + API 경로 + ERD 관계)
# ---------------------------------------------------------------------------
def scan_project(root: Path) -> dict[str, Any]:
    py_files: list[Path] = []
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
            and not (Path(dirpath) / d).is_symlink()
        )
        for fn in sorted(filenames):
            if fn.endswith(".py") and fn not in IGNORE_FILES:
                p = Path(dirpath) / fn
                if _inside_root(p, root_res):
                    py_files.append(p)

    module_to_file: dict[str, str] = {}
    for p in py_files:
        rel = p.relative_to(root).as_posix()
        mod = rel[:-3].replace("/", ".")
        module_to_file[mod] = rel
        if mod.endswith(".__init__"):
            module_to_file[mod[:-9]] = rel

    files_data: list[dict[str, Any]] = []
    files_by_path: dict[str, dict[str, Any]] = {}
    imported_symbols_by_file: dict[str, dict[str, str]] = {}
    include_router_edges: list[tuple[str, str, str]] = []
    include_router_prefixes: dict[str, str] = {}
    all_endpoints: list[dict[str, Any]] = []
    all_models: list[dict[str, Any]] = []
    all_schemas: list[dict[str, Any]] = []

    for p in py_files:
        rel = p.relative_to(root).as_posix()
        stat = p.stat()
        mtime_label, mtime_tier = format_mtime(stat.st_mtime)
        raw_src = p.read_text(encoding="utf-8", errors="replace")
        line_count = len(raw_src.splitlines())
        content_hash = hashlib.sha1(raw_src.encode("utf-8", errors="ignore")).hexdigest()[:12]
        is_empty_init = Path(rel).name == "__init__.py" and not raw_src.strip()

        finfo: dict[str, Any] = {
            "id": rel, "path": rel, "name": Path(rel).name,
            "dir": str(Path(rel).parent).replace("\\", "/"),
            "module": rel[:-3].replace("/", "."),
            "lines": line_count, "content_hash": content_hash,
            "is_empty_init": is_empty_init,
            "mtime": stat.st_mtime, "mtime_label": mtime_label, "mtime_tier": mtime_tier,
            "syntax_error": "", "has_fastapi_app": False, "router_prefixes": {},
            "internal_imports": [], "endpoints": [], "models": [], "schemas": [],
            "declarative_bases": [], "settings_classes": [], "has_db_engine": False,
            "functions": [], "classes": [],
            "role": "UTIL", "lane": 3, "role_label": "", "role_desc": "", "color": "#94A3B8",
        }
        try:
            tree = ast.parse(raw_src, filename=rel)
        except SyntaxError as e:
            finfo["syntax_error"] = f"{e.lineno}번 줄 문법 오류: {e.msg}"
            role = classify_role(rel, finfo)
            meta = ROLE_META[role]
            finfo.update(role=role, lane=meta["lane"], role_label=meta["label"], role_desc=meta["desc"], color=meta["color"])
            files_data.append(finfo)
            files_by_path[rel] = finfo
            imported_symbols_by_file[rel] = {}
            continue

        # create_engine / sessionmaker를 실제로 호출하면 DB 연결 담당 파일로 봅니다 (AST 기준).
        finfo["has_db_engine"] = has_db_engine_call(tree)

        imported_symbols: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    target = module_to_file.get(alias.name)
                    if target and target != rel:
                        if target not in finfo["internal_imports"]:
                            finfo["internal_imports"].append(target)
                        imported_symbols[alias.asname or alias.name] = target
            elif isinstance(node, ast.ImportFrom):
                base_mod = node.module or ""
                if node.level > 0:
                    parts = finfo["module"].split(".")
                    base_parts = parts[:-node.level] if node.level <= len(parts) else []
                    base_mod = ".".join(base_parts + ([base_mod] if base_mod else []))
                for alias in node.names:
                    cand = f"{base_mod}.{alias.name}" if base_mod else alias.name
                    target = module_to_file.get(cand) or module_to_file.get(base_mod)
                    if target and target != rel:
                        if target not in finfo["internal_imports"]:
                            finfo["internal_imports"].append(target)
                        imported_symbols[alias.asname or alias.name] = target

        imported_symbols_by_file[rel] = imported_symbols

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                call_name = safe_unparse(node.value.func).split(".")[-1]
                if call_name == "FastAPI":
                    finfo["has_fastapi_app"] = True
                elif call_name == "APIRouter":
                    prefix = ""
                    for kw in node.value.keywords:
                        if kw.arg == "prefix":
                            prefix = extract_str_literal(kw.value)
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            finfo["router_prefixes"][t.id] = prefix
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "include_router" and node.args:
                    arg0 = safe_unparse(node.args[0])
                    prefix = ""
                    for kw in node.keywords:
                        if kw.arg == "prefix":
                            prefix = extract_str_literal(kw.value)
                    root_sym = arg0.split(".")[0]
                    target_file = imported_symbols.get(root_sym)
                    if target_file:
                        include_router_edges.append((rel, target_file, prefix))
                        if prefix:
                            include_router_prefixes[target_file] = prefix

        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            bases = get_base_names(node)
            tablename = ""
            columns: list[dict[str, Any]] = []
            relationships: list[dict[str, str]] = []
            schema_fields: list[dict[str, str]] = []
            has_col = False

            for item in node.body:
                if isinstance(item, ast.Assign):
                    for t in item.targets:
                        if isinstance(t, ast.Name) and t.id == "__tablename__":
                            tablename = extract_str_literal(item.value)
                        elif isinstance(t, ast.Name) and isinstance(item.value, ast.Call):
                            cname = safe_unparse(item.value.func).split(".")[-1]
                            if cname in ("Column", "mapped_column"):
                                has_col = True
                                parsed = parse_column_call(item.value)
                                columns.append({
                                    "name": t.id, "type": parsed["type"] or "Column",
                                    "flags": parsed["flags"], "fk": parsed["fk"], "line": item.lineno,
                                })
                            elif cname == "relationship":
                                tmodel = extract_str_literal(item.value.args[0]) if item.value.args else ""
                                relationships.append({"name": t.id, "target": tmodel})
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    fname = item.target.id
                    if fname.startswith("_") or fname == "model_config":
                        continue
                    ann_str = safe_unparse(item.annotation)
                    def_str = safe_unparse(item.value) if item.value else ""
                    if isinstance(item.value, ast.Call):
                        cname = safe_unparse(item.value.func).split(".")[-1]
                        if cname in ("mapped_column", "Column"):
                            has_col = True
                            parsed = parse_column_call(item.value)
                            columns.append({
                                "name": fname, "type": parsed["type"] or ann_str,
                                "flags": parsed["flags"], "fk": parsed["fk"], "line": item.lineno,
                            })
                            continue
                        elif cname == "relationship":
                            tmodel = extract_str_literal(item.value.args[0]) if item.value.args else ann_str
                            relationships.append({"name": fname, "target": tmodel})
                            continue
                    if "Mapped[" in ann_str:
                        has_col = True
                        columns.append({"name": fname, "type": ann_str, "flags": [], "fk": "", "line": item.lineno})
                    else:
                        schema_fields.append({
                            "name": fname, "type": ann_str, "default": def_str,
                            "required": "선택" if (def_str or "Optional" in ann_str or "| None" in ann_str) else "필수",
                        })

            # SQLAlchemy 2.0의 `class Base(DeclarativeBase): pass`는 "모든 모델의 공통 부모"일 뿐 실제 테이블이 아닙니다.
            # __tablename__도 컬럼도 없는 공통 부모 클래스는 모델 목록(ERD·Alembic 비교)에서 제외합니다.
            is_declarative_base = (
                not tablename and not has_col
                and (any(b in DECLARATIVE_BASES for b in bases) or _is_abstract_class(node))
            )
            if is_declarative_base:
                finfo["declarative_bases"].append(node.name)
            is_model = (not is_declarative_base) and (
                bool(tablename) or has_col or any(b in ("Base", "SQLModel", "Model") for b in bases)
            )
            is_settings = (not is_model) and any(b in SETTINGS_BASES for b in bases)
            if is_settings:
                finfo["settings_classes"].append(node.name)
            is_schema = (not is_model) and (not is_settings) and any("BaseModel" in b or "Schema" in b for b in bases)

            if is_model:
                mobj = {
                    "id": f"{rel}::{node.name}",
                    "name": node.name, "tablename": tablename or node.name.lower(),
                    "file": rel, "line": node.lineno, "columns": columns, "relationships": relationships,
                }
                finfo["models"].append(mobj)
                all_models.append(mobj)
            elif is_schema:
                sobj = {"name": node.name, "file": rel, "line": node.lineno, "fields": schema_fields}
                finfo["schemas"].append(sobj)
                all_schemas.append(sobj)
            else:
                finfo["classes"].append({"name": node.name, "line": node.lineno, "bases": bases})

        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_ep = False
            doc = ast.get_docstring(node) or ""

            used_names: set[str] = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name):
                    used_names.add(sub.id)
                elif isinstance(sub, ast.Attribute):
                    used_names.add(sub.attr)

            params_info = []
            args_list = node.args.args
            defaults_pad = [None] * (len(args_list) - len(node.args.defaults)) + list(node.args.defaults)
            for arg, dval in zip(args_list, defaults_pad):
                if arg.arg in ("self", "cls"):
                    continue
                ann = safe_unparse(arg.annotation)
                d_str = safe_unparse(dval) if dval else ""
                if "Depends(" in d_str or "Depends(" in ann:
                    p_role = "의존성 (DB/인증)"
                elif ann and ann[0].isupper() and ann not in ("Optional", "List", "Dict", "Any", "Request", "Response"):
                    p_role = "요청 JSON 스키마"
                else:
                    p_role = "경로/쿼리 값"
                params_info.append({"name": arg.arg, "type": ann or "Any", "default": d_str, "role": p_role})

            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                    continue
                attr = dec.func.attr.lower()
                if attr not in HTTP_METHODS and attr != "route":
                    continue
                is_ep = True
                owner = safe_unparse(dec.func.value)
                local_prefix = finfo["router_prefixes"].get(owner, "")
                sub_path = extract_str_literal(dec.args[0]) if dec.args else ""
                if not sub_path:
                    for kw in dec.keywords:
                        if kw.arg == "path":
                            sub_path = extract_str_literal(kw.value)
                response_model = ""
                for kw in dec.keywords:
                    if kw.arg == "response_model":
                        response_model = safe_unparse(kw.value)
                ret_ann = safe_unparse(node.returns)

                ep_id = f"{attr.upper()}:{rel}:{node.lineno}:{node.name}"
                ep = {
                    "id": ep_id, "method": attr.upper(), "raw_path": sub_path or "/",
                    "local_prefix": local_prefix, "full_path": "", "func_name": node.name,
                    "is_async": isinstance(node, ast.AsyncFunctionDef),
                    "file": rel, "line": node.lineno, "params": params_info,
                    "response": response_model or ret_ann or "JSON 응답",
                    "summary_ko": "", "doc": doc.splitlines()[0] if doc else "",
                    "_used_names": used_names, "trace": [],
                }
                finfo["endpoints"].append(ep)
                all_endpoints.append(ep)

            if not is_ep:
                finfo["functions"].append({
                    "name": node.name, "line": node.lineno,
                    "is_async": isinstance(node, ast.AsyncFunctionDef),
                    "params": [p["name"] for p in params_info],
                    "doc": doc.splitlines()[0] if doc else "",
                })

        role = classify_role(rel, finfo)
        meta = ROLE_META[role]
        finfo.update(role=role, lane=meta["lane"], role_label=meta["label"], role_desc=meta["desc"], color=meta["color"])
        files_data.append(finfo)
        files_by_path[rel] = finfo

    edge_map: dict[tuple[str, str], dict[str, Any]] = {}

    def add_edge(src: str, dst: str, etype: str, label: str, priority: int):
        if src == dst or src not in files_by_path or dst not in files_by_path:
            return
        key = (src, dst)
        if key not in edge_map or priority > edge_map[key]["priority"]:
            edge_map[key] = {"from": src, "to": dst, "type": etype, "label": label, "priority": priority}

    for entry_f, router_f, prefix in include_router_edges:
        add_edge(entry_f, router_f, "router", f"라우터 연결 ({prefix})" if prefix else "라우터 연결", 5)

    model_by_table = {m["tablename"]: m for m in all_models}
    model_by_name = {m["name"]: m for m in all_models}
    erd_edges: list[dict[str, Any]] = []
    erd_pair_seen: set[tuple[str, str]] = set()

    for m in all_models:
        for col in m["columns"]:
            if col["fk"]:
                parts = col["fk"].split(".")
                ref_table = parts[-2] if len(parts) >= 2 else parts[0]
                ref_col = parts[-1] if len(parts) >= 2 else "id"
                target_m = model_by_table.get(ref_table)
                if target_m and target_m["id"] != m["id"]:
                    add_edge(m["file"], target_m["file"], "fk", f"FK → {ref_table}", 4)
                    erd_edges.append({
                        "from": m["id"], "to": target_m["id"],
                        "from_col": col["name"], "to_col": ref_col, "kind": "fk",
                        "label": f"N:1  {col['name']} → {ref_table}.{ref_col}",
                    })
                    erd_pair_seen.add((m["id"], target_m["id"]))
                    erd_pair_seen.add((target_m["id"], m["id"]))

    for m in all_models:
        for rel_item in m["relationships"]:
            target_text = rel_item["target"] or ""
            for mname, target_m in model_by_name.items():
                if target_m["id"] == m["id"]:
                    continue
                if re.search(rf"\b{re.escape(mname)}\b", target_text):
                    if (m["id"], target_m["id"]) not in erd_pair_seen:
                        erd_edges.append({
                            "from": m["id"], "to": target_m["id"],
                            "from_col": rel_item["name"], "to_col": "", "kind": "rel",
                            "label": f"연관: {rel_item['name']} ↔ {mname}",
                        })
                        erd_pair_seen.add((m["id"], target_m["id"]))
                        erd_pair_seen.add((target_m["id"], m["id"]))

    for f in files_data:
        src = f["path"]
        for dst in f["internal_imports"]:
            dst_role = files_by_path[dst]["role"]
            if dst_role == "SCHEMA":
                add_edge(src, dst, "schema", "스키마 검증", 3)
            elif dst_role == "MODEL":
                add_edge(src, dst, "model", "DB 모델 사용", 3)
            elif dst_role == "SERVICE":
                add_edge(src, dst, "service", "로직 호출", 3)
            elif dst_role == "DB_CONFIG":
                add_edge(src, dst, "db", "DB 세션 연결", 2)
            elif dst_role == "ROUTER":
                add_edge(src, dst, "router", "라우터 참조", 3)
            else:
                add_edge(src, dst, "import", "import", 1)

    edges = [{k: v for k, v in e.items() if k != "priority"} for e in edge_map.values()]
    for f in files_data:
        f["out_links"] = [e for e in edges if e["from"] == f["path"]]
        f["in_links"] = [e for e in edges if e["to"] == f["path"]]

    schema_by_name = {s["name"]: s for s in all_schemas}
    router_to_entry = {router_f: entry_f for entry_f, router_f, _ in include_router_edges}

    for ep in all_endpoints:
        ext_prefix = include_router_prefixes.get(ep["file"], "")
        combined = (ext_prefix.rstrip("/") + "/" + ep["local_prefix"].strip("/") + "/" + ep["raw_path"].lstrip("/")).replace("//", "/")
        if not combined.startswith("/"):
            combined = "/" + combined
        if len(combined) > 1 and combined.endswith("/"):
            combined = combined[:-1]
        ep["full_path"] = combined
        ep["summary_ko"] = describe_endpoint_ko(ep["method"], combined, ep["func_name"], ep["doc"])

        path_vars = set(re.findall(r"\{([^}:]+)", combined))
        for p in ep["params"]:
            if p["name"] in path_vars:
                p["role"] = "URL 경로 변수"

        used_names: set[str] = ep["_used_names"]
        text_pool = " ".join([ep["response"]] + [p["type"] for p in ep["params"]] + list(used_names))
        sym_map = imported_symbols_by_file.get(ep["file"], {})

        steps: list[dict[str, Any]] = []
        seen_files: set[str] = set()

        def push_step(stage: str, title: str, fpath: str, detail: str, color: str, line: int = 0):
            if not fpath or fpath not in files_by_path:
                return
            if fpath in seen_files and stage != "ROUTER":
                return
            seen_files.add(fpath)
            steps.append({"stage": stage, "title": title, "file": fpath, "detail": detail, "color": color, "line": line})

        entry_file = router_to_entry.get(ep["file"])
        if entry_file and entry_file != ep["file"]:
            push_step("ENTRY", "서버 진입", entry_file, f"FastAPI 앱이 요청을 {Path(ep['file']).name}로 전달", "#E040FB")

        push_step("ROUTER", "API 입구", ep["file"], f"{ep['method']} {combined} → {ep['func_name']}()", "#00E5FF", ep["line"])

        matched_schemas = [s for sname, s in schema_by_name.items() if re.search(rf"\b{re.escape(sname)}\b", text_pool)]
        schemas_by_file: dict[str, list[str]] = {}
        for sc in matched_schemas:
            schemas_by_file.setdefault(sc["file"], []).append(sc["name"])
        for sf, snames in schemas_by_file.items():
            push_step("SCHEMA", "입출력 검사표", sf, f"검증/응답 스키마: {', '.join(snames)}", "#FFD600")

        called_service_files: list[str] = []
        for sym, target_f in sym_map.items():
            if sym in used_names and target_f in files_by_path:
                if files_by_path[target_f]["role"] in ("SERVICE", "UTIL", "CONFIG"):
                    if target_f not in called_service_files:
                        called_service_files.append(target_f)
        for sv_f in called_service_files:
            push_step("SERVICE", "핵심 로직 처리", sv_f, f"{Path(sv_f).name} 함수 호출 및 데이터 가공", "#FF9100")

        matched_models = [m for mname, m in model_by_name.items() if re.search(rf"\b{re.escape(mname)}\b", text_pool)]
        models_by_file: dict[str, list[str]] = {}
        for md in matched_models:
            models_by_file.setdefault(md["file"], []).append(f"{md['name']}({md['tablename']})")

        for sv_f in called_service_files:
            for dep in files_by_path[sv_f]["internal_imports"]:
                if files_by_path[dep]["role"] == "MODEL" and dep not in models_by_file:
                    mnames = [m["name"] for m in files_by_path[dep]["models"]]
                    models_by_file[dep] = mnames or [Path(dep).name]

        for mf, mnames in models_by_file.items():
            push_step("MODEL", "DB 테이블", mf, f"테이블 조회/저장: {', '.join(mnames)}", "#00E676")

        db_cfg_files = [
            target_f for sym, target_f in sym_map.items()
            if sym in used_names and target_f in files_by_path and files_by_path[target_f]["role"] == "DB_CONFIG"
        ]
        for df in db_cfg_files:
            push_step("DB_CONFIG", "DB 연결 세션", df, "DB 세션(get_db)으로 실제 쿼리 실행", "#26A69A")

        ep["trace"] = steps
        del ep["_used_names"]

    return {
        "project_name": root.name,
        "root_path": str(root),
        "scanned_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "lanes": LANES,
        "stats": {
            "files": len(files_data),
            "endpoints": len(all_endpoints),
            "models": len(all_models),
            "schemas": len(all_schemas),
            "edges": len(edges),
            "erd_edges": len(erd_edges),
            "errors": sum(1 for f in files_data if f["syntax_error"]),
        },
        "files": files_data,
        "edges": edges,
        "endpoints": all_endpoints,
        "models": all_models,
        "erd_edges": erd_edges,
    }


def compute_fingerprint(root: Path) -> str:
    entries = []
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_DIRS and not d.startswith(".")
                             and not (Path(dirpath) / d).is_symlink())
        for fn in sorted(filenames):
            if fn.endswith(".py") and fn not in IGNORE_FILES:
                p = Path(dirpath) / fn
                try:
                    if not _inside_root(p, root_res):
                        continue
                    st = p.stat()
                    entries.append(f"{p.relative_to(root).as_posix()}:{int(st.st_mtime_ns)}:{st.st_size}")
                except OSError:
                    pass
    return "|".join(entries)


def print_cli_summary(data: dict[str, Any]):
    s = data["stats"]
    print("=" * 74)
    print(f" 🗺️  [{data['project_name']}] 동적 코드 지도 ({data['scanned_at']})")
    print(f" 📁 파일 {s['files']} | 🚪 API {s['endpoints']} | 🗄️ DB모델 {s['models']} | 📋 스키마 {s['schemas']} | 🔗 연결 {s['edges']}")
    print("=" * 74)
    for lane in data["lanes"]:
        lane_files = [f for f in data["files"] if f["lane"] == lane["id"] and not f["is_empty_init"]]
        if not lane_files:
            continue
        print(f"\n[{lane['title']}]")
        for f in lane_files:
            print(f"  • {f['path']:<36s} ({f['role_label']}, {f['mtime_label']})")
    if data["erd_edges"]:
        print("\n[DB 테이블 관계(ERD)]")
        for e in data["erd_edges"]:
            print(f"  • {e['from'].split('::')[-1]} ➔ {e['to'].split('::')[-1]}  ({e['label']})")
    print("=" * 74)


# ---------------------------------------------------------------------------
# 인터랙티브 시각 코드 지도 웹 UI
# (기존 3모드 + 초보자 주석 100% 유지 + '🧠 원리·의도' 탭 + '📖 원리 도감' 모달 추가)
# ---------------------------------------------------------------------------
HTML_PAGE = render_page("map")  # 기본 지도 단계 화면 (frontend/index.html)


# ---------------------------------------------------------------------------
# 로컬 전용 웹 서버 (127.0.0.1 바인딩 + Host 검사 + Path Traversal 차단)
# ---------------------------------------------------------------------------
def build_server(root: Path, port: int) -> ThreadingHTTPServer:
    """단독 지도 서버 객체를 만듭니다 (테스트에서도 재사용). 항상 127.0.0.1에만 바인딩합니다."""
    class CodeMapHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any):
            return

        def _send_json(self, obj: Any, status: int = 200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self) -> bool:
            """Host 헤더가 127.0.0.1/localhost + 이 서버 포트가 아니면 403 (DNS 리바인딩 차단)."""
            if local_guard.host_header_ok(self.headers.get("Host"), self.server.server_address[1]):
                return True
            self._send_json({"error": local_guard.HOST_REJECT_MESSAGE}, status=403)
            return False

        def do_GET(self):
            if not self._host_ok():
                return
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/":
                body = HTML_PAGE.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if send_static(self, parsed.path):  # /static/css/*.css, /static/js/*.js
                return

            if parsed.path == "/favicon.ico":  # 브라우저가 자동으로 묻는 아이콘: 콘솔 404 에러 대신 "내용 없음"
                self.send_response(204)
                self.end_headers()
                return

            if parsed.path == "/api/status":
                self._send_json({"fingerprint": compute_fingerprint(root)})
                return

            if parsed.path == "/api/map":
                self._send_json(scan_project(root))
                return

            if parsed.path == "/api/glossary":
                self._send_json(build_project_glossary(root))
                return

            if parsed.path == "/api/file":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = qs.get("path", [""])[0]
                try:
                    target = (root / rel).resolve()
                    target.relative_to(root.resolve())
                except Exception:
                    self._send_json({"error": "허용되지 않은 경로입니다."}, status=403)
                    return
                if not target.is_file() or target.suffix != ".py":
                    self._send_json({"error": "파이썬 파일을 찾을 수 없습니다."}, status=404)
                    return

                raw_content = target.read_text(encoding="utf-8", errors="replace")
                safe_content = mask_code_secrets(raw_content)

                # 현재 파일 메타데이터를 찾아 역할·연결 정보까지 원리 분석에 반영
                proj = scan_project(root)
                finfo = next((x for x in proj["files"] if x["path"] == rel), None)
                role = finfo["role"] if finfo else "UTIL"

                self._send_json({
                    "path": rel,
                    "content": safe_content,
                    "hints": explain_python_lines(safe_content),
                    "principles": analyze_file_principles(rel, role, safe_content, finfo),
                })
                return

            self.send_error(404)

    return ThreadingHTTPServer(("127.0.0.1", port), CodeMapHandler)


def run_server(root: Path, port: int, open_browser: bool):
    server = build_server(root, port)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print("=" * 72)
    print(f" 🗺️  시각 코드 지도 & 원리 학습 도우미 실행 중: {url}")
    print(f" 📁 감시 폴더: {root}")
    print(" ⚡ 파일 저장(Cmd+S) 시 브라우저가 2초 내 자동 갱신됩니다.")
    print(" 🛑 종료: Ctrl+C")
    print("=" * 72)

    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n시각 코드 지도 서버를 종료했습니다.")
        server.server_close()


def main():
    default_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Python 백엔드 동적 시각 코드 지도 & 원리 학습 도우미")
    parser.add_argument("target", nargs="?", default=str(default_root), help="분석할 프로젝트 폴더 경로")
    parser.add_argument("-p", "--port", type=int, default=8765, help="로컬 서버 포트 (기본 8765)")
    parser.add_argument("--cli", action="store_true", help="터미널 텍스트 요약만 출력")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 실행 끄기")
    args = parser.parse_args()

    root = Path(args.target).expanduser().resolve()
    if not root.is_dir():
        print(f"⚠️ 폴더를 찾을 수 없습니다: {root}", file=sys.stderr)
        sys.exit(1)

    if args.cli:
        print_cli_summary(scan_project(root))
        return

    run_server(root, args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
