# FastAPI 구조 분석기 — 기능 목록 (FEATURES)

> 기준: 코드 읽기 + `samples/mini-library`로 실제 실행(2026-12-04).
> 상태: ✅ 동작 · 🔧 이번에 버그 수정 · ⚠️ 부분 동작/한계
> 화면은 `devtools/frontend/`(index.html 한 장 + css/ + js/), 분석 로직은 `devtools/*.py`에 있습니다.
> 3차(v2) 변경 표시: 🆕
> 4차(v3): 스튜디오 서버가 FastAPI(`devtools/studio_api/`)로 바뀌었습니다. 아래 엔드포인트 경로·응답은 그대로이며, 기능별 라우터 파일은 24번 행을 보세요.

## 1. 기본 화면 (지도)

| # | 기능 | 하는 일 | 모듈 / 함수 | API | 상태 |
|---|---|---|---|---|---|
| 1 | 🧱 레인 지도 | 파일을 5개 레인(진입·설정 / 라우터 / 스키마 / 로직 / DB)으로 나누고 import·호출 연결선을 그림 | `codemap.scan_project`, `classify_role` | `GET /api/map` | 🔧🆕 역할 분류를 경로 "단어" 일치 + AST(엔진 호출, BaseSettings)로: author.py→auth, score.py→core, latest.py→test 같은 오분류 제거 |
| 2 | 🌌 자유 캔버스 | 카드를 드래그해 배치, 위치는 브라우저(localStorage)에 저장 | 화면 `setMode('canvas')`, `resetNodePositions` | — | ✅ |
| 3 | 🗄️ DB ERD | 모델 테이블·컬럼·PK/FK·관계선 표시 | `scan_project` → `models`, `erd_edges` | `GET /api/map` | 🔧 (`class Base(DeclarativeBase)` 가짜 테이블 제거) |
| 4 | 🟢 실시간 감지 | 파일 지문을 주기적으로 비교해 바뀌면 지도 새로고침 | `codemap.compute_fingerprint` | `GET /api/status` | ✅ |
| 5 | 📸 기준점 / 🔥 변경만 | 기준 시점을 저장하고 그 뒤 추가·수정된 파일만 강조 | 화면 `saveSnapshot`, `toggleOnlyChanged` | — | ✅ (코드 확인, 클릭 테스트는 별도 안 함) |
| 6 | 🔍 파일·API·모델 검색 | 상단 검색창으로 카드 필터 | 화면 코드 | — | ✅ (코드 확인) |
| 7 | ⚡ API 경로 추적 | 엔드포인트 1개를 고르면 main → 라우터 → 스키마 → 로직 → 모델 순서로 애니메이션 | `scan_project` → `endpoints[].trace`, 화면 `startTraceById` | `GET /api/map` | ✅ |

## 2. 파일·코드 이해

| # | 기능 | 하는 일 | 모듈 / 함수 | API | 상태 |
|---|---|---|---|---|---|
| 8 | 📁 파일 트리 (Ctrl/Cmd+B) | 프로젝트 폴더 트리, 텍스트 파일 미리보기(.env는 값 마스킹) | `codemap_xray.build_file_tree`, `read_safe_text_file` | `GET /api/tree`, `GET /api/textfile?path=` | ✅ |
| 9 | 📄 파일 상세 패널 | 기능·연결 / 코드·주석 / 원리·의도 3탭 | `codemap.explain_python_lines`, `analyze_file_principles` | `GET /api/file?path=` | 🔧 |
| 10 | 💬 줄별 한글 힌트 | 코드 줄마다 초보자용 설명 | `codemap.explain_python_lines` | `GET /api/file` | 🔧🆕 문자열·주석·독스트링 안의 키워드 무시(tokenize), 클래스 부모를 AST로 정확히 비교(BaseSettings·BaseHTTPMiddleware ≠ DB 모델), DB 메서드는 db/session 변수에만 |
| 11 | 📖 원리 도감 | 타입 힌트·async·데코레이터·상속 등 6대 원리를 내 프로젝트 코드 예시와 연결 | `codemap.build_project_glossary` | `GET /api/glossary` | ✅ |
| 12 | 🔬 함수 해부실 | 순서도 · 변수 변신 시뮬레이터 · 한 줄 해부 · ORM→SQL 번역 · 호출 릴레이 5탭 | `codemap_xray.dissect_function` (`build_flowchart`, `build_simulation`, `dissect_oneliners`, `translate_orm_to_sql`, `build_call_relay`), `list_all_functions` | `GET /api/xray_list`, `GET /api/xray?path=&func=&line=` | ✅ |
| 13 | 🎯 추적 집중 모드 | 한 API가 실제로 쓰는 함수·스키마·모델·변수만 단계별 카드(바통 터치)로 | `trace_engine.build_detailed_trace` | `GET /api/trace_detail?id=` | ✅ |

