"""KISA형 보안 규칙을 AST로 검사해 audit 엔진에 전달합니다."""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import audit_engine
import codemap
import rule_catalog


WHAT = rule_catalog.KISA_WHAT
FIX = rule_catalog.KISA_FIX
FIX_EXAMPLES = rule_catalog.KISA_FIX_EXAMPLES


def names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _text(node: ast.AST | None) -> str:
    return codemap.safe_unparse(node)


def _raw_tainted_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
    out: set[str] = set()
    for arg in args:
        annotation = _text(arg.annotation).replace(" ", "")
        default = next((d for a, d in zip(args[-len(fn.args.defaults):], fn.args.defaults) if a.arg == arg.arg), None) if fn.args.defaults else None
        if default and isinstance(default, ast.Call) and _text(default.func).split(".")[-1] in ("Depends", "Security"):
            continue
        if any(t in annotation for t in ("Session", "Request", "Response", "BackgroundTasks")):
            continue
        if re.search(r"\b(int|float|bool|UUID|date|datetime|Literal)\b|Enum", annotation):
            continue
        out.add(arg.arg)
    return out


def _tainted_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    out = _raw_tainted_params(fn)
    for _ in range(3):
        added=set()
        for n in ast.walk(fn):
            if not isinstance(n,(ast.Assign,ast.AnnAssign)): continue
            value=n.value
            if not _expr_tainted(value,out): continue
            targets=n.targets if isinstance(n,ast.Assign) else [n.target]
            added.update(t.id for t in targets if isinstance(t,ast.Name))
        if added<=out: break
        out.update(added)
    return out


def _expr_tainted(node: ast.AST, tainted: set[str], san: tuple[str, ...] = ()) -> bool:
    if isinstance(node, ast.JoinedStr):
        return any(_expr_tainted(v.value, tainted, san) for v in node.values if isinstance(v, ast.FormattedValue))
    if isinstance(node, ast.BinOp):
        return _expr_tainted(node.left, tainted, san) or _expr_tainted(node.right, tainted, san)
    if isinstance(node, ast.Call):
        name = _text(node.func)
        if any(name.endswith(s) for s in san) or name.endswith(("html.escape", "markupsafe.escape", "escape", "shlex.quote", "ipaddress.ip_address", "secure_filename", "os.path.basename")):
            return False
        return any(_expr_tainted(a, tainted, san) for a in node.args) or bool(names_in(node.func) & tainted)
    if isinstance(node,ast.Attribute) and node.attr=="name" and ".name" in san:
        return False
    return bool(names_in(node) & tainted)


def _fully_sanitized(node: ast.AST, tainted: set[str], sanitizer: str) -> bool:
    if not names_in(node) & tainted:
        return True
    if isinstance(node, ast.Call) and _call_name(node).endswith(sanitizer):
        return True
    if isinstance(node, (ast.BinOp, ast.BoolOp, ast.JoinedStr, ast.Tuple, ast.List)):
        children = node.values if isinstance(node, (ast.BoolOp, ast.JoinedStr, ast.Tuple, ast.List)) else (node.left, node.right)
        return all(_fully_sanitized(v.value if isinstance(v,ast.FormattedValue) else v,tainted,sanitizer) for v in children)
    return False


def _is_route(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in {"get", "post", "put", "patch", "delete", "api_route"} for d in fn.decorator_list)


def _functions(tree: ast.Module):
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _call_name(node: ast.Call) -> str:
    return _text(node.func)


def _emit(ctx: Any, rid: str, severity: str, title: str, line: int, risk: str, func: str | None = None, fix: str | None = None):
    ctx.add_finding(rid, severity, "SECURITY", title, ctx.rel, line, ctx.lines[line - 1] if 0 < line <= len(ctx.lines) else "", risk, fix or FIX_EXAMPLES[rid], what=WHAT[rid])


