## 2026-12-30 — 종합 보고서 출력 형식 개편

- 종합 보고서를 0~6절 구조로 개편해 같은 문제 종류끼리 묶어 보여 줍니다. 한눈에 보기, 먼저 고칠 3가지, 문제가 몰린 API, 출처별 분석 현황, 묶음별 조치 방법·확인 방법(일반 안내), 기준과 한계를 화면과 Markdown에 동일하게 출력합니다.
- 분석 일시와 출력 일시를 KST로 기록하고, Markdown 내려받기 시 재분석 없이 출력 일시만 갱신합니다. 커밋을 확인하지 못할 때 이유를 함께 표시합니다.
- `python -m unittest discover -s tests`로 테스트 647개 통과

## 2026-12-29 — 지도 연결선 종류 구분과 범례

- 스튜디오의 레인 지도와 자유 캔버스에서 연결선 7종을 색과 선 모양으로 구분합니다. 범례에서 종류별 개수를 확인하고 선을 켜거나 끌 수 있습니다. 처음에는 일반 `import`만 숨기며, 브라우저에 프로젝트별 설정을 저장합니다.
- `python -m unittest discover -s tests`로 테스트 630개 통과

## 2026-12-29 — 종합 보고서와 Markdown 내려받기

- 스튜디오의 더 보기 → 종합 보고서에서 진단과 API 심층 분석 결과를 지금 문제, 잠재적 문제, 허점으로 나눠 위험 이유와 함께 보여 줍니다. 파일·폴더 제외를 반영한 화면 내용을 Markdown으로 내려받을 수 있습니다.
- `python -m unittest discover -s tests`로 테스트 618개 통과

## 2026-12-28 — 파일·폴더 분석 제외와 복원

- 스튜디오에서 파일·폴더를 제외하면 구조 지도, 파일 트리, 보안 진단과 안전 점수에 반영됩니다. 제외한 항목은 개별 또는 전체 복원할 수 있습니다.
- `python -m unittest discover -s tests`로 테스트 592개 통과

## 2026-12-27 — 선택적 프론트엔드 폴더 스캔과 라우터 연결

- 스튜디오에 선택적 프론트엔드 폴더 경로(`--frontend`, 화면 입력·해제)를 추가해 React(`.js`/`.jsx`/`.ts`/`.tsx`)와 단일 HTML·Vanilla JS의 `fetch`·`axios` 호출을 정규화하고 FastAPI 라우터와 연결합니다. 레인 지도 왼쪽에 프론트 파일 영역과 연결선을 표시하며, 미연결 호출과 프론트 보안 위험 3종은 백엔드 안전 점수와 분리된 목록으로 보여 줍니다.
- 경로가 비어 있으면 기존 지도·진단·안전 점수는 그대로이고 FastAPI 서버와 `--legacy` 서버가 같은 응답을 줍니다.
- 테스트: `python -m unittest discover -s tests` (575개)

## 2026-12-20 — 스튜디오 용어 툴팁 토글 추가

- 스튜디오 상단에 「? 용어 툴팁」 ON/OFF 토글을 추가했습니다. 기본값은 OFF이며, 상태는 브라우저 `localStorage`(`codemap_glossary_tooltip`)에 저장됩니다.
- 토글을 켜면 화면 용어(보안·구조·진단)와 코드 영역 FastAPI·Python 토큰에 짧은 뜻과 한 줄 포인트 말풍선을 표시합니다. 끄면 표시 요소를 원래 텍스트로 되돌립니다.
- 테스트: `python -m unittest discover -s tests` (551개)

## 2026-12-16 — 함수 해부실 「코드 강의 (참조 추적)」 통합 탭 추가

