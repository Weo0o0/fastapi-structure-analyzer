# mini-library (학습용 샘플 백엔드)

FastAPI 구조 분석기가 분석할 **작은 FastAPI 도서관 API**입니다.
진단 기능을 보여주려고 일부러 넣은 나쁜 예시가 있습니다(모든 비밀값은 `FAKE-` 가짜 값).

| 의도한 예시 | 위치 | 스튜디오에서 보이는 곳 |
|---|---|---|
| 약한 JWT 기본값, 하드코딩 비밀번호 | app/config.py | 🛡️ 진단 CRITICAL |
| f-string SQL (SQL 인젝션 위험) | app/routers/books.py | 🛡️ 진단 CRITICAL |
| eval() 사용 | app/routers/books.py `/books/debug` | 🛡️ 진단 HIGH |
| CORS `*` + credentials | main.py | 🛡️ 진단 HIGH |
| 인증 없는 POST/DELETE | app/routers/books.py | 🔐 API심층 > 인증·인가 |
| 루프 안 관계 조회(N+1) | app/services/book_service.py | 🛡️ 진단 DB·N+1 |

이 폴더는 실행용이 아니라 분석용입니다. 실행해 보고 싶다면 `pip install fastapi uvicorn sqlalchemy` 후
`uvicorn main:app --port 8000` (이 폴더에서)으로 띄우고, 스튜디오의 ⚡ API테스트에서 호출해 보세요.

## 테스트·도커·CI 실행법 (샘플)

```bash
pip install -r requirements-dev.txt
pytest -q
docker compose up --build
```
