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


def _emit(ctx: Any, rid: str, severity: str, title: str, line: int, risk: str, func: str | None = None):
    ctx.add_finding(rid, severity, "SECURITY", title, ctx.rel, line, ctx.lines[line - 1] if 0 < line <= len(ctx.lines) else "", risk, FIX[rid], what=WHAT[rid])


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
                _emit(ctx, "SEC-003", "CRITICAL", "SQL 삽입 의심 — 문자열을 직접 결합합니다", n.lineno, "사용자 입력이 SQL 구조를 바꿀 수 있습니다.")
            elif name in ("execute", "text", "raw", "exec_driver_sql") and isinstance(arg, ast.Name) and arg.id in dynamic_vars:
                _emit(ctx, "SEC-003", "HIGH", f"SQL 삽입 의심 — 문자열로 만든 SQL을 변수로 넘깁니다 ({fn.name})", n.lineno, "문자열로 조립한 SQL은 입력값에 따라 쿼리 구조가 바뀔 수 있습니다.")
            elif name == "text" and _expr_tainted(arg, tainted):
                if not (isinstance(arg, ast.JoinedStr) and _is_allowlisted_fstring(arg, allowed, constants, literals)):
                    _emit(ctx, "SEC-003", "HIGH", "SQL 삽입 의심 — 입력값을 text()에 그대로 넘깁니다", n.lineno, "사용자 입력이 SQL 구문으로 해석될 수 있습니다.")


def _is_allowlisted_fstring(node: ast.JoinedStr, allowed: set[str], constants: set[str], literals: set[str]) -> bool:
    fields=[x.value for x in node.values if isinstance(x,ast.FormattedValue)]
    return bool(fields) and all((isinstance(v,ast.Subscript) and isinstance(v.value,ast.Name) and v.value.id in allowed) or (isinstance(v,ast.Name) and v.id in constants|literals) for v in fields)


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


def _test_file(rel: str) -> bool:
    parts=Path(rel).parts
    name=Path(rel).name
    return any(p in ("tests","test") for p in parts) or name.startswith("test_") or name.endswith("_test.py") or name=="conftest.py"


def run_rules(root: Path, proj: dict[str, Any], add_finding: Callable[..., Any]) -> None:
    root=root.resolve()
    for rel,tree,lines in _parse_project(root,proj):
        ctx=SimpleNamespace(rel=rel,tree=tree,lines=lines,add_finding=add_finding)
        try: _rule_sql(ctx)
        except Exception: continue
