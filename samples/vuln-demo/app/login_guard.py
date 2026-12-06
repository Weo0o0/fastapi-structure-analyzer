# 학습용 취약 예제 — 실제 배포 금지
# 이 파일의 *_vulnerable 함수는 일부러 취약하게 만든 것입니다. 분석기(진단)가 잡아내는지 보기 위한 예제이며 서버로 띄워 외부에 공개하지 마세요.
"""로그인 시도 횟수 제한 (메모리 방식)."""
import time

from fastapi import HTTPException

MAX_FAILURES = 5
WINDOW_SECONDS = 60
_failures: dict[str, list[float]] = {}  # shortcut: 프로세스 메모리라 서버가 여러 대면 공유 안 됨, 그때는 Redis/DB 로 올릴 것


def check_allowed(key: str) -> None:
    now = time.monotonic()
    recent = [t for t in _failures.get(key, []) if now - t < WINDOW_SECONDS]
    _failures[key] = recent
    if len(recent) >= MAX_FAILURES:
        raise HTTPException(
            status_code=429,
            detail="시도 횟수를 초과했습니다. 잠시 후 다시 시도하세요.",
            headers={"Retry-After": str(WINDOW_SECONDS)},
        )


def record_failure(key: str) -> None:
    _failures.setdefault(key, []).append(time.monotonic())