- 함수 해부실 모달의 기존 「실행 순서」와 「값이 바뀌는 과정」 두 탭을 **「코드 강의 (참조 추적)」** 하나의 기본 탭으로 통합했습니다(5탭 → 4탭: 코드 강의 (참조 추적) · 한 줄씩 읽기 · DB 질문으로 번역 · 이 함수가 부르는 함수).
- 좌측 전체 파일 코드 창에 실행 줄 강조·참조 위치 강조·노란 곡선 점선 화살표 SVG(`prefers-reduced-motion` 존중)를 표시하고, 우측 강의 보드에 자동 재생 컨트롤·호출 스택·강사 해설·단계 바로가기·참조 흐름 사슬·실시간 메모리 상자(읽기/저장 구분)를 2단 분할로 배치했습니다.
- 분석 대상 코드를 import/실행하지 않고 읽기 전용 AST 정적 분석만으로 같은 프로젝트 내 다른 `.py` 파일의 `BaseModel`(상속 필드 포함), `Annotated` 별칭, `Depends` 함수(`yield` 포함)·클래스(`__init__`)까지 추적해 원본 파일:줄과 현재 파일의 `import` 줄 화살표를 함께 연결합니다.
- `/api/xray` 응답은 기존 최상위 키(`meta`, `source_lines`, `flowchart`, `simulation`, `oneliners`, `sql_translations`, `call_relay`)를 모두 유지한 채 `lecture` 필드를 추가해 FastAPI 서버와 `--legacy` 서버가 동일한 JSON을 반환합니다.
- 테스트: `python -m unittest discover -s tests` (534개)

## 2026-12-15 — 실시간 경보 피드·로그 수준 스파크라인 추가

- 스튜디오 메인 화면 우측 하단에 접이식 실시간 경보 피드 패널을 추가했습니다. 기존 `/api/live_errors`와 `/api/live_errors/logs`(seq 증분 조회)만 사용해 최근 CRITICAL/ERROR/WARNING 경보를 최신 순으로 쌓고, 클릭 시 해당 파일 카드로 이동·강조합니다.
- 최근 구간의 ERROR/WARNING/INFO 건수 추이를 순수 SVG 스파크라인으로 표시하며, 경보가 없을 때는 「경보 없음」 상태를 보여 줍니다. 새 백엔드 API·의존성은 추가하지 않았습니다.
- 테스트: `python -m unittest discover -s tests` (527개)

## 2026-12-15 — 메인 상단 프로젝트 건강·보안 계기판 스트립 추가

- 스튜디오 메인 화면 상단 요약 바 아래에 안전 점수 미니 도넛·심각도 스택 바·인증 경고·테스트 커버리지·DB 이력 상태를 한눈에 보고 클릭으로 해당 모달/탭으로 바로 이동하는 계기판 스트립을 추가했습니다(기존 `/api/audit`·`/api/auth_matrix`·`/api/test_map`·`/api/alembic`만 비동기 조회).
- 테스트: `python -m unittest discover -s tests` (520개)

## 2026-12-11 — 정확도 수정: 오탐 제거·인증 근거 판정·명령 실행 누락·경보 IP 분리·규칙 실패·점수 설명

- SEC-004는 내장 `eval`·`exec`(`builtins.` 포함)만 잡고 `session.exec`·`engine.eval` 같은 속성 호출은 잡지 않습니다. 테스트 파일(`tests/`·`test_*.py`·`*_test.py`·`conftest.py`)에서는 SEC-002·003·004·005·006을 만들지 않습니다.
- 인증 표는 근거(본문 401, 보안 스키마, `Security(...)`, 하위 의존성)가 있을 때만 「로그인 필수」로 봅니다. 이름만 인증처럼 보이거나 선택 로그인이면 새 수준 「확인 필요」(`UNVERIFIED`)입니다. SEC-014는 근거 있는 로그인 필수 API에만 붙고 제목에 근거를 적습니다.
- `request.json()`·`.form()`·`.query_params` 등 요청에서 꺼낸 값이 `shell=True`·`os.system`에 들어가면 SEC-013 치명, 출처를 모르는 동적 명령은 높음으로 잡습니다.
- 401·404 급증과 민감 경로 스캔, SSH 로그인 실패 경보가 출발지 IP별로 따로 나옵니다. IP가 없는 이벤트의 서명과 `--pipe` 출력은 그대로입니다.
- 규칙이 실행 중 실패하면 응답 `rule_errors`에 기록하고 화면 점수 카드 아래에 안내합니다. 점수 카드는 「N / 100점 · 등급」, 진단 건수·감점, 접히는 「점수 계산 방법」을 보여 줍니다. 점수 계산 방식은 바뀌지 않았습니다.
- 응답에 더해진 키: `rule_errors`, `score_detail`, 인증 표 `summary.unverified`·행의 `level_reason`·`auth_evidence`, 로그 이벤트 `source_ip`. 지우거나 이름을 바꾼 키는 없습니다.
- 점수 변화 이유: fabt(72→84)·rw(67→85)·fsft(0→61)는 위험이 줄어서가 아니라 틀린 진단(속성 호출 오탐, 근거 없는 로그인 필수 전제의 SEC-014)이 사라져서 오릅니다. 인증 없는 fabt API는 공개 쓰기 경고로 남습니다. 명령 실행 재현 앱(74→20)은 놓치던 위험을 찾아서 내려갑니다.
- 테스트: `python -m unittest discover -s tests` (516개)

