# 기능 상세와 API 목록

[README](../README.md) · [구조와 데이터 흐름](architecture.md) · [학습 기록](learning-log.md)

## 분석 기능

- **지도·ERD·함수 해부실**은 프로젝트의 파일, API, 모델, 호출 흐름을 보여 줍니다.
- 함수 해부실 탭: 실행 순서 · 값이 바뀌는 과정 · 한 줄씩 읽기 · DB 질문으로 번역 · 이 함수가 부르는 함수. 지도 불러오기에 실패하면 「다시 시도」 버튼이 나옵니다.
- 지도의 진단 표시: 파일 카드와 API 행에 진단 건수와 높음 이상 빨간 점, 인증 표 기준 「공개」 표시. 「진단 보기」는 항목 없는 카드·행을 흐리게 하고, 건수를 누르면 규칙 ID·위험도·줄 목록과 「규칙 보기」가 열립니다. 기존 `/api/audit`·`/api/auth_matrix` 응답을 그대로 씁니다. 진단 목록의 줄 이동은 지도에 카드가 없는 파일(예: 서비스)도 엽니다.
- **탐지 사각지대**는 API마다 로그·인증 실패 처리·예외 처리·요청 제한이 코드에 보이는지 정적 AST로 추정합니다. 서버 설정·로그 수집 설정·프록시·게이트웨이는 보지 않고, 호출은 깊이 5단계까지만 따라갑니다. 전역 요청 로그는 「일부」로 셉니다.
- **테스트 지도**는 테스트와 API 호출의 관계를 추정합니다. 클래스 메서드·픽스처 등 정적 추적에는 한계가 있습니다.
- **환경변수 흐름**은 `.env`, Dockerfile, Compose, workflow와 Python 설정을 연결합니다. YAML은 부분집합 파싱입니다.
- **로그 수준별·로깅 설정**은 로그 이벤트와 코드의 설정 패턴을 보여 줍니다. 런타임 동작의 완전한 계측은 아닙니다.
- **인증·인가, 계약, DB, 외부 호출, Alembic** 분석은 각 화면에서 프로젝트 코드를 읽어 요약합니다.
- **진단·조치 결과표**는 JSON·CSV·Markdown으로 내보냅니다. CSV에는 UTF-8 BOM이 있고 수식 주입 방어가 적용됩니다.

> ⚠️ `samples/vuln-demo`는 의도적으로 취약한 학습 예제입니다. **실제 배포 금지**, 외부 공개 금지. 로컬에서만 사용하고, 취약 경로를 실제 서버에 요청하지 마세요. [규칙과 함수 대응표](../samples/vuln-demo/README.md)를 확인하세요.

## API 목록

OpenAPI에서 가져온 모든 API operation입니다. 모든 응답은 JSON 객체입니다. 텍스트 형식 다운로드는 `/api/diagnosis_report`의 `format` 값으로 선택합니다.

