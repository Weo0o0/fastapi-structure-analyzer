#!/usr/bin/env python3
"""
devtools/detect_coverage.py — 탐지 사각지대 점검 (로그·인증 실패·예외·요청 제한)

API마다 네 가지 탐지 신호가 코드에 보이는지 AST만으로 확인합니다.
대상 코드는 import·실행·서브프로세스로 돌리지 않습니다.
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

LOG_STRONG = {"info", "warning", "warn", "error", "exception", "critical", "fatal", "log"}
LOG_WEAK = {"debug"}
DEFAULT_LOGGER_NAMES = {"logger", "log", "LOGGER", "logging"}
HTTP_DECORATORS = {"get", "post", "put", "patch", "delete", "head", "options", "trace", "api_route", "websocket"}
RATE_NAME_RE = re.compile(r"(rate_?limit|ratelimit|throttl|limiter|slowapi)", re.I)
CATCH_ALL_BASES = {"Exception", "BaseException"}
LIMIT_LIBS = {"slowapi", "fastapi_limiter", "limits"}
EVIDENCE_LIMIT = 5

STATUS_LABELS = {"COVERED": "있음", "PARTIAL": "일부", "MISSING": "없음", "NA": "해당 없음"}
SCOPE_LABELS = {
    "endpoint": "직접",
    "dependency": "의존성",
    "called": "호출 함수",
    "global": "전역",
    "weak": "약한 신호",
    "none": "없음",
}
SCOPE_RANK = {"endpoint": 0, "dependency": 1, "called": 2, "global": 3, "weak": 4, "none": 5}
OVERALL_LABELS = {"GOOD": "양호", "REVIEW": "보강 필요", "BLIND": "사각지대"}

# 화면과 테스트가 그대로 쓰는 초보자용 설명·한계·용어(원문 고정).
SIGNALS = [
    {
        "id": "log",
        "title": "로그 남기기",
        "question": "사고가 나면 SIEM에 흔적이 남을까?",
        "why": "로그가 없으면 SIEM(보안 관제 도구)이 읽을 자료가 없어서, 공격이 지나가도 나중에 알 수 없습니다. 누가·언제·무엇을 했는지가 한 줄이라도 남아야 합니다.",
        "how": "API 함수, 그 함수가 부르는 함수, Depends 함수 안에서 logger나 logging 호출(info 이상)을 찾습니다. print()와 debug는 약한 신호입니다.",
    },
    {
        "id": "auth",
        "title": "인증 실패 처리",
        "question": "로그인 실패나 권한 없는 접근이 구분되어 기록될까?",
        "why": "401(로그인이 필요함)과 403(권한 없음)이 코드로 분명해야, 같은 사람의 반복 실패나 남의 자료를 건드리는 시도를 관제에서 찾을 수 있습니다.",
        "how": "함수, 호출한 함수, Depends 안에서 401·403을 던지는 줄을 찾습니다. 누구나 쓰는 API는 「해당 없음」입니다.",
    },
    {
        "id": "exception",
        "title": "예외 처리",
        "question": "예상 못 한 오류가 나도 안전하게 답하고 기록이 남을까?",
        "why": "처리되지 않은 오류는 서버 내부 정보를 응답에 흘리거나 기록 없이 끊길 수 있습니다. 공격자는 일부러 오류를 일으켜 약점을 찾습니다.",
        "how": "함수와 호출한 함수의 try/except, 앱 전체에 등록된 예외 처리기(모든 예외를 받는 것)를 찾습니다. 오류를 조용히 삼키는 except는 「일부」입니다.",
    },
    {
        "id": "rate",
        "title": "요청 제한",
        "question": "같은 상대가 계속 시도해도 어느 순간 막히고 기록될까?",
        "why": "비밀번호를 바꿔 가며 계속 시도하는 무차별 대입은 횟수 제한이 없으면 막을 수 없습니다. 429 응답은 관제에서 공격 시도의 신호가 됩니다.",
        "how": "slowapi 같은 제한 장치의 데코레이터, 제한 이름이 붙은 의존성·미들웨어, 429를 던지는 줄을 찾습니다. 로그인·공개 쓰기 API에서만 부족으로 셉니다.",
    },
]

LIMITS = [
    "코드만 읽어 본 결과입니다. 실제로 서버가 어떻게 설정되어 돌아가는지는 알 수 없습니다.",
    "로그 설정 파일, 서버 접근 로그, 로그 수집기 설정은 보지 않습니다. 코드에 로그 호출이 있어도 운영의 로그 수준에 따라 실제로는 남지 않을 수 있습니다.",
    "리버스 프록시, API 게이트웨이, WAF가 거는 요청 제한과 로그는 코드에 없어서 보이지 않습니다. 「없음」이어도 밖에서 막고 있을 수 있습니다.",
    "클래스 메서드, 람다, 동적으로 등록한 함수, 호출 깊이 5단계를 넘는 코드와 외부 라이브러리 내부는 따라가지 않습니다.",
    "「있음」은 장치가 코드에 보인다는 뜻이지 제대로 동작한다는 보증이 아닙니다.",
]

TERMS = [
    {"term": "SIEM", "meaning": "여러 서버의 로그를 한곳에 모아 이상한 흔적을 찾아 주는 보안 관제 도구입니다. 로그가 없으면 찾을 것도 없습니다."},
    {"term": "로그 수준", "meaning": "로그의 중요도입니다. debug < info < warning < error < critical 순이며, 운영에서는 보통 info나 warning 이상만 남깁니다."},
    {"term": "401", "meaning": "「로그인이 필요합니다」. 누구인지 확인하지 못했다는 뜻입니다."},
    {"term": "403", "meaning": "「권한이 없습니다」. 누구인지는 알지만 이 일을 할 수 없다는 뜻입니다."},
    {"term": "429", "meaning": "「요청이 너무 많습니다」. 요청 제한에 걸렸다는 뜻입니다."},
    {"term": "예외 처리", "meaning": "try/except로 오류를 받아 안전한 응답을 보내고 기록을 남기는 일입니다."},
    {"term": "전역 예외 처리기", "meaning": "앱 전체에 한 번 등록해 모든 API의 오류를 받는 처리기입니다. API마다의 사정은 반영하지 못합니다."},
    {"term": "미들웨어", "meaning": "모든 요청이 지나가는 공통 길목입니다. 요청 로그나 요청 제한을 여기에 둘 수 있습니다."},
    {"term": "무차별 대입", "meaning": "비밀번호를 바꿔 가며 계속 시도해 맞히는 공격입니다. 요청 제한과 실패 기록이 첫 방어선입니다."},
]


def _u(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _logger_names(tree: ast.Module) -> set[str]:
    names = set(DEFAULT_LOGGER_NAMES)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
            func = _u(node.value.func)
            if func.endswith("getLogger") or func.endswith("get_logger"):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        names.add(target.id)
    return names


def _log_calls(file: str, node: ast.AST, names: set[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        func = sub.func
        if isinstance(func, ast.Name) and func.id == "print":
            found.append({"file": file, "line": sub.lineno, "kind": "print", "strength": "weak"})
        elif isinstance(func, ast.Attribute) and func.attr in (LOG_STRONG | LOG_WEAK):
            receiver = func.value
            recognized = (
                (isinstance(receiver, ast.Name) and receiver.id in names)
                or (isinstance(receiver, ast.Attribute) and receiver.attr in names)
                or (isinstance(receiver, ast.Call) and _u(receiver.func).split(".")[-1] in ("getLogger", "get_logger"))
            )
            if recognized:
                # 수신자 전체 식은 리터럴(키 등)을 담을 수 있어 이름과 메서드만 남긴다.
                recv = receiver.id if isinstance(receiver, ast.Name) else (receiver.attr if isinstance(receiver, ast.Attribute) else "getLogger()")
                found.append({
                    "file": file,
                    "line": sub.lineno,
                    "kind": f"{recv}.{func.attr}",
                    "strength": "strong" if func.attr in LOG_STRONG else "weak",
                })
    return found


def _swallows(handler: ast.ExceptHandler) -> bool:
    return bool(handler.body) and all(
        isinstance(stmt, (ast.Pass, ast.Continue))
        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        for stmt in handler.body
    )


def _try_blocks(file: str, node: ast.AST) -> list[dict[str, Any]]:
    try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    found: list[dict[str, Any]] = []
    for sub in ast.walk(node):
        if not isinstance(sub, try_types) or not sub.handlers:
            continue  # try/finally만 있는 것은 세지 않습니다.
        found.append({
            "file": file,
            "line": sub.lineno,
            "types": ["bare" if h.type is None else _u(h.type) for h in sub.handlers],
            "swallow": all(_swallows(h) for h in sub.handlers),
        })
    return found


def _catches_all(types: list[str]) -> bool:
    return any(t == "bare" or re.search(r"\b(Exception|BaseException)\b", t) for t in types)


def _is_catch_all_name(base: str) -> bool:
    return base in CATCH_ALL_BASES or "500" in base


def _find_node(index: Any, name: str, file: str | None = None) -> tuple[str | None, ast.AST | None]:
    if file and (file, name) in index.funcs:
        return file, index.funcs[(file, name)]
    if file and (file, name) in index.classes:
        return file, index.classes[(file, name)]
    funcs = [(f, n) for (f, fn_name), n in index.funcs.items() if fn_name == name]
    if len(funcs) == 1:
        return funcs[0]
    classes = [(f, n) for (f, cls_name), n in index.classes.items() if cls_name == name]
    return classes[0] if len(classes) == 1 else (None, None)


def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    kept: list[dict[str, Any]] = []
    for item in items:
        if item["name"] in seen:
            continue
        seen.add(item["name"])
        kept.append(item)
    return kept


def _global_devices(pipeline: dict[str, Any], index: Any, names_by_file: dict[str, set[str]]) -> dict[str, list[dict[str, Any]]]:
    logging_devices: list[dict[str, Any]] = []
    catch_all: list[dict[str, Any]] = []
    specific: list[dict[str, Any]] = []
    rate_limit: list[dict[str, Any]] = []

    for middleware in pipeline.get("middlewares", []):
        name = middleware.get("name", "")
        file, node = _find_node(index, name, middleware.get("file"))
        if node is not None:
            names = names_by_file.get(file, set(DEFAULT_LOGGER_NAMES))
            if any(call["strength"] == "strong" for call in _log_calls(file, node, names)):
                logging_devices.append({"name": name, "file": middleware.get("file", file), "line": middleware.get("line", 0)})
            if any(_catches_all(block["types"]) for block in _try_blocks(file, node)):
                catch_all.append({"name": name, "file": middleware.get("file", file), "line": middleware.get("line", 0), "via": "middleware"})
        if RATE_NAME_RE.search(name):
            rate_limit.append({"name": name, "file": middleware.get("file", ""), "line": middleware.get("line", 0)})

    for handler in pipeline.get("exception_handlers", []):
        exception = handler.get("exception", "")
        base = exception.split(".")[-1]
        record = {"name": exception, "file": handler.get("file", ""), "line": handler.get("line", 0)}
        if _is_catch_all_name(base):
            catch_all.append({**record, "via": "exception_handler"})
        else:
            specific.append(record)

    return {
        "logging": _dedupe(logging_devices),
        "catch_all": _dedupe(catch_all),
        "specific": _dedupe(specific),
        "rate_limit": _dedupe(rate_limit),
    }


def _limiter_library(index: Any) -> bool:
    for tree in index.trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(alias.name.split(".")[0] in LIMIT_LIBS for alias in node.names):
                    return True
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in LIMIT_LIBS:
                    return True
    return False


def _handler_node(index: Any, rel: str, func_name: str, line: int) -> ast.AST | None:
    tree = index.trees.get(rel)
    if tree is None:
        return None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name and node.lineno == line:
            return node
    return None


def _called_pairs(index: Any, rel: str, fn: ast.AST) -> list[tuple[str, ast.AST]]:
    pairs = list(index.called_functions(rel, fn))
    seen: set[tuple[str, str]] = set()
    extra: list[tuple[str, ast.AST]] = []
    # BackgroundTasks.add_task(함수, …)는 호출이 아니라 참조라 SourceIndex가 못 봅니다.
    for file, node in [(rel, fn)] + pairs:
        for sub in ast.walk(node):
            if not (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "add_task" and sub.args):
                continue
            target = index.target(file, ast.Call(func=sub.args[0], args=[], keywords=[]))
            if not target or target in seen:
                continue
            seen.add(target)
            target_node = index.funcs[target]
            extra.append((target[0], target_node))
            extra.extend(index.called_functions(target[0], target_node))
    unique: dict[tuple[str, int], tuple[str, ast.AST]] = {}
    for file, node in pairs + extra:
        unique.setdefault((file, id(node)), (file, node))
    return list(unique.values())


def _dep_names(access: dict[str, Any]) -> list[str]:
    """auth/role/other 의존성 이름을 중복 없이 모은다(role_deps 는 auth_deps 에도 들어 있다)."""
    return list(dict.fromkeys(access.get("auth_deps", []) + access.get("role_deps", []) + access.get("other_deps", [])))


def _dependency_pairs(index: Any, rel: str, access: dict[str, Any]) -> list[tuple[str, ast.AST]]:
    pairs: list[tuple[str, ast.AST]] = []
    for name in _dep_names(access):
        dep_rel, symbol = index.resolve(rel, name)
        node = index.funcs.get((dep_rel, symbol))
        if node is None:
            matches = [(f, n) for (f, fn_name), n in index.funcs.items() if fn_name == name]
            if len(matches) == 1:
                dep_rel, node = matches[0]
        if node is not None:
            pairs.append((dep_rel, node))
            pairs.extend(index.called_functions(dep_rel, node))
    return pairs


def _scope_for_loc(
    file: str,
    line: int,
    rel: str,
    endpoint_pairs: list[tuple[str, ast.AST]],
    called_pairs: list[tuple[str, ast.AST]],
    dep_pairs: list[tuple[str, ast.AST]],
) -> str:
    def within(f: str, n: ast.AST) -> bool:
        return f == file and n.lineno <= line <= getattr(n, "end_lineno", n.lineno)

    if any(within(f, n) for f, n in endpoint_pairs):
        return "endpoint"
    if any(within(f, n) for f, n in dep_pairs):
        return "dependency"
    if any(within(f, n) for f, n in called_pairs):
        return "called"
    return "endpoint" if file == rel else "called"


def _best_scope(scopes: list[str]) -> str:
    return min(scopes, key=lambda s: SCOPE_RANK.get(s, 99)) if scopes else "none"


def _signal(status: str, scope: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "status": status,
        "status_label": STATUS_LABELS[status],
        "scope": scope,
        "scope_label": SCOPE_LABELS[scope],
        "evidence": evidence[:EVIDENCE_LIMIT],
        "evidence_total": len(evidence),
    }


def _judge_log(
    endpoint_pairs: list[tuple[str, ast.AST]],
    called_pairs: list[tuple[str, ast.AST]],
    dep_pairs: list[tuple[str, ast.AST]],
    names_by_file: dict[str, set[str]],
    global_logging: list[dict[str, Any]],
) -> dict[str, Any]:
    strong: dict[str, list[dict[str, Any]]] = {"endpoint": [], "dependency": [], "called": []}
    weak: list[dict[str, Any]] = []
    for origin, pairs in (("endpoint", endpoint_pairs), ("called", called_pairs), ("dependency", dep_pairs)):
        for file, node in pairs:
            for call in _log_calls(file, node, names_by_file.get(file, set(DEFAULT_LOGGER_NAMES))):
                if call["strength"] == "strong":
                    strong[origin].append(call)
                else:
                    weak.append(call)

    if any(strong.values()):
        for origin in ("endpoint", "dependency", "called"):
            if strong[origin]:
                return _signal("COVERED", origin, strong[origin])
    if global_logging:
        evidence = [{"file": d["file"], "line": d["line"], "kind": "global-logger", "strength": "strong"} for d in global_logging]
        return _signal("PARTIAL", "global", evidence)
    if weak:
        return _signal("PARTIAL", "weak", weak)
    return _signal("MISSING", "none", [])


def _judge_auth(
    ep: dict[str, Any],
    rel: str,
    access: dict[str, Any],
    status_codes: list[dict[str, Any]],
    warn_ids: set[Any],
    endpoint_pairs: list[tuple[str, ast.AST]],
    called_pairs: list[tuple[str, ast.AST]],
    dep_pairs: list[tuple[str, ast.AST]],
) -> dict[str, Any]:
    codes = [s for s in status_codes if s.get("code") in (401, 403)]
    applicable = (
        access.get("level", "PUBLIC") != "PUBLIC"
        or bool(access.get("is_login_api"))
        or bool(codes)
        or ep["id"] in warn_ids
    )
    if not applicable:
        return _signal("NA", "none", [])
    if codes:
        evidence = [
            {"file": s.get("file") or rel, "line": s.get("line") or ep["line"], "kind": str(s["code"])}
            for s in codes
        ]
        scopes = [_scope_for_loc(e["file"], e["line"], rel, endpoint_pairs, called_pairs, dep_pairs) for e in evidence]
        return _signal("COVERED", _best_scope(scopes), evidence)
    if access.get("auth_deps"):
        return _signal("PARTIAL", "dependency", [])
    return _signal("MISSING", "none", [])


def _judge_exception(
    endpoint_pairs: list[tuple[str, ast.AST]],
    called_pairs: list[tuple[str, ast.AST]],
    global_catch_all: list[dict[str, Any]],
    global_specific: list[dict[str, Any]],
) -> dict[str, Any]:
    tries: dict[str, list[dict[str, Any]]] = {"endpoint": [], "called": []}
    for origin, pairs in (("endpoint", endpoint_pairs), ("called", called_pairs)):
        for file, node in pairs:
            tries[origin].extend(_try_blocks(file, node))
    good = {origin: [{"file": t["file"], "line": t["line"], "kind": "try-except"} for t in blocks if not t["swallow"]] for origin, blocks in tries.items()}
    swallowed = {origin: [{"file": t["file"], "line": t["line"], "kind": "try-except-swallow"} for t in blocks if t["swallow"]] for origin, blocks in tries.items()}

    if good["endpoint"]:
        return _signal("COVERED", "endpoint", good["endpoint"])
    if good["called"]:
        return _signal("COVERED", "called", good["called"])
    if global_catch_all:
        evidence = [{"file": d["file"], "line": d["line"], "kind": "global-catch-all"} for d in global_catch_all]
        return _signal("COVERED", "global", evidence)
    if swallowed["endpoint"]:
        return _signal("PARTIAL", "endpoint", swallowed["endpoint"])
    if swallowed["called"]:
        return _signal("PARTIAL", "called", swallowed["called"])
    if global_specific:
        evidence = [{"file": d["file"], "line": d["line"], "kind": "global-handler"} for d in global_specific]
        return _signal("PARTIAL", "global", evidence)
    return _signal("MISSING", "none", [])


def _judge_rate(
    ep: dict[str, Any],
    rel: str,
    fn: ast.AST | None,
    access: dict[str, Any],
    status_codes: list[dict[str, Any]],
    warn_ids: set[Any],
    limiter_library: bool,
    global_rate: list[dict[str, Any]],
    endpoint_pairs: list[tuple[str, ast.AST]],
    called_pairs: list[tuple[str, ast.AST]],
    dep_pairs: list[tuple[str, ast.AST]],
) -> dict[str, Any]:
    items: list[tuple[str, dict[str, Any]]] = []
    if fn is not None:
        for dec in fn.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            dotted = _u(target)
            last = dotted.split(".")[-1]
            if last in HTTP_DECORATORS:
                continue
            if RATE_NAME_RE.search(dotted) or last in ("limit", "shared_limit"):
                items.append(("endpoint", {"file": rel, "line": dec.lineno, "kind": "decorator"}))
    for name in _dep_names(access):
        if RATE_NAME_RE.search(name):
            items.append(("dependency", {"file": rel, "line": ep["line"], "kind": f"dependency:{name}"}))
    for s in status_codes:
        if s.get("code") == 429 and s.get("file"):
            scope = _scope_for_loc(s["file"], s["line"], rel, endpoint_pairs, called_pairs, dep_pairs)
            items.append((scope, {"file": s["file"], "line": s["line"], "kind": "429"}))

    if items:
        signal = _signal("COVERED", _best_scope([scope for scope, _ in items]), [item for _, item in items])
    elif global_rate:
        evidence = [{"file": d["file"], "line": d["line"], "kind": "global-middleware"} for d in global_rate]
        signal = _signal("COVERED", "global", evidence)
    elif limiter_library:
        signal = _signal("PARTIAL", "global", [])
    else:
        signal = _signal("MISSING", "none", [])
    signal["required"] = bool(access.get("is_login_api")) or ep["id"] in warn_ids
    return signal


def _overall(log: dict[str, Any], auth: dict[str, Any], exception: dict[str, Any], rate: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    counted = [("log", log["status"]), ("exception", exception["status"])]
    if auth["status"] != "NA":
        counted.append(("auth", auth["status"]))
    if rate.get("required"):
        counted.append(("rate", rate["status"]))
    gaps = [sid for sid, status in counted if status != "COVERED"]
    attention = [sid for sid, status in counted if status == "MISSING"]
    missing = sum(1 for _, status in counted if status == "MISSING")
    if log["status"] == "MISSING" or missing >= 2:
        return "BLIND", gaps, attention
    if all(status == "COVERED" for _, status in counted):
        return "GOOD", gaps, attention
    return "REVIEW", gaps, attention


def _row(ep: dict[str, Any], access: dict[str, Any], signals: dict[str, dict[str, Any]], notes: list[str]) -> dict[str, Any]:
    overall, gaps, attention = _overall(signals["log"], signals["auth"], signals["exception"], signals["rate"])
    return {
        "id": ep["id"],
        "method": ep["method"],
        "full_path": ep["full_path"],
        "func_name": ep["func_name"],
        "file": ep["file"],
        "line": ep["line"],
        "level": access.get("level", "PUBLIC"),
        "level_label": access.get("level_label", ""),
        "log": signals["log"],
        "auth": signals["auth"],
        "exception": signals["exception"],
        "rate": signals["rate"],
        "overall": overall,
        "overall_label": OVERALL_LABELS[overall],
        "gaps": gaps,
        "attention": attention,
        "notes": notes,
    }


def _analyze_endpoint(
    ep: dict[str, Any],
    index: Any,
    names_by_file: dict[str, set[str]],
    auth_by_id: dict[str, dict[str, Any]],
    contract_by_id: dict[str, dict[str, Any]],
    warn_ids: set[Any],
    devices: dict[str, list[dict[str, Any]]],
    limiter_library: bool,
) -> dict[str, Any]:
    rel = ep["file"]
    access = auth_by_id.get(ep["id"], {})
    status_codes = contract_by_id.get(ep["id"], {}).get("status_codes", [])
    fn = _handler_node(index, rel, ep["func_name"], ep["line"])

    notes: list[str] = []
    endpoint_pairs = [(rel, fn)] if fn is not None else []
    called_pairs = _called_pairs(index, rel, fn) if fn is not None else []
    if fn is None:
        notes.append("함수 본문을 찾지 못해 전역 장치만 반영했습니다.")
    dep_pairs = _dependency_pairs(index, rel, access)

    signals = {
        "log": _judge_log(endpoint_pairs, called_pairs, dep_pairs, names_by_file, devices["logging"]),
        "auth": _judge_auth(ep, rel, access, status_codes, warn_ids, endpoint_pairs, called_pairs, dep_pairs),
        "exception": _judge_exception(endpoint_pairs, called_pairs, devices["catch_all"], devices["specific"]),
        "rate": _judge_rate(
            ep, rel, fn, access, status_codes, warn_ids, limiter_library, devices["rate_limit"],
            endpoint_pairs, called_pairs, dep_pairs,
        ),
    }
    return _row(ep, access, signals, notes)


def _fallback_row(ep: dict[str, Any], reason: str) -> dict[str, Any]:
    def missing() -> dict[str, Any]:
        return _signal("MISSING", "none", [])

    rate = missing()
    rate["required"] = False
    signals = {"log": missing(), "auth": _signal("NA", "none", []), "exception": missing(), "rate": rate}
    return _row(ep, {}, signals, [reason])


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def tally(signal: str, extra_na: bool = False) -> dict[str, int]:
        counts = {"COVERED": 0, "PARTIAL": 0, "MISSING": 0}
        if extra_na:
            counts["NA"] = 0
        for row in rows:
            status = row[signal]["status"]
            counts[status] = counts.get(status, 0) + 1
        return counts

    overall = {"GOOD": 0, "REVIEW": 0, "BLIND": 0}
    for row in rows:
        overall[row["overall"]] = overall.get(row["overall"], 0) + 1
    return {
        "total": len(rows),
        "overall": overall,
        "log": tally("log"),
        "auth": tally("auth", extra_na=True),
        "exception": tally("exception"),
        "rate": tally("rate"),
    }


def analyze_detect_coverage(root: Path) -> dict[str, Any]:
    root = ensure_import_paths(root)
    try:
        import codemap
        from auth_status import SourceIndex
        from auth_matrix import analyze_auth_matrix
        from contract_engine import analyze_contracts_and_pipeline

        proj = codemap.scan_project(root)
        index = SourceIndex(root, proj["files"], codemap)
        auth = analyze_auth_matrix(root)
        contracts = analyze_contracts_and_pipeline(root)
    except Exception as exc:  # noqa: BLE001 - 서버가 500을 내지 않게 사용자 오류로 돌려줍니다.
        return {"error": f"탐지 사각지대를 분석하지 못했습니다 ({type(exc).__name__})"}

    auth_by_id = {row["id"]: row for row in auth.get("endpoints", [])}
    contract_by_id = {row["id"]: row for row in contracts.get("contracts", [])}
    warn_ids = {warning.get("ep_id") for warning in auth.get("warnings", [])}
    names_by_file = {rel: _logger_names(tree) for rel, tree in index.trees.items()}
    devices = _global_devices(contracts.get("pipeline", {}), index, names_by_file)
    limiter_library = _limiter_library(index)

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    for ep in proj.get("endpoints", []):
        try:
            rows.append(_analyze_endpoint(ep, index, names_by_file, auth_by_id, contract_by_id, warn_ids, devices, limiter_library))
        except Exception as exc:  # noqa: BLE001 - 해당 행만 기록하고 계속합니다(T10).
            reason = f"이 API 계산 중 오류 ({type(exc).__name__})"
            warnings.append(f"{ep.get('id', '?')}: {reason}")
            rows.append(_fallback_row(ep, reason))

    return {
        "summary": _summarize(rows),
        "global": {
            "logging": devices["logging"],
            "exception": {"catch_all": devices["catch_all"], "specific": devices["specific"]},
            "rate_limit": devices["rate_limit"],
            "limiter_library": limiter_library,
        },
        "signals": SIGNALS,
        "limits": LIMITS,
        "terms": TERMS,
        "endpoints": rows,
        "warnings": warnings,
        "suspected": True,
    }