## 2026-12-10 — 실시간 로그 브리지 보강

- JSON 한 줄 로그를 정제합니다. 요청 줄은 글자 로그와 같은 422·404·500 블록이 되고, JSON 안의 Traceback은 마지막 내 코드 위치가 붙은 Python 오류 하나로 묶입니다. JSON 안의 "Traceback" 글자 때문에 뒤따르는 로그가 사라지던 문제를 고쳤고, 비밀 키 값은 `[MASKED]`로 가립니다.
- `live_errors.py --run "uvicorn app.main:app --port 8000 --reload"`로 브리지가 서버를 직접 실행합니다. 시작 전에 포트 점유(PID·OS별 확인 명령)를 검사하고, 시작 직후 종료되면 종료 시각·코드·마지막 오류와 진단을 보여 줍니다. 리로드는 `[RELOAD]` 안내 한 줄로 보이고, Ctrl+C로 끄면 리로더와 작업 프로세스를 함께 정리합니다.
- 시작 메뉴(정제/전체 보기)와 종료 저장 메뉴를 더했습니다. `--view`, `--save`, `--no-menu`로 건너뛸 수 있고, 저장 결과는 `devtools/live_reports/<시각>/`에 마스킹된 채로 남으며 git에는 올라가지 않습니다. 콘솔이 없으면 메뉴도 저장도 하지 않습니다.
- 실행 위치 실수(devtools 안에서 실행, 모듈 파일 없음), 설치된 `app` 패키지가 내 `app` 폴더를 가로채는 경우, 가상환경 밖 uvicorn을 진단합니다. 대상 코드는 실행하지 않습니다.
- 기존 API 응답과 기존 `--pipe` 글자 로그 출력은 바뀌지 않았습니다. 스튜디오는 실시간 에러 창의 안내 명령 문구만 바뀌었습니다.
- 테스트: `python -m unittest discover -s tests` (471개)

## 2026-12-07 — 탐지 사각지대 점검

- 새 `GET /api/detect_coverage`와 API 심층의 새 탭 「탐지 사각지대」를 더했습니다. API마다 로그 남기기·인증 실패 처리·예외 처리·요청 제한이 코드에 보이는지 정적 AST로 추정해 있음·일부·없음으로 표시하고, 종합 상태(양호·보강 필요·사각지대)와 근거 줄 이동, 읽는 법·용어·한계를 보여 줍니다. 전역 요청 로그는 「일부」로 셉니다.
- 기존 분석 엔진과 API 응답 키, 진단 점수는 바뀌지 않았습니다. 지도에는 표시를 더하지 않았습니다.
- 규칙 도감 이동: 「규칙 보기」를 눌렀을 때 대상 규칙이 검색·분류에 가려진 경우에만 검색·분류를 풀어 줍니다. 진단 목록의 줄 이동은 지도에 카드가 없는 파일도 엽니다.
- 테스트: `python -m unittest discover -s tests` — 414개 실행, 0 실패.

## 2026-12-07 — 지도에 진단 결과 표시

