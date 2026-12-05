"""devtools/logclean.py 테스트: 마스킹 · 진단 · 파이프 파싱 · 시간창 임계치 · JSON 출력.

실행: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
sys.path.insert(0, str(DEVTOOLS))

import logclean  # noqa: E402

logclean.Color.ENABLED = False


def run_engine(text: str, **kw) -> logclean.LogCleanerEngine:
    """출력을 숨긴 채로 로그 텍스트를 엔진에 넣고 엔진을 돌려줍니다."""
    eng = logclean.LogCleanerEngine(stream_mode=kw.pop("stream_mode", False), **kw)
    with contextlib.redirect_stdout(io.StringIO()):
        eng.feed_text(text)
        eng.finish()
    return eng


class MaskingTests(unittest.TestCase):
    def assertMasked(self, raw: str, secret: str):
        out, changed = logclean.mask_sensitive(raw)
        self.assertTrue(changed, raw)
        self.assertNotIn(secret, out, out)

    def test_db_uri(self):
        self.assertMasked("postgresql://user:FAKEpw123@db:5432/app", "FAKEpw123")

    def test_auth_headers(self):
        self.assertMasked("Authorization: Bearer abc.def.ghi", "abc.def.ghi")
        self.assertMasked("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpwYXNz")
        self.assertMasked("X-API-Key: k-1234567890", "k-1234567890")

    def test_cookies(self):
        self.assertMasked("Cookie: session=abcdef123456; theme=dark", "abcdef123456")
        self.assertMasked("Set-Cookie: sid=zzz999; HttpOnly; Path=/", "zzz999")

    def test_jwt_variants(self):
        signed = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        unsigned = "eyJhbGciOiJub25lIn0.eyJzdWIiOiIxMjM0NTY3ODkwIn0."
        self.assertMasked(f"token is {signed} ok", signed)
        self.assertMasked(f"token is {unsigned}", unsigned)

    def test_query_string_tokens(self):
        self.assertMasked('"GET /auth/me?access_token=FAKE-abc123 HTTP/1.1" 401', "FAKE-abc123")
        self.assertMasked("/reset?token=zz11yy22&next=/", "zz11yy22")
        self.assertMasked("api_key=AKIA0000FAKE", "AKIA0000FAKE")

    def test_no_false_mask_on_normal_words(self):
        # "tokenizer", "passwords table" 같은 일반 문장은 그대로 둡니다
        for txt in ("tokenizer loaded", "SELECT id FROM passwords_history", "keyword=python"):
            out, changed = logclean.mask_sensitive(txt)
            self.assertEqual(out, txt)
            self.assertFalse(changed)

    def test_email_optional(self):
        self.assertEqual(logclean.mask_sensitive("user dev@example.com")[0], "user dev@example.com")
        out, changed = logclean.mask_sensitive("user dev@example.com", mask_email=True)
        self.assertTrue(changed)
        self.assertEqual(out, "user d***@example.com")

    def test_no_catastrophic_backtracking(self):
        # 아주 긴 악성 입력도 빠르게 끝나야 합니다
        nasty = "password=" + "a" * 50_000 + " " + "eyJ" + "A" * 30_000 + "." * 3 + "Cookie: " + "x" * 30_000
        t0 = time.perf_counter()
        logclean.mask_sensitive(nasty)
        logclean.diagnose(nasty)
        self.assertLess(time.perf_counter() - t0, 1.0)


class DiagnosisTests(unittest.TestCase):
    def test_no_substring_false_positive(self):
        self.assertEqual(logclean.diagnose("Booked room 3 for zoom meeting"), "")
        self.assertEqual(logclean.diagnose("loaded decors"), "")
        self.assertIn("메모리", logclean.diagnose("Killed process 42 (OOM)"))

    def test_fastapi_rules(self):
        self.assertIn("response_model", logclean.diagnose("fastapi.exceptions.ResponseValidationError: 1 validation errors"))
        self.assertIn("422", logclean.diagnose("fastapi.exceptions.RequestValidationError: Field required"))
        self.assertIn("python-multipart", logclean.diagnose('Form data requires "python-multipart" to be installed.'))
        self.assertIn("uvicorn", logclean.diagnose('Error loading ASGI app. Could not import module "main2".'))

    def test_sqlalchemy_alembic_rules(self):
        self.assertIn("alembic", logclean.diagnose("sqlite3.OperationalError: no such column: books.price"))
        self.assertIn("rollback", logclean.diagnose("sqlalchemy.exc.PendingRollbackError: This Session's transaction has been rolled back"))
        self.assertIn("merge", logclean.diagnose("ERROR [alembic.util.messaging] Multiple head revisions are present"))
        self.assertIn("upgrade head", logclean.diagnose("FAILED: Target database is not up to date."))
        self.assertIn("UNIQUE", logclean.diagnose("sqlite3.IntegrityError: UNIQUE constraint failed: books.isbn"))

    def test_status_code_diagnosis_on_access_log(self):
        eng = run_engine('INFO:     127.0.0.1:5000 - "POST /books HTTP/1.1" 422 Unprocessable Entity\n')
        ev = next(iter(eng.events_by_sig.values()))
        self.assertIn("Pydantic", ev.diagnosis)


class PipeParsingTests(unittest.TestCase):
    UVICORN_500 = """INFO:     127.0.0.1:51000 - "POST /books HTTP/1.1" 500 Internal Server Error