def _is_dynamic_sql_expr(
    value: ast.AST | None,
    allowed: set[str],
    constants: set[str],
    literals: set[str],
    tainted: set[str],
    dynamic_vars: set[str],
) -> bool:
    if value is None:
        return False
    if isinstance(value, ast.JoinedStr):
        return not _is_allowlisted_fstring(value, allowed, constants, literals)
    if isinstance(value, ast.BinOp) and isinstance(value.op, (ast.Add, ast.Mod)):
        return True
    if isinstance(value, ast.Call):
        cname = _call_name(value)
        if cname.endswith(".format"):
            return True
        if cname.split(".")[-1] == "text" and value.args:
            a0 = value.args[0]
            if _is_dynamic_sql_expr(a0, allowed, constants, literals, tainted, dynamic_vars):
                return True
            if isinstance(a0, ast.Name) and a0.id in dynamic_vars:
                return True
            if _expr_tainted(a0, tainted) and not (isinstance(a0, ast.JoinedStr) and _is_allowlisted_fstring(a0, allowed, constants, literals)):
                return True
    return False


def _rule_sql(ctx: Any) -> None:
    constants: set[str] = set()
    allowed: set[str] = set()
    literals: set[str] = set()
    for n in ctx.tree.body:
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            value = n.value
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    if isinstance(value, ast.Constant) and isinstance(value.value, str) and target.id.isupper(): constants.add(target.id)
                    if isinstance(value, ast.Dict): allowed.add(target.id)
        for n2 in ast.walk(n):
            if isinstance(n2, ast.arg) and "Literal[" in _text(n2.annotation): literals.add(n2.arg)
    for fn in _functions(ctx.tree):
        tainted = _tainted_params(fn)
        dynamic_vars: set[str] = set()
        for _ in range(2):
            for n in ast.walk(fn):
                if isinstance(n, (ast.Assign, ast.AnnAssign)):
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                    if _is_dynamic_sql_expr(n.value, allowed, constants, literals, tainted, dynamic_vars):
                        dynamic_vars.update(t.id for t in targets if isinstance(t, ast.Name))
                elif isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add) and isinstance(n.target, ast.Name):
                    if _is_dynamic_sql_expr(n.value, allowed, constants, literals, tainted, dynamic_vars) or _expr_tainted(n.value, tainted):
                        dynamic_vars.add(n.target.id)
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call): continue
            name = _call_name(n).split(".")[-1]
            if name not in ("execute", "executemany", "text", "raw", "exec_driver_sql") or not n.args: continue
            arg = n.args[0]
            direct = isinstance(arg, (ast.JoinedStr, ast.BinOp)) or (isinstance(arg, ast.Call) and _call_name(arg).endswith("format"))
            unsafe_f = False
            for expr in ast.walk(arg):
                if isinstance(expr, ast.FormattedValue):
                    v = expr.value
                    safe = isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id in allowed
                    safe |= isinstance(v, ast.Name) and (v.id in constants or v.id in literals)
                    if not safe: unsafe_f = True
            if direct and unsafe_f:
                _emit(ctx, "SEC-003", "CRITICAL", "SQL 삽입 의심 — 문자열을 직접 결합합니다", n.lineno, "사용자 입력이 SQL 구조를 바꿀 수 있습니다.", fix=FIX["SEC-003"])
            elif name in ("execute", "text", "raw", "exec_driver_sql") and isinstance(arg, ast.Name) and arg.id in dynamic_vars:
                _emit(ctx, "SEC-003", "HIGH", f"SQL 삽입 의심 — 문자열로 만든 SQL을 변수로 넘깁니다 ({fn.name})", n.lineno, "문자열로 조립한 SQL은 입력값에 따라 쿼리 구조가 바뀔 수 있습니다.", fix=FIX_EXAMPLES["SEC-003"])
            elif name == "text" and _expr_tainted(arg, tainted):
                if not (isinstance(arg, ast.JoinedStr) and _is_allowlisted_fstring(arg, allowed, constants, literals)):
                    _emit(ctx, "SEC-003", "HIGH", "SQL 삽입 의심 — 입력값을 text()에 그대로 넘깁니다", n.lineno, "사용자 입력이 SQL 구문으로 해석될 수 있습니다.", fix=FIX_EXAMPLES["SEC-003"])


def _is_allowlisted_fstring(node: ast.JoinedStr, allowed: set[str], constants: set[str], literals: set[str]) -> bool:
    fields=[x.value for x in node.values if isinstance(x,ast.FormattedValue)]
    return bool(fields) and all((isinstance(v,ast.Subscript) and isinstance(v.value,ast.Name) and v.value.id in allowed) or (isinstance(v,ast.Name) and v.id in constants|literals) for v in fields)


