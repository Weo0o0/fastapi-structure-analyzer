<div align="center">

# 🗺️ FastAPI 구조 분석기
### FastAPI Structure Analyzer

**API 구조 파악 도구** — FastAPI 백엔드의 구조를 지도로 한눈에 보여 줍니다.

[한국어](README.md) · [English](README.en.md)

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
![Local only](https://img.shields.io/badge/127.0.0.1-local%20only-informational)

![레인 지도 화면](docs/assets/shot-lanes-map.png)

</div>

---

## 📖 소개

백엔드 API 수업의 진도가 너무 빨라 따라가기 벅찼고, 혼자 공부해도 **구조와 코드에 대한 이해도가 좀처럼 오르지 않았습니다.**
과정 3일차 **「계층 분리와 트랜잭션」** 에서 코드 분리와 함수를 파악하는 일이 힘들었습니다. 서로 의존하고 import하는 함수가 많아서, 특정 파일이 어떤 동작을 하는지 알려면 함수가 가져오는 객체·변수가 정의된 파일을 찾아갔다가 다시 원래 분석하던 파일로 돌아오는 왕복이 힘들었습니다.
그래서 **구조를 빠르고 시각적으로 파악할 수 있는 도구**를 직접 만들었습니다. 이 도구로는 어떤 파일에 어떤 함수가 어디에 있는지를 애니메이션으로 확인할 수 있어, 에디터에서 직접 분석할 때보다 기능을 더 빠르게 파악할 수 있습니다.

FastAPI 프로젝트 폴더를 가리키면, 이 도구가 코드를 읽어서 다음 질문에 그림으로 답합니다.

- 🚪 요청이 **어느 파일(라우터)로 들어와서**
- 🧩 **어떤 스키마·로직**을 거쳐
- 🗄️ **어느 DB 테이블에 저장되는지**

👥 **이런 분께 맞습니다**
- 같은 과정을 듣는 동기, 백엔드/FastAPI를 막 배우는 분
- 처음 보는 백엔드 프로젝트의 API 구조를 **빠르게** 파악하고 싶은 분

---

## ⭐ 핵심 기능 3가지

### 1️⃣ 🧱 레인 지도 — 파일이 5개 레인으로 나뉘어 보입니다

서버 진입·설정 → API 입구(라우터) → 입출력 검사표(스키마) → 핵심 로직 → DB 테이블·연결.
API 하나를 고르면 요청이 지나가는 길이 순서대로 켜지고, 같은 화면에서 DB ERD도 볼 수 있습니다.

![레인 지도 데모](docs/assets/demo-1-lanes-map.gif)

### 2️⃣ 🛡️ 보안 진단 — 버튼 한 번으로 문제를 찾습니다

하드코딩된 비밀값, SQL 문자열 결합, `eval`, 인증 없는 쓰기 API, N+1 같은 문제를
**위험한 코드 조각 + ⚠️ 위험 이유 + ✅ 해결 방법**과 함께 한글로 보여 주고, 파일:줄 링크로 바로 이동합니다.

![보안 진단 데모](docs/assets/demo-2-security-audit.gif)

### 3️⃣ 🔴 `--pipe` 실시간 에러 점멸 — 에러가 난 파일이 지도에서 깜빡입니다

서버 로그를 `live_errors.py --pipe`로 흘려보내면, 로그가 정제되어 터미널에 보이고
500 에러가 난 **파일 카드가 지도에서 빨갛게 깜빡입니다.** (정제기 `logclean`이 이 기능의 일부로 들어 있습니다.)

![--pipe 실시간 에러 점멸 데모](docs/assets/demo-3-pipe-live-blink.gif)

> 🎞️ 위 GIF 3개는 이 저장소의 샘플 백엔드(`samples/mini-library`)를 실제로 실행해 녹화했습니다. 터미널의 경로는 `~/fastapi-structure-analyzer`로 줄여 표시했습니다.

---

## 🧰 전체 기능 요약

화면 21개 + 공통 4개, 총 **25개** 기능과 `logclean` 로그 정제기입니다. 화면별 사용법은 👉 **[docs/features.md](docs/features.md)**

| 분류 | 기능 | 한 줄 설명 |
|---|---|---|
| 🧱 지도 | 레인 지도 · 자유 캔버스 · DB ERD | 파일을 5개 레인으로 / 자유 배치 / 테이블 관계도 |
| 🧱 지도 | API 경로 추적 · 🎯 추적 집중 모드 | 엔드포인트 1개의 요청 경로를 애니메이션 / 단계별 카드 |
| 📁 코드 이해 | 파일 트리 · 파일 상세 · 💬 줄별 한글 힌트 | 트리 + 코드 줄마다 초보자용 설명 |
| 📁 코드 이해 | 📖 원리 도감 · 🔬 함수 해부실 | 내 코드로 배우는 원리 / 순서도·변수 변신·ORM→SQL |
| 🛡️ 심층 분석 | 보안·설계·N+1 진단 | 점수·등급 + 문제별 위험·해결 방법 |
| 🛡️ 심층 분석 | 🔐 인증·인가 표 · 📜 미들웨어·API 계약서 | API별 공개/401/403 · 입력·응답·상태코드 |
| 🛡️ 심층 분석 | 🗄️ 실시간 DB · 🌐 외부·테스트 · 🕰️ Alembic 이력 | SQLite 미리보기 · 외부 호출·커버리지 · 마이그레이션 drift |
| ⚡ 실전 | API 테스트 샌드박스 | 로컬 서버로 요청 + JWT 자동 주입 + DB 변화 비교 |
| 🔴 실시간 | `--pipe` 에러 점멸 · 🧹 `logclean` | 에러 난 파일 카드 점멸 / 로그 정제·마스킹·원인 진단 |
| 🖥️ 기반 | 통합 서버 · `/docs` · 단독 서버 · 터미널 요약 | FastAPI 서버(기본) / `--legacy` / `codemap.py --cli` |

---

## 🔄 동작 방식

```mermaid
flowchart LR
    B["🖥️ 브라우저 화면<br/>HTML · CSS · JS"] -->|"/api/map 등 요청"| M["🛡️ 로컬 전용 미들웨어<br/>Host · JSON 검사"]
    M --> R["🚪 FastAPI 라우터 8개<br/>devtools/studio_api/routers"]
    R --> E["🧠 분석 엔진<br/>codemap · audit · auth_matrix ..."]
    E -->|"AST로 읽기만 함"| P[("📂 분석 대상<br/>백엔드 폴더")]
    E -->|"JSON"| B
    L["🧹 live_errors --pipe"] -->|"POST /api/live_errors"| R
```

화면과 분석 엔진은 그대로 두고 그 사이의 "API 서버" 층만 FastAPI로 구성되어 있습니다. 자세한 구조는 👉 **[docs/architecture.md](docs/architecture.md)**

---

## 🚀 빠른 시작

Python 3.10 이상이 필요합니다(3.13.5에서 확인했습니다).

```bash
# 1) 저장소 받기
git clone https://github.com/Weo0o0/fastapi-structure-analyzer.git
cd fastapi-structure-analyzer

# 2) 가상환경 + 의존성 설치 (FastAPI, uvicorn)
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3) 실행 — 인자가 없으면 샘플 백엔드(samples/mini-library)를 엽니다
python devtools/run_studio.py
```

터미널에 표시된 **http://127.0.0.1:8765** 로 접속합니다(브라우저가 자동으로 열립니다). 종료는 `Ctrl+C`.

> ℹ️ Windows 가상환경 활성화 명령(`.venv\Scripts\activate`)은 이 문서를 작성한 환경(Linux)에서 실행해 보지 못했습니다.

### 내 백엔드 프로젝트 분석하기

```bash
python devtools/run_studio.py <백엔드 폴더 경로>
# 예) python devtools/run_studio.py ../my-fastapi-app

python devtools/run_studio.py <경로> -p 8800 --no-browser    # 포트 변경, 브라우저 자동 열기 끄기
```

분석 대상 코드는 실행하지 않고 **읽기만** 합니다(AST 분석). 샌드박스 버튼을 누를 때만 내 로컬 서버로 요청을 보냅니다.

### 설치 없이 실행 (`--legacy`)

```bash
python devtools/run_studio.py --legacy      # 표준 라이브러리만 사용 (FastAPI 설치 불필요)
```

`--legacy`는 기존 `http.server` 방식 서버(`devtools/studio_legacy.py`)로 같은 화면을 엽니다. 다만 `/docs`(Swagger UI)는 FastAPI 모드에만 있습니다.

### 📚 `/docs` — 이 도구 자신의 API 문서

FastAPI 모드로 실행 중이면 **http://127.0.0.1:8765/docs** 에서 스튜디오 API 20개를 한국어 설명과 함께 직접 눌러 볼 수 있습니다. 이 주소도 **내 컴퓨터(127.0.0.1)에서만** 열립니다.

> ℹ️ `/docs` 화면의 디자인 파일(Swagger UI)은 인터넷 CDN에서 받아오므로, 오프라인이면 문서 화면만 비어 보일 수 있습니다. API 자체는 오프라인에서도 동작합니다.

### 🧪 샘플 백엔드를 실제로 띄워 보기 (선택)

샘플 `mini-library`는 진단 기능을 보여 주려고 **일부러 나쁜 코드**(`eval`, f-string SQL, 약한 비밀키 등)를 넣어 둔 학습용 앱입니다(비밀값은 모두 `FAKE-` 가짜 값). 반드시 `127.0.0.1`로만 띄우세요.

```bash
pip install -r samples/mini-library/requirements.txt
cd samples/mini-library
uvicorn main:app --host 127.0.0.1 --port 8000
```

화면 상단 **더 보기 → API 테스트**에서 이 서버를 호출해 볼 수 있습니다. POST 요청을 보내면 `samples/mini-library/library.db`가 실제로 바뀝니다(되돌리기: `git checkout -- samples/mini-library/library.db`).

### 🩺 문제 해결

| 증상 | 원인과 해결 |
|---|---|
| `FastAPI 모드에 필요한 패키지가 없습니다` (종료 코드 2) | `pip install -r requirements.txt` 를 하거나 `--legacy`로 실행합니다. |
| `포트 8765를 이미 다른 프로그램이 쓰고 있습니다` | `-p 8800`처럼 다른 포트를 지정합니다. 방금 종료한 직후에도 약 1분간 같은 안내가 나올 수 있습니다(Linux에서 확인). |
| `/docs` 화면이 비어 있음 | 오프라인이면 Swagger UI 디자인 파일을 받지 못합니다. 온라인에서 다시 열어 보세요. |

---

<a id="pipe"></a>

## 🔴 `--pipe` — 실시간 에러 점멸 연결하기

내 백엔드 서버 로그를 `live_errors.py`로 흘려보내면, 로그가 정제되어 터미널에 보이고 에러가 난 파일 카드가 지도에서 깜빡입니다.

```mermaid
sequenceDiagram
    autonumber
    participant U as 🧑 개발자
    participant S as 🚀 내 백엔드<br/>(uvicorn)
    participant P as 🧹 live_errors.py --pipe<br/>(logclean 내장)
    participant A as 🗺️ 스튜디오 서버<br/>(127.0.0.1:8765)
    participant M as 🖥️ 지도 화면

    U->>S: 요청 (예: GET /books/debug?expr=1/0)
    S-->>P: 로그 + 트레이스백 (2>&1 파이프)
    P->>P: 노이즈 제거 · 비밀값 마스킹 · 원인 진단
    P-->>U: 정제된 로그를 터미널에 출력
    P->>A: POST /api/live_errors (파일:줄, 진단)
    M->>A: 2초마다 GET /api/live_errors
    A-->>M: 점멸할 파일 목록
    M->>M: 해당 파일 카드 🚨 점멸
```

```bash
# 터미널 1) 스튜디오
python devtools/run_studio.py <백엔드 폴더>

# 터미널 2) 백엔드 폴더에서 uvicorn 실행 → 로그를 파이프로 연결
cd <백엔드 폴더>
uvicorn main:app --host 127.0.0.1 --port 8000 2>&1 | python <이 저장소 경로>/devtools/live_errors.py --pipe --root .
```

- `--root`는 **uvicorn을 실행한 폴더**(트레이스백의 파일 경로가 있는 곳)로 지정합니다. 그래야 지도 카드와 연결됩니다.
- 스튜디오로 보내는 이벤트는 ERROR / CRIT / SEC(보안 경고)입니다. 422 같은 WARN은 터미널에만 표시합니다.
- 옵션: `--threshold 4 --window 60`(같은 IP에서 60초 안에 401이 4번 이상이면 보안 경고), `--studio http://127.0.0.1:8765`
- 연결만 시험하려면 스튜디오를 켠 상태에서 `python devtools/live_errors.py --test-notify`

### 🧹 `logclean` — 로그 정제기 (`--pipe`의 일부, 단독 실행도 가능)

`devtools/logclean.py`는 FastAPI·Uvicorn·SQLAlchemy·Alembic·Nginx·Docker·SSH 로그에서 **노이즈를 걷어내고, 비밀값을 가리고, 원인 진단을 붙여** 보여 줍니다. 표준 라이브러리만 씁니다.

```bash
python devtools/logclean.py --demo                      # 예시 로그로 체험
python devtools/logclean.py error.log                   # 파일 분석
uvicorn main:app 2>&1 | python devtools/logclean.py     # 실시간 파이프
python devtools/logclean.py --clip                      # 클립보드 내용 분석
python devtools/logclean.py error.log --json            # JSON 줄(JSONL)로 출력
python devtools/logclean.py error.log --mask-email      # 이메일도 가리기
python devtools/logclean.py -s --threshold 5 --window 30   # 30초 안에 401/404가 5번이면 경고 (파이프 입력 요약)
```

| 하는 일 | 예 |
|---|---|
| 노이즈 제거 | 200 OK 접근 로그, uvicorn 시작 문구, 라이브러리 프레임(`site-packages`) 숨김 |
| 트레이스백 요약 | 내 코드의 마지막 위치(파일:줄 함수) + 코드 한 줄, 연쇄 예외는 "원인 예외"로 합침 |
| 비밀값 마스킹 | DB URI 비밀번호, `Authorization`, `Cookie`, `X-API-Key`, JWT, `?token=`·`password=` |
| 원인 진단 | 422(Pydantic), 401/403/404/5xx, `no such column`(alembic upgrade 필요) 등 |
| 보안 경고 | 시간창(기본 60초) 안의 401/404 급증, `.env`·`.git` 스캔, SSH 로그인 실패 |

![logclean --demo 실행 화면](docs/assets/shot-logclean-demo.png)

---

## 🔒 보안 노트

이 도구는 **내 컴퓨터에서만 쓰는 로컬 도구**입니다. 인터넷에 공개하는 용도가 아닙니다.

| 보호 | 내용 |
|---|---|
| 🏠 로컬 전용 | 서버는 항상 `127.0.0.1`에만 열립니다(외부 접속 불가). `--reload` 없이 실행하고 `X-Forwarded-*` 헤더를 믿지 않습니다. |
| 🪪 Host 검사 | Host 헤더가 `127.0.0.1` / `localhost` / `[::1]` + **이 서버 포트**가 아니면 403 (DNS 리바인딩 차단). `/docs`도 포함됩니다. |
| ✉️ JSON 전용 POST | `application/json`이 아닌 POST는 415, 본문이 2MB를 넘으면 400, 길이 정보가 없으면 411 |
| 📂 경로 탈출 차단 | 프로젝트 폴더 밖 파일 읽기 차단(403), `/static/`은 `css`·`js` 폴더의 허용 확장자(`.js` `.css` `.svg` `.png`)만 제공 |
| 🧪 샌드박스 | `127.0.0.1` / `localhost` / `::1` 로만 요청, 리다이렉트를 따라가지 않음, 스튜디오 자신의 포트는 호출 불가 |
| 🙈 마스킹 | 코드·`.env`의 비밀값, DB 접속 주소의 비밀번호는 `[MASKED]`로 표시. 샌드박스가 보여 주는 curl 명령의 `Authorization` 등도 가립니다. |

---

## 🗂️ 폴더 구조

```text
fastapi-structure-analyzer/
├── README.md · README.en.md          # 소개 (한국어 / English)
├── LICENSE                           # MIT
├── requirements.txt                  # fastapi, uvicorn
├── requirements-dev.txt              # + httpx (테스트용)
├── docs/                             # 📚 상세 문서
│   ├── architecture.md · features.md · learning-log.md
│   └── assets/                       # GIF · 스크린샷
├── devtools/                         # 🧠 분석기 본체
│   ├── run_studio.py                 # ▶ 실행 진입점 (FastAPI 기본, --legacy)
│   ├── studio_api/                   # 🆕 FastAPI 서버
│   │   ├── app.py · deps.py · schemas.py · security.py
│   │   └── routers/                  # 기능별 APIRouter 8개
│   ├── studio_legacy.py              # 표준 라이브러리 http.server 버전 (--legacy)
│   ├── codemap.py · codemap_xray.py  # 지도 · 파일 트리 · 함수 해부실
│   ├── audit_engine.py · auth_matrix.py · contract_engine.py · trace_engine.py
│   ├── alembic_tracker.py · db_diff.py · outbound_coverage.py · sandbox_proxy.py
│   ├── live_errors.py · logclean.py  # 🔴 실시간 에러 점멸 · 🧹 로그 정제기
│   ├── studio_ui.py · frontend_loader.py · local_guard.py · project_root.py
│   └── frontend/                     # 🎨 index.html · css/ · js/
├── samples/mini-library/             # 학습용 샘플 FastAPI 백엔드 (비밀값은 모두 FAKE)
├── tests/                            # unittest + fixtures/tricky_project
└── FEATURES.md · CHANGELOG.md · SPLIT_PLAN.md   # 기능 목록 / 변경 기록 / 분리 계획
```

---

## 🧪 테스트

```bash
pip install -r requirements-dev.txt                 # TestClient용 httpx 포함
python -m unittest discover -s tests
```

FastAPI가 설치된 환경에서는 134개가 통과합니다. FastAPI 없이(표준 라이브러리만) 실행하면 FastAPI 전용 테스트를 건너뛰고 나머지가 통과합니다. 서버 테스트는 `--legacy` 서버와 FastAPI 서버 양쪽에 같은 검사를 돌립니다.

---

## 📚 문서

| 문서 | 내용 |
|---|---|
| 🏗️ [docs/architecture.md](docs/architecture.md) | 화면 → API → 엔진 흐름, 폴더별 역할, FastAPI 라우터 지도, 보안 장치 |
| 🧰 [docs/features.md](docs/features.md) | 전체 기능과 화면별 사용법 |
| 📓 [docs/learning-log.md](docs/learning-log.md) | 만든 이유와 FastAPI 개념을 이 프로젝트 코드에 연결한 학습 기록 |
| 📋 [FEATURES.md](FEATURES.md) · [CHANGELOG.md](CHANGELOG.md) · [SPLIT_PLAN.md](SPLIT_PLAN.md) | 기능별 모듈·API·상태 표 / 변경 기록 / 분리 계획 |

---

## 🛠️ 만든 과정

기획, 기능 설계, 검증 방향은 제가 직접 정했고, 버그 수정과 리팩터링은 AI 도구와 함께 진행했습니다.

---

## 📄 라이선스

[MIT License](LICENSE) © 2026 Weo0o0