## 3. 심층 분석 (🔐 API심층 4탭 + 단독 버튼)

| # | 기능 | 하는 일 | 모듈 / 함수 | API | 상태 |
|---|---|---|---|---|---|
| 14 | 🛡️ 보안·설계·N+1 진단 | 시크릿 하드코딩, 약한 기본값, SQL 문자열 결합, eval/pickle/shell=True, CORS, response_model 누락, 페이지네이션, N+1, 세션 누수 → 점수·등급 | `audit_engine.run_audit` | `GET /api/audit` | 🔧 (페이지네이션 오탐 수정) |
| 15 | 🔐 인증·인가 매트릭스 | API별 공개 / 401 / 403 등급, 접근 요약, 인증 없는 쓰기 API 경고 | `auth_matrix.analyze_auth_matrix` | `GET /api/auth_matrix` | ✅ |
| 16 | 📜 미들웨어 & API 계약서 | 요청 파이프라인 + API별 입력·응답·상태 코드와 발생 파일·줄 | `contract_engine.analyze_contracts_and_pipeline` | `GET /api/contracts` | ✅ |
| 17 | 🗄️ 실시간 DB & SQL | 프로젝트 안 SQLite 테이블·행 미리보기(민감 컬럼 마스킹), logs/의 SQL | `db_diff.inspect_db_overview` | `GET /api/db_overview` | ✅ |
| 18 | 🌐 외부·업로드·테스트 | 외부 HTTP 호출, BackgroundTasks, 업로드 처리, 테스트 커버리지 | `outbound_coverage.analyze_outbound_and_coverage` | `GET /api/outbound` | ⚠️ 커버리지는 테스트 코드 안 URL 문자열 매칭 기반(추정치) |
| 19 | 🕰️ DB 이력 (Alembic) | 리비전 타임라인 + 모델과 마이그레이션 불일치(drift) | `alembic_tracker.track_alembic` | `GET /api/alembic` | 🔧 (가짜 `base` drift 제거) |

## 4. 실전 도구

| # | 기능 | 하는 일 | 모듈 / 함수 | API | 상태 |
|---|---|---|---|---|---|
| 20 | ⚡ API 테스트 샌드박스 | 샘플 요청 자동 생성, 로컬 백엔드 호출, JWT 자동 추출·주입, curl 복사, 요청 전/후 SQLite 행 변화(Diff) | `sandbox_proxy.build_sandbox_spec`, `execute_sandbox_request`, `db_diff.capture_sqlite_snapshot`, `diff_sqlite_snapshots` | `GET /api/sandbox/spec`, `POST /api/sandbox/run` | 🔧 (리다이렉트 추적·스튜디오 자기 호출 차단). 실제 uvicorn 샘플로 로그인 200·토큰 추출·POST 201 + DB Diff(inserted 2) 확인 |
| 21 | 🔴 실시간 에러 점멸 | 서버 로그의 에러를 받아 해당 파일 카드를 깜빡이게 함 | `live_errors.LiveErrorStore`, `run_pipe_bridge`, `notify_studio` | `GET/POST /api/live_errors`, `POST /api/live_errors/clear` | ✅🆕 실제 uvicorn → `--pipe` 연동 확인 (500·SQL 에러 점멸, 401 급증 SEC 경고). `--threshold/--window` 옵션 |
| 21-1 | 🧹 logclean 로그 정제기 🆕 | 노이즈 제거·트레이스백 요약·비밀값 마스킹·원인 진단·시간창 보안 경고. 파일/파이프/클립보드/데모, `--json` | `logclean.LogCleanerEngine`, `mask_sensitive`, `diagnose` | — (CLI) | ✅ 단독 실행 + live_errors 연동 |

## 5. 공통·기반