| 메서드 | 경로 | 설명 (OpenAPI summary) | 응답 형식 |
|---|---|---|---|
| GET | `/api/status` | 변경 감지용 파일 지문 | JSON 객체 |
| GET | `/api/map` | 레인 지도·ERD·API 목록 전체 | JSON 객체 |
| GET | `/api/tree` | 파일 트리 (사이드바) | JSON 객체 |
| GET | `/api/textfile` | 텍스트 파일 미리보기 (.env 값은 마스킹) | JSON 객체 |
| GET | `/api/file` | 파이썬 파일 코드 + 줄별 힌트 + 원리 분석 | JSON 객체 |
| GET | `/api/xray_list` | 해부할 수 있는 함수 목록 | JSON 객체 |
| GET | `/api/xray` | 함수 1개 해부 (순서도·변수 시뮬레이터·한 줄 해부·ORM→SQL·호출 릴레이) | JSON 객체 |
| GET | `/api/glossary` | 내 프로젝트 코드로 보는 파이썬·백엔드 원리 | JSON 객체 |
| GET | `/api/audit` | 보안·설계·N+1 진단 | JSON 객체 |
| GET | `/api/rules` | 규칙 도감 (규칙 정의와 현재 프로젝트의 걸린 항목 수) | JSON 객체 |
| GET | `/api/auth_matrix` | 인증·인가 매트릭스 (401/403) | JSON 객체 |
| GET | `/api/contracts` | 미들웨어 파이프라인 + API 계약서(상태코드) | JSON 객체 |
| GET | `/api/detect_coverage` | 탐지 사각지대 점검 (로그·인증 실패·예외·요청 제한) | JSON 객체 |
| GET | `/api/db_overview` | SQLite 실제 데이터 미리보기 | JSON 객체 |
| GET | `/api/outbound` | 외부 호출·파일 업로드·테스트 커버리지 | JSON 객체 |
| GET | `/api/alembic` | Alembic 마이그레이션 타임라인 & 모델 불일치(drift) | JSON 객체 |
| GET | `/api/test_map` | 테스트 지도 (어떤 테스트가 어떤 API를 부르는지) | JSON 객체 |
| GET | `/api/env_flow` | 환경변수 흐름 지도 (Dockerfile·compose·CI·코드) | JSON 객체 |
| GET | `/api/log_config` | 로깅 설정·수준별 사용 현황 분석 | JSON 객체 |
| GET | `/api/diagnosis_report` | 진단·조치 결과표 (JSON·CSV·Markdown) | JSON 객체 또는 CSV/Markdown 텍스트 |
| GET | `/api/trace_detail` | API 1개의 바통 터치 단계 카드 | JSON 객체 |
| GET | `/api/sandbox/spec` | 엔드포인트 요청 양식 + 샘플 데이터 | JSON 객체 |
| POST | `/api/sandbox/run` | 내 로컬 서버로 요청 실행 (+ SQLite 전/후 비교) | JSON 객체 |
| GET | `/api/live_errors` | 현재 에러 목록과 점멸 중인 파일 | JSON 객체 |
| POST | `/api/live_errors` | 에러 이벤트 1건 기록 | JSON 객체 |
| POST | `/api/live_errors/clear` | 에러 해소 처리 (file 생략 시 전체) | JSON 객체 |
| GET | `/api/live_errors/logs` | 수준별 실시간 로그 목록 조회 | JSON 객체 |
| POST | `/api/live_errors/logs` | 수준별 실시간 로그 배치 기록 | JSON 객체 |

OpenAPI 기준 API operation은 27개입니다. FastAPI의 `/docs`와 `/openapi.json`은 프레임워크가 제공합니다.

## 진단 규칙

규칙은 코드 패턴을 찾는 정적 분석입니다. 패턴 결과는 **의심**이며 사람의 확인이 필요합니다. 구조적으로 확정 가능한 `.env` 노출 등 일부 결과만 **확인됨**입니다. 의심 결과는 점수에 절반 비중으로 반영하고, 결과에는 이 코드가 괜찮을 수도 있는 이유를 함께 표시합니다. 규칙 정의는 규칙 도감과 같은 정본을 사용합니다.

