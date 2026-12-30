"""종합 보고서 새 출력 형식(묶기·우선순위·겹침·일시·안내·화면 내려받기)을 검증합니다."""
from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from studio_servers import HAS_FASTAPI, REPO, SKIP_FASTAPI, server_builders
from test_frontend_scan import _http_json
from frontend_loader import load_frontend, render_page
import comprehensive_report as report
import studio_legacy

MINI = REPO / "samples/mini-library"
VULN = REPO / "samples/vuln-demo"
API = "/api/comprehensive_report"
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def sec(data, sid):
    return next(s for s in data["document"] if s["id"] == sid)


def stage_groups(data, stage):
    return [s for s in data["document"] if s["id"].startswith(f"{stage}-")]


def explain_map(section):
    return dict(section["tables"][0]["rows"])


def make_finding(
    rule_id,
    title,
    file="app/main.py",
    line=10,
    severity="HIGH",
    category="SECURITY",
    verdict="suspected",
    func="",
    risk="위험 설명",
    fix="조치 설명",
    what="",
):
    return {
        "id": rule_id, "severity": severity, "category": category, "title": title,
        "file": file, "line": line, "snippet": "code()", "risk": risk, "fix": fix,
        "what": what, "lesson": None, "verdict": verdict, "caveat": "", "func": func,
    }


def make_ep(method, path, file="app/main.py", line=10, func_name="handler"):
    return {"id": f"{method} {path}", "method": method, "full_path": path,
            "file": file, "line": line, "func_name": func_name}


