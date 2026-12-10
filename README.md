<div align="center">

# FastAPI 구조 분석기

FastAPI 프로젝트의 파일·API·호출 관계를 읽기 전용으로 분석하고, 화면에서 구조와 점검 결과를 살펴보는 로컬 학습 도구입니다.

| 한 줄 요약 | 로컬 프로젝트를 실행하지 않고 API 지도, 보안 의심 항목, 테스트·환경·로그 흐름을 보여 줍니다. |
|---|---|

[한국어](README.md) · [English](README.en.md)

![레인 지도 화면](docs/assets/shot-lanes-map.png)

이미지는 4일차 이전 화면입니다.

</div>

## 1. 소개

분석기는 Python AST와 제한된 텍스트 분석으로 FastAPI 프로젝트 구조를 읽습니다. 탐지 결과는 확정 판정이 아니라 사람이 확인할 후보이며, 분석 대상 코드를 import하거나 실행하지 않습니다.

## 2. 빠른 시작

```bash
python -m pip install -r requirements.txt
python devtools/run_studio.py samples/mini-library --no-browser
```

브라우저에서 `http://127.0.0.1:8765`를 엽니다. 기본 FastAPI 서버는 loopback에만 바인딩하며 자동 재시작 옵션을 사용하지 않습니다. 표준 라이브러리 서버는 다음처럼 실행합니다.

```bash
python devtools/run_studio.py samples/mini-library --no-browser --legacy
```

`--legacy`도 `127.0.0.1`에만 바인딩합니다. 샘플 서버를 별도로 공개하지 마세요.

### 문제 해결

| 문제 | 원인과 해결 |
|---|---|
| 패키지 없음(종료 코드 2) | `FastAPI 모드에 필요한 패키지가 없습니다` 안내가 나오면 `python -m pip install -r requirements.txt`를 실행하거나 `--legacy`로 시작합니다. |
| 포트 사용 중 | `포트 {port}를 이미 다른 프로그램이 쓰고 있습니다` 안내가 나오면 `-p`로 다른 포트를 지정합니다. |
| 오프라인에서 `/docs`가 비어 보임 | Swagger UI를 CDN에서 가져오므로 인터넷 연결 후 다시 엽니다. API 자체는 오프라인에서도 동작합니다. |

## 3. 화면 안내

상단에는 프로젝트 구조를 보여 주는 **함수 해부실**과 **더 보기** 메뉴가 있습니다. 메뉴 항목은 API 심층, 진단, API 테스트, DB 이력, 에러, 원리 도감, 기준점, 변경만입니다.

함수 해부실의 탭은 **실행 순서**, **값이 바뀌는 과정**, **한 줄씩 읽기**, **DB 질문으로 번역**, **이 함수가 부르는 함수**입니다. 파일 트리의 **빈 패키지 파일 숨김**은 내용 없는 `__init__.py`를 감춥니다. 지도를 불러오지 못하면 화면에 안내와 **다시 시도** 버튼이 나옵니다.

지도의 파일 카드와 API 행 오른쪽 숫자는 그 파일·API에 걸린 진단 항목 수이고, 빨간 점은 위험도 높음 이상이 있다는 뜻입니다. 숫자를 누르면 규칙 ID와 줄을 볼 수 있고 **규칙 보기**로 규칙 도감에 갑니다. **진단 보기**를 켜면 항목이 없는 카드와 행이 흐려지며, 인증이 필요 없는 API에는 **공개** 표시가 붙습니다.

| 모달·탭 | 제공 항목 |
|---|---|
| API 심층 | 인증·인가 매트릭스 · 미들웨어 & API 계약서 · 실시간 DB & SQL · 외부·업로드·테스트 · 테스트 지도 · 환경변수 흐름 · 탐지 사각지대 |
| 에러 | 에러 · 로그 수준별 · 로깅 설정 |
| 진단 | 진단 결과 · 규칙 도감 · 진단·조치 결과표 |

## 4. 기능 일람