- 지도(레인·자유 캔버스)의 파일 카드와 API 행에 진단 건수를 붙이고, 위험도 높음 이상이 있을 때만 빨간 점을 답니다. 엔드포인트가 있는 카드는 메서드 칩 대신 메서드·경로·「공개」·건수를 한 줄로 보여 줍니다.
- 「진단 보기」를 켜면 항목이 없는 카드와 행의 글자를 흐리게 합니다(행은 항상 보입니다). 건수를 누르면 규칙 ID·위험도·줄 목록이 열리고 「규칙 보기」로 규칙 도감의 해당 규칙을 펼칩니다.
- 기존 `/api/audit`·`/api/auth_matrix` 응답을 프론트에서 묶어 쓰며, 분석 결과 JSON·점수·API는 바뀌지 않았습니다. 스튜디오 화면에만 적용되고 ERD와 지도 단독 화면에는 없습니다.
- 테스트: `python -m unittest discover -s tests` — 381개 실행, 0 실패.

## 2026-12-07 — 화면 정리: 한 가지 스타일과 접기

- 색·간격·글자 크기를 공통 토큰으로 모으고 그라데이션·네온·이모지·원문자와 과한 칩을 걷어 냈습니다. 제목·설명·접기·빈 상태·주의 문구를 공통 모양으로 맞췄습니다.
- 진단·결과표·규칙 도감: 위험도 이름을 치명·높음·중간·낮음으로 쓰고, 긴 칸은 눌러서 펼치며, 규칙 행은 키보드(Enter·Space)로 엽니다. 필터는 접혀 있다가 고르면 열린 채 남습니다.
- API 심층·해부실·트리: 짧은 제목과 쉬운 부제, 해부실 탭 이름 변경(실행 순서 등), 테스트 지도는 이름 목록과 「더 보기」, 「빈 패키지 파일 숨김」, 서랍 연결은 텍스트 목록입니다.
- 지도 카드와 탭은 키보드로 이동·열기가 되고, 지도를 불러오지 못하면 「다시 시도」를 보여 줍니다. 분석 결과와 API 응답은 바뀌지 않았습니다.
- 테스트: `python -m unittest discover -s tests` — 370개 실행, 0 실패.

## 2026-12-06 — 인증·상태 코드·진단·규칙 도감 보완

- 인증 별칭을 풀어 API별 접근 수준을 요약합니다. API 계약서의 상태 코드 항목에서 발생 파일과 줄을 확인할 수 있습니다.
- 진단 오탐을 줄이고 의심 판정의 점수를 절반으로 반영합니다. 결과에 해당 패턴이 괜찮을 수도 있는 이유를 표시합니다.
- 규칙 정본 40개를 기준으로 `GET /api/rules`와 화면의 규칙 도감을 제공합니다.
- 문서 정합성 테스트가 기능 상세의 규칙 ID·분류를 정본과 비교합니다.
- 테스트: `python -m unittest discover -s tests` — 340개 실행, 0 실패.

## 2026-12-06 — 6일차: TOCTOU 진단·결과표·문서 갱신

- 추가: TOC-001/002 경쟁 조건 의심 규칙, 취약·안전 예제, `/api/diagnosis_report` JSON·CSV·Markdown 출력, 진단 결과표 화면.
- 문서: README 한국어·영어, 구조·기능·학습 문서, 4~6일차 기능 목록과 변경 기록을 갱신했습니다.
- 테스트: 5일차 247개에서 57개를 추가해 304개가 통과합니다 (`python -m unittest discover -s tests`).
- 기존 API 응답 키에 변경이 없으며 기존 응답에 키만 추가합니다. 결과표의 잘못된 쿼리값은 FastAPI 422, 레거시 400으로 응답합니다.
- 새 주요 파일: `devtools/audit_rules_race.py`, `devtools/diagnosis_report.py`, `tests/test_audit_race_rules.py`, `tests/test_diagnosis_report.py`, `tests/test_docs_consistency.py`, `samples/vuln-demo/app/routers/race.py`.

## 2026-12-06 — 5일차: KISA형 보안 진단과 취약 샘플

- 추가: KISA형 보안 규칙, 의심/확인됨 판정과 강의 매핑, `samples/vuln-demo` 학습 예제.
- 테스트: 4일차 208개에서 39개를 추가해 247개가 통과했습니다 (`python -m unittest discover -s tests`, 5일차 작업 트리).
- 기존 API 응답 키에 변경이 없으며 기존 응답에 키만 추가합니다.
- 새 주요 파일: `devtools/audit_rules_kisa.py`, `tests/test_audit_kisa_rules.py`, `tests/test_vuln_demo_audit.py`, `samples/vuln-demo/`.

