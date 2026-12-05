# 프론트엔드 / 백엔드 분리 계획 (SPLIT_PLAN)

## 2차에서 한 것 (0단계)

화면 코드(HTML/CSS/JS 약 3,200줄)를 파이썬 문자열에서 꺼내 `devtools/frontend/` 의 실제 파일로 옮겼습니다.
파이썬은 `frontend_loader.load_frontend()`로 파일을 읽어 예전과 **똑같은 HTML**을 조립합니다
(조립 결과 SHA-256 3개가 분리 전과 동일함을 확인).

다만 아직은 3겹 문자열 치환으로 조립합니다:
`base/codemap_page.html` → (xray 파일 끼워넣기) → (studio 파일 끼워넣기) → 최종 HTML.
`</style>`, `</body>`, 특정 버튼 문자열을 찾아 바꾸는 방식이라 HTML을 고치다 그 문자열이 바뀌면 조용히 깨질 수 있습니다.

## 진행 상황

| 단계 | 상태 |
|---|---|
| 0. 화면 문자열을 frontend/ 파일로 | ✅ 완료 (2차) |
| 1. JS/CSS 별도 파일 + /static 라우트 | ✅ 완료 (3차, 2026-12-04) |
| 2. 문자열 치환 제거 | ✅ 완료 (3차) — index.html 한 장 + `@tier` 블록 |
| 3. 설정 파일 분리 (JSON) | ⏳ 남음 |
| 4. (선택) FastAPI 서버 | ✅ 완료 (4차, 2026-12-04) — `devtools/studio_api/`, 예전 서버는 `--legacy` |
| 5. (선택) SQLite 캐시 | ⏳ 남음 |

### 1·2단계에서 실제로 한 것
- `frontend/index.html`: 모든 화면 요소를 직접 적음. 단계별 요소는 `<!-- @tier xray -->…<!-- @end -->`, `<!-- @tier studio -->…<!-- @end -->`.
  `frontend_loader.render_page("map"|"xray"|"studio")`가 안 쓰는 블록만 지움(표시 개수 불일치·알 수 없는 이름이면 ValueError).
- `frontend/css/map.css → xray.css → studio.css`, `frontend/js/map.js → xray.js → studio.js`를 `<link>`/`<script src>`로 순서대로 불러옴.
  인라인 스크립트일 때와 실행 순서가 같으므로 전역 함수 덮어쓰기(`loadMap`, `renderAll` 등)도 그대로 동작.
- 파이썬에서 화면으로 넣던 데이터는 원래 없었고(모든 데이터는 `/api/*` JSON으로 받음), 이제 HTML에 끼워넣는 문자열 치환도 없음.
- `/static/` 라우트: `frontend_loader.read_static()/send_static()` — 세 서버(codemap, codemap_xray, run_studio) 공통.

### 4단계에서 실제로 한 것
- `devtools/studio_api/`: `app.py`(create_app, 422 처리기), `security.py`(Host·JSON 전용·크기 제한 미들웨어), `deps.py`, `schemas.py`(Pydantic v2), `routers/` 8개.
- 경로·JSON 모양이 같아 화면 JS는 그대로. `/docs`, `/openapi.json` 추가(127.0.0.1에서만).
- 예전 http.server 코드는 `devtools/studio_legacy.py`로 옮겨 `--legacy`로 계속 실행 가능(표준 라이브러리만).
- 테스트는 두 서버 모두에 같은 검사를 돌림.

## 원래 계획 (참고)

1. **JS/CSS를 별도 파일로 분리** ✅
   - `*_modals.html` 안의 `<script>` 내용을 `frontend/js/map.js`, `xray.js`, `studio.js`로,
     `<style>` 내용을 `frontend/css/*.css`로 옮깁니다.
   - `run_studio.py`에 `/static/<파일>` GET 라우트 추가(경로 탈출 차단 + 확장자 허용 목록: .js .css .html .svg).
   - `index.html`에서 `<link rel="stylesheet" href="/static/css/...">`, `<script src="/static/js/...">`로 불러옵니다.
   - 주의: JS는 전역 함수(`openAudit`, `renderAll` 덮어쓰기 등)에 기대므로 **불러오는 순서**를 지금 조립 순서(map → xray → studio)와 같게 유지.
   - 검증: 분리 전/후 스크린샷 비교 + 브라우저 콘솔 에러 0 + 모든 모달 열기 테스트(퍼피티어 스크립트).

2. **문자열 치환 제거** ✅
   - xray/studio가 끼워넣던 버튼·사이드바를 `index.html`에 직접 적고 `str.replace` 3겹을 삭제.
   - 치환 대상 문자열이 없어도 에러 없이 넘어가던 위험이 사라집니다.

3. **설정 파일 분리 (JSON)**
   - `codemap.ROLE_META`, `LANES`, `IGNORE_DIRS`, 원리 도감 문구를 `config/studio.json`, `data/glossary.json`으로.
   - 초보자가 설명 문구를 파이썬 문법 없이 고칠 수 있습니다.

4. **(선택) 서버를 FastAPI로 교체** ✅
   - 지금 `run_studio.py`의 if 문 라우팅 20여 개를 FastAPI 라우터로 옮기면 `/docs`에서 스튜디오 API를 직접 볼 수 있어 "백엔드 API 공부" 목적과 맞습니다.
   - 단, 그 순간부터 표준 라이브러리만 쓰는 장점이 사라지므로(`pip install` 필요) README에 명시.
   - 바인딩은 계속 `127.0.0.1`, Host 확인·JSON 전용 POST 유지.

5. **(선택) SQLite 캐시**
   - 큰 프로젝트에서 `/api/map` 요청마다 전체를 다시 스캔하므로, 파일 지문이 같으면 스캔 결과를 SQLite/JSON에 캐시.

각 단계는 **따로 커밋**하고, 단계마다 `python -m unittest discover -s tests` + 스크린샷 확인 후 다음으로 넘어갑니다.