| 기능 | 어디서 | 강의 | 설명 |
|---|---|---|---|
| 프로젝트 지도·ERD·호출 추적 | 함수 해부실 | P23–P28 | 파일·API·모델 연결을 보여 줍니다. |
| 테스트 지도 | API 심층 | P23–P24 | 테스트가 호출하는 API와 미연결 항목을 추정합니다. |
| 환경변수 흐름 | API 심층 | P25–P27 | `.env`, Docker, Compose, CI와 코드의 변수 흐름을 연결합니다. |
| 탐지 사각지대 | API 심층 | P29–P39 | 로그·인증 실패·예외·요청 제한이 코드에 보이는지 API마다 점검합니다. |
| 로그 수준별·로깅 설정 | 에러 모달 | P28 | 로그 이벤트와 정적 로깅 설정을 살펴봅니다. |
| KISA형 보안 진단 | 진단 | P29–P35 | 보안 규칙으로 코드 패턴을 표시합니다. |
| TOCTOU 진단 | 진단 | P36 | 확인 후 변경·추가하는 경쟁 조건 후보를 표시합니다. |
| 인증 요약·상태 코드 위치 | API 심층 | P5·P16–P17 | API별 접근 수준을 한 줄로 보여 주고, 상태 코드가 나온 파일과 줄로 이동합니다. |
| 진단·조치 결과표 | 진단 | P37–P39 | JSON·CSV·Markdown으로 결과를 확인·내보냅니다. |
| 규칙 도감 | 진단 | P23–P39 | 40개 규칙의 설명과 한계를 화면과 `/api/rules`에서 확인합니다. 의심 결과에는 괜찮을 수도 있는 이유가 함께 표시됩니다. |