def _rule_secret(ctx: Any) -> None:
    for n in ast.walk(ctx.tree):
        if isinstance(n, ast.Call) and _call_name(n).split(".")[-1] in ("encode", "decode") and "jwt" in _call_name(n).lower() and len(n.args) > 1:
            key=n.args[1]
            if isinstance(key,ast.Constant) and isinstance(key.value,str) and key.value.strip():
                _emit(ctx,"SEC-001","CRITICAL","JWT 서명 키가 코드에 그대로 적혀 있습니다",n.lineno,"코드의 서명 키가 유출되면 공격자가 유효한 토큰을 만들 수 있습니다.",fix=FIX_EXAMPLES["SEC-001"])
    for node in ctx.tree.body:
        if not isinstance(node,ast.ClassDef) or not any("BaseSettings" in _text(b) for b in node.bases): continue
        for item in node.body:
            if isinstance(item,ast.AnnAssign) and isinstance(item.target,ast.Name) and re.search(r"password|passwd|pwd|secret|api_?key|jwt_?secret|private_?key|access_?key|client_?secret",item.target.id,re.I) and isinstance(item.value,ast.Constant) and isinstance(item.value.value,str) and not audit_engine._is_placeholder_secret(item.value.value):
                _emit(ctx,"SEC-001","CRITICAL",f"민감 시크릿 하드코딩 ({item.target.id})",item.lineno,"설정 클래스의 기본 시크릿이 소스에 포함되어 유출될 수 있습니다.",fix=FIX_EXAMPLES["SEC-001"])


_PATH_SAN = ("basename", "secure_filename", ".name", "int", "float", "bool", "len", "uuid.UUID")
_UUID_CALLS = {"uuid4", "uuid1", "uuid3", "uuid5", "token_hex", "token_urlsafe"}
_PATH_METHOD_SINKS = {"read_text", "read_bytes", "write_text", "write_bytes", "unlink"}
_PATH_ARG_SINKS = {"FileResponse", "open", "send_file", "remove", "rename", "copy", "copyfile", "move"}


def _is_uuid_generated_name(node: ast.AST | None, tainted: set[str]) -> bool:
    if node is None or (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
        return False
    def starts_with_uuid(part: ast.AST) -> bool:
        if isinstance(part, ast.BinOp) and isinstance(part.op, ast.Add):
            return starts_with_uuid(part.left)
        if isinstance(part, ast.JoinedStr) and part.values and isinstance(part.values[0], ast.FormattedValue):
            part = part.values[0].value
        return any(
            isinstance(c, ast.Call) and _call_name(c).split(".")[-1] in _UUID_CALLS
            for c in ast.walk(part)
        )

    if isinstance(node, ast.JoinedStr) and starts_with_uuid(node):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add) and starts_with_uuid(node):
        return True
    return not (names_in(node) & tainted) and any(
        isinstance(c, ast.Call) and _call_name(c).split(".")[-1] in _UUID_CALLS
        for c in ast.walk(node)
    )


def _fullmatch_guarded_vars(fn: ast.AST, sink: ast.AST) -> set[str]:
    guarded: set[str] = set()
    def contains(root: ast.AST, target: ast.AST) -> bool:
        return any(node is target for node in ast.walk(root))

    def visit_block(statements: list[ast.stmt]) -> None:
        for i, statement in enumerate(statements):
            if isinstance(statement, ast.If):
                calls = [c for c in ast.walk(statement.test) if isinstance(c, ast.Call) and _call_name(c).split(".")[-1] == "fullmatch"]
                if calls:
                    vars_in_calls = {a.id for c in calls for a in c.args if isinstance(a, ast.Name)}
                    is_neg = isinstance(statement.test, ast.UnaryOp) and isinstance(statement.test.op, ast.Not)
                    exits = any(isinstance(s, (ast.Raise, ast.Return)) for s in statement.body)
                    if is_neg and exits and any(contains(s, sink) for s in statements[i + 1:]):
                        guarded.update(vars_in_calls)
                    if not is_neg and any(contains(s, sink) for s in statement.body):
                        guarded.update(vars_in_calls)
            for field in ("body", "orelse", "finalbody"):
                children = getattr(statement, field, None)
                if isinstance(children, list):
                    visit_block(children)
            for handler in getattr(statement, "handlers", ()):
                visit_block(handler.body)

    if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        visit_block(fn.body)
    return guarded


