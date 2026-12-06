from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "devtools"))

import auth_matrix
import contract_engine


FIXTURE = ROOT / "tests" / "fixtures" / "course_patterns"


class AuthStatusPatternTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = auth_matrix.analyze_auth_matrix(FIXTURE)
        cls.contracts = contract_engine.analyze_contracts_and_pipeline(FIXTURE)["contracts"]
        cls.by_path = {(c["method"], c["full_path"]): c for c in cls.contracts}

    def test_alias_classification_and_public_entrypoints(self):
        rows = {(e["method"], e["full_path"]): e for e in self.auth["endpoints"]}
        self.assertEqual(rows[("GET", "/me")]["level"], "AUTH_REQUIRED")
        self.assertIn("로그인이 필요합니다", rows[("GET", "/me")]["access_summary"])
        self.assertEqual(rows[("GET", "/me")]["access_file"], "app/dependencies.py")
        self.assertIsNotNone(rows[("GET", "/me")]["access_line"])
        for path in ("/auth/signup", "/auth/token", "/auth/refresh", "/auth/logout"):
            self.assertEqual(rows[("POST", path)]["level"], "PUBLIC")
        signup = self.by_path[("POST", "/auth/signup")]
        self.assertEqual([s["code"] for s in signup["status_codes"]], [201, 409])
        self.assertNotIn(401, [s["code"] for s in signup["status_codes"]])
        self.assertIn(204, [s["code"] for s in self.by_path[("POST", "/auth/logout")]["status_codes"]])
        self.assertEqual(rows[("GET", "/admin")]["level"], "RBAC_OR_OWNER")
        owner = rows[("GET", "/owned/{item_id}")]
        self.assertEqual(owner["level"], "RBAC_OR_OWNER")
        self.assertEqual(owner["access_file"], "app/services.py")
        self.assertEqual(owner["access_line"], 9)

    def test_inputs_and_status_sources(self):
        c = self.by_path[("GET", "/items")]
        self.assertEqual({q["name"] for q in c["inputs"]["query"]}, {"skip", "limit", "mode"})
        self.assertFalse(c["inputs"]["body"])
        me = self.by_path[("GET", "/me")]
        self.assertNotIn(422, [s["code"] for s in me["status_codes"]])
        create = self.by_path[("POST", "/items")]
        codes = {s["code"]: s for s in create["status_codes"]}
        self.assertEqual({201, 401, 403, 404, 409} & set(codes), {201, 401, 403, 404, 409})
        self.assertEqual(codes[409]["desc"], "중복 ISBN")
        self.assertEqual(codes[201]["line"], 44)
        self.assertTrue(all("file" in s and "line" in s for s in create["status_codes"]))
        self.assertEqual(codes[409]["file"], "app/services.py")
        self.assertEqual(codes[409]["line"], 2)

    def test_access_summary_contract_and_response_object(self):
        self.assertIn("access_summary", self.by_path[("GET", "/me")])
        health = self.by_path[("GET", "/health")]
        self.assertIn(503, [s["code"] for s in health["status_codes"]])


if __name__ == "__main__":
    unittest.main()
