"""라이브 브리지의 JSON 로그 처리와 글자 로그 호환성을 고정합니다."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "devtools"))
import logclean  # noqa: E402
import live_errors  # noqa: E402

logclean.Color.ENABLED = False
FIXTURES = ROOT / "tests" / "fixtures" / "live_bridge"


def parse_fixture(name: str, **kwargs):
    engine = logclean.LogCleanerEngine(stream_mode=False, **kwargs)
    with contextlib.redirect_stdout(io.StringIO()):
        engine.feed_text((FIXTURES / name).read_text(encoding="utf-8"))
        engine.finish()
    return engine


class LiveBridgeJsonTests(unittest.TestCase):
    def test_json_request_statuses(self):
        engine = parse_fixture("json_posix.log", threshold=4)
        events = list(engine.events_by_sig.values())
        self.assertTrue(any(e.title == "클라이언트 오류 422: GET /books/abc" and e.severity == "WARN" for e in events))
        self.assertTrue(any(e.title == "서버 오류 500: GET /boom" and e.severity == "ERROR" for e in events))
        self.assertTrue(any(e.category == "SECURITY" and "404 Not Found 급증" in e.title for e in events))
        self.assertEqual(engine.sec_404_by_ip["-"], 4)
        self.assertEqual(engine.total_lines, 8)

    def test_json_traceback_and_windows_location(self):
        for fixture, expected in (("json_posix.log", "/proj/app/services/calc.py:2 in ratio"),
                                  ("json_windows.log", r"C:\proj\app\services\calc.py:2 in ratio")):
            engine = parse_fixture(fixture)
            python_events = [e for e in engine.events_by_sig.values() if e.category == "PYTHON"]
            self.assertEqual(len(python_events), 1)
            self.assertEqual(python_events[0].title, "ZeroDivisionError: division by zero")
            self.assertEqual(python_events[0].location, expected)
            self.assertEqual(python_events[0].request_ctx, "GET /boom (요청 ID FAKE-request-boom)")
            self.assertEqual(sum(1 for e in engine.events_by_sig.values() if e.title == "처리하지 못한 오류"), 0)

    def test_json_traceback_location_maps_to_studio_file(self):
        for fixture in ("json_posix.log", "json_windows.log"):
            engine = parse_fixture(fixture)
            event = next(e for e in engine.events_by_sig.values() if e.category == "PYTHON")
            self.assertEqual(live_errors.normalize_error_location(event.location, Path("/proj"))[:2],
                             ("app/services/calc.py", 2))

    def test_traceback_json_does_not_consume_following_requests(self):
        engine = parse_fixture("json_posix.log", threshold=4)
        self.assertTrue(any(e.title == "서버 오류 500: GET /boom" for e in engine.events_by_sig.values()))
        self.assertTrue(any("404 Not Found 급증" in e.title for e in engine.events_by_sig.values()))

    def test_text_traceback_flushes_before_json(self):
        flush_line_counts = []

        class TrackingEngine(logclean.LogCleanerEngine):
            def _emit_event(self, ev):
                if ev.category == "PYTHON":
                    flush_line_counts.append(self.total_lines)
                super()._emit_event(ev)

        engine = TrackingEngine(stream_mode=True)
        output = io.StringIO()
        rows = '''Traceback (most recent call last):
  File "/proj/app/main.py", line 3, in run
    fail()
ValueError: FAKE-broken
{"level":"INFO","message":"after traceback"}
'''
        with contextlib.redirect_stdout(output):
            engine.feed_text(rows)
        self.assertEqual(flush_line_counts, [4])
        self.assertEqual(len([e for e in engine.events_by_sig.values() if e.category == "PYTHON"]), 1)
        self.assertFalse(engine.in_tb)

    def test_compact_json_aliases_and_show_all_success(self):
        engine = logclean.LogCleanerEngine(stream_mode=True, show_all=True)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            engine.feed_line('{"lvl":"INFO","name":"app.request","msg":"ok","req_id":"FAKE-id","method":"GET","url":"https://example.invalid/books/1?x=2","status_code":"200"}')
        self.assertIn("[OK] GET /books/1 → 200 (from -)", output.getvalue())
        self.assertEqual(engine.last_request["app.request"][0], "GET /books/1 → 200 (from -)")

    def test_json_lines_over_64_kib_use_text_fallback(self):
        line = '{"level":"ERROR","message":"safe"' + (" " * logclean.MAX_JSON_LINE_BYTES) + "}"
        engine = logclean.LogCleanerEngine()
        with contextlib.redirect_stdout(io.StringIO()):
            engine.feed_line(line)
        self.assertEqual(next(iter(engine.events_by_sig.values())).title, line[:160])

    def test_info_json_and_sqlalchemy_lines_are_noise(self):
        rows = [
            {"level": "INFO", "logger": "app", "message": "an ERROR word is ordinary text"},
            {"level": "INFO", "logger": "sqlalchemy.engine.Engine", "message": "SELECT 'ERROR'"},
        ]
        engine = logclean.LogCleanerEngine()
        with contextlib.redirect_stdout(io.StringIO()):
            engine.feed_text("\n".join(json.dumps(row) for row in rows))
            engine.feed_line("2026-12-10 17:52:52,853 INFO sqlalchemy.engine.Engine SELECT 'ERROR'")
        self.assertEqual(engine.events_by_sig, {})
        self.assertEqual(engine.noise_skipped, 3)

    def test_json_secrets_are_masked_for_output_and_storage(self):
        raw = json.dumps({"level": "ERROR", "message": "bad", "password": "FAKE-password-0000",
                          "nested": {"authorization": "FAKE-auth-0000", "token": "FAKE-token-0000"}})
        saved, changed = logclean.mask_line(raw)
        self.assertTrue(changed)
        self.assertIn("[MASKED]", saved)
        for secret in ("FAKE-password-0000", "FAKE-auth-0000", "FAKE-token-0000"):
            self.assertNotIn(secret, saved)

        engine = logclean.LogCleanerEngine(stream_mode=True)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            engine.feed_line(raw)
        self.assertNotIn("FAKE-", output.getvalue())
        self.assertIn("[MASKED]", output.getvalue())
        self.assertEqual(engine.masked_count, 1)

        text = "password=FAKE-password-0000\n"
        self.assertEqual(logclean.mask_line(text), logclean.mask_sensitive(text))

    def test_mask_line_handles_ansi_docker_prefix_quoted_keys_and_long_lines(self):
        secret = "FAKE-docker-secret-0000"
        raw = '\x1b[31m api-1 |  {"db_password":"' + secret + '","user_token":"FAKE-token-0000"}\x1b[0m'
        saved, changed = logclean.mask_line(raw)
        self.assertTrue(changed)
        self.assertTrue(saved.startswith(" api-1 |  {"))
        self.assertNotIn("\x1b[", saved)
        self.assertNotIn(secret, saved)
        self.assertIn('"db_password": "[MASKED]"', saved)
        quoted = 'Authorization: not-a-header "Authorization": "Bearer FAKE-auth-0000"'
        self.assertNotIn("FAKE-auth-0000", logclean.mask_sensitive(quoted)[0])
        long = '{"message":"safe","password":"FAKE-long-0000"}' + " " * logclean.MAX_JSON_LINE_BYTES
        long_masked, changed = logclean.mask_line(long)
        self.assertTrue(changed)
        self.assertNotIn("FAKE-long-0000", long_masked)

    def test_studio_level_feed_masks_json_before_parsing_and_extra(self):
        sent = []
        cls = live_errors._make_notifying_engine_class(logclean.LogCleanerEngine)
        engine = cls(level_feed=True, post_logs=sent.extend, start_flusher=False)
        try:
            engine.feed_line(json.dumps({
                "level": "ERROR", "message": "bad", "password": "FAKE-extra-pass-0000",
                "nested": {"user_token": "FAKE-extra-token-0000"},
            }))
            engine.flush_logs(drain_all=True)
            self.assertEqual(len(sent), 1)
            self.assertNotIn("FAKE-extra-pass-0000", repr(sent))
            self.assertNotIn("FAKE-extra-token-0000", repr(sent))
            self.assertIn("[MASKED]", repr(sent))
        finally:
            engine.close()

    def test_secret_key_compound_suffix_and_long_key_speed(self):
        import time
        for key in ("user_sessionid", "ssh-privatekey", "HTTPSToken", "APIKey"):
            self.assertTrue(logclean.is_secret_key(key), key)
        started = time.monotonic()
        self.assertFalse(logclean.is_secret_key("A" * 64000))
        self.assertLess(time.monotonic() - started, 2)

    def test_secret_key_words_and_joined_forms(self):
        for key in ("dbpassword", "csrftoken", "DB_PASSWORD", "clientSecret", "x-api-key", "Set-Cookie"):
            self.assertTrue(logclean.is_secret_key(key), key)
        for key in ("monkey", "keyboard", "passenger", "compass", "tokenizer", "requestId", "status", "hockey"):
            self.assertFalse(logclean.is_secret_key(key), key)

    def test_word_based_secret_keys_masked_in_mask_line(self):
        for row in (
            {"secret_key": "FAKE-secret-key"},
            {"newPassword": "FAKE-new-password"},
            {"userToken": "FAKE-user-token"},
            {"auth": {"pass": "FAKE-nested-pass"}},
            {"apikey": "FAKE-api-key"},
            {"accesstoken": "FAKE-access-token"},
        ):
            saved, changed = logclean.mask_line(json.dumps(row))
            self.assertTrue(changed, row)
            self.assertIn("[MASKED]", saved)
            self.assertNotIn("FAKE-", saved)

        normal = {
            "monkey": "FAKE-monkey", "keyboard": "FAKE-keyboard",
            "passenger": "FAKE-passenger", "compass": "FAKE-compass",
            "tokenizer": "FAKE-tokenizer", "requestId": "FAKE-request",
            "status": "FAKE-status",
        }
        saved, changed = logclean.mask_line(json.dumps(normal))
        self.assertFalse(changed)
        for value in normal.values():
            self.assertIn(value, saved)

    def test_word_based_secret_keys_masked_in_studio_extra(self):
        sent = []
        cls = live_errors._make_notifying_engine_class(logclean.LogCleanerEngine)
        engine = cls(level_feed=True, post_logs=sent.extend, start_flusher=False)
        try:
            for row in (
                {"level": "ERROR", "message": "bad", "secret_key": "FAKE-secret-key",
                 "newPassword": "FAKE-new-password", "userToken": "FAKE-user-token",
                 "auth": {"pass": "FAKE-nested-pass"}, "monkey": "FAKE-monkey"},
                {"level": "ERROR", "message": "bad", "keyboard": "FAKE-keyboard",
                 "passenger": "FAKE-passenger", "compass": "FAKE-compass",
                 "tokenizer": "FAKE-tokenizer", "requestId": "FAKE-request"},
                {"level": "ERROR", "message": "bad", "status": "FAKE-status"},
            ):
                engine.feed_line(json.dumps(row))
            engine.flush_logs(drain_all=True)
            self.assertEqual(len(sent), 3)
            extra = {}
            for entry in sent:
                extra.update(entry["extra"])
            for key in ("secret_key", "newPassword", "userToken", "auth"):
                self.assertEqual(extra.get(key), "[MASKED]", key)
            for key, value in (
                ("monkey", "FAKE-monkey"), ("keyboard", "FAKE-keyboard"),
                ("passenger", "FAKE-passenger"), ("compass", "FAKE-compass"),
                ("tokenizer", "FAKE-tokenizer"), ("requestId", "FAKE-request"),
                ("status", "FAKE-status"),
            ):
                self.assertEqual(extra.get(key), value, key)
            self.assertNotIn("FAKE-secret-key", repr(sent))
            self.assertNotIn("FAKE-nested-pass", repr(sent))
        finally:
            engine.close()

    def test_port_error_uses_message_and_os_command(self):
        engine = logclean.LogCleanerEngine()
        with contextlib.redirect_stdout(io.StringIO()):
            engine.feed_line(json.dumps({"level": "ERROR", "logger": "uvicorn.error",
                                         "message": "[Errno 10048] bind failed"}))
        event = next(iter(engine.events_by_sig.values()))
        self.assertEqual(event.title, "[Errno 10048] bind failed")
        self.assertIn("포트", event.diagnosis)
        with patch.object(logclean, "port_check_command", return_value="netstat fake"):
            self.assertIn("netstat fake", logclean.diagnose("[Errno 10048] bind failed"))

    def test_posix_port_diagnosis_text_is_unchanged(self):
        with patch.object(logclean.os, "name", "posix"):
            self.assertEqual(
                logclean.diagnose("[Errno 98] Address already in use"),
                "이미 다른 프로세스가 해당 포트를 점유 중입니다. `lsof -i :8000`으로 기존 프로세스를 확인해 종료하거나 다른 포트로 실행하세요.",
            )

    def test_reload_line_is_dim_notice_without_counting(self):
        engine = logclean.LogCleanerEngine(stream_mode=True)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            engine.feed_line("WARNING:  WatchFiles detected changes in 'app/main.py'. Reloading...")
        self.assertIn("[RELOAD] 코드 변경 감지: app/main.py → 서버 재시작", output.getvalue())
        self.assertEqual(engine.total_lines, 1)
        self.assertEqual(engine.noise_skipped, 0)
        self.assertEqual(engine.events_by_sig, {})

    def test_text_log_output_matches_prechange_golden(self):
        engine = logclean.LogCleanerEngine(stream_mode=True, show_all=True)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            engine.feed_text((FIXTURES / "legacy_text.log").read_text(encoding="utf-8"))
            engine.print_summary()
        self.assertEqual(output.getvalue(), (FIXTURES / "legacy_text.golden").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