ERROR:    Exception in ASGI application
Traceback (most recent call last):
  File "/proj/.venv/lib/python3.13/site-packages/uvicorn/protocols/http/h11_impl.py", line 403, in run_asgi
    result = await app(  # type: ignore[func-returns-value]
  File "/proj/app/services/book_service.py", line 25, in create_book
    db.commit()
    ~~~~~~~~~^^
sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) UNIQUE constraint failed: books.isbn
[SQL: INSERT INTO books (title, isbn, author_id) VALUES (?, ?, ?)]
[parameters: ('T', '978', 1)]
(Background on this error at: https://sqlalche.me/e/20/gkpj)
"""

    def test_uvicorn_500_traceback(self):
        eng = run_engine(self.UVICORN_500)
        evs = list(eng.events_by_sig.values())
        titles = [e.title for e in evs]
        # "Exception in ASGI application"은 이벤트로 만들지 않고, PostgreSQL로 오인하지도 않습니다
        self.assertFalse(any("PostgreSQL" in t or "ASGI" in t for t in titles), titles)
        tb = next(e for e in evs if e.category == "PYTHON")
        self.assertEqual(tb.location, "/proj/app/services/book_service.py:25 in create_book")
        self.assertEqual(tb.code_line, "db.commit()")
        self.assertIn("UNIQUE", tb.diagnosis)
        self.assertTrue(any("[SQL:" in x for x in tb.extra_lines))
        self.assertTrue(any("숨김" in x for x in tb.extra_lines))

    def test_sqlalchemy_error_printed_immediately_in_stream(self):
        out = io.StringIO()
        eng = logclean.LogCleanerEngine(stream_mode=True)
        with contextlib.redirect_stdout(out):
            eng.feed_text(self.UVICORN_500)  # 다음 요청 줄 없이 끝나도
        self.assertIn("IntegrityError", out.getvalue())

    def test_exception_group_traceback(self):
        text = """Traceback (most recent call last):
  |   File "/proj/.venv/lib/python3.13/site-packages/starlette/routing.py", line 1, in app
  |     await x()
  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    |   File "/proj/app/routers/books.py", line 9, in debug_eval
    |     return {"result": eval(expr)}
    | ZeroDivisionError: division by zero
    +------------------------------------
"""
        eng = run_engine(text)
        tb = next(e for e in eng.events_by_sig.values() if e.category == "PYTHON")
        self.assertEqual(tb.title, "ZeroDivisionError: division by zero")
        self.assertEqual(tb.location, "/proj/app/routers/books.py:9 in debug_eval")

    def test_eval_string_frame_is_skipped(self):
        # 실제 uvicorn 파이프 테스트에서 발견: eval()의 "<string>" 프레임이 위치로 잡히던 문제
        text = """Traceback (most recent call last):
  File "/proj/app/routers/books.py", line 42, in debug_eval
    return {"result": eval(expr)}
  File "<string>", line 1, in <module>
ZeroDivisionError: division by zero
"""
        tb = next(e for e in run_engine(text).events_by_sig.values() if e.category == "PYTHON")
        self.assertEqual(tb.location, "/proj/app/routers/books.py:42 in debug_eval")

    def test_chained_exception_merged(self):
        # 실제 uvicorn 파이프 테스트에서 발견: sqlite3 원인 예외가 venv 위치로 따로 잡히던 문제
        text = """Traceback (most recent call last):
  File "/proj/.venv/lib/python3.13/site-packages/sqlalchemy/engine/default.py", line 1192, in do_execute
    cursor.execute(statement, parameters)
sqlite3.IntegrityError: UNIQUE constraint failed: books.isbn

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "/proj/app/services/book_service.py", line 25, in create_book
    db.commit()
sqlalchemy.exc.IntegrityError: (sqlite3.IntegrityError) UNIQUE constraint failed: books.isbn
[SQL: INSERT INTO books (title, isbn, author_id) VALUES (?, ?, ?)]
(Background on this error at: https://sqlalche.me/e/20/gkpj)
"""
        evs = [e for e in run_engine(text).events_by_sig.values() if e.category == "PYTHON"]
        self.assertEqual(len(evs), 1, [e.title for e in evs])
        self.assertTrue(evs[0].title.startswith("sqlalchemy.exc.IntegrityError"))
        self.assertIn("원인 예외: sqlite3.IntegrityError: UNIQUE constraint failed: books.isbn", evs[0].extra_lines)
        self.assertEqual(evs[0].location, "/proj/app/services/book_service.py:25 in create_book")

    def test_library_only_traceback_flushed_by_next_line(self):
        text = """Traceback (most recent call last):
  File "/usr/lib/python3.13/json/decoder.py", line 355, in raw_decode
    raise JSONDecodeError("Expecting value", s, err.value) from None
json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)
INFO:     127.0.0.1:5 - "GET /x HTTP/1.1" 200 OK
"""
        out = io.StringIO()
        eng = logclean.LogCleanerEngine(stream_mode=True)
        with contextlib.redirect_stdout(out):
            eng.feed_text(text)
        self.assertIn("JSONDecodeError", out.getvalue())

    def test_repeat_line_has_newline_when_piped(self):
        out = io.StringIO()  # StringIO는 isatty()가 False → 파이프와 같은 상황
        eng = logclean.LogCleanerEngine(stream_mode=True)
        line = 'INFO:     1.1.1.1:5 - "GET /x HTTP/1.1" 500 Internal Server Error\n'
        with contextlib.redirect_stdout(out):
            eng.feed_text(line * 3)
        self.assertNotIn("\r", out.getvalue())
        self.assertIn("(×3회)\n", out.getvalue())

    def test_ansi_colors_and_docker_prefix(self):
        eng = run_engine('api-1  | \x1b[31mERROR\x1b[0m:    something broke badly\n')
        ev = next(iter(eng.events_by_sig.values()))
        self.assertEqual(ev.service, "api-1")
        self.assertEqual(ev.title, "something broke badly")

    def test_uvicorn_error_line_not_postgres(self):
        eng = run_engine("ERROR:    [Errno 98] Address already in use\n")
        ev = next(iter(eng.events_by_sig.values()))
        self.assertEqual(ev.category, "API")
        self.assertIn("포트", ev.diagnosis)

    def test_real_postgres_line_still_db(self):
        eng = run_engine('2026-12-03 17:40:01 UTC [42] FATAL:  password authentication failed for user "u"\n')
        ev = next(iter(eng.events_by_sig.values()))
        self.assertEqual(ev.category, "DB")

    def test_masking_in_pipe_counts(self):
        eng = run_engine('INFO:     127.0.0.1:5 - "GET /auth/me?access_token=FAKE-xyz HTTP/1.1" 401 Unauthorized\n')
        ev = next(iter(eng.events_by_sig.values()))
        self.assertNotIn("FAKE-xyz", ev.title)
        self.assertTrue(ev.masked)

    def test_nginx_dash_size(self):
        eng = run_engine('1.2.3.4 - - [03/Dec/2026:17:41:11 +0900] "GET /x HTTP/1.1" 502 -\n')
        self.assertTrue(any(e.category == "NGINX" for e in eng.events_by_sig.values()))

    def test_windows_user_lib_folder_is_user_code(self):
        self.assertTrue(logclean.is_user_frame(r"C:\proj\app\lib\utils.py"))
        self.assertFalse(logclean.is_user_frame(r"C:\Users\me\AppData\Local\Programs\Python\Python312\Lib\asyncio\x.py"))
        self.assertFalse(logclean.is_user_frame("/proj/.venv/lib/python3.13/site-packages/x.py"))


class ThresholdTests(unittest.TestCase):
    LINE = 'INFO:     9.9.9.9:5 - "POST /auth/token HTTP/1.1" 401 Unauthorized'

    def feed_at(self, eng, times):
        with contextlib.redirect_stdout(io.StringIO()):
            for t in times:
                eng._now = lambda t=t: float(t)
                eng.feed_line(self.LINE)

    def alerts(self, eng):
        return [e for e in eng.events_by_sig.values() if e.severity == "SEC"]

    def test_burst_triggers_alert(self):
        eng = logclean.LogCleanerEngine(stream_mode=False, threshold=4, window_sec=60)
        self.feed_at(eng, [0, 1, 2, 3])
        self.assertEqual(len(self.alerts(eng)), 1)
        self.assertIn("60초 동안 4회", self.alerts(eng)[0].title)

    def test_slow_failures_do_not_trigger(self):
        eng = logclean.LogCleanerEngine(stream_mode=False, threshold=4, window_sec=60)
        self.feed_at(eng, [0, 100, 200, 300, 400])
        self.assertEqual(self.alerts(eng), [])
        self.assertEqual(eng.sec_401_by_ip["9.9.9.9"], 5)  # 누적 집계는 그대로

    def test_realert_after_window(self):
        eng = logclean.LogCleanerEngine(stream_mode=False, threshold=3, window_sec=10)
        self.feed_at(eng, [0, 1, 2, 3, 4])      # 첫 경고 (같은 시간창 동안은 1번만)
        self.feed_at(eng, [100, 101, 102])      # 시간창이 지난 뒤 다시 급증 → 다시 경고
        sec = self.alerts(eng)
        self.assertEqual(sum(e.count for e in sec), 2)

    def test_threshold_zero_is_clamped(self):
        eng = logclean.LogCleanerEngine(stream_mode=False, threshold=0)
        self.assertEqual(eng.sec_threshold, 1)


class JsonAndCliTests(unittest.TestCase):
    def test_json_summary(self):
        eng = logclean.LogCleanerEngine(stream_mode=False, json_mode=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            eng.feed_text(PipeParsingTests.UVICORN_500)
            eng.print_summary()
        data = json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertEqual(data["type"], "summary")
        self.assertGreaterEqual(data["unique_issues"], 2)
        self.assertTrue(all("title" in e for e in data["events"]))

    def test_cli_demo_json_and_no_hardcoded_paths(self):
        res = subprocess.run([sys.executable, str(DEVTOOLS / "logclean.py"), "--demo", "--json"],
                             capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout.strip().splitlines()[-1])
        self.assertGreater(data["masked_count"], 0)
        self.assertNotIn("FAKE-demo-pass", res.stdout)
        for py in DEVTOOLS.glob("*.py"):  # 개인 PC 절대경로가 남아 있지 않은지 (도구 전체)
            self.assertNotIn("/Users/", py.read_text(encoding="utf-8"), py.name)

    def test_cli_pipe_stream(self):
        res = subprocess.run([sys.executable, str(DEVTOOLS / "logclean.py"), "--json"], input=PipeParsingTests.UVICORN_500,
                             capture_output=True, text=True, encoding="utf-8", timeout=30)
        lines = [json.loads(l) for l in res.stdout.splitlines() if l.strip()]
        self.assertTrue(any(l.get("category") == "PYTHON" for l in lines))
        self.assertEqual(lines[-1]["type"], "summary")

    def test_clipboard_missing_is_graceful(self):
        # 클립보드 도구가 하나도 없는 환경에서도 예외 없이 None
        saved = logclean._clipboard_commands
        logclean._clipboard_commands = lambda: [["__no_such_clipboard_tool__"]]
        try:
            self.assertIn(logclean.read_clipboard(), (None, ""))  # tkinter가 있어도 디스플레이가 없으면 None
        finally:
            logclean._clipboard_commands = saved


class LiveErrorsCompatTests(unittest.TestCase):
    """live_errors.py의 NotifyingLogEngine이 상속해 쓰는 API가 유지되는지"""

    def test_subclass_hook_receives_events(self):
        got = []

        class Hook(logclean.LogCleanerEngine):
            def _emit_event(self, ev):
                super()._emit_event(ev)
                got.append((ev.severity, ev.category, ev.location, ev.code_line, ev.request_ctx, ev.diagnosis, ev.title))

        eng = Hook(stream_mode=True, show_all=False)
        with contextlib.redirect_stdout(io.StringIO()):
            eng.feed_text(PipeParsingTests.UVICORN_500)
        self.assertTrue(any(g[1] == "PYTHON" and g[2].endswith("create_book") and "POST /books" in g[4] for g in got), got)


if __name__ == "__main__":
    unittest.main()
