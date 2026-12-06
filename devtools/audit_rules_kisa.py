"""KISA형 보안 규칙을 AST로 검사해 audit 엔진에 전달합니다."""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import codemap


WHAT = {
    "SEC-001": "소스 코드나 설정 파일에 비밀 키가 직접 들어 있어 저장소를 읽는 사람이 악용할 수 있습니다.",
    "SEC-003": "SQL 문장 안에 사용자가 보낸 글자가 그대로 섞여 들어가는 상태입니다.",
    "SEC-010": "사용자가 보낸 이름으로 서버의 파일 경로를 만들면 `../`로 폴더 밖 파일(예: 설정 파일)을 열 수 있습니다.",
    "SEC-011": "사용자 입력이 HTML에 그대로 섞이면 브라우저가 입력 속 `<script>`를 실행합니다.",
    "SEC-012": "사용자가 올린 파일을 그대로 저장하면 서버에 실행 파일·거대한 파일이 쌓일 수 있습니다. content_type은 클라이언트가 위조할 수 있으므로 파일 내용도 확인해야 합니다.",
    "SEC-013": "사용자가 보낸 글자가 셸 명령 문장에 들어가면 `;`·`|`로 다른 명령을 이어 붙여 실행할 수 있습니다.",
    "SEC-014": "남의 번호(`/documents/2`)를 넣어도 내용이 나오는 문제(IDOR)입니다.",
    "SEC-015": "비밀번호를 빠른 해시나 평문으로 저장하면 유출된 데이터에서 원래 비밀번호를 알아내기 쉽습니다.",
    "SEC-016": "로그인 시도 제한이 없으면 비밀번호를 무한히 시도하는 무차별 대입이 가능합니다. IP 기준 제한에서 `request.client.host`는 프록시 뒤의 사용자를 구분하지 못할 수 있고, `X-Forwarded-For`는 위조될 수 있어 신뢰하는 프록시에서만 처리해야 합니다.",
    "SEC-017": "서버 내부 오류 문구·스택트레이스·설정값이 응답에 그대로 나가면 공격자가 DB 종류·파일 경로·키 이름을 알아냅니다.",
    "SEC-019": "클라이언트가 직접 보낸 `X-Forwarded-For` 값은 위조할 수 있으므로 요청 제한이나 접근 제어의 기준으로 그대로 믿으면 안 됩니다.",
}
FIX = {
    "SEC-001": "비밀 값은 환경변수에서 읽고 이미 노출된 값은 즉시 교체하세요.",
    "SEC-003": "`text(\"... WHERE title LIKE :q\"), {\"q\": value}`처럼 값을 바인딩하고 컬럼명은 허용 목록에서 고르세요.",
    "SEC-010": "경로를 `resolve()`한 뒤 기준 폴더에 `is_relative_to()`인지 확인하고, `startswith()`는 사용하지 마세요.",
    "SEC-011": "동적 HTML에는 `html.escape()`를 적용하거나 자동 이스케이프 템플릿을 사용하세요.",
    "SEC-012": "확장자 허용 목록, 크기 제한, 매직 넘버를 확인하고 서버가 저장 이름을 생성하세요.",
    "SEC-013": "셸을 끄고 명령과 인자를 리스트로 전달하며 입력은 형식 검증하세요.",
    "SEC-014": "조회 시 소유자 조건을 함께 적용하고 권한이 없으면 자료가 없는 것처럼 404를 반환하세요.",
    "SEC-015": "솔트가 포함된 Argon2, bcrypt 또는 PBKDF2 같은 느린 비밀번호 해시를 사용하세요.",
    "SEC-016": "이메일과 IP별 실패 횟수를 기록하고 초과 시 429와 Retry-After를 반환하세요. 프록시 헤더는 신뢰하는 프록시에서만 처리하세요.",
    "SEC-017": "응답에는 일반 오류 문구와 request_id만 넣고 상세 오류는 서버 로그에 남기세요.",
    "SEC-019": "신뢰하는 프록시가 설정한 주소만 사용하고 앱에서는 검증된 `request.client.host`를 기준으로 삼으세요.",
}
FIX_EXAMPLES = {
    "SEC-001": FIX["SEC-001"] + '\nSECRET_KEY = os.environ["SECRET_KEY"]',
    "SEC-003": '바인딩으로 값을 전달하고, 정렬 컬럼은 허용 목록에서 고르세요.\nstmt = text("SELECT * FROM items WHERE title = :q")\ndb.execute(stmt, {"q": value})',
    "SEC-010": '기준 폴더 밖으로 나가는 경로를 거부하세요.\npath = (BASE / name).resolve()\nif not path.is_relative_to(BASE.resolve()): raise HTTPException(404)',
    "SEC-011": 'HTML에 넣기 전 사용자 입력을 이스케이프하세요.\nreturn HTMLResponse(html.escape(name))',
    "SEC-012": '확장자·크기·파일 시그니처를 확인하고 서버가 저장 이름을 정하세요.\nif len(data) > MAX_SIZE: raise HTTPException(413)\nif not data.startswith(b"FAKE-PNG-SIGNATURE"): raise HTTPException(400)',
    "SEC-013": '셸 문자열을 만들지 말고 명령과 인자를 분리해 전달하세요.\nsubprocess.run(["ping", "-c", "1", host], check=True)',
    "SEC-014": '조회 조건에 소유자를 포함하고, 결과가 없으면 404를 반환하세요.\ndoc = db.query(Document).filter_by(id=doc_id, owner_id=user.id).first()\nif doc is None: raise HTTPException(404)',
    "SEC-015": '사용자별 임의 솔트를 만들어 느린 비밀번호 해시와 함께 저장하세요.\ndigest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)',
    "SEC-016": '시도 횟수를 제한하고 초과하면 재시도 대기 시간을 응답하세요.\nif attempts >= 5: raise HTTPException(429, headers={"Retry-After": "60"})',
    "SEC-017": '응답에는 일반 문구만 보내고 상세 오류는 로그에 남기세요.\nreturn {"message": "요청을 처리하지 못했습니다.", "request_id": request_id}',
    "SEC-019": '클라이언트가 보낸 헤더 대신 신뢰된 요청 정보를 사용하세요.\nclient_ip = request.client.host',
}


