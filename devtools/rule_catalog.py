"""규칙 도감 정본: 모든 진단·환경·로그·테스트 규칙의 단일 출처와 /api/rules 집계를 제공합니다.

audit_engine, audit_rules_kisa, audit_rules_race, envflow_engine, loglevel_engine,
testmap_engine, diagnosis_report, GET /api/rules가 이 모듈을 공유해 설명·한계(caveat)·강의를
중복 작성하지 않도록 합니다. 대상 프로젝트 코드는 import하거나 실행하지 않습니다.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import codemap


def _r(
    rule_id: str,
    category: str,
    kisa_type: str | None,
    catches: str,
    limits: str,
    fix: str,
    lesson: str | None,
    *,
    verdict: str | None = None,
    kisa_item: str | None = None,
) -> dict[str, Any]:
    return {
        "id": rule_id,
        "category": category,
        "kisa_type": kisa_type,
        "catches": catches,
        "limits": limits,
        "fix": fix,
        "lesson": lesson,
        "verdict": verdict,
        "kisa_item": kisa_item,
    }


RULES: tuple[dict[str, Any], ...] = (
    # --- SEC (16) ---
    _r("SEC-001", "SEC", "보안기능", "코드·설정의 하드코딩 시크릿", "예시용 placeholder",
       "환경변수·시크릿 저장소 사용", "P33", verdict="confirmed", kisa_item="하드코딩된 중요정보 사용"),
    _r("SEC-002", "SEC", "보안기능", "약한 시크릿 기본값", "강한 값이라고 자동 증명하지 않음",
       "기본값 제거, 필수 설정 검증", "P33", verdict="confirmed", kisa_item="하드코딩된 중요정보 사용 (약한 기본값)"),
    _r("SEC-003", "SEC", "입력데이터 검증 및 표현", "문자열 결합 SQL", "파라미터 바인딩 쿼리",
       "바인딩 변수 사용", "P30", verdict="suspected", kisa_item="SQL 삽입"),
    _r("SEC-004", "SEC", "API 오용", "eval·exec·pickle·shell 실행", "단순 이름 언급",
       "안전한 파서·인자 배열 사용", "P31", verdict="suspected", kisa_item="위험한 함수 사용 (코드·명령어 실행)"),
    _r("SEC-005", "SEC", "보안기능", "넓은 CORS 허용", "고정된 제한 origin",
       "허용 origin을 명시", None, verdict="confirmed", kisa_item="부적절한 CORS 설정"),
    _r("SEC-006", "SEC", "보안기능", "로그의 민감정보 사용", "변수명만으로 실제 값 확인 불가",
       "민감 필드 제외·마스킹", "P35", verdict="suspected", kisa_item="로그에 중요정보 노출"),
    _r("SEC-008", "SEC", "보안기능", "저장소에 추적되는 `.env`", "무시 규칙 안의 예시 파일",
       "실제 환경파일 제거·ignore", "P33", verdict="confirmed", kisa_item="환경변수 파일(.env) 저장소 노출"),
    _r("SEC-010", "SEC", "입력데이터 검증 및 표현", "입력값이 파일 경로를 만듦", "안전한 루트 경계 검사",
       "허용 목록·루트 경계 검사", "P30", verdict="suspected", kisa_item="경로 조작 및 자원 삽입"),
    _r("SEC-011", "SEC", "입력데이터 검증 및 표현", "입력이 HTML에 반영됨", "안전하게 escape한 텍스트",
       "템플릿 자동 escape", "P31", verdict="suspected", kisa_item="크로스사이트 스크립트(XSS)"),
    _r("SEC-012", "SEC", "입력데이터 검증 및 표현", "업로드 형식·크기 검증 부족", "모든 저장 방식을 완전히 증명하지 않음",
       "크기·내용·확장자 검증", "P31", verdict="suspected", kisa_item="위험한 형식 파일 업로드"),
    _r("SEC-013", "SEC", "입력데이터 검증 및 표현", "입력이 OS 명령으로 전달됨", "셸을 쓰지 않는 고정 인자",
       "셸 회피·인자 검증", "P31", verdict="suspected", kisa_item="운영체제 명령어 삽입"),
    _r("SEC-014", "SEC", "보안기능", "소유자 확인 없는 객체 접근", "정적 추적이 연결하지 못하는 권한 검사",
       "객체별 소유권·역할 검사", "P32", verdict="suspected", kisa_item="부적절한 인가"),
    _r("SEC-015", "SEC", "보안기능", "평문·빠른 비밀번호 해시", "컬럼명만으로 저장 형식 단정 안 함",
       "느린 비밀번호 해시 사용", "P33", verdict="suspected", kisa_item="취약한 암호화·평문 비밀번호"),
    _r("SEC-016", "SEC", "보안기능", "로그인 제한 누락 패턴", "외부 gateway 제한은 완전히 추적하지 못함",
       "계정/IP별 rate limit", "P34", verdict="suspected", kisa_item="반복된 인증시도 제한 기능 부재"),
    _r("SEC-017", "SEC", "에러처리", "디버그·예외 정보 노출", "일반 오류 응답",
       "일반 응답, 상세 로그 분리", "P35", verdict="suspected", kisa_item="오류 메시지·디버그 정보 노출"),
    _r("SEC-019", "SEC", "보안기능", "요청의 전달 헤더를 IP로 신뢰", "신뢰 프록시 설정은 문맥 필요",
       "신뢰 프록시만 전달값 제공", "P34", verdict="suspected", kisa_item="신뢰할 수 없는 헤더값(X-Forwarded-For) 사용"),
    # --- TOC (2) ---
    _r("TOC-001", "TOC", "시간 및 상태", "ORM 카운터 확인 뒤 변경", "조건부 UPDATE·행 잠금 등",
       "원자적 조건부 갱신", "P36", verdict="suspected", kisa_item="경쟁 조건: 검사 시점과 사용 시점(TOCTOU)"),
    _r("TOC-002", "TOC", "시간 및 상태", "존재·개수 확인 뒤 행 추가", "유니크 제약·부분 유니크 인덱스",
       "DB 제약과 충돌 처리", "P36", verdict="suspected", kisa_item="경쟁 조건: 검사 시점과 사용 시점(TOCTOU)"),
    # --- DES (3) ---
    _r("DES-001", "DES", "캡슐화", "응답 모델 미지정 후보", "동적 반환·프레임워크 패턴은 놓칠 수 있음",
       "명시적 응답 스키마", None, verdict="suspected", kisa_item="민감 데이터 노출 가능 (응답 스키마 미지정)"),
    _r("DES-002", "DES", "해당 없음(설계·성능)", "Pydantic 스키마 없는 raw dict/Any 입력", "동적 페이로드가 의도된 웹훅·프록시일 수 있음",
       "입력 전용 Pydantic BaseModel 스키마 지정", None, verdict="suspected"),
    _r("DES-003", "DES", "해당 없음(설계·성능)", "목록 API의 페이지네이션 누락", "목록 응답을 확인할 수 없는 경우",
       "제한·페이지네이션 추가", None, verdict="suspected"),
    # --- DB (4) ---
    _r("DB-001", "DB", "해당 없음(설계·성능)", "반복문 안 조회 후보", "비DB 반복·호출 추적 한계",
       "묶음 조회", None, verdict="suspected"),
    _r("DB-002", "DB", "해당 없음(설계·성능)", "관계 포함 모델 목록 조회 시 Eager Loading 미적용", "연관 필드를 응답에서 쓰지 않으면 추가 쿼리가 생기지 않음",
       "eager loading·묶음 조회", None, verdict="suspected"),
    _r("DB-003", "DB", "해당 없음(설계·성능)", "트랜잭션 처리 후보", "프레임워크가 관리하는 경계는 불완전",
       "명시적 트랜잭션 경계", None, verdict="suspected"),
    _r("DB-004", "DB", "코드오류", "세션 종료 누락 후보", "의존성 외부 수명 주기",
       "`finally`에서 세션 정리", None, verdict="suspected", kisa_item="부적절한 자원 해제 (DB 세션 닫지 않음)"),
    # --- ENV (7) ---
    _r("ENV-001", "ENV", None, "파일에 적힌 비밀값", "placeholder 구분은 제한적",
       "값은 .env(저장소 제외)나 CI secrets 에 두고, 설정 파일에서는 ${POSTGRES_PASSWORD} 처럼 이름으로 참조하세요.", "P26"),
    _r("ENV-002", "ENV", None, "컨테이너 안 서비스 연결에 localhost 사용", "런타임 DNS를 확인하지 않음",
       "호스트 부분을 서비스 이름으로 바꾸세요(예: @db:5432). 포트는 ports 의 오른쪽(컨테이너) 값입니다.", "P27"),
    _r("ENV-003", "ENV", None, "코드가 읽지만 설정에 정의되지 않은 변수", "동적 변수명",
       "compose 의 environment 또는 .env.example 에 누락된 환경변수 정의를 추가하세요.", "P26"),
    _r("ENV-004", "ENV", None, "설정 변수를 코드에서 읽지 않는 후보", "외부 런타임 주입",
       "코드의 os.getenv(...) 이름과 철자를 맞추거나, 쓰지 않는 변수라면 지우세요.", "P27"),
    _r("ENV-005", "ENV", None, "컨테이너 간 host 공개 포트 사용", "사용자 정의 네트워크 추론 한계",
       "컨테이너 사이에서는 호스트 공개 포트가 아니라 서비스의 컨테이너 포트를 사용하세요.", "P27"),
    _r("ENV-006", "ENV", None, "컨테이너 기동 설정의 주소 문제", "실제 배포망 검증 아님",
       "CMD 에 --host 0.0.0.0 을 쓰고, 내 컴퓨터에 열리는 범위는 compose ports 의 127.0.0.1:8000:8000 으로 제한하세요.", "P26"),
    _r("ENV-007", "ENV", None, "의존 서비스 health 준비 대기 누락", "앱 자체 재시도 정책",
       "상대 서비스에 healthcheck 를 두고 depends_on 에 condition: service_healthy 를 쓰세요.", "P27"),
    # --- LOG (5) ---
    _r("LOG-001", "LOG", None, "설정 없이 logger/print 사용", "프레임워크 외부 설정",
       "앱 시작 지점에 logging.basicConfig(level=logging.INFO) 또는 setup_logging(LOG_LEVEL) 설정을 추가하세요.", "P28"),
    _r("LOG-002", "LOG", None, "DEBUG 수준 고정", "런타임 환경별 설정",
       "LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO') 로 환경변수에서 로그 수준을 받도록 바꾸세요.", "P28"),
    _r("LOG-003", "LOG", None, "라우터·서비스의 `print()`", "다른 모듈 출력",
       "logger = logging.getLogger(__name__) 를 만들고 logger.info(...) / logger.warning(...) 로 바꾸세요.", "P28"),
    _r("LOG-004", "LOG", None, "예외를 삼키는 처리", "의도된 대체 결과인지 문맥 필요",
       "최소한 logger.warning('...', exc_info=True) 또는 logger.exception('...') 으로 원인을 기록하세요.", "P28"),
    _r("LOG-005", "LOG", None, "`logger.error()`만 기록", "별도 예외 전파 맥락",
       "logger.exception('처리 실패') 또는 logger.error('처리 실패: %s', e, exc_info=True) 를 쓰세요.", "P28"),
    # --- TST (3) ---
    _r("TST-001", "TST", None, "dependency override 정리 누락", "테스트 밖 fixture 간접 관리",
       "픽스처의 yield 뒤나 finally 에서 app.dependency_overrides.clear() 를 호출하세요.", "P23"),
    _r("TST-002", "TST", None, "요청 후 결과 assertion 누락", "커스텀 assertion 추적 한계",
       "assert response.status_code == 200 처럼 기대하는 결과를 한 줄 이상 확인하세요.", "P24"),
    _r("TST-003", "TST", None, "운영 DB 사용 가능성", "런타임 연결 설정 추론 한계",
       "테스트 전용 DB(sqlite 메모리 등)로 get_db 를 app.dependency_overrides 로 바꿔치기하세요.", "P23"),
)

RULES_BY_ID: dict[str, dict[str, Any]] = {r["id"]: r for r in RULES}

REQUIRED_RULE_IDS: frozenset[str] = frozenset(
    r["id"] for r in RULES if r["category"] in ("SEC", "TOC", "ENV", "LOG")
)

# audit_engine / diagnosis_report 파생 테이블
AUDIT_RULE_META: dict[str, dict[str, Any]] = {
    r["id"]: {"lesson": r["lesson"], "verdict": r["verdict"], "kisa_type": r["kisa_type"]}
    for r in RULES
    if r["verdict"] is not None
}

KISA_ITEM: dict[str, str] = {
    r["id"]: r["kisa_item"]
    for r in RULES
    if r.get("kisa_item")
}

# KISA·경쟁조건 상세 설명/조치 문구 정본 (audit_rules_kisa, audit_rules_race 공유)
KISA_WHAT: dict[str, str] = {
    "SEC-001": "소스 코드나 설정 파일에 비밀 키가 직접 들어 있어 저장소를 읽는 사람이 악용할 수 있습니다.",
    "SEC-003": "SQL 문장 안에 사용자가 보낸 글자가 그대로 섞여 들어가는 상태입니다.",
    "SEC-010": "사용자가 보낸 이름으로 서버의 파일 경로를 만들면 `../`로 폴더 밖 파일(예: 설정 파일)을 열 수 있습니다.",
    "SEC-011": "사용자 입력이 HTML에 그대로 섞이면 브라우저가 입력 속 `<script>`를 실행합니다.",
    "SEC-012": "사용자가 올린 파일을 그대로 저장하면 서버에 실행 파일·거대한 파일이 쌓일 수 있습니다. content_type은 클라이언트가 위조할 수 있으므로 파일 내용도 확인해야 합니다.",
    "SEC-013": "사용자가 보낸 글자가 셸 명령 문장에 들어가면 `;`·`|`로 다른 명령을 이어 붙여 실행할 수 있습니다.",
    "SEC-014": "남의 번호(`/documents/2`)를 넣어도 내용이 나오는 문제(IDOR)입니다.",
    "SEC-015": "비밀번호를 빠른 해시나 평문으로 저장하면 유출된 데이터에서 원래 비밀번호를 알아내기 쉽습니다.",
    "SEC-016": "로그인 시도 제한이 없으면 비밀번호를 무한히 시도하는 무차별 대입이 가능합니다. IP 기준 제한에서 `request.client.host`는 프록시 뒤의 사용자를 구분하지 못할 수 있고, `X-Forwarded-For`는 위조될 수 있어 신뢰하는 프록시에서만 처리해야 합니다.",
    "SEC-017": "서버 내부 오류 문구·스택트레이스·설정값이 응답에 그대로 나가면 공격자가 DB 종류·파일 경로·키 이름을 알아냅니다.",
    "SEC-019": "클라이언트가 직접 보낸 `X-Forwarded-For` 값은 위조할 수 있으므로 요청 제한이나 접근 제어의 기준으로 그대로 믿으면 안 됩니다.",
}

KISA_FIX: dict[str, str] = {
    "SEC-001": "비밀 값은 환경변수에서 읽고 이미 노출된 값은 즉시 교체하세요.",
    "SEC-003": "`text(\"... WHERE title LIKE :q\"), {\"q\": value}`처럼 값을 바인딩하고 컬럼명은 허용 목록에서 고르세요.",
    "SEC-010": "경로를 `resolve()`한 뒤 기준 폴더에 `is_relative_to()`인지 확인하고, `startswith()`는 사용하지 마세요.",
    "SEC-011": "동적 HTML에는 `html.escape()`를 적용하거나 자동 이스케이프 템플릿을 사용하세요.",
    "SEC-012": "확장자 허용 목록, 크기 제한, 매직 넘버를 확인하고 서버가 저장 이름을 생성하세요.",
    "SEC-013": "셸을 끄고 명령과 인자를 리스트로 전달하며 입력은 형식 검증하세요.",
    "SEC-014": "조회 시 소유자 조건을 함께 적용하고 권한이 없으면 자료가 없는 것처럼 404를 반환하세요.",
    "SEC-015": "솔트가 포함된 Argon2, bcrypt 또는 PBKDF2 같은 느린 비밀번호 해시를 사용하세요.",
    "SEC-016": "이메일과 IP별 실패 횟수를 기록하고 초과 시 429와 Retry-After를 반환하세요. 프록시 헤더는 신뢰하는 프록시에서만 처리하세요.",
    "SEC-017": "응답에는 일반 오류 문구와 request_id만 넣고 상세 오류는 서버 로그에 남기세요.",
    "SEC-019": "신뢰하는 프록시가 설정한 주소만 사용하고 앱에서는 검증된 `request.client.host`를 기준으로 삼으세요.",
}

KISA_FIX_EXAMPLES: dict[str, str] = {
    "SEC-001": KISA_FIX["SEC-001"] + '\nSECRET_KEY = os.environ["SECRET_KEY"]',
    "SEC-003": '바인딩으로 값을 전달하고, 정렬 컬럼은 허용 목록에서 고르세요.\nstmt = text("SELECT * FROM items WHERE title = :q")\ndb.execute(stmt, {"q": value})',
    "SEC-010": '기준 폴더 밖으로 나가는 경로를 거부하세요.\npath = (BASE / name).resolve()\nif not path.is_relative_to(BASE.resolve()): raise HTTPException(404)',
    "SEC-011": 'HTML에 넣기 전 사용자 입력을 이스케이프하세요.\nreturn HTMLResponse(html.escape(name))',
    "SEC-012": '확장자·크기·파일 시그니처를 확인하고 서버가 저장 이름을 정하세요.\nif len(data) > MAX_SIZE: raise HTTPException(413)\nif not data.startswith(b"FAKE-PNG-SIGNATURE"): raise HTTPException(400)',
    "SEC-013": '셸 문자열을 만들지 말고 명령과 인자를 분리해 전달하세요.\nsubprocess.run(["ping", "-c", "1", host], check=True)',
    "SEC-014": '조회 조건에 소유자를 포함하고, 결과가 없으면 404를 반환하세요.\ndoc = db.query(Document).filter_by(id=doc_id, owner_id=user.id).first()\nif doc is None: raise HTTPException(404)',
    "SEC-015": '사용자별 임의 솔트를 만들어 느린 비밀번호 해시와 함께 저장하세요.\ndigest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)',
    "SEC-016": '시도 횟수를 제한하고 초과하면 재시도 대기 시간을 응답하세요.\nif attempts >= 5: raise HTTPException(429, headers={"Retry-After": "60"})',
    "SEC-017": '응답에는 일반 문구만 보내고 상세 오류는 로그에 남기세요.\nreturn {"message": "요청을 처리하지 못했습니다.", "request_id": request_id}',
    "SEC-019": '클라이언트가 보낸 헤더 대신 신뢰된 요청 정보를 사용하세요.\nclient_ip = request.client.host',
}

RACE_WHAT: tuple[str, str, str] = (
    "은행 창구에서 잔액을 보고 있는 동안 다른 창구가 먼저 출금하는 상황과 같습니다.",
    "두 요청이 같은 값을 확인하면 재고가 음수가 되거나 중복·한도 초과 데이터가 생길 수 있습니다.",
    "조건부 UPDATE … WHERE stock >= 1 후 rowcount를 확인하거나, 유니크 제약과 IntegrityError 처리 또는 with_for_update()를 사용하세요. SQLite는 FOR UPDATE를 무시하므로 동시성 시험은 PostgreSQL에서 해야 정확합니다.",
)


def get_rule(rule_id: str) -> dict[str, Any] | None:
    return RULES_BY_ID.get(rule_id)


def get_caveat(rule_id: str) -> str:
    rule = RULES_BY_ID.get(rule_id)
    return rule["limits"] if rule else ""


def get_lesson(rule_id: str) -> str | None:
    rule = RULES_BY_ID.get(rule_id)
    return rule["lesson"] if rule else None


def get_fix(rule_id: str) -> str:
    rule = RULES_BY_ID.get(rule_id)
    return rule["fix"] if rule else ""


def _safe_rel_path(file_str: str, root_res: Path) -> str | None:
    if not isinstance(file_str, str) or not file_str.strip():
        return None
    p = Path(file_str)
    if p.is_absolute():
        return None
    try:
        target = root_res / p
        if not codemap._inside_root(target, root_res):
            return None
        return target.resolve().relative_to(root_res).as_posix()
    except (OSError, ValueError):
        return None


def _collect_findings(root: Path, categories: set[str]) -> dict[str, list[dict[str, Any]]]:
    root_res = root.resolve()
    grouped: dict[str, list[dict[str, Any]]] = {}

    def record(items: list[dict[str, Any]], default_severity: str = "LOW") -> None:
        for item in items:
            rid = item.get("id")
            if not rid or rid not in RULES_BY_ID:
                continue
            rel = _safe_rel_path(str(item.get("file") or ""), root_res)
            if rel is None:
                continue
            grouped.setdefault(rid, []).append({
                "file": rel,
                "line": int(item.get("line") or 0),
                "severity": str(item.get("severity") or default_severity),
                "title": str(item.get("title") or ""),
            })

    if categories & {"SEC", "TOC", "DES", "DB"}:
        try:
            import audit_engine
            record(audit_engine.run_audit(root).get("findings", []))
        except Exception:
            pass

    if "ENV" in categories:
        try:
            import envflow_engine
            record(envflow_engine.analyze_env_flow(root).get("findings", []))
        except Exception:
            pass

    if "LOG" in categories:
        try:
            import loglevel_engine
            record(loglevel_engine.analyze_logging_config(root).get("findings", []))
        except Exception:
            pass

    if "TST" in categories:
        try:
            import testmap_engine
            record(testmap_engine.analyze_test_map(root).get("notes", []), default_severity="LOW")
        except Exception:
            pass

    return grouped


def build_rules_catalog(root: Path, category: str | None = None) -> dict[str, Any]:
    """규칙 도감 정본과 현재 프로젝트의 탐지 결과를 합쳐 반환합니다."""
    cat_filter = category.strip().upper() if isinstance(category, str) and category.strip() else None
    selected = [r for r in RULES if cat_filter is None or r["category"] == cat_filter]
    categories = {r["category"] for r in selected}
    grouped = _collect_findings(root, categories) if selected else {}

    out_rules: list[dict[str, Any]] = []
    for r in selected:
        hits = grouped.get(r["id"], [])
        out_rules.append({
            "id": r["id"],
            "category": r["category"],
            "kisa_type": r["kisa_type"],
            "catches": r["catches"],
            "limits": r["limits"],
            "fix": r["fix"],
            "lesson": r["lesson"],
            "finding_count": len(hits),
            "findings": hits,
        })
    return {"total": len(out_rules), "rules": out_rules}
