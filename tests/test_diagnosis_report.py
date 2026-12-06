"""test_diagnosis_report.py — 6일차 진단·조치 결과표(CSV·Markdown·API) 테스트 (day6.md §B.8 케이스 1~19).

케이스 20(화면 문자열)은 프런트 담당(tests/test_frontend.py) 몫이므로 여기서는 다루지 않습니다.
분석 대상 프로젝트는 정적 분석만 하고 실행하지 않습니다.
"""
from __future__ import annotations

import ast
import csv
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from studio_servers import HAS_FASTAPI, SKIP_FASTAPI, server_builders

REPO = Path(__file__).resolve().parent.parent
DEVTOOLS = REPO / "devtools"
if str(DEVTOOLS) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS))

import audit_engine  # noqa: E402
import run_studio  # noqa: E402

MINI = REPO / "samples" / "mini-library"

COLUMNS = [
    "번호", "보안약점 유형", "보안약점 항목", "위치(파일, 함수)",
    "위험도", "진단 근거", "조치 내용", "확인 방법(테스트)",
]

KISA_TYPES = [
    "입력데이터 검증 및 표현",
    "보안기능",
    "시간 및 상태",
    "에러처리",
    "코드오류",
    "캡슐화",
    "API 오용",
]

# day6.md §B.3 보안약점 규칙 20종의 (kisa_type, KISA_ITEM) 기대 표
EXPECTED_SECURITY_RULES = {
    "SEC-001": ("보안기능", "하드코딩된 중요정보 사용"),
    "SEC-002": ("보안기능", "하드코딩된 중요정보 사용 (약한 기본값)"),
    "SEC-003": ("입력데이터 검증 및 표현", "SQL 삽입"),
    "SEC-004": ("API 오용", "위험한 함수 사용 (코드·명령어 실행)"),
    "SEC-005": ("보안기능", "부적절한 CORS 설정"),
    "SEC-006": ("보안기능", "로그에 중요정보 노출"),
    "SEC-008": ("보안기능", "환경변수 파일(.env) 저장소 노출"),
    "SEC-010": ("입력데이터 검증 및 표현", "경로 조작 및 자원 삽입"),
    "SEC-011": ("입력데이터 검증 및 표현", "크로스사이트 스크립트(XSS)"),
    "SEC-012": ("입력데이터 검증 및 표현", "위험한 형식 파일 업로드"),
    "SEC-013": ("입력데이터 검증 및 표현", "운영체제 명령어 삽입"),
    "SEC-014": ("보안기능", "부적절한 인가"),
    "SEC-015": ("보안기능", "취약한 암호화·평문 비밀번호"),
    "SEC-016": ("보안기능", "반복된 인증시도 제한 기능 부재"),
    "SEC-017": ("에러처리", "오류 메시지·디버그 정보 노출"),
    "SEC-019": ("보안기능", "신뢰할 수 없는 헤더값(X-Forwarded-For) 사용"),
    "TOC-001": ("시간 및 상태", "경쟁 조건: 검사 시점과 사용 시점(TOCTOU)"),
    "TOC-002": ("시간 및 상태", "경쟁 조건: 검사 시점과 사용 시점(TOCTOU)"),
    "DES-001": ("캡슐화", "민감 데이터 노출 가능 (응답 스키마 미지정)"),
    "DB-004": ("코드오류", "부적절한 자원 해제 (DB 세션 닫지 않음)"),
}

NON_SECURITY_RULES = {"DES-002", "DES-003", "DB-001", "DB-002", "DB-003"}

