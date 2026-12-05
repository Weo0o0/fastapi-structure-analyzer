# 🏗️ 구조 설명 (Architecture)

> 📌 이 문서는 **초안**입니다. 코드 위치는 현재 저장소 기준입니다.
> 처음 보시는 분은 1장(전체 흐름)과 2장(폴더 역할)만 읽어도 전체 그림을 잡을 수 있습니다.

[← README로 돌아가기](../README.md) · [기능 상세](features.md) · [학습 기록](learning-log.md)

## 📑 목차

1. [🔄 화면 → API → 엔진 흐름](#s1)
2. [🗂️ 폴더별 역할](#s2)
3. [🎨 화면은 어떻게 조립되나](#s3)
4. [🚪 FastAPI 라우터 지도](#s4)
5. [🛡️ 요청 하나가 지나는 길과 보안 장치](#s5)
6. [🔴 실시간 에러 점멸의 데이터 흐름](#s6)
7. [🧓 두 가지 서버: FastAPI와 `--legacy`](#s7)
8. [⚠️ 알려진 한계](#s8)

---

<a id="s1"></a>

## 1. 🔄 화면 → API → 엔진 흐름

이 도구는 **세 층**으로 되어 있습니다.

| 층 | 하는 일 | 위치 |
|---|---|---|
| 🖥️ 화면 | 브라우저에서 지도·표·모달을 그립니다. 데이터는 `/api/...`로 받아 옵니다. | `devtools/frontend/` |
| 🚪 API 서버 | 요청을 받아 검사하고, 맞는 엔진을 불러 JSON으로 돌려줍니다. | `devtools/studio_api/` (FastAPI) |
| 🧠 분석 엔진 | 분석 대상 폴더의 코드를 **읽기만** 해서(AST) 지도·진단 결과를 만듭니다. | `devtools/*.py` |

```mermaid
flowchart LR
    subgraph UI["🖥️ 화면 (브라우저)"]
        H["index.html"]
        J["js/map.js → xray.js → studio.js"]
    end
    subgraph API["🚪 API 서버 (FastAPI + uvicorn, 127.0.0.1)"]
        G["🛡️ LocalOnlyGuard<br/>미들웨어"]
        RT["APIRouter 8개<br/>studio_api/routers/"]
        DP["Depends<br/>deps.py"]
        SC["Pydantic 모델<br/>schemas.py"]
    end
    subgraph ENG["🧠 분석 엔진"]
        E1["codemap · codemap_xray"]
        E2["audit_engine · auth_matrix<br/>contract_engine · db_diff<br/>outbound_coverage · alembic_tracker"]
        E3["trace_engine · sandbox_proxy"]
        E4["live_errors"]
    end
    T[("📂 분석 대상<br/>백엔드 폴더")]

    J -->|"fetch /api/..."| G --> RT
    RT --- DP
    RT --- SC
    RT --> E1 & E2 & E3 & E4
    E1 & E2 & E3 -->|"읽기만 (AST)"| T
    RT -->|"JSON"| J
    H --- J
```

> 💡 **한 줄 요약:** 화면은 `fetch("/api/map")`처럼 API를 부르고, API 서버는 문지기(미들웨어) → 라우터 → 엔진 순서로 일을 시킨 뒤 JSON을 돌려줍니다.

---

<a id="s2"></a>

## 2. 🗂️ 폴더별 역할

```mermaid
flowchart TB
    ROOT["📦 fastapi-structure-analyzer/"]
    ROOT --> DEV["🧠 devtools/<br/>분석기 본체"]
    ROOT --> SMP["🧪 samples/mini-library/<br/>학습용 샘플 백엔드"]
    ROOT --> TST["✅ tests/<br/>unittest + fixtures"]
    ROOT --> DOC["📚 docs/<br/>문서 · GIF · 스크린샷"]
    ROOT --> REF["📋 FEATURES · CHANGELOG · SPLIT_PLAN"]

    DEV --> RUN["▶ run_studio.py<br/>실행 진입점"]
    DEV --> SAPI["🚪 studio_api/<br/>FastAPI 서버"]
    DEV --> LEG["🧓 studio_legacy.py<br/>http.server 버전"]
    DEV --> ENG["🧠 엔진 *.py"]
    DEV --> FE["🎨 frontend/<br/>HTML · CSS · JS"]

    SAPI --> APP["app.py · deps.py<br/>schemas.py · security.py"]
    SAPI --> ROU["routers/ (8개)"]
```

### `devtools/` — 파일별 역할

| 파일 | 역할 |
|---|---|
| `run_studio.py` | ▶ 실행 진입점. 기본은 uvicorn으로 FastAPI 앱을 `127.0.0.1`에 띄우고, `--legacy`면 `studio_legacy.py`를 씁니다. |
| `studio_api/app.py` | `create_app(root, port)` — FastAPI 앱 조립: 문서 설명, 422 처리기, 미들웨어, 라우터 등록, `app.state` 값 보관 |
| `studio_api/deps.py` | `Depends`로 주입하는 공용 값: `get_root`, `get_error_store`, `get_studio_port` |
| `studio_api/schemas.py` | Pydantic v2 모델: 요청(`SandboxRunRequest`, `LiveErrorIn`, `LiveErrorClearIn`), 응답(`StatusOut`, `LiveErrorState` 등) |
| `studio_api/security.py` | `LocalOnlyGuard` — 로컬 전용 ASGI 미들웨어 |
| `studio_api/routers/*.py` | 기능별 `APIRouter` 8개 (4장 참고) |
| `studio_legacy.py` | 표준 라이브러리 `http.server` 버전 서버 (`--legacy`) |
| `codemap.py` | 프로젝트 스캔, 역할 분류, 레인·ERD, 줄별 힌트, 원리 도감, 비밀값 마스킹. 단독 서버/`--cli`도 있음 |
| `codemap_xray.py` | 파일 트리, 함수 해부실(순서도·변수 변신·한 줄 해부·ORM→SQL·호출 릴레이). 단독 서버도 있음 |
| `audit_engine.py` | 보안·설계·N+1 진단 |
| `auth_matrix.py` | 인증·인가 매트릭스 |
| `contract_engine.py` | 미들웨어 파이프라인 + API 계약서 |
| `trace_engine.py` | API 추적 집중 모드(바통 터치 카드) |
| `db_diff.py` | SQLite 실데이터 미리보기, 요청 전/후 비교 |
| `outbound_coverage.py` | 외부 호출·업로드·테스트 커버리지 |
| `alembic_tracker.py` | Alembic 이력과 모델 불일치(drift) |
| `sandbox_proxy.py` | API 테스트 샌드박스 (요청 양식 생성, 로컬 호출, 보호 장치) |
| `live_errors.py` | 에러 이벤트 저장소(`LiveErrorStore`) + `--pipe` 브리지 |
| `logclean.py` | 로그 정제기. `live_errors.py`가 가져다 쓰고 단독 실행도 가능 |
| `studio_ui.py` · `frontend_loader.py` | 화면 조립(`@tier` 블록)과 `/static` 파일 안전 제공 |
| `local_guard.py` | Host 헤더 검사 공용 도우미 (FastAPI와 legacy가 같이 씀) |
| `project_root.py` | 프로젝트 루트 자동 감지. 인자가 없으면 샘플을 엽니다 |

> 🔁 `codemap.py`, `codemap_xray.py`처럼 파일 하나가 길어도 **엔진은 서버가 무엇이든 그대로** 쓰입니다. FastAPI로 바꿀 때 엔진은 건드리지 않았습니다([CHANGELOG](../CHANGELOG.md) 참고).

---

<a id="s3"></a>

## 3. 🎨 화면은 어떻게 조립되나

화면은 `devtools/frontend/`의 **진짜 HTML·CSS·JS 파일**입니다. 파이썬 문자열 안에 HTML을 끼워 넣던 예전 방식은 없어졌습니다.

```mermaid
flowchart LR
    IDX["frontend/index.html<br/>(@tier 블록 표시)"] --> RP["frontend_loader.render_page(tier)"]
    RP -->|"안 쓰는 블록만 삭제"| HTML["최종 HTML"]
    HTML -->|"GET /"| BR["🖥️ 브라우저"]
    BR -->|"GET /static/css/*.css<br/>GET /static/js/*.js"| ST["read_static()<br/>허용 폴더·확장자 검사"]
```

| 단계(tier) | 실행 | 켜지는 화면 |
|---|---|---|
| `map` | `python devtools/codemap.py <폴더>` | 기본 지도(레인·캔버스·ERD) |
| `xray` | `python devtools/codemap_xray.py <폴더>` | + 파일 트리, 함수 해부실 |
| `studio` | `python devtools/run_studio.py [폴더]` | + 심층 분석, 진단, API 테스트, DB 이력, 에러 점멸 |

- CSS는 `map.css → xray.css → studio.css`, JS는 `map.js → xray.js → studio.js` 순서로 불러옵니다. 뒤 파일이 앞 파일의 함수를 확장하므로 **순서가 중요**합니다.
- `index.html`의 `<!-- @tier ... -->`와 `<!-- @end -->` 개수가 맞지 않으면 바로 에러가 납니다.
- 통합 서버(`studio` 단계) 상단에는 **함수 해부실**만 채워진 주요 버튼으로 두고, 진단·API 테스트·에러·원리 도감 등 나머지 도구는 **더 보기** 메뉴에 있습니다. 오른쪽 파일 상세 패널은 가장자리를 끌어 너비를 조절할 수 있고, **초보자 주석**은 기본값이 꺼짐입니다. 함수 해부실의 순서도는 세로 타임라인입니다.

---

<a id="s4"></a>

## 4. 🚪 FastAPI 라우터 지도

`create_app()`이 라우터 8개를 `include_router`로 등록합니다 (`devtools/studio_api/app.py`). 화면 경로(`pages.py`)를 뺀 **20개 엔드포인트**가 `/docs`에 보입니다.

```mermaid
flowchart LR
    APP(["FastAPI app<br/>create_app()"])
    APP --> PG["pages.py<br/>/ · /favicon.ico · /static/*"]
    APP --> PJ["project.py<br/>/api/status · map · tree · textfile · file"]
    APP --> XR["xray.py<br/>/api/xray_list · xray"]
    APP --> GL["glossary.py<br/>/api/glossary"]
    APP --> AN["analysis.py<br/>/api/audit · auth_matrix · contracts<br/>db_overview · outbound · alembic"]
    APP --> TR["trace.py<br/>/api/trace_detail"]
    APP --> SB["sandbox.py<br/>/api/sandbox/spec · run"]
    APP --> LE["live_errors.py<br/>/api/live_errors · clear"]
```

| 엔드포인트 | 라우터 파일 | 부르는 엔진 | 설명 |
|---|---|---|---|
| `GET /`, `/favicon.ico`, `/static/*` | `routers/pages.py` (문서에서 숨김) | `frontend_loader` | 화면과 정적 파일 |
| `GET /api/status` | `routers/project.py` | `codemap.compute_fingerprint` | 변경 감지용 파일 지문 |
| `GET /api/map` | `routers/project.py` | `codemap.scan_project` | 레인 지도·ERD·API 목록 전체 |
| `GET /api/tree` | `routers/project.py` | `codemap_xray.build_file_tree` | 파일 트리 |
| `GET /api/textfile?path=` | `routers/project.py` | `codemap_xray.read_safe_text_file` | 텍스트 미리보기(`.env` 값 마스킹) |
| `GET /api/file?path=` | `routers/project.py` | `codemap.explain_python_lines` 외 | 코드 + 줄별 힌트 + 원리 분석 |
| `GET /api/xray_list` | `routers/xray.py` | `codemap_xray.list_all_functions` | 해부 가능한 함수 목록 |
| `GET /api/xray?path=&func=&line=` | `routers/xray.py` | `codemap_xray.dissect_function` | 함수 1개 해부 |
| `GET /api/glossary` | `routers/glossary.py` | `codemap.build_project_glossary` | 원리 도감 |
| `GET /api/audit` | `routers/analysis.py` | `audit_engine.run_audit` | 보안·설계·N+1 진단 |
| `GET /api/auth_matrix` | `routers/analysis.py` | `auth_matrix.analyze_auth_matrix` | 인증·인가 매트릭스 |
| `GET /api/contracts` | `routers/analysis.py` | `contract_engine.analyze_contracts_and_pipeline` | 미들웨어 + API 계약서 |
| `GET /api/db_overview` | `routers/analysis.py` | `db_diff.inspect_db_overview` | SQLite 실데이터 |
| `GET /api/outbound` | `routers/analysis.py` | `outbound_coverage.analyze_outbound_and_coverage` | 외부 호출·테스트 |
| `GET /api/alembic` | `routers/analysis.py` | `alembic_tracker.track_alembic` | Alembic 이력·drift |
| `GET /api/trace_detail?id=` | `routers/trace.py` | `trace_engine.build_detailed_trace` | 추적 집중 모드 카드 |
| `GET /api/sandbox/spec` | `routers/sandbox.py` | `sandbox_proxy.build_sandbox_spec` | 요청 양식 + 샘플 데이터 |
| `POST /api/sandbox/run` | `routers/sandbox.py` | `sandbox_proxy.execute_sandbox_request` | 로컬 서버로 요청 + DB 전/후 비교 |
| `GET·POST /api/live_errors` | `routers/live_errors.py` | `live_errors.LiveErrorStore` | 에러 목록 조회 / 1건 기록 |
| `POST /api/live_errors/clear` | `routers/live_errors.py` | `live_errors.LiveErrorStore.clear` | 에러 해소 |
| `GET /docs`, `/openapi.json` | FastAPI 기본 제공 | — | Swagger UI, OpenAPI 명세 |

![Swagger UI /docs 화면](assets/shot-swagger-docs.png)

> 🔎 **전/후 비교:** 예전에는 `run_studio.py` 한 파일의 `if parsed.path == "/api/map":` 같은 if 문 20여 개가 주소를 가렸습니다(그 코드는 지금 `studio_legacy.py`에 그대로 남아 있습니다). 지금은 이 표의 라우터 파일로 나뉘었고, 경로·메서드·쿼리 이름·JSON 모양은 그대로여서 **화면 JS는 한 줄도 바꾸지 않았습니다.** ([CHANGELOG](../CHANGELOG.md) 4차)

---

<a id="s5"></a>

## 5. 🛡️ 요청 하나가 지나는 길과 보안 장치

```mermaid
sequenceDiagram
    autonumber
    participant B as 🖥️ 브라우저
    participant G as 🛡️ LocalOnlyGuard
    participant R as 🚪 라우터 함수
    participant V as 📋 Pydantic·Query 검사
    participant D as 🧩 Depends
    participant E as 🧠 엔진

    B->>G: 요청
    alt Host가 127.0.0.1/localhost/[::1]+이 포트가 아님
        G-->>B: 403
    else POST인데 application/json이 아님
        G-->>B: 415
    else 본문이 2MB 초과 / 길이 없음
        G-->>B: 400 / 411
    else 통과
        G->>V: 요청 전달
        alt 타입·형식이 틀림 (예: line=abc)
            V-->>B: 422 + 한국어 error
        else 올바름
            V->>D: get_root() 등 주입
            D->>R: 값을 넣어 함수 실행
            R->>E: 분석 요청
            E-->>R: 결과
            R-->>B: JSON (/api/ 응답은 Cache-Control: no-store)
        end
    end
```

### 보안 장치 한눈에 보기

| 장치 | 막는 것 | 어디에 있나 | 응답 |
|---|---|---|---|
| `127.0.0.1` 바인딩, `reload=False`, `proxy_headers=False` | 외부 접속, `X-Forwarded-*` 속임수 | `run_studio.py` → `run_fastapi_server` | — |
| Host 헤더 검사 | DNS 리바인딩 | `studio_api/security.py` + `local_guard.host_header_ok` | 403 |
| JSON 전용 POST | 다른 웹페이지가 몰래 보내는 폼 요청(CSRF) | `studio_api/security.py` | 415 |
| 본문 크기 제한 (2MB) | 과도한 본문 | `studio_api/security.py` (`MAX_POST_BYTES`) | 400 / 411 |
| `/static` 허용 목록 | 경로 탈출, 숨김 파일, 허용 안 된 확장자 | `frontend_loader.read_static` (`pages.py`가 호출) | 404 |
| 프로젝트 밖 파일 차단 | `../../etc/passwd` 같은 경로 | `routers/project.py` (`/api/file`), `codemap_xray.read_safe_text_file` | 403 |
| 샌드박스 보호 | 로컬 외 주소 호출(SSRF), 리다이렉트로 우회, 스튜디오 자기 호출 | `sandbox_proxy.py` (`_validate_local_url`, `_NoRedirect`) | 오류 안내 |
| 비밀값 마스킹 | 화면·출력에 비밀값 노출 | `codemap.mask_code_secrets`, `sandbox_proxy.py`, `logclean.py` | `[MASKED]` |
| 에러 이벤트 파일 검사 | 이상한 경로가 화면 속성에 들어가는 것 | `live_errors.LiveErrorStore._existing_rel_file` | 파일 없으면 점멸 안 함 |

직접 확인해 볼 수 있는 예 (스튜디오가 `8765`에서 실행 중일 때):

```bash
# 이상한 Host → 403
curl -s -H "Host: evil.com" -w ' %{http_code}\n' http://127.0.0.1:8765/api/status
# JSON이 아닌 POST → 415
curl -s -X POST -H "Content-Type: text/plain" -d 'x' -w ' %{http_code}\n' http://127.0.0.1:8765/api/live_errors
# 정수가 아닌 line → 422
curl -s -w ' %{http_code}\n' "http://127.0.0.1:8765/api/xray?path=main.py&func=x&line=abc"
# 프로젝트 밖 파일 → 403
curl -s -w ' %{http_code}\n' "http://127.0.0.1:8765/api/file?path=../../etc/passwd"
```

---

<a id="s6"></a>

## 6. 🔴 실시간 에러 점멸의 데이터 흐름

```mermaid
flowchart LR
    SRV["🚀 내 백엔드<br/>uvicorn"] -->|"로그 (2>&1 파이프)"| LC["🧹 logclean<br/>정제·마스킹·진단"]
    LC --> BR["🔌 live_errors.run_pipe_bridge"]
    BR -->|"터미널 출력"| TERM["📟 터미널"]
    BR -->|"POST /api/live_errors"| API["🚪 routers/live_errors.py"]
    API --> ST[("🗃️ LiveErrorStore<br/>메모리, 최대 50건")]
    UI["🖥️ 지도 화면"] -->|"2초마다 GET"| API
    API --> ST
    UI -->|"점멸 대상 카드에 live-err-flash 적용"| UI
```

- 저장소(`LiveErrorStore`)는 **서버 메모리**에 최대 50건을 보관하고, 서버를 끄면 사라집니다.
- 점멸은 **해소되지 않은 에러가 5분(300초) 안**일 때만 유지됩니다.
- 프로젝트 안에 **실제로 있는 파일**만 점멸합니다(그 외 경로는 목록에만 남음).
- 스튜디오로 보내는 이벤트는 ERROR / CRIT / SEC입니다. 422 같은 WARN은 터미널에만 표시됩니다.

---

<a id="s7"></a>

## 7. 🧓 두 가지 서버: FastAPI와 `--legacy`

| | FastAPI 모드 (기본) | `--legacy` |
|---|---|---|
| 서버 | uvicorn + FastAPI (`studio_api/`) | 표준 라이브러리 `http.server` (`studio_legacy.py`) |
| 설치 | `pip install -r requirements.txt` | 필요 없음 |
| `/docs`, `/openapi.json` | ✅ | ❌ (404) |
| 잘못된 입력 | 422 + 한국어 `error` | 예전 방식 그대로 직접 처리 (예: `line=abc`는 0으로 처리) |
| 엔진·화면 | 같음 | 같음 |

두 서버는 **같은 엔진과 같은 화면**을 씁니다. 테스트(`tests/test_fastapi_server.py`의 `test_parity`)가 GET 응답이 서로 같은지 비교합니다. FastAPI 모드에서만 동작이 달라진 부분은 [CHANGELOG](../CHANGELOG.md)의 "동작이 달라진 점"에 적혀 있습니다 (예: `/api/xray?line=abc`는 예전엔 0으로 처리, 지금은 422).

---

<a id="s8"></a>

## 8. ⚠️ 알려진 한계

[FEATURES.md](../FEATURES.md)와 [CHANGELOG](../CHANGELOG.md)에 적힌 내용입니다.

- 🌐 테스트 커버리지는 **테스트 코드 안의 URL 문자열을 맞춰 보는 방식(추정치)** 입니다.
- 🧾 `codemap.py`·`codemap_xray.py` 단독 서버는 읽기 전용(GET만)입니다.
- 📡 Host 헤더가 아예 없는 요청은 FastAPI 모드에서 uvicorn이 400으로 거절합니다(예전 서버는 403). 둘 다 거절입니다.
- 💾 SQLite 캐시(SPLIT_PLAN 5단계)와 설정 JSON 분리(3단계)는 아직 하지 않았습니다.

> 📝 **TODO(작성자 확인):** 위 한계 목록에 더 적고 싶은 항목(예: 정규식 기반 줄별 힌트의 오탐 가능성)이 있으면 알려 주세요. 코드로 확인되지 않은 내용은 넣지 않았습니다.