현재 OpenAPI에는 API 작업(operation) 27개가 있습니다. 전체 경로는 [기능 상세](docs/features.md#api-목록)에 정리되어 있습니다.

## 5. 진단 규칙

각 규칙의 위험도는 탐지 상황에 따라 달라질 수 있습니다. `확인됨`은 코드 사실에 해당하고, 패턴 기반 결과는 `의심`으로 표시합니다.

| 규칙 ID | 이름 | 심각도 | 강의 | 판정 |
|---|---|---|---|---|
| SEC-001, SEC-002 | 하드코딩된 중요정보·약한 기본값 | CRITICAL | P33 | 확인됨 |
| SEC-003 | SQL 삽입 | CRITICAL/HIGH | P30 | 의심 |
| SEC-004 | 위험한 코드·명령 실행 | HIGH | P31 | 의심 |
| SEC-005 | 부적절한 CORS 설정 | HIGH/MEDIUM | — | 확인됨 |
| SEC-006 | 로그에 중요정보 노출 | HIGH | P35 | 의심 |
| SEC-008 | 저장소에 `.env` 노출 | HIGH | P33 | 확인됨 |
| SEC-010 | 경로 조작 | HIGH | P30 | 의심 |
| SEC-011 | 크로스사이트 스크립트(XSS) | HIGH | P31 | 의심 |
| SEC-012 | 위험한 형식 파일 업로드 | HIGH/MEDIUM | P31 | 의심 |
| SEC-013 | 운영체제 명령어 삽입 | CRITICAL/HIGH | P31 | 의심 |
| SEC-014 | 부적절한 인가 | HIGH/LOW | P32 | 의심 |
| SEC-015 | 취약한 암호화·평문 비밀번호 | HIGH/MEDIUM/LOW | P33 | 의심 |
| SEC-016 | 반복된 인증시도 제한 기능 부재 | MEDIUM | P34 | 의심 |
| SEC-017 | 오류 메시지·디버그 정보 노출 | HIGH/MEDIUM | P35 | 의심 |
| SEC-019 | 신뢰할 수 없는 전달 헤더 사용 | MEDIUM | P34 | 의심 |
| TOC-001 | 확인 후 수량 변경 경쟁 조건 | HIGH/MEDIUM | P36 | 의심 |
| TOC-002 | 확인 후 행 추가 경쟁 조건 | HIGH/MEDIUM | P36 | 의심 |
| DES-001 | 응답 스키마 미지정 | HIGH | — | 의심 |
| DES-002 | raw dict/Any 입력 스키마 후보 | MEDIUM | — | 의심 |
| DES-003 | 목록 API 페이지네이션 누락 | LOW | — | 의심 |
| DB-001 | 반복문 내 DB 조회(N+1) | HIGH | — | 의심 |
| DB-002 | 관계 조회 eager loading 권고 | LOW | — | 의심 |
| DB-003 | 트랜잭션 처리 후보 | HIGH | — | 의심 |
| DB-004 | DB 세션 해제 누락 | HIGH | — | 의심 |

환경·로그·테스트 점검은 진단 점수와 별개입니다.

| 규칙 ID | 점검 대상 |
|---|---|
| ENV-001 | 파일에 적힌 비밀값 |
| ENV-002 | 컨테이너 안 localhost 연결 |
| ENV-003 | 코드에서 누락된 환경변수 |
| ENV-004 | 사용되지 않는 설정 변수 후보 |
| ENV-005 | 컨테이너 간 공개 포트 사용 |
| ENV-006 | 컨테이너 서버 주소 설정 |
| ENV-007 | 의존 서비스 준비 확인 누락 |
| LOG-001 | 로깅 설정 없이 로그 사용 |
| LOG-002 | DEBUG 수준 고정 |
| LOG-003 | 라우터·서비스의 print 사용 |
| LOG-004 | 예외 삼킴 |
| LOG-005 | 예외 스택 기록 누락 후보 |
| TST-001 | dependency override 정리 누락 |
| TST-002 | 테스트 응답 검증 누락 |
| TST-003 | 테스트 DB 격리 누락 후보 |

## 6. 진단·조치 결과표 내보내기

진단 모달의 **진단·조치 결과표** 탭에서 범위를 고르고 CSV 또는 Markdown을 내려받거나 Markdown을 복사합니다. CSV에는 Excel 호환을 위한 UTF-8 BOM이 포함되며, 수식처럼 해석될 수 있는 셀은 앞에 작은따옴표를 붙입니다.

```bash
curl 'http://127.0.0.1:8765/api/diagnosis_report'
curl 'http://127.0.0.1:8765/api/diagnosis_report?format=csv&download=1' -o diagnosis.csv
curl 'http://127.0.0.1:8765/api/diagnosis_report?format=md&scope=all&download=1' -o diagnosis.md
```

## 7. 샘플

`mini-library`에는 4일차에 테스트, Dockerfile, Compose, CI와 로깅 구성이 추가되었습니다. `docker-compose.bad-example.yml`에는 분석용으로 일부러 잘못된 설정이 포함됩니다.

> ⚠️ `samples/vuln-demo`는 일부러 취약하게 만든 학습용입니다. **실제 배포 금지**, 외부 공개 금지. 실행 시 `127.0.0.1`에만 바인딩하세요. 함수별 기대 규칙은 [vuln-demo 규칙-함수 표](samples/vuln-demo/README.md)를 참고하세요.

## 8. 보안 설계

스튜디오는 `127.0.0.1` 전용이며 Host 헤더를 검사합니다. POST는 JSON만 받고 본문 크기는 2MB로 제한합니다. 파일 접근은 프로젝트 루트 허용 목록을 따르고, `.env`, YAML, Dockerfile 등에서 읽은 민감값은 마스킹합니다. 분석 대상 코드는 import하거나 실행하지 않습니다.

## 9. 한계와 의심 표기

패턴 기반 결과는 오탐이 있을 수 있어 사람이 코드를 확인해야 합니다. 의심 결과는 점수에 절반 비중으로 반영하며, 결과의 "괜찮을 수도 있는 이유"를 함께 확인할 수 있습니다. 인증 요약은 정적 분석 결과이고, 상태 코드 항목은 발생 위치 파일과 줄을 가리킵니다. 보안 taint 추적은 제한된 한 단계 데이터 흐름만 보며, 환경설정 YAML 분석은 지원하는 부분집합만 처리합니다. 테스트 커버리지와 정적 로그 분석도 추정치입니다. TOCTOU 검사만으로 실제 동시성 동작을 증명하지 않습니다.

## 10. 테스트 실행

루트 테스트는 `unittest`로, 각 샘플 기능 테스트는 `pytest`로 실행합니다. 현재 루트 unittest는 463개입니다.

### 라이브 오류 브리지

지도 점멸까지 보려면 다른 터미널에서 먼저 `python devtools/run_studio.py <백엔드 폴더>`로 스튜디오를 켭니다. 스튜디오가 꺼져 있어도 터미널 정제와 저장은 동작합니다.

`devtools/` 폴더만 내 프로젝트 최상위에 복사한 뒤, **프로젝트 최상위**(app 폴더가 보이는 곳)에서 실행합니다.

Windows (cmd, `.venv` 활성화 후):

```bat
.venv\Scripts\activate
python devtools\live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
```

Windows (PowerShell, `.venv` 활성화 후):

```powershell
.venv\Scripts\Activate.ps1
python devtools\live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
```

macOS (`.venv` 활성화 후):

```bash
source .venv/bin/activate
python devtools/live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
```

기존 파이프 방식도 그대로 됩니다. 서버 출력이 바로 보이게 `python -m uvicorn`을 권장합니다.

```bash
# macOS/Linux
PYTHONUNBUFFERED=1 python -m uvicorn app.main:app --port 8000 2>&1 | python devtools/live_errors.py --pipe --root .
```

```bat
:: Windows cmd
set PYTHONUNBUFFERED=1
python -m uvicorn app.main:app --port 8000 2>&1 | python devtools\live_errors.py --pipe --root .
```

옵션: `--run "<명령>"`(브리지가 서버를 직접 실행), `--view {clean,all}`(`--all`은 별칭, clean=오류·경고만 / all=정상 요청 포함), `--save {clean,raw,none}`(종료 시 저장 방식), `--no-menu`(메뉴 생략). 옵션을 주지 않으면 콘솔에서 보기·저장 메뉴를 묻고, 콘솔이 없으면 정제 보기·저장 안 함이 기본입니다.

저장하면 `devtools/live_reports/<YYYYMMDD-HHMMSS>/`에 `report.txt`, `summary.json`, `clean.log` 또는 `raw.log`가 생깁니다. 처음 저장할 때 `devtools/live_reports/.gitignore`가 자동 생성되고, 이 저장소의 `.gitignore`에도 `devtools/live_reports/`가 들어 있습니다. 콘솔이 없을 때는 파일을 저장하지 않습니다.

JSON 한 줄 로그도 글자 로그와 같이 정제합니다. 인식하는 키: 수준(`level`/`levelname`/`severity`/`lvl`), 메시지(`message`/`msg`/`event`), 로거(`logger`/`name`), 요청 ID(`request_id`/`req_id`/`correlation_id`), `method`, 경로(`path`/`url`), 상태(`status`/`status_code`), 클라이언트 IP(`client_ip`/`client`/`ip`/`remote_addr`, 없으면 `-`), 예외(`error`/`exc_info`/`exception`/`exc`/`traceback`/`stack`). 비밀 키 값은 `[MASKED]`로 가립니다.

`--root`는 백엔드 폴더를 기준으로 에러 파일 경로를 지도와 연결합니다. `--studio`는 연결할 스튜디오 주소이며 기본값은 `http://127.0.0.1:8765`입니다. 스튜디오가 실행 중일 때 `python devtools/live_errors.py --test-notify`로 연결과 점멸을 확인할 수 있습니다.

| 문제 | 원인과 해결 |
|---|---|
| `[Errno 2] No such file or directory` / `can't open file` | 실행 위치가 잘못됐거나 파일이 없습니다. 프로젝트 최상위에서 `python devtools/live_errors.py ...`로 실행하고, devtools 폴더 안에서 다시 devtools를 실행하지 않았는지 확인합니다. |
| `python: command not found` (macOS) | `.venv`가 꺼져 있습니다. `source .venv/bin/activate` 후 다시 실행합니다. |
| 포트가 이미 사용 중 | 다른 프로그램이 같은 포트를 쓰고 있습니다. Windows는 `netstat -ano \| findstr :8000`, macOS/Linux는 `lsof -nP -iTCP:8000 -sTCP:LISTEN`으로 확인한 뒤 종료하거나 `--port`로 다른 포트를 지정합니다. |
| `Could not import module "app.main"` | 실행 위치가 다르거나, 설치된 `app` 패키지가 내 프로젝트의 `app` 폴더를 가로챘을 수 있습니다. 프로젝트 최상위에서 실행하고, 필요 없으면 `pip uninstall app` 후 `app/__init__.py`(빈 파일)를 둡니다. |
| 새 API가 안 보임 | 서버가 예전 코드를 들고 있습니다. `--reload`를 붙여 다시 실행합니다. |

### `logclean` 단독 실행

```bash
python devtools/logclean.py --demo
python devtools/logclean.py error.log
uvicorn main:app 2>&1 | python devtools/logclean.py
python devtools/logclean.py --clip
python devtools/logclean.py error.log --json
```

### 폴더 구조

- `devtools/`: 분석기와 실행 도구
- `docs/`: 상세 문서와 이미지
- `samples/`: `mini-library`, `vuln-demo` 학습용 백엔드
- `tests/`: 루트 테스트와 테스트 fixture

```bash
source ~/.venvs/fsa/bin/activate
python -m unittest discover -s tests
(cd samples/vuln-demo && python -m pytest -q)
(cd samples/mini-library && python -m pytest -q)
```

## 11. 앞으로 할 일과 라이선스

- **AWS 레슨 P40~P42**(S12): EC2/컨테이너 배포·보안 그룹·IAM·비밀 관리 점검 — 이 도구는 아직 다루지 않습니다.
- OpenAPI(`openapi.json`) 파일을 올려 분석 결과와 대조하는 기능. 분석 대상 앱을 실행해 문서를 가져오지는 않습니다.
- SSRF(P31) 탐지, `bandit`·`pip-audit` 결과 연동(P37 — 현재 결과표에는 "직접 실행" 안내만), 안전하지 않은 역직렬화 `yaml.load`·`X-Role` 헤더 신뢰·`/debug/config` 유사 규칙(P38 실습 앱의 패턴), 템플릿 `|safe`·프런트 `innerHTML` 정적 분석.
- 테인트 분석 2단계 이상, 다중 테이블 불변식·비동기 경쟁 탐지, PostgreSQL에서의 실제 동시성 재현 테스트.
- YAML 앵커·별칭·여러 줄 flow 컬렉션, Helm/Kubernetes, `logclean`의 대괄호 로그 형식.
- 결과표의 `bandit`/`pip-audit` 자동 실행(보안상 서브프로세스 금지 원칙과 충돌하므로 별도 설계 필요).

[MIT License](LICENSE)
