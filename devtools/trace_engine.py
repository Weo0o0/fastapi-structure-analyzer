#!/usr/bin/env python3
"""
devtools/trace_engine.py — API 추적 집중 모드(Trace-Scoped View) 정밀 분석 엔진
특정 API 엔드포인트 1개가 실행될 때 실제로 참조·호출되는 함수, 스키마, 모델, 변수, 반환값만 단계별로 추출합니다.
"""

from __future__ import annotations

import ast
import re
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


def _snippet(lines: list[str], start: int, end: int, max_lines: int = 28) -> str:
    s = max(1, start)
    e = min(len(lines), end, s + max_lines - 1)
    chunk = [f"{i:>3} | {lines[i - 1]}" for i in range(s, e + 1)]
    if end > e:
        chunk.append(f"    | ... (+{end - e}줄 생략)")
    return "\n".join(chunk)


def _action_label_ko(method: str, full_path: str, func_name: str, doc: str) -> str:
    if doc:
        return doc.splitlines()[0].strip()
    low = func_name.lower()
    verb_map = [
        (("create", "add", "register", "post", "new"), "등록"),
        (("return", "checkin"), "반납"),
        (("borrow", "rent", "loan", "checkout"), "대출"),
        (("delete", "remove", "drop"), "삭제"),
        (("update", "patch", "edit", "modify"), "부분 수정"),
        (("replace", "put"), "전체 교체"),
        (("list", "search", "find", "all"), "목록 조회"),
        (("get", "read", "detail", "fetch"), "단건 조회"),
        (("login", "signin", "token"), "로그인 인증"),
        (("signup", "join"), "회원가입"),
        (("health", "ping"), "서버 상태 점검"),
    ]
    verb = {"GET": "조회", "POST": "생성/실행", "PUT": "전체 수정", "PATCH": "일부 수정", "DELETE": "삭제"}.get(method, "처리")
    for keys, ko in verb_map:
        if any(k in low for k in keys):
            verb = ko
            break
    resource = full_path.strip("/").split("/")[0] if full_path.strip("/") else "루트"
    return f"[{resource}] {verb} ({func_name})"


def _collect_symbol_refs(node: ast.AST) -> tuple[set[str], list[str], list[str], list[str]]:
    """함수 AST 내부에서 참조 심볼, 호출 이름, return 표현식, raise 예외를 추출"""
    names: set[str] = set()
    called: list[str] = []
    returns: list[str] = []
    raises: list[str] = []

    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.add(sub.attr)
        elif isinstance(sub, ast.Call):
            c = _u(sub.func).split(".")[-1]
            if c and c not in called:
                called.append(c)
        elif isinstance(sub, ast.Return):
            r = _u(sub.value) if sub.value else "None"
            if r not in returns:
                returns.append(r)
        elif isinstance(sub, ast.Raise):
            rs = _u(sub.exc) if sub.exc else "raise"
            if rs not in raises:
                raises.append(rs[:80])
    return names, called, returns, raises