## 2026-12-05 — 4일차: 테스트·환경변수·로그 흐름

- 추가: 테스트 지도, 환경변수 흐름, 로그 수준별 보기와 로깅 설정 분석, `samples/mini-library` 테스트·Docker·Compose·CI·로깅 예제.
- 테스트: 기준 134개에서 74개를 추가해 208개가 통과했습니다 (`python -m unittest discover -s tests`, 4일차 머지 작업 트리).
- 기존 API 응답 키에 변경이 없으며 기존 응답에 키만 추가합니다.
- 새 API: `/api/test_map`, `/api/env_flow`, `/api/log_config`, `/api/live_errors/logs`(GET·POST, 5 operations); 새 주요 파일: `devtools/testmap_engine.py`, `devtools/envflow_engine.py`, `devtools/loglevel_engine.py`와 해당 테스트 파일.
- API 입력 오류는 FastAPI에서 422, 레거시에서 400으로 처리될 수 있습니다.

# 변경 기록 (CHANGELOG)

## 2026-12-05 — 이름 통일, 샘플 ISBN 수정, 화면 정리 반영

- 화면 제목·헤더, 시작 안내 문구, `/docs` 제목을 **FastAPI 구조 분석기**(영문: FastAPI Structure Analyzer)로 통일했습니다. 내부 모듈 이름(`codemap.py` 등)과 localStorage 키는 그대로 둡니다.
- 샌드박스 샘플 `isbn`을 시드 책과 겹치지 않는 `978-89-76543-21-0`으로 바꿔, 샘플 `POST /books`가 그대로 보내도 `201`이 됩니다.
- 문서(README, docs/features, docs/architecture)를 새 화면(상단 **함수 해부실** + **더 보기**, 초보자 주석 기본 OFF, 사이드바 너비 조절, 해부실 타임라인)에 맞춰 고쳤습니다. 스크린샷과 데모 GIF 3종을 다시 찍었습니다.
- 학습 기록 1장에 작성자가 직접 말한 과정 3일차(「계층 분리와 트랜잭션」)의 경험을 보탰습니다.

## 2026-12-04 (4차, v3) — 스튜디오 서버를 FastAPI로 전환 (SPLIT_PLAN 4단계)

분석 엔진(`codemap*.py`, `*_engine.py`, `sandbox_proxy.py` 등)은 그대로 두고 **서버 층만** 바꿨습니다. 단계별로 따로 커밋.
테스트: `python -m unittest discover -s tests` — FastAPI 설치 환경 127개 통과(최신·최소 버전 둘 다), FastAPI 없는 환경 124개 실행·24개 건너뜀(레거시만).

### 1단계 — 기능별 APIRouter (`devtools/studio_api/`)
- `routers/pages.py`(`/`, `/favicon.ico`, `/static/*`), `project.py`, `xray.py`, `glossary.py`, `analysis.py`, `trace.py`, `sandbox.py`, `live_errors.py`.
- 모든 경로·메서드·쿼리 이름·JSON 모양을 예전과 같게 유지 → **화면 JS 수정 0줄**. 레거시와 GET 응답 비교 26/26 동일.

### 2단계 — Pydantic v2 모델 (`studio_api/schemas.py`)
- 요청 본문: `SandboxRunRequest`, `LiveErrorIn`, `LiveErrorClearIn`. 응답: `StatusOut`, `LiveErrorState` 등.
- `line` 같은 숫자 쿼리는 타입으로 검사 → 잘못된 값은 **422** + 한국어 `error` 키(화면이 그대로 표시).

### 3단계 — 보호 장치를 미들웨어로 (`studio_api/security.py` `LocalOnlyGuard`)
- Host+포트 검사(403), POST는 `application/json`만(415), 본문 크기 제한(2MB 초과 400, 길이 없음 411), `/api/` 응답 `no-store`.
- 샌드박스 보호(호스트 허용 목록·리다이렉트 미추적·스튜디오 포트 차단·시크릿 마스킹)는 `sandbox_proxy.py` 그대로.

