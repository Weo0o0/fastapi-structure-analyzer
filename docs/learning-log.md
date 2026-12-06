# 📓 학습 기록 (Learning Log)

> 📌 이 문서는 **초안**입니다. 코드 위치는 커밋 `771176b` 기준이고, 코드 발췌는 실제 파일 내용 그대로입니다.

[← README로 돌아가기](../README.md) · [구조 설명](architecture.md) · [기능 상세](features.md)

## 📑 목차

1. [🌱 이 도구를 만든 이유](#l1)
2. [🧭 FastAPI 개념 → 이 프로젝트의 파일](#l2)
3. [🔍 개념별 기록: 내가 배운 것](#l3)
4. [🧩 막혔던 부분과 해결](#l4)
5. [➡️ 다음에 해 볼 것](#l5)

<a id="l1"></a>

## 🌱 이 도구를 만든 이유

백엔드 API 과정의 **수업 진도가 너무 빨라서** 따라오기가 벅찼습니다.
그렇다고 혼자 공부해 봐도 **프로젝트의 구조와 코드에 대한 이해도가 낮아서**, 라우터가 어디고 스키마가 어디고 DB는 어디서 만나는지가 머릿속에 그려지지 않았습니다.

특히 과정 3일차 **「계층 분리와 트랜잭션」** 부분에서, 코드가 어떻게 나뉘어 있는지와 함수를 파악하는 일이 힘들었습니다.
서로 의존하고 import하는 함수가 많아서, 특정 파일이 어떤 동작을 하는지 알려면 함수별로 가져오는 객체·변수가 정의된 파일을 찾아갔다가, 다시 원래 분석하던 파일로 돌아오는 왕복이 힘들었습니다.

그래서 **"구조를 빠르고 시각적으로 파악할 수 있는 도구"** 를 직접 만들기로 했습니다.
이 도구로는 어떤 파일에 어떤 함수가 어디에 있는지를 애니메이션으로 확인할 수 있어서, 에디터에서 직접 분석할 때보다 기능을 더 빠르게 파악할 수 있었습니다.

```mermaid
flowchart LR
    A["😵 수업 진도가 너무 빠름"] --> B["과정 3일차<br/>계층 분리와 트랜잭션"]
    B --> C["함수·import 의존을 따라<br/>파일을 왕복하는 게 힘듦"]
    C --> D["💡 파일·함수 위치를<br/>애니메이션으로 보여 주자"]
    D --> E["🗺️ FastAPI 구조 분석기"]
    E --> F["📚 배우는 개념을 이 도구의<br/>코드에 직접 써 보며 복습"]
```

만들다 보니 한 가지가 더 좋았습니다. 이 도구의 서버를 FastAPI로 다시 만들면서, **수업에서 배우는 개념(APIRouter, Depends, Pydantic, 미들웨어, `/docs`, 422, TestClient)을 내 프로젝트 코드에 그대로 적용해 볼 수 있었습니다.** 아래는 그 기록입니다.

<a id="l2"></a>

## 🧭 FastAPI 개념 → 이 프로젝트의 파일

```mermaid
flowchart TB
    subgraph CONCEPT["📚 배우는 FastAPI 개념"]
        C1["APIRouter"]
        C2["Depends"]
        C3["Pydantic 모델"]
        C4["미들웨어"]
        C5["/docs (OpenAPI)"]
        C6["422 검증 오류"]
        C7["TestClient"]
    end
    subgraph FILE["📂 이 프로젝트의 파일"]
        F1["studio_api/routers/*.py"]
        F2["studio_api/deps.py"]
        F3["studio_api/schemas.py"]
        F4["studio_api/security.py"]
        F5["studio_api/app.py"]
        F6["studio_api/app.py<br/>+ routers/xray.py"]
        F7["tests/test_fastapi_server.py"]
    end
    C1 --> F1
    C2 --> F2
    C3 --> F3
    C4 --> F4
    C5 --> F5
    C6 --> F6
    C7 --> F7
```

| 개념 | 한 줄 비유 | 이 프로젝트에서 쓴 곳 |
|---|---|---|
| **APIRouter** | 식당의 "주방 코너"(한식/양식)처럼 주소를 기능별로 나눈 묶음 | `devtools/studio_api/routers/*.py` 8개, 등록은 `app.py:95-96` |
| **Depends** | 필요한 재료를 직원이 알아서 가져다주는 "재료 배달" | `devtools/studio_api/deps.py`, 사용은 각 라우터 함수 인자 |
| **Pydantic 모델** | "이 JSON은 이런 모양이어야 한다"는 설계도 | `devtools/studio_api/schemas.py` |
| **미들웨어** | 모든 손님이 지나는 "입구 경비" | `devtools/studio_api/security.py`, 등록은 `app.py:93` |
| **`/docs`** | 코드에서 자동으로 만들어지는 "메뉴판" | `app.py:19-52`(설명·태그), `app.py:70-77`(`FastAPI(...)`) |
| **422 검증** | 주문 형식이 틀리면 주방에 넘기기 전에 돌려보내기 | `routers/xray.py:22-28`, `app.py:54-64`, `app.py:85-90` |
| **TestClient** | 서버를 켜지 않고 코드로 요청을 보내 보는 "모의 손님" | `tests/test_fastapi_server.py:28-34` |

<a id="l3"></a>

## 🔍 개념별 기록: 내가 배운 것

### 1️⃣ APIRouter — 주소를 기능별로 나누기

**배운 것:** 라우터마다 `prefix`와 `tags`를 한 번만 정해 두면, 그 안의 함수들은 짧은 주소만 적으면 됩니다. 태그는 `/docs`에서 그룹 제목이 됩니다.

📍 `devtools/studio_api/routers/project.py:16-22`
```python
router = APIRouter(prefix="/api", tags=["프로젝트 지도"])


@router.get("/status", summary="변경 감지용 파일 지문", response_model=StatusOut)
def status(root: Path = Depends(get_root)):
    return {"fingerprint": codemap.compute_fingerprint(root)}
```

📍 `devtools/studio_api/app.py:95-96` — 라우터 8개를 한꺼번에 등록
```python
    for r in (pages, project, xray, glossary, analysis, trace, sandbox, live_errors_router):
        app.include_router(r.router)
```

💡 이 도구의 예전 서버는 `if parsed.path == "/api/map":` 같은 if 문 20여 개였습니다(지금은 `devtools/studio_legacy.py`에 남아 있습니다). 라우터로 나누니 "`/api/audit`은 `analysis.py`"처럼 **주소와 파일이 1:1로 보여서** 구조를 읽기가 훨씬 쉬워졌습니다. (엔드포인트 → 파일 표: [architecture.md 4장](architecture.md#s4))

`pages.py`는 `APIRouter(include_in_schema=False)`로 만들어서 화면 주소(`/`, `/static/*`)를 `/docs` 목록에서 숨깁니다.

### 2️⃣ Depends — 필요한 값을 "주입"받기

**배운 것:** 함수 인자에 `Depends(...)`를 적으면, FastAPI가 그 함수를 먼저 실행해서 결과를 인자로 넣어 줍니다. 전역 변수를 직접 잡아 쓰지 않아도 됩니다.

📍 `devtools/studio_api/deps.py:15-17`
```python
def get_root(request: Request) -> Path:
    """분석 대상 프로젝트 폴더"""
    return request.app.state.root
```

📍 `devtools/studio_api/routers/sandbox.py:22-26` — 값 2개를 주입받는 예
```python
def run(payload: SandboxRunRequest, root: Path = Depends(get_root),
        studio_port: int = Depends(get_studio_port)) -> Any:
    # 일반 def: FastAPI가 스레드에서 실행하므로 느린 로컬 호출이 서버 전체를 막지 않습니다.
    return sandbox_proxy.execute_sandbox_request(payload.model_dump(), root=root, studio_port=studio_port)
```

💡 예전 `http.server` 버전은 핸들러 클래스가 바깥 변수(`root`, `error_store`)를 직접 잡아 썼습니다(`deps.py` 맨 위 설명). 값은 서버를 만들 때 `app.state`에 한 번 넣어 두고(`app.py:79-83`), `deps.py`가 꺼내 줍니다.

### 3️⃣ Pydantic 모델 — 요청 본문의 설계도

**배운 것:** 모델 클래스를 함수 인자의 타입으로 적으면, FastAPI가 요청 JSON을 그 모양으로 검사합니다. 모양이 틀리면 함수가 실행되기 **전에** 422로 돌려보냅니다. `Field(..., ge=0)` 같은 제약도 붙일 수 있습니다.

📍 `devtools/studio_api/schemas.py:30-38` — 에러 이벤트 1건
```python
class LiveErrorIn(BaseModel):
    """🔴 에러 이벤트 1건 (live_errors.py --pipe 또는 '점멸 테스트' 버튼이 보냄)"""
    model_config = ConfigDict(extra="ignore")

    severity: str = Field("ERROR", examples=["ERROR", "CRIT", "SEC"])
    category: str = Field("PYTHON", examples=["PYTHON", "API", "SECURITY"])
    title: str = Field("런타임 오류", examples=["ZeroDivisionError: division by zero"])
    file: str = Field("", description="프로젝트 기준 상대 경로 (실제 존재하는 파일만 점멸)", examples=["app/routers/books.py"])
    line: int = Field(0, ge=0, description="줄 번호 (정수). 숫자가 아니면 422")
```

💡 같은 파일에서 **요청 모델은 `extra="ignore"`**(모르는 필드 무시), **응답 모델은 `extra="allow"`**(알 수 없는 필드도 그대로 내보냄)로 다르게 둔 이유도 `schemas.py` 맨 위 설명에 적혀 있습니다. 응답 모델은 `/docs`에 응답 모양을 보여 주는 용도입니다.

### 4️⃣ 미들웨어 — 모든 요청이 지나는 입구

**배운 것:** 미들웨어는 요청이 라우터에 닿기 전과 응답이 나갈 때 **공통으로** 끼어드는 층입니다. 라우터마다 같은 검사를 반복해서 적지 않고 한 곳에서 처리합니다.

📍 `devtools/studio_api/security.py:33-60` (발췌) — Host 검사 → JSON 전용 → 크기 제한 순서
```python
class LocalOnlyGuard:
    """순수 ASGI 미들웨어. get_port()는 스튜디오 포트를 돌려주는 함수(app.state를 읽음)."""
    ...
        # 1) Host 검사
        if not local_guard.host_header_ok(headers.get("host"), self.get_port()):
            await _send_json(send, 403, {"error": local_guard.HOST_REJECT_MESSAGE})
            return

        # 2)·3) 본문이 있는 요청: JSON만, 크기 제한
        if scope["method"] in BODY_METHODS:
            ctype = headers.get("content-type", "").split(";")[0].strip().lower()
            if ctype != "application/json":
                await _send_json(send, 415, {"error": "Content-Type: application/json 요청만 허용됩니다."})
                return
```

📍 `devtools/studio_api/app.py:93` — 등록은 한 줄
```python
    app.add_middleware(LocalOnlyGuard, get_port=lambda: app.state.studio_port)
```

💡 이 미들웨어는 `BaseHTTPMiddleware` 대신 **순수 ASGI 형태**(`__call__(scope, receive, send)`)로 썼습니다. 요청 본문을 읽지 않고 헤더만 보고 거절할 수 있기 때문입니다. 이 검사들이 왜 필요한지는 [architecture.md 5장](architecture.md#s5)에 정리했습니다.

> 📝 **TODO(작성자 확인):** "순수 ASGI로 쓴 이유"는 코드 구조(헤더만 검사)에서 설명한 것입니다. 실제로 그 이유로 고른 것이 맞는지, 다른 이유가 있었는지 확인해 주세요.

### 5️⃣ `/docs` — 코드에서 저절로 만들어지는 문서

**배운 것:** 라우터 데코레이터의 `summary`, 앱의 `title`/`description`/`openapi_tags`, 모델의 `Field(description=..., examples=...)`가 모두 `/docs`(Swagger UI)에 그대로 나타납니다. 별도 문서를 따로 쓰지 않아도 **Try it out**으로 바로 눌러 볼 수 있습니다.

📍 `devtools/studio_api/app.py:70-77`
```python
    app = FastAPI(
        title="FastAPI 구조 분석기 API",
        version="3.0",
        description=DOCS_DESCRIPTION,
        openapi_tags=OPENAPI_TAGS,
        redirect_slashes=False,
        redoc_url=None,  # 문서는 /docs (Swagger UI) 하나만
    )
```

![Swagger UI /docs](assets/shot-swagger-docs.png)

이미지는 4일차 이전 화면입니다.

💡 `/docs`도 Host 검사를 거치므로 내 컴퓨터(127.0.0.1)에서만 열립니다. 20개 엔드포인트가 한국어 설명과 함께 보입니다.

### 6️⃣ 422 — 형식이 틀리면 함수 실행 전에 거절

**배운 것:** `line: int = Query(0, ge=0)`처럼 타입과 제약을 적으면, `line=abc`가 들어왔을 때 FastAPI가 **함수를 실행하지 않고** 422를 돌려줍니다. 예전 서버는 `abc`를 조용히 0으로 바꿨는데, 이제는 잘못된 입력을 분명하게 알려 줍니다.

📍 `devtools/studio_api/routers/xray.py:22-28`
```python
@router.get("/xray", summary="함수 1개 해부 (순서도·변수 시뮬레이터·한 줄 해부·ORM→SQL·호출 릴레이)")
def xray(
    path: str = Query("", description="프로젝트 기준 파일 경로", examples=["app/services/book_service.py"]),
    # 파이썬 변수명은 func_name, URL 쿼리 이름은 예전 그대로 func (alias).
    # 변수명을 func로 두면 옛 FastAPI(0.115)가 스레드풀 호출 인자 func와 충돌해 500이 납니다.
    func_name: str = Query("", alias="func", description="함수 이름", examples=["create_book"]),
    line: int = Query(0, ge=0, description="함수가 시작하는 줄 (정수). 예전엔 'abc'를 0으로 바꿨지만 이제 422"),
```

직접 확인해 보기 (스튜디오가 켜진 상태에서):
```bash
curl -s -w ' %{http_code}\n' "http://127.0.0.1:8765/api/xray?path=main.py&func=x&line=abc"
# {"error":"요청 값이 올바르지 않습니다 — line: 정수여야 합니다 (받은 값: 'abc')","detail":[...]} 422
```

📍 `devtools/studio_api/app.py:85-90` — 422 응답에 한국어 `error` 키를 추가하는 예외 처리기
```python
    @app.exception_handler(RequestValidationError)
    async def on_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 422 응답에도 예전 서버처럼 "error" 키를 넣어 둡니다.
        # 화면 JS는 data.error가 있으면 빨간 안내문을 보여 주므로 JS를 고치지 않아도 됩니다.
        errors = jsonable_encoder(exc.errors())
        return JSONResponse({"error": _validation_message(errors), "detail": errors}, status_code=422)
```

💡 FastAPI 기본 422 응답(`detail`)을 그대로 두지 않고 **예외 처리기로 한 겹 감싸서**, 화면 JS를 한 줄도 고치지 않고도 오류 문구가 나오게 했습니다.

### 7️⃣ TestClient — 서버를 켜지 않고 시험하기

**배운 것:** `TestClient(create_app(...))`로 앱을 만들면, 포트를 열지 않고도 `client.get(...)`으로 요청해서 응답 코드와 본문을 검사할 수 있습니다. 이 도구는 `Host`를 일부러 바꿔서 403이 나오는지 같은 보안 동작도 이렇게 시험합니다.

📍 `tests/test_fastapi_server.py:28-34`
```python
def make_client(port: int = 8765, host: str = "127.0.0.1"):
    import warnings
    warnings.simplefilter("ignore")  # starlette의 httpx 관련 안내 경고 숨김
    from fastapi.testclient import TestClient

    from studio_api import create_app
    return TestClient(create_app(SAMPLE, port), base_url=f"http://{host}:{port}", follow_redirects=False)
```

📍 같은 파일의 시험 예: `test_xray_bad_line_is_422_with_error`(422), `test_415`, `test_host_403_everywhere`, `test_parity`(레거시 서버와 응답이 같은지 비교)

```bash
pip install -r requirements-dev.txt          # TestClient가 쓰는 httpx 포함
python -m unittest discover -s tests         # FastAPI 설치 환경에서 127개 통과
```

<a id="l4"></a>

## 🧩 막혔던 부분과 해결

### 🐛 변수 이름 `func`가 FastAPI 0.115에서 500을 냈다

최신 FastAPI에서는 잘 되던 `/api/xray`가 **최소 버전(FastAPI 0.115)** 으로 테스트를 돌리자 500이 났습니다. 쿼리 이름 `func`를 파이썬 변수 이름으로도 그대로 쓰고 있었는데, 옛 버전이 스레드풀에서 함수를 부를 때 쓰는 내부 인자 이름 `func`와 부딪혔기 때문입니다.

해결: 파이썬 변수 이름은 `func_name`으로 바꾸고, URL 쿼리 이름은 `Query(alias="func")`로 예전 그대로 유지했습니다(위 6️⃣의 코드). 화면 JS는 바꿀 필요가 없었습니다.

💡 **배운 점:** "최신 버전에서만 테스트하면 놓치는 문제가 있다." 그래서 이 프로젝트는 최신 버전과 최소 버전(`fastapi 0.115.0`, `uvicorn 0.30.0`, `httpx 0.27.0`) 둘 다에서 전체 테스트를 돌렸습니다([CHANGELOG](../CHANGELOG.md) 5단계).

### 🧓 FastAPI가 없는 환경도 지켜 주기

FastAPI 전환 후에도 설치 없이 쓰고 싶은 사람을 위해 `--legacy`를 남겼고, FastAPI가 없으면 오류 대신 안내 문구와 종료 코드 2를 돌려줍니다(`run_studio.py`의 `_missing_fastapi_packages`).

```bash
python devtools/run_studio.py        # FastAPI 없는 환경: 안내 후 종료 코드 2
python devtools/run_studio.py --legacy
```

> 📝 **TODO(작성자 확인):** 위 두 사례는 저장소의 CHANGELOG와 코드 주석에 기록된 실제 사례입니다. 그 밖에 **직접 겪은 막힘**이 있다면 여기에 추가해 주세요.

<a id="l5"></a>

## ➡️ 다음에 해 볼 것

[SPLIT_PLAN.md](../SPLIT_PLAN.md)에서 아직 하지 않은 단계입니다.

- ⚙️ 설정 JSON 분리 — `ROLE_META`, `LANES`, `IGNORE_DIRS`, 원리 도감 문구를 파일로 빼서, 파이썬 문법 없이 설명 문구를 고칠 수 있게 하기
- 💾 (선택) SQLite 캐시 — 큰 프로젝트에서 `/api/map` 요청마다 전체를 다시 스캔하지 않도록

> 📝 **TODO(작성자 확인):** 수업에서 앞으로 배울 개념(예: 인증/JWT 실제 구현, 비동기 DB 등)을 이 도구에 어떻게 연결해 볼지 적으면 학습 기록이 이어집니다.

## 4~6일차 기능과 강의 레슨 대응

| 기능 | 추가된 사실 | 강의 |
|---|---|---|
| 테스트 지도 | 테스트 호출과 API 경로 관계를 정적 분석합니다. | P23–P24 |
| 환경변수 흐름 | `.env`, Dockerfile, Compose, workflow와 코드의 변수 사용을 연결합니다. | P25–P27 |
| 로그 수준별·로깅 설정 | 로그 이벤트를 분류하고 Python 로깅 설정을 분석합니다. | P28 |
| KISA형 진단 규칙 | 보안 약점 후보를 규칙 ID와 의심 여부로 제공합니다. | P29–P35 |
| TOCTOU 규칙 | 확인 후 변경·추가 패턴을 의심 결과로 표시합니다. | P36 |
| 진단·조치 결과표 | 테스트 지도 결과를 확인 방법에 연결하고 JSON·CSV·Markdown으로 출력합니다. | P37–P39 |

이 절은 기능과 강의 항목의 대응만 기록합니다. 개인 경험이나 소감은 추가하지 않았습니다.
