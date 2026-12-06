# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""XSS(P31): 입력을 HTML 에 그대로 넣는 것과 이스케이프."""
import html

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(prefix="/pages", tags=["pages"])


@router.get("/hello-vulnerable", response_class=HTMLResponse)
def hello_vulnerable(name: str = "손님"):
    return HTMLResponse(f"<h1>안녕하세요 {name}</h1>")


@router.get("/hello-safe", response_class=HTMLResponse)
def hello_safe(name: str = "손님"):
    return HTMLResponse(f"<h1>안녕하세요 {html.escape(name)}</h1>")
