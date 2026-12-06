# 구조와 데이터 흐름

[README](../README.md) · [기능 상세](features.md) · [학습 기록](learning-log.md)

## 전체 구성

```mermaid
flowchart LR
    Browser[브라우저 화면] --> Guard[LocalOnlyGuard]
    Guard --> Routers[FastAPI 라우터]
    Routers --> Engines[분석 엔진]
    Engines --> Project[분석 대상 파일]
    Legacy[레거시 http.server] --> Engines
    Engines --> Routers
    Routers --> Browser
```

FastAPI와 레거시 서버는 동일 엔진을 호출합니다. 요청 보호와 분석 경로는 [`studio_api`](../devtools/studio_api/app.py), [`studio_legacy.py`](../devtools/studio_legacy.py)에 있습니다.

```mermaid
flowchart TB
    Routers[라우터] --> Existing[codemap · auth_matrix · contract_engine · db_diff · trace_engine]
    Routers --> Day4[testmap_engine · envflow_engine · loglevel_engine]
    Routers --> Audit[audit_engine · audit_rules_kisa · audit_rules_race]
    Audit --> Report[diagnosis_report]
    Routers --> Live[live_errors]
```

## 환경변수 흐름

```mermaid
flowchart LR
    Env[.env] --> Vars[변수 이름과 값 출처]
    Docker[Dockerfile] --> Vars
    Compose[Compose] --> Vars
    CI[Workflow] --> Vars
    Vars --> Code[Python 설정과 getenv 호출]
    Code --> View[환경변수 흐름 화면]
```

값은 화면에 표시하기 전에 민감정보를 마스킹합니다. YAML 입력은 지원하는 부분집합 안에서만 해석합니다.

## 진단 결과표 생성

```mermaid
sequenceDiagram
    participant UI as 진단 화면
    participant API as /api/diagnosis_report
    participant Audit as audit_engine
    participant Tests as testmap_engine
    participant Output as CSV 또는 Markdown
    UI->>API: format, scope 요청
    API->>Audit: 진단 결과 조회
    API->>Tests: 확인 방법 연결
    API->>Output: 정렬·표 렌더링
    Output-->>UI: JSON / 다운로드 / 복사
```

`security` 범위는 보안 규칙 결과만 포함하고 `all`은 설계·성능 권고도 포함합니다. CSV 셀의 수식 시작 문자를 방어하고 Markdown 셀의 파이프와 줄바꿈을 이스케이프합니다.

## 로그 파이프

```mermaid
flowchart LR
    App[앱 로그] --> Pipe[live_errors --pipe]
    Pipe --> Clean[logclean 파싱·마스킹]
    Clean --> Store[실시간 로그 저장소]
    Store --> API[/api/live_errors/logs]
    API --> Screen[로그 수준별 화면]
    Source[Python 로깅 설정] --> Engine[loglevel_engine]
    Engine --> ConfigAPI[/api/log_config]
    ConfigAPI --> Screen
```

## API와 분석 안전

```mermaid
flowchart LR
    Browser[브라우저] --> Guard[LocalOnlyGuard]
    Guard --> FastAPI[FastAPI 라우터]
    Guard --> Legacy[레거시 핸들러]
    FastAPI --> Engine[공용 분석 엔진]
    Legacy --> Engine
    Engine --> Read[루트 안 파일 읽기]
```

분석 엔진은 코드를 실행하지 않습니다. 입력은 파일당 1MB, 최대 5,000개로 제한하며 예외를 격리해 진단 요청 전체가 중단되지 않게 합니다. 프로젝트 루트 경계 검사는 공용 경로 검사 함수를 사용합니다.

## 화면 디자인 토큰

| 토큰 | 값 | 용도 |
|---|---|---|
| `--bg` | `#0f1115` | 화면 바탕 |
| `--surface` | `#161a20` | 패널·모달 바탕 |
| `--raised`, `--card` | `#1c2129` | 카드 |
| `--card-hover` | `#222833` | 카드 호버 |
| `--line`, `--border` | `#2a303a` | 1px 경계선 |
| `--text` | `#e6e8eb` | 본문 |
| `--muted` | `#8b93a1` | 보조 글씨 |
| `--accent` (`--cyan`) | `#6ea8fe` | 링크·활성 탭 |
| `--green`, `--gold`, `--purple`, `--orange`, `--red` | `#3f9c6b`, `#b8a56a`, `#a78bba`, `#c09a7a`, `#d15c5c` | 상태 의미색 |
| `--code-bg` | `#11141a` | 코드 박스 |
| `--drawer-width` | `455px` | 파일 서랍 너비 |

새 화면은 기존 `.studio-tabs`, `.stab`, `.btn-ghost`, `.node-card`, `.finding-card`, `.mini-table` 등 구성요소를 재사용합니다. 색과 상호작용 규칙은 [`studio.css`](../devtools/frontend/css/studio.css)에 둡니다.
