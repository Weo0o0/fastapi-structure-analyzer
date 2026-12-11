#!/usr/bin/env python3
"""
devtools/audit_engine.py — 백엔드 보안·설계 자동 진단기(①) + N+1 쿼리·트랜잭션 함정 감지기(④)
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
import rule_catalog

codemap.IGNORE_DIRS.add("devtools")

SEVERITY_WEIGHT = {"CRITICAL": 20, "HIGH": 12, "MEDIUM": 6, "LOW": 2}
SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}

GRADE_BANDS = (
    {"grade": "A", "min": 90, "max": 100},
    {"grade": "B", "min": 75, "max": 89},
    {"grade": "C", "min": 55, "max": 74},
    {"grade": "D", "min": 0, "max": 54},
)

RULE_ERROR_IDS = {
    "_rule_secret": "SEC-001",
    "_rule_sql": "SEC-003",
    "_rule_path": "SEC-010",
    "_rule_xss": "SEC-011",
    "_rule_upload": "SEC-012",
    "_rule_command": "SEC-013",
    "_rule_auth": "SEC-014",
    "_rule_password": "SEC-015",
    "_rule_login": "SEC-016",
    "_rule_xff": "SEC-019",
    "_rule_errors": "SEC-017",
}


def grade_for(score: int) -> str:
    for band in GRADE_BANDS:
        if score >= band["min"]:
            return band["grade"]
    return GRADE_BANDS[-1]["grade"]


_RULE_ABS_PATH = re.compile(
    r"""(['"])(?:[A-Za-z]:[\\/]|/)(?:(?!\1).)*\1|(?<![\w.\\/-])(?:[A-Za-z]:[\\/]|/)[^\s'"]+"""
)


def _format_rule_error(exc: BaseException) -> str:
    first = str(exc).splitlines()[0] if str(exc) else ""
    first = _RULE_ABS_PATH.sub(lambda m: f"{m.group(1)}<경로>{m.group(1)}" if m.group(1) else "<경로>", first)
    return f"{type(exc).__name__}: {first}"[:160]


def _merge_rule_errors(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for item in raw:
        rule = RULE_ERROR_IDS.get(item.get("rule"), item.get("rule"))
        stage = item.get("stage", "")
        key = (rule, stage)
        entry = merged.get(key)
        if entry is None:
            if len(merged) >= 30:
                continue
            entry = {"rule": rule, "stage": stage, "count": 0, "first_file": "", "error": ""}
            merged[key] = entry
        entry["count"] += 1
        if not entry["first_file"] and item.get("file"):
            entry["first_file"] = item["file"]
        if not entry["error"] and item.get("error"):
            entry["error"] = str(item["error"])[:160]
    return list(merged.values())

RULE_META = rule_catalog.AUDIT_RULE_META
KISA_ITEM = rule_catalog.KISA_ITEM

SECRET_VAR_RE = re.compile(r"(?:password|passwd|pwd|secret|api_?key|jwt_?secret|private_?key|access_?key|client_?secret)", re.I)
CLOUD_KEY_RE = re.compile(r"(?:AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN (?:RSA |EC |PGP )?PRIVATE KEY-----)")
DB_CRED_URI_RE = re.compile(r"(?:postgres(?:ql)?|mysql|mariadb|redis|mongodb(?:\+srv)?)://[^:\s/@]+:[^@\s]+@", re.I)
LOG_SENSITIVE_RE = re.compile(r"(?:password|passwd|token|secret|authorization|api_?key)", re.I)


def _u(node: ast.AST | None) -> str:
    return codemap.safe_unparse(node)


def _mask_secret_literals(snippet: str) -> str:
    # shortcut: 모든 긴 문자열 리터럴을 가리며, 구분이 필요해지면 규칙별 마스킹으로 바꿉니다.
    return re.sub(r"(['\"])(?:\\.|(?!\1).){4,}?\1", lambda m: m.group(1) + "[MASKED]" + m.group(1), snippet)


LIST_TYPE_RE = re.compile(r"^(?:typing\.)?(?:list|List|Sequence|Iterable|set|Set|tuple|Tuple|Page)\[")


def _looks_like_collection(ep: dict[str, Any], lines: list[str]) -> bool:
    """목록(컬렉션)을 돌려주는 GET인지 판단합니다.

    1) response_model / 반환 타입이 list[...] 같은 목록 타입이면 목록 API
    2) 타입 정보가 없으면 함수 본문에서 `.all()` 조회나 리스트를 return 하는지 확인
    /debug, /me 처럼 값 하나만 돌려주는 API는 페이지네이션 대상이 아닙니다.
    """
    resp = (ep.get("response") or "").strip()
    if LIST_TYPE_RE.match(resp):
        return True
    if resp not in ("", "JSON 응답", "dict", "Any"):
        return False  # 단건 스키마(BookOut 등)를 명시한 경우
    src = "\n".join(lines)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == ep["func_name"] and node.lineno == ep["line"]:
            body = ast.unparse(node)
            if re.search(r"\.all\(\)|\.scalars\(", body):
                return True
            for r in ast.walk(node):
                if isinstance(r, ast.Return) and isinstance(r.value, (ast.List, ast.ListComp)):
                    return True
            return False
    return False


def _is_dynamic_sql_arg(node: ast.AST) -> bool:
    """f-string, +, %, .format() 등 문자열 결합 SQL 여부 판별"""
    if isinstance(node, ast.JoinedStr):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return True
    return False


def _safe_sql_interpolation(node: ast.AST, tree: ast.Module) -> bool:
    if not isinstance(node, ast.JoinedStr):
        return False
    constants: set[str] = set()
    allowlists: set[str] = set()
    literals: set[str] = set()
    for item in tree.body:
        if isinstance(item, (ast.Assign, ast.AnnAssign)):
            value = item.value
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    if target.id.isupper() and isinstance(value, ast.Constant) and isinstance(value.value, str):
                        constants.add(target.id)
                    if isinstance(value, ast.Dict):
                        allowlists.add(target.id)
        for sub in ast.walk(item):
            if isinstance(sub, ast.arg) and "Literal[" in codemap.safe_unparse(sub.annotation):
                literals.add(sub.arg)
    fields = [x.value for x in node.values if isinstance(x, ast.FormattedValue)]
    return bool(fields) and all(
        (isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id in allowlists)
        or (isinstance(v, ast.Name) and v.id in constants | literals)
        for v in fields
    )


def _is_static_string(node: ast.AST, tree: ast.Module) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.Name):
        return any(
            isinstance(item, ast.Assign)
            and isinstance(item.value, ast.Constant)
            and isinstance(item.value.value, str)
            and item.value.value
            and any(isinstance(target, ast.Name) and target.id == node.id for target in item.targets)
            for item in tree.body
        )
    return False


_PLACEHOLDER_DB_URL_RE = re.compile(r"(?:^|://)user:pass@localhost(?::\d+)?(?:/\S*)?$", re.I)


def _is_test_or_tool_file(rel: str) -> bool:
    parts = Path(rel).parts
    name = Path(rel).name
    return (
        any(p in ("tests", "test") for p in parts)
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _is_placeholder_secret(val: str) -> bool:
    low = val.strip().lower()
    return (
        len(low) < 4
        or low in ("", "none", "null", "true", "false", "changeme_example", "[masked]")
        or low.startswith("your_")
        or low.startswith("example")
        or bool(_PLACEHOLDER_DB_URL_RE.search(low))
    )


def _is_204_endpoint(ep: dict[str, Any], tree: ast.Module | None) -> bool:
    if tree is None:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == ep["func_name"] and node.lineno == ep["line"]:
            for deco in node.decorator_list:
                if not isinstance(deco, ast.Call):
                    continue
                for kw in deco.keywords:
                    if kw.arg != "status_code":
                        continue
                    if isinstance(kw.value, ast.Constant) and kw.value.value == 204:
                        return True
                    if re.search(r"(?:^|\.)(?:HTTP_204_NO_CONTENT|NO_CONTENT)$", _u(kw.value)):
                        return True
            return False
    return False


def _has_committing_caller(
    target: tuple[str, str],
    callers_of: dict[tuple[str, str], set[tuple[str, str]]],
    funcs_with_commit: set[tuple[str, str]],
) -> bool:
    visited: set[tuple[str, str]] = {target}
    frontier = list(callers_of.get(target, ()))
    for _ in range(6):
        if not frontier:
            return False
        next_frontier: list[tuple[str, str]] = []
        for caller in frontier:
            if caller in visited:
                continue
            visited.add(caller)
            if caller in funcs_with_commit:
                return True
            next_frontier.extend(callers_of.get(caller, ()))
        frontier = next_frontier
    return False


def run_audit(root: Path) -> dict[str, Any]:
    proj = codemap.scan_project(root)
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()
    raw_rule_errors: list[dict[str, Any]] = []

    model_names = {m["name"] for m in proj["models"]}
    models_with_rel = {m["name"] for m in proj["models"] if m["relationships"]}
    func_cache: dict[str, list[tuple[int, int, str]]] = {}

    def add_finding(
        rule_id: str,
        severity: str,
        category: str,
        title: str,
        file_path: str,
        line: int,
        snippet: str,
        risk: str,
        fix: str,
        *,
        what: str = "",
    ):
        key = (rule_id, file_path, line)
        if key in seen:
            return
        seen.add(key)
        if file_path not in func_cache:
            func_cache[file_path] = []
            source_path = root / file_path
            try:
                if source_path.is_file() and source_path.stat().st_size <= 1_000_000:
                    source_tree = ast.parse(source_path.read_text(encoding="utf-8", errors="replace"), filename=file_path)
                    func_cache[file_path] = [
                        (n.lineno, getattr(n, "end_lineno", n.lineno), n.name)
                        for n in ast.walk(source_tree)
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    ]
            except (SyntaxError, OSError):
                pass
        meta = RULE_META.get(rule_id, {"lesson": None, "verdict": "suspected"})
        safe_snippet = codemap.mask_code_secrets(snippet.strip())[:120]
        if rule_id in ("SEC-001", "SEC-002"):
            safe_snippet = _mask_secret_literals(safe_snippet)
        findings.append({
            "id": rule_id,
            "severity": severity,  # CRITICAL | HIGH | MEDIUM | LOW
            "category": category,  # SECURITY | DESIGN | PERF_DB
            "title": title,
            "file": file_path,
            "line": line,
            "snippet": safe_snippet,
            "risk": risk,
            "fix": fix,
            "what": what,
            "lesson": meta["lesson"],
            "verdict": meta["verdict"],
            "caveat": rule_catalog.get_caveat(rule_id),
            "func": next((name for start, end, name in sorted(func_cache[file_path], key=lambda f: f[1] - f[0]) if start <= line <= end), ""),
        })

    # ------------------------------------------------------------------
    # A. 프로젝트 루트 .env / .gitignore 노출 점검
    # ------------------------------------------------------------------
    env_file = root / ".env"
    gitignore_file = root / ".gitignore"
    if env_file.is_file():
        gi_text = gitignore_file.read_text(encoding="utf-8", errors="replace") if gitignore_file.is_file() else ""
        if ".env" not in gi_text.splitlines() and not re.search(r"(?m)^\.env\b", gi_text):
            add_finding(
                "SEC-008", "HIGH", "SECURITY",
                ".env 파일이 .gitignore에 등록되지 않았습니다",
                ".env", 1, ".env (환경변수 파일 존재)",
                "실수로 `git add .`를 실행하면 DB 비밀번호·시크릿 키가 Git 저장소에 그대로 올라갑니다.",
                ".gitignore 파일에 `.env` 한 줄을 추가하고, 팀 공유용은 값 없이 키 이름만 적은 `.env.example`을 두세요.",
            )

    # ------------------------------------------------------------------
    # B. 파이썬 파일별 AST 정밀 진단
    # ------------------------------------------------------------------
    parsed_files: list[tuple[str, ast.Module, list[str]]] = []
    parsed_trees: dict[str, ast.Module] = {}
    for finfo in proj["files"]:
        rel = finfo["path"]
        fp = root / rel
        if not fp.is_file():
            continue
        raw = fp.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()
        skip_sec001 = _is_test_or_tool_file(rel) or Path(rel).parts[0] == "tools"

        # 1) 클라우드 키 / 개인키 / DB 비밀번호 포함 URI 스캔
        if not skip_sec001:
            for lineno, line_txt in enumerate(lines, start=1):
                stripped = line_txt.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if CLOUD_KEY_RE.search(stripped):
                    add_finding(
                        "SEC-001", "CRITICAL", "SECURITY",
                        "클라우드 인증키 또는 개인키 하드코딩 감지",
                        rel, lineno, stripped,
                        "소스코드에 포함된 키가 유출되면 공격자가 클라우드·서버 권한을 즉시 탈취할 수 있습니다.",
                        "키를 코드에서 삭제하고 환경변수(`os.environ['...']`)로 주입한 뒤 노출된 키는 즉시 재발급하세요.",
                    )
                elif DB_CRED_URI_RE.search(stripped):
                    url_m = re.search(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s'\"`]+", stripped)
                    if not (url_m and _is_placeholder_secret(url_m.group(0))):
                        add_finding(
                            "SEC-001", "CRITICAL", "SECURITY",
                            "DB 접속 주소에 비밀번호 직접 포함",
                            rel, lineno, stripped,
                            "DB 접속 URI에 평문 비밀번호가 코드에 박혀 있어 저장소 열람자 누구나 DB에 접근할 수 있습니다.",
                            "접속 주소 전체를 `.env`의 `DATABASE_URL`로 옮기고 코드에서는 환경변수로만 읽어오세요.",
                        )

        try:
            tree = ast.parse(raw, filename=rel)
        except SyntaxError:
            continue
        parsed_files.append((rel, tree, lines))
        parsed_trees[rel] = tree

    # 상위 서비스 호출자가 commit()하는지 확인하기 위한 프로젝트 AST 호출 그래프 (DB-003 오탐 방지)
    callers_of: dict[tuple[str, str], set[tuple[str, str]]] = {}
    funcs_with_commit: set[tuple[str, str]] = set()
    try:
        import testmap_engine
        prod_mods = {rel: testmap_engine._Mod(rel, tree) for rel, tree, _ in parsed_files if not _is_test_or_tool_file(rel)}
        call_analyzer = testmap_engine._Analyzer(prod_mods)
        for rel, mod in prod_mods.items():
            for qual, (fn_node, _) in mod.funcs.items():
                if "." in qual:
                    continue
                if any(
                    isinstance(s, ast.Call) and isinstance(s.func, ast.Attribute) and s.func.attr == "commit"
                    for s in ast.walk(fn_node)
                ):
                    funcs_with_commit.add((rel, qual))
                for call in (c for c in ast.walk(fn_node) if isinstance(c, ast.Call)):
                    callee = call_analyzer._callee(mod, call.func)
                    if callee and callee != (rel, qual):
                        callers_of.setdefault(callee, set()).add((rel, qual))
    except Exception as exc:
        raw_rule_errors.append({"rule": "DB-003", "stage": "engine", "file": "", "error": _format_rule_error(exc)})

    for rel, tree, lines in parsed_files:
        skip_sec001 = _is_test_or_tool_file(rel) or Path(rel).parts[0] == "tools"
        skip_test = _is_test_or_tool_file(rel)

        # 2) AST 노드 스캔 (시크릿, 안전하지 않은 기본값, SQLi, 위험 함수, CORS, 로깅)
        for node in ast.walk(tree):
            # 2-1) 변수에 시크릿 문자열 직접 대입
            if not skip_sec001 and isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                for t in node.targets:
                    if isinstance(t, ast.Name) and SECRET_VAR_RE.search(t.id):
                        if not _is_placeholder_secret(node.value.value):
                            add_finding(
                                "SEC-001", "CRITICAL", "SECURITY",
                                f"민감 시크릿 하드코딩 ({t.id})",
                                rel, node.lineno, lines[node.lineno - 1],
                                "비밀번호·토큰 비밀키가 코드에 직접 적혀 있으면 인증 위조나 계정 탈취로 직결됩니다.",
                                f"{t.id} = os.environ['{t.id.upper()}']  # 누락 시 즉시 실패(Fail-Fast)하도록 환경변수만 사용",
                            )

            # 2-2) os.getenv("JWT_SECRET", "weak_default") 안전하지 않은 Fallback
            if isinstance(node, ast.Call) and not skip_test:
                cname = _u(node.func)
                if cname in ("os.getenv", "os.environ.get", "getenv") and len(node.args) >= 2:
                    key_arg = node.args[0]
                    def_arg = node.args[1]
                    if (
                        isinstance(key_arg, ast.Constant)
                        and isinstance(key_arg.value, str)
                        and SECRET_VAR_RE.search(key_arg.value)
                        and isinstance(def_arg, ast.Constant)
                        and isinstance(def_arg.value, str)
                        and def_arg.value.strip()
                    ):
                        add_finding(
                            "SEC-002", "CRITICAL", "SECURITY",
                            f"시크릿 환경변수에 약한 기본값(Fallback) 지정 ({key_arg.value})",
                            rel, node.lineno, lines[node.lineno - 1],
                            "운영 서버에서 환경변수 설정을 깜빡해도 에러 없이 약한 기본 비밀번호로 켜져 인증이 무력화됩니다.",
                            f"기본값을 제거하고 `os.environ['{key_arg.value}']`로 읽어 미설정 시 서버 시작 단계에서 즉시 중단되게 하세요.",
                        )

                # 2-3) SQL Injection 의심 (execute / text / raw 에 문자열 결합)
                short_name = cname.split(".")[-1]
                if short_name in ("execute", "executemany", "text", "raw") and node.args:
                    if _is_dynamic_sql_arg(node.args[0]) and not _safe_sql_interpolation(node.args[0], tree):
                        add_finding(
                            "SEC-003", "CRITICAL", "SECURITY",
                            "문자열 결합 기반 SQL 쿼리 (SQL 인젝션 위험)",
                            rel, node.lineno, lines[node.lineno - 1],
                            "사용자 입력이 SQL 문장에 그대로 끼어들면 공격자가 DB 전체 데이터를 탈취하거나 삭제할 수 있습니다.",
                            "ORM 메서드(`.where(Book.id == book_id)`) 또는 파라미터 바인딩(`text('SELECT ... WHERE id=:id'), {'id': book_id}`)을 사용하세요.",
                            what="SQL 문장 안에 사용자가 보낸 글자가 그대로 섞여 들어가는 상태입니다.",
                        )

                # 2-4) 위험 실행 함수 (eval / exec / pickle.loads / shell=True)
                if cname in ("eval", "exec", "builtins.eval", "builtins.exec") or cname.endswith("pickle.loads"):
                    add_finding(
                        "SEC-004", "HIGH", "SECURITY",
                        f"임의 코드 실행 위험 함수 사용 ({cname})",
                        rel, node.lineno, lines[node.lineno - 1],
                        "외부 입력이 전달되면 공격자가 서버에서 원하는 파이썬·시스템 명령을 그대로 실행할 수 있습니다.",
                        "`eval`/`pickle` 대신 안전한 JSON 파서(`json.loads`)나 `ast.literal_eval`을 사용하세요.",
                    )
                if short_name in ("run", "Popen", "call", "check_output"):
                    for kw in node.keywords:
                        if kw.arg == "shell" and _u(kw.value) == "True":
                            if node.args and not _is_static_string(node.args[0], tree):
                                continue
                            add_finding(
                                "SEC-004", "HIGH", "SECURITY",
                                "subprocess(..., shell=True) 명령 주입 위험",
                                rel, node.lineno, lines[node.lineno - 1],
                                "입력값에 `;`, `|` 같은 셸 기호가 섞이면 임의 OS 명령이 실행될 수 있습니다.",
                                "`shell=False`로 두고 명령과 인자를 리스트(`['ls', '-la']`) 형태로 분리해 전달하세요.",
                            )

                # 2-5) CORS allow_origins=['*'] + allow_credentials=True 위험 조합
                if short_name == "add_middleware" and any("CORSMiddleware" in _u(a) for a in node.args):
                    has_star = any(kw.arg == "allow_origins" and "*" in _u(kw.value) for kw in node.keywords)
                    has_cred = any(kw.arg == "allow_credentials" and _u(kw.value) == "True" for kw in node.keywords)
                    if has_star and has_cred:
                        add_finding(
                            "SEC-005", "HIGH", "SECURITY",
                            "CORS 전체 허용('*') + 인증정보(credentials=True) 동시 설정",
                            rel, node.lineno, lines[node.lineno - 1],
                            "모든 외부 악성 사이트에서 로그인 쿠키·인증 헤더를 실어 백엔드 API를 호출할 수 있는 위험 설정입니다.",
                            "allow_origins=['http://localhost:5173']처럼 신뢰하는 프론트엔드 출처만 명시적 허용 목록(Allowlist)으로 지정하세요.",
                        )
                    elif has_star:
                        add_finding(
                            "SEC-005", "MEDIUM", "SECURITY",
                            "CORS 출처 전체 허용 (allow_origins=['*'])",
                            rel, node.lineno, lines[node.lineno - 1],
                            "개발 편의용 전체 허용 설정이 운영에 그대로 배포되면 불필요한 외부 도메인 요청에 노출됩니다.",
                            "환경변수(ALLOWED_ORIGINS)에서 허용할 프론트엔드 주소만 읽어 지정하는 습관을 들이세요.",
                        )

                # 2-6) 로그/print에 민감정보 출력 의심
                if short_name in ("print", "debug", "info", "warning", "error") and node.args:
                    arg_txt = " ".join(_u(a) for a in node.args)
                    if LOG_SENSITIVE_RE.search(arg_txt) and "[MASKED]" not in arg_txt:
                        add_finding(
                            "SEC-006", "HIGH", "SECURITY",
                            "로그 출력에 비밀번호·토큰 등 민감정보 포함 의심",
                            rel, node.lineno, lines[node.lineno - 1],
                            "로그 파일이나 터미널 캡처에 평문 비밀번호·JWT 토큰이 남아 2차 유출 사고로 이어질 수 있습니다.",
                            "민감 필드는 로그에서 제외하거나 출력 전 `[MASKED]`로 마스킹하세요.",
                        )

        # 3) 함수 단위 설계 & DB 성능/트랜잭션 함정 진단 (④번 핵심)
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue

            fn_src = "\n".join(lines[node.lineno - 1 : getattr(node, "end_lineno", node.lineno)])

            # 3-1) N+1 쿼리 의심: for/while 반복문 내부에서 DB 조회 호출
            for sub in ast.walk(node):
                if isinstance(sub, (ast.For, ast.AsyncFor, ast.While)):
                    for inner in ast.walk(sub):
                        if isinstance(inner, ast.Call):
                            ic = _u(inner.func)
                            if any(k in ic for k in (".query", ".execute", ".scalars", ".get")) and ("db." in ic or "session." in ic):
                                add_finding(
                                    "DB-001", "HIGH", "PERF_DB",
                                    f"반복문 내 DB 조회 — N+1 쿼리 성능 함정 ({node.name})",
                                    rel, inner.lineno, lines[inner.lineno - 1],
                                    "데이터가 100건이면 반복문 안에서 DB 쿼리가 100번 더 실행되어 서버 응답이 급격히 느려집니다.",
                                    "반복문 밖에서 `IN` 조건 한 번으로 일괄 조회하거나 SQLAlchemy `options(selectinload(...))`을 사용하세요.",
                                )
                                break

            # 3-2) DB add()/delete() 후 commit()/flush() 누락
            has_add_del = any(
                isinstance(s, ast.Call) and isinstance(s.func, ast.Attribute) and s.func.attr in ("add", "add_all", "delete")
                and any(tok in _u(s.func.value).lower() for tok in ("db", "session"))
                for s in ast.walk(node)
            )
            has_commit = any(
                isinstance(s, ast.Call) and isinstance(s.func, ast.Attribute) and s.func.attr in ("commit", "flush")
                for s in ast.walk(node)
            )
            if (
                has_add_del
                and not has_commit
                and not _is_test_or_tool_file(rel)
                and not _has_committing_caller((rel, node.name), callers_of, funcs_with_commit)
            ):
                add_finding(
                    "DB-003", "HIGH", "PERF_DB",
                    f"DB 추가/삭제 후 commit() 호출 누락 의심 ({node.name})",
                    rel, node.lineno, lines[node.lineno - 1],
                    "세션 대기열에만 올려두고 commit()을 호출하지 않으면 변경사항이 DB에 저장되지 않고 사라집니다.",
                    "작업 완료 후 `db.commit()` (또는 상위 서비스 트랜잭션에서 일괄 commit)이 호출되는지 확인하세요.",
                )

            # 3-3) SessionLocal() 직접 생성 후 yield/with 없이 사용 (커넥션 누수 위험)
            has_session_new = any(
                isinstance(s, ast.Call) and "sessionlocal" in _u(s.func).lower()
                for s in ast.walk(node)
            )
            has_yield_or_with = any(isinstance(s, (ast.Yield, ast.With, ast.AsyncWith)) for s in ast.walk(node))
            has_close = ".close(" in fn_src
            if has_session_new and not has_yield_or_with and not has_close:
                add_finding(
                    "DB-004", "HIGH", "PERF_DB",
                    f"DB 세션 생성 후 자동 종료(yield/with/close) 누락 ({node.name})",
                    rel, node.lineno, lines[node.lineno - 1],
                    "요청마다 열린 DB 연결이 닫히지 않아 커넥션 풀이 고갈되고 서버가 멈출 수 있습니다.",
                    "`try: yield db finally: db.close()` 패턴으로 `Depends(get_db)`를 사용하거나 `with SessionLocal() as db:`를 쓰세요.",
                )

            # 3-4) 관계(relationship)가 있는 모델을 .all()로 조회할 때 selectinload/joinedload 미사용 안내
            if models_with_rel and (".all()" in fn_src) and ("selectinload" not in fn_src and "joinedload" not in fn_src):
                if any(re.search(rf"\b{re.escape(m)}\b", fn_src) for m in models_with_rel):
                    add_finding(
                        "DB-002", "LOW", "PERF_DB",
                        f"관계 포함 모델 목록 조회 시 Eager Loading 미적용 ({node.name})",
                        rel, node.lineno, lines[node.lineno - 1],
                        "응답 스키마에서 연관 테이블 필드를 직렬화할 때 행마다 추가 SQL이 발생하는 N+1 문제가 생길 수 있습니다.",
                        "연관 필드를 함께 응답한다면 `.options(selectinload(Model.연관필드))`를 추가해 한 번에 불러오세요.",
                    )

    # ------------------------------------------------------------------
    # C. API 엔드포인트별 설계·보안 진단
    # ------------------------------------------------------------------
    for ep in proj["endpoints"]:
        rel = ep["file"]
        fp = root / rel
        lines = fp.read_text(encoding="utf-8", errors="replace").splitlines() if fp.is_file() else []
        ep_line_txt = lines[ep["line"] - 1] if 1 <= ep["line"] <= len(lines) else f"def {ep['func_name']}()"

        # C-1) DB 모델이 연결된 API인데 response_model/반환 타입 스키마 누락 (204 No Content는 제외)
        has_model_trace = any(st["stage"] == "MODEL" for st in ep.get("trace", []))
        if has_model_trace and ep["response"] in ("JSON 응답", "dict", "Any", "") and not _is_204_endpoint(ep, parsed_trees.get(rel)):
            add_finding(
                "DES-001", "HIGH", "DESIGN",
                f"응답 스키마(response_model) 미지정 API ({ep['method']} {ep['full_path']})",
                rel, ep["line"], ep_line_txt,
                "DB 모델 객체를 그대로 반환하면 비밀번호 해시·내부 컬럼 등 민감 데이터가 실수로 노출될 수 있습니다.",
                "출력 전용 Pydantic 스키마(예: `response_model=BookRead`)를 지정해 허용된 필드만 응답하세요.",
            )

        # C-2) 쓰기 API(POST/PUT/PATCH)에 raw dict/Request 입력 사용
        if ep["method"] in ("POST", "PUT", "PATCH"):
            for p in ep["params"]:
                if p["type"].lower() in ("dict", "any", "dict[str, any]"):
                    add_finding(
                        "DES-002", "MEDIUM", "DESIGN",
                        f"Pydantic 스키마 없이 raw {p['type']} 입력 수신 ({ep['method']} {ep['full_path']})",
                        rel, ep["line"], ep_line_txt,
                        "입력값 타입·필수 필드 검증이 생략되어 예상치 못한 페이로드가 내부 로직으로 그대로 들어옵니다.",
                        "입력 전용 `BaseModel` 스키마(예: `BookCreate`)를 정의해 매개변수 타입으로 지정하세요.",
                    )
                    break

        # C-3) 목록 GET API에 페이지네이션 파라미터 미적용 (권장)
        if (
            ep["method"] == "GET"
            and "{" not in ep["full_path"]
            and ep["full_path"] not in ("/", "/health", "/ping")
            and _looks_like_collection(ep, lines)
        ):
            p_names = {p["name"].lower() for p in ep["params"]}
            if not (p_names & {"skip", "limit", "offset", "page", "page_size", "size"}):
                add_finding(
                    "DES-003", "LOW", "DESIGN",
                    f"목록 조회 API 페이지네이션(limit/offset) 미적용 ({ep['method']} {ep['full_path']})",
                    rel, ep["line"], ep_line_txt,
                    "데이터가 수만 건으로 늘어나면 한 번의 요청으로 전체 행을 읽어 메모리 과부하 및 응답 지연이 발생합니다.",
                    "`skip: int = 0, limit: int = 20` 쿼리 파라미터를 추가해 한 번에 반환할 최대 건수를 제한하세요.",
                )

    before_kisa = len(findings)
    try:
        from audit_rules_kisa import run_rules
        result = run_rules(root, proj, add_finding)
        if isinstance(result, list):
            raw_rule_errors.extend(result)
    except Exception as exc:
        del findings[before_kisa:]
        seen = {(f["id"], f["file"], f["line"]) for f in findings}
        raw_rule_errors.append({"rule": "kisa 단계", "stage": "kisa", "file": "", "error": _format_rule_error(exc)})
    before_race = len(findings)
    try:
        from audit_rules_race import run_rules as run_race_rules
        result = run_race_rules(root, proj, add_finding)
        if isinstance(result, list):
            raw_rule_errors.extend(result)
    except Exception as exc:
        del findings[before_race:]
        seen = {(f["id"], f["file"], f["line"]) for f in findings}
        raw_rule_errors.append({"rule": "race 단계", "stage": "race", "file": "", "error": _format_rule_error(exc)})
    findings.sort(key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), x["file"], x["line"]))

    by_sev = {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 0, "LOW": 0}
    by_cat = {"SECURITY": 0, "DESIGN": 0, "PERF_DB": 0}
    penalty = 0
    by_lesson: dict[str, int] = {}
    suspected = 0
    sev_confirmed = {sev: 0 for sev in SEVERITY_WEIGHT}
    sev_suspected = {sev: 0 for sev in SEVERITY_WEIGHT}
    for f in findings:
        by_sev[f["severity"]] = by_sev.get(f["severity"], 0) + 1
        by_cat[f["category"]] = by_cat.get(f["category"], 0) + 1
        w = SEVERITY_WEIGHT.get(f["severity"], 2)
        if f.get("verdict") == "confirmed":
            penalty += w
            if f["severity"] in sev_confirmed:
                sev_confirmed[f["severity"]] += 1
        else:
            penalty += w // 2
            if f["severity"] in sev_suspected:
                sev_suspected[f["severity"]] += 1
        if f["lesson"]:
            by_lesson[f["lesson"]] = by_lesson.get(f["lesson"], 0) + 1
        if f["verdict"] == "suspected":
            suspected += 1

    score = max(0, 100 - min(100, penalty))
    grade = grade_for(score)

    rows = []
    for sev in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
        w = SEVERITY_WEIGHT[sev]
        confirmed = sev_confirmed[sev]
        suspected_n = sev_suspected[sev]
        rows.append({
            "severity": sev,
            "weight": w,
            "confirmed": confirmed,
            "suspected": suspected_n,
            "points": w * confirmed + (w // 2) * suspected_n,
        })

    return {
        "score": score,
        "grade": grade,
        "total": len(findings),
        "by_severity": by_sev,
        "by_category": by_cat,
        "findings": findings,
        "by_lesson": by_lesson,
        "suspected": suspected,
        "score_detail": {
            "max_score": 100,
            "penalty": penalty,
            "raw_score": 100 - penalty,
            "floored": penalty >= 100,
            "rows": rows,
            "suspected_rule": "의심은 가중치의 절반(소수점 버림)",
            "grade_bands": list(GRADE_BANDS),
        },
        "rule_errors": _merge_rule_errors(raw_rule_errors),
    }


if __name__ == "__main__":
    res = run_audit(ROOT_DIR)
    print(f"[audit_engine] 백엔드 건강 점수: {res['score']}점 ({res['grade']}등급) | 총 {res['total']}건")
    print(f"  심각도별: {res['by_severity']} | 분류별: {res['by_category']}")
    for item in res["findings"][:8]:
        print(f"  - [{item['severity']}] {item['id']} {item['title']} ({item['file']}:{item['line']})")