SCOPE_FIXTURE = {
    "app/__init__.py": "",
    "app/models.py": r'''
from sqlalchemy import Column, ForeignKey, Integer, String
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Author(Base):
    __tablename__ = "authors"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    books = relationship("Book")


class Book(Base):
    __tablename__ = "books"
    id = Column(Integer, primary_key=True)
    author_id = Column(Integer, ForeignKey("authors.id"))
''',
    "app/routes.py": r'''
from fastapi import APIRouter, Depends

from app.models import Author, Book

router = APIRouter()


@router.get("/books")
def list_books(db=Depends(get_db)):
    return db.query(Book).all()


@router.post("/raw")
def accept_raw(payload: dict):
    return payload


@router.get("/debug")
def run_eval(expr: str):
    return {"v": eval(expr)}


def n_plus_one(ids, db):
    out = []
    for i in ids:
        out.append(db.query(Book).get(i))
    return out


def missing_commit(db):
    db.add(Book(author_id=1))


def eager_missing(db):
    return db.query(Author).all()
''',
}

SORT_AND_RISK_FIXTURE = {
    ".env": "SECRET_KEY=FAKE-sort-secret-0000\n",
    "app/__init__.py": "",
    "app/a_low.py": r'''
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"])
router = APIRouter()


@router.get("/items")
def list_items():
    return []
''',
    "app/z_crit.py": r'''
SECRET_KEY = "FAKE-hardcoded-crit-secret"
''',
}

TEST_VERIFY_FIXTURE = {
    "app/__init__.py": "",
    "app/config.py": 'SECRET_KEY = "FAKE-unlinked-secret-0000"\n',
    "app/routes.py": r'''
from fastapi import APIRouter

router = APIRouter()


@router.get("/direct")
def ep_direct(expr: str):
    return {"v": eval(expr)}


@router.get("/indirect")
def ep_indirect(expr: str):
    return {"v": eval(expr)}


@router.get("/untested")
def ep_untested(expr: str):
    return {"v": eval(expr)}
''',
    "tests/conftest.py": r'''
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def indirect_data(client):
    return client.get("/indirect")
''',
    "tests/test_api.py": r'''
def test_d1(client):
    assert client.get("/direct").status_code == 200


def test_d2(client):
    assert client.get("/direct").status_code == 200


def test_d3(client):
    assert client.get("/direct").status_code == 200


def test_d4(client):
    assert client.get("/direct").status_code == 200


def test_via_fixture(indirect_data):
    assert indirect_data.status_code == 200
''',
}


def _report_mod():
    import diagnosis_report
    return diagnosis_report


def _sample_row(**overrides) -> dict:
    base = {
        "번호": 1,
        "보안약점 유형": "입력데이터 검증 및 표현",
        "보안약점 항목": "SQL 삽입",
        "위치(파일, 함수)": "app/routers/books.py, delete_book (33행)",
        "위험도": "높음",
        "진단 근거": "의심 — SQL 삽입 / 근거 코드: db.execute(text(sql))",
        "조치 내용": "파라미터 바인딩을 사용하세요. (자동 제안 — 실제 조치 후 직접 다듬으세요)",
        "확인 방법(테스트)": "test_delete_book (tests/test_books.py)",
    }
    base.update(overrides)
    return base


def _sample_meta(rows: list[dict], **overrides) -> dict:
    by_type = {t: sum(1 for r in rows if r["보안약점 유형"] == t) for t in KISA_TYPES}
    by_risk = {k: sum(1 for r in rows if r["위험도"] == k) for k in ("높음", "중간", "낮음")}
    base = {
        "project": "demo",
        "commit": "abc1234",
        "basis": "KISA 소프트웨어 보안약점 7개 유형 · 자동 진단(의심 항목은 직접 확인 필요)",
        "scope": "security",
        "total": len(rows),
        "by_risk": by_risk,
        "by_type": by_type,
    }
    base.update(overrides)
    return base


