"""test_envflow_engine.py — 4일차 환경변수 흐름 엔진 (§B.8)."""
from __future__ import annotations

import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import envflow_engine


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


class EnvFlowEngineTests(unittest.TestCase):
    def test_external_symlink_files_are_not_collected(self):
        root = _project(self, {})
        outside_td = tempfile.TemporaryDirectory()
        self.addCleanup(outside_td.cleanup)
        outside = Path(outside_td.name)
        (outside / "escape.py").write_text("import os\nOUTSIDE_LINK_MARKER = os.getenv('OUTSIDE_LINK_MARKER')\n", encoding="utf-8")
        (outside / ".env").write_text("OUTSIDE_LINK_DOTENV=secret\n", encoding="utf-8")
        _write(root, "inside.py", "import os\nINTERNAL_LINK_MARKER = os.getenv('INTERNAL_LINK_MARKER')\n")
        _write(root, "inside.env", "INTERNAL_LINK_DOTENV=kept\n")
        try:
            (root / "linked.py").symlink_to(outside / "escape.py")
            (root / ".env.escape").symlink_to(outside / ".env")
            (root / "linked_inside.py").symlink_to(root / "inside.py")
            (root / ".env.inside").symlink_to(root / "inside.env")
            (root / "linked_dir").symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symbolic links unavailable: {exc}")
        result = envflow_engine.analyze_env_flow(root)
        self.assertNotIn("OUTSIDE_LINK_MARKER", str(result))
        self.assertNotIn("OUTSIDE_LINK_DOTENV", str(result))
        self.assertIn("INTERNAL_LINK_MARKER", str(result))
        self.assertIn(".env.inside", str(result))

    def test_same_url_password_in_one_file_is_one_finding(self):
        root = _project(self, {"compose.yml": """
            services:
              api:
                environment:
                  FIRST_URL: postgresql://user:same-pass@db:5432/app
                  SECOND_URL: postgresql://user:same-pass@db:5432/app
                  THIRD_URL: postgresql://user:same-pass@db:5432/app
        """})
        result = envflow_engine.analyze_env_flow(root)
        self.assertEqual(sum(f["id"] == "ENV-001" for f in result["findings"]), 1)

    def test_01_dockerfile_line_join_and_env_forms(self):
        info = envflow_engine.parse_dockerfile("ENV A=1 \\n    B=\"x y\"\n")
        env = {e["name"]: e["value"] for e in info["env"]}
        self.assertEqual(env["A"], "1")
        self.assertEqual(env["B"], "x y")

    def test_02_dockerfile_old_env_form(self):
        info = envflow_engine.parse_dockerfile("ENV OLD value with spaces\n")
        self.assertEqual(info["env"][0]["name"], "OLD")
        self.assertIn("value with spaces", info["env"][0]["value"])

    def test_03_arg_scope_from_only_vs_build(self):
        info = envflow_engine.parse_dockerfile("ARG X=1\nFROM python:3.12\nARG Y=2\n")
        scopes = {a["name"]: a["scope"] for a in info["args"]}
        self.assertEqual(scopes["X"], "from-only")
        self.assertEqual(scopes["Y"], "build")

    def test_04_cmd_uvicorn_host_extract_and_env_006(self):
        info = envflow_engine.parse_dockerfile('CMD ["uvicorn","main:app","--host","0.0.0.0"]\n')
        self.assertEqual(info["cmd"]["uvicorn"]["host"], "0.0.0.0")
        root = _project(self, {
            "Dockerfile": "FROM python:3.12\nCMD [\"uvicorn\",\"main:app\",\"--host\",\"127.0.0.1\"]\n",
            "app/config.py": "import os\nX=os.getenv('X')\n",
        })
        res = envflow_engine.analyze_env_flow(root)
        self.assertTrue(any(f["id"] == "ENV-006" for f in res["findings"]))

    def test_05_yaml_lite_nested_sequence_flow_block(self):
        data, warnings = envflow_engine.parse_yaml_lite("""
services:
  api:
    environment:
      - KEY=v
    command: ["CMD", "x"]
    run: |
      echo hi
      echo ok
""")
        self.assertEqual(warnings, [])
        svc = data["services"]["api"]
        self.assertEqual(svc["environment"][0], "KEY=v")
        self.assertEqual(svc["command"], ["CMD", "x"])
        self.assertIn("echo hi", svc["run"])

    def test_06_yaml_anchor_or_tab_warns_parsed_false(self):
        root = _project(self, {"docker-compose.yml": "services:\n\tapi:\n\t\timage: x\n"})
        res = envflow_engine.analyze_env_flow(root)
        f = next(x for x in res["files"] if x["path"] == "docker-compose.yml")
        self.assertFalse(f["parsed"])
        self.assertTrue(res["warnings"])
        root2 = _project(self, {"docker-compose.yml": "services:\n  api: &a\n    image: x\n"})
        res2 = envflow_engine.analyze_env_flow(root2)
        f2 = next(x for x in res2["files"] if x["path"] == "docker-compose.yml")
        self.assertFalse(f2["parsed"])
        self.assertTrue(res2["warnings"])

    def test_07_compose_env_value_kinds(self):
        root = _project(self, {
            "docker-compose.yml": """
services:
  api:
    build: .
    environment:
      - A=1
      - B
  worker:
    build: .
    environment:
      C: "2"
""",
        })
        res = envflow_engine.analyze_env_flow(root)
        kinds = {v["name"]: [d["value_kind"] for d in v["defined_in"]] for v in res["variables"]}
        self.assertIn("literal", kinds["A"])
        self.assertIn("empty", kinds["B"])
        self.assertIn("literal", kinds["C"])

    def test_08_interpolation_and_dotenv_link(self):
        root = _project(self, {
            ".env": "X=fromenv\n",
            "docker-compose.yml": """
services:
  api:
    build: .
    environment:
      - X=${X}
      - Y=${Y:-d}
      - Z=$Z
""",
            "app/main.py": "import os\nX=os.getenv('X')\nY=os.getenv('Y')\nZ=os.getenv('Z')\n",
        })
        res = envflow_engine.analyze_env_flow(root)
        vars_by = {v["name"]: v for v in res["variables"]}
        self.assertIn("X", vars_by)
        kinds = [d["value_kind"] for d in vars_by["X"]["defined_in"]]
        self.assertIn("interpolated", kinds)

    def test_09_localhost_finding_and_healthcheck_false_positive(self):
        root = _project(self, {
            "docker-compose.yml": """
services:
  api:
    build: .
    environment:
      DATABASE_URL: postgresql://u:p@localhost:5432/db
    healthcheck:
      test: ["CMD", "python", "-c", "http://localhost:8000/health"]
  db:
    image: postgres:16-alpine
    ports:
      - "5432:5432"
""",
            "app/config.py": "import os\nDATABASE_URL=os.getenv('DATABASE_URL')\n",
        })
        res = envflow_engine.analyze_env_flow(root)
        env2 = [f for f in res["findings"] if f["id"] == "ENV-002"]
        self.assertTrue(any(f.get("variable") == "DATABASE_URL" for f in env2))
        self.assertFalse(any(f.get("variable") == "HEALTHCHECK" for f in env2))

    def test_10_container_port_vs_host_port(self):
        root = _project(self, {
            "docker-compose.yml": """
services:
  api:
    build: .
    environment:
      REPORT_DATABASE_URL: postgresql://u:p@db:5433/library
  db:
    image: postgres:16-alpine
    ports:
      - "5433:5432"
""",
            "app/config.py": "import os\nREPORT_DATABASE_URL=os.getenv('REPORT_DATABASE_URL')\n",
        })
        res = envflow_engine.analyze_env_flow(root)
        self.assertTrue(any(f["id"] == "ENV-005" for f in res["findings"]))
        root2 = _project(self, {
            "docker-compose.yml": """
services:
  api:
    build: .
    environment:
      REPORT_DATABASE_URL: postgresql://u:p@db:5432/library
  db:
    image: postgres:16-alpine
    ports:
      - "5433:5432"
""",
            "app/config.py": "import os\nREPORT_DATABASE_URL=os.getenv('REPORT_DATABASE_URL')\n",
        })
        res2 = envflow_engine.analyze_env_flow(root2)
        self.assertFalse(any(f["id"] == "ENV-005" for f in res2["findings"]))

    def test_11_workflow_localhost_only_with_container(self):
        root = _project(self, {
            ".github/workflows/ci.yml": """
name: CI
jobs:
  test:
    runs-on: ubuntu-latest
    env:
      DATABASE_URL: postgresql://u:p@localhost:5432/db
    steps:
      - run: echo hi
""",
            "app/config.py": "import os\nDATABASE_URL=os.getenv('DATABASE_URL')\n",
        })
        res = envflow_engine.analyze_env_flow(root)
        self.assertFalse(any(f["id"] == "ENV-002" for f in res["findings"]))
        root2 = _project(self, {
            ".github/workflows/ci.yml": """
name: CI
jobs:
  test:
    runs-on: ubuntu-latest
    container: python:3.12
    env:
      DATABASE_URL: postgresql://u:p@localhost:5432/db
    steps:
      - run: echo hi
""",
            "app/config.py": "import os\nDATABASE_URL=os.getenv('DATABASE_URL')\n",
        })
        res2 = envflow_engine.analyze_env_flow(root2)
        self.assertTrue(any(f["id"] == "ENV-002" for f in res2["findings"]))

    def test_12_workflow_secrets_used_and_secret_ref(self):
        root = _project(self, {
            ".github/workflows/ci.yml": """
name: CI
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
        env:
          DEMO_NOTIFY_TOKEN: ${{ secrets.DEMO_NOTIFY_TOKEN }}
""",
        })
        res = envflow_engine.analyze_env_flow(root)
        self.assertEqual(res["workflows"][0]["jobs"][0]["secrets_used"], ["DEMO_NOTIFY_TOKEN"])
        v = next((x for x in res["variables"] if x["name"] == "DEMO_NOTIFY_TOKEN"), None)
        if v:
            self.assertTrue(any(d.get("value_kind") == "secret_ref" for d in v["defined_in"]))

    def test_13_code_reads_and_settings(self):
        root = _project(self, {
            "app/config.py": """
import os
from os import getenv
A = os.getenv('A')
B = os.environ.get('B')
C = os.environ['C']
D = getenv('D', 'x')
""",
            "app/settings.py": """
from pydantic_settings import BaseSettings
class S(BaseSettings):
    token: str = 'x'
    name: str
    model_config = {'env_prefix': 'APP_', 'env_file': '.env'}
""",
        })
        res = envflow_engine.analyze_env_flow(root)
        names = {v["name"] for v in res["variables"]}
        self.assertIn("A", names)
        self.assertIn("C", names)
        self.assertIn("APP_TOKEN", names)

    def test_14_image_service_vars_not_unused(self):
        root = _project(self, {
            "docker-compose.yml": """
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: library
      POSTGRES_PASSWORD: FAKE-pw
""",
        })
        res = envflow_engine.analyze_env_flow(root)
        pg = [v for v in res["variables"] if v["name"].startswith("POSTGRES_")]
        self.assertTrue(pg)
        self.assertFalse(any(f["id"] == "ENV-004" and str(f.get("variable", "")).startswith("POSTGRES_") for f in res["findings"]))
        self.assertTrue(any(v.get("consumer", "").startswith("image:") for v in pg))

    def test_15_secret_not_in_json(self):
        root = _project(self, {
            "docker-compose.yml": """
services:
  api:
    build: .
    environment:
      PASSWORD: FAKE-secret-xyz
""",
            "app/config.py": "import os\nPASSWORD=os.getenv('PASSWORD')\n",
        })
        res = envflow_engine.analyze_env_flow(root)
        self.assertNotIn("FAKE-secret-xyz", json.dumps(res, ensure_ascii=False))

    def test_16_mask_config_text_preserves_line_count(self):
        docker = "FROM python:3.12\nENV PASSWORD=FAKE-secret-xyz\n"
        out = envflow_engine.mask_config_text(docker, "Dockerfile")
        self.assertEqual(out.count("\n"), docker.count("\n"))
        self.assertNotIn("FAKE-secret-xyz", out)
        y = "services:\n  api:\n    environment:\n      PASSWORD: FAKE-secret-xyz\n"
        outy = envflow_engine.mask_config_text(y, "docker-compose.yml")
        self.assertEqual(outy.count("\n"), y.count("\n"))
        self.assertNotIn("FAKE-secret-xyz", outy)
        ini = "db_url = postgresql://u:FAKE-secret-xyz@db:5432/app\n"
        outi = envflow_engine.mask_config_text(ini, "alembic.ini")
        self.assertEqual(outi.count("\n"), ini.count("\n"))
        self.assertNotIn("FAKE-secret-xyz", outi)

    def test_17_textfile_masks_compose(self):
        from codemap_xray import read_safe_text_file
        root = REPO / "samples" / "mini-library"
        res = read_safe_text_file(root, "docker-compose.yml")
        content = res.get("content", "")
        self.assertNotIn("FAKE-compose-db-password-0000", content)
        self.assertIn("POSTGRES_PASSWORD", content)

    def test_18_mini_library_sample(self):
        res = envflow_engine.analyze_env_flow(REPO / "samples" / "mini-library")
        files = {f["path"] for f in res["files"]}
        for name in ["Dockerfile", "docker-compose.yml", "docker-compose.bad-example.yml", ".github/workflows/ci.yml", ".env", ".env.example"]:
            self.assertIn(name, files)
        self.assertTrue(all(f["parsed"] for f in res["files"]))
        vars_by = {v["name"]: v for v in res["variables"]}
        for key, line in [("DATABASE_URL", 9), ("JWT_SECRET", 8), ("LOG_LEVEL", 11)]:
            self.assertIn(key, vars_by)
            lines = [r["line"] for r in vars_by[key]["read_in_code"] if r["file"] == "app/config.py"]
            self.assertIn(line, lines)
            self.assertGreaterEqual(len(vars_by[key]["defined_in"]), 2)
        self.assertIn("PYTHON_VERSION", vars_by)
        pyv = vars_by["PYTHON_VERSION"]
        self.assertTrue(any(d.get("scope") == "from-only" or d.get("kind") == "dockerfile.arg" for d in pyv["defined_in"]))
        finding_ids = [(f["id"], f.get("file")) for f in res["findings"]]
        self.assertEqual(sum(1 for f in res["findings"] if f["id"] == "ENV-001"), 4)
        self.assertEqual(sum(1 for f in res["findings"] if f["id"] == "ENV-002"), 1)
        self.assertEqual(sum(1 for f in res["findings"] if f["id"] == "ENV-004"), 1)
        self.assertEqual(sum(1 for f in res["findings"] if f["id"] == "ENV-005"), 1)
        self.assertFalse(any(f["id"] in {"ENV-003", "ENV-006", "ENV-007"} for f in res["findings"]))
        self.assertEqual(len(res["findings"]), 7)
        dump = json.dumps(res, ensure_ascii=False)
        for secret in ["FAKE-compose-db-password-0000", "FAKE-bad-example-0000", "FAKE-ci-jwt-secret-0000"]:
            self.assertNotIn(secret, dump)


if __name__ == "__main__":
    unittest.main()
