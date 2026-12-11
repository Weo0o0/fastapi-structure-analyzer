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
from auth_status import SourceIndex, dep_callee_name, status_code

AUTH_DEP_RE = re.compile(r"(auth|user|token|jwt|login|session|bearer|verify|cred|member|account|me\b)", re.I)
# 이름 단서는 글자 포함이 아니라 토큰 일치로만 봅니다.
AUTH_NAME_TOKENS = frozenset({
    "auth", "authenticate", "authenticated", "authorize", "authorizer", "authorization",
    "user", "current", "token", "jwt", "login", "session", "bearer", "verify",
    "cred", "creds", "credential", "credentials", "member", "account", "me",
})
SCHEME_CLASSES = frozenset({
    "OAuth2PasswordBearer", "OAuth2AuthorizationCodeBearer", "HTTPBearer", "HTTPBasic",
    "HTTPDigest", "APIKeyHeader", "APIKeyCookie", "APIKeyQuery",
})
ROLE_DEP_RE = re.compile(r"(admin|role|perm|staff|super|owner|scope|guard|require_|check_.*role)", re.I)
OWNER_CHECK_RE = re.compile(r"\b(owner_id|user_id|author_id|created_by|member_id|role|is_admin|is_superuser|scopes?)\b")
LOGIN_PATH_RE = re.compile(r"(login|signin|token|auth/token|oauth)", re.I)
PUBLIC_WRITE_OK_RE = re.compile(r"(login|signin|signup|register|token|refresh|logout|password|reset|verify|health)", re.I)


def _u(node: ast.AST | None, codemap_mod: Any) -> str:
    return codemap_mod.safe_unparse(node)


def _name_tokens(name: str) -> set[str]:
    tokens: set[str] = set()
    for part in re.split(r"[^A-Za-z0-9]+", name or ""):
        if not part:
            continue
        bits = re.findall(r"[A-Z]+(?=[A-Z][a-z]|[^A-Za-z]|$)|[A-Z]?[a-z]+|[A-Z]+|[0-9]+", part)
        for bit in bits or [part]:
            tokens.add(bit.lower())
    return tokens


