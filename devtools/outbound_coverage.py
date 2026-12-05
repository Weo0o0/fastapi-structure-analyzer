#!/usr/bin/env python3
"""
devtools/outbound_coverage.py — ⑤ 외부 통신 · 백그라운드 작업 · 파일 업로드 · pytest 커버리지 엔진
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths
from testmap_engine import analyze_test_map

HTTP_CLIENT_MODS = {"httpx", "requests", "aiohttp"}
HTTP_CALL_METHODS = {"get", "post", "put", "patch", "delete", "request", "head"}


def _u(node: ast.AST | None, codemap_mod: Any) -> str:
    return codemap_mod.safe_unparse(node)


def _scan_upload_dirs(root: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for name in ("uploads", "static", "media", "storage"):
        d = root / name
        if not d.is_dir():
            continue
        ext_counts: dict[str, int] = {}
        total_files = 0
        total_bytes = 0
        subdirs: list[str] = []
        for dirpath, dirnames, filenames in os.walk(d):
            dirnames[:] = sorted(x for x in dirnames if not x.startswith("."))
            rel_d = Path(dirpath).relative_to(root).as_posix()
            if rel_d != name:
                subdirs.append(rel_d)
            for fn in filenames:
                if fn.startswith("."):
                    continue
                fp = Path(dirpath) / fn
                total_files += 1
                try:
                    total_bytes += fp.stat().st_size
                except OSError:
                    pass
                ext = fp.suffix.lower() or "(확장자 없음)"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
        results.append({
            "dir": name,
            "subdirs": subdirs[:10],
            "file_count": total_files,
            "total_kb": round(total_bytes / 1024, 1),
            "extensions": ext_counts,
        })
    return results


def analyze_outbound_and_coverage(root: Path) -> dict[str, Any]:
    root = ensure_import_paths(root)
    import codemap

    proj = codemap.scan_project(root)
    outbound_calls: list[dict[str, Any]] = []
    background_tasks: list[dict[str, Any]] = []
    upload_handlers: list[dict[str, Any]] = []

    test_files: list[str] = []

    for f in proj["files"]:
        rel = f["path"]
        fp = root / rel
        if not fp.is_file():
            continue
        src = fp.read_text(encoding="utf-8", errors="replace")
        lines = src.splitlines()
        try:
            tree = ast.parse(src, filename=rel)
        except SyntaxError:
            continue

        is_test_file = (
            f["role"] == "TEST"
            or Path(rel).name.startswith("test_")
            or Path(rel).name.endswith("_test.py")
            or "/tests/" in f"/{rel}"
        )
        if is_test_file:
            test_files.append(rel)
            continue  # 테스트 파일의 호출은 아래 테스트 지도 엔진이 따로 읽습니다

        # 일반 백엔드 파일: 외부 HTTP 호출 / BackgroundTasks / UploadFile 처리 분석
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_s = _u(node.func, codemap)
                parts = func_s.split(".")
                root_obj = parts[0].lower()
                attr = parts[-1].lower()

                # 1) 외부 HTTP 호출 (httpx.get / requests.post / urllib.request.urlopen 등)
                if (root_obj in HTTP_CLIENT_MODS and attr in HTTP_CALL_METHODS) or attr == "urlopen":
                    target_url = _u(node.args[0], codemap) if node.args else ""
                    outbound_calls.append({
                        "lib": parts[0],
                        "method": attr.upper() if attr in HTTP_CALL_METHODS else "HTTP",
                        "target": target_url[:100],
                        "file": rel,
                        "line": node.lineno,
                        "snippet": lines[node.lineno - 1].strip()[:110],
                    })

                # 2) BackgroundTasks / asyncio.create_task / smtplib
                elif attr == "add_task":
                    task_fn = _u(node.args[0], codemap) if node.args else "task"
                    background_tasks.append({
                        "kind": "BackgroundTasks",
                        "task": task_fn,
                        "file": rel,
                        "line": node.lineno,
                        "snippet": lines[node.lineno - 1].strip()[:110],
                    })
                elif func_s.endswith("create_task"):
                    task_fn = _u(node.args[0], codemap) if node.args else "coro"
                    background_tasks.append({
                        "kind": "asyncio.create_task",
                        "task": task_fn[:60],
                        "file": rel,
                        "line": node.lineno,
                        "snippet": lines[node.lineno - 1].strip()[:110],
                    })

        # 3) 파일 업로드 처리 함수 (UploadFile / File / shutil.copyfileobj / write_bytes)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_src = "\n".join(lines[node.lineno - 1 : getattr(node, "end_lineno", node.lineno)])
                if "UploadFile" in fn_src or "File(" in fn_src:
                    checks = []
                    if re.search(r"(content_type|suffix|ext|allowed)", fn_src, re.I):
                        checks.append("확장자/MIME 검사")
                    if re.search(r"(max_size|size|len\(|chunk|413)", fn_src, re.I):
                        checks.append("파일 크기 제한")
                    if re.search(r"(uuid|secrets\.token|Path\([^)]+\)\.name|resolve\()", fn_src, re.I):
                        checks.append("파일명 안전화/경로 방어")
                    upload_handlers.append({
                        "func": node.name,
                        "file": rel,
                        "line": node.lineno,
                        "protections": checks,
                        "missing_warning": "" if len(checks) >= 2 else "확장자·크기 제한·안전한 파일명(UUID) 검증 여부를 확인하세요.",
                    })

    # 4) 엔드포인트별 pytest 커버리지: 테스트 지도 엔진의 결과(픽스처·헬퍼·클래스 메서드 포함)로 채웁니다.
    tm = analyze_test_map(root, proj)
    calls_by_ep: dict[str, list[dict[str, Any]]] = {}
    for t in tm["tests"]:
        for c in t["calls"]:
            if c["endpoint"]:
                calls_by_ep.setdefault(c["endpoint"], []).append({
                    "method": c["method"], "path": c["path"], "file": c["file"], "line": c["line"], "test_func": t["func"],
                })
    ep_coverage: list[dict[str, Any]] = []
    covered_count = 0
    for ep, row in zip(proj["endpoints"], tm["endpoints"]):
        covered_count += row["covered"]
        ep_coverage.append({
            "id": ep["id"],
            "method": ep["method"],
            "full_path": ep["full_path"],
            "func_name": ep["func_name"],
            "file": ep["file"],
            "line": ep["line"],
            "covered": row["covered"],
            "tests": calls_by_ep.get(row["id"], [])[:5],
        })

    total_eps = len(proj["endpoints"])
    cov_pct = round((covered_count / total_eps) * 100, 1) if total_eps else 0.0

    return {
        "outbound_calls": outbound_calls,
        "background_tasks": background_tasks,
        "upload_handlers": upload_handlers,
        "upload_dirs": _scan_upload_dirs(root),
        "coverage": {
            "test_files": test_files,
            "total_endpoints": total_eps,
            "covered_endpoints": covered_count,
            "untested_endpoints": total_eps - covered_count,
            "percent": cov_pct,
            "items": ep_coverage,
        },
    }


if __name__ == "__main__":
    root_path = ensure_import_paths(Path.cwd())
    res = analyze_outbound_and_coverage(root_path)
    cov = res["coverage"]
    print(f"[outbound_coverage] 외부 HTTP {len(res['outbound_calls'])}건 | 백그라운드 {len(res['background_tasks'])}건 | 업로드 핸들러 {len(res['upload_handlers'])}건")
    print(f"  로컬 업로드 폴더: {res['upload_dirs']}")
    print(f"  테스트 커버리지: {cov['covered_endpoints']}/{cov['total_endpoints']} ({cov['percent']}%) | 테스트 파일: {cov['test_files']}")
    