def _raw_http(port: int, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
    h = {"Host": f"127.0.0.1:{port}", **(headers or {})}
    for k, v in h.items():
        conn.putheader(k, v)
    conn.endheaders()
    res = conn.getresponse()
    body = res.read()
    res_headers = {k.lower(): v for k, v in res.getheaders()}
    conn.close()
    return res.status, res_headers, body


class DiagnosisReportUnitTests(unittest.TestCase):
    def _write_project(self, files: dict[str, str]) -> Path:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return root

    def test_fixtures_are_valid_python(self):
        for mapping in (SCOPE_FIXTURE, SORT_AND_RISK_FIXTURE, TEST_VERIFY_FIXTURE):
            for rel, code in mapping.items():
                if rel.endswith(".py"):
                    ast.parse(code)

    def test_case01_rule_meta_has_kisa_type_and_kisa_item_for_security_rules(self):
        self.assertTrue(hasattr(audit_engine, "KISA_ITEM"), "audit_engine.KISA_ITEM 누락")
        valid_types = set(KISA_TYPES) | {"해당 없음(설계·성능)", None}
        for rule_id, meta in audit_engine.RULE_META.items():
            self.assertIn("kisa_type", meta, rule_id)
            self.assertIn(meta["kisa_type"], valid_types, rule_id)
            if meta["kisa_type"] in KISA_TYPES:
                self.assertIn(rule_id, audit_engine.KISA_ITEM, rule_id)
                self.assertTrue(audit_engine.KISA_ITEM[rule_id].strip(), rule_id)

        for rule_id, (kisa_type, kisa_item) in EXPECTED_SECURITY_RULES.items():
            self.assertIn(rule_id, audit_engine.RULE_META, rule_id)
            self.assertEqual(audit_engine.RULE_META[rule_id]["kisa_type"], kisa_type, rule_id)
            self.assertIn(rule_id, audit_engine.KISA_ITEM, rule_id)
            self.assertEqual(audit_engine.KISA_ITEM[rule_id], kisa_item, rule_id)

    def test_case02_render_csv_bom_and_exact_headers(self):
        dr = _report_mod()
        rows = [_sample_row(번호=1), _sample_row(번호=2, 위험도="중간")]
        raw = dr.render_csv(rows)
        self.assertIsInstance(raw, bytes)
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", raw)
        parsed = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
        self.assertEqual(parsed[0], COLUMNS)
        self.assertEqual(len(parsed), 3)
        for row in parsed:
            self.assertEqual(len(row), 8)

    def test_case03_render_csv_formula_injection_defense(self):
        dr = _report_mod()
        payloads = {
            "보안약점 항목": '=HYPERLINK("http://x")',
            "위치(파일, 함수)": "+1+1",
            "진단 근거": "-2",
            "조치 내용": "@SUM(A1)",
            "확인 방법(테스트)": "\t=1",
        }
        raw = dr.render_csv([_sample_row(**payloads)])
        parsed = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
        row_map = dict(zip(parsed[0], parsed[1]))
        for col, original in payloads.items():
            self.assertTrue(row_map[col].startswith("'"), (col, row_map[col]))
            self.assertEqual(row_map[col][1:], original, col)

        raw_cr = dr.render_csv([_sample_row(**{"진단 근거": "\r=1"})])
        parsed_cr = list(csv.reader(io.StringIO(raw_cr.decode("utf-8-sig"), newline="")))
        self.assertTrue(dict(zip(parsed_cr[0], parsed_cr[1]))["진단 근거"].startswith("'"))

    def test_case04_render_csv_roundtrip_special_chars_and_korean(self):
        dr = _report_mod()
        tricky = '경로, "따옴표" 포함\n둘째 줄 한글'
        row = _sample_row(**{"위치(파일, 함수)": tricky, "조치 내용": '설명, "예시"\n다음 줄'})
        raw = dr.render_csv([row])
        parsed = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
        got = dict(zip(parsed[0], parsed[1]))
        self.assertEqual(got["위치(파일, 함수)"], tricky)
        self.assertEqual(got["조치 내용"], '설명, "예시"\n다음 줄')

    def test_case05_render_markdown_escapes_pipe_and_newline(self):
        dr = _report_mod()
        rows = [_sample_row(**{"진단 근거": "의심 — a | b\n둘째 줄", "조치 내용": "하나 | 둘\n셋"})]
        md = dr.render_markdown(_sample_meta(rows), rows)
        sec3 = md.split("## 3. 진단과 조치 결과", 1)[1].split("## 4.", 1)[0]
        data_lines = [ln for ln in sec3.splitlines() if ln.startswith("| 1 |")]
        self.assertEqual(len(data_lines), 1, sec3)
        line = data_lines[0]
        self.assertIn(r"\|", line)
        self.assertIn("<br>", line)
        cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
        self.assertEqual(len(cells), 8, line)

    def test_case06_render_markdown_structure_and_result_wording(self):
        dr = _report_mod()
        rows = [_sample_row(번호=1, **{"보안약점 유형": "입력데이터 검증 및 표현"})]
        md = dr.render_markdown(_sample_meta(rows), rows)
        self.assertTrue(md.lstrip().startswith("# 진단·조치 결과표"))
        headings = [
            "## 1. 자동 점검 도구",
            "## 2. 유형별 점검",
            "## 3. 진단과 조치 결과",
            "## 4. 조치하지 못한 것",
        ]
        positions = [md.index(h) for h in headings]
        self.assertEqual(positions, sorted(positions))

        sec2 = md.split("## 2. 유형별 점검", 1)[1].split("## 3. 진단과 조치 결과", 1)[0]
        table_rows = [
            [c.strip() for c in ln.strip().strip("|").split("|")]
            for ln in sec2.splitlines()
            if ln.startswith("|")
        ]
        # 머리글 + 구분선 + 7개 KISA 유형 행
        data_rows = table_rows[2:]
        self.assertEqual([r[0] for r in data_rows], KISA_TYPES)
        for type_name, count_txt, _, result_txt in data_rows:
            cnt = int(count_txt)
            if cnt > 0:
                self.assertEqual(result_txt, f"의심 {cnt}건 — 아래 표 확인", type_name)
            else:
                self.assertEqual(result_txt, "자동 점검에서 발견 없음 (사람이 직접 확인 필요)", type_name)

    def test_case07_scope_security_vs_all(self):
        dr = _report_mod()
        root = self._write_project(SCOPE_FIXTURE)
        audit_ids = {f["id"] for f in audit_engine.run_audit(root)["findings"]}
        self.assertTrue(NON_SECURITY_RULES <= audit_ids, audit_ids)

        meta_sec, rows_sec = dr.build_rows(root, scope="security")
        meta_all, rows_all = dr.build_rows(root, scope="all")
        self.assertEqual(meta_sec["scope"], "security")
        self.assertEqual(meta_all["scope"], "all")
        self.assertEqual([r for r in rows_sec if r["보안약점 유형"] == "해당 없음(설계·성능)"], [])
        non_sec_all = [r for r in rows_all if r["보안약점 유형"] == "해당 없음(설계·성능)"]
        self.assertEqual(len(non_sec_all), len(NON_SECURITY_RULES))
        self.assertEqual(len(rows_all), len(rows_sec) + len(NON_SECURITY_RULES))

    def test_case08_sorting_and_contiguous_numbering(self):
        dr = _report_mod()
        root = self._write_project(SORT_AND_RISK_FIXTURE)
        _, rows = dr.build_rows(root, scope="all")
        self.assertEqual([r["번호"] for r in rows], list(range(1, len(rows) + 1)))

        risk_rank = {"높음": 0, "중간": 1, "낮음": 2}

        def sort_key(row: dict) -> tuple[int, str, int]:
            loc = row["위치(파일, 함수)"]
            m = re.match(r"^([^,(]+).*?\((\d+)행\)$", loc)
            self.assertIsNotNone(m, loc)
            return risk_rank[row["위험도"]], m.group(1).strip(), int(m.group(2))

        keys = [sort_key(r) for r in rows]
        self.assertEqual(keys, sorted(keys))
        # .env(HIGH→높음)가 app/z_crit.py(CRITICAL→높음)보다 파일명 순으로 먼저 와야 함
        self.assertTrue(rows[0]["위치(파일, 함수)"].startswith(".env"))

    def test_case09_risk_level_mapping(self):
        dr = _report_mod()
        root = self._write_project(SORT_AND_RISK_FIXTURE)
        raw_findings = audit_engine.run_audit(root)["findings"]
        self.assertEqual({f["severity"] for f in raw_findings}, {"CRITICAL", "HIGH", "MEDIUM", "LOW"})

        _, rows = dr.build_rows(root, scope="all")
        by_file = {r["위치(파일, 함수)"].split(",")[0].split(" (")[0]: r["위험도"] for r in rows}
        self.assertEqual(by_file[".env"], "높음")         # HIGH → 높음
        self.assertEqual(by_file["app/z_crit.py"], "높음")  # CRITICAL → 높음
        medium_rows = [r for r in rows if r["위험도"] == "중간"]
        low_rows = [r for r in rows if r["위험도"] == "낮음"]
        self.assertEqual(len(medium_rows), 1)  # SEC-005 MEDIUM → 중간
        self.assertEqual(len(low_rows), 1)     # DES-003 LOW → 낮음

    def test_case10_test_verification_four_formats(self):
        dr = _report_mod()
        root = self._write_project(TEST_VERIFY_FIXTURE)
        _, rows = dr.build_rows(root, scope="security")
        by_loc = {r["위치(파일, 함수)"]: r for r in rows}

        unlinked = next(r for loc, r in by_loc.items() if loc.startswith("app/config.py"))
        self.assertEqual(unlinked["확인 방법(테스트)"], "테스트 없음 — 작성 필요(엔드포인트에 연결되지 않은 코드)")

        direct = next(r for loc, r in by_loc.items() if "ep_direct" in loc)
        direct_cell = direct["확인 방법(테스트)"]
        for name in ("test_d1", "test_d2", "test_d3"):
            self.assertIn(name, direct_cell)
        self.assertNotIn("test_d4", direct_cell)
        self.assertIn("tests/test_api.py", direct_cell)
        self.assertIn("외 1개", direct_cell)
        self.assertNotIn("(간접)", direct_cell)

        indirect = next(r for loc, r in by_loc.items() if "ep_indirect" in loc)
        indirect_cell = indirect["확인 방법(테스트)"]
        self.assertRegex(
            indirect_cell,
            r"^`?test_via_fixture`?(?: \(간접\))? \(tests/test_api\.py\)(?: \(간접\))?$",
        )
        self.assertIn("(간접)", indirect_cell)

        untested = next(r for loc, r in by_loc.items() if "ep_untested" in loc)
        self.assertEqual(
            untested["확인 방법(테스트)"],
            f"테스트 없음 — 작성 필요: test_{untested['번호']:02d}_ep_untested (GET /untested)",
        )

    def test_case11_read_git_commit_without_subprocess(self):
        dr = _report_mod()
        boom = AssertionError("read_git_commit은 subprocess를 호출하면 안 됩니다")
        with mock.patch.object(subprocess, "run", side_effect=boom), \
                mock.patch.object(subprocess, "Popen", side_effect=boom), \
                mock.patch.object(subprocess, "check_output", side_effect=boom), \
                mock.patch.object(subprocess, "call", side_effect=boom), \
                mock.patch.object(subprocess, "check_call", side_effect=boom):
            # 1) loose ref
            r1 = self._write_project({
                ".git/HEAD": "ref: refs/heads/main\n",
                ".git/refs/heads/main": "a1b2c3d4e5f6789012345678901234567890abcd\n",
            })
            self.assertEqual(dr.read_git_commit(r1), "a1b2c3d")

            # 2) packed-refs only
            r2 = self._write_project({
                ".git/HEAD": "ref: refs/heads/main\n",
                ".git/packed-refs": "# pack-refs with: peeled\n1234567890abcdef1234567890abcdef12345678 refs/heads/main\n",
            })
            self.assertEqual(dr.read_git_commit(r2), "1234567")

            # 3) no .git
            r3 = self._write_project({"app.py": "x = 1\n"})
            self.assertIsNone(dr.read_git_commit(r3))

            # 4) .git is a regular file (worktree)
            r4 = self._write_project({".git": "gitdir: /tmp/worktrees/demo\n"})
            self.assertIsNone(dr.read_git_commit(r4))

            # 5) HEAD must not follow a link to a file outside .git.
            external_dir = tempfile.TemporaryDirectory()
            self.addCleanup(external_dir.cleanup)
            external = Path(external_dir.name) / "HEAD"
            external.write_text("abcdef0123456789abcdef0123456789abcdef01\n", encoding="ascii")
            r5 = self._write_project({".git/HEAD": ""})
            (r5 / ".git" / "HEAD").unlink()
            (r5 / ".git" / "HEAD").symlink_to(external)
            self.assertIsNone(dr.read_git_commit(r5))
            r8 = self._write_project({
                ".git/HEAD": "ref: refs/heads/main\n",
                ".git/packed-refs": "abcdef0123456789abcdef0123456789abcdef01 refs/heads/main\n",
            })
            (r8 / ".git" / "refs" / "heads").mkdir(parents=True)
            (r8 / ".git" / "refs" / "heads" / "main").symlink_to(external)
            self.assertIsNone(dr.read_git_commit(r8))

            # 6) Oversized metadata and FIFOs are rejected without blocking reads.
            r6 = self._write_project({".git/HEAD": "a" * 4097})
            self.assertIsNone(dr.read_git_commit(r6))
            if hasattr(os, "mkfifo"):
                r7 = self._write_project({".git/HEAD": ""})
                (r7 / ".git" / "HEAD").unlink()
                os.mkfifo(r7 / ".git" / "HEAD")
                self.assertIsNone(dr.read_git_commit(r7))

            # 7) A broken .git link must not fall through to a parent repository.
            td = tempfile.TemporaryDirectory()
            self.addCleanup(td.cleanup)
            parent = Path(td.name)
            (parent / ".git").mkdir()
            (parent / ".git" / "HEAD").write_text("1234567890abcdef1234567890abcdef12345678\n", encoding="ascii")
            child = parent / "child"
            child.mkdir()
            (child / ".git").symlink_to(parent / "missing-git", target_is_directory=True)
            self.assertIsNone(dr.read_git_commit(child))

    def test_case12_mini_library_security_rows_and_order(self):
        dr = _report_mod()
        meta, rows = dr.build_rows(MINI, scope="security")
        self.assertEqual(meta["project"], "mini-library")
        self.assertEqual(meta["scope"], "security")
        self.assertEqual(meta["total"], 8)
        self.assertEqual(meta["by_risk"], {"높음": 7, "중간": 1, "낮음": 0})
        self.assertEqual(list(meta["by_type"]), KISA_TYPES)
        self.assertEqual(len(rows), 8)
        self.assertEqual([r["번호"] for r in rows], list(range(1, 9)))

        expected = [
            (1, "보안기능", "환경변수 파일(.env) 저장소 노출", ".env (1행)", "높음", "확인됨 — "),
            (2, "보안기능", "하드코딩된 중요정보 사용 (약한 기본값)", "app/config.py (8행)", "높음", "확인됨 — "),
            (3, "보안기능", "하드코딩된 중요정보 사용", "app/config.py (10행)", "높음", "확인됨 — "),
            (4, "캡슐화", "민감 데이터 노출 가능 (응답 스키마 미지정)", "app/routers/books.py, delete_book (27행)", "높음", "의심 — "),
            (5, "입력데이터 검증 및 표현", "SQL 삽입", "app/routers/books.py, delete_book (33행)", "높음", "의심 — "),
            (6, "API 오용", "위험한 함수 사용 (코드·명령어 실행)", "app/routers/books.py, debug_eval (42행)", "높음", "의심 — "),
            (7, "보안기능", "부적절한 CORS 설정", "main.py (13행)", "높음", "확인됨 — "),
            (8, "보안기능", "반복된 인증시도 제한 기능 부재", "app/routers/auth.py, login (11행)", "중간", "의심 — "),
        ]
        for row, (no, ktype, kitem, loc, risk, basis_prefix) in zip(rows, expected):
            self.assertEqual(
                (row["번호"], row["보안약점 유형"], row["보안약점 항목"], row["위치(파일, 함수)"], row["위험도"]),
                (no, ktype, kitem, loc, risk),
            )
            self.assertTrue(row["진단 근거"].startswith(basis_prefix), (no, row["진단 근거"]))
            self.assertTrue(row["조치 내용"].endswith("(자동 제안 — 실제 조치 후 직접 다듬으세요)"), no)

    def test_case13_mini_library_verification_column(self):
        dr = _report_mod()
        _, rows = dr.build_rows(MINI, scope="security")
        by_no = {r["번호"]: r["확인 방법(테스트)"] for r in rows}

        # 번호 4(DES-001), 5(SEC-003): delete_book → test_delete_book, test_delete_missing_book_returns_404 (tests/test_books.py)
        for no in (4, 5):
            cell = by_no[no]
            self.assertRegex(
                cell,
                r"^`?test_delete_book`? \(tests/test_books\.py\), `?test_delete_missing_book_returns_404`? \(tests/test_books\.py\)$",
            )
            self.assertNotIn("(간접)", cell)

        # 번호 6(SEC-004): debug_eval
        self.assertEqual(by_no[6], "테스트 없음 — 작성 필요: test_06_debug_eval (GET /books/debug)")

        # 번호 8(SEC-016): login → test_me_with_token (tests/test_auth.py) (간접)
        self.assertRegex(
            by_no[8],
            r"^`?test_me_with_token`?(?: \(간접\))? \(tests/test_auth\.py\)(?: \(간접\))?$",
        )
        self.assertIn("(간접)", by_no[8])

        # 번호 1(.env), 2·3(app/config.py), 7(main.py)
        for no in (1, 2, 3, 7):
            self.assertEqual(by_no[no], "테스트 없음 — 작성 필요(엔드포인트에 연결되지 않은 코드)", no)

    def test_case14_mini_library_scope_all(self):
        dr = _report_mod()
        meta, rows = dr.build_rows(MINI, scope="all")
        self.assertEqual(meta["scope"], "all")
        self.assertEqual(meta["total"], 10)
        self.assertEqual(meta["by_risk"], {"높음": 7, "중간": 1, "낮음": 2})
        self.assertEqual(len(rows), 10)
        low_rows = [r for r in rows if r["위험도"] == "낮음"]
        self.assertEqual(len(low_rows), 2)
        self.assertEqual({r["보안약점 유형"] for r in low_rows}, {"해당 없음(설계·성능)"})
        self.assertEqual(
            [r["위치(파일, 함수)"] for r in low_rows],
            ["app/routers/books.py, list_books (12행)", "app/services/book_service.py, list_books (7행)"],
        )


@unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
class DiagnosisReportParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from studio_servers import build_fastapi_server
        cls.legacy = run_studio.build_legacy_server(MINI, 0)
        threading.Thread(target=cls.legacy.serve_forever, daemon=True).start()
        cls.fast = build_fastapi_server(MINI, 0)

    @classmethod
    def tearDownClass(cls):
        cls.legacy.shutdown()
        cls.legacy.server_close()
        cls.fast.shutdown()

    def test_case15_json_parity(self):
        for path, expected_len in (("/api/diagnosis_report", 8), ("/api/diagnosis_report?scope=all", 10)):
            with self.subTest(path=path):
                st_l, _, raw_l = _raw_http(self.legacy.server_address[1], path)
                st_f, _, raw_f = _raw_http(self.fast.server_address[1], path)
                self.assertEqual((st_l, st_f), (200, 200))
                body_l, body_f = json.loads(raw_l), json.loads(raw_f)
                self.assertEqual(body_l, body_f)
                self.assertEqual(body_f["columns"], COLUMNS)
                self.assertEqual(len(body_f["rows"]), expected_len)

    def test_case16_text_format_parity(self):
        for path, expected_ct in (
            ("/api/diagnosis_report?format=csv", "text/csv; charset=utf-8"),
            ("/api/diagnosis_report?format=md", "text/markdown; charset=utf-8"),
        ):
            with self.subTest(path=path):
                st_l, hdr_l, body_l = _raw_http(self.legacy.server_address[1], path)
                st_f, hdr_f, body_f = _raw_http(self.fast.server_address[1], path)
                self.assertEqual((st_l, st_f), (200, 200))
                self.assertEqual(hdr_l.get("content-type"), expected_ct)
                self.assertEqual(hdr_f.get("content-type"), expected_ct)
                self.assertEqual(hdr_l.get("x-content-type-options"), "nosniff")
                self.assertEqual(hdr_f.get("x-content-type-options"), "nosniff")
                self.assertEqual(hdr_l.get("cache-control"), "no-store")
                self.assertEqual(hdr_f.get("cache-control"), "no-store")
                self.assertEqual(body_l, body_f)


class _DiagnosisServerMixin:
    builder = None
    server_kind = ""

    @classmethod
    def setUpClass(cls):
        cls.srv = cls.builder(MINI, 0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_case17_download_headers(self):
        for fmt, filename in (("csv", "diagnosis-report.csv"), ("md", "diagnosis-report.md")):
            with self.subTest(fmt=fmt):
                st, hdr, body = _raw_http(self.port, f"/api/diagnosis_report?format={fmt}&download=1")
                self.assertEqual(st, 200)
                self.assertEqual(hdr.get("content-disposition"), f'attachment; filename="{filename}"')
                self.assertEqual(hdr.get("x-content-type-options"), "nosniff")
                if fmt == "csv":
                    self.assertTrue(body.startswith(b"\xef\xbb\xbf"))

    def test_case18_invalid_format_and_scope(self):
        expected_status = 422 if self.server_kind == "fastapi" else 400
        for path in ("/api/diagnosis_report?format=xml", "/api/diagnosis_report?scope=x"):
            with self.subTest(path=path):
                st, _, raw = _raw_http(self.port, path)
                self.assertEqual(st, expected_status)
                data = json.loads(raw)
                self.assertIn("error", data)
                self.assertTrue(any("가" <= ch <= "힣" for ch in str(data["error"])), data)

    def test_case19_bad_host_and_no_secret_leak(self):
        st, _, _ = _raw_http(self.port, "/api/diagnosis_report", headers={"Host": "evil.example:9999"})
        self.assertEqual(st, 403)

        secrets = (
            "FAKE-demo-jwt-secret-0000",
            "FAKE-demo-password-0000",
            "FAKE-weak-default-for-demo",
        )
        for fmt in ("json", "csv", "md"):
            with self.subTest(fmt=fmt):
                st, _, raw = _raw_http(self.port, f"/api/diagnosis_report?format={fmt}")
                self.assertEqual(st, 200)
                text = raw.decode("utf-8", errors="replace")
                for secret in secrets:
                    self.assertNotIn(secret, text, (fmt, secret))


for _name, _builder in server_builders():
    _cls = type(
        f"DiagnosisServer_{_name}",
        (_DiagnosisServerMixin, unittest.TestCase),
        {"builder": staticmethod(_builder), "server_kind": _name},
    )
    globals()[_cls.__name__] = _cls
del _name, _builder, _cls


if __name__ == "__main__":
    unittest.main()
