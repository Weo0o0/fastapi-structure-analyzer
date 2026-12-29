"""기존 정적 분석 결과를 운영 위험별로 묶어 화면과 Markdown에 같은 내용을 제공합니다."""
from __future__ import annotations

import importlib.util
import json
import re
from collections import defaultdict
from contextlib import contextmanager
from html import escape
from pathlib import Path

import alembic_tracker
import audit_engine
import auth_matrix
import codemap
import contract_engine
import detect_coverage
import diagnosis_report
import rule_catalog
import testmap_engine

spec = importlib.util.spec_from_file_location("exclude_filter", Path(__file__).resolve().with_name("exclude_filter.py"))
exclude_filter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exclude_filter)

MD_TYPE = "text/markdown; charset=utf-8"
MD_HEADERS = {"Content-Disposition": 'attachment; filename="comprehensive-report.md"',
              "X-Content-Type-Options": "nosniff"}
STATUS = {"ok": "완료", "na": "해당 없음", "partial": "일부 분석하지 못함", "failed": "분석하지 못함"}
SOURCES = {
    "audit": "코드 진단", "alembic": "Alembic", "auth": "인증·인가", "detect": "탐지 사각지대",
    "contracts": "API 계약서 상태코드 불일치", "testmap": "테스트 지도",
}
STAGES = {
    "current": ("지금 문제", (1, 2), ("audit", "alembic")),
    "potential": ("잠재적 문제", (7, 8, 9, 10, 11), ("audit", "auth", "testmap")),
    "gap": ("허점", (3, 4, 5, 6), ("audit", "auth", "detect", "contracts")),
}
RISKS = {
    1: "확인된 높은 위험의 문제로, 운영 중 데이터 유출이나 서비스 장애로 이어질 수 있습니다.",
    2: "DB 마이그레이션과 코드의 모델이 다르면 배포 후 조회나 저장 요청이 실패할 수 있습니다.",
    4: "인증 없이 누구나 호출할 수 있으면 허가되지 않은 사용자가 데이터를 생성·변경·삭제할 수 있습니다.",
    5: "탐지 장치가 부족하면 공격이나 오류가 발생해도 운영 중에 알아차리기 어렵습니다.",
    6: "계약서와 다른 상태코드가 나오면 호출하는 쪽이 성공과 실패를 잘못 처리할 수 있습니다.",
    7: "데이터나 코드 변경이 늘어나면 성능 저하, 유지보수 오류, 보안 문제로 이어질 수 있습니다.",
    10: "인증 검사가 실제로 동작하는지 확인되지 않아 권한 없는 요청이 통과할 수 있습니다.",
    11: "테스트가 없으면 코드를 바꾼 뒤 발생한 오류나 권한 문제를 배포 전에 발견하기 어렵습니다.",
}


def parse_report_request(raw: bytes) -> tuple[list[dict], str]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("올바른 JSON이 아닙니다.") from None
    if not isinstance(payload, dict) or payload.keys() - {"items", "format"}:
        raise ValueError("items와 format만 포함하는 객체를 입력하세요.")
    fmt = payload.get("format", "json")
    if fmt not in ("json", "md"):
        raise ValueError("format은 json 또는 md여야 합니다.")
    return exclude_filter.normalize_items(payload.get("items")), fmt


def _list(value):
    if not isinstance(value, list):
        raise TypeError
    return value


def _result(data):
    if not isinstance(data, dict) or "error" in data:
        raise ValueError
    return data


def _audit_rule(f):
    if f["verdict"] == "confirmed" and f["severity"] in ("CRITICAL", "HIGH"):
        return 1
    if f["id"] == "SEC-014":
        return 3
    if f["category"] in ("PERF_DB", "DESIGN"):
        return 7
    return 8 if f["verdict"] == "suspected" else 9