def _build_project_index(root: Path, proj_data: dict[str, Any]) -> dict[str, Any]:
    """파일별 AST 심볼 인덱스(함수, 클래스, 모듈 변수, import 매핑) 구축"""
    files_by_path = {f["path"]: f for f in proj_data["files"]}
    mod_to_file: dict[str, str] = {}
    for f in proj_data["files"]:
        mod_to_file[f["module"]] = f["path"]
        if f["module"].endswith(".__init__"):
            mod_to_file[f["module"][:-9]] = f["path"]

    parsed_files: dict[str, dict[str, Any]] = {}
    for f in proj_data["files"]:
        rel = f["path"]
        fp = root / rel
        if not fp.is_file():
            continue
        safe_src = codemap.mask_code_secrets(fp.read_text(encoding="utf-8", errors="replace"))
        lines = safe_src.splitlines()
        entry: dict[str, Any] = {
            "lines": lines,
            "tree": None,
            "funcs": {},       # name -> info
            "classes": {},     # name -> info
            "vars": {},        # name -> info
            "imports": {},     # local_name -> (target_file, original_name)
            "router_includes": [],
        }
        try:
            tree = ast.parse(safe_src, filename=rel)
            entry["tree"] = tree
        except SyntaxError:
            parsed_files[rel] = entry
            continue

        # 1) Imports
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    t = mod_to_file.get(alias.name)
                    if t and t != rel:
                        entry["imports"][alias.asname or alias.name] = (t, "*")
            elif isinstance(node, ast.ImportFrom):
                base_mod = node.module or ""
                if node.level > 0:
                    parts = f["module"].split(".")
                    base_parts = parts[:-node.level] if node.level <= len(parts) else []
                    base_mod = ".".join(base_parts + ([base_mod] if base_mod else []))
                for alias in node.names:
                    cand = f"{base_mod}.{alias.name}" if base_mod else alias.name
                    t = mod_to_file.get(cand) or mod_to_file.get(base_mod)
                    if t and t != rel:
                        orig = "*" if cand in mod_to_file else alias.name
                        entry["imports"][alias.asname or alias.name] = (t, orig)

        # 2) Top-level definitions
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                start_ln = node.decorator_list[0].lineno if node.decorator_list else node.lineno
                end_ln = getattr(node, "end_lineno", node.lineno + 8)
                names, called, returns, raises = _collect_symbol_refs(node)
                doc = (ast.get_docstring(node) or "").splitlines()[0] if ast.get_docstring(node) else ""
                entry["funcs"][node.name] = {
                    "name": node.name,
                    "line": node.lineno,
                    "start_line": start_ln,
                    "end_line": end_ln,
                    "is_async": isinstance(node, ast.AsyncFunctionDef),
                    "doc": doc,
                    "node": node,
                    "names": names,
                    "called": called,
                    "returns": returns,
                    "raises": raises,
                    "code": _snippet(lines, start_ln, end_ln),
                }
            elif isinstance(node, ast.ClassDef):
                end_ln = getattr(node, "end_lineno", node.lineno + 8)
                doc = (ast.get_docstring(node) or "").splitlines()[0] if ast.get_docstring(node) else ""
                entry["classes"][node.name] = {
                    "name": node.name,
                    "line": node.lineno,
                    "end_line": end_ln,
                    "doc": doc,
                    "code": _snippet(lines, node.lineno, end_ln),
                }
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                end_ln = getattr(node, "end_lineno", node.lineno)
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name) and not t.id.startswith("_"):
                        entry["vars"][t.id] = {
                            "name": t.id,
                            "line": node.lineno,
                            "end_line": end_ln,
                            "code": _snippet(lines, node.lineno, end_ln, max_lines=10),
                        }
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                call = node.value
                if isinstance(call.func, ast.Attribute) and call.func.attr == "include_router" and call.args:
                    arg0 = _u(call.args[0])
                    root_sym = arg0.split(".")[0]
                    imp = entry["imports"].get(root_sym)
                    if imp:
                        entry["router_includes"].append({
                            "target_file": imp[0],
                            "line": node.lineno,
                            "code": _snippet(lines, node.lineno, getattr(node, "end_lineno", node.lineno), max_lines=4),
                        })

        parsed_files[rel] = entry

    return {"files_by_path": files_by_path, "parsed": parsed_files}


