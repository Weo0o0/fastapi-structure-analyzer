"""라이브 오류 브리지 문서/안내 문구 확인."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


class LiveBridgeDocsTests(unittest.TestCase):
    def test_readmes_have_live_bridge_options(self):
        for name in ("README.md", "README.en.md"):
            text = _read(name)
            for token in ("--run", "--view", "--save", "--no-menu"):
                self.assertIn(token, text, f"{name} missing {token}")

    def test_readmes_have_no_all_interfaces_address(self):
        bad = "0." * 3 + "0"
        for name in ("README.md", "README.en.md"):
            self.assertNotIn(bad, _read(name), name)

    def test_studio_has_new_run_hint(self):
        text = _read("devtools/frontend/js/studio.js")
        cmd = 'python devtools/live_errors.py --run \\"uvicorn app.main:app --port 8000 --reload\\" --root .'
        self.assertIn(cmd, text)
        self.assertIn("python devtools/live_errors.py --run &quot;uvicorn app.main:app --port 8000 --reload&quot; --root .", text)


if __name__ == "__main__":
    unittest.main()
