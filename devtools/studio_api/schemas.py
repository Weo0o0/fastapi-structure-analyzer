"""요청 본문·주요 응답의 Pydantic v2 모델.

Pydantic 모델 = "이 JSON은 이런 모양이어야 한다"는 설계도입니다.
FastAPI가 요청 본문을 이 설계도로 검사해서, 틀리면 함수가 실행되기 전에 422로 돌려보냅니다.
응답 모델은 /docs 문서에 응답 모양을 보여 주는 용도이며, 알 수 없는 필드도 그대로 내보냅니다(extra="allow").
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

import loglevel_engine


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


class LogEntryIn(BaseModel):
    """수준별 로그 1건 (live_errors.py --pipe 또는 외부 로거가 보냄)"""
    model_config = ConfigDict(extra="ignore")

    level: str = Field(..., description="로그 수준 (DEBUG/INFO/WARNING/ERROR/CRITICAL 및 별칭)")
    message: str = Field(..., max_length=2000, description="로그 메시지 (저장 시 500자 상한·마스킹)")
    logger: str | None = Field("", max_length=80, description="로거 이름")
    time: str | None = Field("", max_length=64, description="로그 시각 문자열")
    request_id: str | None = Field("", max_length=64, description="요청 ID")
    extra: dict[str, str] = Field(default_factory=dict, description="추가 필드 (최대 5키)")

    @field_validator("level")
    @classmethod
    def _validate_level(cls, v: str) -> str:
        norm = loglevel_engine.normalize_level(v)
        if norm is None:
            raise ValueError(f"지원하지 않는 로그 수준입니다: {v}")
        return norm

    @field_validator("extra", mode="before")
    @classmethod
    def _coerce_extra(cls, v: Any) -> dict[str, str]:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("JSON 객체({...})여야 합니다")
        return {str(k): str(val) for k, val in v.items()}


class LogBatchIn(BaseModel):
    """수준별 로그 배치 전송 본문 (최대 200건)"""
    model_config = ConfigDict(extra="ignore")

    entries: list[LogEntryIn] = Field(..., max_length=200, description="로그 항목 목록 (최대 200건)")


class FrontendPathIn(BaseModel):
    """프론트엔드 폴더 경로 연결/해제 요청 (빈 문자열이면 해제)"""
    model_config = ConfigDict(extra="ignore")

    path: str = Field(..., max_length=4096, description="프론트엔드 폴더 경로 (빈 문자열이면 연결 해제)")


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