def build_detailed_trace(root: Path, ep_id: str) -> dict[str, Any]:
    proj_data = codemap.scan_project(root)
    ep = next((e for e in proj_data["endpoints"] if e["id"] == ep_id), None)
    if not ep:
        return {"error": f"엔드포인트를 찾을 수 없습니다: {ep_id}"}

    idx = _build_project_index(root, proj_data)
    files_by_path = idx["files_by_path"]
    parsed = idx["parsed"]

    router_file = ep["file"]
    router_parsed = parsed.get(router_file)
    if not router_parsed or ep["func_name"] not in router_parsed["funcs"]:
        return {"error": f"{router_file}에서 {ep['func_name']} 함수를 찾을 수 없습니다."}

    ep_fn = router_parsed["funcs"][ep["func_name"]]
    action_label = _action_label_ko(ep["method"], ep["full_path"], ep["func_name"], ep.get("doc", ""))

    # 1) 같은 라우터 파일 안에서 이 API가 실제로 부르는 보조 함수만 재귀 수집 (예: check_isbn_unique)
    same_file_helpers: list[dict[str, Any]] = []
    seen_local = {ep["func_name"]}
    queue = list(ep_fn["called"])
    combined_names = set(ep_fn["names"])
    combined_returns = list(ep_fn["returns"])
    combined_raises = list(ep_fn["raises"])

    while queue:
        cname = queue.pop(0)
        if cname in seen_local:
            continue
        if cname in router_parsed["funcs"]:
            seen_local.add(cname)
            helper = router_parsed["funcs"][cname]
            same_file_helpers.append(helper)
            combined_names |= helper["names"]
            for r in helper["raises"]:
                if r not in combined_raises:
                    combined_raises.append(r)
            queue.extend(helper["called"])

    # 파라미터·반환 타입 텍스트에 등장한 심볼도 포함
    sig_pool = " ".join([ep["response"]] + [p["type"] for p in ep["params"]] + [p["default"] for p in ep["params"]])
    for tok in re.findall(r"\b[A-Za-z_]\w*\b", sig_pool):
        combined_names.add(tok)

    # 2) 외부 파일에서 실제로 참조·호출되는 심볼 정밀 매핑 (파일별 분류)
    # external_refs[target_file] = list of {"symbol", "kind", "line", "end_line", "role_tag", "summary", "code"}
    external_refs: dict[str, list[dict[str, Any]]] = {}
    external_seen: set[tuple[str, str]] = set()

    def register_ext_symbol(target_file: str, sym_name: str, role_tag: str = ""):
        if target_file == router_file or target_file not in parsed:
            return
        if (target_file, sym_name) in external_seen:
            return
        tp = parsed[target_file]
        if sym_name in tp["funcs"]:
            fn_obj = tp["funcs"][sym_name]
            external_seen.add((target_file, sym_name))
            external_refs.setdefault(target_file, []).append({
                "kind": "function",
                "name": sym_name,
                "role_tag": role_tag or "호출 함수",
                "line": fn_obj["line"],
                "end_line": fn_obj["end_line"],
                "summary": fn_obj["doc"] or f"{Path(target_file).name}의 `{sym_name}()` 함수 실행",
                "code": fn_obj["code"],
            })
        elif sym_name in tp["classes"]:
            cls_obj = tp["classes"][sym_name]
            external_seen.add((target_file, sym_name))
            external_refs.setdefault(target_file, []).append({
                "kind": "class",
                "name": sym_name,
                "role_tag": role_tag or "클래스/스키마",
                "line": cls_obj["line"],
                "end_line": cls_obj["end_line"],
                "summary": cls_obj["doc"] or f"{Path(target_file).name}에 정의된 `{sym_name}`",
                "code": cls_obj["code"],
            })
        elif sym_name in tp["vars"]:
            v_obj = tp["vars"][sym_name]
            external_seen.add((target_file, sym_name))
            external_refs.setdefault(target_file, []).append({
                "kind": "var",
                "name": sym_name,
                "role_tag": role_tag or "데이터/저장소",
                "line": v_obj["line"],
                "end_line": v_obj["end_line"],
                "summary": f"{Path(target_file).name}의 공유 상태/저장소 `{sym_name}` 참조",
                "code": v_obj["code"],
            })

    # 라우터의 import 표를 기준으로 실제 본문/시그니처에 쓰인 외부 심볼만 추출
    param_types_text = " ".join(p["type"] for p in ep["params"])
    response_text = ep["response"] or ""

    for local_name, (target_file, orig_name) in router_parsed["imports"].items():
        if local_name not in combined_names:
            continue
        if orig_name == "*":
            # 모듈 통째 import (예: from app import data -> data.BOOKS, data.create_book)
            tp = parsed.get(target_file, {})
            for sym in list(tp.get("funcs", {})) + list(tp.get("classes", {})) + list(tp.get("vars", {})):
                if sym in combined_names:
                    register_ext_symbol(target_file, sym)
        else:
            tag = ""
            if re.search(rf"\b{re.escape(local_name)}\b", param_types_text):
                tag = "입력 검증"
            elif re.search(rf"\b{re.escape(local_name)}\b", response_text):
                tag = "응답 틀"
            register_ext_symbol(target_file, orig_name, role_tag=tag)

    # 1홉 더 깊이: 외부 호출 함수(service/crud)가 참조하는 DB 모델/DB 세션도 연결
    for ext_f, items in list(external_refs.items()):
        ep_ext = parsed.get(ext_f)
        if not ep_ext:
            continue
        for it in items:
            if it["kind"] != "function" or it["name"] not in ep_ext["funcs"]:
                continue
            sub_fn = ep_ext["funcs"][it["name"]]
            for loc_n, (dep_f, dep_orig) in ep_ext["imports"].items():
                if loc_n in sub_fn["names"] and dep_orig != "*":
                    register_ext_symbol(dep_f, dep_orig, role_tag="하위 로직 참조")

    # 3) 단계별(Step) 추적 집중 카드 조립
    steps: list[dict[str, Any]] = []

    # Step A: 서버 진입 (ENTRY — 이 라우터를 include_router로 붙인 main.py)
    for rel, pdata in parsed.items():
        for inc in pdata["router_includes"]:
            if inc["target_file"] == router_file:
                steps.append({
                    "step_no": len(steps) + 1,
                    "stage": "ENTRY",
                    "title": "서버 진입",
                    "file": rel,
                    "color": "#E040FB",
                    "baton": {
                        "in": f"클라이언트 HTTP 요청: {ep['method']} {ep['full_path']}",
                        "do": f"{Path(rel).name}가 주소표를 확인해 {Path(router_file).name} 라우터로 연결",
                        "out": f"{Path(router_file).name}의 {ep['func_name']}() 함수로 요청 전달",
                    },
                    "focused_items": [{
                        "kind": "router_link",
                        "name": "include_router",
                        "role_tag": "라우터 연결",
                        "line": inc["line"],
                        "end_line": inc["line"],
                        "summary": f"{Path(router_file).name}의 API 창구를 메인 FastAPI 앱에 연결",
                        "code": inc["code"],
                    }],
                    "external_calls": [],
                    "returns": [],
                    "raises": [],
                })
                break

    # Step B: API 입구 (ROUTER — 오직 이 엔드포인트 함수 + 이 함수가 부르는 같은 파일 보조 함수만)
    param_desc = ", ".join(f"{p['name']}: {p['type']}" for p in ep["params"]) or "매개변수 없음"
    router_focused = [{
        "kind": "endpoint",
        "name": ep_fn["name"],
        "role_tag": f"{ep['method']} {ep['full_path']}",
        "line": ep_fn["line"],
        "end_line": ep_fn["end_line"],
        "summary": action_label,
        "code": ep_fn["code"],
    }]
    for h in same_file_helpers:
        router_focused.append({
            "kind": "helper",
            "name": h["name"],
            "role_tag": "내부 보조 함수",
            "line": h["line"],
            "end_line": h["end_line"],
            "summary": h["doc"] or f"{ep_fn['name']}() 실행 중 내부적으로 호출하는 보조 함수",
            "code": h["code"],
        })

    ext_call_badges = []
    for ef, items in external_refs.items():
        for it in items:
            ext_call_badges.append({
                "symbol": it["name"],
                "file": ef,
                "line": it["line"],
                "role_tag": it["role_tag"],
            })

    ret_summary = ", ".join(combined_returns[:2]) if combined_returns else "None"
    steps.append({
        "step_no": len(steps) + 1,
        "stage": "ROUTER",
        "title": "API 입구",
        "file": router_file,
        "color": "#00E5FF",
        "baton": {
            "in": f"입력 재료: {param_desc}",
            "do": f"{ep_fn['name']}() 실행" + (f" (+ 보조: {', '.join(h['name'] for h in same_file_helpers)})" if same_file_helpers else ""),
            "out": f"return {ret_summary} ➔ {ep['response']} 형태로 응답",
        },
        "focused_items": router_focused,
        "external_calls": ext_call_badges,
        "returns": combined_returns,
        "raises": combined_raises,
    })

    # Step C~: 외부 참조 파일들을 아키텍처 순서(SCHEMA → CONFIG → SERVICE/UTIL → MODEL → DB_CONFIG)로 배치
    stage_order = {
        "SCHEMA": (1, "입출력 검사표", "#FFD600"),
        "CONFIG": (2, "의존성 · 예외/설정", "#BA68C8"),
        "SERVICE": (3, "핵심 로직 처리", "#FF9100"),
        "UTIL": (3, "데이터 · 보조 모듈", "#FF9100"),
        "MODEL": (4, "DB 테이블 모델", "#00E676"),
        "DB_CONFIG": (5, "DB 연결 세션", "#26A69A"),
    }

    ordered_ext_files = sorted(
        external_refs.keys(),
        key=lambda fp: (stage_order.get(files_by_path[fp]["role"], (6, "", ""))[0], fp),
    )

    for ef in ordered_ext_files:
        f_role = files_by_path[ef]["role"]
        _, st_title, st_color = stage_order.get(f_role, (6, files_by_path[ef]["role_label"], files_by_path[ef]["color"]))
        items = external_refs[ef]
        sym_list = ", ".join(it["name"] for it in items)

        if f_role == "SCHEMA":
            baton = {
                "in": f"{ep['func_name']}()가 요청 JSON 검증 또는 응답 직렬화 요청",
                "do": f"{sym_list} 스키마 규칙으로 필드명·타입 자동 검사",
                "out": "검증 통과된 파이썬 객체 또는 정제된 JSON 반환",
            }
        elif f_role == "MODEL":
            baton = {
                "in": f"{ep['func_name']}() 또는 서비스 로직이 DB 작업 요청",
                "do": f"{sym_list} 테이블 구조에 맞춰 조회·저장·수정 수행",
                "out": "조회/저장된 ORM 레코드 객체 반환",
            }
        elif f_role == "DB_CONFIG":
            baton = {
                "in": "Depends(...)로 DB 세션 대여 요청",
                "do": f"{sym_list} 실행해 요청 전용 DB 세션 제공",
                "out": "응답 완료 후 세션 자동 반납(close)",
            }
        else:
            baton = {
                "in": f"{ep['func_name']}()에서 {sym_list} 호출/참조",
                "do": f"{Path(ef).name}에서 담당 로직·데이터 처리 수행",
                "out": f"처리 결과를 {ep['func_name']}()로 반환",
            }

        steps.append({
            "step_no": len(steps) + 1,
            "stage": f_role,
            "title": st_title,
            "file": ef,
            "color": st_color,
            "baton": baton,
            "focused_items": items,
            "external_calls": [],
            "returns": [],
            "raises": [],
        })

    return {
        "endpoint": {
            "id": ep["id"],
            "method": ep["method"],
            "full_path": ep["full_path"],
            "func_name": ep["func_name"],
            "action_label": action_label,
            "file": ep["file"],
            "line": ep["line"],
            "response": ep["response"],
        },
        "steps": steps,
    }


if __name__ == "__main__":
    proj = codemap.scan_project(ROOT_DIR)
    print(f"[trace_engine] 감지된 API: {len(proj['endpoints'])}개")
    if proj["endpoints"]:
        sample = build_detailed_trace(ROOT_DIR, proj["endpoints"][0]["id"])
        ep_info = sample["endpoint"]
        print(f"  샘플 추적: [{ep_info['method']}] {ep_info['full_path']} -> {ep_info['action_label']}")
        for st in sample["steps"]:
            names = [it["name"] for it in st["focused_items"]]
            print(f"    {st['step_no']}. [{st['title']}] {st['file']} -> 집중 심볼: {names}")