### 4단계 — `/static` 제공
- 레거시와 같은 `frontend_loader.read_static()` 사용(확장자 허용 목록·점 파일 금지·경로 탈출 차단). 원본 경로(raw path)로 한 번만 해석.
- `redirect_slashes=False` — `/static` 같은 경로가 307로 튀지 않고 404.

### 5단계 — 실행 진입점
- `python devtools/run_studio.py [경로]` → uvicorn을 코드로 실행(127.0.0.1 전용, reload 없음, server 헤더 숨김).
- `--legacy` → 예전 표준 라이브러리 http.server(`devtools/studio_legacy.py`).
- FastAPI가 없으면 한국어 안내(`pip install -r requirements.txt` 또는 `--legacy`) 후 종료코드 2. 포트 사용 중이면 안내 후 1.
- `requirements.txt`(fastapi, uvicorn), `requirements-dev.txt`(+httpx, 테스트용). 최소 버전(fastapi 0.115.0·uvicorn 0.30.0·httpx 0.27.0)으로도 전체 테스트 통과 확인
  (이 과정에서 옛 FastAPI가 `func`라는 함수 인자 이름과 충돌하는 문제를 찾아 `/api/xray`의 인자를 `func_name`(쿼리 이름은 그대로 `func`)으로 바꿈). `/docs`(Swagger UI) 한국어 제목·설명.

### 6단계 — 테스트
- 서버 테스트를 레거시·FastAPI 양쪽에서 실행(`tests/studio_servers.py`). `tests/test_fastapi_server.py` 추가:
  422·415·본문 크기·Host 403(`/docs` 포함)·`/static` 경로 탈출(실제 uvicorn에 원시 요청)·샌드박스 리다이렉트/자기 포트/외부 차단·토큰 마스킹·레거시와 응답 동일성·OpenAPI 목록·진입점.
- 헤드리스 브라우저로 FastAPI 서버의 모든 화면 확인(콘솔 에러 0), 실제 uvicorn → `--pipe` 점멸 재확인.

### 동작이 달라진 점 (FastAPI 모드만, `--legacy`는 예전 그대로)
- `/api/xray?line=abc` → 예전엔 0으로 처리, 이제 422. (화면은 항상 숫자를 보내므로 영향 없음)
- `/api/live_errors` POST: `line`이 정수로 바꿀 수 없는 값이면 422(예전 0), 깨진 JSON은 422(예전 400), JSON 배열 본문은 422(예전 `{}` 취급).
- Content-Length 없는 POST는 411. 없는 경로 404는 JSON `{"detail":"Not Found"}`(예전 HTML 에러 페이지).
- Host 헤더가 아예 없는 요청: uvicorn이 HTTP/1.1 규칙으로 400 (예전 403) — 둘 다 거절.

## 2026-12-04 (3차, v2) — logclean 추가·고도화, 실제 --pipe 검증, 단독 서버 Host 검사, 오탐 축소, JS 분리

단계별로 따로 커밋했습니다. 테스트: `python -m unittest discover -s tests` (95개).