def names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _text(node: ast.AST | None) -> str:
    return codemap.safe_unparse(node)


def _tainted_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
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
        for n in ast.walk(fn):
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                value = n.value
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                if isinstance(value, (ast.JoinedStr, ast.BinOp, ast.Call)) and any(isinstance(t, ast.Name) for t in targets):
                    dynamic_vars.update(t.id for t in targets if isinstance(t, ast.Name))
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
            if isinstance(item,ast.AnnAssign) and isinstance(item.target,ast.Name) and re.search(r"password|passwd|pwd|secret|api_?key|jwt_?secret|private_?key|access_?key|client_?secret",item.target.id,re.I) and isinstance(item.value,ast.Constant) and isinstance(item.value.value,str) and item.value.value.strip() and len(item.value.value.strip())>=4 and item.value.value.strip().lower() not in ("none","null","true","false","changeme_example","[masked]") and not item.value.value.strip().lower().startswith(("your_","example")):
                _emit(ctx,"SEC-001","CRITICAL",f"민감 시크릿 하드코딩 ({item.target.id})",item.lineno,"설정 클래스의 기본 시크릿이 소스에 포함되어 유출될 수 있습니다.",fix=FIX_EXAMPLES["SEC-001"])


def _rule_path(ctx: Any) -> None:
    allowlists={n.targets[0].id for n in ctx.tree.body if isinstance(n,ast.Assign) and isinstance(n.value,ast.Dict) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)}
    for fn in _functions(ctx.tree):
        tainted = _tainted_params(fn)
        aliases: set[str] = set()
        src = ast.get_source_segment("\n".join(ctx.lines), fn) or ""
        safe = bool(re.search(r"\.resolve\(\).*is_relative_to|commonpath|secure_filename|basename", src, re.S))
        for n in ast.walk(fn):
            if isinstance(n, (ast.Assign, ast.AnnAssign)):
                val=n.value; targets=n.targets if isinstance(n, ast.Assign) else [n.target]
                allowlisted=isinstance(val,ast.Subscript) and isinstance(val.value,ast.Name) and val.value.id in allowlists
                if not allowlisted and (_expr_tainted(val, tainted, ("basename", "secure_filename", ".name", "int", "float", "bool", "len", "uuid.UUID")) or (isinstance(val, ast.Call) and _call_name(val).endswith("join") and _expr_tainted(val, tainted))):
                    aliases.update(t.id for t in targets if isinstance(t, ast.Name))
            if isinstance(n, ast.Call):
                name=_call_name(n)
                sink = name.split(".")[-1] in {"FileResponse", "open", "read_text", "read_bytes", "write_text", "write_bytes", "unlink", "send_file", "remove", "rename", "copy", "copyfile", "move"}
                if not sink or not n.args: continue
                arg=n.args[-1] if name.endswith(("copy", "copyfile", "move", "rename")) else n.args[0]
                if safe or not (_expr_tainted(arg, tainted,("basename","secure_filename",".name")) or bool(names_in(arg)&aliases)): continue
                if isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Div) and not _expr_tainted(arg.right, tainted): continue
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
        except (SyntaxError,OSError,ValueError): continue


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
    parts=Path(rel).parts
    name=Path(rel).name
    return any(p in ("tests","test") for p in parts) or name.startswith("test_") or name.endswith("_test.py") or name=="conftest.py"


def run_rules(root: Path, proj: dict[str, Any], add_finding: Callable[..., Any]) -> None:
    root=root.resolve()
    for rel,tree,lines in _parse_project(root,proj):
        ctx=SimpleNamespace(rel=rel,tree=tree,lines=lines,add_finding=add_finding)
        for rule in RULES:
            try: rule(ctx)
            except Exception: continue
    try: _rule_auth(root,proj,add_finding)
    except Exception: pass
    try:
        for dirpath,dirnames,filenames in os.walk(root):
            dirnames[:]=[d for d in dirnames if d not in codemap.IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info") and not (Path(dirpath)/d).is_symlink() and codemap._inside_root(Path(dirpath)/d,root)]
            depth=len(Path(dirpath).relative_to(root).parts)
            for filename in filenames:
                if filename!="alembic.ini" or depth>3: continue
                path=Path(dirpath)/filename
                if not codemap._inside_root(path,root) or path.stat().st_size>1_000_000: continue
                for lineno,line in enumerate(path.read_text(encoding="utf-8",errors="replace").splitlines(),1):
                    m=re.search(r"^\s*sqlalchemy\.url\s*=\s*[^\s:]+://[^:/\s]+:([^@\s]+)@",line,re.I)
                    if m and not re.search(r"%\(|\$\{",m.group(1)):
                        add_finding("SEC-001","CRITICAL","SECURITY","DB 접속 주소에 비밀번호 직접 포함","alembic.ini",lineno,line,"DB 접속 URI의 비밀번호가 설정 파일에 평문으로 포함되어 있습니다.",FIX_EXAMPLES["SEC-001"],what=WHAT["SEC-001"])
    except Exception: pass
