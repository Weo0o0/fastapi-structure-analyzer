#!/usr/bin/env python3
"""
devtools/live_errors.py — 실시간 에러 수신 저장소 & logclean 연동 점멸 브리지 (⑤)

사용 방법:
  1) Uvicorn 실시간 로그를 정제하면서 지도에 에러 점멸 신호 전송:
     (백엔드 폴더에서) uvicorn main:app --reload 2>&1 | python <저장소>/devtools/live_errors.py --pipe --root .
  2) 단독 동작 셀프 테스트:
     python devtools/live_errors.py --self-test
  3) 실행 중인 Studio 지도에 테스트 에러 1건 발사 (3단계 실행 후 사용):
     python devtools/live_errors.py --test-notify
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

SAFE_REL_RE = re.compile(r"^[\w\-./ ]+$")


def _safe_int(value: Any) -> int:
    """'abc' 같은 잘못된 줄 번호가 와도 서버가 죽지 않도록 0으로 바꿉니다."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


LOC_RE = re.compile(r"^(.+?):(\d+)(?:\s+in\s+(.+))?$")


def normalize_error_location(location: str, root: Path) -> tuple[str, int, str]:
    """Traceback 위치 문자열에서 (프로젝트 상대 경로, 줄 번호, 함수명) 추출"""
    loc = (location or "").strip()
    if not loc:
        return "", 0, ""

    m = LOC_RE.match(loc)
    raw_path = m.group(1).strip() if m else loc
    lineno = int(m.group(2)) if m else 0
    func_name = (m.group(3) or "").strip() if m else ""

    norm = raw_path.replace("\\", "/")
    root_norm = str(root.resolve()).replace("\\", "/").rstrip("/")

    if norm.startswith(root_norm + "/"):
        rel = norm[len(root_norm) + 1 :]
    else:
        # 루트 폴더 이름(예: book-api/) 기준으로 상대 경로 추출 시도
        marker = f"/{root.name}/"
        if marker in norm:
            rel = norm.split(marker, 1)[1]
        else:
            # 앞의 "./"만 떼어냅니다. (lstrip은 ".env"의 점까지 지워버리는 버그가 있었음)
            rel = norm[2:] if norm.startswith("./") else norm.lstrip("/")

    return rel, lineno, func_name


class LiveErrorStore:
    """스튜디오 서버 내부에서 실시간 에러와 지도 점멸 상태를 보관하는 스레드 안전 저장소"""

    def __init__(self, root: Path, max_events: int = 50):
        self.root = root.resolve()
        self.max_events = max_events
        self._lock = threading.Lock()
        self._seq = 0
        self._events: list[dict[str, Any]] = []

    def record(self, payload: dict[str, Any]) -> dict[str, Any]:
        rel_file = str(payload.get("file", "")).strip()
        lineno = _safe_int(payload.get("line"))
        func_name = str(payload.get("func", "")).strip()

        if not rel_file and payload.get("location"):
            rel_file, loc_line, loc_func = normalize_error_location(str(payload["location"]), self.root)
            lineno = lineno or loc_line
            func_name = func_name or loc_func
        elif rel_file:
            rel_file, _, _ = normalize_error_location(f"{rel_file}:{lineno}", self.root)

        # 실제 프로젝트 안에 있는 파일만 지도 점멸 대상으로 인정합니다.
        # (이상한 경로나 따옴표가 섞인 값이 화면의 onclick 속성에 들어가는 것을 막음)
        rel_file = self._existing_rel_file(rel_file)

        now = time.time()
        with self._lock:
            self._seq += 1
            ev = {
                "id": self._seq,
                "ts": now,
                "time_label": datetime.datetime.fromtimestamp(now).strftime("%H:%M:%S"),
                "severity": str(payload.get("severity", "ERROR")).upper(),
                "category": str(payload.get("category", "PYTHON")).upper(),
                "title": str(payload.get("title", "런타임 오류"))[:220],
                "file": rel_file,
                "line": lineno,
                "func": func_name,
                "code_line": str(payload.get("code_line", ""))[:180],
                "request_ctx": str(payload.get("request_ctx", ""))[:160],
                "diagnosis": str(payload.get("diagnosis", ""))[:320],
                "resolved": False,
            }
            self._events.insert(0, ev)
            if len(self._events) > self.max_events:
                self._events = self._events[: self.max_events]
            return ev

    def _existing_rel_file(self, rel_file: str) -> str:
        if not rel_file or not SAFE_REL_RE.match(rel_file):
            return ""
        try:
            target = (self.root / rel_file).resolve()
            target.relative_to(self.root)
        except (ValueError, OSError):
            return ""
        return rel_file if target.is_file() else ""

    def get_state(self, flash_ttl_sec: int = 300) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            active_files: dict[str, dict[str, Any]] = {}
            unresolved_cnt = 0

            for ev in self._events:
                if ev["resolved"]:
                    continue
                age = now - ev["ts"]
                if age > flash_ttl_sec:
                    continue
                unresolved_cnt += 1
                fp = ev["file"]
                if fp:
                    if fp not in active_files:
                        active_files[fp] = {
                            "file": fp,
                            "count": 1,
                            "severity": ev["severity"],
                            "latest_title": ev["title"],
                            "line": ev["line"],
                            "diagnosis": ev["diagnosis"],
                            "time_label": ev["time_label"],
                        }
                    else:
                        active_files[fp]["count"] += 1

            return {
                "seq": self._seq,
                "active_count": unresolved_cnt,
                "active_files": active_files,
                "events": list(self._events[:25]),
            }

    def clear(self, file_path: str | None = None) -> dict[str, Any]:
        with self._lock:
            for ev in self._events:
                if not file_path or ev["file"] == file_path:
                    ev["resolved"] = True
        return self.get_state()


