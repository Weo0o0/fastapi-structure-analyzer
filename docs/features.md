# 🧰 기능 상세 (Features)

> 📌 이 문서는 **초안**입니다. 기능 번호(#)는 [FEATURES.md](../FEATURES.md)와 같습니다. FEATURES.md에는 기능별 모듈·함수·상태(✅🔧⚠️)가 더 자세히 있습니다.
> 화면은 모두 **샘플 백엔드(`samples/mini-library`)** 를 분석한 모습입니다. 화면의 글자는 한국어입니다.

[← README로 돌아가기](../README.md) · [구조 설명](architecture.md) · [학습 기록](learning-log.md)

## 📑 목차

1. [🖥️ 화면 구성 한눈에 보기](#f0)
2. [🧱 기본 화면 — 지도](#f1)
3. [📁 파일·코드 이해](#f2)
4. [🛡️ 심층 분석](#f3)
5. [⚡ 실전 도구](#f4)
6. [🖥️ 공통·기반](#f5)
7. [💡 처음 쓰는 분께 추천하는 순서](#f6)

<a id="f0"></a>

## 🖥️ 화면 구성 한눈에 보기

```mermaid
flowchart TB
    subgraph TOP["🔝 상단 도구 모음"]
        direction LR
        T1["트리"] --- T2["레인 지도 / 자유 캔버스 / DB ERD"] --- T3["API 경로 추적"] --- T4["함수 해부실"] --- T5["더 보기<br/>(API 심층 · 진단 · API 테스트 · DB 이력 · 에러 · 원리 도감 · 기준점 · 변경만)"] --- T6["검색"]
    end
    subgraph MID["🗺️ 가운데: 지도"]
        direction LR
        L1["1. 서버 진입·설정"] --> L2["2. API 입구"] --> L3["3. 스키마"] --> L4["4. 핵심 로직"] --> L5["5. DB"]
    end
    SIDE["📁 왼쪽: 파일 트리"] --- MID
    MID --- DRW["🧩 오른쪽: 파일 상세 패널<br/>(카드를 누르면 열림)"]
    MID --- DOCK["⚡ 아래: API 경로 추적 바"]
    TOP --> MID
```

---

<a id="f1"></a>

## 🧱 기본 화면 — 지도

![레인 지도(트리 열림)](assets/shot-lanes-tree.png)

### #1 🧱 레인 지도
**하는 일:** 파일을 5개 레인(① 서버 진입·설정 ② API 입구(라우터) ③ 입출력 검사표(스키마) ④ 핵심 로직·보조 ⑤ DB 테이블·연결)으로 나누고 import·호출 연결선을 그립니다.
**사용법**
1. 상단의 **레인 지도**가 기본 화면입니다.
2. 카드를 누르면 오른쪽에 **파일 상세 패널**이 열립니다(#9). 패널 왼쪽 가장자리를 끌어서 너비를 늘릴 수 있습니다(360px부터 화면의 60%, 최대 900px). 더블클릭하면 기본 너비로 돌아갑니다.
3. `빈 __init__ 숨김` 체크로 내용 없는 `__init__.py` 카드를 숨기거나 보입니다.

![레인 지도 데모](assets/demo-1-lanes-map.gif)

### #2 🌌 자유 캔버스
**하는 일:** 카드를 마음대로 끌어 배치합니다. 위치는 **브라우저(localStorage)** 에 저장됩니다.
**사용법:** 상단 **자유 캔버스** → 카드를 드래그 → `＋ 확대` `－ 축소` `화면 맞춤` `자동 정렬` 버튼으로 시점 조절.

![자유 캔버스](assets/shot-canvas.png)

### #3 🗄️ DB ERD
**하는 일:** 모델의 테이블·컬럼·PK/FK·관계선을 보여 줍니다.
**사용법:** 상단 **DB ERD** → 확대/축소/자동 정렬은 캔버스와 같습니다.

![DB ERD](assets/shot-erd.png)

### #4 🟢 실시간 감지
**하는 일:** 파일 지문(경로·수정시각·크기)을 **2초마다** 비교해서, 코드가 바뀌면 지도를 다시 불러옵니다. 상단의 `● 실시간` 배지가 이 기능입니다. (`GET /api/status`)

### #5 📸 기준점 / 🔥 변경만
**하는 일:** 수업 전 코드 상태를 기준점으로 저장하고, 그 뒤 **추가·수정된 파일만** 강조합니다.
**사용법:** 상단 **더 보기 → 기준점**(저장) → 코드 수정 → **더 보기 → 변경만**(강조 켜기/끄기).

### #6 🔍 파일·API·모델 검색
**사용법:** 상단 검색창에 이름을 입력하면 카드가 걸러집니다.

### #7 ⚡ API 경로 추적
**하는 일:** 엔드포인트 1개를 고르면 `main → 라우터 → 스키마 → 로직 → 모델` 순서로 경로가 애니메이션으로 켜집니다.
**사용법**
1. 상단 **API 경로 추적** 드롭다운에서 API 선택(예: `[POST] /books`).
2. 아래 추적 바의 단계 카드를 누르면 그 파일이 오른쪽 패널에 열립니다.
3. **▶ 다시 재생** / **✕ 종료**.

![API 경로 추적](assets/shot-trace.png)

---

<a id="f2"></a>

## 📁 파일·코드 이해

### #8 📁 파일 트리
**하는 일:** 프로젝트 폴더 트리와 텍스트 파일 미리보기(`.env` 값은 마스킹).
**사용법:** 상단 **트리** 버튼 또는 `Ctrl+B`(macOS는 `Cmd+B`) → 파일명 필터, `＋`/`－`로 모두 펼치기/접기 → 파일 클릭. (`GET /api/tree`, `GET /api/textfile`)

### #9 📄 파일 상세 패널
**하는 일:** 파이썬 파일을 **기능·연결 / 코드·주석 / 원리·의도** 3개 탭으로 보여 줍니다.
**사용법:** 지도의 카드나 트리의 `.py` 파일을 클릭.

![파일 상세 — 코드·주석](assets/shot-file-drawer.png)
![파일 상세 — 원리·의도](assets/shot-file-principle.png)

### #10 💬 줄별 한글 힌트
**하는 일:** 코드 줄마다 초보자용 설명을 붙입니다.
**사용법:** 파일 상세 패널의 **코드·주석** 탭에서 **초보자 주석**을 켭니다. 처음 열면 **꺼져 있고**, 켜면 그 선택이 기억됩니다. (`GET /api/file`)

### #11 📖 원리 도감
**하는 일:** 타입 힌트·`async`·데코레이터·상속 등 6대 원리를 **내 프로젝트의 실제 코드 예시**와 연결해 설명합니다.
**사용법:** 상단 **더 보기 → 원리 도감** (`Esc`로 닫기).

![원리 도감](assets/shot-glossary.png)

### #12 🔬 함수 해부실
**하는 일:** 함수 1개를 5개 탭으로 분해합니다.

| 탭 | 보여 주는 것 |
|---|---|
| ① 순서도 | 함수 안의 흐름을 세로 타임라인으로 (왼쪽 점과 줄 번호) |
| ② 변수 변신 시뮬레이터 | 줄을 따라가며 변수 값이 어떻게 변하는지 |
| ③ 복잡한 한 줄 해부 | 길고 복잡한 한 줄을 조각내서 설명 |
| ④ ORM ➔ SQL 번역 | `db.query(...)` 같은 코드가 만드는 SQL |
| ⑤ 호출 릴레이 뷰 | 이 함수가 부르는 다른 함수 |

**사용법:** 상단의 주요 버튼 **함수 해부실** → 위쪽 드롭다운에서 함수 선택 (`Esc`로 닫기, **원본 코드로**로 해당 줄 이동). (`GET /api/xray_list`, `GET /api/xray`)

![함수 해부실 — 순서도](assets/shot-xray-flow.png)
![함수 해부실 — ORM→SQL](assets/shot-xray-sql.png)

### #13 🎯 추적 집중 모드
**하는 일:** 한 API가 **실제로 쓰는** 함수·스키마·모델·변수만 단계별 카드(바통 터치)로 보여 줍니다.
**사용법:** #7처럼 API를 고른 뒤, 추적 바의 단계 카드를 누르면 오른쪽 패널에 `⚡ 추적 집중` 표시와 함께 해당 단계 내용만 나옵니다. (`GET /api/trace_detail`)

---

<a id="f3"></a>

## 🛡️ 심층 분석

### #14 🛡️ 보안·설계·N+1 진단 ⭐
**하는 일:** 시크릿 하드코딩, 약한 기본값, SQL 문자열 결합, `eval`/`pickle`/`shell=True`, CORS, `response_model` 누락, 페이지네이션, N+1, 세션 누수를 찾아 **점수·등급**으로 보여 줍니다. 각 항목에 코드 조각, ⚠️ 위험/원인, ✅ 해결 방법이 붙습니다.
**사용법**
1. 상단 **더 보기 → 진단** (`Esc`로 닫기, **↻ 다시 스캔**).
2. `전체 / 🔒 보안 / 📐 설계 / 🐢 DB·N+1` 버튼으로 걸러 봅니다.
3. 항목 오른쪽의 `파일:줄 →` 링크를 누르면 그 코드로 이동합니다.

![보안 진단](assets/shot-audit.png)

> 샘플 `mini-library`는 진단 기능을 보여 주려고 일부러 나쁜 코드를 넣어 둔 앱이라 점수가 낮게 나옵니다.

### #15 ~ #18 🔐 API심층 (탭 4개)
상단 **더 보기 → API 심층** 에 탭 4개가 들어 있습니다 (`Esc`로 닫기, **↻ 새로고침**).

| # | 탭 | 하는 일 | 화면 |
|---|---|---|---|
| 15 | ① 🔐 인증·인가 매트릭스 | API별 공개 / 401 / 403 등급, **인증 없는 쓰기 API** 경고. `테스트`·`🔑 로그인 토큰 발급` 버튼으로 샌드박스(#20)를 바로 엽니다. | ![인증·인가](assets/shot-auth-matrix.png) |
| 16 | ②③ 📜 미들웨어 & API 계약서 | 요청 파이프라인(미들웨어·예외 처리기) + API별 입력·응답·상태코드 | ![계약서](assets/shot-contracts.png) |
| 17 | ④ 🗄️ 실시간 DB & SQL | 프로젝트 안 SQLite 테이블·행 미리보기(민감 컬럼 마스킹), `logs/`의 SQL | ![실시간 DB](assets/shot-db-live.png) |
| 18 | ⑤ 🌐 외부·업로드·테스트 | 외부 HTTP 호출, BackgroundTasks, 업로드 처리, 테스트 커버리지 *(커버리지는 테스트 코드 안 URL 문자열을 맞춰 보는 추정치입니다)* | ![외부·테스트](assets/shot-outbound.png) |

### #19 🕰️ DB 이력 (Alembic)
**하는 일:** 마이그레이션 리비전 타임라인과, 모델과 마이그레이션이 어긋난 부분(drift)을 보여 줍니다. Alembic을 쓰지 않는 프로젝트면 초기화 안내가 나옵니다.
**사용법:** 상단 **더 보기 → DB 이력** (**↻ 다시 스캔**).

![Alembic 이력](assets/shot-alembic.png)

---

<a id="f4"></a>

## ⚡ 실전 도구

### #20 ⚡ API 테스트 샌드박스
**하는 일:** 샘플 요청을 자동으로 만들고, **내 로컬 백엔드**를 호출합니다. 로그인 응답의 JWT를 자동으로 저장해 다음 요청에 넣어 주고, 요청 전/후 SQLite 행 변화(INSERT/UPDATE/DELETE)를 비교합니다. curl 명령도 복사할 수 있습니다.
**사용법**
1. 샘플 백엔드를 먼저 띄웁니다: `cd samples/mini-library && uvicorn main:app --host 127.0.0.1 --port 8000` (스튜디오와 **다른 포트**여야 합니다).
2. 상단 **더 보기 → API 테스트** → 위쪽 드롭다운에서 API 선택 (예: `[POST] /auth/token`) → **요청 전송**. 토큰이 자동 저장됩니다.
3. `[POST] /books`를 고르고 본문을 확인한 뒤 **요청 전송 (+ DB 변화 감지)**. 기본 본문의 `isbn`(`978-89-76543-21-0`)은 샘플 DB의 기존 책과 겹치지 않아 첫 요청은 `201 Created`가 됩니다.

![API 테스트 샌드박스](assets/shot-sandbox.png)

> ℹ️ 같은 `isbn`으로 한 번 더 보내면 UNIQUE 제약 때문에 실패할 수 있습니다. 요청을 보내면 `samples/mini-library/library.db`가 실제로 바뀌므로, 되돌리려면 `git checkout -- samples/mini-library/library.db` 하세요.

보호 장치: `127.0.0.1` / `localhost` / `::1`만 호출 · 리다이렉트를 따라가지 않음 · 스튜디오 자신의 포트 호출 불가 · 요청 시간 제한 8초 · `Authorization` 등은 `[MASKED]`로 표시. (`GET /api/sandbox/spec`, `POST /api/sandbox/run`)

### #21 🔴 실시간 에러 점멸 ⭐
**하는 일:** 서버 로그의 에러를 받아, 해당 **파일 카드를 빨갛게 깜빡이게** 합니다. 상단 **더 보기** 안의 **에러 N**이 바뀌고, 눌러서 에러 목록과 원인 진단을 볼 수 있습니다.
**사용법:** 서버 로그를 `live_errors.py --pipe`로 연결합니다(README의 [`--pipe` 섹션](../README.md#pipe) 참고).

```bash
# 터미널 1) 스튜디오          python devtools/run_studio.py
# 터미널 2) 샘플 백엔드 폴더에서
cd samples/mini-library
uvicorn main:app --host 127.0.0.1 --port 8000 2>&1 | python ../../devtools/live_errors.py --pipe --root .
# 터미널 3) 일부러 에러 내기 (0으로 나누기 → 500)
curl "http://127.0.0.1:8000/books/debug?expr=1/0"
```

![에러 점멸](assets/shot-pipe-blink.png)
![에러 목록](assets/shot-live-errors.png)

- 점멸은 해소되지 않은 에러가 **5분 안**일 때 유지되고, 목록에서 **해소**할 수 있습니다.
- 연결 없이 점멸만 시험하려면 에러 목록 창의 **점멸 테스트** 버튼 또는 `python devtools/live_errors.py --test-notify`.
- 에러 목록은 서버 메모리에만 있어 스튜디오를 끄면 사라집니다.

![--pipe 데모](assets/demo-3-pipe-live-blink.gif)

### #21-1 🧹 `logclean` 로그 정제기
**하는 일:** 노이즈 제거 · 트레이스백 요약 · 비밀값 마스킹 · 원인 진단 · 시간창 보안 경고. `--pipe`의 일부이면서 단독으로도 쓸 수 있습니다.

```bash
python devtools/logclean.py --demo                      # 예시 로그로 체험
python devtools/logclean.py error.log                   # 파일 분석
uvicorn main:app 2>&1 | python devtools/logclean.py     # 실시간 파이프
python devtools/logclean.py --clip                      # 클립보드 분석 (macOS pbpaste / Windows Get-Clipboard / Linux wl-paste·xclip·xsel)
python devtools/logclean.py error.log --json            # JSON 줄(JSONL) 출력
python devtools/logclean.py error.log --mask-email      # 이메일도 가리기
python devtools/logclean.py -s --threshold 5 --window 30   # 30초 안에 401/404가 5번이면 경고 (파이프 입력 요약)
```

| 옵션 | 뜻 |
|---|---|
| `-s`, `--summary` | 파이프 입력을 실시간 출력 대신 **전체 요약**으로 |
| `-c`, `--clip` | 클립보드 내용 1회 분석 |
| `-a`, `--all` | 실시간 모드에서 정상 200 OK도 간략히 표시 |
| `--threshold N` | 401/404/SSH 급증 경고 기준 횟수 (기본 4) |
| `--window 초` | 경고 시간창 (기본 60) |
| `--json` | 사람용 출력 대신 JSON 줄 |
| `--mask-email` | 이메일 주소도 마스킹 |
| `--no-color` | ANSI 색 끄기 (파일 저장용) |
| `--demo` | 내장 샘플 로그로 즉시 체험 |

![logclean --demo](assets/shot-logclean-demo.png)

---

<a id="f5"></a>

## 🖥️ 공통·기반

### #22 🔒 시크릿 마스킹
코드의 `password`/`secret`/`token` 값, DB URI 비밀번호, `.env` 값을 `[MASKED]`로 가립니다. 파일 상세·파일 트리 미리보기·샌드박스·logclean에 적용됩니다.

### #23 📁 프로젝트 루트 자동 감지
어디서 실행해도 실제 백엔드 루트를 찾습니다. 저장소만 받아 **인자 없이** 실행하면 샘플(`samples/mini-library`)을 엽니다. 반대로 `devtools/` 폴더를 내 백엔드 프로젝트 안에 넣어 쓰는 경우(상위 폴더에 `app/` 또는 `main.py`가 있음)에는 그 상위 폴더를 분석합니다.

### #24 🖥️ 통합 서버
- 기본: 127.0.0.1 전용 **FastAPI + uvicorn**. `python devtools/run_studio.py [폴더] [-p 포트] [--no-browser]`
- `--legacy`: 표준 라이브러리 `http.server` 서버. 설치 없이 실행.
- FastAPI 모드의 `/docs`(Swagger UI)와 `/openapi.json`.
- 보호 장치(Host 403 · JSON 전용 POST 415 · 잘못된 값 422 · `/static` 안전 제공)는 [구조 설명](architecture.md#s5)을 참고하세요.

![Swagger UI](assets/shot-swagger-docs.png)

### #25 🧾 터미널 요약 / 단독 실행
```bash
python devtools/codemap.py samples/mini-library --cli                 # 터미널 텍스트 요약
python devtools/codemap.py samples/mini-library -p 8766 --no-browser  # 지도 단계만 있는 단독 서버
python devtools/codemap_xray.py samples/mini-library -p 8767 --no-browser   # + 파일 트리·함수 해부실
```
단독 서버는 읽기 전용(GET만)이며 Host+포트 검사가 같이 적용됩니다.

![단독 서버(지도 단계)](assets/shot-standalone-codemap.png)

---

<a id="f6"></a>

## 💡 처음 쓰는 분께 추천하는 순서

```mermaid
flowchart LR
    A["1️⃣ 🧱 레인 지도<br/>전체 모양 보기"] --> B["2️⃣ ⚡ API 경로 추적<br/>요청이 지나가는 길"]
    B --> C["3️⃣ 💡 코드·주석 탭<br/>줄별 한글 힌트"]
    C --> D["4️⃣ 함수 해부실<br/>함수 속 흐름·SQL"]
    D --> E["5️⃣ 🛡️ 진단<br/>고칠 점 찾기"]
    E --> F["6️⃣ 🔴 --pipe<br/>실제 에러를 지도에서 보기"]
```

> 📝 **TODO(작성자 확인):** 위 추천 순서는 초안 작성자가 정한 것입니다. 수업에서 실제로 쓰는 순서가 있으면 알려 주세요.