| 규칙 ID | 분류 | 잡는 예 | 잡지 않는 예·한계 | 조치 방향 | 강의 |
|---|---|---|---|---|---|
| SEC-001 | SEC | 코드·설정의 하드코딩 시크릿 | 예시용 placeholder는 제외합니다. `tests/`, `tools/`, `test_*.py`, `*_test.py`, `conftest.py`는 검사하지 않습니다. | 환경변수·시크릿 저장소 사용 | P33 |
| SEC-002 | SEC | 약한 시크릿 기본값 | 강한 값이라고 자동 증명하지 않음 | 기본값 제거, 필수 설정 검증 | P33 |
| SEC-003 | SEC | 문자열 결합 SQL | 파라미터 바인딩 쿼리 | 바인딩 변수 사용 | P30 |
| SEC-004 | SEC | eval·exec·pickle·shell 실행 | 단순 이름 언급 | 안전한 파서·인자 배열 사용 | P31 |
| SEC-005 | SEC | 넓은 CORS 허용 | 고정된 제한 origin | 허용 origin을 명시 | — |
| SEC-006 | SEC | 로그의 민감정보 사용 | 변수명만으로 실제 값 확인 불가 | 민감 필드 제외·마스킹 | P35 |
| SEC-008 | SEC | 저장소에 추적되는 `.env` | 무시 규칙 안의 예시 파일 | 실제 환경파일 제거·ignore | P33 |
| SEC-010 | SEC | 입력값이 파일 경로를 만듦 | 루트 경계 확인, `fullmatch` 가드, 허용 목록, 안전한 파일명·UUID 생성 패턴은 제외합니다. | 허용 목록·루트 경계 검사 | P30 |
| SEC-011 | SEC | 입력이 HTML에 반영됨 | 안전하게 escape한 텍스트 | 템플릿 자동 escape | P31 |
| SEC-012 | SEC | 업로드 형식·크기 검증 부족 | 모든 저장 방식을 완전히 증명하지 않음 | 크기·내용·확장자 검증 | P31 |
| SEC-013 | SEC | 입력이 OS 명령으로 전달됨 | 셸을 쓰지 않는 고정 인자 | 셸 회피·인자 검증 | P31 |
| SEC-014 | SEC | 소유자 확인 없는 객체 접근 | 정적 추적이 연결하지 못하는 권한 검사 | 객체별 소유권·역할 검사 | P32 |
| SEC-015 | SEC | 평문·빠른 비밀번호 해시 | 컬럼명만으로 저장 형식 단정 안 함 | 느린 비밀번호 해시 사용 | P33 |
| SEC-016 | SEC | 로그인 제한 누락 패턴 | 외부 gateway 제한은 완전히 추적하지 못함 | 계정/IP별 rate limit | P34 |
| SEC-017 | SEC | 디버그·예외 정보 노출 | 일반 오류 응답 | 일반 응답, 상세 로그 분리 | P35 |
| SEC-019 | SEC | 요청의 전달 헤더를 IP로 신뢰 | 신뢰 프록시 설정은 문맥 필요 | 신뢰 프록시만 전달값 제공 | P34 |
| TOC-001 | TOC | ORM 카운터 확인 뒤 변경 | 조건부 UPDATE·행 잠금 등 | 원자적 조건부 갱신 | P36 |
| TOC-002 | TOC | 존재·개수 확인 뒤 행 추가 | 유니크 제약·부분 유니크 인덱스 | DB 제약과 충돌 처리 | P36 |
| DES-001 | DES | 응답 모델 미지정 후보 | 동적 반환·프레임워크 패턴은 놓칠 수 있음 | 명시적 응답 스키마 | — |
| DES-002 | DES | Pydantic 스키마 없는 raw dict/Any 입력 | 동적 요청을 받거나 전달하는 API에는 의도된 방식일 수 있음 | 입력 전용 Pydantic BaseModel 스키마 지정 | — |
| DES-003 | DES | 목록 API의 페이지네이션 누락 | 목록 응답을 확인할 수 없는 경우 | 제한·페이지네이션 추가 | — |
| DB-001 | DB | 반복문 안 조회 후보 | 비DB 반복·호출 추적 한계 | 묶음 조회 | — |
| DB-002 | DB | 관계 포함 모델 목록 조회 시 Eager Loading 미적용 | 연관 필드를 응답에서 쓰지 않으면 추가 쿼리가 생기지 않음 | eager loading·묶음 조회 | — |
| DB-003 | DB | 트랜잭션 처리 후보 | 프레임워크가 관리하는 경계는 불완전 | 명시적 트랜잭션 경계 | — |
| DB-004 | DB | 세션 종료 누락 후보 | 의존성 외부 수명 주기 | `finally`에서 세션 정리 | — |
| ENV-001 | ENV | 파일에 적힌 비밀값 | placeholder 구분은 제한적 | 값은 .env(저장소 제외)나 CI secrets에 두고, 설정 파일에서는 변수 이름으로 참조 | P26 |
| ENV-002 | ENV | 컨테이너 안 서비스 연결에 localhost 사용 | 런타임 DNS를 확인하지 않음 | 호스트를 서비스 이름으로 바꾸고 컨테이너 포트를 사용 | P27 |
| ENV-003 | ENV | 코드가 읽지만 설정에 정의되지 않은 변수 | 동적 변수명 | compose environment 또는 .env.example에 변수를 정의 | P26 |
| ENV-004 | ENV | 설정 변수를 코드에서 읽지 않는 후보 | 외부 런타임 주입 | 코드와 설정의 변수 이름을 맞추거나 미사용 변수를 제거 | P27 |
| ENV-005 | ENV | 컨테이너 간 host 공개 포트 사용 | 사용자 정의 네트워크 추론 한계 | 컨테이너 사이에서는 서비스의 컨테이너 포트를 사용 | P27 |
| ENV-006 | ENV | 컨테이너 기동 설정의 주소 문제 | 실제 배포망 검증 아님 | 서버 주소와 공개 포트 범위를 배포 환경에 맞게 설정 | P26 |
| ENV-007 | ENV | 의존 서비스 health 준비 대기 누락 | 앱 자체 재시도 정책 | healthcheck와 서비스 준비 조건 설정 | P27 |
| LOG-001 | LOG | 설정 없이 logger/print 사용 | 프레임워크 외부 설정 | 앱 시작 지점에 로깅 수준 설정 | P28 |
| LOG-002 | LOG | DEBUG 수준 고정 | 런타임 환경별 설정 | 로그 수준을 환경변수로 설정 | P28 |
| LOG-003 | LOG | 라우터·서비스의 `print()` | 다른 모듈 출력 | 로거의 info·warning 메서드 사용 | P28 |
| LOG-004 | LOG | 예외를 삼키는 처리 | 의도된 대체 결과인지 문맥 필요 | 예외 정보와 함께 기록 | P28 |
| LOG-005 | LOG | `logger.error()`만 기록 | 별도 예외 전파 맥락 | `logger.exception()` 또는 `exc_info=True` 사용 | P28 |
| TST-001 | TST | dependency override 정리 누락 | 테스트 밖 fixture 간접 관리 | 픽스처 종료 시 override 정리 | P23 |
| TST-002 | TST | 요청 후 결과 assertion 누락 | 커스텀 assertion 추적 한계 | 응답의 기대 결과를 assertion으로 확인 | P24 |
| TST-003 | TST | 운영 DB 사용 가능성 | 런타임 연결 설정 추론 한계 | 테스트 전용 DB로 의존성을 대체 | P23 |