def _rule_path(ctx: Any) -> None:
    allowlists={n.targets[0].id for n in ctx.tree.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Dict) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)}
    full_src = "\n".join(ctx.lines)
    safe_helpers: set[str] = set(getattr(ctx, "safe_path_helpers", ()))
    for h in _functions(ctx.tree):
        h_src = ast.get_source_segment(full_src, h) or ""
        if re.search(r"\.resolve\(\).*is_relative_to|commonpath", h_src, re.S):
            safe_helpers.add(h.name)
    for fn in _functions(ctx.tree):
        tainted = _raw_tainted_params(fn)
        aliases: set[str] = set()
        src = ast.get_source_segment(full_src, fn) or ""
        safe = bool(re.search(r"\.resolve\(\).*is_relative_to|commonpath|secure_filename|basename", src, re.S))
        for _ in range(3):
            for n in ast.walk(fn):
                if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
                    continue
                val = n.value
                targets = [t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)]
                if not targets:
                    continue
                allowlisted = isinstance(val, ast.Subscript) and isinstance(val.value, ast.Name) and val.value.id in allowlists
                helper_guarded = isinstance(val, ast.Call) and _call_name(val).split(".")[-1] in safe_helpers
                assignment_tainted = tainted - _fullmatch_guarded_vars(fn, n)
                uuid_gen = _is_uuid_generated_name(val, assignment_tainted)
                val_tainted = _expr_tainted(val, assignment_tainted, _PATH_SAN) or (
                    isinstance(val, ast.Call) and _call_name(val).endswith("join") and _expr_tainted(val, assignment_tainted)
                )
                if allowlisted or helper_guarded or uuid_gen or not val_tainted:
                    tainted.difference_update(targets)
                    aliases.difference_update(targets)
                else:
                    tainted.update(targets)
                    aliases.update(targets)
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call):
                continue
            name = _call_name(n)
            short = name.split(".")[-1]
            if short in _PATH_METHOD_SINKS and isinstance(n.func, ast.Attribute):
                arg = n.func.value
            elif short in _PATH_ARG_SINKS and n.args:
                arg = n.args[-1] if name.endswith(("copy", "copyfile", "move", "rename")) else n.args[0]
            else:
                continue
            sink_tainted = tainted - _fullmatch_guarded_vars(fn, n)
            if safe or not (_expr_tainted(arg, sink_tainted, ("basename", "secure_filename", ".name")) or bool(names_in(arg) & aliases & sink_tainted)):
                continue
            if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Div) and not _expr_tainted(arg.right, tainted, ("basename", "secure_filename", ".name")):
                continue
            _emit(ctx,"SEC-010","HIGH",f"경로 조작 의심 — 사용자 입력이 파일 경로에 들어갑니다 ({fn.name})",n.lineno,"입력 파일명이 기준 폴더 밖의 파일을 가리킬 수 있습니다.")


def _rule_xss(ctx: Any) -> None:
    for fn in _functions(ctx.tree):
        tainted=_tainted_params(fn)
        html_route=any("HTMLResponse" in _text(d) for d in fn.decorator_list)
        for n in ast.walk(fn):
            if not isinstance(n,ast.Call): continue
            name=_call_name(n)
            hit = name.endswith(("HTMLResponse", "Markup", "Template")) and any(_expr_tainted(a,tainted,("html.escape","markupsafe.escape","escape","quote")) for a in n.args)
            hit |= name.endswith("Response") and any(k.arg=="media_type" and isinstance(k.value,ast.Constant) and "html" in str(k.value.value) for k in n.keywords) and bool(n.args) and _expr_tainted(n.args[0],tainted)
            if hit: _emit(ctx,"SEC-011","HIGH",f"XSS 의심 — 사용자 입력이 HTML에 포함됩니다 ({fn.name})",n.lineno,"브라우저가 삽입된 입력을 HTML로 해석할 수 있습니다.")
        if html_route:
            for n in ast.walk(fn):
                if isinstance(n,ast.Return) and n.value and _expr_tainted(n.value,tainted): _emit(ctx,"SEC-011","HIGH",f"XSS 의심 — 사용자 입력이 HTML에 포함됩니다 ({fn.name})",n.lineno,"브라우저가 삽입된 입력을 HTML로 해석할 수 있습니다.")


