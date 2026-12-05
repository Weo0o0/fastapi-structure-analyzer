# tricky_project — 오탐(false positive) 측정용 함정 모음

실행용 코드가 아닙니다. 파일 이름·문자열·주석에 FastAPI/DB 키워드가 "우연히" 들어 있어
정규식 위주 판별이 헷갈리기 쉬운 경우를 모았습니다.
- 파일 역할 정답: `expected_roles.json`
- 줄별 힌트 정답: `app/tricky_hints.py` 각 줄 끝의 `# expect: <이모지 또는 none>`
