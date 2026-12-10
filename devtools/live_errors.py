#!/usr/bin/env python3
"""
devtools/live_errors.py — 실시간 에러 수신 저장소 & logclean 연동 점멸 브리지 (⑤)

사용 방법:
  1) Uvicorn 실시간 로그를 정제하면서 지도에 에러 점멸 신호 전송:
     (백엔드 폴더에서) uvicorn main:app --reload 2>&1 | python <저장소>/devtools/live_errors.py --pipe --root .
     또는 브리지가 서버를 직접 실행(포트 점검·즉시 종료 감지·Ctrl+C 정리·저장 메뉴):
     python devtools/live_errors.py --run "uvicorn app.main:app --port 8000 --reload" --root .
     옵션: --view {clean,all}  --save {clean,raw,none}  --no-menu
  2) 단독 동작 셀프 테스트:
     python devtools/live_errors.py --self-test
  3) 실행 중인 Studio 지도에 테스트 에러 1건 발사 (3단계 실행 후 사용):
     python devtools/live_errors.py --test-notify
"""

from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

DEVTOOLS_DIR = Path(__file__).resolve().parent
ROOT_DIR = DEVTOOLS_DIR.parent
for _p in (str(DEVTOOLS_DIR), str(ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import live_run
import loglevel_engine

REPORTS_DIR = DEVTOOLS_DIR / "live_reports"
RAW_LIMIT_BYTES = 50 * 1024 * 1024
CLEAN_LIMIT_CHARS = 20 * 1024 * 1024
DRAIN_SEC = 10.0
EARLY_EXIT_SEC = 10.0

SAFE_REL_RE = re.compile(r"^[\w\-./ ]+$")
_HHMMSS_RE = re.compile(r"\b(\d{2}:\d{2}:\d{2})\b")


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

    def __init__(self, root: Path, max_events: int = 50, max_logs: int = 1000):
        self.root = root.resolve()
        self.max_events = max_events
        self.max_logs = max_logs
        self._lock = threading.Lock()
        self._seq = 0
        self._events: list[dict[str, Any]] = []
        self._logs: collections.deque[dict[str, Any]] = collections.deque(maxlen=max_logs)
        self._log_seq = 0
        self._log_dropped = 0

    @property
    def log_seq(self) -> int:
        with self._lock:
            return self._log_seq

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

    def record_logs(self, entries: list[dict[str, Any]]) -> int:
        """수준별 로그 배치를 정규화·마스킹해 링 버퍼에 저장합니다. 반환값 = 저장된 건수."""
        prepared: list[dict[str, Any]] = []
        now = time.time()
        fallback_label = datetime.datetime.fromtimestamp(now).strftime("%H:%M:%S")
        for raw in entries:
            if not isinstance(raw, dict):
                continue
            level = loglevel_engine.normalize_level(raw.get("level"))
            if level is None:
                continue  # 알 수 없는 수준은 INFO로 덮지 않고 건너뜁니다
            logger = str(raw.get("logger") or "")[:80]
            msg = loglevel_engine.mask_log_message(str(raw.get("message") or ""))
            req_id = str(raw.get("request_id") or "")[:64]
            raw_extra = raw.get("extra")
            extra = (
                {str(k)[:40]: str(v)[:80] for k, v in list(raw_extra.items())[:5]}
                if isinstance(raw_extra, dict)
                else {}
            )
            raw_time = str(raw.get("time") or "").strip()
            tm = _HHMMSS_RE.search(raw_time)
            time_label = tm.group(1) if tm else fallback_label
            prepared.append({
                "ts": now,
                "time_label": time_label,
                "level": level,
                "logger": logger,
                "message": msg,
                "request_id": req_id,
                "file": loglevel_engine.logger_to_file(self.root, logger),
                "extra": extra,
            })

        if not prepared:
            return 0
        with self._lock:
            for item in prepared:
                if self._logs.maxlen and len(self._logs) >= self._logs.maxlen:
                    self._log_dropped += 1
                self._log_seq += 1
                self._logs.append({"id": self._log_seq, **item})
        return len(prepared)

    def get_logs(
        self,
        levels: set[str] | None = None,
        after: int = 0,
        limit: int = 200,
        q: str = "",
    ) -> dict[str, Any]:
        """수준별 로그 링에서 필터링된 목록과 버퍼 전체 수준별 개수를 돌려줍니다."""
        lim = max(1, min(500, int(limit)))
        aft = max(0, int(after))
        q_low = (q or "").strip()[:100].lower()
        with self._lock:
            counts = {lv: 0 for lv in loglevel_engine.LEVELS}
            matched: list[dict[str, Any]] = []
            for item in self._logs:
                counts[item["level"]] += 1
                if item["id"] <= aft:
                    continue
                if levels is not None and item["level"] not in levels:
                    continue
                if q_low and not (
                    q_low in item["message"].lower()
                    or q_low in item["logger"].lower()
                    or q_low in item["request_id"].lower()
                    or q_low in item["file"].lower()
                ):
                    continue
                matched.append(item)
            logs = matched[-lim:] if aft == 0 else matched[:lim]
            return {
                "seq": self._log_seq,
                "total": len(self._logs),
                "counts": counts,
                "dropped": self._log_dropped,
                "logs": logs,
            }


def post_logs_to_studio(entries: list[dict[str, Any]], studio_url: str = "http://127.0.0.1:8765") -> bool:
    """로컬 스튜디오(/api/live_errors/logs)로 수준별 로그 배치를 전송"""
    if not entries:
        return True
    url = studio_url.rstrip("/") + "/api/live_errors/logs"
    data = json.dumps({"entries": entries}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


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


def _make_notifying_engine_class(base_cls: type) -> type:
    """logclean.LogCleanerEngine 을 상속해 에러 점멸 + 수준별 로그 배치 전송을 함께 수행하는 클래스를 만듭니다."""

    class NotifyingLogEngine(base_cls):  # type: ignore[misc, valid-type]
        bridge_python = True  # --pipe: 진단이 실제 서버가 아니라 브리지 파이썬 기준임을 표시
        _PENDING_MAX = 2000
        _BATCH_SIZE = 200
        _FLUSH_TRIGGER = 50

        def __init__(
            self,
            root: Path | None = None,
            studio_url: str = "http://127.0.0.1:8765",
            *,
            stream_mode: bool = True,
            show_all: bool = False,
            threshold: int = 4,
            window_sec: float = 60.0,
            level_feed: bool = True,
            post_logs: Callable[[list[dict[str, Any]]], Any] | None = None,
            notify_error: Callable[[dict[str, Any], str], Any] | None = None,
            start_flusher: bool = True,
        ):
            super().__init__(stream_mode=stream_mode, show_all=show_all, threshold=threshold, window_sec=window_sec)
            self._root = (root or ROOT_DIR).resolve()
            self._studio_url = studio_url
            self._level_feed = level_feed
            self._post_logs = post_logs or (lambda batch: post_logs_to_studio(batch, studio_url))
            self._notify_error = notify_error or notify_studio
            self._pending: collections.deque[dict[str, Any]] = collections.deque()
            self._pending_lock = threading.Lock()
            # shortcut: 드롭 수는 콘솔 요약에만 표시
            self._pending_dropped = 0
            self._flush_event = threading.Event()
            self._stop_event = threading.Event()
            self._flusher: threading.Thread | None = None
            if self._level_feed and start_flusher:
                self._flusher = threading.Thread(target=self._flush_loop, daemon=True)
                self._flusher.start()

        def _flush_loop(self) -> None:
            while not self._stop_event.is_set():
                self._flush_event.wait(0.5)
                self._flush_event.clear()
                self.flush_logs()

        def flush_logs(self, drain_all: bool = False) -> int:
            sent = 0
            while True:
                with self._pending_lock:
                    if not self._pending:
                        break
                    batch = [self._pending.popleft() for _ in range(min(self._BATCH_SIZE, len(self._pending)))]
                try:
                    self._post_logs(batch)
                except Exception:
                    pass
                sent += len(batch)
                if not drain_all:
                    break
            return sent

        def close(self) -> None:
            self._stop_event.set()
            self._flush_event.set()
            self.flush_logs(drain_all=True)

        def feed_line(self, raw_line: str) -> None:
            cleaner = sys.modules.get("logclean")
            mask_line = getattr(cleaner, "mask_line", None)
            safe_line = mask_line(raw_line)[0] if mask_line else raw_line
            if self._level_feed:
                parsed = loglevel_engine.parse_log_line(safe_line)
                if parsed is not None:
                    parsed["message"] = loglevel_engine.mask_log_message(parsed["message"])
                    is_secret_key = getattr(cleaner, "is_secret_key", None)
                    if is_secret_key is not None:
                        parsed["extra"] = {
                            key: "[MASKED]" if is_secret_key(key) else value
                            for key, value in parsed["extra"].items()
                        }
                    with self._pending_lock:
                        if len(self._pending) >= self._PENDING_MAX:
                            self._pending.popleft()
                            self._pending_dropped += 1
                        self._pending.append(parsed)
                        wake = len(self._pending) >= self._FLUSH_TRIGGER
                    if wake:
                        self._flush_event.set()
                else:
                    clean = (safe_line or "").rstrip("\r\n")
                    if clean and (clean[0].isspace() or clean.startswith("Traceback") or getattr(self, "in_tb", False)):
                        part = loglevel_engine.mask_log_message(clean.strip())
                        with self._pending_lock:
                            if self._pending and part:
                                prev = self._pending[-1]["message"]
                                merged = f"{prev} | {part}" if prev else part
                                self._pending[-1]["message"] = merged[: loglevel_engine.MAX_MSG_LEN]
            super().feed_line(safe_line)

        def _emit_event(self, ev):
            text = f"{ev.title} {' '.join(ev.extra_lines)}"
            hint = live_run.import_failure_hint(text, Path.cwd(), _child_sys_path(), self.bridge_python)
            if hint:
                base_diag = getattr(sys.modules.get(base_cls.__module__), "diagnose", lambda _t: "")
                ev.diagnosis = f"{ev.diagnosis or base_diag(text)}\n   {hint}".strip()
            super()._emit_event(ev)
            if ev.severity in ("ERROR", "CRIT", "SEC"):
                rel_file, lineno, func_name = normalize_error_location(ev.location, self._root)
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
                threading.Thread(target=self._notify_error, args=(payload, self._studio_url), daemon=True).start()

    return NotifyingLogEngine


try:
    import logclean as _default_logclean
    NotifyingLogEngine: Any = (
        _make_notifying_engine_class(_default_logclean.LogCleanerEngine)
        if hasattr(_default_logclean, "LogCleanerEngine")
        else None
    )
except ImportError:
    NotifyingLogEngine = None


def run_pipe_bridge(
    root: Path,
    studio_url: str,
    show_all: bool = False,
    threshold: int = 4,
    window_sec: float = 60.0,
    level_feed: bool = True,
    *,
    view: str | None = None,
    save: str | None = None,
    no_menu: bool = False,
    run_cmd: str | None = None,
):
    """logclean.py 엔진을 그대로 감싸 콘솔 출력 + 스튜디오 지도 실시간 점멸 동시 수행 (--pipe / --run 공통)"""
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

    cwd = Path.cwd()
    argv: list[str] = []
    port: int | None = None
    pre_diag = ""
    if run_cmd is not None:
        argv, err = live_run.build_uvicorn_argv(run_cmd)
        if not err:
            host, port, err = live_run.parse_bind(argv[3:])
        if err:
            print(f"⚠️ {err} 서버를 실행하지 않았습니다.", file=sys.stderr)
            return 2
        if not live_run.uvicorn_installed(_child_sys_path()):
            print(
                f"⚠️ 이 파이썬({sys.executable})에 uvicorn이 없습니다. .venv를 켰는지 확인하세요.\n"
                f"   ▶ {live_run.activate_hint()}",
                file=sys.stderr,
            )
            return 2
        if port is not None and not live_run.port_free(host, port):
            print(live_run.port_busy_message(port, live_run.find_port_owner(port)), file=sys.stderr)
            return 2
        module = live_run.app_module(argv[3:])
        pre_diag = (
            live_run.hijack_diagnosis(module, cwd, _child_sys_path())
            or live_run.module_file_diagnosis(module, cwd)
        )
    warnings = [live_run.nesting_warning(root, cwd, DEVTOOLS_DIR), pre_diag]
    if run_cmd is None:
        warnings.append(live_run.venv_warning(
            sys.prefix, sys.base_prefix, os.environ.get("VIRTUAL_ENV", ""), shutil.which("uvicorn") or ""
        ))
    for w in warnings:
        if w:
            print(f"⚠️ 진단: {w}", file=sys.stderr)

    console = None if no_menu else live_run.open_console()
    try:
        if show_all:
            view = "all"
        if view is None:
            view = "clean"
            if console is not None:
                view = "all" if live_run.ask_choice(console, VIEW_MENU, ("1", "2"), "1") == "2" else "clean"
        return _bridge_session(
            logclean, root, studio_url, argv, port, pre_diag, console,
            view=view, save=save, threshold=threshold, window_sec=window_sec, level_feed=level_feed,
        )
    finally:
        if console is not None:
            console.close()


VIEW_MENU = (
    "로그 보기 방식을 고르세요\n"
    "  1) 정제된 로그 보기 (오류·경고만)  [기본]\n"
    "  2) 정제 안 된 로그 보기 (정상 요청 [OK]까지 모두)\n"
    "번호 입력 후 Enter (그냥 Enter = 1):"
)
SAVE_MENU = (
    "이번 로그를 저장할까요?\n"
    "  1) 정제된 로그 + 리포트 저장\n"
    "  2) 정제 안 된 원본 로그 + 리포트 저장\n"
    "  3) 저장하지 않고 나가기  [기본]\n"
    "번호 입력 후 Enter:"
)
_ERRORISH_RE = re.compile(r"\b(?:ERROR|CRITICAL|FATAL)\b|Error|Exception")
_LEVEL_PREFIX_RE = re.compile(r"^(?:INFO|WARNING|ERROR|CRITICAL|DEBUG):\s+")
_PORT_CONFLICT_RE = re.compile(r"Errno (?:98|48|10048)\b|address already in use", re.I)


def _child_sys_path() -> list[str]:
    """브리지가 스스로 넣은 devtools 폴더를 뺀 sys.path (자식 uvicorn이 볼 경로에 가깝게)."""
    return [p for p in sys.path if p and os.path.abspath(p) != str(DEVTOOLS_DIR)]


def _ensure_reports_dir() -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    gi = REPORTS_DIR / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n", encoding="utf-8")  # devtools만 복사해 쓰는 프로젝트에서도 커밋되지 않게
    return REPORTS_DIR


class _CleanTee:
    """화면 출력은 그대로 두고, 색 코드를 뺀 사본을 순서대로 모읍니다(저장용)."""

    def __init__(self, real: Any, ansi_re: re.Pattern):
        self.real = real
        self._ansi = ansi_re
        self.parts: list[str] = []
        self.size = 0
        self.dropped = False

    def write(self, s: str) -> int:
        n = self.real.write(s)
        if self.size < CLEAN_LIMIT_CHARS:
            clean = self._ansi.sub("", s).replace("\r", "\n")
            self.parts.append(clean)
            self.size += len(clean)
        else:
            self.dropped = True
        return n

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)


class _RawRecorder:
    """받은 입력 줄을 마스킹한 뒤에만 임시 파일에 씁니다(비밀값 원문은 디스크에 남지 않음)."""

    def __init__(self, mask: Callable[[str], tuple[str, bool]], ansi_re: re.Pattern):
        self._mask = mask
        self._ansi = ansi_re
        self.path: Path | None = None
        self.fh: Any = None
        self.bytes = 0
        self.skipped = 0
        try:
            tmp = _ensure_reports_dir() / ".tmp"
            tmp.mkdir(exist_ok=True)
            self.fh = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=tmp,
                prefix="raw-", suffix=".log", delete=False,
            )
            self.path = Path(self.fh.name)
        except OSError as exc:
            self.path = None
            print(f"⚠️ 원본 로그 임시 파일을 만들지 못했습니다: {exc}", file=sys.stderr)

    def write(self, line: str) -> None:
        if self.fh is None:
            return
        if self.skipped:
            self.skipped += 1
            return
        text, _ = self._mask(self._ansi.sub("", line.rstrip("\r\n")))
        data = text + "\n"
        size = len(data.encode("utf-8"))
        if self.bytes + size > RAW_LIMIT_BYTES:
            self.skipped += 1
            return
        try:
            self.fh.write(data)
        except OSError:
            self.skipped += 1
            return
        self.bytes += size

    def close(self) -> None:
        fh, self.fh = self.fh, None
        if fh is not None:
            fh.close()

    def discard(self) -> None:
        try:
            self.close()
        finally:
            if self.path is not None:
                try:
                    self.path.unlink(missing_ok=True)
                except OSError:
                    pass


def _pump(stream: Any, q: queue.Queue, decode: bool) -> None:
    try:
        for line in stream:
            q.put(line.decode("utf-8", errors="replace") if decode else line)
    except (OSError, ValueError):
        pass
    finally:
        q.put(None)


def _consume(
    engine: Any,
    q: queue.Queue,
    raw: _RawRecorder | None,
    on_interrupt: Callable[[], None],
    on_line: Callable[[str], None] | None,
    drain_sec: float | None,
) -> None:
    """EOF까지 정제합니다. 첫 Ctrl+C 뒤에도 남은 종료 로그를 읽고, 두 번째 Ctrl+C면 멈춥니다."""
    interrupted = False
    deadline: float | None = None
    while True:
        if deadline is not None and time.monotonic() >= deadline:
            print(f"[live_errors] Ctrl+C 뒤 {int(drain_sec or 0)}초 안에 입력이 끝나지 않아 읽기를 멈췄습니다.", file=sys.stderr)
            return
        try:
            try:
                line = q.get(timeout=0.2)
            except queue.Empty:
                if deadline is not None and time.monotonic() > deadline:
                    print(f"[live_errors] Ctrl+C 뒤 {int(drain_sec or 0)}초 안에 입력이 끝나지 않아 읽기를 멈췄습니다.", file=sys.stderr)
                    return
                continue
            if line is None:
                return
            if raw is not None:
                raw.write(line)
            if on_line is not None:
                on_line(line)
            engine.feed_line(line)
        except KeyboardInterrupt:
            if interrupted:
                return
            interrupted = True
            on_interrupt()
            if drain_sec:
                deadline = time.monotonic() + drain_sec


def _display_line(text: str) -> str:
    cleaner = sys.modules.get("logclean")
    max_bytes = getattr(cleaner, "MAX_JSON_LINE_BYTES", 64 * 1024)
    if text.startswith("{") and len(text.encode("utf-8", errors="replace")) <= max_bytes:
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and obj.get("message"):
                return str(obj["message"])
        except ValueError:
            pass
    return _LEVEL_PREFIX_RE.sub("", text)


def _run_child(engine: Any, argv: list[str], raw: _RawRecorder | None, mask: Callable) -> dict[str, Any] | None:
    stopper: list[threading.Thread] = []
    stop: Callable[[], None] | None = None
    state: dict[str, Any] = {"started": False, "stopped": False, "last_err": "", "last_line": ""}
    try:
        proc = live_run.start_child(argv)
    except OSError as exc:
        print(f"⚠️ 서버를 실행하지 못했습니다: {exc}", file=sys.stderr)
        return None
    try:
        t0 = time.monotonic()

        def stop() -> None:
            th = threading.Thread(target=live_run.stop_child, args=(proc,), daemon=True)
            th.start()
            stopper.append(th)

        def on_interrupt() -> None:
            state["stopped"] = True
            stop()

        ansi_re = getattr(sys.modules.get("logclean"), "ANSI_RE", re.compile(r"\x1b\[[0-9;?]{0,20}[A-Za-z]"))

        def on_line(line: str) -> None:
            text = mask(ansi_re.sub("", line.strip()))[0]
            if not text:
                return
            if "Application startup complete" in text:
                state["started"] = True
            shown = _display_line(text)
            state["last_line"] = shown
            if _ERRORISH_RE.search(text):
                state["last_err"] = shown

        q: queue.Queue = queue.Queue()
        threading.Thread(target=_pump, args=(proc.stdout, q, True), daemon=True).start()
        _consume(engine, q, raw, on_interrupt, on_line, None)
    finally:
        try:
            group_alive = proc.poll() is None if os.name == "nt" else live_run._group_alive(proc)
            if group_alive and not any(th.is_alive() for th in stopper):
                if stop is not None:
                    stop()
                else:
                    live_run.stop_child(proc)
            for th in stopper:
                while th.is_alive():
                    try:
                        th.join()
                    except KeyboardInterrupt:
                        pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                live_run.stop_child(proc)
                proc.wait(timeout=5)
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
    code = proc.returncode
    elapsed = time.monotonic() - t0
    return {
        "exit_code": code,
        "ended": datetime.datetime.now(),
        "early": not state["stopped"] and (not state["started"] or elapsed < EARLY_EXIT_SEC),
        "user_stopped": state["stopped"],
        "last_err": state["last_err"],
        "last_line": state["last_line"],
    }


def _exit_diagnosis(logclean: Any, info: dict[str, Any], port: int | None, pre_diag: str) -> str:
    last = info["last_err"] or info["last_line"]
    parts = [logclean.diagnose(last), live_run.import_failure_hint(last, Path.cwd(), _child_sys_path())]
    if port is not None and _PORT_CONFLICT_RE.search(last):
        parts.append(f"직접 확인: {live_run.port_check_hint(port)}")
    parts.append(pre_diag)
    seen: list[str] = []
    for p in parts:
        if p and p not in seen:
            seen.append(p)
    return "\n   ".join(seen)


def _bridge_session(
    logclean: Any,
    root: Path,
    studio_url: str,
    argv: list[str],
    port: int | None,
    pre_diag: str,
    console: Any,
    *,
    view: str,
    save: str | None,
    threshold: int,
    window_sec: float,
    level_feed: bool,
) -> int:
    engine_cls = _make_notifying_engine_class(logclean.LogCleanerEngine)
    mask = getattr(logclean, "mask_line", None) or logclean.mask_sensitive
    may_save = save in ("clean", "raw") or (save is None and console is not None)

    # 파이프로 다른 프로그램에 넘길 때는 색상 코드를 끕니다 (터미널일 때만 색상)
    logclean.Color.ENABLED = sys.stdout.isatty()
    engine = engine_cls(
        root=root,
        studio_url=studio_url,
        stream_mode=True,
        show_all=view == "all",
        threshold=threshold,
        window_sec=window_sec,
        level_feed=level_feed,
    )
    engine.bridge_python = not argv
    started_at = datetime.datetime.now()
    real_stdout = sys.stdout
    tee = _CleanTee(real_stdout, logclean.ANSI_RE) if may_save else None
    raw: _RawRecorder | None = None
    old_signals: dict[Any, Any] = {}
    try:
        raw = _RawRecorder(mask, logclean.ANSI_RE) if may_save else None
        if (argv or raw is not None) and threading.current_thread() is threading.main_thread():
            def _stop_on_signal(signum: int, _frame: Any) -> None:
                for other in old_signals:  # 정리 중 같은 신호가 또 와도 끊기지 않게
                    signal.signal(other, signal.SIG_IGN)
                raise SystemExit(128 + signum)

            for name in (("SIGTERM",) if os.name == "nt" else ("SIGTERM", "SIGHUP")):
                sig = getattr(signal, name, None)
                if sig is None:
                    continue
                try:
                    old_signals[sig] = signal.signal(sig, _stop_on_signal)
                except (ValueError, OSError):
                    pass
        info: dict[str, Any] | None = None
        command = live_run.display_command(argv) if argv else ""
        if command:
            command = mask(command)[0]
            command = re.sub(
                r"(--ssl-keyfile-password(?:=|\s+))(?:\"[^\"]*\"|'[^']*'|[^\s]+)",
                r"\1[MASKED]", command,
            )
        if tee is not None:
            sys.stdout = tee
        try:
            print(f"🔴 실시간 로그 정제 + 지도 점멸 브리지 시작 (대상 스튜디오: {studio_url})", flush=True)
            try:
                if argv:
                    print(f"▶ 실행: {command}", flush=True)
                    info = _run_child(engine, argv, raw, mask)
                else:
                    q: queue.Queue = queue.Queue()
                    threading.Thread(target=_pump, args=(sys.stdin, q, False), daemon=True).start()
                    _consume(engine, q, raw, lambda: None, None, DRAIN_SEC)
            finally:
                engine.close()
                engine.finish()  # 남은 Traceback을 종료 안내·요약보다 먼저 이벤트로
                mark = len(tee.parts) if tee is not None else 0
                if info is not None:
                    _print_exit(logclean, engine, info, port, pre_diag, studio_url)
                engine.print_summary()
                if engine._pending_dropped:
                    print(f"[live_errors] 수준별 로그 대기열 초과로 {engine._pending_dropped}건 건너뜀", file=sys.stderr)
        finally:
            sys.stdout = real_stdout

        if argv and info is None:
            return 2
        if tee is not None and raw is not None:
            choice = save
            if choice is None:
                ans = live_run.ask_choice(console, SAVE_MENU, ("1", "2", "3"), "3")
                choice = {"1": "clean", "2": "raw"}.get(ans, "none")
            if choice in ("clean", "raw"):
                fields: dict[str, Any] = {
                    "started_at": started_at.strftime("%Y-%m-%d %H:%M:%S"),
                    "ended_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "mode": "run" if argv else "pipe",
                    "root": str(root),
                    "view": view,
                }
                if info is not None:
                    fields.update(run_command=command, exit_code=info["exit_code"])
                _save_session(
                    choice, started_at, fields, engine.summary_dict(),
                    "".join(tee.parts[mark:]), "".join(tee.parts[:mark]), tee.dropped, raw,
                )
            raw.discard()
        if info is not None and not info["user_stopped"]:
            return info["exit_code"]
        return 0
    finally:
        for sig, handler in old_signals.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass
        if raw is not None:
            raw.discard()


def _print_exit(logclean: Any, engine: Any, info: dict[str, Any], port: int | None, pre_diag: str, studio_url: str) -> None:
    clock = info["ended"].strftime("%H:%M:%S")
    code = info["exit_code"]
    if info["early"]:
        print(f"\n⛔ 서버가 시작 직후 종료되었습니다 ({clock}, 종료 코드 {code})")
    else:
        print(f"\n⏹ 서버가 종료되었습니다 ({clock}, 종료 코드 {code})")
    if info["last_err"]:
        print(f"   마지막 오류: {info['last_err'][:300]}")
    elif info["last_line"]:
        print(f"   마지막 줄: {info['last_line'][:300]}")
    if not info["early"]:
        return
    diag = _exit_diagnosis(logclean, info, port, pre_diag)
    if diag:
        print(f"   진단: {diag}")
    payload = {
        "severity": "ERROR",
        "category": "RUN",
        "title": f"서버가 시작 직후 종료됨 (종료 코드 {code})",
        "file": "",
        "line": 0,
        "code_line": (info["last_err"] or info["last_line"])[:180],
        "request_ctx": "",
        "diagnosis": diag,
    }
    try:
        engine._notify_error(payload, studio_url)
    except Exception:
        pass  # 스튜디오가 꺼져 있으면 조용히 넘어갑니다


def _save_session(
    choice: str,
    started_at: datetime.datetime,
    fields: dict[str, Any],
    summary: dict[str, Any],
    report_text: str,
    clean_text: str,
    clean_dropped: bool,
    raw: _RawRecorder,
) -> None:
    try:
        base = _ensure_reports_dir()
        stamp = started_at.strftime("%Y%m%d-%H%M%S")
        n = 1
        while True:
            out = base / (stamp if n == 1 else f"{stamp}-{n}")
            try:
                out.mkdir()
                break
            except FileExistsError:
                n += 1
        head = [
            f"시작: {fields['started_at']}",
            f"종료: {fields['ended_at']}",
            f"모드: {fields['mode']}",
        ]
        if "run_command" in fields:
            head += [f"실행 명령: {fields['run_command']}", f"종료 코드: {fields['exit_code']}"]
        head += [f"--root: {fields['root']}", f"보기 방식: {fields['view']}", f"처리 줄 수: {summary.get('total_lines', 0)}"]
        if raw.skipped:
            head.append(f"원본 로그가 50MB를 넘어 이후 {raw.skipped}줄은 저장하지 않음")
        if clean_dropped:
            head.append("정제 로그가 상한을 넘어 이후 출력은 저장하지 않음")
        (out / "report.txt").write_text("\n".join(head) + "\n" + report_text, encoding="utf-8")
        (out / "summary.json").write_text(
            json.dumps({**summary, **fields, "raw_skipped_lines": raw.skipped}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if choice == "clean":
            (out / "clean.log").write_text(clean_text, encoding="utf-8")
        else:
            raw.close()
            if raw.path is None:
                raise OSError("원본 로그 임시 파일이 없습니다")
            os.replace(raw.path, out / "raw.log")
        print(f"💾 저장했습니다: {out}", file=sys.stderr)
    except OSError as exc:
        print(f"⚠️ 로그를 저장하지 못했습니다: {exc}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="실시간 에러 저장소 & logclean 점멸 브리지")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pipe", action="store_true", help="stdin 로그를 logclean으로 정제하며 스튜디오로 전송")
    mode.add_argument("--run", metavar="CMD", help='uvicorn 명령을 직접 실행하며 정제 (예: --run "uvicorn app.main:app --port 8000 --reload")')
    parser.add_argument("--view", choices=("clean", "all"), help="로그 보기 방식 (clean=오류·경고만, all=정상 요청까지). 주면 시작 메뉴를 건너뜀")
    parser.add_argument("--save", choices=("clean", "raw", "none"), help="종료 시 저장 방식. 주면 종료 메뉴를 건너뜀")
    parser.add_argument("--no-menu", action="store_true", help="시작·종료 메뉴를 모두 끄고 기본값 사용")
    parser.add_argument("--studio", default="http://127.0.0.1:8765", help="FastAPI 구조 분석기 주소 (기본 127.0.0.1:8765)")
    parser.add_argument("--all", action="store_true", help="정상 200 OK 요청도 함께 출력 (--view all과 같음)")
    parser.add_argument("--self-test", action="store_true", help="로컬 저장소/경로 파싱 셀프 테스트")
    parser.add_argument("--test-notify", action="store_true", help="실행 중인 스튜디오 지도로 테스트 에러 1건 발사")
    parser.add_argument("--test-logs", action="store_true", help="실행 중인 스튜디오로 5개 수준 테스트 로그 발사")
    parser.add_argument("--no-level-feed", action="store_true", help="--pipe 모드에서 수준별 로그 전송 비활성화")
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

    if args.test_logs:
        req_id = "testreq12345"
        sample_entries = [
            {"level": "DEBUG", "logger": "app.routers.books", "message": "도서 목록 쿼리 시작", "request_id": req_id},
            {"level": "INFO", "logger": "app.request", "message": "GET /books 200 (12ms)", "request_id": req_id},
            {"level": "WARNING", "logger": "app.routers.books", "message": "재고 부족 도서 조회됨", "request_id": req_id},
            {"level": "ERROR", "logger": "app.services.book_service", "message": "도서 저장 중 DB 오류", "request_id": req_id},
            {"level": "CRITICAL", "logger": "app.database", "message": "DB 연결 풀 고갈 시뮬레이션", "request_id": req_id},
        ]
        ok = post_logs_to_studio(sample_entries, args.studio)
        print("✅ 스튜디오로 5개 수준 테스트 로그 전송 완료!" if ok else f"⚠️ 스튜디오({args.studio})가 아직 켜져 있지 않습니다. run_studio.py 실행 후 다시 시도하세요.")
        return 0 if ok else 1

    if args.pipe or args.run is not None:
        target_root = Path(args.root).expanduser().resolve() if args.root else ROOT_DIR
        return run_pipe_bridge(
            target_root, args.studio, show_all=args.all, threshold=args.threshold, window_sec=args.window,
            level_feed=not args.no_level_feed,
            view=args.view, save=args.save, no_menu=args.no_menu, run_cmd=args.run,
        )

    parser.print_help()


if __name__ == "__main__":
    sys.exit(main() or 0)