def _rule_upload(ctx: Any) -> None:
    for fn in _functions(ctx.tree):
        args=[*fn.args.args,*fn.args.kwonlyargs]
        uploads={a.arg for a in args if "UploadFile" in _text(a.annotation)}
        if not uploads: continue
        src=ast.get_source_segment("\n".join(ctx.lines),fn) or ""
        if not re.search(r"\.write\(|\.save\(|open\([^\n]*['\"]wb|copyfileobj",src): continue
        ext=bool(re.search(r"suffix|splitext|endswith",src) or (".filename" in src and re.search(r"\bin\b|==",src)))
        size=bool(re.search(r"\.read\([^)]*\+\s*1|len\([^)]*\)\s*>|status_code\s*=\s*413|\.size\s*>",src))
        magic=bool(re.search(r"startswith\(\s*(?:b|[A-Z_]\w*)|\[:\s*\w+\]\s*==\s*b|imghdr|filetype|magic\.from|Image\.open",src))
        miss=[label for label,ok in (("확장자",ext),("크기",size),("매직넘버",magic)) if not ok]
        if miss:
            sev={3:"HIGH",2:"MEDIUM",1:"LOW"}[len(miss)]
            _emit(ctx,"SEC-012",sev,f"업로드 검증 누락 의심 — {'·'.join(miss)} ({fn.name})",fn.lineno,"업로드 파일의 형식과 크기를 확인하지 않고 저장합니다.")


def _rule_command(ctx: Any) -> None:
    constants={t.id for n in ctx.tree.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str) for t in n.targets if isinstance(t,ast.Name)}
    for fn in _functions(ctx.tree):
        tainted=_tainted_params(fn)
        for n in ast.walk(fn):
            if not isinstance(n,ast.Call): continue
            name=_call_name(n); short=name.split(".")[-1]
            shell=any(k.arg=="shell" and _text(k.value)=="True" for k in n.keywords)
            sink=short in ("system","popen","getoutput","getstatusoutput") or (short in ("run","call","check_call","check_output","Popen") and shell)
            if not sink or not n.args: continue
            arg=n.args[0]
            if isinstance(arg,ast.List): continue
            if (isinstance(arg,ast.Constant) and isinstance(arg.value,str)) or (isinstance(arg,ast.Name) and arg.id in constants): continue
            if _fully_sanitized(arg,tainted,"shlex.quote"): continue
            if _expr_tainted(arg,tainted,("shlex.quote",)):
                _emit(ctx,"SEC-013","CRITICAL",f"OS 명령어 삽입 의심 — 입력이 명령에 포함됩니다 ({fn.name})",n.lineno,"입력 문자열이 셸 명령의 일부로 실행될 수 있습니다.")
            elif not isinstance(arg,ast.Constant):
                _emit(ctx,"SEC-013","HIGH",f"OS 명령어 삽입 의심 — 동적 명령을 셸로 실행합니다 ({fn.name})",n.lineno,"동적으로 만든 셸 명령은 안전성을 확인하기 어렵습니다.")


def _rule_auth(root: Path, proj: dict[str,Any], add: Callable[...,Any]) -> None:
    try:
        import auth_matrix
        matrix=auth_matrix.analyze_auth_matrix(root).get("endpoints",[])
    except Exception: return
    for ep in matrix:
        path=ep.get("full_path",""); method=ep.get("method",""); fn=ep.get("func_name","")
        if method in ("GET","PUT","PATCH","DELETE") and "{" in path and (ep.get("level")=="AUTH_REQUIRED" or 401 in ep.get("error_codes",[])) and not ep.get("has_owner_guard") and not ep.get("role_deps"):
            add("SEC-014","HIGH","SECURITY",f'부적절한 인가 의심 — 로그인만 확인하고 "내 것인지"는 확인하지 않습니다 ({fn})',ep["file"],ep["line"],f"def {fn}","인증만으로는 사용자가 요청한 자료의 소유권이 보장되지 않습니다.",FIX_EXAMPLES["SEC-014"],what=WHAT["SEC-014"])
    for rel,tree,lines in _parse_project(root,proj):
        for fn in _functions(tree):
            src=ast.get_source_segment("\n".join(lines),fn) or ""
            if not re.search(r"(?:owner_id|user_id|author_id|created_by|member_id|borrower_id)\s*(?:!=|==)\s*\w+\.id|\w+\.id\s*(?:!=|==)\s*(?:\w+\.)?(?:owner_id|user_id)",src): continue
            for n in ast.walk(fn):
                if isinstance(n,ast.Raise) and "403" in _text(n): _emit(SimpleNamespace(rel=rel,tree=tree,lines=lines,add_finding=add),"SEC-014","LOW",f"403보다 404가 안전합니다 — 남의 자료가 있는 사실이 드러납니다 ({fn.name})",n.lineno,"403 응답은 자료의 존재 여부를 노출할 수 있습니다.")


