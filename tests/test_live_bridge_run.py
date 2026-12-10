"""live_errors.py --run·메뉴·저장·실행 진단 테스트 (live_run.py 포함).

자식 프로세스는 sys.executable로 띄우는 작은 가짜 서버 스크립트(임시 폴더)를 씁니다.
실제 uvicorn 통합 테스트는 1개이며 uvicorn이 없으면 건너뜁니다. 저장소 밖에 파일을 남기지 않습니다.
"""
from __future__ import annotations

import _thread
import contextlib
import io
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
sys.path.insert(0, str(DEVTOOLS))

import live_errors  # noqa: E402
import live_run  # noqa: E402

ALL_IFACES = ".".join(["0"] * 4)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _BridgeCase(unittest.TestCase):
    """임시 폴더로 cwd·저장 위치를 옮기고, 스튜디오 전송은 가로채 기록합니다."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.reports = self.tmp / "live_reports"
        self.notified: list[dict] = []
        self._old_cwd = os.getcwd()
        os.chdir(self.tmp)
        for p in (
            mock.patch.object(live_errors, "REPORTS_DIR", self.reports),
            mock.patch.object(live_errors, "notify_studio", lambda payload, url="": self.notified.append(payload) or True),
            mock.patch.object(live_run, "open_console", lambda: None),
        ):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        os.chdir(self._old_cwd)
        self._tmp.cleanup()

    def bridge(self, stdin_text: str | None = None, **kw) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        stdin = io.StringIO(stdin_text) if stdin_text is not None else sys.stdin
        with mock.patch.object(sys, "stdin", stdin), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = live_errors.run_pipe_bridge(self.tmp, "http://127.0.0.1:1", level_feed=False, **kw)
        return code, out.getvalue(), err.getvalue()

    def saved_dirs(self) -> list[Path]:
        if not self.reports.exists():
            return []
        return sorted(p for p in self.reports.iterdir() if p.is_dir() and not p.name.startswith("."))


TEXT_LOG = (
    'INFO:     127.0.0.1:5000 - "GET /books/1 HTTP/1.1" 200 OK\n'
    'INFO:     127.0.0.1:5000 - "GET /books/abc HTTP/1.1" 422 Unprocessable Entity\n'
    "INFO:     login password=FAKE-secret-pass-0000 ok\n"
)


class RunCommandTests(_BridgeCase):
    """T-B1 인자 분해·허용 명령·호스트 제한"""

    def test_split_keeps_quotes_and_windows_paths(self):
        argv, err = live_run.build_uvicorn_argv('uvicorn app.main:app --app-dir "my proj" --port 8001')
        self.assertEqual(err, "")
        self.assertEqual(argv[:3], [sys.executable, "-m", "uvicorn"])
        self.assertIn("my proj", argv)
        argv, err = live_run.build_uvicorn_argv(r'python -m uvicorn app.main:app --app-dir "C:\proj dir\src"', nt=True)
        self.assertEqual(err, "")
        self.assertEqual(argv[3:], ["app.main:app", "--app-dir", r"C:\proj dir\src"])
        argv, _ = live_run.build_uvicorn_argv(r"C:\proj\.venv\Scripts\uvicorn.exe app.main:app", nt=True)
        self.assertEqual(argv[:3], [sys.executable, "-m", "uvicorn"])

    def test_rejects_other_commands(self):
        for cmd in ("bash -c 'rm -rf /'", "python app.py", "python -m pip install x", ""):
            argv, err = live_run.build_uvicorn_argv(cmd)
            self.assertEqual(argv, [], cmd)
            self.assertTrue(err, cmd)
        with mock.patch.object(live_run, "start_child") as start:
            code, _, err = self.bridge(run_cmd="ls -la", no_menu=True)
        self.assertEqual(code, 2)
        self.assertIn("uvicorn", err)
        start.assert_not_called()

    def test_rejects_non_loopback_host(self):
        with mock.patch.object(live_run, "start_child") as start:
            code, out, err = self.bridge(run_cmd=f"uvicorn app.main:app --host {ALL_IFACES}", no_menu=True)
        self.assertEqual(code, 2)
        start.assert_not_called()
        self.assertNotIn(ALL_IFACES, out + err)
        for host in ("127.0.0.1", "localhost", "::1"):
            self.assertEqual(live_run.parse_bind(["--host", host, "--port", "9"])[2], "")
        self.assertEqual(live_run.parse_bind(["--uds", "/tmp/x.sock"])[1], None)
        self.assertEqual(live_run.parse_bind(["--port=9001"])[1], 9001)

    def test_bind_checks_every_host_uses_last_port_and_clears_uvicorn_env(self):
        for args in (
            ["--host", "127.0.0.1", "--host", "192.0.2.1"],
            ["--host=", "--host", "localhost"],
            ["--host", "127.0.0.1", "--host="],
        ):
            self.assertTrue(live_run.parse_bind(args)[2])
        self.assertTrue(live_run.parse_bind(["--host", ""])[2])
        self.assertEqual(live_run.parse_bind(["--port", "8001", "--port=9001"])[1], 9001)
        for port in ("0", "65536", "-1"):
            self.assertIn("1~65535", live_run.parse_bind(["--port", port])[2])
        env = live_run.child_env({key: "x" for key in (
            "UVICORN_HOST", "UVICORN_PORT", "UVICORN_UDS", "UVICORN_FD", "KEEP",
        )})
        self.assertEqual(env, {"KEEP": "x", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"})

    def test_no_shell_true_in_subprocess_files(self):
        for name in ("live_errors.py", "live_run.py"):
            text = (DEVTOOLS / name).read_text(encoding="utf-8")
            self.assertNotIn("shell" + "=True", text, name)
            self.assertNotIn(ALL_IFACES, text, name)


class PortTests(_BridgeCase):
    """T-B2 포트 사용 중이면 실행하지 않음"""

    def test_busy_port_does_not_start_child(self):
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            port = busy.getsockname()[1]
            with mock.patch.object(live_run, "start_child") as start, \
                    mock.patch.object(live_run, "find_port_owner", return_value=""):
                code, _, err = self.bridge(run_cmd=f"uvicorn app.main:app --port {port}", no_menu=True)
        self.assertEqual(code, 2)
        start.assert_not_called()
        self.assertIn(f"{port}번 포트를 이미", err)
        self.assertIn("PID를 확인하지 못했습니다", err)
        self.assertIn("직접 확인:", err)

    def test_owner_lookup_posix_and_windows(self):
        calls = []

        def fake(argv, **_kw):
            calls.append(argv)
            if argv[0] == "lsof":
                return subprocess.CompletedProcess(argv, 0, "p4242\ncpython3.13\n", "")
            if argv[0] == "netstat":
                out = (
                    f"  TCP    127.0.0.1:8000     {ALL_IFACES}:0   LISTENING   777\n"
                    + "  TCP    127.0.0.1:9000     127.0.0.1:0   LISTENING   1\n"
                )
                return subprocess.CompletedProcess(argv, 0, out, "")
            return subprocess.CompletedProcess(argv, 0, '"com.docker.backend.exe","777","Console","1","10 K"\n', "")

        self.assertEqual(live_run.find_port_owner(8000, nt=False, runner=fake), "PID 4242 (python3.13)")
        self.assertEqual(live_run.find_port_owner(8000, nt=True, runner=fake), "PID 777 (com.docker.backend.exe)")
        self.assertEqual(calls[0], ["lsof", "-nP", "-iTCP:8000", "-sTCP:LISTEN", "-Fpc"])
        self.assertEqual(calls[2], ["tasklist", "/FI", "PID eq 777", "/FO", "CSV", "/NH"])

        def broken(argv, **_kw):
            raise FileNotFoundError(argv[0])

        self.assertEqual(live_run.find_port_owner(8000, nt=False, runner=broken), "")
        self.assertEqual(live_run.find_port_owner(8000, nt=True, runner=broken), "")

    def test_port_hint_follows_os(self):
        self.assertIn("netstat -ano | findstr :8000", live_run.port_check_hint(8000, nt=True))
        self.assertIn("lsof -nP -iTCP:8000 -sTCP:LISTEN", live_run.port_check_hint(8000, nt=False))


FAKE_UVICORN_EXIT = (
    "import sys\n"
    'print("INFO:     Will watch for changes", flush=True)\n'
    'print(\'ERROR:    Error loading ASGI app. Could not import module "app.main".\', flush=True)\n'
    "sys.exit(3)\n"
)


class ChildTests(_BridgeCase):
    """T-B3 즉시 종료 감지 / T-B4 자식 환경 / T-B5 종료 처리"""

    def test_immediate_exit_is_reported_and_notified(self):
        (self.tmp / "uvicorn").mkdir()
        (self.tmp / "uvicorn" / "__init__.py").write_text("", encoding="utf-8")
        (self.tmp / "uvicorn" / "__main__.py").write_text(FAKE_UVICORN_EXIT, encoding="utf-8")
        # 다른 테스트가 sys.path에 남긴 픽스처 app 패키지가 가로채기로 진단되지 않게 저장소 경로를 뺍니다
        clean_path = [p for p in sys.path if p and not os.path.abspath(p).startswith(str(REPO))]
        with mock.patch.object(live_errors, "_child_sys_path", lambda: clean_path):
            code, out, err = self.bridge(run_cmd=f"uvicorn app.main:app --port {_free_port()}", no_menu=True)
        self.assertEqual(code, 3)
        self.assertIn("⛔ 서버가 시작 직후 종료되었습니다", out)
        self.assertRegex(out, r"\(\d{2}:\d{2}:\d{2}, 종료 코드 3\)")
        self.assertIn('마지막 오류: Error loading ASGI app. Could not import module "app.main".', out)
        self.assertIn("app/main.py가 없습니다", out)
        self.assertLess(out.index("⛔"), out.index("요약 리포트"))
        self.assertIn("▶ 실행:", out)
        runs = [p for p in self.notified if p.get("category") == "RUN"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["title"], "서버가 시작 직후 종료됨 (종료 코드 3)")
        self.assertEqual(runs[0]["severity"], "ERROR")
        self.assertIn("app/main.py", err)  # 시작 전 사전 점검 경고

    def test_child_env_unbuffered(self):
        env = live_run.child_env({"A": "1"})
        self.assertEqual((env["PYTHONUNBUFFERED"], env["PYTHONIOENCODING"], env["A"]), ("1", "utf-8", "1"))
        proc = live_run.start_child([sys.executable, "-c",
                                     "import os;print(os.environ['PYTHONUNBUFFERED'], os.environ['PYTHONIOENCODING'])"])
        out, _ = proc.communicate(timeout=10)
        self.assertEqual(out.decode().split(), ["1", "utf-8"])

    @unittest.skipIf(os.name == "nt", "POSIX 프로세스 그룹 검사")
    def test_stop_kills_reloader_and_worker(self):
        script = self.tmp / "reloader.py"
        script.write_text(
            "import subprocess, sys, time\n"
            "w = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "print(w.pid, flush=True)\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        proc = live_run.start_child([sys.executable, str(script)])
        worker = int(proc.stdout.readline())
        live_run.stop_child(proc)
        self.assertIsNotNone(proc.poll())
        deadline = time.monotonic() + 5
        gone = False
        while time.monotonic() < deadline and not gone:
            try:
                os.kill(worker, 0)
                time.sleep(0.1)
            except ProcessLookupError:
                gone = True
        self.assertTrue(gone, "리로더 아래 작업 프로세스가 남았습니다")
        proc.stdout.close()

    def test_windows_branch_uses_ctrl_break_then_taskkill(self):
        sent, ran = [], []

        class FakeProc:
            pid = 4321

            def send_signal(self, sig):
                sent.append(sig)

            def wait(self, timeout=None):
                raise subprocess.TimeoutExpired("x", timeout)

        live_run.stop_child(
            FakeProc(), nt=True, runner=lambda argv, **kw: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", "")
        )
        self.assertEqual(sent, [getattr(signal, "CTRL_BREAK_EVENT", 1)])
        self.assertEqual(ran, [["taskkill", "/PID", "4321", "/T", "/F"]])


class MenuAndSaveTests(_BridgeCase):
    """T-C1/T-D1 콘솔 없음, T-D2 저장, T-D3 메뉴 입력, T-D4 Ctrl+C 뒤 남은 입력"""

    def test_run_ansi_line_and_command_secrets_are_masked(self):
        secret = "FAKE-run-secret-0000"
        proc = mock.Mock()
        proc.stdout = io.BytesIO((
            '\x1b[31m{"level":"ERROR","message":"ERROR password=' + secret + '"}\x1b[0m\n'
        ).encode())
        proc.poll.return_value = 0
        proc.returncode = 0
        proc.wait.return_value = 0
        with mock.patch.object(live_run, "start_child", return_value=proc), \
             mock.patch.object(live_run, "_group_alive", return_value=False):
            info = live_errors._run_child(
                type("Engine", (), {"feed_line": lambda self, line: None})(),
                [sys.executable], None, sys.modules["logclean"].mask_line,
            )
        self.assertNotIn(secret, repr(info))
        self.assertTrue(proc.stdout.closed)
        self.assertEqual(proc.wait.call_args.kwargs, {"timeout": 5})

        with mock.patch.object(live_run, "uvicorn_installed", return_value=True), \
             mock.patch.object(live_run, "port_free", return_value=True), \
             mock.patch.object(live_errors, "_run_child", return_value={
                 "exit_code": 0, "ended": live_errors.datetime.datetime.now(), "early": False,
                 "user_stopped": False, "last_err": "", "last_line": "",
             }), mock.patch.object(live_errors, "_print_exit"):
            code, out, err = self.bridge(
                run_cmd=f'uvicorn app.main:app --ssl-keyfile-password {secret} '
                        f'--header "Authorization: Bearer {secret}"',
                no_menu=True, save="clean",
            )
        saved = "".join(path.read_text(encoding="utf-8") for folder in self.saved_dirs() for path in folder.iterdir())
        self.assertEqual(code, 0, err)
        self.assertNotIn(secret, out + saved)
        self.assertIn("[MASKED]", out + saved)

    def test_raw_recorder_uses_private_temp_file_and_stops_after_limit(self):
        with mock.patch.object(live_errors, "REPORTS_DIR", self.reports), \
             mock.patch.object(live_errors, "RAW_LIMIT_BYTES", 5):
            raw = live_errors._RawRecorder(sys.modules["logclean"].mask_line, sys.modules["logclean"].ANSI_RE)
            self.assertEqual(raw.path.parent, self.reports / ".tmp")
            raw.write("abc\n")
            raw.write("123456\n")
            raw.write("x\n")
            self.assertEqual(raw.skipped, 2)
            raw.fh.flush()
            self.assertEqual(raw.path.read_text(encoding="utf-8"), "abc\n")
            path = raw.path
            raw.discard()
            self.assertFalse(path.exists())

    def test_run_cleanup_stops_surviving_group_and_waits_with_timeout(self):
        proc = mock.Mock()
        proc.pid = 123
        proc.stdout = io.BytesIO()
        proc.poll.return_value = 0
        proc.returncode = 0
        proc.wait.return_value = 0
        with mock.patch.object(live_run, "start_child", return_value=proc), \
             mock.patch.object(live_run, "_group_alive", return_value=True), \
             mock.patch.object(live_run, "stop_child") as stop:
            live_errors._run_child(
                type("Engine", (), {"feed_line": lambda self, line: None})(),
                [sys.executable], None, sys.modules["logclean"].mask_line,
            )
        stop.assert_called_once_with(proc)
        self.assertEqual(proc.wait.call_args.kwargs, {"timeout": 5})
        self.assertTrue(proc.stdout.closed)

    def test_pipe_drain_deadline_applies_while_lines_keep_arriving(self):
        class InterruptThenLine:
            calls = 0

            def get(self, timeout):
                self.calls += 1
                if self.calls == 1:
                    raise KeyboardInterrupt
                return "still arriving\n"

        class Engine:
            lines = 0

            def feed_line(self, line):
                self.lines += 1

        engine = Engine()
        with mock.patch.object(live_errors.time, "monotonic", side_effect=(0, 0, 11)), \
             contextlib.redirect_stderr(io.StringIO()):
            live_errors._consume(engine, InterruptThenLine(), None, lambda: None, None, 10)
        self.assertEqual(engine.lines, 1)

    def test_no_console_defaults_and_no_files(self):
        code, out, err = self.bridge(TEXT_LOG)
        self.assertEqual(code, 0)
        self.assertNotIn("[OK]", out)
        self.assertIn("[WARN:API]", out)
        self.assertNotIn("로그 보기 방식", out + err)
        self.assertFalse(self.reports.exists())

    def test_save_raw_and_clean(self):
        lines = [f'INFO:     127.0.0.1:5000 - "GET /n/{i} HTTP/1.1" 404 Not Found' for i in range(1499)]
        lines.append("INFO:     login password=FAKE-secret-pass-0000 ok")
        text = "\n".join(lines) + "\n"
        code, _, err = self.bridge(text, save="raw")
        self.assertEqual(code, 0)
        self.assertIn("저장했습니다", err)
        (saved,) = self.saved_dirs()
        self.assertRegex(saved.name, r"^\d{8}-\d{6}$")
        raw = (saved / "raw.log").read_text(encoding="utf-8")
        self.assertEqual(len(raw.splitlines()), 1500)
        self.assertNotIn("FAKE-secret-pass-0000", raw)
        self.assertIn("[MASKED]", raw)
        self.assertEqual((self.reports / ".gitignore").read_text(encoding="utf-8").strip(), "*")
        report = (saved / "report.txt").read_text(encoding="utf-8")
        self.assertIn("모드: pipe", report)
        self.assertIn("요약 리포트", report)
        self.assertNotIn("\x1b[", report)
        summary = json.loads((saved / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["total_lines"], 1500)
        self.assertEqual(summary["mode"], "pipe")
        self.assertEqual(list((self.reports / ".tmp").iterdir()), [])

        self.bridge(TEXT_LOG, save="clean")
        second = self.saved_dirs()[-1]
        clean = (second / "clean.log").read_text(encoding="utf-8")
        self.assertIn("[WARN:API] 클라이언트 오류 422", clean)
        self.assertNotIn("요약 리포트", clean)
        self.assertFalse((second / "raw.log").exists())

    def _with_console(self, answers: str) -> tuple[str, list[Path]]:
        with mock.patch.object(live_run, "open_console", lambda: io.StringIO(answers)):
            _, out, _ = self.bridge(TEXT_LOG)
        return out, self.saved_dirs()

    def test_menu_inputs(self):
        out, saved = self._with_console("2\n1\n")
        self.assertIn("[OK] GET /books/1", out)
        self.assertTrue((saved[-1] / "clean.log").exists())

        out, saved2 = self._with_console("\n2\n")
        self.assertNotIn("[OK]", out)
        self.assertTrue((saved2[-1] / "raw.log").exists())

        before = len(self.saved_dirs())
        out, saved3 = self._with_console("x\ny\n3\n")  # 잘못된 입력 두 번 → 기본값 1, 저장 안 함
        self.assertNotIn("[OK]", out)
        self.assertEqual(len(saved3), before)

        out, saved4 = self._with_console("9\n2\n")  # 한 번 다시 물어 2, 종료 메뉴는 EOF → 3
        self.assertIn("[OK]", out)
        self.assertEqual(len(saved4), before)

        out, saved5 = self._with_console("")
        self.assertNotIn("[OK]", out)
        self.assertEqual(len(saved5), before)

    def test_view_or_no_menu_skips_menu(self):
        asked = []
        with mock.patch.object(live_run, "ask_choice", lambda *a: asked.append(a) or "1"), \
                mock.patch.object(live_run, "open_console", lambda: io.StringIO("")):
            _, out, _ = self.bridge(TEXT_LOG, view="all", save="none")
            self.assertIn("[OK]", out)
            self.bridge(TEXT_LOG, no_menu=True)
            self.bridge(TEXT_LOG, show_all=True, save="none")
        self.assertEqual(asked, [])
        self.assertEqual(self.saved_dirs(), [])

    def test_keyboard_interrupt_keeps_reading_rest(self):
        lines = [f'INFO:     127.0.0.1:5000 - "GET /k/{i} HTTP/1.1" 404 Not Found\n' for i in range(10)]

        class InterruptingStdin:
            def __iter__(self):
                time.sleep(0.3)  # 메인 스레드가 읽기 루프에 들어간 뒤 Ctrl+C
                for i, line in enumerate(lines):
                    if i == 3:
                        _thread.interrupt_main()
                        time.sleep(0.5)
                    yield line

        out = io.StringIO()
        with mock.patch.object(sys, "stdin", InterruptingStdin()), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = live_errors.run_pipe_bridge(self.tmp, "http://127.0.0.1:1", level_feed=False)
        self.assertEqual(code, 0)
        self.assertIn("처리 줄: 10줄", out.getvalue())

    def test_drain_stops_after_timeout(self):
        release = threading.Event()
        self.addCleanup(release.set)

        class HangingStdin:
            def __iter__(self):
                yield "INFO:     first\n"
                time.sleep(0.3)
                _thread.interrupt_main()
                release.wait(30)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(live_errors, "DRAIN_SEC", 0.5), mock.patch.object(sys, "stdin", HangingStdin()), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = live_errors.run_pipe_bridge(self.tmp, "http://127.0.0.1:1", level_feed=False)
        self.assertEqual(code, 0)
        self.assertIn("읽기를 멈췄습니다", err.getvalue())
        self.assertIn("처리 줄: 1줄", out.getvalue())

    def test_ask_choice(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(live_run.ask_choice(io.StringIO("2\n"), "Q", ("1", "2"), "1"), "2")
            self.assertEqual(live_run.ask_choice(io.StringIO("\n"), "Q", ("1", "2"), "1"), "1")
            self.assertEqual(live_run.ask_choice(io.StringIO("a\nb\n"), "Q", ("1", "2"), "1"), "1")
            self.assertEqual(live_run.ask_choice(io.StringIO(""), "Q", ("1", "2", "3"), "3"), "3")
        self.assertIn("Q", err.getvalue())


class DiagnosisTests(_BridgeCase):
    """T-E1 모듈 파일·devtools 중첩 / T-E2 가로채기 / T-E3 venv 밖 uvicorn"""

    def test_module_file_and_nesting(self):
        msg = live_run.module_file_diagnosis("app.main", self.tmp)
        self.assertIn(f"현재 폴더({self.tmp})에 app/main.py가 없습니다", msg)
        (self.tmp / "app").mkdir()
        (self.tmp / "app" / "main.py").write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(live_run.module_file_diagnosis("app.main", self.tmp), "")
        dev = self.tmp / "devtools"
        dev.mkdir()
        self.assertIn("devtools 폴더 안에서", live_run.nesting_warning(dev, self.tmp, dev))
        self.assertEqual(live_run.nesting_warning(self.tmp, self.tmp, dev), "")
        (dev / "devtools").mkdir()
        self.assertIn("devtools 폴더 안에서", live_run.nesting_warning(self.tmp, self.tmp, dev))

    def _hijack_layout(self) -> tuple[Path, Path]:
        site = self.tmp / "site-packages"
        (site / "app").mkdir(parents=True)
        (site / "app" / "__init__.py").write_text("raise RuntimeError('must not run')\n", encoding="utf-8")
        proj = self.tmp / "proj"
        (proj / "app").mkdir(parents=True)
        (proj / "app" / "main.py").write_text("raise RuntimeError('must not run')\n", encoding="utf-8")
        return site, proj

    def test_hijack_found_without_running_code(self):
        site, proj = self._hijack_layout()
        had_app = "app" in sys.modules
        msg = live_run.hijack_diagnosis("app.main", proj, [str(site)])
        self.assertIn("가로챘습니다", msg)
        self.assertIn(str(site / "app" / "__init__.py"), msg)
        self.assertIn("pip uninstall app", msg)
        self.assertIn("__init__.py", msg)
        self.assertIn("__init__.py가 없습니다", msg)
        self.assertEqual("app" in sys.modules, had_app)
        (proj / "app" / "__init__.py").write_text("", encoding="utf-8")
        self.assertEqual(live_run.hijack_diagnosis("app.main", proj, [str(site)]), "")

    def test_log_failure_line_gets_hijack_diagnosis(self):
        site, proj = self._hijack_layout()
        os.chdir(proj)
        with mock.patch.object(live_errors, "_child_sys_path", lambda: [str(site)]):
            _, out, _ = self.bridge('ERROR:    Error loading ASGI app. Could not import module "app.main".\n')
        self.assertIn("uvicorn 실행 경로가 틀렸습니다", out)
        self.assertIn("가로챘습니다. (브리지를 실행한 파이썬 기준)", out)
        self.assertIn("pip uninstall app", out)

    def test_venv_warning(self):
        msg = live_run.venv_warning("/v", "/base", "", "/usr/local/bin/uvicorn", nt=False)
        self.assertIn("PATH의 uvicorn이 현재 .venv 밖에 있습니다: /usr/local/bin/uvicorn", msg)
        self.assertEqual(live_run.venv_warning("/v", "/base", "/v", "/v/bin/uvicorn", nt=False), "")
        self.assertIn("source .venv/bin/activate", live_run.venv_warning("/b", "/b", "", "", nt=False))
        self.assertIn(r".venv\Scripts\activate", live_run.venv_warning("/b", "/b", "", "", nt=True))


@unittest.skipIf(os.name == "nt", "실제 uvicorn 정리 검사는 POSIX에서 실행")
class RealUvicornTests(_BridgeCase):
    """실제 uvicorn --reload 실행 → 요청 → Ctrl+C → 저장·프로세스·포트 정리"""

    def test_run_reload_save_raw_and_cleanup(self):
        if not live_run.uvicorn_installed(sys.path):
            self.skipTest("uvicorn 없음")
        (self.tmp / "app").mkdir()
        (self.tmp / "app" / "__init__.py").write_text("", encoding="utf-8")
        (self.tmp / "app" / "main.py").write_text(
            "async def app(scope, receive, send):\n"
            "    if scope['type'] != 'http':\n"
            "        return\n"
            "    status = 404 if scope['path'] == '/missing' else 200\n"
            "    await send({'type': 'http.response.start', 'status': status, 'headers': []})\n"
            "    await send({'type': 'http.response.body', 'body': b'ok'})\n",
            encoding="utf-8",
        )
        port = _free_port()

        def client():
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/?token=FAKE-token-0000", timeout=1).read()
                    break
                except Exception:
                    time.sleep(0.2)
            for path in ("/missing", "/missing"):
                with contextlib.suppress(Exception):
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2)
            time.sleep(0.5)
            _thread.interrupt_main()

        threading.Thread(target=client, daemon=True).start()
        code, out, _ = self.bridge(run_cmd=f"uvicorn app.main:app --port {port} --reload", save="raw", no_menu=True)
        self.assertEqual(code, 0)
        self.assertIn("⏹ 서버가 종료되었습니다", out)
        self.assertIn("[WARN:API] 클라이언트 오류 404: GET /missing", out)
        (saved,) = self.saved_dirs()
        raw = (saved / "raw.log").read_text(encoding="utf-8")
        self.assertIn("Application startup complete", raw)
        self.assertNotIn("FAKE-token-0000", raw)
        self.assertTrue(live_run.port_free("127.0.0.1", port), "Ctrl+C 뒤에도 포트가 사용 중입니다")


@unittest.skipIf(os.name == "nt", "POSIX 신호 종료 검사")
class SignalStopTests(_BridgeCase):
    """--run 브리지가 SIGTERM/SIGHUP으로 끝나도 자식·손자와 임시 파일을 남기지 않음"""

    def _fake_uvicorn(self) -> None:
        uv = self.tmp / "uvicorn"
        uv.mkdir()
        (uv / "__init__.py").write_text("", encoding="utf-8")
        (uv / "__main__.py").write_text(
            "import os, subprocess, sys, time\n"
            "w = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            "open('pids.txt', 'w').write(f'{os.getpid()} {w.pid}\\n')\n"
            "print('INFO:     Application startup complete.', flush=True)\n"
            "time.sleep(120)\n",
            encoding="utf-8",
        )

    def _assert_gone(self, pid: int) -> None:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        self.fail(f"프로세스 {pid} 가 남아 있습니다")

    def _signal_bridge(self, sig: int, second: int | None = None) -> None:
        self._fake_uvicorn()
        reports_tmp = DEVTOOLS / "live_reports" / ".tmp"
        before = set(reports_tmp.glob("raw-*.log")) if reports_tmp.exists() else set()
        proc = subprocess.Popen(
            [sys.executable, str(DEVTOOLS / "live_errors.py"), "--run",
             f"uvicorn app.main:app --port {_free_port()}", "--root", str(self.tmp),
             "--studio", "http://127.0.0.1:9", "--no-level-feed", "--no-menu", "--save", "raw"],
            cwd=str(self.tmp), stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
        )
        pids_file = self.tmp / "pids.txt"
        child = grand = None
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not pids_file.exists():
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertTrue(pids_file.exists(), proc.stderr.read() if proc.poll() is not None else "가짜 서버가 시작되지 않았습니다")
            child, grand = map(int, pids_file.read_text(encoding="utf-8").split())
            proc.send_signal(sig)
            if second is not None:
                time.sleep(0.05)
                proc.send_signal(second)
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                self.fail("신호 뒤 브리지가 끝나지 않았습니다")
            self.assertEqual(proc.returncode, 128 + sig)
            self._assert_gone(child)
            self._assert_gone(grand)
            after = set(reports_tmp.glob("raw-*.log")) if reports_tmp.exists() else set()
            self.assertEqual(after - before, set())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            for pid in (child, grand):
                if pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if reports_tmp.exists():
                for path in set(reports_tmp.glob("raw-*.log")) - before:
                    path.unlink(missing_ok=True)
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

    def test_sigterm_stops_children_and_removes_temp(self):
        self._signal_bridge(signal.SIGTERM)

    def test_sighup_stops_children_and_removes_temp(self):
        self._signal_bridge(signal.SIGHUP)

    def test_second_signal_during_cleanup_does_not_leave_children(self):
        self._signal_bridge(signal.SIGTERM, signal.SIGHUP)


class StartChildInterruptTests(_BridgeCase):
    """start_child 직후 KeyboardInterrupt 가 와도 자식을 정리함"""

    def test_interrupt_right_after_start_child_stops_child(self):
        script = self.tmp / "hold.py"
        script.write_text(
            "import subprocess, sys, time\n"
            "w = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "open('hold.pid', 'w').write(str(w.pid))\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )
        real_start = live_run.start_child
        holder: dict = {}

        def wrapped(argv, nt=None):
            proc = real_start([sys.executable, str(script)])
            holder["proc"] = proc
            deadline = real_mono() + 5
            while real_mono() < deadline and not (self.tmp / "hold.pid").exists():
                time.sleep(0.05)
            return proc

        real_mono = time.monotonic

        def boom():
            if "proc" in holder and not holder.get("hit"):
                holder["hit"] = True
                raise KeyboardInterrupt
            return real_mono()

        try:
            with mock.patch.object(live_run, "start_child", wrapped), \
                    mock.patch.object(live_errors.time, "monotonic", boom):
                with self.assertRaises(KeyboardInterrupt):
                    live_errors._run_child(
                        type("Engine", (), {"feed_line": lambda self, line: None})(),
                        [sys.executable, str(script)], None, sys.modules["logclean"].mask_line,
                    )
            proc = holder["proc"]
            self.assertIsNotNone(proc.poll())
            pid_file = self.tmp / "hold.pid"
            if pid_file.exists() and os.name != "nt":
                worker = int(pid_file.read_text(encoding="utf-8"))
                deadline = time.monotonic() + 5
                gone = False
                while time.monotonic() < deadline and not gone:
                    try:
                        os.kill(worker, 0)
                        time.sleep(0.1)
                    except ProcessLookupError:
                        gone = True
                self.assertTrue(gone, "start_child 직후 중단에서 손자 프로세스가 남았습니다")
        finally:
            proc = holder.get("proc")
            if proc is not None and proc.poll() is None:
                live_run.stop_child(proc)
            if proc is not None and proc.stdout is not None and not proc.stdout.closed:
                proc.stdout.close()


if __name__ == "__main__":
    unittest.main()