ENV·LOG·TST 규칙은 진단 점수와 별도로 표시됩니다.

## 샘플 규칙과 함수

`vuln-demo`의 취약 함수 4개는 TOCTOU 의심 후보를 보여 줍니다. 대응되는 안전 함수 4개는 정적 진단에서 제외되는 패턴입니다. 자세한 위치와 기대 위험도는 [샘플 README](../samples/vuln-demo/README.md)에 있습니다.

## 한계와 앞으로 할 일

- **AWS 레슨 P40~P42**(S12): EC2/컨테이너 배포·보안 그룹·IAM·비밀 관리 점검 — 이 도구는 아직 다루지 않습니다.
- SSRF(P31) 탐지, `bandit`·`pip-audit` 결과 연동(P37 — 현재 결과표에는 "직접 실행" 안내만), 안전하지 않은 역직렬화 `yaml.load`·`X-Role` 헤더 신뢰·`/debug/config` 유사 규칙(P38 실습 앱의 패턴), 템플릿 `|safe`·프런트 `innerHTML` 정적 분석.
- OpenAPI(`openapi.json`) 파일을 업로드해 분석 결과와 대조하는 기능. 분석 대상 앱은 실행하지 않습니다.
- 테인트 분석 2단계 이상, 다중 테이블 불변식·비동기 경쟁 탐지, PostgreSQL에서의 실제 동시성 재현 테스트.
- YAML 앵커·별칭·여러 줄 flow 컬렉션, Helm/Kubernetes, `logclean`의 대괄호 로그 형식.
- 결과표의 `bandit`/`pip-audit` 자동 실행(보안상 서브프로세스 금지 원칙과 충돌하므로 별도 설계 필요).