def _parse_project(root: Path, proj: dict[str,Any]):
    for f in proj.get("files",[])[:5000]:
        rel=f["path"]
        if _test_file(rel): continue
        p=root/rel
        try:
            if not p.is_file() or p.stat().st_size>1_000_000 or not codemap._inside_root(p,root.resolve()): continue
            lines=p.read_text(encoding="utf-8",errors="replace").splitlines()
            yield rel,ast.parse("\n".join(lines),filename=rel),lines
        except Exception: continue


def _rule_password(ctx: Any) -> None:
    for n in ast.walk(ctx.tree):
        if isinstance(n,ast.Call) and _call_name(n).lower().endswith("cryptcontext") and re.search(r"plaintext|md5_crypt|des_crypt",_text(n),re.I):
            _emit(ctx,"SEC-015","HIGH","약한 비밀번호 해시 방식 의심",n.lineno,"평문 또는 빠른 해시 방식은 비밀번호를 추측하기 쉽습니다.")
    for fn in _functions(ctx.tree):
        for n in ast.walk(fn):
            if isinstance(n,ast.Call):
                name=_call_name(n).lower()
                if re.search(r"hashlib\.(md5|sha1|sha256|sha512)$",name) and n.args and re.search(r"password|passwd|pwd",_text(n.args[0]),re.I):
                    alg=name.rsplit(".",1)[-1]; sev="MEDIUM" if alg in ("sha256","sha512") else "HIGH"
                    _emit(ctx,"SEC-015",sev,f"비밀번호 약한 해시 의심 — {alg} 사용 ({fn.name})",n.lineno,"빠른 해시는 대량 대입으로 원래 비밀번호를 찾기 쉽습니다.")
                if name.endswith("cryptcontext") and "plaintext" in _text(n): _emit(ctx,"SEC-015","HIGH",f"평문 비밀번호 처리 의심 ({fn.name})",n.lineno,"비밀번호가 해시되지 않거나 약한 방식으로 처리될 수 있습니다.")
                for kw in n.keywords:
                    if kw.arg and "password" in kw.arg.lower() and isinstance(kw.value,ast.Attribute) and kw.value.attr.lower() in ("password","passwd","pwd") and not re.search(r"hash|pbkdf|bcrypt|argon|scrypt",_text(kw.value),re.I):
                        _emit(ctx,"SEC-015","HIGH",f"비밀번호 평문 저장 의심 ({fn.name})",n.lineno,"평문 비밀번호가 데이터베이스에 저장됩니다.")
            if isinstance(n,ast.Compare) and (".password" in _text(n) or ".passwd" in _text(n)) and any(isinstance(o,(ast.Eq,ast.NotEq)) for o in n.ops):
                _emit(ctx,"SEC-015","HIGH",f"비밀번호 직접 비교 의심 ({fn.name})",n.lineno,"평문 또는 빠른 비교는 비밀번호 저장 방식을 노출합니다.")
    for cls in (n for n in ctx.tree.body if isinstance(n,ast.ClassDef) and any(_text(b).split(".")[-1]=="Base" for b in n.bases)):
        for n in cls.body:
            if isinstance(n,(ast.Assign,ast.AnnAssign)) and re.search(r"\bpassword\b",_text(n.targets[0] if isinstance(n,ast.Assign) else n.target),re.I) and re.search(r"Column|mapped_column",_text(n.value),re.I):
                _emit(ctx,"SEC-015","LOW","비밀번호 컬럼 의심 — 해시 저장인지 확인하세요",n.lineno,"컬럼 이름만으로 평문 저장 여부를 확인할 수 없습니다.")


