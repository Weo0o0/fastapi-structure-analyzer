#!/usr/bin/env python3
"""
devtools/contract_engine.py — ② 미들웨어·전역 예외·Lifespan 파이프라인 + ③ 완전한 API 계약서 엔진
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

HTTP_STATUS_TEXT = {
    200: "OK (조회/처리 성공)",
    201: "Created (새 리소스 생성)",
    202: "Accepted (비동기 접수)",
    204: "No Content (삭제/처리 완료, 본문 없음)",
    302: "Found (리다이렉트)",
    307: "Temporary Redirect",
    400: "Bad Request (요청 규칙 오류)",
    401: "Unauthorized (로그인 인증 필요)",
    403: "Forbidden (접근 권한 없음)",
    404: "Not Found (대상 데이터 없음)",
    409: "Conflict (중복/충돌)",
    413: "Payload Too Large (파일 크기 초과)",
    415: "Unsupported Media Type (허용되지 않은 형식)",
    422: "Unprocessable Entity (Pydantic 입력 검증 실패)",
    429: "Too Many Requests (요청 횟수 제한)",
    500: "Internal Server Error (서버 내부 오류)",
}


def _u(node: ast.AST | None, codemap_mod: Any) -> str:
    return codemap_mod.safe_unparse(node)


def _parse_status_code_expr(expr: str) -> int | None:
    if not expr:
        return None
    m = re.search(r"\b([1-5]\d{2})\b", expr)
    return int(m.group(1)) if m else None


def _extract_error_raises(node: ast.AST, codemap_mod: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()

    for sub in ast.walk(node):
        if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call):
            call = sub.exc
            cname = _u(call.func, codemap_mod).split(".")[-1]
            sc = None
            detail = ""
            if call.args:
                sc = _parse_status_code_expr(_u(call.args[0], codemap_mod))
            for kw in call.keywords:
                val = _u(kw.value, codemap_mod)
                if kw.arg in ("status_code", "code") and sc is None:
                    sc = _parse_status_code_expr(val)
                elif kw.arg in ("detail", "message", "msg"):
                    detail = val.strip("'\"")
            if sc is not None:
                key = (sc, detail[:40])
                if key not in seen:
                    seen.add(key)
                    found.append({"code": sc, "exc": cname, "detail": detail[:90], "line": sub.lineno})
            elif cname and ("Error" in cname or "Exception" in cname):
                key = (0, cname)
                if key not in seen:
                    seen.add(key)
                    found.append({"code": 0, "exc": cname, "detail": detail[:90] or f"커스텀 예외 {cname} 발생", "line": sub.lineno})
    return found


def analyze_contracts_and_pipeline(root: Path) -> dict[str, Any]:
    root = ensure_import_paths(root)
    import codemap

    proj = codemap.scan_project(root)
    schema_names = {sc["name"] for f in proj["files"] for sc in f["schemas"]}

    middlewares: list[dict[str, Any]] = []
    exception_handlers: list[dict[str, Any]] = []
    lifespans: list[dict[str, Any]] = []
    static_mounts: list[dict[str, Any]] = []

    file_trees: dict[str, tuple[ast.Module | None, list[str]]] = {}
    func_raises_map: dict[str, list[dict[str, Any]]] = {}

    # 1차 패스: 미들웨어 · 전역 예외 처리기 · Lifespan · 보조 함수 예외 수집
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
            file_trees[rel] = (None, lines)
            continue
        file_trees[rel] = (tree, lines)

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_s = _u(node.func, codemap)
                short = func_s.split(".")[-1]

                # app.add_middleware(CORSMiddleware, ...)
                if short == "add_middleware" and node.args:
                    mw_name = _u(node.args[0], codemap).split(".")[-1]
                    opts = [f"{kw.arg}={_u(kw.value, codemap)[:40]}" for kw in node.keywords if kw.arg]
                    middlewares.append({
                        "kind": "ASGI Middleware",
                        "name": mw_name,
                        "file": rel,
                        "line": node.lineno,
                        "detail": ", ".join(opts[:4]) or "전역 요청/응답 가로채기 미들웨어",
                    })

                # app.add_exception_handler(CustomError, handler)
                elif short == "add_exception_handler" and len(node.args) >= 2:
                    exc_cls = _u(node.args[0], codemap)
                    handler_nm = _u(node.args[1], codemap)
                    exception_handlers.append({
                        "exception": exc_cls,
                        "handler": handler_nm,
                        "file": rel,
                        "line": node.lineno,
                        "summary": f"{exc_cls} 발생 시 전역 응답 변환 ({handler_nm})",
                    })

                # FastAPI(lifespan=...)
                elif short == "FastAPI":
                    for kw in node.keywords:
                        if kw.arg == "lifespan":
                            lifespans.append({
                                "kind": "lifespan",
                                "name": _u(kw.value, codemap),
                                "file": rel,
                                "line": node.lineno,
                                "summary": "서버 시작(Startup) 및 종료(Shutdown) 시 자원 초기화·정리",
                            })

                # app.mount("/uploads", StaticFiles(...))
                elif short == "mount" and len(node.args) >= 2:
                    m_path = _u(node.args[0], codemap).strip("'\"")
                    m_target = _u(node.args[1], codemap)
                    static_mounts.append({
                        "path": m_path,
                        "target": m_target[:80],
                        "file": rel,
                        "line": node.lineno,
                    })

        # 데코레이터 기반 @app.middleware / @app.exception_handler / @app.on_event + 함수 예외 수집
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func_raises_map[node.name] = _extract_error_raises(node, codemap)
                for dec in node.decorator_list:
                    if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                        continue
                    attr = dec.func.attr
                    if attr == "middleware":
                        mtype = _u(dec.args[0], codemap).strip("'\"") if dec.args else "http"
                        middlewares.append({
                            "kind": f"@{attr}({mtype})",
                            "name": node.name,
                            "file": rel,
                            "line": node.lineno,
                            "detail": (ast.get_docstring(node) or "모든 HTTP 요청 앞뒤를 감싸는 커스텀 미들웨어").splitlines()[0],
                        })
                    elif attr == "exception_handler":
                        exc_cls = _u(dec.args[0], codemap) if dec.args else "Exception"
                        exception_handlers.append({
                            "exception": exc_cls,
                            "handler": node.name,
                            "file": rel,
                            "line": node.lineno,
                            "summary": (ast.get_docstring(node) or f"{exc_cls} 전역 예외 처리기").splitlines()[0],
                        })
                    elif attr == "on_event":
                        ev_name = _u(dec.args[0], codemap).strip("'\"") if dec.args else "event"
                        lifespans.append({
                            "kind": f"on_event({ev_name})",
                            "name": node.name,
                            "file": rel,
                            "line": node.lineno,
                            "summary": f"서버 {ev_name} 시점 자동 실행 훅",
                        })

            elif isinstance(node, ast.ClassDef):
                bases = [_u(b, codemap).split(".")[-1] for b in node.bases]
                if "BaseHTTPMiddleware" in bases:
                    middlewares.append({
                        "kind": "BaseHTTPMiddleware",
                        "name": node.name,
                        "file": rel,
                        "line": node.lineno,
                        "detail": (ast.get_docstring(node) or "Starlette 기반 클래스 미들웨어").splitlines()[0],
                    })

    # 전역 커스텀 예외 클래스 → HTTP 상태코드 매핑 힌트 (예: AppError, BookNotFoundError 등)
    exc_handler_names = {h["exception"].split(".")[-1] for h in exception_handlers}

    # 2차 패스: 엔드포인트별 완전한 API 계약서 생성
    contracts: list[dict[str, Any]] = []
    for ep in proj["endpoints"]:
        rel = ep["file"]
        tree, lines = file_trees.get(rel, (None, []))
        fn_node = None
        if tree:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == ep["func_name"] and node.lineno == ep["line"]:
                    fn_node = node
                    break

        # FastAPI는 status_code를 따로 적지 않으면 POST·DELETE도 기본 200 OK를 돌려줍니다.
        # (201/204는 데코레이터에 status_code=201 처럼 직접 적었을 때만 사용)
        default_success = 200
        explicit_success: int | None = None
        tags: list[str] = []
        summary_meta = ep.get("doc", "")
        deprecated = False

        if fn_node is not None:
            for dec in fn_node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr.lower() == ep["method"].lower():
                    for kw in dec.keywords:
                        val = _u(kw.value, codemap)
                        if kw.arg == "status_code":
                            explicit_success = _parse_status_code_expr(val)
                        elif kw.arg == "summary" and isinstance(kw.value, ast.Constant):
                            summary_meta = str(kw.value.value)
                        elif kw.arg == "deprecated" and val == "True":
                            deprecated = True
                        elif kw.arg == "tags" and isinstance(kw.value, (ast.List, ast.Tuple)):
                            tags = [str(e.value) for e in kw.value.elts if isinstance(e, ast.Constant)]

        success_code = explicit_success or default_success

        # 파라미터 세분화 (path / query / body / header / cookie / form / file / depends)
        path_vars = set(re.findall(r"\{([^}:]+)", ep["full_path"]))
        inputs: dict[str, list[dict[str, Any]]] = {
            "path": [], "query": [], "body": [], "header": [], "cookie": [], "form": [], "file": [], "depends": [],
        }

        for p in ep["params"]:
            pname, ptype, pdef = p["name"], p["type"], p["default"]
            combined = f"{ptype} {pdef}"
            item = {"name": pname, "type": ptype, "default": pdef, "required": not bool(pdef) and "None" not in ptype and "Optional" not in ptype}

            if "Depends(" in combined or "Security(" in combined:
                inputs["depends"].append(item)
            elif "UploadFile" in combined or "File(" in combined:
                inputs["file"].append(item)
            elif "Header(" in combined:
                inputs["header"].append(item)
            elif "Cookie(" in combined:
                inputs["cookie"].append(item)
            elif "Form(" in combined or "OAuth2PasswordRequestForm" in combined:
                inputs["form"].append(item)
            elif pname in path_vars:
                inputs["path"].append(item)
            elif ptype in schema_names or "Body(" in combined or (ptype and ptype[0].isupper() and ptype not in ("Optional", "List", "Dict", "Any", "Request", "Response", "BackgroundTasks")):
                inputs["body"].append(item)
            else:
                inputs["query"].append(item)

        # 요청 Content-Type 추정
        if inputs["file"]:
            content_type = "multipart/form-data (파일 업로드)"
        elif inputs["form"]:
            content_type = "application/x-www-form-urlencoded (폼 데이터)"
        elif inputs["body"]:
            content_type = "application/json"
        else:
            content_type = "없음 (URL/Query)"

        # 응답 형식 · 쿠키 설정 · 발생 가능 상태코드 수집
        status_list: list[dict[str, Any]] = [
            {"code": success_code, "kind": "success", "desc": HTTP_STATUS_TEXT.get(success_code, "성공 응답")}
        ]
        seen_codes = {success_code}
        response_kind = "JSON"
        cookie_ops: list[str] = []

        if fn_node is not None:
            fn_src = "\n".join(lines[fn_node.lineno - 1 : getattr(fn_node, "end_lineno", fn_node.lineno)])
            for rk in ("FileResponse", "StreamingResponse", "HTMLResponse", "RedirectResponse", "PlainTextResponse"):
                if rk in fn_src:
                    response_kind = rk
                    break
            if ".set_cookie(" in fn_src:
                cookie_ops.append("응답 쿠키 발급 (set_cookie)")
            if ".delete_cookie(" in fn_src:
                cookie_ops.append("응답 쿠키 삭제 (delete_cookie)")

            all_raises = list(_extract_error_raises(fn_node, codemap))
            for sub in ast.walk(fn_node):
                if isinstance(sub, ast.Call):
                    cname = _u(sub.func, codemap).split(".")[-1]
                    if cname in func_raises_map and cname != ep["func_name"]:
                        all_raises.extend(func_raises_map[cname])

            for r in all_raises:
                sc = r["code"]
                if sc and sc not in seen_codes:
                    seen_codes.add(sc)
                    status_list.append({
                        "code": sc,
                        "kind": "error",
                        "desc": r["detail"] or HTTP_STATUS_TEXT.get(sc, f"HTTP {sc} 오류"),
                    })
                elif sc == 0 and r["exc"]:
                    handled = "전역 처리기 변환" if r["exc"] in exc_handler_names else "예외 발생"
                    status_list.append({
                        "code": 0,
                        "kind": "custom_exc",
                        "desc": f"{r['exc']} ({handled})",
                    })

        # 입력 검증 대상이 있으면 FastAPI 자동 422 추가
        if any(inputs[k] for k in ("path", "query", "body", "header", "cookie", "form", "file")) and 422 not in seen_codes:
            status_list.append({"code": 422, "kind": "validation", "desc": HTTP_STATUS_TEXT[422]})

        status_list.sort(key=lambda x: (0 if x["kind"] == "success" else 1, x["code"] or 999))

        contracts.append({
            "id": ep["id"],
            "method": ep["method"],
            "full_path": ep["full_path"],
            "func_name": ep["func_name"],
            "file": rel,
            "line": ep["line"],
            "summary": summary_meta or ep["summary_ko"],
            "tags": tags,
            "deprecated": deprecated,
            "content_type": content_type,
            "response_model": ep["response"],
            "response_kind": response_kind,
            "cookie_ops": cookie_ops,
            "inputs": inputs,
            "status_codes": status_list,
        })

    # 전체 요청/응답 파이프라인 단계 요약
    pipeline_stages = [
        {"order": 1, "name": "클라이언트 HTTP 요청", "desc": "브라우저/앱이 메서드·헤더·쿠키·JSON/파일 전송", "items": []},
        {"order": 2, "name": "미들웨어 관문", "desc": "CORS·로깅·보안 헤더 등 모든 요청 앞뒤를 감싸 처리", "items": middlewares},
        {"order": 3, "name": "라우터 & 계약 검문소", "desc": f"API {len(contracts)}개의 Path/Query/Body/Header/File 검증 (실패 시 422)", "items": []},
        {"order": 4, "name": "전역 예외 처리기", "desc": "HTTPException 및 커스텀 예외를 안전한 표준 JSON 오류로 변환", "items": exception_handlers},
    ]

    return {
        "pipeline": {
            "stages": pipeline_stages,
            "middlewares": middlewares,
            "exception_handlers": exception_handlers,
            "lifespans": lifespans,
            "static_mounts": static_mounts,
        },
        "contracts": contracts,
    }


if __name__ == "__main__":
    root_path = ensure_import_paths(Path.cwd())
    res = analyze_contracts_and_pipeline(root_path)
    p = res["pipeline"]
    print(f"[contract_engine] 미들웨어 {len(p['middlewares'])} | 전역 예외처리기 {len(p['exception_handlers'])} | Lifespan {len(p['lifespans'])} | 정적 마운트 {len(p['static_mounts'])}")
    print(f"  API 계약서 총 {len(res['contracts'])}개:")
    for c in res["contracts"][:6]:
        codes = [str(s["code"] or s["desc"]) for s in c["status_codes"]]
        print(f"  - [{c['method']:<6s}] {c['full_path']:<24s} | {c['content_type']} | 상태코드: {', '.join(codes)}")