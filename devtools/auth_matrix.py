#!/usr/bin/env python3
"""
devtools/auth_matrix.py — ① 인증·인가 매트릭스 분석 엔진 (공개 / 401 로그인 / 403 권한·소유자)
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

AUTH_DEP_RE = re.compile(r"(auth|user|token|jwt|login|session|bearer|verify|cred|member|account|me\b)", re.I)
ROLE_DEP_RE = re.compile(r"(admin|role|perm|staff|super|owner|scope|guard|require_|check_.*role)", re.I)
OWNER_CHECK_RE = re.compile(r"\b(owner_id|user_id|author_id|created_by|member_id|role|is_admin|is_superuser|scopes?)\b")
LOGIN_PATH_RE = re.compile(r"(login|signin|token|auth/token|oauth)", re.I)
PUBLIC_WRITE_OK_RE = re.compile(r"(login|signin|signup|register|token|refresh|logout|password|reset|verify|health)", re.I)


def _u(node: ast.AST | None, codemap_mod: Any) -> str:
    return codemap_mod.safe_unparse(node)


def _extract_status_codes(node: ast.AST, codemap_mod: Any) -> set[int]:
    codes: set[int] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fname = _u(sub.func, codemap_mod).split(".")[-1]
            if fname in ("HTTPException", "WebSocketException") or "Error" in fname or "Exception" in fname:
                raw_vals = []
                if sub.args:
                    raw_vals.append(_u(sub.args[0], codemap_mod))
                for kw in sub.keywords:
                    if kw.arg in ("status_code", "code"):
                        raw_vals.append(_u(kw.value, codemap_mod))
                for rv in raw_vals:
                    m = re.search(r"\b([1-5]\d{2})\b", rv)
                    if m:
                        codes.add(int(m.group(1)))
    return codes


def _extract_depends_names(node: ast.AST, codemap_mod: Any) -> list[str]:
    deps: list[str] = []
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fn_short = _u(sub.func, codemap_mod).split(".")[-1]
            if fn_short in ("Depends", "Security") and sub.args:
                dep_expr = _u(sub.args[0], codemap_mod)
                dep_name = dep_expr.split("(")[0].split(".")[-1]
                if dep_name and dep_name not in deps:
                    deps.append(dep_name)
    return deps


def _detect_security_stack(root: Path, proj: dict[str, Any]) -> dict[str, Any]:
    schemes: list[dict[str, Any]] = []
    hashing: list[str] = []
    token_libs: list[str] = []
    seen_schemes: set[tuple[str, str]] = set()

    for f in proj["files"]:
        fp = root / f["path"]
        if not fp.is_file():
            continue
        src = fp.read_text(encoding="utf-8", errors="replace")

        for lib_pat, label in (
            (r"\bimport\s+jwt\b|\bfrom\s+jwt\b|\bjose\b", "JWT (PyJWT / python-jose)"),
            (r"\bpwdlib\b|\bPasswordHash\b", "pwdlib (Argon2/bcrypt)"),
            (r"\bargon2\b", "Argon2 비밀번호 해싱"),
            (r"\bpasslib\b|\bbcrypt\b", "bcrypt / passlib"),
        ):
            if re.search(lib_pat, src):
                if "JWT" in label and label not in token_libs:
                    token_libs.append(label)
                elif "JWT" not in label and label not in hashing:
                    hashing.append(label)

        for lineno, line in enumerate(src.splitlines(), start=1):
            for scheme_cls in ("OAuth2PasswordBearer", "HTTPBearer", "APIKeyHeader", "APIKeyCookie", "HTTPBasic"):
                if f"{scheme_cls}(" in line:
                    key = (scheme_cls, f["path"])
                    if key not in seen_schemes:
                        seen_schemes.add(key)
                        schemes.append({"scheme": scheme_cls, "file": f["path"], "line": lineno})

    return {
        "schemes": schemes,
        "token_libs": token_libs,
        "hashing": hashing,
    }


def analyze_auth_matrix(root: Path) -> dict[str, Any]:
    root = ensure_import_paths(root)
    import codemap

    proj = codemap.scan_project(root)
    security_stack = _detect_security_stack(root, proj)

    # 1) 모든 파일의 함수 AST와 라우터 수준 dependencies 수집
    func_ast_map: dict[str, dict[str, Any]] = {}          # func_name -> metadata
    router_level_deps: dict[str, list[str]] = {}          # file_path -> [dep_names]
    file_trees: dict[str, tuple[ast.Module | None, list[str]]] = {}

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

        # APIRouter(dependencies=[Depends(...)]) 탐색
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                cname = _u(node.func, codemap).split(".")[-1]
                if cname == "APIRouter":
                    for kw in node.keywords:
                        if kw.arg == "dependencies":
                            for d in _extract_depends_names(kw.value, codemap):
                                router_level_deps.setdefault(rel, [])
                                if d not in router_level_deps[rel]:
                                    router_level_deps[rel].append(d)

        # 함수 정의 메타 수집 (의존성 함수가 내부에서 401/403을 던지는지 판별)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                codes = _extract_status_codes(node, codemap)
                deps = _extract_depends_names(node.args, codemap)
                fn_src = "\n".join(lines[node.lineno - 1 : getattr(node, "end_lineno", node.lineno)])
                has_owner_cmp = bool(OWNER_CHECK_RE.search(fn_src)) and bool(re.search(r"(!=|==|\bin\b|\bnot in\b)", fn_src))
                func_ast_map[node.name] = {
                    "name": node.name,
                    "file": rel,
                    "line": node.lineno,
                    "codes": codes,
                    "deps": deps,
                    "has_owner_cmp": has_owner_cmp,
                    "node": node,
                }

    # main.py 등의 include_router(router, dependencies=[Depends(...)]) 탐지
    for f in proj["files"]:
        tree, _ = file_trees.get(f["path"], (None, []))
        if not tree:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "include_router":
                inc_deps = []
                for kw in node.keywords:
                    if kw.arg == "dependencies":
                        inc_deps.extend(_extract_depends_names(kw.value, codemap))
                if inc_deps and node.args:
                    arg0 = _u(node.args[0], codemap).split(".")[0]
                    for target_f in f["internal_imports"]:
                        if arg0 in target_f or Path(target_f).stem == arg0:
                            router_level_deps.setdefault(target_f, [])
                            for d in inc_deps:
                                if d not in router_level_deps[target_f]:
                                    router_level_deps[target_f].append(d)

    def classify_dep(dep_name: str, visited: set[str] | None = None) -> tuple[bool, bool]:
        """의존성 함수가 (인증-401, 인가/권한-403) 역할을 하는지 재귀 판별"""
        visited = visited or set()
        if dep_name in visited:
            return False, False
        visited.add(dep_name)

        is_auth = bool(AUTH_DEP_RE.search(dep_name))
        is_role = bool(ROLE_DEP_RE.search(dep_name))
        fmeta = func_ast_map.get(dep_name)
        if fmeta:
            if 401 in fmeta["codes"]:
                is_auth = True
            if 403 in fmeta["codes"]:
                is_role = True
            for sub_d in fmeta["deps"]:
                sa, sr = classify_dep(sub_d, visited)
                is_auth = is_auth or sa
                is_role = is_role or sr
        return is_auth, is_role

    # 2) 엔드포인트별 인증·인가 매트릭스 산출
    matrix: list[dict[str, Any]] = []
    login_endpoints: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    counts = {"PUBLIC": 0, "AUTH_REQUIRED": 0, "RBAC_OR_OWNER": 0}

    for ep in proj["endpoints"]:
        rel = ep["file"]
        tree, lines = file_trees.get(rel, (None, []))
        fn_node = None
        if tree:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == ep["func_name"] and node.lineno == ep["line"]:
                    fn_node = node
                    break

        ep_deps: list[str] = list(router_level_deps.get(rel, []))
        ep_codes: set[int] = set()
        has_owner_guard = False
        uses_oauth_form = False

        if fn_node is not None:
            # 데코레이터 dependencies=[Depends(...)] + 인자 Depends(...)
            for dec in fn_node.decorator_list:
                for d in _extract_depends_names(dec, codemap):
                    if d not in ep_deps:
                        ep_deps.append(d)
            for d in _extract_depends_names(fn_node.args, codemap):
                if d not in ep_deps:
                    ep_deps.append(d)

            ep_codes |= _extract_status_codes(fn_node, codemap)
            fn_src = "\n".join(lines[fn_node.lineno - 1 : getattr(fn_node, "end_lineno", fn_node.lineno)])
            if "OAuth2PasswordRequestForm" in fn_src:
                uses_oauth_form = True
            if OWNER_CHECK_RE.search(fn_src) and re.search(r"(!=|==|\bin\b|\bnot in\b)", fn_src):
                has_owner_guard = True

            # 함수 본문에서 호출하는 서비스/보조 함수의 401/403 및 소유자 체크도 전파
            for sub in ast.walk(fn_node):
                if isinstance(sub, ast.Call):
                    cname = _u(sub.func, codemap).split(".")[-1]
                    if cname in func_ast_map and cname != ep["func_name"]:
                        ep_codes |= func_ast_map[cname]["codes"]
                        if func_ast_map[cname]["has_owner_cmp"]:
                            has_owner_guard = True

        auth_deps: list[str] = []
        role_deps: list[str] = []
        other_deps: list[str] = []
        for d in ep_deps:
            is_a, is_r = classify_dep(d)
            if is_r:
                role_deps.append(d)
                auth_deps.append(d)
            elif is_a:
                auth_deps.append(d)
            else:
                other_deps.append(d)

        requires_auth = bool(auth_deps) or (401 in ep_codes)
        requires_role_or_owner = bool(role_deps) or (403 in ep_codes) or (requires_auth and has_owner_guard)

        if requires_role_or_owner:
            level = "RBAC_OR_OWNER"
            level_label = "🔐 권한·소유자 제한 (403)"
        elif requires_auth:
            level = "AUTH_REQUIRED"
            level_label = "🔑 로그인 필수 (401)"
        else:
            level = "PUBLIC"
            level_label = "🌐 공개 API"

        counts[level] += 1

        # 로그인/토큰 발급 API 후보 자동 식별 (샌드박스 토큰 자동 주입용)
        is_login_api = (
            ep["method"] == "POST"
            and (bool(LOGIN_PATH_RE.search(ep["full_path"])) or bool(LOGIN_PATH_RE.search(ep["func_name"])) or uses_oauth_form)
        )
        if is_login_api:
            login_endpoints.append({
                "id": ep["id"],
                "method": ep["method"],
                "full_path": ep["full_path"],
                "func_name": ep["func_name"],
                "file": rel,
                "line": ep["line"],
                "uses_oauth_form": uses_oauth_form,
            })

        # 쓰기 API(POST/PUT/PATCH/DELETE)가 공개 상태일 때 보안 경고 생성
        if level == "PUBLIC" and ep["method"] in ("POST", "PUT", "PATCH", "DELETE"):
            if not PUBLIC_WRITE_OK_RE.search(ep["full_path"]) and not PUBLIC_WRITE_OK_RE.search(ep["func_name"]):
                warnings.append({
                    "ep_id": ep["id"],
                    "method": ep["method"],
                    "full_path": ep["full_path"],
                    "file": rel,
                    "line": ep["line"],
                    "message": f"쓰기 API({ep['method']} {ep['full_path']})에 인증 Depends가 감지되지 않았습니다. 의도된 공개 API인지 확인하세요.",
                })

        reasons = []
        if auth_deps:
            reasons.append(f"인증 의존성: {', '.join(auth_deps)}")
        if role_deps:
            reasons.append(f"권한 의존성: {', '.join(role_deps)}")
        if 401 in ep_codes:
            reasons.append("401 Unauthorized 예외 분기")
        if 403 in ep_codes:
            reasons.append("403 Forbidden 예외 분기")
        if has_owner_guard and requires_auth:
            reasons.append("소유자/역할 비교 로직 감지")
        if not reasons:
            reasons.append("인증·권한 의존성 없음 (누구나 호출 가능)")

        matrix.append({
            "id": ep["id"],
            "method": ep["method"],
            "full_path": ep["full_path"],
            "func_name": ep["func_name"],
            "file": rel,
            "line": ep["line"],
            "level": level,
            "level_label": level_label,
            "auth_deps": auth_deps,
            "role_deps": role_deps,
            "other_deps": other_deps,
            "error_codes": sorted(c for c in ep_codes if c in (401, 403)),
            "has_owner_guard": has_owner_guard,
            "is_login_api": is_login_api,
            "reasons": reasons,
        })

    return {
        "summary": {
            "total": len(matrix),
            "public": counts["PUBLIC"],
            "auth_required": counts["AUTH_REQUIRED"],
            "rbac_or_owner": counts["RBAC_OR_OWNER"],
            "warnings": len(warnings),
        },
        "security_stack": security_stack,
        "login_endpoints": login_endpoints,
        "warnings": warnings,
        "endpoints": matrix,
    }


if __name__ == "__main__":
    root_path = ensure_import_paths(Path.cwd())
    res = analyze_auth_matrix(root_path)
    s = res["summary"]
    print(f"[auth_matrix] 전체 API {s['total']}개 | 🌐 공개 {s['public']} | 🔑 401 로그인 {s['auth_required']} | 🔐 403 권한/소유자 {s['rbac_or_owner']}")
    print(f"  보안 스택: schemes={[x['scheme'] for x in res['security_stack']['schemes']]} | libs={res['security_stack']['token_libs'] + res['security_stack']['hashing']}")
    print(f"  로그인 API 후보: {[x['full_path'] for x in res['login_endpoints']]} | 공개 쓰기 경고: {s['warnings']}건")