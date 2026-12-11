#!/usr/bin/env python3
"""
devtools/logclean.py — 백엔드/인프라/보안 터미널 로그 정제 & 진단 CLI (표준 라이브러리 전용)

사용 예시 (프로젝트 최상위 폴더 기준 상대 경로):
  1) 대화형 모드 (직접 붙여넣기 / 클립보드 / 파일 드래그)
     python devtools/logclean.py
  2) 클립보드 1회 즉시 분석
     python devtools/logclean.py --clip
  3) 실시간 파이프 (Uvicorn / FastAPI / Docker)
     uvicorn app.main:app 2>&1 | python devtools/logclean.py
  4) 로그 파일 요약 (JSON으로 받고 싶으면 --json)
     python devtools/logclean.py server.log
     python devtools/logclean.py server.log --json
  5) 보안 경고 기준: 60초 안에 같은 IP에서 4번 이상 (기본값)
     python devtools/logclean.py server.log --threshold 5 --window 30
  6) 스튜디오 지도와 연결 (에러가 나면 해당 파일 카드가 깜빡임)
     uvicorn app.main:app 2>&1 | python devtools/live_errors.py --pipe --root .
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from typing import Optional
from urllib.parse import urlsplit


def _setup_console() -> None:
    """Windows 터미널 ANSI 컬러 및 UTF-8 입출력 활성화.

    예전에는 import 하는 순간 실행되어, live_errors.py처럼 이 파일을 불러다 쓰는 쪽의
    터미널 설정까지 바꿔버렸습니다. 이제는 직접 실행(main)할 때만 호출합니다.
    """
    if os.name == "nt":
        os.system("")
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# ANSI 컬러 유틸
# ---------------------------------------------------------------------------
class Color:
    ENABLED = True
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"

    @classmethod
    def c(cls, text: str, *styles: str) -> str:
        if not cls.ENABLED:
            return text
        return "".join(styles) + text + cls.RESET


# ---------------------------------------------------------------------------
# 1. 민감정보(PII / 비밀번호 / 토큰) 자동 마스킹
# ---------------------------------------------------------------------------
# 모든 패턴은 "반복 안의 반복" 같은 위험한 구조(ReDoS)를 쓰지 않고, 값 길이에 상한을 두었습니다.
# 순서가 중요합니다: 헤더 통째 마스킹 → JWT → key=value 순서.
MASK_PATTERNS = [
    # DB 접속 주소 안의 비밀번호: postgresql://user:비밀번호@host
    (re.compile(r"((?:postgres(?:ql)?|mysql|mariadb|redis|rediss|mongodb(?:\+srv)?|amqp)://[^:\s/@]{1,200}:)([^@\s]{1,500})(@)", re.I), r"\1[MASKED]\3"),
    # Authorization: Bearer xxx / Basic xxx / Token xxx (값 전체)
    (re.compile(r"(['\"]?Authorization['\"]?\s*[:=]\s*['\"]?(?:Bearer|Basic|Token|Digest)\s+)([^\s'\",;]{1,4000})", re.I), r"\1[MASKED]"),
    # Cookie / Set-Cookie 헤더: 값 부분 전체 (세션 ID가 들어 있음)
    (re.compile(r"((?:Set-)?Cookie\s*:\s*)([^\r\n]{1,4000})", re.I), r"\1[MASKED]"),
    # API 키 헤더: X-API-Key / X-Auth-Token / X-Access-Token
    (re.compile(r"(X-(?:API-Key|Auth-Token|Access-Token|Secret)\s*:\s*)([^\s'\",;]{1,4000})", re.I), r"\1[MASKED]"),
    # JWT: header.payload.signature (서명이 비어 있는 alg=none 형태도 포함)
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,2000}\.eyJ[A-Za-z0-9_-]{4,8000}\.[A-Za-z0-9_-]{0,2000}"), "[MASKED_JWT]"),
    # key=value / key: value 형태의 비밀값 (쿼리스트링 ?token=... 포함)
    (re.compile(
        r"((?<![A-Za-z0-9])['\"]?(?:password|passwd|pwd|pw|secret|client_?secret|api_?key|apikey|access_?token|refresh_?token|id_?token"
        r"|token|auth_?token|session_?id|sessionid|private_?key|jwt)['\"]?\s*[=:]\s*['\"]?)([^'\"&\s,;}]{1,4000})",
        re.I,
    ), r"\1[MASKED]"),
]

# 이메일 주소 마스킹은 선택 기능입니다 (--mask-email). 진단에 이메일이 필요한 경우가 있어 기본은 꺼둠.
EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]{1,64})@([A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24})\b")
MASK_EMAIL = False

# 터미널 색상 코드(ESC[...m)는 정규식 매칭을 방해하므로 먼저 지웁니다. (Docker 로그에 자주 섞임)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]{0,20}[A-Za-z]")


def mask_sensitive(text: str, mask_email: Optional[bool] = None) -> tuple[str, bool]:
    """비밀번호·토큰·쿠키 등을 [MASKED]로 바꿉니다. (바뀐 텍스트, 하나라도 바꿨는지)"""
    masked_any = False
    out = text
    for pat, repl in MASK_PATTERNS:
        out, n = pat.subn(repl, out)
        if n > 0:
            masked_any = True
    if MASK_EMAIL if mask_email is None else mask_email:
        out, n = EMAIL_RE.subn(lambda m: m.group(1)[:1] + "***@" + m.group(2), out)
        masked_any = masked_any or n > 0
    return out, masked_any


# 키 이름을 단어로 나눠 판정합니다. "monkey"·"keyboard"처럼 글자만 포함한 키는 가리지 않습니다.
_SECRET_WORDS = {
    "password", "passwd", "pwd", "pw", "pass", "secret", "token", "key",
    "credential", "credentials", "auth", "authorization", "authentication",
    "cookie", "jwt", "bearer", "session",
}
# 붙여 쓴 흔한 형태(apikey, accesstoken)는 단어 경계가 없어 목록으로 처리합니다.
_SECRET_COMPOUNDS = {
    "apikey", "accesstoken", "refreshtoken", "idtoken", "authtoken",
    "clientsecret", "privatekey", "secretkey", "accesskey", "sessionid",
    "userpassword", "newpassword", "oldpassword",
}

# 소문자로 붙여 쓴 dbpassword·csrftoken 같은 키용. key는 monkey 때문에 넣지 않습니다.
_SECRET_SUFFIXES = ("password", "passwd", "secret", "credential", "credentials", "token", "apikey")


def is_secret_key(key: str) -> bool:
    """키 이름을 밑줄·하이픈·점·공백·camelCase 경계로 나눠 비밀값 키인지 판정합니다."""
    name = re.sub(r"[_\-. ]+", " ", str(key))
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    name = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", name)
    words = re.findall(r"[A-Za-z0-9]+", name.lower())
    if any(word in _SECRET_WORDS or word in _SECRET_COMPOUNDS or word.endswith(_SECRET_SUFFIXES) for word in words):
        return True
    return "".join(words) in _SECRET_COMPOUNDS


MAX_JSON_LINE_BYTES = 64 * 1024


def _mask_json_value(value):
    if isinstance(value, dict):
        out = {}
        changed = False
        for key, item in value.items():
            if isinstance(key, str) and is_secret_key(key):
                out[key] = "[MASKED]"
                changed = True
            else:
                out[key], nested_changed = _mask_json_value(item)
                changed = changed or nested_changed
        return out, changed
    if isinstance(value, list):
        out = []
        changed = False
        for item in value:
            masked, nested_changed = _mask_json_value(item)
            out.append(masked)
            changed = changed or nested_changed
        return out, changed
    if isinstance(value, str):
        return mask_sensitive(value)
    return value, False


def mask_line(text: str) -> tuple[str, bool]:
    """한 줄 로그를 가려 저장해도 안전한 텍스트와 변경 여부로 돌려줍니다."""
    source = ANSI_RE.sub("", text)
    line = source.rstrip("\r\n")
    prefix = ""
    candidate = line.lstrip()
    prefix = line[: len(line) - len(candidate)]
    if not candidate.startswith("{") and "|" in line:
        split = line.find("|") + 1
        tail = line[split:]
        after_pipe = tail.lstrip()
        if after_pipe.startswith("{"):
            prefix, candidate = line[:split + len(tail) - len(after_pipe)], after_pipe
    if candidate.startswith("{") and len(line.encode("utf-8", errors="replace")) <= MAX_JSON_LINE_BYTES:
        try:
            value = json.loads(candidate)
        except (ValueError, TypeError):
            value = None
        if isinstance(value, dict):
            value, changed = _mask_json_value(value)
            return prefix + json.dumps(value, ensure_ascii=False), changed
    return mask_sensitive(source)


# ---------------------------------------------------------------------------
# 2. 한글 원인 진단 사전 (Python / FastAPI / DB / Nginx / Linux)
# ---------------------------------------------------------------------------
# 위에서부터 순서대로 검사해 처음 맞는 규칙 1개를 씁니다. 구체적인 규칙을 위쪽에 둡니다.
DIAGNOSIS_RULES: list[tuple[re.Pattern, str]] = [
    # --- FastAPI / Pydantic ---
    (re.compile(r"ResponseValidationError"),
     "API 함수가 돌려준 값이 response_model 스키마와 맞지 않습니다(서버 쪽 500). 반환 dict/객체의 필드 이름·타입이 응답 스키마와 같은지 확인하세요."),
    (re.compile(r"RequestValidationError|422 Unprocessable|Field required|validation errors? for", re.I),
     "요청 JSON 필드명·타입·필수값이 Pydantic 스키마와 다릅니다(422). 프론트 전송 payload와 스키마 정의를 대조하세요. /docs 에서 직접 보내 보면 빠릅니다."),
    (re.compile(r'Form data requires "python-multipart"|python-multipart', re.I),
     "Form()/OAuth2PasswordRequestForm/UploadFile을 쓰려면 `pip install python-multipart`가 필요합니다."),
    (re.compile(r"Error loading ASGI app|Could not import module \"([^\"]+)\"|Attribute \"(\w+)\" not found in module", re.I),
     "uvicorn 실행 경로가 틀렸습니다. `uvicorn 모듈경로:앱변수` 형식(예: app.main:app)과, 명령을 실행한 폴더가 프로젝트 최상위인지 확인하세요."),
    # --- SQLAlchemy / Alembic ---
    (re.compile(r"Target database is not up to date", re.I),
     "DB가 최신 마이그레이션이 아닙니다. 새 리비전을 만들기 전에 `alembic upgrade head`를 먼저 실행하세요."),
    (re.compile(r"Can't locate revision identified by '([^']+)'", re.I),
     "DB의 alembic_version 테이블에 기록된 리비전 '{0}' 파일이 versions/ 폴더에 없습니다. 삭제된 마이그레이션 파일이나 다른 브랜치의 DB인지 확인하세요."),
    (re.compile(r"Multiple head revisions are present", re.I),
     "마이그레이션 갈래(head)가 여러 개입니다. `alembic heads`로 확인하고 `alembic merge heads -m \"merge\"`로 합치세요."),
    (re.compile(r"(?:no such column|column \"?([\w.]+)\"? does not exist|Unknown column)", re.I),
     "모델에는 있는 컬럼이 실제 DB 테이블에는 없습니다. 모델을 고친 뒤 `alembic revision --autogenerate` → `alembic upgrade head`를 실행했는지 확인하세요."),
    (re.compile(r"DetachedInstanceError|is not bound to a Session", re.I),
     "세션이 닫힌 뒤에 ORM 객체의 관계 속성에 접근했습니다. 세션 안에서 필요한 값을 미리 읽거나 selectinload로 함께 불러오세요."),
    (re.compile(r"PendingRollbackError|transaction has been rolled back", re.I),
     "앞선 DB 에러 뒤에 rollback 없이 같은 세션을 계속 썼습니다. except 블록에서 `db.rollback()`을 호출하세요."),
    (re.compile(r"QueuePool limit|TimeoutError: QueuePool", re.I),
     "DB 커넥션 풀이 고갈되었습니다. 세션을 닫지 않는 코드(yield/finally 누락)나 너무 긴 트랜잭션을 확인하세요."),
    (re.compile(r"database is locked", re.I),
     "SQLite 파일이 다른 연결에 의해 잠겨 있습니다. 동시에 쓰는 프로세스(DB 브라우저 등)를 닫고, 커밋을 빨리 끝내세요."),
    (re.compile(r"ImportError: cannot import name '([^']+)' from '([^']+)'"),
     "'{1}' 모듈에 '{0}' 이름이 없거나 파일명·변수명 오타(예: model vs models) 또는 순환 참조입니다. __init__.py와 실제 정의 이름을 확인하세요."),
    (re.compile(r"ModuleNotFoundError: No module named '([^']+)'"),
     "'{0}' 패키지가 현재 가상환경(.venv)에 없거나 PYTHONPATH가 잘못되었습니다. 가상환경 활성화 및 pip install 여부를 확인하세요."),
    (re.compile(r"ValidationError|422 Unprocessable", re.I),
     "요청 JSON 필드명·타입·필수값이 Pydantic 스키마와 다릅니다. 프론트 전송 payload와 스키마 정의를 대조하세요."),
    (re.compile(r"'NoneType' object has no attribute '([^']+)'"),
     "DB 조회 결과 등이 None인데 '.{0}'에 바로 접근했습니다. 조회 직후 `if not obj: raise HTTPException(404)` 예외 처리를 추가하세요."),
    (re.compile(r"OperationalError.*(?:no such table|relation \"([^\"]+)\" does not exist)", re.I),
     "DB에 테이블이 생성되지 않았습니다. `alembic upgrade head` 마이그레이션 실행 여부와 연결된 DB 주소를 확인하세요."),
    (re.compile(r"OperationalError.*(?:connection refused|could not connect|Can't connect|timeout)", re.I),
     "DB 서버에 연결할 수 없습니다. DB 컨테이너/서비스 실행 상태, 포트, 호스트명(localhost vs docker 서비스명)을 확인하세요."),
    (re.compile(r"IntegrityError|duplicate key|UNIQUE constraint|Duplicate entry", re.I),
     "고유(UNIQUE) 제약 위반 또는 NOT NULL/외래키(FK) 제약 위반입니다. 중복 데이터 삽입이나 참조 ID 존재 여부를 확인하세요."),
    (re.compile(r"password authentication failed|Access denied for user|NOAUTH", re.I),
     "DB/Redis 계정 또는 비밀번호 인증 실패입니다. `.env` 파일의 접속 정보와 컨테이너 환경변수가 일치하는지 확인하세요."),
    (re.compile(r"deadlock detected|Lock wait timeout", re.I),
     "트랜잭션 교착상태(Deadlock) 또는 락 대기 초과입니다. UPDATE/DELETE 순서를 통일하고 트랜잭션 범위를 줄이세요."),
    # \b가 없으면 "room", "zoom" 같은 단어에도 걸리는 오탐이 있었습니다.
    (re.compile(r"\bOOM\b|Out of memory|MISCONF Redis", re.I),
     "메모리 부족(OOM) 또는 Redis 디스크 스냅샷(RDB) 저장 실패입니다. `free -h`, `df -h`로 메모리와 디스크 여유 공간을 확인하세요."),
    (re.compile(r"502 Bad Gateway|upstream prematurely closed|connect\(\) failed.*upstream", re.I),
     "Nginx 뒷단의 백엔드(Uvicorn/Gunicorn)가 꺼져 있거나 응답 중 크래시했습니다. 백엔드 프로세스 상태와 포트를 확인하세요."),
    (re.compile(r"504 Gateway Time-?out|upstream timed out", re.I),
     "백엔드 응답이 Nginx 타임아웃을 초과했습니다. 느린 DB 쿼리, 외부 API 대기, 무한 루프 여부를 점검하세요."),
    (re.compile(r"\bCORS\b|Access-Control-Allow-Origin", re.I),
     "브라우저 출처(프로토콜+도메인+포트) 불일치 차단입니다. FastAPI CORSMiddleware의 allow_origins 목록을 확인하세요."),
    (re.compile(r"Address already in use|Errno 98|Errno 48|Errno 10048|WinError 10048", re.I),
     "이미 다른 프로세스가 해당 포트를 점유 중입니다. `{0}`으로 기존 프로세스를 확인해 종료하거나 다른 포트로 실행하세요."),
    (re.compile(r"KeyError:\s*(.+)"),
     "딕셔너리에 키({0})가 존재하지 않습니다. `.get()` 기본값 처리 또는 입력 데이터 키 이름을 확인하세요."),
    (re.compile(r"TypeError: .*missing \d+ required positional argument|takes \d+ positional argument"),
     "함수 호출 인자 개수가 정의와 맞지 않습니다. 의존성(Depends)이나 메서드 시그니처를 확인하세요."),
    (re.compile(r"Failed password|Invalid user"),
     "SSH 원격 로그인 실패입니다. 동일 IP에서 반복 발생 시 무차별 대입(Brute Force) 공격이므로 IP 차단/키 인증 전환을 점검하세요."),
    (re.compile(r"401 Unauthorized|403 Forbidden"),
     "인증 토큰 누락/만료(401) 또는 접근 권한 부족(403)입니다. 헤더 토큰과 권한 체크 로직을 확인하세요."),
    (re.compile(r"ZeroDivisionError"),
     "0으로 나누었습니다. 나누는 값이 0이 될 수 있는 입력인지 확인하고 미리 검사하세요."),
    (re.compile(r"RecursionError"),
     "함수가 자기 자신을 끝없이 호출했습니다(재귀 종료 조건 누락) 또는 모델↔스키마가 서로를 무한히 참조합니다."),
]

# 상태코드만 보고 붙이는 기본 진단 (Uvicorn 접근 로그에는 에러 메시지가 없기 때문)
STATUS_DIAGNOSIS = {
    400: "요청 형식이나 비즈니스 규칙에 어긋났습니다. 응답 본문의 detail 메시지를 확인하세요.",
    401: "인증 토큰이 없거나 만료/위조되었습니다. Authorization: Bearer 헤더와 로그인 토큰을 확인하세요.",
    403: "로그인은 되었지만 권한(관리자/소유자)이 없습니다. 권한 체크 의존성을 확인하세요.",
    404: "경로(URL) 오타이거나 조회한 ID의 데이터가 없습니다. 라우터 prefix와 경로 변수를 확인하세요.",
    405: "경로는 있지만 HTTP 메서드(GET/POST 등)가 다릅니다. 데코레이터(@router.get/post)를 확인하세요.",
    409: "이미 존재하는 데이터와 충돌했습니다(중복 이메일/ISBN 등).",
    413: "요청 본문(업로드 파일 등)이 너무 큽니다. 서버/Nginx의 최대 크기 설정을 확인하세요.",
    422: "요청 JSON 필드명·타입·필수값이 Pydantic 스키마와 다릅니다. 응답 본문의 detail[].loc 에 틀린 필드가 적혀 있습니다.",
    429: "요청이 너무 많아 제한(Rate Limit)에 걸렸습니다.",
    500: "백엔드 코드에서 예외가 터졌습니다. 바로 위/아래의 Traceback 위치(파일:줄)를 확인하세요.",
    502: "앞단 프록시가 백엔드에 연결하지 못했습니다. 백엔드 프로세스와 포트를 확인하세요.",
    503: "서버가 일시적으로 요청을 처리할 수 없습니다(과부하/재시작 중).",
    504: "백엔드 응답이 시간 초과되었습니다. 느린 DB 쿼리나 외부 API 대기를 확인하세요.",
}


def port_check_command() -> str:
    """현재 OS에서 포트를 확인하는 명령을 돌려줍니다."""
    return "netstat -ano | findstr :8000" if os.name == "nt" else "lsof -i :8000"


def diagnose(text: str) -> str:
    """로그 문장에서 원인을 찾아 한글 설명을 돌려줍니다. 못 찾으면 빈 문자열."""
    for pat, template in DIAGNOSIS_RULES:
        m = pat.search(text[:4000])  # 아주 긴 줄은 앞부분만 검사 (속도 보호)
        if m:
            groups = [g or "" for g in m.groups()]
            try:
                if "{0}" in template and not groups:
                    groups = [port_check_command()]
                return template.format(*groups)
            except Exception:
                return template
    return ""


# ---------------------------------------------------------------------------
# 3. 보안 이상 징후 탐지 패턴
# ---------------------------------------------------------------------------
SCAN_PATH_RE = re.compile(
    r"(?:/\.env|/\.git|/wp-login\.php|/wp-admin|/phpmyadmin|/config\.php|/admin\.php"
    r"|/actuator|/cgi-bin|/shell\.php|\.\./|union\s+select|<script|etc/passwd)",
    re.I,
)


# ---------------------------------------------------------------------------
# 4. 로그 파서 정규식
# ---------------------------------------------------------------------------
EG_BORDER_RE = re.compile(r"^\s*(?:[|+]\s?)+(?:-[-+]*\s*)?")
EG_HEADER_RE = re.compile(r"^(?:\+-+|-+\s*\d+\s*-+|Exception Group Traceback.*|\+\s*Exception Group Traceback.*)$")
DOCKER_PREFIX_RE = re.compile(r"^([a-zA-Z0-9_.-]+(?:-\d+)?)\s+\|\s+(.*)$")
CARET_NOISE_RE = re.compile(r"^\s*[~^]+\s*$")
TB_FILE_RE = re.compile(r'^\s*File "([^"]+)", line (\d+), in (.+)$')
EXC_LINE_RE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt|Failure))(?::\s*(.*))?$")

UVICORN_REQ_RE = re.compile(
    r'^(?:INFO|WARNING|ERROR):\s+\[?([0-9a-fA-F.:]+?)\]?:\d+\s+-\s+"(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+([^\s"]+)\s+HTTP/[\d.]+"\s+(\d{3})\b'
)
# Uvicorn/파이썬 logging 형식의 일반 줄: "ERROR:    메시지" (PostgreSQL의 "ERROR:  메시지"와 구분하려고 먼저 검사)
UVICORN_LOG_RE = re.compile(r"^(INFO|WARNING|ERROR|CRITICAL|DEBUG):\s{2,}(.*)$")
NGINX_ACCESS_RE = re.compile(
    r'^([0-9a-fA-F.:]+)\s+\S+\s+\S+\s+\[([^\]]+)\]\s+"(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+([^\s"]+)\s+HTTP/[\d.]+"\s+(\d{3})\s+(\d+|-)'
)
NGINX_ERROR_RE = re.compile(r"^\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2}\s+\[(error|crit|alert|emerg|warn)\]\s+\d+#\d+:\s+(.*)$")
PG_ERR_RE = re.compile(r"\b(ERROR|FATAL|PANIC):\s+(.*)$")
MYSQL_ERR_RE = re.compile(r"(?:\[ERROR\]|ERROR\s+\d{4}\s*\([^)]+\):)\s*(.*)$")
REDIS_ERR_RE = re.compile(r"^\d+:[A-Z]\s+\d+\s+\w+\s+\d{4}\s+[\d:.]+\s+#\s+(.*)$")
SSH_FAIL_RE = re.compile(r"(?:Failed password|Invalid user)\s+(?:for\s+(?:invalid user\s+)?)?(\S+)(?:.*from\s+([0-9a-fA-F.:]+))?")
NOISE_LINE_RE = re.compile(
    r"^(?:(?:\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}[,.]\d{3}\s+)?INFO\s+sqlalchemy\.engine(?:\.\w+)?|INFO:\s+(?:Started|Waiting|Application|Uvicorn running|Will watch|Shutting down|Finished)"
    r"|\(Background on this error at:)"
)
RELOAD_LINE_RE = re.compile(r"\b(?:StatReload|WatchFiles) detected changes? in (.+?)\. Reloading\.\.\.$")

LIB_PATH_MARKERS = (
    "<frozen",
    ".venv",
    "/venv/",
    "\\venv\\",
    "site-packages",
    "dist-packages",
    "/lib/python",
    "\\lib\\python",
    # 예전의 "\\lib\\"는 C:\\proj\\app\\lib\\utils.py 같은 내 코드까지 라이브러리로 숨겼습니다.
    "\\programs\\python\\",
    "python.framework",
    "/opt/homebrew/cellar/python",
    "/usr/local/cellar/python",
    "importlib",
)


# 예외가 연쇄될 때(raise ... from e / except 안에서 또 예외) 두 트레이스백 사이에 찍히는 문장
TB_CHAIN_RE = re.compile(
    r"^(?:The above exception was the direct cause of the following exception:"
    r"|During handling of the above exception, another exception occurred:)$"
)


def is_user_frame(path: str) -> bool:
    # "<string>", "<frozen runpy>"처럼 꺾쇠로 감싼 이름은 실제 파일이 아니므로(eval/exec 등) 제외
    if path.startswith("<"):
        return False
    low = path.lower().replace("\\", "/")
    return not any(m.replace("\\", "/") in low for m in LIB_PATH_MARKERS)


# ---------------------------------------------------------------------------
# 5. 정제 이벤트 구조체
# ---------------------------------------------------------------------------
@dataclass
class LogEvent:
    severity: str
    category: str
    title: str
    service: str = ""
    request_ctx: str = ""
    location: str = ""
    code_line: str = ""
    extra_lines: list[str] = field(default_factory=list)
    diagnosis: str = ""
    masked: bool = False
    count: int = 1
    first_seen: float = field(default_factory=time.time)
    source_ip: str = ""

    def signature(self) -> str:
        norm_title = re.sub(r"\b\d+\b", "<N>", self.title)[:140]
        sig = f"{self.category}|{self.location}|{norm_title}"
        if self.source_ip:
            sig = f"{sig}|{self.source_ip}"
        return sig

    def to_dict(self) -> dict:
        """--json 출력용 딕셔너리"""
        return asdict(self)


# ---------------------------------------------------------------------------
# 6. 핵심 엔진 (스트리밍 + 배치/대화형 겸용)
# ---------------------------------------------------------------------------
class LogCleanerEngine:
    """로그를 한 줄씩 받아(feed_line) 노이즈를 숨기고, 에러를 이벤트로 묶어 출력합니다.

    live_errors.py의 NotifyingLogEngine이 이 클래스를 상속해 _emit_event()를 덮어씁니다.
    (생성자 인자 stream_mode/show_all/threshold와 _emit_event(ev) 이름은 바꾸지 마세요)
    """

    def __init__(
        self,
        stream_mode: bool = True,
        show_all: bool = False,
        threshold: int = 4,
        window_sec: float = 60.0,
        json_mode: bool = False,
    ):
        self.stream_mode = stream_mode
        self.show_all = show_all
        self.sec_threshold = max(1, int(threshold))  # 0이나 음수면 매 요청마다 경고하는 문제 방지
        self.sec_window = max(1.0, float(window_sec))  # 보안 경고 시간창(초)
        self.json_mode = json_mode
        self._now = time.time  # 테스트에서 시간을 바꿔 끼울 수 있게 함수로 보관

        self.total_lines = 0
        self.noise_skipped = 0
        self.masked_count = 0

        self.last_request: dict[str, tuple[str, float]] = {}

        self.in_tb = False
        self.tb_service = ""
        self.tb_frames: list[tuple[str, str, str, str]] = []
        self.tb_exc_type = ""
        self.tb_exc_msg = ""
        self.tb_sql = ""
        self.tb_masked = False
        self.tb_waiting_code = False
        self.tb_causes: list[str] = []  # 연쇄 예외에서 먼저 터진 "원인" 예외 제목들

        self.events_by_sig: dict[str, LogEvent] = {}
        self.event_order: list[str] = []
        self.last_stream_sig: Optional[str] = None
        self.last_stream_repeat = 0

        # 전체 누적 횟수 (요약 리포트용)
        self.sec_401_by_ip: Counter = Counter()
        self.sec_404_by_ip: Counter = Counter()
        self.sec_ssh_by_ip: Counter = Counter()
        self.sec_scan_paths: Counter = Counter()
        # 시간창 경고용: 키("401:IP") → 최근 발생 시각들 / 마지막 경고 시각
        self._sec_hits: dict[str, deque] = {}
        self._sec_last_alert: dict[str, float] = {}

    def _window_count(self, key: str) -> tuple[int, bool]:
        """최근 sec_window초 안의 발생 횟수를 세고, 지금 경고를 띄워야 하는지 알려줍니다.

        - 오래된 기록은 버리므로 하루 종일 가끔 나는 401은 경고가 되지 않습니다.
        - 한 번 경고한 뒤에는 같은 시간창 동안 다시 경고하지 않습니다(도배 방지).
        """
        now = self._now()
        hits = self._sec_hits.setdefault(key, deque())
        hits.append(now)
        while hits and now - hits[0] > self.sec_window:
            hits.popleft()
        cnt = len(hits)
        last = self._sec_last_alert.get(key)
        should_alert = cnt >= self.sec_threshold and (last is None or now - last > self.sec_window)
        if should_alert:
            self._sec_last_alert[key] = now
        return cnt, should_alert

    def _emit_event(self, ev: LogEvent):
        if ev.masked:
            self.masked_count += 1
        if not ev.diagnosis:
            ev.diagnosis = diagnose(f"{ev.title} {' '.join(ev.extra_lines)}")

        sig = ev.signature()
        if sig in self.events_by_sig:
            self.events_by_sig[sig].count += 1
            if not self.stream_mode:
                return
            if self.json_mode:
                # JSON 줄 출력에서는 \r 덮어쓰기 대신 count가 늘어난 이벤트를 다시 한 줄로 냅니다
                self.print_event(self.events_by_sig[sig])
                return
            if sig == self.last_stream_sig:
                self.last_stream_repeat += 1
                msg = f"  ↻ 동일 에러 반복 압축 중 (×{self.events_by_sig[sig].count}회)"
                if sys.stdout.isatty():
                    # 터미널: 같은 줄을 \r로 덮어써서 화면을 깔끔하게 유지
                    sys.stdout.write(f"\r{Color.c(msg, Color.DIM, Color.YELLOW)}")
                else:
                    # 파일/파이프: \r 덮어쓰기가 안 되므로 한 줄씩 남깁니다
                    sys.stdout.write(msg + "\n")
                sys.stdout.flush()
                return
        else:
            self.events_by_sig[sig] = ev
            self.event_order.append(sig)

        if self.stream_mode:
            if self.last_stream_repeat > 0:
                print()
                self.last_stream_repeat = 0
            self.last_stream_sig = sig
            self.print_event(self.events_by_sig[sig])

    def _flush_traceback(self):
        if not self.in_tb:
            return
        user_frames = [f for f in self.tb_frames if is_user_frame(f[0])]
        target = user_frames[-1] if user_frames else (self.tb_frames[-1] if self.tb_frames else None)

        location = f"{target[0]}:{target[1]} in {target[2]}" if target else ""
        code_line = target[3] if target else ""
        exc_title = f"{self.tb_exc_type}: {self.tb_exc_msg}".strip(": ") if self.tb_exc_type else "Python Traceback"

        extra = [f"원인 예외: {c}" for c in self.tb_causes]
        if len(user_frames) > 1:
            chain = " → ".join(f"{os.path.basename(f[0])}:{f[1]}({f[2]})" for f in user_frames[:-1])
            extra.append(f"호출 흐름: {chain}")
        if self.tb_sql:
            extra.append(self.tb_sql)
        hidden = len(self.tb_frames) - len(user_frames)
        if hidden > 0:
            extra.append(f"라이브러리/시스템 프레임 {hidden}개 숨김")

        req_ctx = ""
        if self.tb_service in self.last_request:
            ctx_str, ts = self.last_request[self.tb_service]
            if self._now() - ts < 5.0:
                req_ctx = ctx_str

        ev = LogEvent(
            severity="ERROR",
            category="PYTHON",
            title=exc_title,
            service=self.tb_service,
            request_ctx=req_ctx,
            location=location,
            code_line=code_line,
            extra_lines=extra,
            masked=self.tb_masked,
        )
        self.in_tb = False
        self.tb_service = ""
        self.tb_frames = []
        self.tb_exc_type = ""
        self.tb_exc_msg = ""
        self.tb_sql = ""
        self.tb_masked = False
        self.tb_waiting_code = False
        self.tb_causes = []

        self._emit_event(ev)

    def _check_security_http(self, ip: str, method: str, path: str, status: int, service: str):
        if SCAN_PATH_RE.search(path):
            self.sec_scan_paths[path.split("?")[0]] += 1
            self._emit_event(LogEvent(
                severity="SEC",
                category="SECURITY",
                title=f"민감 경로/공격 스캔 의심: {method} {path} ({status})",
                service=service,
                extra_lines=[f"출발지 IP: {ip}"],
                diagnosis="외부 스캐너가 설정파일(.env/.git)이나 취약점 경로를 탐색 중입니다. 200 OK 응답이 없는지 확인하고 반복 IP를 차단하세요.",
                source_ip=ip,
            ))

        win = int(self.sec_window)
        if status == 401:
            self.sec_401_by_ip[ip] += 1
            cnt, alert = self._window_count(f"401:{ip}")
            if alert:
                self._emit_event(LogEvent(
                    severity="SEC",
                    category="SECURITY",
                    title=f"401 인증 실패 급증 ({ip} — 최근 {win}초 동안 {cnt}회)",
                    service=service,
                    diagnosis="동일 IP에서 로그인/토큰 인증 실패가 급증했습니다. 계정 대입(Brute Force) 공격 가능성이 높습니다.",
                    source_ip=ip,
                ))
        elif status == 404:
            self.sec_404_by_ip[ip] += 1
            cnt, alert = self._window_count(f"404:{ip}")
            if alert:
                self._emit_event(LogEvent(
                    severity="SEC",
                    category="SECURITY",
                    title=f"404 Not Found 급증 ({ip} — 최근 {win}초 동안 {cnt}회)",
                    service=service,
                    diagnosis="없는 경로를 연속 조회 중입니다. 디렉터리 스캐닝 또는 잘못된 프론트 API 경로 호출인지 확인하세요.",
                    source_ip=ip,
                ))

    def _handle_uvicorn_request(self, ip: str, method: str, path: str, status: int, service: str,
                                was_masked: bool, request_id: str = "", show_ip: bool = True):
        req_str = f"{method} {path} → {status} (from {ip})"
        self.last_request[service] = (req_str, self._now())
        self._check_security_http(ip, method, path, status, service)
        extra = [f"클라이언트 IP: {ip}"] if show_ip else []
        if request_id:
            extra.append(f"요청 ID: {request_id}")

        if status >= 500:
            self._emit_event(LogEvent(
                severity="ERROR", category="API", title=f"서버 오류 {status}: {method} {path}",
                service=service, extra_lines=extra, masked=was_masked,
                diagnosis=STATUS_DIAGNOSIS.get(status, ""),
            ))
        elif status >= 400:
            self._emit_event(LogEvent(
                severity="WARN", category="API", title=f"클라이언트 오류 {status}: {method} {path}",
                service=service, extra_lines=extra, masked=was_masked,
                diagnosis=STATUS_DIAGNOSIS.get(status, ""),
            ))
        else:
            self.noise_skipped += 1
            if self.show_all and self.stream_mode:
                print(Color.c(f"  [OK] {req_str}", Color.DIM))

    @staticmethod
    def _first_json_value(obj: dict, keys: tuple[str, ...]):
        for key in keys:
            if key in obj and obj[key] is not None:
                return obj[key]
        return None

    def _feed_json(self, obj: dict, was_masked: bool, service: str):
        from loglevel_engine import normalize_level

        raw_level = self._first_json_value(obj, ("level", "levelname", "severity", "lvl"))
        level = normalize_level(str(raw_level)) if raw_level is not None else None
        message = self._first_json_value(obj, ("message", "msg", "event"))
        message = str(message) if message is not None else ""
        logger = self._first_json_value(obj, ("logger", "name"))
        logger = str(logger) if logger is not None else service
        service = logger or service
        request_id = self._first_json_value(obj, ("request_id", "req_id", "correlation_id"))
        request_id = str(request_id) if request_id not in (None, "") else ""

        method = self._first_json_value(obj, ("method",))
        path = self._first_json_value(obj, ("path",))
        if path is None:
            url = self._first_json_value(obj, ("url",))
            if isinstance(url, str):
                try:
                    path = urlsplit(url).path or "/"
                except ValueError:
                    path = None
        status_raw = self._first_json_value(obj, ("status", "status_code"))
        try:
            status = int(status_raw) if not isinstance(status_raw, bool) else None
        except (TypeError, ValueError, OverflowError):
            status = None
        has_request = isinstance(method, str) and bool(method) and isinstance(path, str) and bool(path) and status is not None
        has_request_context = isinstance(method, str) and bool(method) and isinstance(path, str) and bool(path)

        if logger.lower().startswith("sqlalchemy.engine") and level in ("INFO", "DEBUG"):
            self.noise_skipped += 1
            return

        if has_request_context:
            ip = self._first_json_value(obj, ("client_ip", "client", "ip", "remote_addr"))
            if ip in (None, ""):
                ip = "-"
            else:
                ip = str(ip)
                # source_ip·서명·출력에 제어문자·ANSI가 들어가지 않게 IP 글자만 허용
                if len(ip) > 64 or any(c not in "0123456789abcdefABCDEF.:" for c in ip):
                    ip = ""
            self.last_request[service] = (
                f"{method} {path} (요청 ID {request_id})" if request_id else f"{method} {path}", self._now()
            )

        exception = self._first_json_value(obj, ("error", "exc_info", "exception", "exc", "traceback", "stack"))
        has_traceback = isinstance(exception, str) and (
            "Traceback (most recent call last):" in exception or 'File "' in exception
        )
        if has_traceback:
            traceback = exception.replace("\\n", "\n")
            if "Traceback (most recent call last):" not in traceback:
                traceback = "Traceback (most recent call last):\n" + traceback
            total_lines = self.total_lines
            for tb_line in traceback.splitlines():
                self.feed_line(f"{service} | {tb_line}" if service else tb_line)
            self.total_lines = total_lines
            if self.in_tb:
                if not self.tb_exc_type and message:
                    self.tb_exc_type = message
                    self.tb_exc_msg = ""
                self._flush_traceback()

        if has_request:
            self._handle_uvicorn_request(ip, method, path, status, service, was_masked,
                                         request_id=request_id, show_ip=self._first_json_value(
                                             obj, ("client_ip", "client", "ip", "remote_addr")) not in (None, ""))
            return

        if has_traceback:
            return

        if level in ("ERROR", "CRITICAL"):
            self._emit_event(LogEvent(
                severity="CRIT" if level == "CRITICAL" else "ERROR", category="API",
                title=(message or "로그 오류")[:160], service=service, masked=was_masked,
            ))
        elif level == "WARNING" and diagnose(message):
            self._emit_event(LogEvent(
                severity="WARN", category="API", title=message[:160], service=service, masked=was_masked,
            ))
        else:
            self.noise_skipped += 1

    def feed_line(self, raw_line: str):
        self.total_lines += 1
        line = ANSI_RE.sub("", raw_line.rstrip("\r\n"))

        service = ""
        m_doc = DOCKER_PREFIX_RE.match(line)
        if m_doc:
            service, line = m_doc.group(1), m_doc.group(2)

        if line.startswith("{") and len(line.encode("utf-8", errors="replace")) <= MAX_JSON_LINE_BYTES:
            try:
                json_obj = json.loads(line)
            except (ValueError, TypeError):
                json_obj = None
            if isinstance(json_obj, dict):
                if self.in_tb:
                    self._flush_traceback()
                masked_line, was_masked = mask_line(line)
                json_obj = json.loads(masked_line)
                self._feed_json(json_obj, was_masked, service)
                return

        line, was_masked = mask_sensitive(line)

        reload_match = RELOAD_LINE_RE.search(line)
        if reload_match:
            if self.in_tb:
                self._flush_traceback()
            changed = reload_match.group(1).strip(" '\"")
            print(Color.c(f"  [RELOAD] 코드 변경 감지: {changed} → 서버 재시작", Color.DIM))
            return

        if CARET_NOISE_RE.match(line):
            self.noise_skipped += 1
            return

        if self.in_tb:
            # Python 3.11+ ExceptionGroup 트레이스백은 줄 앞에 "  | " / "  +-+---" 테두리가 붙습니다. 테두리를 벗겨서 읽습니다.
            line = EG_BORDER_RE.sub("", line)
            stripped = line.strip()
            if not stripped or EG_HEADER_RE.match(stripped):
                return
            if was_masked:
                self.tb_masked = True

            if stripped.startswith("[SQL:"):
                self.tb_sql = stripped[:160] + ("..." if len(stripped) > 160 else "")
                return
            if stripped.startswith("[parameters:"):
                self.noise_skipped += 1
                return
            if stripped.startswith("(Background on this error"):
                # SQLAlchemy 에러 묶음의 마지막 줄: 여기서 바로 출력해야 다음 요청이 올 때까지 기다리지 않습니다.
                self.noise_skipped += 1
                self._flush_traceback()
                return

            if self.tb_exc_type:
                if TB_CHAIN_RE.match(stripped):
                    # 연쇄 예외: 앞 예외는 "원인"으로 기억하고, 뒤따르는 트레이스백과 하나의 이벤트로 합칩니다
                    self.tb_causes.append(f"{self.tb_exc_type}: {self.tb_exc_msg}".strip(": ")[:200])
                    self.tb_frames = []
                    self.tb_exc_type = ""
                    self.tb_exc_msg = ""
                    self.tb_waiting_code = False
                    return
                self._flush_traceback()
            else:
                m_file = TB_FILE_RE.match(line)
                if m_file:
                    self.tb_frames.append((m_file.group(1), m_file.group(2), m_file.group(3), ""))
                    self.tb_waiting_code = True
                    return

                m_exc = EXC_LINE_RE.match(stripped)
                if m_exc and not stripped.startswith("File "):
                    self.tb_exc_type = m_exc.group(1)
                    self.tb_exc_msg = (m_exc.group(2) or "").strip()
                    self.tb_waiting_code = False
                    # 내 코드 프레임이 있으면 바로 출력합니다.
                    # 라이브러리 프레임뿐이면 "연쇄 예외의 원인"일 가능성이 높아 다음 줄을 보고 결정하고,
                    # SQLAlchemy 에러는 뒤따르는 [SQL:] 줄을 모으기 위해 기다립니다.
                    has_user = any(is_user_frame(f[0]) for f in self.tb_frames)
                    if has_user and "sqlalchemy" not in self.tb_exc_type.lower():
                        self._flush_traceback()
                    return

                if self.tb_waiting_code and self.tb_frames:
                    p, ln, fn, _ = self.tb_frames[-1]
                    self.tb_frames[-1] = (p, ln, fn, stripped)
                    self.tb_waiting_code = False
                    return

                if UVICORN_REQ_RE.match(line) or NGINX_ACCESS_RE.match(line) or NGINX_ERROR_RE.match(line):
                    self._flush_traceback()
                else:
                    return

        stripped = line.strip()
        if not stripped:
            return

        if "Traceback (most recent call last):" in line and not self.in_tb:
            self.in_tb = True
            self.tb_service = service
            self.tb_frames = []
            self.tb_exc_type = ""
            self.tb_exc_msg = ""
            self.tb_sql = ""
            self.tb_masked = was_masked
            self.tb_waiting_code = False
            self.tb_causes = []
            return

        m_uv = UVICORN_REQ_RE.match(stripped)
        if m_uv:
            ip, method, path, status_s = m_uv.groups()
            self._handle_uvicorn_request(ip, method, path, int(status_s), service, was_masked)
            return

        m_ng_acc = NGINX_ACCESS_RE.match(stripped)
        if m_ng_acc:
            ip, _ts, method, path, status_s, _size = m_ng_acc.groups()
            status = int(status_s)
            self.last_request[service] = (f"{method} {path} → {status} (from {ip})", self._now())
            self._check_security_http(ip, method, path, status, service)

            if status >= 500:
                self._emit_event(LogEvent(
                    severity="ERROR", category="NGINX", title=f"Nginx {status}: {method} {path}",
                    service=service, extra_lines=[f"클라이언트 IP: {ip}"], masked=was_masked,
                ))
            elif status in (401, 403):
                self._emit_event(LogEvent(
                    severity="WARN", category="NGINX", title=f"Nginx {status}: {method} {path}",
                    service=service, extra_lines=[f"클라이언트 IP: {ip}"], masked=was_masked,
                ))
            else:
                self.noise_skipped += 1
            return

        m_ng_err = NGINX_ERROR_RE.match(stripped)
        if m_ng_err:
            lvl, msg = m_ng_err.groups()
            sev = "CRIT" if lvl in ("crit", "alert", "emerg") else ("ERROR" if lvl == "error" else "WARN")
            self._emit_event(LogEvent(
                severity=sev, category="NGINX", title=msg[:160],
                service=service, masked=was_masked,
            ))
            return

        m_ssh = SSH_FAIL_RE.search(stripped)
        if m_ssh:
            user, ip = m_ssh.group(1), (m_ssh.group(2) or "unknown")
            self.sec_ssh_by_ip[ip] += 1
            cnt, _alert = self._window_count(f"ssh:{ip}")
            sev = "SEC" if cnt >= self.sec_threshold else "WARN"
            self._emit_event(LogEvent(
                severity=sev, category="LINUX",
                title=f"SSH 로그인 실패 (계정: {user}, IP: {ip})",
                service=service or "sshd", masked=was_masked,
                source_ip=ip,
            ))
            return

        m_log = UVICORN_LOG_RE.match(stripped)
        if m_log:
            lvl, msg = m_log.groups()
            if msg.startswith("Exception in ASGI application") or msg.startswith("Exception in callback"):
                # 바로 뒤에 Traceback이 따라오므로 이 줄 자체는 이벤트로 만들지 않습니다(중복 방지)
                self.noise_skipped += 1
                return
            if lvl in ("ERROR", "CRITICAL"):
                self._emit_event(LogEvent(
                    severity="CRIT" if lvl == "CRITICAL" else "ERROR", category="API", title=msg[:160],
                    service=service, masked=was_masked,
                ))
                return
            if lvl == "WARNING" and diagnose(msg):
                self._emit_event(LogEvent(severity="WARN", category="API", title=msg[:160], service=service, masked=was_masked))
                return
            self.noise_skipped += 1
            return

        m_pg = PG_ERR_RE.search(stripped)
        if m_pg and "sqlalchemy" not in stripped.lower():
            lvl, msg = m_pg.groups()
            self._emit_event(LogEvent(
                severity="CRIT" if lvl in ("FATAL", "PANIC") else "ERROR",
                category="DB", title=f"PostgreSQL {lvl}: {msg[:150]}",
                service=service or "postgres", masked=was_masked,
            ))
            return

        m_my = MYSQL_ERR_RE.search(stripped)
        if m_my:
            self._emit_event(LogEvent(
                severity="ERROR", category="DB", title=f"MySQL: {m_my.group(1)[:150]}",
                service=service or "mysql", masked=was_masked,
            ))
            return

        m_rd = REDIS_ERR_RE.match(stripped)
        if m_rd and any(k in stripped.upper() for k in ("ERROR", "MISCONF", "OOM", "FAILED", "DENIED", "WARNING")):
            self._emit_event(LogEvent(
                severity="ERROR", category="DB", title=f"Redis: {m_rd.group(1)[:150]}",
                service=service or "redis", masked=was_masked,
            ))
            return

        if NOISE_LINE_RE.match(stripped):
            self.noise_skipped += 1
            return

        # 단독 예외 줄 (Traceback 헤더 없이 마지막 줄만 붙여넣은 경우)
        m_single_exc = EXC_LINE_RE.match(stripped)
        if m_single_exc:
            self._emit_event(LogEvent(
                severity="ERROR", category="PYTHON", title=stripped[:180],
                service=service, masked=was_masked,
            ))
            return

        if re.search(r"\b(CRITICAL|FATAL|ERROR|EXCEPTION)\b", stripped):
            self._emit_event(LogEvent(
                severity="ERROR", category="API", title=stripped[:160],
                service=service, masked=was_masked,
            ))
        else:
            self.noise_skipped += 1

    def feed_text(self, text: str):
        for line in text.splitlines():
            self.feed_line(line)

    def finish(self):
        self._flush_traceback()
        if self.last_stream_repeat > 0:
            print()
            self.last_stream_repeat = 0

    def print_event(self, ev: LogEvent):
        if self.json_mode:
            print(json.dumps({"type": "event", **ev.to_dict()}, ensure_ascii=False), flush=True)
            return
        sev_color = {
            "CRIT": Color.RED,
            "ERROR": Color.RED,
            "SEC": Color.MAGENTA,
            "WARN": Color.YELLOW,
        }.get(ev.severity, Color.CYAN)

        badge = Color.c(f"[{ev.severity}:{ev.category}]", Color.BOLD, sev_color)
        svc = Color.c(f" ({ev.service})", Color.CYAN) if ev.service else ""
        cnt = Color.c(f" ×{ev.count}회", Color.BOLD, Color.YELLOW) if ev.count > 1 else ""
        mask_tag = Color.c(" [MASKED]", Color.GREEN) if ev.masked else ""

        print(f"\n{badge}{svc}{cnt}{mask_tag} {Color.c(ev.title, Color.BOLD, Color.WHITE)}")
        if ev.request_ctx:
            print(f"  {Color.c('요청:', Color.CYAN)} {ev.request_ctx}")
        if ev.location:
            print(f"  {Color.c('위치:', Color.GREEN)} {ev.location}")
        if ev.code_line:
            print(f"  {Color.c('코드:', Color.WHITE)} {ev.code_line}")
        for line in ev.extra_lines:
            print(f"  {Color.c('참고:', Color.DIM)} {line}")
        if ev.diagnosis:
            print(f"  {Color.c('진단:', Color.YELLOW)} {ev.diagnosis}")
        sys.stdout.flush()

    def summary_dict(self) -> dict:
        """요약 정보를 딕셔너리로 (--json 출력, 테스트용)"""
        ordered = sorted(self.events_by_sig.values(), key=lambda e: (-e.count, e.severity))
        return {
            "type": "summary",
            "total_lines": self.total_lines,
            "noise_skipped": self.noise_skipped,
            "unique_issues": len(self.events_by_sig),
            "total_issues": sum(e.count for e in self.events_by_sig.values()),
            "masked_count": self.masked_count,
            "security": {
                "scan_paths": dict(self.sec_scan_paths.most_common(10)),
                "ip_401": dict(self.sec_401_by_ip.most_common(10)),
                "ip_404": dict(self.sec_404_by_ip.most_common(10)),
                "ip_ssh": dict(self.sec_ssh_by_ip.most_common(10)),
                "threshold": self.sec_threshold,
                "window_sec": self.sec_window,
            },
            "events": [] if self.stream_mode else [e.to_dict() for e in ordered],
        }

    def print_summary(self):
        self.finish()
        if self.json_mode:
            print(json.dumps(self.summary_dict(), ensure_ascii=False), flush=True)
            return
        bar = "=" * 72
        print(f"\n{Color.c(bar, Color.CYAN)}")
        print(Color.c("  📊 로그 정제 & 보안 이상 징후 요약 리포트", Color.BOLD, Color.WHITE))
        print(Color.c(bar, Color.CYAN))

        unique_cnt = len(self.events_by_sig)
        total_err_cnt = sum(e.count for e in self.events_by_sig.values())
        print(
            f"  처리 줄: {self.total_lines}줄 | 노이즈 제거: {self.noise_skipped}줄 | "
            f"핵심 이슈: {unique_cnt}종 (총 {total_err_cnt}건 압축) | 민감정보 마스킹: {self.masked_count}건"
        )

        if not self.stream_mode:
            if not self.events_by_sig:
                print(Color.c("\n  ✅ 감지된 에러나 보안 이상 징후가 없습니다. (모두 정상/정보 로그)", Color.GREEN))
            else:
                ordered = sorted(self.events_by_sig.values(), key=lambda e: (-e.count, e.severity))
                for ev in ordered:
                    self.print_event(ev)

        has_sec = self.sec_scan_paths or self.sec_401_by_ip or self.sec_404_by_ip or self.sec_ssh_by_ip
        if has_sec:
            print(f"\n{Color.c('  🛡️ 보안·이상 징후 집계', Color.BOLD, Color.MAGENTA)}")
            if self.sec_scan_paths:
                top_paths = ", ".join(f"{p}({c}회)" for p, c in self.sec_scan_paths.most_common(5))
                print(f"   • 스캔 의심 경로: {top_paths}")
            if self.sec_401_by_ip:
                top_401 = ", ".join(f"{ip}({c}회)" for ip, c in self.sec_401_by_ip.most_common(3))
                print(f"   • 401 인증 실패 IP: {top_401}")
            if self.sec_404_by_ip:
                top_404 = ", ".join(f"{ip}({c}회)" for ip, c in self.sec_404_by_ip.most_common(3))
                print(f"   • 404 다량 발생 IP: {top_404}")
            if self.sec_ssh_by_ip:
                top_ssh = ", ".join(f"{ip}({c}회)" for ip, c in self.sec_ssh_by_ip.most_common(3))
                print(f"   • SSH 실패 IP: {top_ssh}")

        print(Color.c(bar, Color.CYAN))


# ---------------------------------------------------------------------------
# 7. 클립보드 읽기 & 대화형 사용자 입력 모드
# ---------------------------------------------------------------------------
CLIPBOARD_HELP = (
    "클립보드를 읽을 수 없습니다.\n"
    "  • macOS: pbpaste(기본 포함)\n"
    "  • Windows: PowerShell의 Get-Clipboard(기본 포함)\n"
    "  • Linux: wl-paste(Wayland) 또는 xclip / xsel(X11) 중 하나를 설치하세요. 예) sudo apt install xclip\n"
    "  • 대신 이렇게 해도 됩니다:  파일로 저장 후 `python devtools/logclean.py 로그파일.txt`\n"
    "                            또는 붙여넣기 모드 `python devtools/logclean.py` → 1번"
)


def _clipboard_commands() -> list[list[str]]:
    """운영체제별 클립보드 읽기 명령 후보 (앞에서부터 시도)"""
    if sys.platform == "darwin":
        return [["pbpaste"]]
    if os.name == "nt":
        # PowerShell 출력이 cp949로 깨지지 않도록 UTF-8로 맞춘 뒤 읽습니다. pwsh(7)도 후보로 둡니다.
        ps = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"
        return [["powershell", "-NoProfile", "-Command", ps], ["pwsh", "-NoProfile", "-Command", ps]]
    cmds = []
    if os.environ.get("WAYLAND_DISPLAY"):
        cmds.append(["wl-paste", "-n"])
    cmds += [["xclip", "-o", "-selection", "clipboard"], ["xsel", "-ob"], ["wl-paste", "-n"]]
    return cmds


def read_clipboard() -> Optional[str]:
    """클립보드 텍스트를 읽습니다. 어떤 방법도 안 되면 None."""
    for cmd in _clipboard_commands():
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3)
            if res.returncode == 0:
                return res.stdout.replace("\r\n", "\n")
        except (OSError, subprocess.SubprocessError):
            continue  # 명령이 설치되어 있지 않거나 시간 초과 → 다음 후보
    # 마지막 수단: 표준 라이브러리 tkinter (화면(디스플레이)이 있는 환경에서만 동작)
    try:
        import tkinter

        root = tkinter.Tk()
        root.withdraw()
        try:
            return root.clipboard_get()
        finally:
            root.destroy()
    except Exception:
        return None


def clean_dragged_path(raw_path: str) -> str:
    """macOS 터미널에 파일을 드래그 앤 드롭했을 때 붙는 따옴표/이스케이프 공백 정리"""
    raw = raw_path.strip()
    if not raw:
        return ""
    try:
        parts = shlex.split(raw)
        if parts:
            return os.path.expanduser(parts[0])
    except ValueError:
        pass
    return os.path.expanduser(raw.strip("'\""))


def analyze_text_block(text: str, args: argparse.Namespace):
    if not text.strip():
        print(Color.c("  ⚠️ 분석할 로그 내용이 비어 있습니다.", Color.YELLOW))
        return
    engine = LogCleanerEngine(
        stream_mode=False, show_all=args.all, threshold=args.threshold,
        window_sec=getattr(args, "window", 60.0), json_mode=getattr(args, "json", False),
    )
    engine.feed_text(text)
    engine.print_summary()


def read_multiline_input(first_line: Optional[str] = None) -> str:
    print(Color.c("\n📋 로그를 붙여넣고 새 줄에 'END'를 입력한 뒤 Enter를 누르세요 (취소: Ctrl+C):", Color.CYAN))
    lines = [first_line] if first_line is not None else []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip().upper() == "END":
            break
        lines.append(line)
    return "\n".join(lines)


def interactive_loop(args: argparse.Namespace):
    print(Color.c("\n" + "=" * 72, Color.CYAN))
    print(Color.c("  🧹 logclean — 백엔드 · DB · Nginx · 보안 로그 대화형 해석기", Color.BOLD, Color.WHITE))
    print(Color.c("=" * 72, Color.CYAN))

    while True:
        print(
            f"\n{Color.c('[메뉴 선택]', Color.BOLD, Color.CYAN)} "
            f"{Color.c('1', Color.BOLD, Color.GREEN)}: 로그 직접 붙여넣기  |  "
            f"{Color.c('2', Color.BOLD, Color.GREEN)}: 클립보드(Cmd+C) 바로 분석  |  "
            f"{Color.c('3', Color.BOLD, Color.GREEN)}: 로그 파일 분석  |  "
            f"{Color.c('4', Color.BOLD, Color.GREEN)}: 샘플 테스트  |  "
            f"{Color.c('q', Color.BOLD, Color.YELLOW)}: 종료"
        )
        try:
            choice = input(Color.c("선택 (1/2/3/4/q) > ", Color.BOLD)).strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            break

        if choice.lower() in ("q", "quit", "exit"):
            print("종료합니다.")
            break
        elif choice == "1" or choice == "":
            try:
                text = read_multiline_input()
                analyze_text_block(text, args)
            except KeyboardInterrupt:
                print(Color.c("\n  입력이 취소되었습니다.", Color.YELLOW))
        elif choice == "2":
            clip = read_clipboard()
            if clip is None:
                print(Color.c("  ⚠️ " + CLIPBOARD_HELP, Color.RED))
            elif not clip.strip():
                print(Color.c("  ⚠️ 클립보드가 비어 있습니다. 먼저 로그를 복사(Cmd+C)해 주세요.", Color.YELLOW))
            else:
                print(Color.c(f"  📎 클립보드에서 {len(clip.splitlines())}줄을 불러와 분석합니다...", Color.DIM))
                analyze_text_block(clip, args)
        elif choice == "3":
            try:
                raw_path = input(Color.c("파일 경로 입력 (또는 터미널에 파일 드래그) > ", Color.CYAN))
            except (EOFError, KeyboardInterrupt):
                continue
            path = clean_dragged_path(raw_path)
            if not path or not os.path.isfile(path):
                print(Color.c(f"  ⚠️ 파일을 찾을 수 없습니다: {path}", Color.RED))
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                analyze_text_block(f.read(), args)
        elif choice == "4":
            analyze_text_block(DEMO_LOG, args)
        else:
            # 메뉴 번호 대신 바로 로그를 붙여넣은 경우 자연스럽게 이어서 수집
            if len(choice) > 15 or "Traceback" in choice or "Error" in choice:
                print(Color.c("  💡 로그 입력으로 감지했습니다. 나머지 줄 입력 후 'END'를 치세요.", Color.YELLOW))
                try:
                    text = read_multiline_input(first_line=choice)
                    analyze_text_block(text, args)
                except KeyboardInterrupt:
                    print(Color.c("\n  입력이 취소되었습니다.", Color.YELLOW))
            else:
                print(Color.c("  ⚠️ 1, 2, 3, 4 또는 q 중에서 선택해 주세요.", Color.YELLOW))


# ---------------------------------------------------------------------------
# 8. 내장 데모 로그 (--demo 실행용)
# ---------------------------------------------------------------------------
DEMO_LOG = r"""
api-1  | INFO:     Started server process [1234]
api-1  | INFO sqlalchemy.engine.Engine SELECT books.id FROM books
api-1  | INFO:     127.0.0.1:51200 - "GET /books HTTP/1.1" 200 OK
api-1  | INFO:     127.0.0.1:51201 - "POST /books HTTP/1.1" 500 Internal Server Error
api-1  | Traceback (most recent call last):
api-1  |
api-1  |   File "<frozen runpy>", line 201, in _run_module_as_main
api-1  |   File "/home/dev/book-api/.venv/lib/python3.12/site-packages/alembic/config.py", line 1039, in main
api-1  |     CommandLine(prog=prog).main(argv=argv)
api-1  |     ~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
api-1  |   File "/home/dev/book-api/migrations/env.py", line 4, in <module>
api-1  |     from app import model
api-1  | ImportError: cannot import name 'model' from 'app' (/home/dev/book-api/app/__init__.py)
db-1   | 2026-12-03 17:40:01 UTC [42] FATAL:  password authentication failed for user "bookuser" (postgresql://bookuser:FAKE-demo-pass@db:5432/bookdb)
db-1   | 2026-12-03 17:40:02 UTC [43] FATAL:  password authentication failed for user "bookuser" (postgresql://bookuser:FAKE-demo-pass@db:5432/bookdb)
db-1   | 2026-12-03 17:40:03 UTC [44] FATAL:  password authentication failed for user "bookuser" (postgresql://bookuser:FAKE-demo-pass@db:5432/bookdb)
nginx  | 2026/12/03 17:41:10 [error] 12#12: *99 connect() failed (111: Connection refused) while connecting to upstream, client: 203.0.113.55
nginx  | 203.0.113.55 - - [03/Dec/2026:17:41:11 +0900] "GET /.env HTTP/1.1" 404 153
nginx  | 203.0.113.55 - - [03/Dec/2026:17:41:12 +0900] "GET /.git/config HTTP/1.1" 404 153
nginx  | 203.0.113.55 - - [03/Dec/2026:17:41:13 +0900] "GET /wp-login.php HTTP/1.1" 404 153
nginx  | 203.0.113.55 - - [03/Dec/2026:17:41:14 +0900] "GET /admin.php HTTP/1.1" 404 153
Dec 03 17:42:01 server sshd[901]: Failed password for invalid user admin from 198.51.100.77 port 54001 ssh2
Dec 03 17:42:02 server sshd[902]: Failed password for invalid user admin from 198.51.100.77 port 54002 ssh2
"""


def main():
    parser = argparse.ArgumentParser(description="백엔드·DB·Nginx·리눅스 터미널 로그 정제기")
    parser.add_argument("file", nargs="?", help="분석할 로그 파일 경로 (생략 시 대화형 모드 또는 stdin 파이프)")
    parser.add_argument("-s", "--summary", action="store_true", help="파이프 입력 시 실시간 출력 대신 전체 요약 출력")
    parser.add_argument("-c", "--clip", action="store_true", help="클립보드(Cmd+C) 내용을 1회 즉시 분석 후 종료")
    parser.add_argument("-a", "--all", action="store_true", help="실시간 모드에서 정상 200 OK 요청도 간략히 표시")
    parser.add_argument("--threshold", type=int, default=4, help="401/404/SSH 급증 보안 경고 임계치 (기본 4회)")
    parser.add_argument("--window", type=float, default=60.0, help="보안 경고 시간창(초). 이 시간 안에 threshold회 이상이면 경고 (기본 60)")
    parser.add_argument("--json", action="store_true", help="사람용 출력 대신 JSON 줄(JSON Lines)로 출력")
    parser.add_argument("--mask-email", action="store_true", help="이메일 주소도 마스킹 (예: d***@example.com)")
    parser.add_argument("--no-color", action="store_true", help="ANSI 컬러 비활성화 (파일 저장용)")
    parser.add_argument("--demo", action="store_true", help="내장 샘플 로그로 즉시 테스트")
    args = parser.parse_args()
    _setup_console()

    global MASK_EMAIL
    MASK_EMAIL = args.mask_email
    if args.no_color or args.json or not sys.stdout.isatty():
        Color.ENABLED = False

    if args.demo:
        analyze_text_block(DEMO_LOG, args)
        return

    if args.clip:
        clip = read_clipboard()
        if clip is None:
            print(CLIPBOARD_HELP, file=sys.stderr)
            sys.exit(1)
        analyze_text_block(clip, args)
        return

    if args.file:
        if not os.path.isfile(args.file):
            print(f"⚠️ 파일을 찾을 수 없습니다: {args.file}", file=sys.stderr)
            sys.exit(1)
        with open(args.file, "r", encoding="utf-8", errors="replace") as f:
            analyze_text_block(f.read(), args)
        return

    # 파이프 없이 터미널에서 직접 실행한 경우 → 대화형 입력 모드
    if sys.stdin.isatty():
        interactive_loop(args)
        return

    # 파이프(|)로 연결된 경우 → 실시간 정제 또는 요약 모드
    stream_mode = not args.summary
    engine = LogCleanerEngine(
        stream_mode=stream_mode, show_all=args.all, threshold=args.threshold,
        window_sec=args.window, json_mode=args.json,
    )
    try:
        if stream_mode and not args.json:
            print(Color.c("▶ 실시간 로그 정제 시작 (노이즈 자동 숨김 / 종료 시 Ctrl+C로 요약 출력)", Color.DIM))
        for line in sys.stdin:
            engine.feed_line(line)
        engine.print_summary()
    except KeyboardInterrupt:
        engine.print_summary()


if __name__ == "__main__":
    main()