def _has_name_clue(label: str) -> bool:
    return bool(_name_tokens(dep_callee_name(label)) & AUTH_NAME_TOKENS)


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
                    code = status_code(rv)
                    if code is not None:
                        codes.add(code)
    return codes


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
    source_index = SourceIndex(root, proj["files"], codemap)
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
                            for d in source_index.dependency_names(kw.value, rel):
                                router_level_deps.setdefault(rel, [])
                                if d not in router_level_deps[rel]:
                                    router_level_deps[rel].append(d)

        # 함수 정의 메타 수집 (의존성 함수가 내부에서 401/403을 던지는지 판별)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                codes = _extract_status_codes(node, codemap)
                deps = source_index.dependency_names(node.args, rel)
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
                        inc_deps.extend(source_index.dependency_names(kw.value, f["path"]))
                if inc_deps and node.args:
                    arg0 = _u(node.args[0], codemap).split(".")[0]
                    for target_f in f["internal_imports"]:
                        if arg0 in target_f or Path(target_f).stem == arg0:
                            router_level_deps.setdefault(target_f, [])
                            for d in inc_deps:
                                if d not in router_level_deps[target_f]:
                                    router_level_deps[target_f].append(d)

    assigns: dict[str, list[tuple[str, ast.AST]]] = {}
    scheme_names = set(SCHEME_CLASSES)
    class_defs: list[ast.ClassDef] = []
    for rel, tree in source_index.trees.items():
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and node.value is not None:
                        assigns.setdefault(target.id, []).append((rel, node.value))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                assigns.setdefault(node.target.id, []).append((rel, node.value))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                class_defs.append(node)
    changed = True
    while changed:
        changed = False
        for cls in class_defs:
            if cls.name in scheme_names:
                continue
            if any(_u(base, codemap).split(".")[-1] in scheme_names for base in cls.bases):
                scheme_names.add(cls.name)
                changed = True

    def _scheme_call(node: ast.AST) -> str | None:
        """보안 스키마 호출이면 클래스 이름, auto_error=False면 빈 문자열, 아니면 None."""
        if not isinstance(node, ast.Call):
            return None
        cname = _u(node.func, codemap).split(".")[-1]
        if cname not in scheme_names:
            return None
        for kw in node.keywords:
            if kw.arg == "auto_error" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                return ""
        return cname

    def _named_scheme(name: str, rel: str) -> str | None:
        found = assigns.get(name) or []
        preferred = [item for item in found if item[0] == rel] or found
        if not preferred:
            resolved_rel, symbol = source_index.resolve(rel, name)
            found = assigns.get(symbol) or assigns.get(name) or []
            preferred = [item for item in found if item[0] == resolved_rel] or found
        for _, value in preferred[:1] or preferred:
            kind = _scheme_call(value)
            if kind:
                return kind
            if kind == "":
                return ""
        return None

    def _locate_func(rel: str, name: str) -> tuple[str, ast.AST] | None:
        resolved_rel, symbol = source_index.resolve(rel, name)
        node = source_index.funcs.get((resolved_rel, symbol)) or source_index.funcs.get((resolved_rel, name))
        if node is not None:
            return resolved_rel, node
        local = source_index.funcs.get((rel, name))
        if local is not None:
            return rel, local
        matches = [(file, fn) for (file, fname), fn in source_index.funcs.items() if fname == name]
        if not matches:
            return None
        imported = {target for target, _ in source_index.imports.get(rel, {}).values()}
        near = [m for m in matches if m[0] == rel or m[0] in imported]
        pick = near or matches
        return pick[0]

    def _parse_label(label: str) -> ast.AST | None:
        try:
            return ast.parse(label, mode="eval").body
        except SyntaxError:
            return None

    def _bound_flag(fn: ast.AST, call_label: str, param: str) -> bool | None:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return None
        parsed = _parse_label(call_label)
        passed: ast.AST | None = None
        if isinstance(parsed, ast.Call):
            for kw in parsed.keywords:
                if kw.arg == param:
                    passed = kw.value
            if passed is None:
                positional = list(fn.args.posonlyargs) + list(fn.args.args)
                names = [a.arg for a in positional]
                if param in names:
                    idx = names.index(param)
                    if idx < len(parsed.args):
                        passed = parsed.args[idx]
        if passed is None:
            positional = list(fn.args.posonlyargs) + list(fn.args.args)
            names = [a.arg for a in positional]
            if param in names:
                idx = names.index(param)
                defaults = fn.args.defaults
                offset = len(names) - len(defaults)
                if idx >= offset:
                    passed = defaults[idx - offset]
            for arg, default in zip(fn.args.kwonlyargs, fn.args.kw_defaults):
                if arg.arg == param and default is not None:
                    passed = default
        if isinstance(passed, ast.Constant) and isinstance(passed.value, bool):
            return passed.value
        return None

    def _eval_flag(test: ast.AST, fn: ast.AST, call_label: str) -> bool | None:
        invert = False
        node = test
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            invert = True
            node = node.operand
        value: bool | None = None
        if isinstance(node, ast.Constant) and isinstance(node.value, bool):
            value = node.value
        elif isinstance(node, ast.Name):
            value = _bound_flag(fn, call_label, node.id)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.comparators[0], ast.Constant):
            left = node.left.id if isinstance(node.left, ast.Name) else None
            right = node.comparators[0].value
            if left is not None and isinstance(right, bool) and isinstance(node.ops[0], (ast.Eq, ast.Is, ast.NotEq, ast.IsNot)):
                bound = _bound_flag(fn, call_label, left)
                if bound is not None:
                    same = bound is right
                    value = same if isinstance(node.ops[0], (ast.Eq, ast.Is)) else not same
        if value is None:
            return None
        return (not value) if invert else value

    def _return_exprs(fn: ast.AST, call_label: str) -> tuple[list[ast.AST], bool]:
        chosen: list[ast.AST] = []
        uncertain = False

        def take(expr: ast.AST | None) -> None:
            if expr is None:
                return
            if isinstance(expr, ast.IfExp):
                flag = _eval_flag(expr.test, fn, call_label)
                if flag is True:
                    take(expr.body)
                elif flag is False:
                    take(expr.orelse)
                else:
                    nonlocal uncertain
                    uncertain = True
                    take(expr.body)
                    take(expr.orelse)
            else:
                chosen.append(expr)

        def walk_stmts(stmts: list[ast.stmt]) -> None:
            nonlocal uncertain
            for stmt in stmts:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(stmt, ast.Return):
                    take(stmt.value)
                elif isinstance(stmt, ast.If):
                    flag = _eval_flag(stmt.test, fn, call_label)
                    if flag is True:
                        walk_stmts(stmt.body)
                    elif flag is False:
                        walk_stmts(stmt.orelse)
                    else:
                        uncertain = True
                        walk_stmts(stmt.body)
                        walk_stmts(stmt.orelse)
                else:
                    for field in ("body", "orelse", "finalbody"):
                        block = getattr(stmt, field, None)
                        if isinstance(block, list):
                            walk_stmts(block)

        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            walk_stmts(fn.body)
        return chosen, uncertain

    def _follow_names(expr: ast.AST) -> list[str]:
        if isinstance(expr, ast.Name):
            return [expr.id]
        if isinstance(expr, ast.Attribute):
            return [expr.attr]
        # 반환된 이름만 따라갑니다. 본문에서 다른 함수를 호출한 결과는 의존성 반환이 아닙니다.
        return []

    def auth_evidence_of(label: str, rel: str, visited: set[tuple[str, str]] | None = None) -> tuple[str, str] | None:
        """근거가 있으면 (종류, 스키마 클래스명). 종류는 401 또는 scheme."""
        visited = visited if visited is not None else set()
        key = (rel, label)
        if key in visited:
            return None
        visited.add(key)

        parsed = _parse_label(label)
        if isinstance(parsed, ast.Call) and _u(parsed.func, codemap).split(".")[-1] in scheme_names:
            kind = _scheme_call(parsed)
            if kind:
                return "scheme", kind
            return None

        name = dep_callee_name(label)
        if not name:
            return None

        # 라벨이 잘려 호출 대상이 사라진 경우는 원문에서 스키마 호출만 확인합니다.
        if parsed is None and any(label.startswith(cls) or f"{cls}(" in label for cls in scheme_names):
            if "auto_error=False" in label.replace(" ", ""):
                return None
            hit = next((cls for cls in scheme_names if cls in label), "")
            return ("scheme", hit) if hit else None

        located = _locate_func(rel, name)
        if located is None:
            kind = _named_scheme(name, rel)
            if kind:
                return "scheme", kind
            if kind == "":
                return None
            if isinstance(parsed, ast.Name):
                kind = _named_scheme(parsed.id, rel)
                if kind:
                    return "scheme", kind
            return None

        frel, fn = located
        if 401 in _extract_status_codes(fn, codemap):
            return "401", ""
        for sub in source_index.dependency_names(fn.args, frel) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) else []:
            got = auth_evidence_of(sub, frel, visited)
            if got:
                return got
        exprs, uncertain = _return_exprs(fn, label)
        followed: list[tuple[str, str] | None] = []
        for expr in exprs:
            for target in _follow_names(expr):
                followed.append(auth_evidence_of(target, frel, visited))
        if not followed:
            return None
        if uncertain:
            # shortcut: 조건을 못 읽으면 반환 후보가 모두 근거일 때만 인증으로 봅니다. 분기 값을 정적으로 못 읽는 팩토리가 늘면 호출 인자 해석을 넓힙니다.
            return followed[0] if all(followed) else None
        return next((item for item in followed if item), None)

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
    counts = {"PUBLIC": 0, "AUTH_REQUIRED": 0, "RBAC_OR_OWNER": 0, "UNVERIFIED": 0}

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
                for d in source_index.dependency_names(dec, rel):
                    if d not in ep_deps:
                        ep_deps.append(d)
            for d in source_index.dependency_names(fn_node.args, rel):
                if d not in ep_deps:
                    ep_deps.append(d)

            ep_codes |= _extract_status_codes(fn_node, codemap)
            fn_src = "\n".join(lines[fn_node.lineno - 1 : getattr(fn_node, "end_lineno", fn_node.lineno)])
            if "OAuth2PasswordRequestForm" in fn_src:
                uses_oauth_form = True
            if OWNER_CHECK_RE.search(fn_src) and re.search(r"(!=|==|\bin\b|\bnot in\b)", fn_src):
                has_owner_guard = True

            # 함수 본문에서 호출하는 서비스/보조 함수의 401/403 및 소유자 체크도 전파
            for sub_rel, called in source_index.called_functions(rel, fn_node):
                ep_codes |= _extract_status_codes(called, codemap)
                called_src = "\n".join(source_index.lines.get(sub_rel, [])[called.lineno - 1:getattr(called, "end_lineno", called.lineno)])
                if called.name in ("check_can_modify", "check_owner", "check_is_owner") or (OWNER_CHECK_RE.search(called_src) and re.search(r"(!=|==|\bin\b|\bnot in\b)", called_src)):
                    has_owner_guard = True

        auth_deps: list[str] = []
        role_deps: list[str] = []
        other_deps: list[str] = []
        evidence_by_dep: dict[str, tuple[str, str]] = {}
        clue_deps: list[str] = []
        for d in ep_deps:
            _, is_r = classify_dep(d)
            evidence = auth_evidence_of(d, rel)
            if evidence:
                evidence_by_dep[d] = evidence
            clue = _has_name_clue(d)
            if clue:
                clue_deps.append(d)
            if is_r:
                role_deps.append(d)
                auth_deps.append(d)
            elif evidence or clue:
                # 이름 단서가 있는 의존성은 detect_coverage가 기대하는 auth_deps에 그대로 남깁니다.
                auth_deps.append(d)
            else:
                other_deps.append(d)

        public_entry = bool(PUBLIC_WRITE_OK_RE.search(ep["full_path"]) or PUBLIC_WRITE_OK_RE.search(ep["func_name"]))
        if public_entry:
            auth_deps = []
            role_deps = []
            evidence_by_dep = {}
            clue_deps = []
        auth_evidence = [d for d in ep_deps if d in evidence_by_dep] if not public_entry else []
        requires_auth = not public_entry and (bool(evidence_by_dep) or (401 in ep_codes))
        requires_role_or_owner = not public_entry and (bool(role_deps) or (403 in ep_codes))

        if requires_role_or_owner:
            level = "RBAC_OR_OWNER"
            level_label = "권한·소유자 제한 (403)"
        elif requires_auth:
            level = "AUTH_REQUIRED"
            level_label = "로그인 필수 (401)"
        elif clue_deps:
            level = "UNVERIFIED"
            level_label = "확인 필요"
        else:
            level = "PUBLIC"
            level_label = "공개 API"

        if level == "AUTH_REQUIRED":
            if auth_evidence:
                ev_name = dep_callee_name(auth_evidence[0])
                kind, scheme = evidence_by_dep[auth_evidence[0]]
                level_reason = (
                    f"본문에서 401을 발생시키는 {ev_name}"
                    if kind == "401"
                    else f"{scheme or '보안'} 스키마 사용({ev_name})"
                )
            else:
                level_reason = f"본문에서 401을 발생시키는 {ep['func_name']}"
        elif level == "RBAC_OR_OWNER":
            rbac_name = dep_callee_name(role_deps[0]) if role_deps else (
                dep_callee_name(auth_deps[0]) if auth_deps else ep["func_name"]
            )
            level_reason = f"권한·소유자 확인 의존성 {rbac_name}"
        elif level == "UNVERIFIED":
            level_reason = (
                "이름이 인증처럼 보이지만 본문에서 401·스키마를 확인하지 못했습니다"
                f"({dep_callee_name(clue_deps[0])})"
            )
        else:
            level_reason = "인증 의존성이 없습니다"

        access_name = role_deps[0] if role_deps else (auth_deps[0] if auth_deps else "")
        access_file = access_line = None
        if access_name:
            dep_rel, dep_symbol = source_index.resolve(rel, access_name)
            dep_fn = source_index.funcs.get((dep_rel, dep_symbol))
            if dep_fn is None:
                matches = [(file, fn) for (file, name), fn in source_index.funcs.items() if name == access_name]
                if len(matches) == 1:
                    dep_rel, dep_fn = matches[0]
            if dep_fn:
                access_file, access_line = dep_rel, dep_fn.lineno
        if level == "PUBLIC":
            access_summary = "누구나 호출할 수 있습니다"
        elif level == "UNVERIFIED":
            access_summary = "이름이 인증처럼 보이지만 본문 근거는 확인하지 못했습니다"
        elif level == "AUTH_REQUIRED":
            access_summary = f"로그인이 필요합니다 · {access_name or '인증 의존성'}가 토큰을 검사합니다 · 실패하면 401"
        elif role_deps:
            access_summary = f"관리자만 호출할 수 있습니다 · {role_deps[0]}가 역할을 검사합니다 · 실패하면 403"
        else:
            owner_fn = next((n.name for _, n in source_index.called_functions(rel, fn_node) if n.name in ("check_can_modify", "check_owner", "check_is_owner")), "권한 검사") if fn_node else "권한 검사"
            access_summary = f"로그인한 소유자 또는 관리자만 호출할 수 있습니다 · 권한 검사는 {owner_fn}에서 합니다 · 실패하면 403"
            owner_target = source_index.resolve(rel, owner_fn)
            owner_rel, owner_symbol = owner_target
            owner_node = source_index.funcs.get((owner_rel, owner_symbol))
            if owner_node is None:
                matches = [(file, fn) for (file, name), fn in source_index.funcs.items() if name == owner_fn]
                if len(matches) == 1:
                    owner_rel, owner_node = matches[0]
            if owner_node:
                access_file, access_line = owner_rel, owner_node.lineno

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
            "access_summary": access_summary,
            "access_file": access_file,
            "access_line": access_line,
            "auth_deps": auth_deps,
            "auth_evidence": auth_evidence,
            "level_reason": level_reason,
            "role_deps": role_deps,
            "other_deps": other_deps,
            "error_codes": sorted(c for c in ep_codes if c in (401, 403)),
            "has_owner_guard": has_owner_guard,
            "is_login_api": is_login_api,
            "reasons": reasons,
        })

    return {
        "summary": {
            "total": counts["PUBLIC"] + counts["AUTH_REQUIRED"] + counts["RBAC_OR_OWNER"] + counts["UNVERIFIED"],
            "public": counts["PUBLIC"],
            "auth_required": counts["AUTH_REQUIRED"],
            "rbac_or_owner": counts["RBAC_OR_OWNER"],
            "unverified": counts["UNVERIFIED"],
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
