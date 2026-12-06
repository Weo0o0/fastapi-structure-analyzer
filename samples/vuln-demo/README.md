> 학습용 취약 예제 — 실제 배포 금지
> 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.

# vuln-demo (학습용 취약 샘플)

FastAPI 구조 분석기의 **KISA형 보안 진단 규칙**을 눈으로 확인하는 샘플입니다.
규칙 하나마다 일부러 취약하게 만든 `*_vulnerable` 함수와, 같은 일을 안전하게 하는 `*_safe` 함수가 한 쌍으로 들어 있습니다.
모든 비밀값·토큰·계정은 `FAKE-` 가짜 값이고, DB는 메모리 SQLite라 파일이 남지 않습니다.

- 취약 라우트의 경로에는 모두 `vulnerable` 단어가 들어 있습니다(예: `GET /sqli/search-direct-vulnerable`).
- 분석기는 이 코드를 **실행하지 않고 읽기만** 합니다. 테스트도 `*_safe` 만 호출하며 취약 라우트는 호출하지 않습니다.
- 경로 조작·업로드 예제는 쿼리 파라미터(`?name=`)를 씁니다. 업로드 저장 폴더는 환경변수 `UPLOAD_DIR`(기본 `uploads/`)입니다.
- 가짜 로그인 토큰: `Authorization: Bearer FAKE-token-alice` / `FAKE-token-bob` / `FAKE-token-admin` (문서 예제 전용).

## 설치와 테스트

```bash
pip install -r requirements-dev.txt
pytest -q
```

## 실행 (분석 대상으로 볼 때는 실행하지 않아도 됩니다)

```bash
uvicorn main:app --host 127.0.0.1
```

`uvicorn` 은 `requirements.txt` 에 넣지 않았습니다(테스트는 `TestClient` 로 충분합니다). 직접 띄워 보려면 따로 설치하세요.
띄웠더라도 `vulnerable` 경로는 호출하지 마세요.

## 함수 ↔ 규칙 표

| 파일 | 함수 | 종류 | 기대 진단(id, 심각도) |
|---|---|---|---|
| `config.py` | (모듈) `SECRET_KEY` | 취약 | SEC-001 CRITICAL |
| `config.py` | (모듈) `JWT_SECRET` getenv 기본값 | 취약 | SEC-002 CRITICAL |
| `routers/sqli.py` | `search_direct_vulnerable` | 취약 | SEC-003 CRITICAL |
| | `search_indirect_vulnerable` | 취약 | SEC-003 HIGH |
| | `sort_vulnerable` (`order_by(text(sort))`) | 취약 | SEC-003 HIGH |
| | `search_bound_safe` (`:q` 바인딩) | 안전 | 없음 |
| | `sort_allowlist_safe` (`text(f"… {ORDER_COLUMNS[order_by]}")`) | 안전 | 없음 |
| `routers/files.py` | `download_vulnerable` (`FILES_DIR / name`) | 취약 | SEC-010 HIGH |
| | `download_startswith_vulnerable` | 취약 | SEC-010 HIGH |
| | `download_safe` (resolve + is_relative_to) | 안전 | 없음 |
| | `upload_vulnerable` (검증 0, 저장 이름은 `uuid4().hex`) | 취약 | SEC-012 HIGH |
| | `upload_ext_only_vulnerable` (확장자만) | 취약 | SEC-012 MEDIUM |
| | `upload_safe` (확장자+크기+매직넘버) | 안전 | 없음 |
| `routers/pages.py` | `hello_vulnerable` | 취약 | SEC-011 HIGH |
| | `hello_safe` (`html.escape`) | 안전 | 없음 |
| `routers/system.py` | `ping_vulnerable` (`os.system(f"ping …{host}")`) | 취약 | SEC-013 CRITICAL |
| | `echo_vulnerable` (`subprocess.run(f"echo {text}", shell=True)`) | 취약 | SEC-013 CRITICAL (SEC-004는 **없어야 함**) |
| | `ping_safe` (`ipaddress` 검증 + 리스트 인자) | 안전 | 없음 |
| `routers/documents.py` | `read_document_no_owner_vulnerable` | 취약 | SEC-014 HIGH |
| | `read_document_403_vulnerable` (소유자 불일치 403) | 취약 | SEC-014 LOW |
| | `read_document_safe` (불일치 404) | 안전 | 없음 |
| | `list_all_admin_safe` + `require_admin`(역할 403) | 안전 | 없음 (**403 오탐 방지**) |
| `routers/auth.py` | `register_plaintext_vulnerable` | 취약 | SEC-015 HIGH |
| | `register_md5_vulnerable` | 취약 | SEC-015 HIGH |
| | `register_sha256_vulnerable` | 취약 | SEC-015 MEDIUM |
| | `login_plaintext_compare_vulnerable` (`login_guard` 호출은 있음) | 취약 | SEC-015 HIGH |
| | `register_safe` (`pbkdf2_hmac` + 솔트) | 안전 | 없음 |
| | `login_no_limit_vulnerable` (검증은 안전, 제한 없음) | 취약 | SEC-016 MEDIUM |
| | `login_xff_vulnerable` (`x-forwarded-for`로 키 생성, `login_guard` 호출) | 취약 | SEC-019 MEDIUM |
| | `login_safe` (`request.client.host` + `login_guard.check_allowed` → 429) | 안전 | 없음 |
| `routers/errors.py` | `divide_leak_vulnerable` (`str(e)` 응답) | 취약 | SEC-017 MEDIUM |
| | `trace_leak_vulnerable` (`traceback.format_exc()` 응답) | 취약 | SEC-017 HIGH |
| | `debug_settings_vulnerable` (`GET /errors/debug/settings-vulnerable`가 설정 반환) | 취약 | SEC-017 HIGH |
| | `divide_safe` (`logger.exception` + 일반 메시지 + request_id) | 안전 | 없음 |
| `main.py` | `FastAPI(..., debug=True)` | 취약 | SEC-017 HIGH |
| `models.py` | `User.password` 컬럼 | 취약(권고) | SEC-015 LOW |

표에 없는 `SEC-` 진단이 `*_safe` 함수에 나오면 안 됩니다(DES/DB 진단은 샘플 특성상 일부 나올 수 있습니다).
