"""문서의 경로·규칙·링크가 구현과 맞는지 확인합니다."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVTOOLS = ROOT / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import audit_engine  # noqa: E402
from studio_api.app import create_app  # noqa: E402


class DocsConsistencyTests(unittest.TestCase):
    def test_api_table_matches_openapi(self):
        openapi = create_app(ROOT / "samples" / "mini-library", 8765).openapi()
        expected = {
            (method.upper(), path)
            for path, item in openapi["paths"].items()
            for method in item
            if method in {"get", "post", "put", "patch", "delete"} and path.startswith("/api/")
        }
        text = (ROOT / "docs" / "features.md").read_text()
        section = text.split("## API 목록", 1)[1].split("\n## ", 1)[0]
        documented = set(re.findall(r"\| (GET|POST|PUT|PATCH|DELETE) \| `(/api/[^`]+)` \|", section))
        self.assertEqual(expected, documented)

    def test_readmes_mention_same_api_paths(self):
        readmes = [(ROOT / name).read_text() for name in ("README.md", "README.en.md")]
        paths = [set(re.findall(r"/api/[A-Za-z0-9_/{}`-]+", text)) for text in readmes]
        self.assertEqual(paths[0], paths[1])

    def test_relative_markdown_links_exist(self):
        docs = [ROOT / "README.md", ROOT / "README.en.md", *sorted((ROOT / "docs").glob("*.md"))]
        broken = []
        for file in docs:
            for target in re.findall(r"\]\(([^)]+)\)", file.read_text()):
                target = target.strip()
                if target.startswith(("http", "#", "mailto:")):
                    continue
                path = target.split("#", 1)[0].split("?", 1)[0]
                if path and not (file.parent / path).exists():
                    broken.append(f"{file.relative_to(ROOT)} -> {target}")
        self.assertEqual([], broken)

    def test_fences_are_balanced_and_mermaid_types_supported(self):
        docs = [ROOT / "README.md", ROOT / "README.en.md", *sorted((ROOT / "docs").glob("*.md"))]
        allowed = {"flowchart", "graph", "sequenceDiagram", "erDiagram", "classDiagram", "stateDiagram"}
        for file in docs:
            text = file.read_text()
            self.assertEqual(0, len(re.findall(r"^```", text, re.M)) % 2, file.name)
            for body in re.findall(r"```mermaid\s*\n(.*?)```", text, re.S):
                self.assertIn(body.strip().split()[0], allowed, file.name)

    def test_feature_rule_table_covers_all_rule_ids(self):
        text = (ROOT / "docs" / "features.md").read_text()
        documented = set(re.findall(r"\| (`?(?:SEC|TOC|DES|DB|ENV|LOG|TST)-\d{3}`?) \|", text))
        documented = {rule.strip("`") for rule in documented}
        expected = set(audit_engine.RULE_META)
        expected.update(f"ENV-{n:03}" for n in range(1, 8))
        expected.update(f"LOG-{n:03}" for n in range(1, 6))
        expected.update(f"TST-{n:03}" for n in range(1, 4))
        self.assertLessEqual(expected, documented)

    def test_vuln_demo_warnings_are_present(self):
        ko = (ROOT / "README.md").read_text()
        en = (ROOT / "README.en.md").read_text()
        features = (ROOT / "docs" / "features.md").read_text()
        self.assertIn("실제 배포 금지", ko)
        self.assertIn("vuln-demo", ko)
        self.assertRegex(en, re.compile("Do not deploy", re.I))
        self.assertIn("실제 배포 금지", features)

    def test_docs_do_not_advise_binding_all_interfaces(self):
        docs = [ROOT / "README.md", ROOT / "README.en.md", *sorted((ROOT / "docs").glob("*.md"))]
        for file in docs:
            self.assertNotIn("0.0.0.0", file.read_text(), file.name)

    def test_readme_heading_and_table_counts_match(self):
        readmes = [(ROOT / name).read_text() for name in ("README.md", "README.en.md")]
        headings = [len(re.findall(r"^#", text, re.M)) for text in readmes]
        tables = [len(re.findall(r"^\|\s*:?-{3,}", text, re.M)) for text in readmes]
        self.assertEqual(headings[0], headings[1])
        self.assertEqual(tables[0], tables[1])


if __name__ == "__main__":
    unittest.main()