def notify_studio(event_payload: dict[str, Any], studio_url: str = "http://127.0.0.1:8765") -> bool:
    """로컬 스튜디오(/api/live_errors)로 에러 신호를 비차단 전송"""
    url = studio_url.rstrip("/") + "/api/live_errors"
    data = json.dumps(event_payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def run_pipe_bridge(root: Path, studio_url: str, show_all: bool = False, threshold: int = 4, window_sec: float = 60.0):
    """logclean.py 엔진을 그대로 감싸 콘솔 출력 + 스튜디오 지도 실시간 점멸 동시 수행"""
    # logclean.py는 선택 기능(--pipe 모드)에만 필요합니다. 분석 대상 프로젝트 루트에서도 찾아봅니다.
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        import logclean
    except ImportError:
        print(
            "⚠️ --pipe 모드에는 logclean.py(로그 정제 엔진)가 필요하지만 찾지 못했습니다.\n"
            f"   찾아본 위치: {root} , {ROOT_DIR}\n"
            "   ✅ 스튜디오의 다른 기능(지도·진단·샌드박스·에러 점멸 화면)은 logclean.py 없이도 정상 동작합니다.\n"
            "   ▶ 해결: logclean.py를 위 폴더 중 한 곳에 두거나, 에러 테스트만 하려면 --test-notify 옵션을 쓰세요.",
            file=sys.stderr,
        )
        return 2
    if not hasattr(logclean, "LogCleanerEngine"):
        print("⚠️ logclean.py에 LogCleanerEngine 클래스가 없습니다. 버전을 확인하세요.", file=sys.stderr)
        return 2

    class NotifyingLogEngine(logclean.LogCleanerEngine):
        def _emit_event(self, ev):
            super()._emit_event(ev)
            if ev.severity in ("ERROR", "CRIT", "SEC"):
                rel_file, lineno, func_name = normalize_error_location(ev.location, root)
                payload = {
                    "severity": ev.severity,
                    "category": ev.category,
                    "title": ev.title,
                    "file": rel_file,
                    "line": lineno,
                    "func": func_name,
                    "location": ev.location,
                    "code_line": ev.code_line,
                    "request_ctx": ev.request_ctx,
                    "diagnosis": ev.diagnosis,
                }
                threading.Thread(target=notify_studio, args=(payload, studio_url), daemon=True).start()

    # 파이프로 다른 프로그램에 넘길 때는 색상 코드를 끕니다 (터미널일 때만 색상)
    logclean.Color.ENABLED = sys.stdout.isatty()
    engine = NotifyingLogEngine(stream_mode=True, show_all=show_all, threshold=threshold, window_sec=window_sec)
    print(f"🔴 실시간 로그 정제 + 지도 점멸 브리지 시작 (대상 스튜디오: {studio_url})", flush=True)
    try:
        for line in sys.stdin:
            engine.feed_line(line)
        engine.print_summary()
    except KeyboardInterrupt:
        engine.print_summary()
    return 0


def main():
    parser = argparse.ArgumentParser(description="실시간 에러 저장소 & logclean 점멸 브리지")
    parser.add_argument("--pipe", action="store_true", help="stdin 로그를 logclean으로 정제하며 스튜디오로 전송")
    parser.add_argument("--studio", default="http://127.0.0.1:8765", help="FastAPI 구조 분석기 주소 (기본 127.0.0.1:8765)")
    parser.add_argument("--all", action="store_true", help="정상 200 OK 요청도 함께 출력")
    parser.add_argument("--self-test", action="store_true", help="로컬 저장소/경로 파싱 셀프 테스트")
    parser.add_argument("--test-notify", action="store_true", help="실행 중인 스튜디오 지도로 테스트 에러 1건 발사")
    parser.add_argument("--threshold", type=int, default=4, help="401/404 급증 보안 경고 기준 횟수 (기본 4)")
    parser.add_argument("--window", type=float, default=60.0, help="보안 경고 시간창(초) (기본 60)")
    parser.add_argument("--root", default="", help="분석 대상 백엔드 폴더 (에러 경로를 상대 경로로 바꿀 기준, 생략 시 devtools 상위 폴더)")
    args = parser.parse_args()

    if args.self_test:
        # 임시 폴더에 가짜 프로젝트 파일을 만들어 경로 정규화를 검사합니다
        # (저장소는 실제로 존재하는 파일만 점멸 대상으로 인정하기 때문)
        import tempfile
        tmp_root = Path(tempfile.mkdtemp(prefix="codemap_selftest_"))
        (tmp_root / "app" / "routers").mkdir(parents=True)
        (tmp_root / "app" / "routers" / "books.py").write_text("# self-test\n", encoding="utf-8")
        store = LiveErrorStore(tmp_root)
        sample_loc = f"{tmp_root}/app/routers/books.py:42 in create_book"
        ev = store.record({
            "severity": "ERROR",
            "category": "PYTHON",
            "title": "ValueError: ISBN 중복 테스트 오류",
            "location": sample_loc,
            "code_line": "check_isbn_unique(book.isbn)",
            "request_ctx": "POST /books → 500 (from 127.0.0.1)",
            "diagnosis": "테스트용 에러 이벤트가 정상적으로 정규화되었습니다.",
        })
        st = store.get_state()
        ok = ev["file"] == "app/routers/books.py" and ev["line"] == 42
        print(f"[live_errors] 셀프 테스트 {'통과' if ok else '실패'}: 정규화 경로='{ev['file']}:{ev['line']}' | 활성 점멸 파일={list(st['active_files'].keys())}")
        return 0 if ok else 1

    if args.test_notify:
        ok = notify_studio({
            "severity": "ERROR",
            "category": "PYTHON",
            "title": "[테스트 점멸] ValueError: 시뮬레이션 런타임 오류",
            "file": "app/routers/books.py",
            "line": 1,
            "request_ctx": "POST /books → 500 (from 127.0.0.1)",
            "diagnosis": "실시간 에러 연동 테스트 신호입니다. 우측에서 '해소'를 누르면 점멸이 멈춥니다.",
        }, args.studio)
        print("✅ 스튜디오 지도로 테스트 점멸 신호 전송 완료!" if ok else f"⚠️ 스튜디오({args.studio})가 아직 켜져 있지 않습니다. 3단계 run_studio.py 실행 후 다시 시도하세요.")
        return

    if args.pipe:
        target_root = Path(args.root).expanduser().resolve() if args.root else ROOT_DIR
        return run_pipe_bridge(target_root, args.studio, show_all=args.all, threshold=args.threshold, window_sec=args.window)

    parser.print_help()


if __name__ == "__main__":
    sys.exit(main() or 0)