"""
devtools/live_run.py — live_errors.py --run 보조: 안전한 uvicorn 실행·포트 점검·종료 처리·실행 위치 진단

왜 따로 두나: 서브프로세스는 이 파일과 live_errors.py에서만, 아래 세 용도로만 씁니다.
  ① 사용자가 --run으로 적은 uvicorn 실행(항상 [sys.executable, "-m", "uvicorn", ...], 셸 없이)
  ② 포트 점유 PID 조회(고정 인자 lsof / netstat / tasklist, 3초 제한)
  ③ Windows --reload 프로세스 트리 정리(taskkill /T)
진단 함수는 입력(cwd, sys.path, 환경 정보)만 보고 문자열을 돌려주는 순수 함수이며,
대상 앱 코드는 실행하지 않습니다(PathFinder.find_spec으로 최상위 이름의 위치만 찾음).
"""

from __future__ import annotations

import csv
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
from importlib.machinery import PathFinder
from pathlib import Path
from typing import Any, Callable, Optional

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
PYTHON_NAMES = ("python", "python3", "py", "python.exe", "python3.exe", "py.exe")
APP_ARG_RE = re.compile(r"^[\w.]+:[\w.]+$")
IMPORT_FAIL_RE = re.compile(r"Could not import module \"([\w.]+)\"|No module named '([\w.]+)'")


def _is_nt(nt: Optional[bool]) -> bool:
    return os.name == "nt" if nt is None else nt


# ---------------------------------------------------------------------------
# 1. 명령 분해 · 허용 명령 · 호스트/포트
# ---------------------------------------------------------------------------
def build_uvicorn_argv(cmd: str, nt: Optional[bool] = None) -> tuple[list[str], str]:
    """--run 문자열 → ([sys.executable, "-m", "uvicorn", ...], 오류 문구). 오류가 있으면 목록은 비어 있습니다."""
    nt = _is_nt(nt)
    try:
        tokens = shlex.split(cmd or "", posix=not nt)
    except ValueError:
        return [], "--run 명령을 나눌 수 없습니다. 따옴표 짝을 확인하세요."
    if nt:
        tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in tokens]
    if not tokens:
        return [], "--run 뒤에 실행할 uvicorn 명령을 적으세요."
    name = re.split(r"[\\/]", tokens[0])[-1].lower()
    if name in ("uvicorn", "uvicorn.exe"):
        rest = tokens[1:]
    elif (name in PYTHON_NAMES or tokens[0] == sys.executable) and tokens[1:3] == ["-m", "uvicorn"]:
        rest = tokens[3:]
    else:
        return [], (
            "--run에는 uvicorn 실행 명령만 쓸 수 있습니다. "
            '예: --run "uvicorn app.main:app --port 8000 --reload"'
        )
    return [sys.executable, "-m", "uvicorn", *rest], ""


def _opt(args: list[str], name: str) -> Optional[str]:
    for i, tok in enumerate(args):
        if tok == name and i + 1 < len(args):
            return args[i + 1]
        if tok.startswith(name + "="):
            return tok.split("=", 1)[1]
    return None


def parse_bind(args: list[str]) -> tuple[str, Optional[int], str]:
    """uvicorn 인자 → (host, port 또는 None(점검 생략), 오류 문구)."""
    hosts = []
    for i, tok in enumerate(args):
        if tok == "--host":
            hosts.append(args[i + 1] if i + 1 < len(args) else "")
        elif tok.startswith("--host="):
            hosts.append(tok.split("=", 1)[1])
    host = hosts[-1] if hosts else "127.0.0.1"
    if any(value not in LOOPBACK_HOSTS for value in hosts):
        return host, None, "--host는 127.0.0.1, localhost, ::1 만 허용합니다(이 컴퓨터에서만 접속하도록)."
    ports = []
    for i, tok in enumerate(args):
        if tok == "--port":
            ports.append(args[i + 1] if i + 1 < len(args) else "")
        elif tok.startswith("--port="):
            ports.append(tok.split("=", 1)[1])
    raw = ports[-1] if ports else "8000"
    try:
        port = int(raw)
    except ValueError:
        return host, None, f"--port 값이 숫자가 아닙니다: {raw}"
    if not 1 <= port <= 65535:
        return host, None, "--port는 1~65535 범위여야 합니다."
    if any(a in ("--uds", "--fd") or a.startswith(("--uds=", "--fd=")) for a in args):
        return host, None, ""
    return host, port, ""


def app_module(args: list[str]) -> str:
    """uvicorn 인자에서 'app.main:app' 형태의 첫 인자의 모듈 부분."""
    for tok in args:
        if APP_ARG_RE.match(tok):
            return tok.split(":", 1)[0]
    return ""