def _rule_login(ctx: Any) -> None:
    helper_names={n.name for n in _functions(ctx.tree) if re.search(r"limiter|rate_limit|ratelimit|throttle|login_guard|check_allowed|lockout|failed_attempts|too_many|slowapi|RateLimiter",n.name,re.I) or "429" in (ast.get_source_segment("\n".join(ctx.lines),n) or "")}
    for fn in _functions(ctx.tree):
        if not _is_route(fn): continue
        deco=" ".join(_text(d) for d in fn.decorator_list)
        path=next((_text(d.args[0]).strip("'\"") for d in fn.decorator_list if isinstance(d,ast.Call) and d.args and isinstance(d.args[0],ast.Constant)),"")
        if not re.search(r"login|signin|authenticate|token|oauth",path+fn.name,re.I): continue
        body=ast.get_source_segment("\n".join(ctx.lines),fn) or ""
        calls={_text(n.func).split(".")[-1] for n in ast.walk(fn) if isinstance(n,ast.Call)}
        if re.search(r"429|limiter|rate_limit|ratelimit|throttle|login_guard|check_allowed|lockout|failed_attempts|too_many|slowapi|RateLimiter",body+deco,re.I) or calls&helper_names: continue
        _emit(ctx,"SEC-016","MEDIUM",f"로그인 시도 제한 누락 의심 ({fn.name})",fn.lineno,"비밀번호를 무제한으로 대입할 수 있고 IP 제한도 프록시 설정에 따라 잘못 동작할 수 있습니다.")


def _rule_xff(ctx: Any) -> None:
    for fn in _functions(ctx.tree):
        lines=ast.get_source_segment("\n".join(ctx.lines),fn) or ""
        for n in ast.walk(fn):
            if not isinstance(n,ast.Call) or "x-forwarded-for" not in _text(n).lower(): continue
            tail="\n".join(lines.splitlines()[max(0,n.lineno-fn.lineno):])
            if re.search(r"(?:ip|addr|client|remote|host)\w*\s*=\s*[^\n]*x-forwarded-for",lines,re.I) and re.search(r"(?:limit|guard|check|block|ban|allow|throttle)\w*\s*\(",tail,re.I):
                _emit(ctx,"SEC-019","MEDIUM",f"X-Forwarded-For 신뢰 의심 ({fn.name})",n.lineno,"클라이언트가 전달한 헤더는 위조할 수 있습니다.")


def _rule_errors(ctx: Any) -> None:
    for n in ast.walk(ctx.tree):
        if isinstance(n,ast.Call):
            name=_call_name(n)
            if name.split(".")[-1]=="FastAPI" and any(k.arg=="debug" and _text(k.value)=="True" for k in n.keywords):
                _emit(ctx,"SEC-017","HIGH","디버그 모드 노출 의심",n.lineno,"디버그 응답은 내부 설정과 스택 정보를 노출할 수 있습니다.")
            if name.endswith(("breakpoint", "pdb.set_trace")):
                _emit(ctx,"SEC-017","MEDIUM","디버거 호출 노출 의심",n.lineno,"운영 환경에서 디버거가 멈춤점이나 대화형 접근을 노출할 수 있습니다.")
        if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
            route=" ".join(_text(d) for d in n.decorator_list).lower()
            body=ast.get_source_segment("\n".join(ctx.lines),n) or ""
            if "get" in route and re.search(r"debug|/env|config|settings|internal",route,re.I) and re.search(r"os\.environ|settings|config|getenv|secret|model_dump|\.dict\(",body,re.I):
                _emit(ctx,"SEC-017","HIGH","디버그/설정 정보를 돌려주는 엔드포인트 의심",n.lineno,"설정 응답에 시크릿이나 내부 정보를 포함할 수 있습니다.")
            if not any(isinstance(x,ast.ExceptHandler) for x in ast.walk(n)): continue
            for c in ast.walk(n):
                if isinstance(c,ast.Return) and c.value and re.search(r"str\(e\)|repr\(e\)|e\.args|traceback\.format",_text(c.value)):
                    severe="HIGH" if "traceback" in _text(c.value) else "MEDIUM"
                    _emit(ctx,"SEC-017",severe,f"오류 정보 노출 의심 ({n.name})",c.lineno,"예외 메시지에 내부 구현 정보가 포함될 수 있습니다.")
                if not isinstance(c,ast.Call) or not any(s in _call_name(c) for s in ("HTTPException","JSONResponse","Response")): continue
                rendered=_text(c)
                if "traceback.format_exc" in rendered or "traceback.format_exception" in rendered: _emit(ctx,"SEC-017","HIGH",f"오류 정보 노출 의심 — 스택트레이스를 응답합니다 ({n.name})",c.lineno,"스택트레이스에 파일 경로와 내부 구현이 포함됩니다.")
                elif re.search(r"str\(e\)|repr\(e\)|e\.args",rendered): _emit(ctx,"SEC-017","MEDIUM",f"오류 정보 노출 의심 ({n.name})",c.lineno,"예외 메시지에 내부 구현 정보가 포함될 수 있습니다.")