def _drift(data, project, add):
    models = {m["tablename"]: m for m in project["models"]} if project else {}
    last = {}
    errors = 0
    for rev in _list(data["revisions"]):
        errors += bool(rev.get("syntax_error"))
        for op in rev["operations"]:
            last[op["table"]] = {"file": rev["file"], "line": op.get("line")}
    fallback = {"file": data.get("versions_dir") or ("alembic.ini" if data.get("has_ini") else "")}
    for key, label in (("unmigrated_tables", "마이그레이션에 없는 테이블"),
                       ("unmigrated_columns", "마이그레이션에 없는 컬럼"),
                       ("orphan_tables", "모델에 없는 테이블"), ("orphan_columns", "모델에 없는 컬럼")):
        for item in _list(data["drift"][key]):
            table = item["table"]
            name = table + ("." + item["column"] if key.endswith("columns") else "")
            location = item
            if key.startswith("orphan"):
                location = last.get(table, fallback)
                if key == "orphan_columns":
                    location = models.get(table, location)
            add(2, f"{label}: {name}", location)
    return errors


def _codes(values):
    if any(type(code) is not int for code in _list(values)):
        raise TypeError
    return set(values)


def _by_pattern(keys):
    groups = defaultdict(set)
    for method, path in keys:
        groups[method, re.sub(r"\{[^}]+\}", "{}", path)].add((method, path))
    return groups


def _compare(contracts, testmap, matches, filtered, add):
    calls = defaultdict(set)
    if filtered:
        for test in _list(testmap["tests"]):
            if matches(test["file"]):
                continue
            for call in _list(test["calls"]):
                if not matches(call["file"]) and call["endpoint"] is not None:
                    calls[call["endpoint"]].update(_codes(call["status_asserts"]))

    assertions = defaultdict(set)
    for ep in testmap["endpoints"]:
        codes = _codes(ep["status_asserts"])
        assertions[ep["method"], ep["path"]].update(calls[ep["id"]] if filtered else codes)

    # 제외 전 경로 전체에서 정확히 일치하는 짝을 먼저 확보합니다.
    keys = {(c["method"], c["full_path"]) for c in contracts}
    candidates = _by_pattern(assertions.keys() - keys)
    for pattern, originals in _by_pattern(keys).items():
        if len(originals) == len(candidates[pattern]) == 1:
            original, = originals
            candidate, = candidates[pattern]
            assertions.setdefault(original, assertions[candidate])

    for c in contracts:
        expected = _codes([s["code"] for s in _list(c["status_codes"])])
        key = c["method"], c["full_path"]
        diff = assertions.get(key, set()) - expected
        if diff:
            actual = ", ".join(map(str, sorted(diff)))
            listed = ", ".join(map(str, sorted(expected - {0}))) or "-"
            add(6, f"{key[0]} {key[1]} — 테스트와 계약서의 차이: 테스트 단언 {actual} (계약서 상태코드 {listed})", c)


