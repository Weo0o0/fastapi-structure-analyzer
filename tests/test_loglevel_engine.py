"""test_loglevel_engine.py — 4일차 로그 수준 엔진 (§C.9 #1~#10,#14~#16)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import loglevel_engine
import live_errors


def _write(root: Path, rel: str, content: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(content), encoding="utf-8")
    return p


def _project(self, files: dict[str, str]) -> Path:
    td = tempfile.TemporaryDirectory()
    self.addCleanup(td.cleanup)
    root = Path(td.name)
    for rel, content in files.items():
        _write(root, rel, content)
    return root


class LogLevelEngineTests(unittest.TestCase):
    def test_sample_request_id_is_present_in_request_log(self):
        script = """
import io, logging, sys
sys.path.insert(0, '.')
from fastapi.testclient import TestClient
from main import app
from app.logging_config import JsonFormatter
sink = io.StringIO()
handler = logging.StreamHandler(sink)
handler.setFormatter(JsonFormatter())
logger = logging.getLogger('app.logging_config')
logger.addHandler(handler)
logger.setLevel(logging.INFO)
with TestClient(app) as client:
    response = client.get('/docs', headers={'X-Request-ID': 'abc123'})
assert response.headers['X-Request-ID'] == 'abc123'
print(sink.getvalue())
"""
        import os
        env = os.environ.copy()
        env.update(DATABASE_URL="sqlite://", JWT_SECRET="test-only")
        proc = subprocess.run([sys.executable, "-c", script], cwd=REPO / "samples/mini-library",
                              env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        row = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(row["request_id"], "abc123")

    def test_external_symlink_python_file_is_not_collected(self):
        root = _project(self, {})
        outside_td = tempfile.TemporaryDirectory()
        self.addCleanup(outside_td.cleanup)
        outside = Path(outside_td.name) / "escape.py"
        outside.write_text("import logging\nlogging.error('OUTSIDE_LINK_MARKER')\n", encoding="utf-8")
        inside = _write(root, "inside.py", "import logging\nlogging.basicConfig(level=logging.DEBUG)\n")
        try:
            (root / "linked.py").symlink_to(outside)
            (root / "linked_inside.py").symlink_to(inside)
            (root / "linked_dir").symlink_to(outside.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symbolic links unavailable: {exc}")
        result = loglevel_engine.analyze_logging_config(root)
        self.assertNotIn("OUTSIDE_LINK_MARKER", str(result))
        self.assertIn("linked_inside", str(result))

    def test_01_json_log_line(self):
        line = '{"time":"2026-12-05T10:00:00","level":"INFO","logger":"app.request","message":"GET /books","request_id":"abc123"}'
        row = loglevel_engine.parse_log_line(line)
        self.assertEqual(row["level"], "INFO")
        self.assertEqual(row["request_id"], "abc123")
        self.assertEqual(row["logger"], "app.request")

    def test_02_json_levelname_severity_aliases(self):
        row = loglevel_engine.parse_log_line('{"levelname":"WARNING","message":"x"}')
        self.assertEqual(row["level"], "WARNING")
        row2 = loglevel_engine.parse_log_line('{"severity":"ERROR","msg":"boom"}')
        self.assertEqual(row2["level"], "ERROR")

    def test_03_uvicorn_access(self):
        row = loglevel_engine.parse_log_line('INFO:     127.0.0.1:5000 - "GET /books HTTP/1.1" 200 OK')
        self.assertEqual(row["level"], "INFO")
        self.assertEqual(row["logger"], "uvicorn.access")

    def test_04_python_basic_format(self):
        row = loglevel_engine.parse_log_line("ERROR:root:boom")
        self.assertEqual((row["level"], row["logger"], row["message"]), ("ERROR", "root", "boom"))
        row2 = loglevel_engine.parse_log_line("WARNING:app.x:careful")
        self.assertEqual((row2["level"], row2["logger"]), ("WARNING", "app.x"))

    def test_05_time_level_logger_formats(self):
        row = loglevel_engine.parse_log_line("2026-12-05 10:00:00,123 WARNING app.books: low stock")
        self.assertEqual(row["level"], "WARNING")
        self.assertEqual(row["logger"], "app.books")
        row2 = loglevel_engine.parse_log_line("2026-12-05 10:00:00 - app.books - ERROR - failed")
        self.assertEqual(row2["level"], "ERROR")
        self.assertEqual(row2["logger"], "app.books")

    def test_06_unknown_and_broken_json(self):
        self.assertIsNone(loglevel_engine.parse_log_line("just a plain line"))
        self.assertIsNone(loglevel_engine.parse_log_line('{"level":'))

    def test_07_normalize_level(self):
        self.assertEqual(loglevel_engine.normalize_level("WARN"), "WARNING")
        self.assertEqual(loglevel_engine.normalize_level("FATAL"), "CRITICAL")
        self.assertIsNone(loglevel_engine.normalize_level("foo"))

    def test_08_mask_and_truncate(self):
        msg = loglevel_engine.mask_log_message("Authorization: Bearer FAKE-token-abc password=FAKE-pw-1")
        self.assertNotIn("FAKE-token-abc", msg)
        self.assertNotIn("FAKE-pw-1", msg)
        long = "x" * 600
        self.assertLessEqual(len(loglevel_engine.mask_log_message(long)), 500)

    def test_09_logger_to_file_safe(self):
        root = _project(self, {"app/routers/books.py": "# x\n"})
        self.assertEqual(loglevel_engine.logger_to_file(root, "app.routers.books"), "app/routers/books.py")
        self.assertEqual(loglevel_engine.logger_to_file(root, "../../etc/passwd"), "")
        self.assertEqual(loglevel_engine.logger_to_file(root, "no.such.module"), "")

    def test_10_store_ring_buffer_and_counts(self):
        store = live_errors.LiveErrorStore(REPO / "samples" / "mini-library", max_logs=1000)
        for i in range(1200):
            level = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"][i % 5]
            store.record_logs([{"level": level, "logger": "app.test", "message": f"m{i}"}])
        state = store.get_logs()
        self.assertEqual(state["total"], 1000)
        self.assertEqual(sum(state["counts"].values()), 1000)
        errs = store.get_logs(levels={"ERROR"})
        self.assertTrue(all(x["level"] == "ERROR" for x in errs["logs"]))
        after = errs["logs"][10]["id"]
        newer = store.get_logs(levels={"ERROR"}, after=after)
        self.assertTrue(all(x["id"] > after for x in newer["logs"]))
        limited = store.get_logs(limit=5)
        self.assertLessEqual(len(limited["logs"]), 5)
        before = store.get_state()
        store.record({"title": "e1"})
        after_state = store.get_state()
        self.assertEqual(len(after_state["events"]), len(before["events"]) + 1)

    def test_14_notifying_log_engine_feed_and_traceback(self):
        # shortcut: 네트워크 전송은 주입 가능한 post_logs·notify_error 인자로 대체
        sent = []
        notified = []

        def fake_post(entries):
            sent.extend(entries)
            return True

        eng = live_errors.NotifyingLogEngine(
            REPO / "samples" / "mini-library",
            post_logs=fake_post,
            notify_error=lambda payload, url: notified.append(payload) or True,
            start_flusher=False,
        )
        lines = [
            '{"level":"DEBUG","logger":"app","message":"d"}',
            "INFO:     127.0.0.1:1 - \"GET / HTTP/1.1\" 200 OK",
            "WARNING:app.x:warn",
            "2026-12-05 10:00:00,000 ERROR app.y: err",
            "2026-12-05 10:00:00 - app.z - CRITICAL - boom",
            "Traceback (most recent call last):",
            "  File \"x.py\", line 1, in <module>",
            "ValueError: bad",
        ]
        for line in lines:
            eng.feed_line(line)
        eng.close()
        self.assertEqual(len(sent), 5)
        self.assertIn("Traceback", sent[-1]["message"])
        self.assertTrue(any(ev.get("severity") == "ERROR" for ev in notified))

    def test_15_analyze_logging_config_cases(self):
        root = _project(self, {
            "app/a.py": "import logging\nlogging.basicConfig(level=logging.INFO)\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertEqual(res["summary"]["style"], "basicConfig")

        root = _project(self, {
            "app/a.py": "import logging, logging.config\nlogging.config.dictConfig({'version':1,'root':{'level':'INFO'}})\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertEqual(res["summary"]["style"], "dictConfig")

        root = _project(self, {
            "app/a.py": "import logging\nlogging.getLogger().setLevel(logging.INFO)\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertEqual(res["summary"]["style"], "manual")

        root = _project(self, {
            "app/a.py": "import logging\nlogger=logging.getLogger(__name__)\nlogger.info('x')\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertEqual(res["summary"]["style"], "none")
        self.assertTrue(any(f["id"] == "LOG-001" for f in res["findings"]))

        root = _project(self, {
            "app/a.py": "import logging\nlogging.basicConfig(level=logging.DEBUG)\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertTrue(any(f["id"] == "LOG-002" for f in res["findings"]))

        root = _project(self, {
            "app/routers/r.py": "def x():\n    print('a')\n    print('b')\n    print('c')\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertTrue(any(f["id"] == "LOG-003" for f in res["findings"]))

        root = _project(self, {
            "app/svc.py": "def x():\n    try:\n        1/0\n    except Exception:\n        pass\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertTrue(any(f["id"] == "LOG-004" for f in res["findings"]))

        root = _project(self, {
            "app/svc2.py": "import logging\nlogger=logging.getLogger(__name__)\ndef x():\n    try:\n        1/0\n    except Exception as e:\n        logger.error(f'{e}')\n",
        })
        res = loglevel_engine.analyze_logging_config(root)
        self.assertTrue(any(f["id"] == "LOG-005" for f in res["findings"]))

    def test_16_mini_library_sample(self):
        res = loglevel_engine.analyze_logging_config(REPO / "samples" / "mini-library")
        s = res["summary"]
        self.assertEqual(s["style"], "manual")
        self.assertTrue(s["structured_json"])
        self.assertTrue(s["request_id"])
        self.assertTrue(s["level_from_env"])
        levels = res.get("levels_used", {})
        self.assertEqual(levels.get("INFO", {}).get("count"), 1)
        self.assertEqual(levels.get("WARNING", {}).get("count"), 1)
        self.assertEqual(levels.get("ERROR", {}).get("count"), 1)
        self.assertEqual(levels.get("DEBUG", {}).get("count", 0), 0)
        self.assertEqual(res["findings"], [])


if __name__ == "__main__":
    unittest.main()