RULES=( _rule_secret,_rule_sql,_rule_path,_rule_xss,_rule_upload,_rule_command,_rule_password,_rule_login,_rule_xff,_rule_errors )


def _test_file(rel: str) -> bool:
    return audit_engine._is_test_or_tool_file(rel)


def run_rules(root: Path, proj: dict[str, Any], add_finding: Callable[..., Any]) -> None:
    root=root.resolve()
    parsed = list(_parse_project(root, proj))
    safe_by_module: dict[str, set[str]] = {}
    for rel, tree, lines in parsed:
        module = Path(rel).with_suffix("").as_posix().replace("/", ".")
        if module.endswith(".__init__"):
            module = module[:-9]
        src_all = "\n".join(lines)
        for h in _functions(tree):
            h_src = ast.get_source_segment(src_all, h) or ""
            if re.search(r"\.resolve\(\).*is_relative_to|commonpath", h_src, re.S) and any(isinstance(s, ast.Return) for s in ast.walk(h)):
                safe_by_module.setdefault(module, set()).add(h.name)
    for rel,tree,lines in parsed:
        parts = Path(rel).with_suffix("").parts
        package = parts if parts[-1] == "__init__" else parts[:-1]
        imported_helpers: set[str] = set()
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom):
                continue
            base = package[:max(0, len(package) - node.level + 1)] if node.level else ()
            module = ".".join((*base, *(node.module.split(".") if node.module else ())))
            candidates = [names for name, names in safe_by_module.items() if name == module or name.endswith("." + module)]
            for alias in node.names:
                if any(alias.name in names for names in candidates):
                    imported_helpers.add(alias.asname or alias.name)
        ctx=SimpleNamespace(rel=rel,tree=tree,lines=lines,add_finding=add_finding,safe_path_helpers=imported_helpers)
        for rule in RULES:
            try: rule(ctx)
            except Exception: continue
    try: _rule_auth(root,proj,add_finding)
    except Exception: pass
    try:
        for dirpath,dirnames,filenames in os.walk(root):
            dirnames[:]=[d for d in dirnames if d not in codemap.IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info") and not (Path(dirpath)/d).is_symlink() and codemap._inside_root(Path(dirpath)/d,root)]
            depth=len(Path(dirpath).relative_to(root).parts)
            if depth >= 3:
                dirnames[:] = []
            for filename in filenames:
                if not filename.endswith(".ini") or depth>3: continue
                path=Path(dirpath)/filename
                try:
                    if not path.is_file() or not codemap._inside_root(path,root) or path.stat().st_size>1_000_000: continue
                    rel_ini = path.resolve().relative_to(root).as_posix()
                    if _test_file(rel_ini) or Path(rel_ini).parts[0] == "tools": continue
                    ini_lines = path.read_text(encoding="utf-8",errors="replace").splitlines()
                except OSError:
                    continue
                for lineno,line in enumerate(ini_lines,1):
                    m=re.search(r"^\s*sqlalchemy\.url\s*=\s*([^\s:]+://[^:/\s]+:([^@\s]+)@\S*)",line,re.I)
                    if m and not re.search(r"%\(|\$\{",m.group(2)) and not audit_engine._is_placeholder_secret(m.group(1)):
                        add_finding("SEC-001","CRITICAL","SECURITY","DB 접속 주소에 비밀번호 직접 포함",rel_ini,lineno,line,"DB 접속 URI의 비밀번호가 설정 파일에 평문으로 포함되어 있습니다.",FIX_EXAMPLES["SEC-001"],what=WHAT["SEC-001"])
    except Exception: pass
