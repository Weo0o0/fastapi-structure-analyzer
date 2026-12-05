"""요청 본문·주요 응답의 Pydantic v2 모델.

Pydantic 모델 = "이 JSON은 이런 모양이어야 한다"는 설계도입니다.
FastAPI가 요청 본문을 이 설계도로 검사해서, 틀리면 함수가 실행되기 전에 422로 돌려보냅니다.
응답 모델은 /docs 문서에 응답 모양을 보여 주는 용도이며, 알 수 없는 필드도 그대로 내보냅니다(extra="allow").
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# 요청 본문
# ---------------------------------------------------------------------------
class SandboxRunRequest(BaseModel):
    """⚡ API 테스트 실행 요청 (화면의 '요청 전송' 버튼이 보냄)"""
    model_config = ConfigDict(extra="ignore")

    method: str = Field("GET", description="HTTP 메서드", examples=["GET", "POST"])
    base_url: str = Field("http://127.0.0.1:8000", description="내 로컬 서버 주소 (127.0.0.1/localhost/::1만 허용)")
    path: str = Field("/", description="요청 경로 (경로 변수는 채워서)", examples=["/books"])
    query: dict[str, Any] | None = Field(None, description="쿼리 파라미터")
    headers: dict[str, Any] | None = Field(None, description="추가 헤더 (Authorization 등)")
    body_mode: str = Field("json", description="본문 형식: json 또는 form")
    body: Any = Field(None, description="요청 본문 (JSON 문자열 또는 객체)")


class LiveErrorIn(BaseModel):
    """🔴 에러 이벤트 1건 (live_errors.py --pipe 또는 '점멸 테스트' 버튼이 보냄)"""
    model_config = ConfigDict(extra="ignore")

    severity: str = Field("ERROR", examples=["ERROR", "CRIT", "SEC"])
    category: str = Field("PYTHON", examples=["PYTHON", "API", "SECURITY"])
    title: str = Field("런타임 오류", examples=["ZeroDivisionError: division by zero"])
    file: str = Field("", description="프로젝트 기준 상대 경로 (실제 존재하는 파일만 점멸)", examples=["app/routers/books.py"])
    line: int = Field(0, ge=0, description="줄 번호 (정수). 숫자가 아니면 422")
    func: str = ""
    location: str = Field("", description="file이 없을 때 '경로:줄 in 함수' 형식 위치", examples=["/proj/app/x.py:12 in f"])
    code_line: str = ""
    request_ctx: str = ""
    diagnosis: str = ""


class LiveErrorClearIn(BaseModel):
    """에러 해소 요청 (file 생략 또는 null이면 전체 해소)"""
    model_config = ConfigDict(extra="ignore")

    file: str | None = None


# ---------------------------------------------------------------------------
# 주요 응답 (문서용, 모양은 예전과 동일)
# ---------------------------------------------------------------------------
class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class StatusOut(_Open):
    fingerprint: str = Field(description="파일 경로:수정시각:크기 목록. 바뀌면 화면이 지도를 다시 불러옵니다.")


class LiveErrorEvent(_Open):
    id: int
    ts: float
    time_label: str
    severity: str
    category: str
    title: str
    file: str
    line: int
    func: str
    code_line: str
    request_ctx: str
    diagnosis: str
    resolved: bool


class LiveErrorState(_Open):
    seq: int
    active_count: int
    active_files: dict[str, dict[str, Any]]
    events: list[LiveErrorEvent]


class LiveErrorRecorded(_Open):
    ok: bool
    event: LiveErrorEvent


class LiveErrorCleared(_Open):
    ok: bool
    state: LiveErrorState
