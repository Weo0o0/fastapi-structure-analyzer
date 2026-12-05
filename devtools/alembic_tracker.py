#!/usr/bin/env python3
"""
devtools/alembic_tracker.py — Alembic 마이그레이션 타임라인 & 모델 불일치(Drift) 감지기 (③)
"""

from __future__ import annotations

import ast
import datetime
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import codemap

codemap.IGNORE_DIRS.add("devtools")


def _u(node: ast.AST | None) -> str:
    return codemap.safe_unparse(node)


def _str_val(node: ast.AST | None) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def _find_versions_dir(root: Path) -> Path | None:
    candidates = [
        root / "migrations" / "versions",
        root / "alembic" / "versions",
        root / "app" / "migrations" / "versions",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    for p in root.rglob("versions"):
        if p.is_dir() and not any(part in codemap.IGNORE_DIRS for part in p.parts):
            if any(p.glob("*.py")):
                return p
    return None


def _parse_column_name(call: ast.Call) -> str:
    if call.args:
        return _str_val(call.args[0])
    for kw in call.keywords:
        if kw.arg == "name":
            return _str_val(kw.value)
    return ""


def _parse_revision_file(fp: Path, root: Path) -> dict[str, Any]:
    raw = fp.read_text(encoding="utf-8", errors="replace")
    rel = fp.relative_to(root).as_posix()
    mtime = datetime.datetime.fromtimestamp(fp.stat().st_mtime).strftime("%Y-%m-%d %H:%M")

    info: dict[str, Any] = {
        "file": rel,
        "name": fp.name,
        "revision": "",
        "down_revision": None,
        "message": "",
        "mtime": mtime,
        "operations": [],       # list of {op, table, column, columns, line, summary}
        "has_downgrade": False,
        "syntax_error": "",
    }

    try:
        tree = ast.parse(raw, filename=rel)
    except SyntaxError as e:
        info["syntax_error"] = f"{e.lineno}번 줄 문법 오류: {e.msg}"
        return info

    doc = ast.get_docstring(tree) or ""
    if doc:
        info["message"] = doc.splitlines()[0].strip()

    for node in tree.body:
        # revision / down_revision 추출 (Assign 및 AnnAssign 모두 지원)
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "revision":
                    info["revision"] = _str_val(node.value)
                elif isinstance(t, ast.Name) and t.id == "down_revision":
                    info["down_revision"] = _str_val(node.value) or None
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "revision":
                info["revision"] = _str_val(node.value)
            elif node.target.id == "down_revision":
                info["down_revision"] = _str_val(node.value) or None

        elif isinstance(node, ast.FunctionDef) and node.name == "upgrade":
            for sub in ast.walk(node):
                if not isinstance(sub, ast.Call) or not isinstance(sub.func, ast.Attribute):
                    continue
                if _u(sub.func.value) != "op":
                    continue
                op_name = sub.func.attr
                if op_name == "create_table" and sub.args:
                    tname = _str_val(sub.args[0])
                    cols = []
                    for arg in sub.args[1:]:
                        if isinstance(arg, ast.Call) and _u(arg.func).split(".")[-1] == "Column":
                            cn = _parse_column_name(arg)
                            if cn:
                                cols.append(cn)
                    info["operations"].append({
                        "op": "create_table", "table": tname, "column": "", "columns": cols, "line": sub.lineno,
                        "summary": f"테이블 '{tname}' 생성 (컬럼 {len(cols)}개: {', '.join(cols[:6])})",
                    })
                elif op_name == "drop_table" and sub.args:
                    tname = _str_val(sub.args[0])
                    info["operations"].append({
                        "op": "drop_table", "table": tname, "column": "", "columns": [], "line": sub.lineno,
                        "summary": f"테이블 '{tname}' 삭제",
                    })
                elif op_name == "add_column" and len(sub.args) >= 2:
                    tname = _str_val(sub.args[0])
                    col = _parse_column_name(sub.args[1]) if isinstance(sub.args[1], ast.Call) else ""
                    info["operations"].append({
                        "op": "add_column", "table": tname, "column": col, "columns": [col] if col else [], "line": sub.lineno,
                        "summary": f"'{tname}' 테이블에 컬럼 '{col}' 추가",
                    })
                elif op_name == "drop_column" and len(sub.args) >= 2:
                    tname = _str_val(sub.args[0])
                    col = _str_val(sub.args[1])
                    info["operations"].append({
                        "op": "drop_column", "table": tname, "column": col, "columns": [col] if col else [], "line": sub.lineno,
                        "summary": f"'{tname}' 테이블에서 컬럼 '{col}' 삭제",
                    })
                elif op_name == "alter_column" and len(sub.args) >= 2:
                    tname = _str_val(sub.args[0])
                    col = _str_val(sub.args[1])
                    info["operations"].append({
                        "op": "alter_column", "table": tname, "column": col, "columns": [col] if col else [], "line": sub.lineno,
                        "summary": f"'{tname}.{col}' 컬럼 속성 변경",
                    })
                elif op_name == "create_index" and len(sub.args) >= 2:
                    idx_name = _str_val(sub.args[0])
                    tname = _str_val(sub.args[1])
                    info["operations"].append({
                        "op": "create_index", "table": tname, "column": idx_name, "columns": [], "line": sub.lineno,
                        "summary": f"'{tname}' 테이블에 인덱스 '{idx_name}' 추가",
                    })

        elif isinstance(node, ast.FunctionDef) and node.name == "downgrade":
            non_pass = [s for s in node.body if not isinstance(s, ast.Pass) and not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
            info["has_downgrade"] = bool(non_pass)

    if not info["message"]:
        info["message"] = fp.stem
    return info


def track_alembic(root: Path) -> dict[str, Any]:
    proj = codemap.scan_project(root)
    has_ini = (root / "alembic.ini").is_file()
    versions_dir = _find_versions_dir(root)

    if not has_ini and not versions_dir:
        return {
            "initialized": False,
            "has_ini": False,
            "versions_dir": "",
            "revisions": [],
            "heads": [],
            "warnings": [],
            "drift": {"unmigrated_tables": [], "unmigrated_columns": [], "orphan_tables": [], "orphan_columns": [], "is_synced": True},
            "guide": "아직 Alembic 마이그레이션 폴더가 없습니다. DB 모델을 테이블로 버전 관리하려면 `alembic init migrations` 후 `alembic revision --autogenerate -m 'init'`을 실행하세요.",
        }

    rev_files = sorted(versions_dir.glob("*.py")) if versions_dir else []
    raw_revs = [_parse_revision_file(p, root) for p in rev_files if p.name != "__init__.py"]

    # 체인 정렬 (down_revision == None 인 루트부터 순서대로 연결)
    by_rev = {r["revision"]: r for r in raw_revs if r["revision"]}
    children: dict[str | None, list[dict[str, Any]]] = {}
    for r in raw_revs:
        children.setdefault(r["down_revision"], []).append(r)

    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()

    def dfs(parent_rev: str | None):
        for r in children.get(parent_rev, []):
            key = r["revision"] or r["file"]
            if key in visited:
                continue
            visited.add(key)
            ordered.append(r)
            if r["revision"]:
                dfs(r["revision"])

    dfs(None)
    # 연결이 끊긴 리비전도 누락 없이 뒤에 추가
    for r in raw_revs:
        key = r["revision"] or r["file"]
        if key not in visited:
            ordered.append(r)

    # Head 탐지 (자식이 없는 최신 리비전)
    referenced_as_parent = {r["down_revision"] for r in raw_revs if r["down_revision"]}
    heads = [r["revision"] for r in ordered if r["revision"] and r["revision"] not in referenced_as_parent]

    warnings: list[str] = []
    if len(heads) > 1:
        warnings.append(f"마이그레이션 분기 충돌 감지! Head가 {len(heads)}개입니다 ({', '.join(heads)}). `alembic merge heads`로 병합이 필요합니다.")
    for r in ordered:
        if r["operations"] and not r["has_downgrade"]:
            warnings.append(f"{r['name']}의 downgrade()가 비어 있어 문제 발생 시 롤백할 수 없습니다.")

    # 마이그레이션 리플레이 → 예상 DB 스키마 복원
    migrated_schema: dict[str, set[str]] = {}
    for idx_i, r in enumerate(ordered, start=1):
        r["order"] = idx_i
        r["is_head"] = r["revision"] in heads
        for op in r["operations"]:
            t = op["table"]
            if not t:
                continue
            if op["op"] == "create_table":
                migrated_schema[t] = set(op["columns"])
            elif op["op"] == "drop_table":
                migrated_schema.pop(t, None)
            elif op["op"] == "add_column" and op["column"]:
                migrated_schema.setdefault(t, set()).add(op["column"])
            elif op["op"] == "drop_column" and op["column"]:
                if t in migrated_schema:
                    migrated_schema[t].discard(op["column"])

    # 현재 models.py와 비교해 Model Drift 산출
    code_schema: dict[str, dict[str, Any]] = {}
    for m in proj["models"]:
        code_schema[m["tablename"]] = {
            "model": m["name"],
            "file": m["file"],
            "line": m["line"],
            "columns": {c["name"] for c in m["columns"]},
        }

    unmigrated_tables = []
    unmigrated_columns = []
    orphan_tables = []
    orphan_columns = []

    for tname, cinfo in code_schema.items():
        if tname not in migrated_schema:
            unmigrated_tables.append({"table": tname, "model": cinfo["model"], "file": cinfo["file"], "line": cinfo["line"]})
        else:
            missing = sorted(cinfo["columns"] - migrated_schema[tname])
            for col in missing:
                unmigrated_columns.append({"table": tname, "column": col, "file": cinfo["file"], "line": cinfo["line"]})

    for tname, mcols in migrated_schema.items():
        if tname not in code_schema:
            orphan_tables.append({"table": tname})
        else:
            extra = sorted(mcols - code_schema[tname]["columns"])
            for col in extra:
                orphan_columns.append({"table": tname, "column": col})

    is_synced = not (unmigrated_tables or unmigrated_columns or orphan_tables or orphan_columns)

    return {
        "initialized": True,
        "has_ini": has_ini,
        "versions_dir": versions_dir.relative_to(root).as_posix() if versions_dir else "",
        "revisions": ordered,
        "heads": heads,
        "warnings": warnings,
        "drift": {
            "unmigrated_tables": unmigrated_tables,
            "unmigrated_columns": unmigrated_columns,
            "orphan_tables": orphan_tables,
            "orphan_columns": orphan_columns,
            "is_synced": is_synced,
        },
        "guide": "",
    }


if __name__ == "__main__":
    res = track_alembic(ROOT_DIR)
    print(f"[alembic_tracker] 초기화: {res['initialized']} | 리비전: {len(res['revisions'])}개 | 동기화: {res['drift']['is_synced']}")
    if not res["initialized"]:
        print("  안내:", res["guide"])
    for r in res["revisions"]:
        print(f"  #{r['order']} {r['revision']} ({r['message']}) — 작업 {len(r['operations'])}건")