def build_comprehensive_report(root: Path, items: list[dict]) -> dict:
    items = exclude_filter.normalize_items(items)
    paths = {item["path"] for item in items}
    prefixes = tuple(item["path"] + "/" for item in items if item["kind"] == "dir")

    def matches(path):
        return bool(path) and (path in paths or path.startswith(prefixes))

    sources = {key: {"id": key, "title": title, "status": "ok", "message": "완료"}
               for key, title in SOURCES.items()}
    findings = []

    @contextmanager
    def source(key):
        pending = {}
        info = sources[key]
        label = "API 계약서" if key == "contracts" else info["title"]

        def add(rule, title, location, severity="-", why=None):
            file = location.get("file") or ""
            line = location.get("line") or 0
            if matches(file):
                return
            if not isinstance(file, str) or type(line) is not int:
                raise TypeError
            rank = audit_engine.SEVERITY_ORDER[severity] if severity != "-" else 4
            risk = " ".join((why or "").split()) or RISKS.get(rule, RISKS[7])
            position = (file + (f":{line}" if line else "")) if file else "-"
            cells = [codemap.mask_code_secrets(s) for s in (title, position, severity, label, risk)]
            pending.setdefault((rule, title, file, line), ((rank, file, line, rule, title), cells))

        try:
            yield add
        except Exception as exc:
            info.update(status="failed", message=f"분석하지 못함 ({type(exc).__name__})")
        else:
            findings.extend(pending.values())

    try:
        project = _result(codemap.scan_project(root))
    except Exception:
        project = None

    score = grade = None
    with source("audit") as add:
        audit = _result(audit_engine.run_audit(root))
        if items:
            audit = exclude_filter._filter_audit(audit, matches)
        for f in _list(audit["findings"]):
            reasons = (f.get("risk"), f.get("what"), rule_catalog.KISA_WHAT.get(f["id"]))
            why = next((s for s in reasons if isinstance(s, str) and s.strip()), None)
            add(_audit_rule(f), f"{f['id']} {f['title']}", f, f["severity"], why)
        errors = len(_list(audit.get("rule_errors", [])))
        if errors:
            sources["audit"].update(status="partial", message=f"일부 진단 규칙 {errors}건을 분석하지 못했습니다.")
        if type(audit["score"]) is not int:
            raise TypeError
        score, grade = audit["score"], codemap.mask_code_secrets(audit["grade"])

    with source("alembic") as add:
        data = _result(alembic_tracker.track_alembic(root))
        if not data["initialized"]:
            sources["alembic"].update(status="na", message="해당 없음")
        else:
            errors = _drift(data, project, add)
            notes = [f"리비전 {errors}건을 분석하지 못했습니다."] if errors else []
            if project is None:
                notes.append("모델 위치를 확인하지 못했습니다.")
            if notes:
                sources["alembic"].update(status="partial", message=" ".join(notes))

    with source("auth") as add:
        auth = _result(auth_matrix.analyze_auth_matrix(root))
        for ep in _list(auth["warnings"]):
            if matches(ep.get("file")):
                continue
            add(4, f"{ep['method']} {ep['full_path']} — 인증 없는 쓰기 API", ep)
        for ep in _list(auth["endpoints"]):
            if not matches(ep.get("file")) and ep["level"] == "UNVERIFIED":
                add(10, f"{ep['method']} {ep['full_path']} — 인증 확인 필요", ep)

    with source("detect") as add:
        data = _result(detect_coverage.analyze_detect_coverage(root))
        signals = {s["id"]: s for s in _list(data["signals"])}
        for ep in _list(data["endpoints"]):
            if matches(ep.get("file")):
                continue
            for sid in _list(ep["gaps"]):
                signal, state = signals[sid], ep[sid]
                if state.get("status") in ("NA", "COVERED") or (sid == "rate" and not state.get("required", True)):
                    continue
                title = f"{ep['method']} {ep['full_path']} — {signal['title']} ({state['status_label']})"
                add(5, title, ep, why=signal.get("why"))
        errors = len(_list(data.get("warnings", [])))
        if errors:
            sources["detect"].update(status="partial", message=f"엔드포인트 {errors}건을 분석하지 못했습니다.")

    with source("testmap") as add:
        if project is None:
            raise ValueError
        routes = _list(project["endpoints"])
        testmap = _result(testmap_engine.analyze_test_map(root, project))
        warnings = _list(testmap.get("warnings", []))
        if any("테스트 분석 중 오류로 중단했습니다(" in w for w in warnings):
            raise ValueError
        for route, ep in zip(routes, _list(testmap["endpoints"]), strict=True):
            if f"{route['method']} {route['full_path']}" != ep["id"] or type(ep["covered"]) is not bool:
                raise ValueError
            if not ep["covered"]:
                add(11, f"{ep['method']} {ep['path']} — 테스트 없음", route)
        if warnings:
            sources["testmap"].update(status="partial", message=f"테스트 분석 경고 {len(warnings)}건입니다.")

    with source("contracts") as add:
        contracts = _list(_result(contract_engine.analyze_contracts_and_pipeline(root))["contracts"])
        tests = sources["testmap"]
        if tests["status"] == "failed":
            sources["contracts"]["status"] = "failed"
        else:
            _compare(contracts, testmap, matches, bool(items), add)
            if tests["status"] == "partial":
                sources["contracts"].update(status="partial", message=tests["message"])
    if sources["contracts"]["status"] == "failed":
        missing = "테스트 지도" if sources["testmap"]["status"] == "failed" else "API 계약서"
        sources["contracts"]["message"] = f"{missing}를 분석하지 못해 비교할 수 없습니다."

    try:
        commit = codemap.mask_code_secrets(diagnosis_report.read_git_commit(root) or "") or None
    except Exception:
        commit = None
    name = codemap.mask_code_secrets(root.resolve().name)
    summary = {"project": name, "commit": commit, "score": score, "grade": grade,
               "counts": {}, "excluded_count": len(items)}
    score_text = f"{score} / 100 ({grade})" if score is not None else STATUS["failed"]
    overview = [["프로젝트", name], ["커밋", commit or "(알 수 없음)"], ["안전 점수", score_text]]
    status_rows = [[s["title"], STATUS[s["status"]], codemap.mask_code_secrets(s["message"])] for s in sources.values()]
    document = [
        {"id": "summary", "title": "요약", "columns": ["항목", "내용"], "rows": overview,
         "messages": ["코드를 실행하지 않고 읽어서 만든 정적 분석 결과입니다. 의심 항목은 직접 확인해야 합니다."]},
        {"id": "sources", "title": "분석 현황", "columns": ["분석", "상태", "내용"], "rows": status_rows, "messages": []},
    ]
    findings.sort()
    for number, (key, (label, rules, deps)) in enumerate(STAGES.items(), 1):
        rows = []
        for (_, _, _, rule, _), cells in findings:
            if rule in rules:
                rows.append([str(len(rows) + 1), *cells])
        partial = any(sources[k]["status"] in ("failed", "partial") for k in deps)
        count = f"{len(rows)}건" + (" (일부 분석하지 못함)" if partial else "")
        summary["counts"][key] = len(rows)
        overview.append([label, count])
        messages = []
        if not rows:
            messages.append("해당하는 항목이 없습니다.")
            if partial:
                messages.append("분석하지 못한 항목이 있어 문제 유무를 판단할 수 없습니다.")
        document.append({"id": key, "title": f"{number}. {label} ({count})", "messages": messages,
                         "columns": ["번호", "항목", "위치", "위험도", "출처", "왜 위험한지"], "rows": rows})
    excluded = f"{len(items)}개"
    if items:
        excluded += f" (파일 {len(items) - len(prefixes)}개, 폴더 {len(prefixes)}개)"
    overview.append(["제외된 파일·폴더", excluded])
    exclusions = [dict(item, path=codemap.mask_code_secrets(item["path"])) for item in items]
    return {"exclusions": exclusions, "summary": summary, "sources": list(sources.values()),
            "document": document, "markdown": render_comprehensive_markdown(document)}


def render_comprehensive_markdown(document: list[dict]) -> str:
    def cell(value):
        value = escape(value, quote=False).replace("\\", "\\\\")
        value = re.sub(r"([|\[\]`])", r"\\\1", value)
        return re.sub(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", " ", value)

    lines = ["# 종합 보고서"]
    for section in document:
        lines.extend(["", "## " + section["title"], ""])
        if section["rows"]:
            columns = section["columns"]
            for row in (columns, ["---"] * len(columns), *section["rows"]):
                lines.append("| " + " | ".join(map(cell, row)) + " |")
        for message in section["messages"]:
            lines.extend(["", message])
    return "\n".join(lines) + "\n"