class ReportFormatTests(unittest.TestCase):
    def patch_engines(
        self,
        *,
        project=None,
        findings=(),
        score=80,
        grade="B",
        rule_errors=(),
        migrations=None,
        auth=None,
        detect=None,
        testmap=None,
        contracts=None,
    ):
        proj = project if project is not None else {"models": [], "endpoints": []}
        audit = {
            "findings": list(findings), "score": score, "grade": grade, "rule_errors": list(rule_errors),
            "by_severity": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0},
            "by_category": {"SECURITY": 0, "DESIGN": 0, "PERF_DB": 0},
            "score_detail": {"rows": [
                {"severity": "CRITICAL", "weight": 20}, {"severity": "HIGH", "weight": 12},
                {"severity": "MEDIUM", "weight": 6}, {"severity": "LOW", "weight": 2},
            ]},
        }
        alembic = migrations if migrations is not None else {
            "initialized": False, "revisions": [],
            "drift": {"unmigrated_tables": [], "unmigrated_columns": [], "orphan_tables": [], "orphan_columns": []},
        }
        auth_data = auth if auth is not None else {"warnings": [], "endpoints": []}
        detect_data = detect if detect is not None else {"signals": [], "endpoints": []}
        tm_data = testmap if testmap is not None else {
            "endpoints": [{"id": f"{e['method']} {e['full_path']}", "method": e["method"], "path": e["full_path"],
                           "status_asserts": [], "covered": True} for e in proj.get("endpoints", [])],
            "tests": [], "warnings": [],
        }
        contract_data = contracts if contracts is not None else {"contracts": []}
        for target, val in (
            ("codemap.scan_project", proj),
            ("audit_engine.run_audit", audit),
            ("alembic_tracker.track_alembic", alembic),
            ("auth_matrix.analyze_auth_matrix", auth_data),
            ("detect_coverage.analyze_detect_coverage", detect_data),
            ("testmap_engine.analyze_test_map", tm_data),
            ("contract_engine.analyze_contracts_and_pipeline", contract_data),
        ):
            self.enterContext(patch(target, return_value=val))

    def test_f01_document_structure_and_counts(self):
        data = report.build_comprehensive_report(MINI, [])
        ids = [s["id"] for s in data["document"]]
        main_ids = [sid for sid in ids if "-" not in sid]
        self.assertEqual(main_ids, ["summary", "overview", "priority", "overlap", "sources",
                                    "current", "potential", "gap", "limits"])
        for sid, expected_level in (("summary", 2), ("overview", 2), ("priority", 3), ("overlap", 3),
                                    ("sources", 2), ("current", 2), ("potential", 2), ("gap", 2), ("limits", 2)):
            self.assertEqual(sec(data, sid)["level"], expected_level)
        for stage in ("current", "potential", "gap"):
            groups = stage_groups(data, stage)
            self.assertTrue(all(g["level"] == 3 for g in groups))
            # 묶음 제목의 건수 합이 단계 건수와 같아야 합니다.
            total = sum(int(re.search(r"\((\d+)건\)", g["title"]).group(1)) for g in groups)
            self.assertEqual(total, data["summary"]["counts"][stage])
        ov = {r[0]: (r[1], r[2]) for r in sec(data, "overview")["rows"]}
        self.assertEqual(ov, {
            "지금 문제": ("4건", "4종"), "잠재적 문제": ("7건", "7종"),
            "허점": ("20건", "5종"), "합계": ("31건", "16종"),
        })
        self.assertIsNone(EMOJI_RE.search(json.dumps(data["document"], ensure_ascii=False)))
        self.assertIsNone(EMOJI_RE.search(data["markdown"]))

        excluded = report.build_comprehensive_report(MINI, [{"kind": "dir", "path": "app"}])
        ov_ex = {r[0]: (r[1], r[2]) for r in sec(excluded, "overview")["rows"]}
        self.assertEqual(ov_ex, {
            "지금 문제": ("2건", "2종"), "잠재적 문제": ("0건", "0종"),
            "허점": ("0건", "0종"), "합계": ("2건", "2종"),
        })

    def test_f02_grouping_by_rule_and_source(self):
        findings = [
            make_finding("SEC-004", "임의 코드 실행 위험 함수 사용 (eval)", "app/a.py", 10, "HIGH", "SECURITY", "suspected"),
            make_finding("SEC-004", "임의 코드 실행 위험 함수 사용 (eval)", "app/a.py", 10, "HIGH", "SECURITY", "suspected"),
            make_finding("SEC-004", "임의 코드 실행 위험 함수 사용 (builtins.exec)", "app/a.py", 20, "HIGH", "SECURITY", "suspected"),
            make_finding("SEC-005", "CORS 전체 허용", "app/b.py", 5, "HIGH", "SECURITY", "confirmed"),
            make_finding("SEC-005", "CORS 출처 전체 허용", "app/b.py", 9, "MEDIUM", "SECURITY", "confirmed"),
        ]
        migrations = {
            "initialized": True,
            "revisions": [{"file": "alembic/r1.py", "operations": [{"table": "old_tbl", "line": 7}]}],
            "drift": {
                "unmigrated_tables": [{"table": "t1", "file": "app/m.py", "line": 1}],
                "unmigrated_columns": [{"table": "t1", "column": "c1", "file": "app/m.py", "line": 2}],
                "orphan_tables": [{"table": "old_tbl"}],
                "orphan_columns": [{"table": "books", "column": "col"}],
            },
        }
        detect = {
            "signals": [{"id": "log", "title": "로그 남기기", "why": "추적 필요"},
                        {"id": "rate", "title": "요청 제한", "why": "제한 필요"}],
            "endpoints": [
                {"method": "GET", "full_path": "/a", "file": "app/r.py", "line": 1, "gaps": ["log", "rate"],
                 "log": {"status": "MISSING", "status_label": "없음"}, "rate": {"status": "MISSING", "status_label": "없음", "required": True}},
                {"method": "GET", "full_path": "/b", "file": "app/r.py", "line": 2, "gaps": ["log"],
                 "log": {"status": "PARTIAL", "status_label": "일부"}},
            ],
        }
        self.patch_engines(
            project={"models": [{"tablename": "books", "file": "app/m.py", "line": 5}], "endpoints": []},
            findings=findings, migrations=migrations, detect=detect,
        )
        data = report.build_comprehensive_report(MINI, [])
        # SEC-004 2건(중복 1건 제거)은 potential의 1종, 제목에서 (eval) 제거
        pot = stage_groups(data, "potential")
        sec004 = next(g for g in pot if g["title"].endswith("— SEC-004"))
        self.assertIn("임의 코드 실행 위험 함수 사용 (2건)", sec004["title"])
        self.assertEqual([r[1] for r in sec004["rows"]], [
            "임의 코드 실행 위험 함수 사용 (eval)",
            "임의 코드 실행 위험 함수 사용 (builtins.exec)",
        ])
        # 같은 SEC-005라도 단계(current vs potential)가 다르면 분리
        self.assertTrue(any(g["title"].endswith("— SEC-005") for g in stage_groups(data, "current")))
        self.assertTrue(any(g["title"].endswith("— SEC-005") for g in pot))
        # Alembic 4종 분리
        alembic_titles = [g["title"] for g in stage_groups(data, "current") if g["title"].endswith("— Alembic")]
        self.assertEqual(len(alembic_titles), 4)
        # 탐지 신호별 분리 및 일부/없음 보존
        gaps = stage_groups(data, "gap")
        log_g = next(g for g in gaps if "로그 남기기 부족" in g["title"])
        self.assertIn("GET /a (r.py:1, 없음)", log_g["rows"][0][2])
        self.assertIn("GET /b (r.py:2, 일부)", log_g["rows"][0][2])
        rate_g = next(g for g in gaps if "요청 제한 부족" in g["title"])
        self.assertEqual(rate_g["rows"], [["1", "GET /a", "app/r.py:1", "없음"]])

    def test_f03_severity_and_verdicts(self):
        findings = [
            make_finding("SEC-001", "혼합1", "app/a.py", 1, "HIGH", "SECURITY", "suspected"),
            make_finding("SEC-001", "혼합2", "app/a.py", 2, "LOW", "SECURITY", "suspected"),
            make_finding("SEC-001", "혼합3", "app/a.py", 3, "LOW", "SECURITY", "suspected"),
            make_finding("DB-001", "판정없음", "app/a.py", 4, "MEDIUM", "PERF_DB", "other"),
        ]
        migrations = {
            "initialized": True, "revisions": [],
            "drift": {"unmigrated_tables": [{"table": "t", "file": "app/m.py", "line": 1}],
                      "unmigrated_columns": [], "orphan_tables": [], "orphan_columns": []},
        }
        ep = make_ep("POST", "/items", "app/a.py", 10)
        self.patch_engines(
            project={"models": [], "endpoints": [ep]},
            findings=findings, migrations=migrations,
            auth={"warnings": [ep], "endpoints": [dict(ep, level="UNVERIFIED")]},
            detect={"signals": [{"id": "auth", "title": "인증 실패 처리"}],
                    "endpoints": [dict(ep, gaps=["auth"], auth={"status": "MISSING", "status_label": "없음"})]},
            testmap={"endpoints": [{"id": "POST /items", "method": "POST", "path": "/items",
                                    "status_asserts": [500], "covered": False}], "tests": [], "warnings": []},
            contracts={"contracts": [dict(ep, status_codes=[{"code": 200}])]},
        )
        data = report.build_comprehensive_report(MINI, [])
        pot = stage_groups(data, "potential")
        mixed = next(g for g in pot if g["title"].endswith("— SEC-001"))
        self.assertEqual(explain_map(mixed)["위험도 · 판정"], "HIGH · 의심 1건; LOW · 의심 2건 (출처: 코드 진단)")
        self.assertEqual(mixed["columns"][-1], "위험도 · 판정")
        self.assertEqual([r[-1] for r in mixed["rows"]], ["HIGH · 의심", "LOW · 의심", "LOW · 의심"])
        no_verdict = next(g for g in pot if g["title"].endswith("— DB-001"))
        self.assertEqual(explain_map(no_verdict)["위험도 · 판정"], "MEDIUM · 판정 없음 (출처: 코드 진단)")
        alembic_g = next(g for g in stage_groups(data, "current") if g["title"].endswith("— Alembic"))
        self.assertEqual(explain_map(alembic_g)["위험도 · 판정"], "위험도 없음 · 확인됨 (출처: Alembic)")
        for stage in ("potential", "gap"):
            for g in stage_groups(data, stage):
                if not g["title"].endswith(("— SEC-001", "— DB-001")):
                    self.assertIn("위험도 없음 · 의심", explain_map(g)["위험도 · 판정"])

    def test_f04_top_three_deterministic(self):
        # 0건
        self.patch_engines()
        empty = report.build_comprehensive_report(MINI, [])
        self.assertEqual(sec(empty, "priority")["rows"], [])
        self.assertEqual(sec(empty, "priority")["messages"], ["해당하는 항목이 없습니다."])

        # 1건
        self.patch_engines(findings=[make_finding("DES-001", "응답 미지정", "app/a.py", 1, "HIGH", "DESIGN", "suspected")])
        one = report.build_comprehensive_report(MINI, [])
        self.assertEqual(len(sec(one, "priority")["rows"]), 1)

        # 전체 정렬 키 + 입력 순서 불변성 검증
        findings = [
            make_finding("SEC-014", "인가 404", "app/g.py", 1, "HIGH", "SECURITY", "suspected"),
            make_finding("SEC-003", "SQL 삽입", "app/p.py", 1, "CRITICAL", "SECURITY", "suspected"),
            make_finding("SEC-005", "CORS 전체", "app/c.py", 1, "HIGH", "SECURITY", "confirmed"),
            make_finding("DES-001", "설계 HIGH", "app/d.py", 1, "HIGH", "DESIGN", "suspected"),
            make_finding("DB-004", "DB HIGH", "app/d.py", 2, "HIGH", "PERF_DB", "suspected"),
            make_finding("TOC-001", "경쟁 HIGH", "app/d.py", 3, "HIGH", "SECURITY", "suspected"),
            make_finding("SEC-016", "보안 MEDIUM", "app/d.py", 4, "MEDIUM", "SECURITY", "suspected"),
            make_finding("SEC-015", "보안 LOW", "app/d.py", 5, "LOW", "SECURITY", "suspected"),
        ]
        migrations = {
            "initialized": True, "revisions": [],
            "drift": {"unmigrated_tables": [{"table": "t", "file": "app/m.py", "line": 1}],
                      "unmigrated_columns": [], "orphan_tables": [], "orphan_columns": []},
        }
        self.patch_engines(findings=findings, migrations=migrations)
        first = report.build_comprehensive_report(MINI, [])
        # 우선 그룹(CRITICAL/HIGH SEC-): current SEC-005 -> potential SEC-003 -> gap SEC-014
        self.assertEqual([r[1] for r in sec(first, "priority")["rows"]], [
            "CORS 전체 (1건)", "SQL 삽입 (1건)", "인가 404 (1건)",
        ])
        # 입력 순서를 뒤집어도 동일한 결과
        self.patch_engines(findings=list(reversed(findings)), migrations=migrations)
        second = report.build_comprehensive_report(MINI, [])
        self.assertEqual(sec(first, "priority")["rows"], sec(second, "priority")["rows"])

        # 우선 보안 규칙을 빼면 지금 문제(Alembic)가 DES-001, DB-004, TOC-001, MEDIUM/LOW SEC-보다 먼저
        non_prio = [f for f in findings if f["id"] not in ("SEC-005", "SEC-003", "SEC-014")]
        self.patch_engines(findings=non_prio, migrations=migrations)
        third = report.build_comprehensive_report(MINI, [])
        self.assertEqual(sec(third, "priority")["rows"][0][1], "마이그레이션에 없는 테이블 (1건)")
        # 허점의 SEC-014 HIGH 단독이면 Alembic보다 먼저
        self.patch_engines(findings=[findings[0]], migrations=migrations)
        fourth = report.build_comprehensive_report(MINI, [])
        self.assertEqual([r[1] for r in sec(fourth, "priority")["rows"]], [
            "인가 404 (1건)", "마이그레이션에 없는 테이블 (1건)",
        ])

    def test_f05_overlapping_apis(self):
        eps = [
            make_ep("GET", "/books", "app/books.py", 10, "list_books"),
            make_ep("POST", "/books", "app/books.py", 20, "create_book"),
            make_ep("GET", "/multi", "app/multi.py", 30, "multi_fn"),
            make_ep("POST", "/multi", "app/multi.py", 30, "multi_fn"),
            make_ep("GET", "/lineonly", "app/line.py", 40, "line_fn"),
        ]
        findings = [
            # 제목으로 연결
            make_finding("DES-003", "페이지네이션 없음 (GET /books)", "app/books.py", 12, "LOW", "DESIGN", "suspected"),
            # 같은 규칙 2건은 1종
            make_finding("DES-003", "페이지네이션 없음2 (GET /books)", "app/books.py", 13, "LOW", "DESIGN", "suspected"),
            # func로 multi_fn의 GET/POST 모두 연결
            make_finding("DB-002", "N+1 조회 (multi_fn)", "app/multi.py", 35, "LOW", "PERF_DB", "suspected", func="multi_fn"),
            # func 없고 line으로 연결
            make_finding("SEC-004", "위험 함수 (eval)", "app/line.py", 40, "HIGH", "SECURITY", "suspected", func=""),
            # 연결 안 된 서비스 파일 진단
            make_finding("SEC-001", "시크릿", "app/service.py", 5, "CRITICAL", "SECURITY", "confirmed", func="helper"),
        ]
        detect = {
            "signals": [{"id": "log", "title": "로그 남기기"}],
            "endpoints": [
                dict(ep, gaps=["log"], log={"status": "MISSING", "status_label": "없음"})
                for ep in eps
            ],
        }
        self.patch_engines(
            project={"models": [], "endpoints": eps},
            findings=findings,
            auth={"warnings": [eps[1]], "endpoints": []},
            detect=detect,
            testmap={"endpoints": [
                {"id": "GET /books", "method": "GET", "path": "/books", "status_asserts": [], "covered": False},
                {"id": "POST /books", "method": "POST", "path": "/books", "status_asserts": [], "covered": True},
                {"id": "GET /multi", "method": "GET", "path": "/multi", "status_asserts": [], "covered": True},
                {"id": "POST /multi", "method": "POST", "path": "/multi", "status_asserts": [], "covered": True},
                {"id": "GET /lineonly", "method": "GET", "path": "/lineonly", "status_asserts": [], "covered": True},
            ], "tests": [], "warnings": []},
        )
        data = report.build_comprehensive_report(MINI, [])
        rows = sec(data, "overlap")["rows"]
        # GET /books: 3종 (DES-003, untested, log) — 같은 DES-003 2건은 1종으로 집계
        self.assertEqual(rows[0][0], "GET /books")
        self.assertTrue(rows[0][2].endswith("(3)"))
        # GET /lineonly: 2종 (HIGH SEC-004 + log) -> potential/HIGH이므로 LOW보다 먼저
        self.assertEqual(rows[1][0], "GET /lineonly")
        # GET /multi, POST /multi: 각 2종 (potential/LOW) -> 메서드별 분리
        self.assertEqual([r[0] for r in rows[2:4]], ["GET /multi", "POST /multi"])
        # POST /books: 2종 (gap만: auth_write + log) -> 맨 뒤
        self.assertEqual(rows[4][0], "POST /books")
        self.assertNotIn("app/service.py", json.dumps(rows, ensure_ascii=False))

    def test_f06_router_tables_and_log_priority(self):
        # 4건 비로그 API -> 일반 표
        four_eps = [make_ep("GET", f"/p{i}", "app/r.py", i) for i in range(1, 5)]
        self.patch_engines(
            project={"models": [], "endpoints": four_eps},
            testmap={"endpoints": [{"id": f"GET /p{i}", "method": "GET", "path": f"/p{i}",
                                    "status_asserts": [], "covered": False} for i in range(1, 5)],
                     "tests": [], "warnings": []},
        )
        d4 = report.build_comprehensive_report(MINI, [])
        g4 = stage_groups(d4, "potential")[0]
        self.assertEqual(g4["columns"], ["번호", "대상", "위치"])

        # 5건 비로그 API -> 라우터 표 + 같은 파일명의 다른 폴더 분리
        five_eps = [
            make_ep("GET", "/a", "app/v1/books.py", 1),
            make_ep("GET", "/b", "app/v1/books.py", 2),
            make_ep("GET", "/c", "app/v2/books.py", 3),
            make_ep("GET", "/d", "app/v2/books.py", 4),
            make_ep("GET", "/e", "app/v2/books.py", 5),
        ]
        log_eps = [
            make_ep("POST", "/api/v1/auth", "app/routers/mixed.py", 10),
            make_ep("GET", "/items", "app/routers/mixed.py", 20),
            make_ep("GET", "/admin", "app/routers/other.py", 5),
            make_ep("GET", "/export", "app/routers/files.py", 8),
            make_ep("GET", "/authors", "app/routers/authors.py", 12),
            make_ep("GET", "/covers/{filename}", "app/routers/main.py", 15),
        ]
        self.patch_engines(
            project={"models": [], "endpoints": five_eps},
            testmap={"endpoints": [{"id": f"{e['method']} {e['full_path']}", "method": e["method"],
                                    "path": e["full_path"], "status_asserts": [], "covered": False}
                                   for e in five_eps], "tests": [], "warnings": []},
            detect={"signals": [{"id": "log", "title": "로그 남기기"}],
                    "endpoints": [dict(e, gaps=["log"], log={"status": "MISSING", "status_label": "없음"})
                                  for e in log_eps]},
        )
        d5 = report.build_comprehensive_report(MINI, [])
        g5 = stage_groups(d5, "potential")[0]
        self.assertEqual(g5["columns"], ["라우터", "API (위치)", "건수"])
        self.assertEqual([r[0] for r in g5["rows"]], ["app/v2/books.py", "app/v1/books.py"])

        log_g = stage_groups(d5, "gap")[0]
        self.assertEqual(log_g["columns"], ["우선순위", "라우터", "API (위치)", "건수"])
        by_key = {(r[0], r[1]): r for r in log_g["rows"]}
        self.assertIn(("높음", "app/routers/mixed.py"), by_key)
        self.assertIn(("보통", "app/routers/mixed.py"), by_key)
        self.assertIn(("높음", "app/routers/other.py"), by_key)
        self.assertIn(("높음", "app/routers/files.py"), by_key)
        self.assertIn(("보통", "app/routers/authors.py"), by_key)
        self.assertIn(("보통", "app/routers/main.py"), by_key)
        # 우선순위 높음 행이 보통 행보다 먼저
        prios = [r[0] for r in log_g["rows"]]
        self.assertEqual(prios, ["높음", "높음", "높음", "보통", "보통", "보통"])

    def test_f07_remediation_sources(self):
        findings = [
            make_finding("SEC-001", "직접 fix", "app/a.py", 1, fix="직접 조치"),
            make_finding("SEC-010", "KISA_FIX 폴백", "app/a.py", 2, fix="   "),
            make_finding("DB-001", "get_fix 폴백", "app/a.py", 3, category="PERF_DB", fix=123),
            make_finding("CUSTOM-999", "고정 문구 폴백", "app/a.py", 4, fix=None),
        ]
        ep = make_ep("GET", "/x", "app/a.py", 10)
        detect = {
            "signals": [
                {"id": "log", "title": "로그 남기기", "how": "logger 호출 검사"},
                {"id": "custom_sig", "title": "새 신호", "how": ""},
            ],
            "endpoints": [dict(ep, gaps=["log", "custom_sig"],
                               log={"status": "MISSING", "status_label": "없음"},
                               custom_sig={"status": "MISSING", "status_label": "없음"})],
        }
        self.patch_engines(project={"models": [], "endpoints": [ep]}, findings=findings, detect=detect)
        data = report.build_comprehensive_report(MINI, [])
        all_groups = [s for s in data["document"] if "-" in s["id"]]
        by_end = {s["title"].rsplit(" — ", 1)[-1]: explain_map(s) for s in all_groups if s["title"].rsplit(" — ", 1)[-1] != "탐지 사각지대"}
        self.assertEqual(by_end["SEC-001"]["조치 방법 (일반 안내)"], "직접 조치")
        self.assertEqual(by_end["SEC-010"]["조치 방법 (일반 안내)"], report.rule_catalog.KISA_FIX["SEC-010"])
        self.assertEqual(by_end["DB-001"]["조치 방법 (일반 안내)"], report.rule_catalog.get_fix("DB-001"))
        self.assertEqual(by_end["CUSTOM-999"]["조치 방법 (일반 안내)"], report.REPORT_GUIDANCE["audit"][0])

        log_g = next(s for s in all_groups if "로그 남기기 부족" in s["title"])
        self.assertTrue(explain_map(log_g)["확인 방법 (일반 안내)"].startswith("점검 대상(일반 안내): logger 호출 검사 / "))
        custom_g = next(s for s in all_groups if "새 신호 부족" in s["title"])
        self.assertEqual(explain_map(custom_g)["조치 방법 (일반 안내)"], report.DEFAULT_DETECT_GUIDANCE[0])
        self.assertEqual(explain_map(custom_g)["확인 방법 (일반 안내)"], report.DEFAULT_DETECT_GUIDANCE[1])

        for s in all_groups:
            info = explain_map(s)
            self.assertTrue(info["조치 방법 (일반 안내)"])
            self.assertTrue(info["확인 방법 (일반 안내)"])

    def test_f08_sources_and_failures(self):
        # 정상 0건, partial, failed, na 조합
        self.patch_engines(
            findings=[make_finding("SEC-001", "문제", "app/a.py", 1, "CRITICAL", "SECURITY", "confirmed")],
            rule_errors=["err1"],
            auth={"error": "boom"},
        )
        data = report.build_comprehensive_report(MINI, [])
        src_rows = {r[0]: r for r in sec(data, "sources")["rows"]}
        self.assertEqual(src_rows["코드 진단"], ["코드 진단", "일부 분석하지 못함", "1건 (일부 분석하지 못함)", "지금 문제 1"])
        self.assertEqual(src_rows["Alembic"], ["Alembic", "해당 없음", "해당 없음", "—"])
        self.assertEqual(src_rows["인증·인가"], ["인증·인가", "분석하지 못함", "분석하지 못함", "—"])
        self.assertEqual(src_rows["탐지 사각지대"], ["탐지 사각지대", "완료", "0건 (발견 없음)", "—"])
        msgs = sec(data, "sources")["messages"]
        self.assertTrue(any(m.startswith("코드 진단: 일부 진단 규칙 1건") for m in msgs))
        self.assertTrue(any(m.startswith("인증·인가: 분석하지 못함") for m in msgs))

        # 모든 엔진 실패 시에도 보고서 생성
        for target in ("codemap.scan_project", "audit_engine.run_audit", "alembic_tracker.track_alembic",
                       "auth_matrix.analyze_auth_matrix", "detect_coverage.analyze_detect_coverage",
                       "testmap_engine.analyze_test_map", "contract_engine.analyze_contracts_and_pipeline"):
            self.enterContext(patch(target, side_effect=RuntimeError("FAKE-err")))
        all_fail = report.build_comprehensive_report(MINI, [])
        self.assertEqual(dict(sec(all_fail, "summary")["rows"])["안전 점수"], "분석하지 못함")
        self.assertIn("분석하지 못한 항목이 있어 문제 유무를 판단할 수 없습니다.", sec(all_fail, "priority")["messages"])
        self.assertNotIn("FAKE-err", json.dumps(all_fail, ensure_ascii=False))

    def test_f09_exclusions_recalculate(self):
        full = report.build_comprehensive_report(MINI, [])
        excluded = report.build_comprehensive_report(MINI, [{"kind": "file", "path": "app/config.py"}])
        self.assertNotEqual(sec(full, "priority")["rows"], sec(excluded, "priority")["rows"])
        self.assertNotIn("app/config.py", excluded["markdown"])
        self.assertEqual(dict(sec(excluded, "summary")["rows"])["분석 범위"],
                         "제외된 파일·폴더 1개 (파일 1개, 폴더 0개)")
        # 제외 후 안전 점수는 기존 exclude_filter와 일치
        expected_audit = report.exclude_filter.build_exclusions(
            MINI, {"items": [{"kind": "file", "path": "app/config.py"}], "views": ["audit"]}
        )["audit"]
        self.assertEqual((excluded["summary"]["score"], excluded["summary"]["grade"]),
                         (expected_audit["score"], expected_audit["grade"]))

    def test_f10_report_info_and_unknown_commit(self):
        data = report.build_comprehensive_report(MINI, [])
        keys = [r[0] for r in sec(data, "summary")["rows"]]
        self.assertEqual(keys, ["프로젝트", "커밋", "분석 일시", "출력 일시", "분석 방식", "분석 범위", "안전 점수"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1) .git 없음
            r1 = report.build_comprehensive_report(root, [])
            self.assertEqual(dict(sec(r1, "summary")["rows"])["커밋"],
                             "(알 수 없음) — 프로젝트와 상위 폴더에서 저장소 정보를 찾지 못함")
            # 2) .git 파일 형태
            (root / ".git").write_text("gitdir: /nowhere\n", encoding="utf-8")
            r2 = report.build_comprehensive_report(root, [])
            self.assertEqual(dict(sec(r2, "summary")["rows"])["커밋"],
                             "(알 수 없음) — .git이 파일 형태라 커밋을 확인하지 못함")
            (root / ".git").unlink()
            # 3) .git 심볼릭 링크
            os.symlink(root / "missing", root / ".git")
            r3 = report.build_comprehensive_report(root, [])
            self.assertEqual(dict(sec(r3, "summary")["rows"])["커밋"],
                             "(알 수 없음) — .git이 심볼릭 링크라 읽지 않음")
            (root / ".git").unlink()
            # 4) .git 폴더이지만 커밋 확인 불가
            (root / ".git").mkdir()
            r4 = report.build_comprehensive_report(root, [])
            self.assertEqual(dict(sec(r4, "summary")["rows"])["커밋"],
                             "(알 수 없음) — .git 안에서 커밋 정보를 확인하지 못함")
            # 5) read_git_commit 예외
            with patch("diagnosis_report.read_git_commit", side_effect=OSError("FAKE-path")):
                r5 = report.build_comprehensive_report(root, [])
            commit_val = dict(sec(r5, "summary")["rows"])["커밋"]
            self.assertEqual(commit_val, "(알 수 없음) — 커밋 정보를 읽는 중 오류가 발생함")
            self.assertNotIn("FAKE-path", commit_val)

    def test_f11_injected_clock_kst(self):
        ticks = iter([
            datetime(2026, 12, 30, 15, 5, tzinfo=timezone.utc),
            datetime(2026, 12, 30, 15, 8, tzinfo=timezone.utc),
        ])
        calls = 0

        def clock():
            nonlocal calls
            calls += 1
            return next(ticks)

        self.patch_engines()
        data = report.build_comprehensive_report(MINI, [], clock=clock)
        self.assertEqual(calls, 2)
        self.assertEqual(data["analyzed_at"], "2026-12-31 00:05 KST")
        self.assertEqual(data["output_at"], "2026-12-31 00:08 KST")
        info = dict(sec(data, "summary")["rows"])
        self.assertEqual(info["분석 일시"], "2026-12-31 00:05 KST")
        self.assertEqual(info["출력 일시"], "2026-12-31 00:08 KST")
        self.assertIn("| 분석 일시 | 2026-12-31 00:05 KST |\n| 출력 일시 | 2026-12-31 00:08 KST |", data["markdown"])

    def test_f12_both_servers_and_headers(self):
        fixed = datetime(2026, 12, 30, 12, 34, tzinfo=report.KST)
        modules = [report, studio_legacy.report]
        if HAS_FASTAPI:
            from studio_api.routers import comprehensive_report as api_report
            modules.append(api_report.report)
        for mod in modules:
            self.enterContext(patch.object(mod, "_report_now", return_value=fixed))

        ports = {}
        for name, build in server_builders():
            server = build(MINI, 0)
            self.addCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            ports[name] = server.server_address[1]

        for items in ([], [{"kind": "dir", "path": "app"}]):
            jsons, mds = [], []
            for port in ports.values():
                st, payload = _http_json(port, "POST", API, {"items": items, "format": "json"})
                self.assertEqual(st, 200)
                jsons.append(payload)
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
                self.addCleanup(conn.close)
                conn.request("POST", API, json.dumps({"items": items, "format": "md"}).encode(),
                             {"Content-Type": "application/json"})
                res = conn.getresponse()
                body = res.read()
                self.assertEqual(res.status, 200)
                self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")
                self.assertEqual(res.getheader("Cache-Control"), "no-store")
                self.assertEqual(res.getheader("Content-Disposition"), 'attachment; filename="comprehensive-report.md"')
                mds.append(body)
            self.assertEqual(jsons[0], jsons[-1])
            self.assertEqual(mds[0], mds[-1])
            self.assertEqual(mds[0], jsons[0]["markdown"].encode("utf-8"))

        for port in ports.values():
            st, err = _http_json(port, "POST", API, {"items": [{"kind": "file", "path": "../x"}]})
            self.assertEqual(st, 400)
            self.assertTrue(err["error"])

        if HAS_FASTAPI:
            st, schema = _http_json(ports["fastapi"], "GET", "/openapi.json")
            self.assertEqual(st, 200)
            self.assertEqual(sum(len(ops) for ops in schema["paths"].values()), 28)

    def test_f13_markdown_and_frontend_consistency(self):
        finding = make_finding(
            "SEC-001", "<img>|제목`줄\n바꿈", "app/a|b.py", 7, "CRITICAL", "SECURITY", "confirmed",
            fix='<img>|조치`값\npassword="FAKE-fix-secret"',
        )
        self.patch_engines(findings=[finding])
        data = report.build_comprehensive_report(MINI, [])
        self.assertNotIn("FAKE-fix-secret", json.dumps(data, ensure_ascii=False))
        self.assertIn("[MASKED]", explain_map(stage_groups(data, "current")[0])["조치 방법 (일반 안내)"])
        self.assertNotIn("<img", data["markdown"])
        self.assertIn(r"&lt;img&gt;\|제목\`줄 바꿈", data["markdown"])
        self.assertIn(r"&lt;img&gt;\|조치\`값", data["markdown"])

        if shutil.which("node"):
            js = load_frontend("js/studio.js")
            block = js.split("/* comprehensive-report:start */")[1].split("/* comprehensive-report:end */")[0]
            esc = re.search(r"function esc\(s\).*?\n}", load_frontend("js/map.js"), re.S).group()
            script = """
const assert = require("node:assert/strict");
const data = JSON.parse(require("fs").readFileSync(0, "utf8"));
const document = { getElementById: () => null };
""" + esc + block + """
const html = renderComprehensiveReport(data.document);
assert(!html.includes("<img"));
const sections = html.split("<section").slice(1);
assert.equal(sections.length, data.document.length);
data.document.forEach((s, i) => {
  const chunk = sections[i];
  const tag = s.level === 3 ? "h3" : "h2";
  assert(chunk.includes(">" + esc(s.title) + "</" + tag + ">"));
  const tableCount = (s.rows.length ? 1 : 0) + (s.tables || []).filter(t => t.rows.length).length;
  assert.equal((chunk.match(/<table /g) || []).length, tableCount);
  if (tableCount && s.messages.length) {
    assert(chunk.lastIndexOf("</table>") < chunk.indexOf('<p class="empty-state">'));
  }
});
"""
            subprocess.run(["node", "-e", script], input=json.dumps(data), text=True, check=True, timeout=15)

    @unittest.skipUnless(shutil.which("node"), "Node.js 미설치")
    def test_f14_frontend_download_time(self):
        js = load_frontend("js/studio.js")
        block = js.split("/* comprehensive-report:start */")[1].split("/* comprehensive-report:end */")[0]
        esc = re.search(r"function esc\(s\).*?\n}", load_frontend("js/map.js"), re.S).group()
        valid = re.search(r"function validExcludeItems\(items\).*?\n}", js, re.S).group()
        data = report.build_comprehensive_report(
            MINI, [],
            clock=lambda: datetime(2026, 12, 30, 10, 0, tzinfo=report.KST),
        )
        script = r"""
const assert = require("node:assert/strict");
const data = JSON.parse(require("fs").readFileSync(0, "utf8"));
const RealDate = Date;
let nowMs = RealDate.parse("2026-12-30T03:00:00Z"); // 12:00 KST
global.Date = class extends RealDate {
  constructor(...args) { super(...(args.length ? args : [nowMs])); }
  static now() { return nowMs; }
};
const listeners = {}, fetches = [], blobs = [], toasts = [];
let clicked = 0;
const outputCell = { textContent: "" };
const button = { disabled: true };
const body = {
  innerHTML: "",
  replaceChildren() {},
  append() {},
  querySelector(sel) { return sel === "[data-cr-output-time]" ? outputCell : null; },
};
const bg = { classList: { contains: () => true }, querySelector: () => button };
const document = {
  getElementById: id => id === "comprehensiveReportBg" ? bg : body,
  createElement: tag => tag === "a" ? { click() { clicked++; } } : {},
  addEventListener: (ev, fn) => listeners[ev] = fn,
};
global.Blob = class { constructor(parts) { this.text = parts.join(""); blobs.push(this.text); } };
global.URL = { createObjectURL: () => "blob:test", revokeObjectURL: () => {} };
let excludeItemsCurrent = [];
const keyPrefix = () => "p";
const localStorage = { getItem: () => null };
const showToast = msg => toasts.push(msg);
async function fetch(url, opts) { fetches.push([url, opts]); return { ok: true, json: async () => data }; }
""" + esc + valid + block + r"""
(async () => {
  await listeners["studio-exclusions-changed"]();
  assert.equal(fetches.length, 1);
  assert.equal(button.disabled, false);
  assert(body.innerHTML.includes('data-cr-output-time="1">2026-12-30 12:00 KST</td>'));

  // 다운로드 시각을 12:07 KST로 진행하고 클릭 -> fetch 추가 없음, 출력 일시만 변경
  nowMs = RealDate.parse("2026-12-30T03:07:00Z");
  listeners["click"]({ target: { closest: () => ({ dataset: { crAction: "download" } }) } });
  assert.equal(fetches.length, 1);
  assert.equal(clicked, 1);
  assert.equal(outputCell.textContent, "2026-12-30 12:07 KST");
  assert(blobs[0].includes("| 분석 일시 | 2026-12-30 10:00 KST |\n| 출력 일시 | 2026-12-30 12:07 KST |"));
  assert.equal(
    blobs[0].replace("| 출력 일시 | 2026-12-30 12:07 KST |", "| 출력 일시 | 2026-12-30 10:00 KST |"),
    data.markdown,
  );

  // 출력 일시 행이 없으면 예외 -> 토스트 표시, 다운로드 중단
  assert.throws(() => stampComprehensiveReport({ ...data, markdown: "# broken" }, new Date()));
  const brokenData = { ...data, markdown: "# broken" };
  fetch = async () => ({ ok: true, json: async () => brokenData });
  await listeners["studio-exclusions-changed"]();
  assert.equal(button.disabled, true);
  // 정상 로드 후 출력 일시 행이 빠진 상태 시뮬레이션
  const badCopy = stampComprehensiveReport(data, new Date());
  badCopy.document[0].rows = badCopy.document[0].rows.filter(r => r[0] !== "출력 일시");
  assert.throws(() => stampComprehensiveReport(badCopy, new Date()));
  // download에서 currentReport가 깨졌을 때 토스트 확인
  const origStamp = stampComprehensiveReport;
  stampComprehensiveReport = (d, t) => {
    if (nowMs === RealDate.parse("2026-12-30T03:09:00Z")) throw new Error("missing");
    return origStamp(d, t);
  };
  fetch = async () => ({ ok: true, json: async () => data });
  nowMs = RealDate.parse("2026-12-30T03:08:00Z");
  await listeners["studio-exclusions-changed"]();
  assert.equal(button.disabled, false);
  nowMs = RealDate.parse("2026-12-30T03:09:00Z");
  listeners["click"]({ target: { closest: () => ({ dataset: { crAction: "download" } }) } });
  assert.equal(clicked, 1);
  assert.equal(toasts[0], "종합 보고서를 내려받지 못했습니다. 다시 불러와 주세요.");
})().catch(e => { console.error(e); process.exitCode = 1; });
"""
        subprocess.run(["node", "-e", script], input=json.dumps(data), text=True, check=True, timeout=15)

    def test_f15_preserved_results_and_limits(self):
        cases = [
            (MINI, [], (9, "D"), {"current": 4, "potential": 7, "gap": 20}),
            (MINI, [{"kind": "dir", "path": "app"}], (76, "B"), {"current": 2, "potential": 0, "gap": 0}),
            (VULN, [], (0, "D"), {"current": 2, "potential": 62, "gap": 110}),
            (VULN, [{"kind": "dir", "path": "app"}], (94, "A"), {"current": 0, "potential": 1, "gap": 0}),
        ]
        for sample, items, expected_score, expected_counts in cases:
            with self.subTest(sample=sample.name, items=items):
                data = report.build_comprehensive_report(sample, items)
                self.assertEqual((data["summary"]["score"], data["summary"]["grade"]), expected_score)
                self.assertEqual(data["summary"]["counts"], expected_counts)
                self.assertEqual(sec(data, "limits")["messages"], report.LIMITS_MESSAGES)
                self.assertEqual(len(sec(data, "limits")["messages"]), 6)

        page = render_page("studio")
        self.assertEqual(re.findall(r'<script src="/static/js/(\w+)\.js"', page), ["map", "xray", "studio"])

    def test_f16_empty_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = report.build_comprehensive_report(Path(tmp), [])
            self.assertEqual([s["id"] for s in data["document"]],
                             ["summary", "overview", "priority", "overlap", "sources",
                              "current", "potential", "gap", "limits"])
            self.assertEqual(sec(data, "priority")["messages"], ["해당하는 항목이 없습니다."])
            self.assertEqual(sec(data, "overlap")["messages"], ["문제가 2종 이상 겹친 API가 없습니다."])
            for stage in ("current", "potential", "gap"):
                self.assertEqual(sec(data, stage)["messages"], ["해당하는 항목이 없습니다."])

    def test_f17_book_api_priority_example(self):
        # 9종 46건 가상 응답 구성
        eps = [
            make_ep("GET", "/", "app/main.py", 118, "root"),
            make_ep("GET", "/health", "app/main.py", 127, "health"),
            make_ep("GET", "/covers/{filename}", "app/main.py", 161, "cover"),
            make_ep("POST", "/auth/signup", "app/routers/auth.py", 25, "signup"),
            make_ep("GET", "/auth/me", "app/routers/auth.py", 89, "me"),
            make_ep("POST", "/auth/refresh", "app/routers/auth.py", 95, "refresh"),
            make_ep("POST", "/auth/logout", "app/routers/auth.py", 109, "logout"),
            make_ep("GET", "/admin/users", "app/routers/admin.py", 15, "admin_users"),
            make_ep("GET", "/admin/users/{user_id}", "app/routers/admin.py", 20, "admin_user"),
            make_ep("GET", "/admin/loans", "app/routers/admin.py", 27, "admin_loans"),
            make_ep("GET", "/files/download", "app/routers/files.py", 22, "download"),
            make_ep("GET", "/books", "app/routers/books.py", 14, "list_books"),
            make_ep("GET", "/books/{book_id}", "app/routers/books.py", 26, "get_book"),
            make_ep("POST", "/books", "app/routers/books.py", 32, "create_book"),
            make_ep("PATCH", "/books/{book_id}", "app/routers/books.py", 38, "update_book"),
            make_ep("DELETE", "/books/{book_id}", "app/routers/books.py", 44, "delete_book"),
            make_ep("POST", "/books/{book_id}/stock", "app/routers/books.py", 50, "update_stock"),
            make_ep("POST", "/authors", "app/routers/authors.py", 23, "create_author"),
            make_ep("GET", "/authors", "app/routers/authors.py", 34, "list_authors"),
            make_ep("GET", "/authors/{author_id}", "app/routers/authors.py", 41, "get_author"),
            make_ep("GET", "/authors/{author_id}/books", "app/routers/authors.py", 46, "author_books"),
            make_ep("DELETE", "/authors/{author_id}", "app/routers/authors.py", 54, "delete_author"),
            make_ep("GET", "/loans/me", "app/routers/loans.py", 16, "my_loans"),
            make_ep("POST", "/loans/{loan_id}/return", "app/routers/loans.py", 22, "return_loan"),
            make_ep("GET", "/loans/{loan_id}", "app/routers/loans.py", 27, "get_loan"),
            make_ep("GET", "/reports/stock", "app/routers/reports.py", 13, "stock_report"),
        ]
        # 25개 로그 부족(health 제외)
        log_eps = [dict(e, gaps=["log"], log={"status": "MISSING", "status_label": "없음"})
                   for e in eps if e["full_path"] != "/health"]
        untested_ids = {
            "GET /", "GET /admin/loans", "POST /books/{book_id}/stock", "GET /loans/me",
            "POST /authors", "GET /authors", "GET /authors/{author_id}",
            "GET /authors/{author_id}/books", "DELETE /authors/{author_id}",
        }
        findings = [
            make_finding("SEC-004", "임의 코드 실행 위험 함수 사용 (eval)", "app/main.py", 173, "HIGH", "SECURITY", "suspected"),
            make_finding("DES-001", "응답 스키마(response_model) 미지정 (GET /health)", "app/main.py", 127, "HIGH", "DESIGN", "suspected", func="health"),
            make_finding("DES-003", "목록 조회 페이지네이션 없음 (GET /loans/me)", "app/routers/loans.py", 16, "LOW", "DESIGN", "suspected", func="my_loans"),
            make_finding("DES-003", "목록 조회 페이지네이션 없음 (GET /reports/stock)", "app/routers/reports.py", 13, "LOW", "DESIGN", "suspected", func="stock_report"),
            make_finding("DB-002", "관계 포함 목록 조회 N+1 (list_authors)", "app/routers/authors.py", 34, "LOW", "PERF_DB", "suspected", func="list_authors"),
            make_finding("SEC-014", "403 대신 404 권장 (check_can_modify)", "app/services/books.py", 40, "LOW", "SECURITY", "suspected", func="check_can_modify"),
            make_finding("SEC-014", "403 대신 404 권장 (return_book)", "app/services/loans.py", 47, "LOW", "SECURITY", "suspected", func="return_book"),
        ]
        migrations = {
            "initialized": True, "revisions": [],
            "drift": {
                "unmigrated_tables": [],
                "unmigrated_columns": [
                    {"table": "books", "column": col, "file": "app/models.py", "line": 9}
                    for col in ("cover_url", "owner_id", "published_year", "stock")
                ],
                "orphan_tables": [], "orphan_columns": [],
            },
        }
        tm = {
            "endpoints": [
                {"id": e["id"], "method": e["method"], "path": e["full_path"],
                 "status_asserts": [500] if e["id"] == "GET /books" else [],
                 "covered": e["id"] not in untested_ids}
                for e in eps
            ],
            "tests": [{"file": "tests/test_books.py", "calls": [
                {"file": "tests/test_books.py", "endpoint": "GET /books", "status_asserts": [500]}
            ]}],
            "warnings": [],
        }
        contracts = {"contracts": [
            dict(next(e for e in eps if e["id"] == "GET /books"), status_codes=[{"code": 200}, {"code": 422}])
        ]}

        def run_case(rev=False, items=()):
            self.patch_engines(
                project={"models": [], "endpoints": list(reversed(eps)) if rev else eps},
                findings=list(reversed(findings)) if rev else findings,
                score=83, grade="B",
                migrations=migrations,
                detect={"signals": [{"id": "log", "title": "로그 남기기"}],
                        "endpoints": list(reversed(log_eps)) if rev else log_eps},
                testmap={
                    "endpoints": list(reversed(tm["endpoints"])) if rev else tm["endpoints"],
                    "tests": tm["tests"], "warnings": [],
                },
                contracts=contracts,
            )
            return report.build_comprehensive_report(MINI, list(items))

        data = run_case(rev=False)
        self.assertEqual(data["summary"]["counts"], {"current": 4, "potential": 14, "gap": 28})
        self.assertEqual([r[1] for r in sec(data, "priority")["rows"]], [
            "임의 코드 실행 위험 함수 사용 (1건)",
            "마이그레이션에 없는 컬럼 (4건)",
            "응답 스키마(response_model) 미지정 (1건)",
        ])
        for expected_line in (
            "| 1 | 임의 코드 실행 위험 함수 사용 (1건) | app/main.py:173 |",
            "| 2 | 마이그레이션에 없는 컬럼 (4건) | app/models.py:9 외 3건 |",
            "| 3 | 응답 스키마(response_model) 미지정 (1건) | app/main.py:127 |",
        ):
            self.assertIn(expected_line, data["markdown"])

        # 단계별 묶음 순서
        self.assertEqual([g["title"].rsplit(" — ", 1)[-1] for g in stage_groups(data, "current")], ["Alembic"])
        self.assertEqual([g["title"].rsplit(" — ", 1)[-1] for g in stage_groups(data, "potential")],
                         ["SEC-004", "DES-001", "DES-003", "DB-002", "테스트 지도"])
        self.assertEqual([g["title"].rsplit(" — ", 1)[-1] for g in stage_groups(data, "gap")],
                         ["SEC-014", "탐지 사각지대", "API 계약서"])

        # 문제가 몰린 API 순서: 3종(GET /authors, GET /loans/me — authors.py < loans.py) 먼저
        overlap_apis = [r[0] for r in sec(data, "overlap")["rows"]]
        self.assertEqual(overlap_apis[:2], ["GET /authors", "GET /loans/me"])
        self.assertEqual(len(overlap_apis), 11)
        self.assertIn("GET /admin/loans", overlap_apis)
        self.assertIn("GET /books", overlap_apis)

        # 입력 순서를 뒤집어도 동일한 결과
        reversed_data = run_case(rev=True)
        self.assertEqual(sec(data, "priority")["rows"], sec(reversed_data, "priority")["rows"])
        self.assertEqual(sec(data, "overlap")["rows"], sec(reversed_data, "overlap")["rows"])
        for stage in ("current", "potential", "gap"):
            self.assertEqual([g["title"] for g in stage_groups(data, stage)],
                             [g["title"] for g in stage_groups(reversed_data, stage)])

        # app/main.py 제외 시 새 1~3위: Alembic -> DES-003 -> DB-002
        excluded = run_case(rev=False, items=[{"kind": "file", "path": "app/main.py"}])
        self.assertEqual([r[1] for r in sec(excluded, "priority")["rows"]], [
            "마이그레이션에 없는 컬럼 (4건)",
            "목록 조회 페이지네이션 없음 (2건)",
            "관계 포함 목록 조회 N+1 (1건)",
        ])