### 1단계 — `devtools/logclean.py` 추가·고도화
- 개인 PC 절대경로(`/Users/...`) 제거, 상대경로 예시로.
- 버그 수정: OOM/CORS가 `room`·`decors` 안에서도 걸리던 부분 문자열 오탐(단어 경계), uvicorn `ERROR:` 줄을 PostgreSQL 에러로 오인,
  API 4xx/5xx 이벤트에 진단 없음, 임계치가 "누적"이라 100초 간격 401도 경고 + 한 번 경고하면 영원히 침묵,
  SQLAlchemy 에러가 다음 로그 줄이 올 때까지 출력 안 됨, import만 해도 stdout 설정을 바꾸던 부작용,
  `\lib\` 폴더면 내 코드도 라이브러리로 숨김, Nginx 크기 `-` 미인식, ExceptionGroup 테두리(`|`, `+-+`)로 프레임 파싱 실패,
  `--threshold 0` 허용, ANSI 색상 코드가 섞이면 파싱 실패.
- 마스킹 강화: Cookie/Set-Cookie, Basic/Token/Digest, X-API-Key류, 서명 없는 JWT(alg=none), `?token=`·`access_token=`·`api_key=` 등, 선택적 이메일(`--mask-email`). 모든 정규식 길이 상한(ReDoS 방지, 10만 자 입력 1초 이내 테스트).
- 진단 강화: FastAPI(`ResponseValidationError`, `RequestValidationError`, python-multipart 누락, ASGI 앱 로드 실패, 포트 사용 중), SQLAlchemy(`PendingRollbackError`, `DetachedInstanceError`, `no such column/table`), Alembic(Multiple heads, Can't locate revision, not up to date), 상태코드별 진단.
- 임계치를 시간창으로(`--window`, 기본 60초), `--json` 출력(JSONL), `--clip`이 Linux(wl-paste/xclip/xsel)·Windows(PowerShell)에서도 동작하고 없으면 안내 후 종료.
- `live_errors.py`: devtools의 logclean을 그대로 사용, 파이프 출력에서는 색상 끔, `--threshold/--window` 전달.

### 2단계 — 실제 uvicorn → `live_errors.py --pipe` 검증 (여기서 찾은 버그 수정)
- `eval()` 같은 `<string>` 프레임이 "내 코드 위치"로 잡히던 문제 → 실제 파일 프레임(`books.py:42 debug_eval`)으로.
- 연쇄 예외(`sqlite3.IntegrityError` → `sqlalchemy.exc.IntegrityError`)가 두 이벤트로 갈라지고 앞쪽은 venv 위치로 표시 → 하나로 합치고 "원인 예외"로 표시.
- 파이프/파일 출력에서 반복 압축 줄이 `\r`로 겹쳐 쓰이던 문제 → 터미널이 아닐 때는 줄바꿈.
- 샘플에 `GET /auth/me`(가짜 토큰이 아니면 401) 추가.

### 3단계 — 단독 서버 Host 검사
- `codemap.py`, `codemap_xray.py` 단독 서버도 Host가 `127.0.0.1/localhost/[::1]:<포트>`가 아니면 403. 스튜디오도 포트까지 검사하도록 강화.
- 공용 `local_guard.py`, 서버 생성 함수 `build_server()`/`build_enhanced_server()` 분리(테스트용). 두 서버 모두 GET 전용(POST 없음).

### 4단계 — 역할 분류·줄 힌트 오탐 축소
- 함정 fixture(`tests/fixtures/tricky_project`): 역할 오분류 10/17 → 0/17, 줄 힌트 오탐 12 → 0 (누락 0 유지).
- 역할: 경로를 단어로 쪼개 정확히 비교, `create_engine` 등은 실제 호출(AST)만, `BaseSettings` 클래스는 스키마가 아니라 설정(CONFIG), 하위 폴더의 FastAPI 없는 `main.py`는 진입점 아님, `test_*.py`/`tests/`/`conftest.py`만 테스트.
- 줄 힌트: tokenize로 문자열·주석을 지운 코드로 판별, 클래스 부모는 AST로 정확히 비교, commit/add/delete 등은 db/session 변수에만, `selectors.select(` 같은 남의 select 제외.
- 실제 코드 비교: 샘플 mini-library 변화 0건, 원본 도구 소스 기준 역할 3건·힌트 34건이 오탐에서 정상으로.

### 5단계 — JS/CSS 파일 분리 (SPLIT_PLAN 1·2단계 완료)
- 인라인 `<script>`/`<style>`을 `frontend/js/{map,xray,studio}.js`, `frontend/css/{map,xray,studio}.css`로.
- 3겹 `str.replace` 조립 삭제 → `frontend/index.html` 한 장에 모든 화면 요소를 적고 `<!-- @tier xray -->…<!-- @end -->`로 단계 표시. 표시가 어긋나면 바로 에러.
- `/static/` 라우트(세 서버 공통): css/js 폴더와 허용 확장자만, 경로 탈출·인코딩 우회·숨김 파일 차단, 올바른 Content-Type + nosniff.
- 조립 결과 비교: 세 단계 모두 마크업 순서 동일, 스크립트 3개·CSS 내용 동일. 헤드리스 크롬으로 모든 화면 확인 — 콘솔 에러 0, 실패 요청 0.
- 단독 서버 `/favicon.ico` 404 → 204.

## 2026-12-04 — 고질점 수정 + 패키징

원본 zip은 그대로 두고 복사본에서 작업했습니다. 모든 수정은 `tests/test_fixes.py`(27개)로 검증합니다.

### 분석 정확도 수정
- **DeclarativeBase를 테이블로 오인** (`codemap.py`): `class Base(DeclarativeBase): pass`처럼 `__tablename__`도 컬럼도 없는 공통 부모(또는 `__abstract__ = True`)는 모델에서 제외.
  → ERD의 빈 `Base` 상자, Alembic drift의 가짜 `base` 테이블이 사라짐. `create_engine`/`sessionmaker`가 있는 파일은 "DB 연결"(DB_CONFIG)로 분류. 해당 줄 힌트도 "공통 부모"로 설명.
- **페이지네이션 오탐** (`audit_engine.py`): 응답이 `list[...]`류이거나, 타입이 없을 때 본문에서 `.all()`/리스트 반환이 보이는 GET만 경고. `/books/debug` 같은 단건 API는 제외.
- **모든 yield를 "세션 대여"로 설명** (`codemap.py`): DB 세션 의존성 함수(get_db 등) 안의 yield만 세션 대여로, 나머지는 "제너레이터"로 설명.
- **로그인 API를 "새 데이터 등록"으로 설명** (`codemap.py`): POST login/token/oauth → "토큰 발급(로그인)", refresh/logout/register도 구분.
- **API 계약서 기본 성공 코드 오표기** (`contract_engine.py`): FastAPI 기본값대로 `status_code` 미지정 시 200. (기존: POST는 201, DELETE는 204로 잘못 표시)

### 보안 수정
- **샌드박스 리다이렉트 추적** (`sandbox_proxy.py`): 3xx를 따라가지 않고 상태코드·Location만 보여줌 → 로컬 서버를 거친 외부 주소 호출(SSRF 우회) 차단.
- **샌드박스가 스튜디오 자신을 호출** (`sandbox_proxy.py`, `run_studio.py`): 스튜디오 포트는 호출 불가.
- **실시간 에러 화면 XSS** (`live_errors.py`): 에러 이벤트의 `file` 값이 화면 onclick 속성에 들어가 스크립트가 실행되던 문제. 프로젝트 안 실제 파일 경로만 인정.
- **CSRF / DNS 리바인딩** (`run_studio.py`): POST는 `Content-Type: application/json`만 허용, Host 헤더는 127.0.0.1/localhost/[::1]만 허용.

### 안정성 수정
- `live_errors`: 줄 번호가 숫자가 아니면(`"abc"`) 서버 스레드가 예외로 죽고 응답이 끊기던 문제 → 0으로 처리.
- `live_errors`: `logclean.py`가 없을 때 이유·찾은 위치·대안(`--test-notify`)을 안내하고 종료코드 2로 종료. 분석 대상 폴더도 탐색, `--root` 옵션 추가(기존에는 항상 devtools 상위 폴더 기준).
- `live_errors`: `lstrip("./")`가 `.env`를 `env`로 바꾸던 문제 수정. `--self-test`가 실제 결과를 검사하도록 수정.
- `sandbox_proxy`: HTTP 에러 응답 연결을 닫아 소켓 누수 방지.
- `run_studio`: 시작 안내 문구가 파이프/백그라운드 실행에서 안 보이던 문제(출력 버퍼링) → 줄 단위 출력 + flush.
- `run_studio`: `/favicon.ico` 404 콘솔 에러 제거(204 응답). 서버 생성 함수 `build_studio_server()` 분리(테스트용).
- `project_root`: 저장소만 받아 인자 없이 실행하면 `samples/mini-library`를 엶.

### 구조·패키징
- 화면 HTML/CSS/JS를 파이썬 문자열에서 `devtools/frontend/*.html, *.css` 파일로 분리(조립 결과 HTML은 분리 전과 바이트 단위로 동일).
- `README.md`, `FEATURES.md`, `SPLIT_PLAN.md`, `requirements.txt`, `.gitignore`, `samples/mini-library`(가짜 비밀값), `tests/` 추가.
- 배포 zip에서 `__pycache__`, `__MACOSX` 제거.