def port_free(host: str, port: int) -> bool:
    """run_studio._port_free와 같은 바인드 시도. POSIX는 uvicorn처럼 SO_REUSEADDR를 켭니다."""
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    addr = "::1" if host == "::1" else "127.0.0.1"
    with socket.socket(family, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((addr, port))
            return True
        except OSError:
            return False


def _run_fixed(runner: Callable[..., Any], argv: list[str]) -> str:
    try:
        res = runner(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return res.stdout or ""


def find_port_owner(port: int, nt: Optional[bool] = None, runner: Callable[..., Any] = subprocess.run) -> str:
    """포트를 LISTEN 중인 프로그램 → 'PID 123 (name)'. 알 수 없으면 빈 문자열."""
    if _is_nt(nt):
        pid = ""
        for line in _run_fixed(runner, ["netstat", "-ano", "-p", "TCP"]).splitlines():
            cols = line.split()
            if len(cols) >= 5 and cols[3].upper() == "LISTENING" and cols[1].endswith(f":{port}"):
                pid = cols[4]
                break
        if not pid.isdigit():
            return ""
        out = _run_fixed(runner, ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
        rows = [r for r in csv.reader(out.splitlines()) if len(r) >= 2 and r[1] == pid]
        return f"PID {pid} ({rows[0][0]})" if rows else f"PID {pid}"
    pid = name = ""
    for line in _run_fixed(runner, ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc"]).splitlines():
        if line.startswith("p") and not pid:
            pid = line[1:]
        elif line.startswith("c") and pid and not name:
            name = line[1:]
    if not pid.isdigit():
        return ""
    return f"PID {pid} ({name})" if name else f"PID {pid}"


def port_check_hint(port: int, nt: Optional[bool] = None) -> str:
    return f"netstat -ano | findstr :{port}" if _is_nt(nt) else f"lsof -nP -iTCP:{port} -sTCP:LISTEN"


def port_busy_message(port: int, owner: str, nt: Optional[bool] = None) -> str:
    return (
        f"⚠️ {port}번 포트를 이미 다른 프로그램이 쓰고 있어 서버를 시작하지 않았습니다.\n"
        f"   {owner or 'PID를 확인하지 못했습니다'}\n"
        f"   ▶ 그 프로그램을 끄거나(docker compose down 등) --port {port + 1} 처럼 다른 포트를 쓰세요.\n"
        f"   ▶ 직접 확인: {port_check_hint(port, nt)}"
    )


def display_command(argv: list[str], nt: Optional[bool] = None) -> str:
    return subprocess.list2cmdline(argv) if _is_nt(nt) else shlex.join(argv)


# ---------------------------------------------------------------------------
# 2. 자식 실행 · 종료
# ---------------------------------------------------------------------------
def child_env(base: Optional[dict[str, str]] = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    for key in ("UVICORN_HOST", "UVICORN_PORT", "UVICORN_UDS", "UVICORN_FD"):
        env.pop(key, None)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def start_child(argv: list[str], nt: Optional[bool] = None) -> subprocess.Popen:
    """자식을 새 프로세스 그룹으로 띄웁니다(Ctrl+C를 브리지가 받아 그룹 전체에 전달하기 위해)."""
    kw: dict[str, Any] = {}
    if _is_nt(nt):
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=child_env(), **kw
    )


def _group_alive(proc: Any) -> bool:
    proc.poll()  # 끝난 자식(좀비)을 거둬야 그룹이 비었는지 알 수 있습니다
    try:
        os.killpg(proc.pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def stop_child(proc: Any, nt: Optional[bool] = None, runner: Callable[..., Any] = subprocess.run) -> None:
    """POSIX: 그룹에 SIGINT → 5초 → SIGTERM → 3초 → SIGKILL. Windows: CTRL_BREAK → 5초 → taskkill /T /F."""
    if _is_nt(nt):
        try:
            proc.send_signal(getattr(signal, "CTRL_BREAK_EVENT", 1))
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            pass
        _run_fixed(runner, ["taskkill", "/PID", str(proc.pid), "/T", "/F"])
        return
    for sig, secs in ((signal.SIGINT, 5.0), (signal.SIGTERM, 3.0), (signal.SIGKILL, 3.0)):
        if not _group_alive(proc):
            return
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        deadline = time.monotonic() + secs
        while time.monotonic() < deadline:
            if not _group_alive(proc):
                return
            time.sleep(0.1)


# ---------------------------------------------------------------------------
# 3. 실행 위치 · 가로채기 · 가상환경 진단 (순수 함수)
# ---------------------------------------------------------------------------
def activate_hint(nt: Optional[bool] = None) -> str:
    if _is_nt(nt):
        return "가상환경 켜기: .venv\\Scripts\\activate   (PowerShell: .venv\\Scripts\\Activate.ps1)"
    return "가상환경 켜기: source .venv/bin/activate"


def uvicorn_installed(sys_path: list[str]) -> bool:
    return PathFinder.find_spec("uvicorn", sys_path) is not None


def module_file_diagnosis(module: str, cwd: Path) -> str:
    """'app.main' → cwd/app/main.py 또는 cwd/app/main/__init__.py 가 없으면 안내."""
    if not module:
        return ""
    rel = Path(*module.split("."))
    if (cwd / rel.with_suffix(".py")).is_file() or (cwd / rel / "__init__.py").is_file():
        return ""
    return (
        f"현재 폴더({cwd})에 {rel.as_posix()}.py가 없습니다. "
        f"프로젝트 최상위({module.split('.')[0]} 폴더가 보이는 곳)에서 실행했는지 확인하세요."
    )


def hijack_diagnosis(module: str, cwd: Path, sys_path: list[str], bridge_python: bool = False) -> str:
    """최상위 이름을 내 폴더가 아니라 설치된 패키지가 가로챘는지 (모듈 코드는 실행하지 않음)."""
    top = (module or "").split(".")[0]
    if not top:
        return ""
    try:
        spec = PathFinder.find_spec(top, [str(cwd)] + [p for p in sys_path if p])
    except (ImportError, ValueError, OSError):
        return ""
    origin = getattr(spec, "origin", None) if spec else None
    if not origin or origin in ("namespace", "built-in", "frozen"):
        return ""
    try:
        Path(origin).resolve().relative_to(cwd.resolve())
        return ""
    except ValueError:
        pass
    lines = [
        f"'{top}' 이름을 내 프로젝트 폴더가 아니라 설치된 패키지가 가로챘습니다."
        + (" (브리지를 실행한 파이썬 기준)" if bridge_python else ""),
        f"   찾은 위치: {origin}",
        f"   ▶ pip uninstall {top}   (필요 없는 패키지라면)",
    ]
    if (cwd / top).is_dir() and not (cwd / top / "__init__.py").exists():
        lines.append(f"   ▶ 내 프로젝트의 {top} 폴더에 __init__.py가 없습니다(네임스페이스 패키지라 설치된 패키지에 밀립니다).")
    lines.append(f"   ▶ 내 프로젝트의 {top} 폴더에 빈 __init__.py 를 만드세요 (같은 이름 충돌을 줄입니다)")
    return "\n".join(lines)


def import_failure_hint(text: str, cwd: Path, sys_path: list[str], bridge_python: bool = False) -> str:
    """로그 실패 줄(Could not import module / No module named) → 위치·가로채기 진단. 해당 없으면 빈 문자열."""
    m = IMPORT_FAIL_RE.search(text or "")
    if not m:
        return ""
    if m.group(1):
        module = m.group(1)
        return hijack_diagnosis(module, cwd, sys_path, bridge_python) or module_file_diagnosis(module, cwd)
    top = m.group(2).split(".")[0]
    if (cwd / top).exists() or (cwd / f"{top}.py").exists():
        return ""
    return f"현재 폴더({cwd})에 {top} 폴더나 {top}.py가 없습니다. 내 코드라면 프로젝트 최상위에서 실행했는지 확인하세요."


def nesting_warning(root: Path, cwd: Path, devtools_dir: Path) -> str:
    d = devtools_dir.resolve()
    if root.resolve() == d or cwd.resolve() == d or (root / "devtools" / "devtools").is_dir():
        return (
            "devtools 폴더 안에서 실행한 것 같습니다. "
            "한 단계 위(프로젝트 최상위)에서 `python devtools/live_errors.py ...`로 실행하세요."
        )
    return ""


def venv_warning(
    prefix: str, base_prefix: str, virtual_env: str, uvicorn_path: str, nt: Optional[bool] = None
) -> str:
    """--pipe 시작 점검: 켜진 가상환경 밖의 uvicorn, 또는 가상환경이 꺼져 있음."""
    venv = virtual_env or (prefix if prefix != base_prefix else "")
    if not venv:
        return "가상환경(.venv)이 꺼져 있습니다. " + activate_hint(nt)
    if uvicorn_path:
        try:
            Path(uvicorn_path).resolve().relative_to(Path(venv).resolve())
        except ValueError:
            return f"PATH의 uvicorn이 현재 .venv 밖에 있습니다: {uvicorn_path}. `python -m uvicorn ...`을 쓰세요."
    return ""


# ---------------------------------------------------------------------------
# 4. 콘솔 입력 (메뉴 공통) — 테스트에서 open_console을 바꿔 끼웁니다
# ---------------------------------------------------------------------------
def open_console() -> Optional[Any]:
    """파이프로 stdin이 막혀 있어도 키보드에서 직접 읽을 콘솔. 없으면 None."""
    try:
        if os.name == "nt":
            return open("CONIN$", encoding="utf-8", errors="replace")
        return open("/dev/tty", encoding="utf-8", errors="replace")
    except OSError:
        return None


def ask_choice(console: Any, prompt: str, valid: tuple[str, ...], default: str) -> str:
    """메뉴는 stderr로. 빈 입력·EOF·Ctrl+C = 기본값, 잘못된 입력은 한 번만 다시 묻습니다."""
    for attempt in range(2):
        print(prompt if attempt == 0 else f"{valid} 중에서 골라 주세요:", file=sys.stderr, end=" ", flush=True)
        try:
            answer = console.readline()
        except (KeyboardInterrupt, OSError, ValueError):
            answer = ""
        if not answer:
            print(file=sys.stderr)
            return default
        answer = answer.strip()
        if not answer:
            return default
        if answer in valid:
            return answer
    return default