| # | 기능 | 하는 일 | 모듈 / 함수 | 상태 |
|---|---|---|---|---|
| 22 | 🔒 시크릿 마스킹 | 코드의 password/secret/token 값, DB URI 비밀번호, .env 값을 `[MASKED]`로 | `codemap.mask_code_secrets`, `codemap_xray.read_safe_text_file` | ✅ |
| 23 | 📁 프로젝트 루트 자동 감지 | 어디서 실행해도 실제 백엔드 루트를 찾음. 저장소만 받아 인자 없이 실행하면 샘플을 엶 | `project_root.resolve_project_root` | 🔧 |
| 24 | 🖥️ 통합 서버 | 127.0.0.1 전용 FastAPI+uvicorn 서버(기본) 또는 표준 라이브러리 http.server(`--legacy`). 경로 탈출 차단, Host+포트 확인(403), POST는 JSON만(415), 잘못된 값 422(한국어 `error`), `/static/` 안전 제공, `/docs`(Swagger UI) | `studio_api.create_app`, `studio_api.security.LocalOnlyGuard`, 라우터 `studio_api/routers/{pages,project,xray,glossary,analysis,trace,sandbox,live_errors}.py`, `studio_legacy.build_studio_server`, `local_guard.host_header_ok`, `frontend_loader.read_static` | 🆕 v3 |
| 25 | 🧾 터미널 요약 / 단독 실행 | `codemap.py --cli` 텍스트 요약, `codemap.py`(지도 단계)·`codemap_xray.py`(+트리·해부실 단계) 단독 서버 | `codemap.print_cli_summary`, `build_server`/`run_server`, `codemap_xray.build_enhanced_server` | ✅🆕 단독 서버도 Host+포트 검사, 같은 index.html의 단계별 화면 사용 |

기존 기능 목록은 유지하고, 4~6일차에 추가된 항목은 아래에 덧붙였습니다.

## 6. 엔드포인트 → 라우터 파일 (v3)

| 엔드포인트 | 파일 |
|---|---|
| `GET /`, `GET /favicon.ico`, `GET /static/*` | `routers/pages.py` (문서에는 숨김) |
| `GET /api/status`, `/api/map`, `/api/tree`, `/api/textfile`, `/api/file` | `routers/project.py` |
| `GET /api/xray_list`, `/api/xray` | `routers/xray.py` |
| `GET /api/glossary` | `routers/glossary.py` |
| `GET /api/audit`, `/api/auth_matrix`, `/api/contracts`, `/api/db_overview`, `/api/outbound`, `/api/alembic` | `routers/analysis.py` |
| `GET /api/trace_detail` | `routers/trace.py` |
| `GET /api/sandbox/spec`, `POST /api/sandbox/run` | `routers/sandbox.py` |
| `GET·POST /api/live_errors`, `POST /api/live_errors/clear` | `routers/live_errors.py` |
| `GET /docs`, `GET /openapi.json` | FastAPI 기본 제공 (🆕) |

## 7. 4~6일차 추가 기능

| 기능 | 위치 / API | 강의 | 상태 |
|---|---|---|---|
| 테스트 지도 | `testmap_engine.py` · `GET /api/test_map` | P23–P24 | ✅ 테스트와 API 호출 연결을 정적으로 추정 |
| 환경변수 흐름 | `envflow_engine.py` · `GET /api/env_flow` | P25–P27 | ✅ `.env`, Dockerfile, Compose, workflow, 코드 흐름 분석 |
| 로그 수준별·로깅 설정 | `loglevel_engine.py` · `GET /api/live_errors/logs`, `GET /api/log_config` | P28 | ✅ 로그 이벤트와 정적 설정 분석 |
| KISA형 보안 규칙 | `audit_rules_kisa.py` · `GET /api/audit` | P29–P35 | ✅ 규칙 결과는 의심 또는 확인됨으로 제공 |
| TOCTOU 경쟁 조건 규칙 | `audit_rules_race.py` · `GET /api/audit` | P36 | ✅ 조건부 갱신 등 안전 패턴은 제외 |
| 진단·조치 결과표 | `diagnosis_report.py` · `GET /api/diagnosis_report` | P37–P39 | ✅ JSON·CSV·Markdown 생성 및 내보내기 |
| 취약점 학습 샘플 | `samples/vuln-demo/` · 별도 API 없음 | P29–P36 | ⚠️ 의도적으로 취약하며 로컬 학습 전용 |
| 문서 정합성 검사 | `tests/test_docs_consistency.py` | — | ✅ OpenAPI·규칙 ID·링크·Mermaid 검사 |

| 규칙 도감 | `rule_catalog.py` · `GET /api/rules` | P23–P39 | ✅ 정본의 40개 규칙과 한계를 조회하고 진단 결과의 해당 항목으로 이동 |

규칙 도감에는 의심 항목이 괜찮을 수도 있는 이유가 표시됩니다. 의심 결과는 점수에 절반 비중으로 반영하며, ENV·LOG·TST 점검은 진단 점수와 별개입니다.

## 8. 백로그

- OpenAPI(`openapi.json`) 파일을 업로드해 분석 결과와 대조하는 기능. 분석 대상 앱을 실행해 파일을 가져오지는 않습니다.
