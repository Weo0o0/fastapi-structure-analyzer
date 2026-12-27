"""요청마다 기존 분석 결과에서 지정한 파일과 폴더를 제외합니다."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import audit_engine
import codemap
import codemap_xray
import diagnosis_report
import rule_catalog

VIEWS = ("map", "tree", "audit", "rules", "report")


class ExclusionError(ValueError):
    pass


def normalize_items(raw) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 500:
        raise ExclusionError("items는 최대 500개의 항목을 담은 배열이어야 합니다.")
    unique = {}
    for item in raw:
        if not isinstance(item, dict) or item.get("kind") not in ("file", "dir"):
            raise ExclusionError("각 항목은 kind가 file 또는 dir인 객체여야 합니다.")
        path = item.get("path")
        if not isinstance(path, str) or len(path) > 1024:
            raise ExclusionError("경로는 1024자 이하의 문자열이어야 합니다.")
        path = re.sub(r"/+", "/", path.strip().replace("\\", "/")).removeprefix("./").rstrip("/")
        if (not path or path.startswith(("/", "~")) or re.match(r"[A-Za-z]:", path)
                or re.search(r"[\x00*?\[\ud800-\udfff]", path) or {".", ".."}.intersection(path.split("/"))):
            raise ExclusionError("프로젝트 안의 유효한 상대 경로를 입력하세요. 글롭 문자는 사용할 수 없습니다.")
        unique[item["kind"], path] = {"kind": item["kind"], "path": path}
    prefixes = tuple(path + "/" for kind, path in unique if kind == "dir")
    return [item for item in unique.values() if not item["path"].startswith(prefixes)]


def _filter_map(project, excluded):
    def links(edges, removed):
        return [e for e in edges if e["from"] not in removed and e["to"] not in removed]

    files = [dict(f, in_links=links(f["in_links"], excluded), out_links=links(f["out_links"], excluded))
             for f in project["files"] if f["path"] not in excluded]
    removed = {m["id"] for m in project["models"] if m["file"] in excluded}
    parts = {
        "files": files,
        "endpoints": [e for e in project["endpoints"] if e["file"] not in excluded],
        "models": [m for m in project["models"] if m["file"] not in excluded],
        "edges": links(project["edges"], excluded),
        "erd_edges": links(project["erd_edges"], removed),
    }
    stats = {key: len(values) for key, values in parts.items()}
    stats["schemas"] = sum(len(f["schemas"]) for f in files)
    stats["errors"] = sum(bool(f["syntax_error"]) for f in files)
    return {**project, **parts, "stats": stats}


def _filter_tree(node, matches, excluded):
    children = []
    count = 0
    for child in node["children"]:
        path = child["path"]
        if child["type"] == "file":
            if matches(path):
                excluded.add(path)
                continue
            count += 1
        else:
            original_count = child["count"]
            child = _filter_tree(child, matches, excluded)
            if matches(path, directory=True) or (original_count and not child["count"]):
                continue
            count += child["count"]
        children.append(child)
    return dict(node, children=children, count=count)


def _filter_audit(audit, matches):
    findings = [f for f in audit["findings"] if not matches(f["file"])]
    severity = Counter(dict.fromkeys(audit["by_severity"], 0))
    category = Counter(dict.fromkeys(audit["by_category"], 0))
    confirmed = Counter()
    for f in findings:
        severity[f["severity"]] += 1
        category[f["category"]] += 1
        if f["verdict"] == "confirmed":
            confirmed[f["severity"]] += 1

    rows = []
    for row in audit["score_detail"]["rows"]:
        sev, weight = row["severity"], row["weight"]
        known = confirmed[sev]
        suspected = severity[sev] - known
        rows.append(dict(row, confirmed=known, suspected=suspected,
                         points=known * weight + suspected * (weight // 2)))
    penalty = sum(row["points"] for row in rows)
    score = max(0, 100 - penalty)
    detail = dict(audit["score_detail"], rows=rows, penalty=penalty,
                  raw_score=100 - penalty, floored=penalty >= 100)
    return dict(audit, findings=findings, total=len(findings), by_severity=dict(severity),
                by_category=dict(category), by_lesson=dict(Counter(f["lesson"] for f in findings if f["lesson"])),
                suspected=sum(f["verdict"] == "suspected" for f in findings),
                score=score, grade=audit_engine.grade_for(score), score_detail=detail)


def _report(root, scope, removed):
    meta, rows = diagnosis_report.build_rows(root, scope)
    columns = diagnosis_report.COLUMNS
    rows = [row for row in rows if row[columns[3]] not in removed]
    for i, row in enumerate(rows, 1):
        row[columns[0]] = i
    meta["total"] = len(rows)
    for key, column in (("by_risk", columns[4]), ("by_type", columns[1])):
        counts = Counter(row[column] for row in rows)
        meta[key] = {name: counts[name] for name in meta[key]}
    return {"meta": meta, "columns": columns, "rows": rows}


def build_exclusions(root: Path, payload: dict) -> dict:
    items = normalize_items(payload.get("items"))
    views = payload.get("views", list(VIEWS))
    if not isinstance(views, list) or any(v not in VIEWS for v in views):
        raise ExclusionError("views는 map, tree, audit, rules, report 중에서 고른 배열이어야 합니다.")
    paths = {item["path"] for item in items}
    dirs = {item["path"] for item in items if item["kind"] == "dir"}
    prefixes = tuple(path + "/" for path in dirs)

    def matches(path, directory=False):
        return path in (dirs if directory else paths) or path.startswith(prefixes)

    result = {"items": items, "count": len(items), "excluded_files": []}
    if items or "map" in views or "tree" in views:
        project = codemap.scan_project(root)
        excluded = {f["path"] for f in project["files"] if matches(f["path"])}
        if items or "tree" in views:
            tree = codemap_xray.build_file_tree(root, project)
            if items:
                tree = _filter_tree(tree, matches, excluded)
            if "tree" in views:
                result["tree"] = tree
        if "map" in views:
            result["map"] = _filter_map(project, excluded) if excluded else project
        result["excluded_files"] = sorted(excluded)
    if "audit" in views or "report" in views:
        audit = audit_engine.run_audit(root)
        if "audit" in views:
            result["audit"] = _filter_audit(audit, matches) if items else audit
        if "report" in views:
            # 위치를 쉼표로 나누면 쉼표가 든 파일명이 잘리므로 진단 원본에서 위치를 만듭니다.
            removed = {f["file"] + (f", {f['func']}" if f.get("func") else "") + f" ({f['line']}행)"
                       for f in audit["findings"] if matches(f["file"])}
            result["report"] = {scope: _report(root, scope, removed) for scope in ("security", "all")}
    if "rules" in views:
        catalog = rule_catalog.build_rules_catalog(root)
        for rule in catalog["rules"]:
            hits = [f for f in rule["findings"] if not matches(f["file"])]
            rule.update(findings=hits, finding_count=len(hits))
        result["rules"] = catalog
    return result
