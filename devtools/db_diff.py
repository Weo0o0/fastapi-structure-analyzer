#!/usr/bin/env python3
"""
devtools/db_diff.py — ④ 실제 SQLite DB 테이블 탐색 · API 실행 전후 행(Row) Diff · 로그 SQL 추출기
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

DB_EXTS = {".db", ".sqlite", ".sqlite3"}
SENSITIVE_COL_RE = re.compile(r"(pass|pwd|secret|token|hash|salt|api_?key|private)", re.I)
SQL_LOG_RE = re.compile(r"\b(SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b.+", re.I)
IGNORE_SCAN_DIRS = {".venv", "venv", "env", ".git", "__pycache__", "node_modules", "devtools", "__MACOSX"}


def _mask_val(col_name: str, val: Any) -> Any:
    if val is None:
        return None
    if SENSITIVE_COL_RE.search(col_name):
        return "[MASKED]"
    s = str(val)
    if len(s) > 120:
        return s[:117] + "..."
    return val


def find_sqlite_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_SCAN_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            p = Path(dirpath) / fn
            if p.suffix.lower() in DB_EXTS and not fn.startswith("._"):
                found.append(p)
    return found


def _open_ro(db_path: Path) -> sqlite3.Connection:
    try:
        uri = f"file:{db_path.as_posix()}?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=2.0)
    except Exception:
        return sqlite3.connect(str(db_path), timeout=2.0)


def _get_tables(conn: sqlite3.Connection) -> list[str]:
    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )
    return [row[0] for row in cur.fetchall()]


def _get_pk_col(conn: sqlite3.Connection, table: str) -> str:
    cur = conn.execute(f'PRAGMA table_info("{table}")')
    cols = cur.fetchall()
    for c in cols:
        if c[5] == 1:  # pk flag
            return c[1]
    return cols[0][1] if cols else "rowid"


def capture_sqlite_snapshot(root: Path, max_rows_per_table: int = 400) -> dict[str, Any]:
    """API 실행 전/후 비교를 위한 경량 SQLite 스냅샷 캡처"""
    root = ensure_import_paths(root)
    snap: dict[str, Any] = {"dbs": {}}

    for db_path in find_sqlite_files(root):
        rel = db_path.relative_to(root).as_posix()
        db_tables: dict[str, Any] = {}
        try:
            conn = _open_ro(db_path)
            conn.row_factory = sqlite3.Row
            for t in _get_tables(conn):
                if t == "alembic_version":
                    continue
                pk_col = _get_pk_col(conn, t)
                try:
                    cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                    rows = conn.execute(
                        f'SELECT * FROM "{t}" ORDER BY rowid DESC LIMIT ?', (max_rows_per_table,)
                    ).fetchall()
                    row_map: dict[str, dict[str, Any]] = {}
                    for idx, r in enumerate(rows):
                        d = {k: _mask_val(k, r[k]) for k in r.keys()}
                        key = str(d.get(pk_col, f"row_{idx}"))
                        row_map[key] = d
                    db_tables[t] = {"pk": pk_col, "count": cnt, "rows": row_map}
                except sqlite3.Error:
                    continue
            conn.close()
        except sqlite3.Error:
            continue
        snap["dbs"][rel] = db_tables
    return snap


def diff_sqlite_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """전/후 스냅샷 비교 → 추가(inserted), 수정(updated), 삭제(deleted) 행 추출"""
    changes: list[dict[str, Any]] = []
    total_inserted = 0
    total_updated = 0
    total_deleted = 0

    all_dbs = sorted(set(before.get("dbs", {}).keys()) | set(after.get("dbs", {}).keys()))
    for db_rel in all_dbs:
        b_tables = before.get("dbs", {}).get(db_rel, {})
        a_tables = after.get("dbs", {}).get(db_rel, {})
        for tname in sorted(set(b_tables.keys()) | set(a_tables.keys())):
            bt = b_tables.get(tname, {"pk": "id", "count": 0, "rows": {}})
            at = a_tables.get(tname, {"pk": "id", "count": 0, "rows": {}})
            b_rows = bt["rows"]
            a_rows = at["rows"]
            b_keys = set(b_rows.keys())
            a_keys = set(a_rows.keys())

            inserted = [a_rows[k] for k in sorted(a_keys - b_keys)][:10]
            deleted = [b_rows[k] for k in sorted(b_keys - a_keys)][:10]
            updated = []
            for k in sorted(b_keys & a_keys):
                if b_rows[k] != a_rows[k]:
                    field_diffs = {}
                    for col in set(b_rows[k].keys()) | set(a_rows[k].keys()):
                        if b_rows[k].get(col) != a_rows[k].get(col):
                            field_diffs[col] = {"before": b_rows[k].get(col), "after": a_rows[k].get(col)}
                    updated.append({"pk": k, "fields": field_diffs, "row": a_rows[k]})
                    if len(updated) >= 10:
                        break

            if inserted or deleted or updated or bt["count"] != at["count"]:
                total_inserted += len(inserted)
                total_updated += len(updated)
                total_deleted += len(deleted)
                changes.append({
                    "db": db_rel,
                    "table": tname,
                    "pk": at.get("pk") or bt.get("pk") or "id",
                    "before_count": bt["count"],
                    "after_count": at["count"],
                    "inserted": inserted,
                    "updated": updated,
                    "deleted": deleted,
                })

    return {
        "has_sqlite": bool(all_dbs),
        "has_changes": bool(changes),
        "summary": {
            "inserted": total_inserted,
            "updated": total_updated,
            "deleted": total_deleted,
        },
        "changes": changes,
    }


def _scan_sql_from_logs(root: Path, max_items: int = 30) -> list[dict[str, Any]]:
    import codemap

    logs_dir = root / "logs"
    if not logs_dir.is_dir():
        return []
    sql_entries: list[dict[str, Any]] = []
    log_files = sorted(
        [p for p in logs_dir.rglob("*") if p.is_file() and p.suffix.lower() in (".log", ".txt")],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for lf in log_files[:5]:
        rel = lf.relative_to(root).as_posix()
        try:
            text = lf.read_text(encoding="utf-8", errors="replace")[-120_000:]
        except OSError:
            continue
        lines = text.splitlines()
        for idx in range(len(lines) - 1, -1, -1):
            ln = lines[idx].strip()
            m = SQL_LOG_RE.search(ln)
            if m:
                op = m.group(1).upper().split()[0]
                sql_entries.append({
                    "file": rel,
                    "op": op,
                    "sql": codemap.mask_code_secrets(m.group(0))[:220],
                })
                if len(sql_entries) >= max_items:
                    return sql_entries
    return sql_entries


def inspect_db_overview(root: Path, preview_rows: int = 12) -> dict[str, Any]:
    """현재 프로젝트의 SQLite 테이블 현황 + 최근 행 미리보기 + logs/ SQL 추출"""
    root = ensure_import_paths(root)
    dbs_info: list[dict[str, Any]] = []

    for db_path in find_sqlite_files(root):
        rel = db_path.relative_to(root).as_posix()
        size_kb = round(db_path.stat().st_size / 1024, 1)
        tables_out: list[dict[str, Any]] = []
        alembic_ver = ""

        try:
            conn = _open_ro(db_path)
            conn.row_factory = sqlite3.Row
            for t in _get_tables(conn):
                if t == "alembic_version":
                    row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
                    alembic_ver = row[0] if row else ""
                    continue
                cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                col_rows = conn.execute(f'PRAGMA table_info("{t}")').fetchall()
                cols = [{"name": c[1], "type": c[2], "pk": bool(c[5])} for c in col_rows]
                rows = conn.execute(f'SELECT * FROM "{t}" ORDER BY rowid DESC LIMIT ?', (preview_rows,)).fetchall()
                masked_rows = [{k: _mask_val(k, r[k]) for k in r.keys()} for r in rows]
                tables_out.append({
                    "name": t,
                    "count": cnt,
                    "columns": cols,
                    "rows": masked_rows,
                })
            conn.close()
        except sqlite3.Error as exc:
            dbs_info.append({"path": rel, "size_kb": size_kb, "error": str(exc), "tables": [], "alembic_version": ""})
            continue

        dbs_info.append({
            "path": rel,
            "size_kb": size_kb,
            "alembic_version": alembic_ver,
            "tables": tables_out,
            "error": "",
        })

    return {
        "databases": dbs_info,
        "log_sqls": _scan_sql_from_logs(root),
    }


if __name__ == "__main__":
    r = ensure_import_paths(Path.cwd())
    ov = inspect_db_overview(r)
    print(f"[db_diff] 감지된 SQLite DB: {len(ov['databases'])}개 | 로그 SQL: {len(ov['log_sqls'])}건")
    for db in ov["databases"]:
        t_summary = ", ".join(f"{t['name']}({t['count']}행)" for t in db["tables"])
        print(f"  - {db['path']} ({db['size_kb']}KB, alembic={db['alembic_version'] or '-'}): {t_summary}")
        