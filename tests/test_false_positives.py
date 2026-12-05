"""역할 분류·줄별 힌트 오탐 회귀 테스트 (tests/fixtures/tricky_project 사용)."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))
FX = REPO / "tests" / "fixtures" / "tricky_project"

import codemap  # noqa: E402


class RoleTests(unittest.TestCase):
    def test_tricky_roles(self):
        expected = json.loads((FX / "expected_roles.json").read_text(encoding="utf-8"))
        roles = {f["path"]: f["role"] for f in codemap.scan_project(FX)["files"]}
        wrong = {p: (roles.get(p), want) for p, want in expected.items() if roles.get(p) != want}
        self.assertEqual(wrong, {})

    def test_settings_class_is_not_api_schema(self):
        f = next(x for x in codemap.scan_project(FX)["files"] if x["path"] == "app/settings.py")
        self.assertEqual(f["schemas"], [])
        self.assertEqual(f["settings_classes"], ["Settings"])

    def test_db_engine_only_counts_real_calls(self):
        f = next(x for x in codemap.scan_project(FX)["files"] if x["path"] == "app/doc_helpers.py")
        self.assertFalse(f["has_db_engine"])


class LineHintTests(unittest.TestCase):
    def test_tricky_hints_match_expectations(self):
        src = (FX / "app" / "tricky_hints.py").read_text(encoding="utf-8")
        hints = codemap.explain_python_lines(src)
        problems = []
        for i, line in enumerate(src.splitlines(), 1):
            m = re.search(r"#\s*expect:\s*(\S+)\s*$", line)
            want = m.group(1) if m else "none"
            got = hints.get(str(i), "")
            got_icon = got.split(" ", 1)[0] if got else "none"
            if got_icon != want:
                problems.append((i, line.strip(), got_icon, want))
        self.assertEqual(problems, [])

    def test_string_placeholder_does_not_look_like_if_not(self):
        hints = codemap.explain_python_lines('if ".env" not in text:\n    pass\n')
        self.assertNotIn("1", hints)

    def test_real_hints_kept(self):
        src = 'from fastapi import FastAPI\napp = FastAPI()\n@app.get("/items", response_model=list)\ndef f(db = Depends(get_db)):\n    db.add(x)\n'
        h = codemap.explain_python_lines(src)
        self.assertTrue(h["2"].startswith("🚀"))
        self.assertIn("'/items'", h["3"])
        self.assertIn("Depends", h["4"])
        self.assertTrue(h["5"].startswith("➕"))

    def test_broken_source_falls_back(self):
        h = codemap.explain_python_lines('x = "unterminated\napp = FastAPI()\n')
        self.assertTrue(h.get("2", "").startswith("🚀"))


if __name__ == "__main__":
    unittest.main()
