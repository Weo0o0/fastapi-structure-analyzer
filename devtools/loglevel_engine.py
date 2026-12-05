#!/usr/bin/env python3
"""
devtools/loglevel_engine.py — 로그 수준별 파싱 · 마스킹 · 정적 로깅 설정 분석 엔진 (4일차, 강의 P28)

무엇을: 서버 로그 한 줄을 수준별(DEBUG~CRITICAL)로 파싱하고 민감정보를 마스킹하며,
        프로젝트의 파이썬 코드를 AST로 읽어 로깅 설정 방식·구조화(JSON)·요청 ID·흔한 실수(LOG-001~005)를 찾아 줍니다.
왜: `logclean.py`는 ERROR/CRIT/SEC 정제에 집중되어 있어 수정하지 않고,
    수준별 보기와 정적 로깅 설정 분석을 순수 표준 라이브러리 엔진으로 분리합니다.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
_LEVEL_ALIASES = {
    "DEBUG": "DEBUG",
    "INFO": "INFO",
    "WARNING": "WARNING",
    "WARN": "WARNING",
    "ERROR": "ERROR",
    "ERR": "ERROR",
    "CRITICAL": "CRITICAL",
    "FATAL": "CRITICAL",
}
_INT_LEVELS = {10: "DEBUG", 20: "INFO", 30: "WARNING", 40: "ERROR", 50: "CRITICAL"}
_METHOD_TO_LEVEL = {
    "debug": "DEBUG",
    "info": "INFO",
    "warning": "WARNING",
    "warn": "WARNING",
    "error": "ERROR",
    "exception": "ERROR",
    "critical": "CRITICAL",
    "fatal": "CRITICAL",
}

MAX_FILE_BYTES = 1_000_000
MAX_FILES = 5000
MAX_MSG_LEN = 500

_UVICORN_RE = re.compile(r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL):\s{2,}(.*)$")
_UVICORN_ACCESS_RE = re.compile(r'"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\S+\s+HTTP/[\d.]+"\s+\d{3}\b')
_PY_BASIC_RE = re.compile(r"^(DEBUG|INFO|WARNING|ERROR|CRITICAL):([\w.\-]+):(.*)$")
_TS_LVL_LOGGER_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[,.]\d+)?)\s+"
    r"(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\s+([\w.\-]+)[:\s-]+(.*)$"
)
_TS_LOGGER_LVL_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[,.]\d+)?)\s+-\s+"
    r"([\w.\-]+)\s+-\s+(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL|FATAL)\s+-\s+(.*)$"
)

_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)([^\s'\",;]{1,4000})")
_KV_SECRET_RE = re.compile(
    r"(?i)((?<![A-Za-z0-9])(?:password|passwd|token|secret|api_?key)\s*[=:]\s*['\"]?)([^'\"&\s,;}]{1,4000})"
)
_CTRL_WS_RE = re.compile(r"[\r\n\t]+")
_CTRL_DROP_RE = re.compile(r"[\x00-\x1f\x7f]")
_LOGGER_NAME_RE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$")
_PRINT_PATH_RE = re.compile(r"(?:^|/)(?:routers|services|api)(?:/|\.py$)", re.I)
_DEFAULT_LOGGER_NAMES = {"logger", "log", "LOGGER", "logging"}


# ---------------------------------------------------------------------------
# 1. 로그 수준 정규화 · 한 줄 파서 · 마스킹 · 로거→파일 매핑
# ---------------------------------------------------------------------------
def normalize_level(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return _LEVEL_ALIASES.get(value.strip().upper())


def _first_present(obj: dict[str, Any], keys: tuple[str, ...]) -> tuple[str | None, Any]:
    for k in keys:
        if k in obj and obj[k] is not None:
            return k, obj[k]
    return None, None


def parse_log_line(raw: str) -> dict[str, Any] | None:
    """로그 한 줄을 JSON / uvicorn / Python 기본 / 시간+수준+로거 2종 순서로 해석합니다."""
    # shortcut: 대괄호 형식([INFO] msg)·색상 코드 포함 줄은 미지원 — 사용자가 요청하면 형식 추가
    if not isinstance(raw, str):
        return None
    line = raw.rstrip("\r\n")
    if not line or line[0].isspace():
        return None

    # 1) JSON 한 줄
    if line.startswith("{"):
        try:
            obj = json.loads(line)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            lk, lv_raw = _first_present(obj, ("level", "levelname", "severity", "lvl", "log.level"))
            level = normalize_level(str(lv_raw)) if lv_raw is not None else None
            if level:
                mk, msg_raw = _first_present(obj, ("message", "msg", "event"))
                tk, time_raw = _first_present(obj, ("time", "ts", "timestamp", "asctime"))
                nk, logger_raw = _first_present(obj, ("logger", "name"))
                rk, req_raw = _first_present(obj, ("request_id", "req_id", "correlation_id"))
                used = {k for k in (lk, mk, tk, nk, rk) if k}
                extra = {str(k)[:40]: str(v)[:80] for k, v in obj.items() if k not in used}
                if len(extra) > 5:
                    extra = dict(list(extra.items())[:5])
                return {
                    "level": level,
                    "logger": str(logger_raw) if logger_raw is not None else "",
                    "message": str(msg_raw) if msg_raw is not None else "",
                    "time": str(time_raw) if time_raw is not None else None,
                    "request_id": str(req_raw) if req_raw not in (None, "") else None,
                    "extra": extra,
                }

    # 2) uvicorn
    m = _UVICORN_RE.match(line)
    if m:
        lvl, msg = m.group(1), m.group(2)
        logger = "uvicorn.access" if _UVICORN_ACCESS_RE.search(msg) else "uvicorn"
        return {"level": lvl, "logger": logger, "message": msg, "time": None, "request_id": None, "extra": {}}

    # 3) Python 기본 (INFO:root:hello)
    m = _PY_BASIC_RE.match(line)
    if m:
        return {
            "level": m.group(1), "logger": m.group(2), "message": m.group(3).strip(),
            "time": None, "request_id": None, "extra": {},
        }

    # 4a) 시간 + 수준 + 로거
    m = _TS_LVL_LOGGER_RE.match(line)
    if m:
        level = normalize_level(m.group(2))
        if level:
            return {
                "level": level, "logger": m.group(3), "message": m.group(4).strip(),
                "time": m.group(1), "request_id": None, "extra": {},
            }

    # 4b) 시간 - 로거 - 수준 - 메시지
    m = _TS_LOGGER_LVL_RE.match(line)
    if m:
        level = normalize_level(m.group(3))
        if level:
            return {
                "level": level, "logger": m.group(2), "message": m.group(4).strip(),
                "time": m.group(1), "request_id": None, "extra": {},
            }

    return None


def mask_log_message(text: str) -> str:
    """로그 메시지에서 토큰·비밀번호를 가리고 제어문자를 제거한 뒤 500자로 자릅니다."""
    out = str(text or "")
    used_logclean = False
    try:
        import logclean  # 선택적 의존성: 있으면 기존 마스킹 규칙 재사용
        if hasattr(logclean, "mask_sensitive"):
            out = logclean.mask_sensitive(out)[0]
            used_logclean = True
    except Exception:
        pass
    if not used_logclean:
        try:
            import codemap
            out = codemap.mask_code_secrets(out)
        except Exception:
            pass
    # logclean 은 Authorization 헤더 없는 단독 Bearer 는 놓칠 수 있으므로 함께 가립니다
    out = _BEARER_RE.sub(r"\1[가림]", out)
    out = _KV_SECRET_RE.sub(r"\1[가림]", out)
    out = _CTRL_WS_RE.sub(" ", out)
    out = _CTRL_DROP_RE.sub("", out)
    return out[:MAX_MSG_LEN]


def logger_to_file(root: Path, name: str) -> str:
    """로거 이름(app.routers.books)이 프로젝트 안 실제 .py 파일과 맞으면 상대경로, 아니면 빈 문자열."""
    if not isinstance(name, str) or not _LOGGER_NAME_RE.match(name):
        return ""
    try:
        root_res = root.resolve()
        parts = name.split(".")
        for rel in (Path(*parts).with_suffix(".py"), Path(*parts) / "__init__.py"):
            cand = (root_res / rel).resolve()
            if cand.is_relative_to(root_res) and cand.is_file():
                return cand.relative_to(root_res).as_posix()
    except OSError:
        return ""
    return ""


# ---------------------------------------------------------------------------
# 2. 정적 로깅 설정 분석 (AST)
# ---------------------------------------------------------------------------
def _u(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _tail(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_test_rel(rel: str) -> bool:
    name = Path(rel).name
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
        or "/tests/" in f"/{rel}"
        or "/test/" in f"/{rel}"
    )


def _is_root_getlogger(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    fn = _u(node.func)
    if fn not in ("logging.getLogger", "getLogger"):
        return False
    if not node.args:
        return True
    arg0 = node.args[0]
    return isinstance(arg0, ast.Constant) and arg0.value in (None, "")


def _is_any_getlogger(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and _u(node.func) in ("logging.getLogger", "getLogger")


def _extract_level(node: ast.AST | None, param_defaults: dict[str, str] | None = None) -> tuple[str | None, bool]:
    """(수준 문자열 또는 '동적(...)', 상수 여부)"""
    if node is None:
        return None, False
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            lv = normalize_level(node.value)
            return (lv, True) if lv else (f"동적({node.value!r})", False)
        if isinstance(node.value, int) and node.value in _INT_LEVELS:
            return _INT_LEVELS[node.value], True
    if isinstance(node, (ast.Name, ast.Attribute)):
        lv = normalize_level(_tail(node))
        if lv:
            return lv, True
        if isinstance(node, ast.Name) and param_defaults and node.id in param_defaults:
            return param_defaults[node.id], False
    # level.upper() / getattr(logging, level, logging.INFO) 등: 동적이지만 기본값 힌트가 있으면 추출
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("upper", "strip") and isinstance(node.func.value, ast.Name):
            if param_defaults and node.func.value.id in param_defaults:
                return param_defaults[node.func.value.id], False
        if _tail(node.func) == "getattr" and len(node.args) >= 2:
            if len(node.args) >= 3:
                fb, _ = _extract_level(node.args[2], param_defaults)
                if fb and fb in LEVELS:
                    return fb, False
            inner, _ = _extract_level(node.args[1], param_defaults)
            if inner and inner in LEVELS:
                return inner, False
    expr = _u(node)
    return (f"동적({expr[:40]})", False) if expr else (None, False)


def _handler_names(node: ast.AST, var_handlers: dict[str, str]) -> list[str]:
    names: list[str] = []
    items = node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]
    for it in items:
        if isinstance(it, ast.Call):
            t = _tail(it.func)
            if t:
                names.append(t)
        elif isinstance(it, ast.Name) and it.id in var_handlers:
            names.append(var_handlers[it.id])
    return names


def _dict_str_key(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _shallow_dict_config(dnode: ast.Dict) -> tuple[str | None, bool, list[str], list[str]]:
    """dictConfig 인라인 딕셔너리에서 level·handlers·formatters 만 얕게 읽습니다."""
    level, is_const = None, False
    handlers: list[str] = []
    formatters: list[str] = []
    for k, v in zip(dnode.keys, dnode.values):
        ks = _dict_str_key(k)
        if ks == "level":
            level, is_const = _extract_level(v)
        elif ks == "root" and isinstance(v, ast.Dict):
            for rk, rv in zip(v.keys, v.values):
                if _dict_str_key(rk) == "level":
                    level, is_const = _extract_level(rv)
        elif ks == "handlers" and isinstance(v, ast.Dict):
            for hk, hv in zip(v.keys, v.values):
                hname = _dict_str_key(hk)
                cls_name = None
                if isinstance(hv, ast.Dict):
                    for ck, cv in zip(hv.keys, hv.values):
                        if _dict_str_key(ck) == "class" and isinstance(cv, ast.Constant) and isinstance(cv.value, str):
                            cls_name = cv.value.split(".")[-1]
                if cls_name or hname:
                    handlers.append(cls_name or hname or "")
        elif ks == "formatters" and isinstance(v, ast.Dict):
            formatters += [fk for fk in (_dict_str_key(x) for x in v.keys) if fk]
    return level, is_const, handlers, formatters


def _func_param_defaults(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, str]:
    defaults: dict[str, str] = {}
    args = fn.args.args
    defs = fn.args.defaults
    for arg, dv in zip(args[len(args) - len(defs):], defs):
        if isinstance(dv, ast.Constant) and isinstance(dv.value, str):
            lv = normalize_level(dv.value)
            if lv:
                defaults[arg.arg] = lv
    return defaults


def _is_swallowed_except(handler: ast.ExceptHandler) -> bool:
    for st in handler.body:
        if isinstance(st, (ast.Pass, ast.Continue)):
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
            continue
        return False
    return bool(handler.body)


def _has_truthy_exc_info(call: ast.Call) -> bool:
    for kw in call.keywords:
        if kw.arg == "exc_info":
            return not (isinstance(kw.value, ast.Constant) and not kw.value.value)
    return False


def _finding(id_: str, sev: str, title: str, file: str, line: int, what: str, why: str, fix: str,
             extra: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": id_, "suspected": True, "severity": sev, "title": title,
        "file": file, "line": line, "what": what, "why": why, "fix": fix, "lesson": "P28",
    }
    if extra:
        out.update(extra)
    return out


def _empty_config(warnings: list[str]) -> dict[str, Any]:
    return {
        "summary": {
            "configured": False, "style": "none", "root_level": None, "level_from_env": False,
            "handlers": [], "structured_json": False, "request_id": False, "logger_modules": [], "print_calls": 0,
        },
        "config_points": [],
        "levels_used": {lv: {"count": 0, "locations": []} for lv in LEVELS},
        "deploy_hints": [],
        "findings": [],
        "warnings": warnings,
    }


def analyze_logging_config(root: Path) -> dict[str, Any]:
    """프로젝트 코드를 정적으로 분석해 로깅 설정·수준별 사용·배포 힌트·주의사항을 돌려줍니다."""
    root = ensure_import_paths(root)
    import codemap
    import envflow_engine

    warnings: list[str] = []
    try:
        return _analyze(root, codemap, envflow_engine, warnings)
    except Exception as exc:  # 이상한 파일 때문에 서버가 500을 내지 않게
        return _empty_config(warnings + [f"로깅 설정 분석 중 오류로 중단했습니다({type(exc).__name__})"])


def _analyze(root: Path, codemap: Any, envflow_engine: Any, warnings: list[str]) -> dict[str, Any]:
    config_points: list[dict[str, Any]] = []
    handlers_found: list[str] = []
    levels_used: dict[str, dict[str, Any]] = {lv: {"count": 0, "locations": []} for lv in LEVELS}
    logger_modules: list[str] = []
    print_locs: list[dict[str, Any]] = []
    structured_json = False
    request_id = False
    root_level: str | None = None
    const_debug_points: list[tuple[str, int, bool]] = []  # (file, line, in_conditional)
    swallow_points: list[tuple[str, int]] = []
    error_no_exc_points: list[tuple[str, int]] = []

    count = 0
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in codemap.IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
            and not (Path(dirpath) / d).is_symlink()
        )
        for fn in sorted(filenames):
            if not fn.endswith(".py") or fn in codemap.IGNORE_FILES:
                continue
            path = Path(dirpath) / fn
            if not codemap._inside_root(path, root_res):
                continue
            count += 1
            if count > MAX_FILES:
                warnings.append(f"파이썬 파일이 {MAX_FILES}개를 넘어 나머지는 건너뜀")
                break
            rel = path.relative_to(root).as_posix()
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    warnings.append(f"{rel}: 건너뜀(1MB 초과)")
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=rel)
            except SyntaxError as e:
                warnings.append(f"{rel}: 건너뜀(문법 오류 {e.lineno}번 줄)")
                continue
            except (OSError, ValueError, RecursionError) as e:
                warnings.append(f"{rel}: 건너뜀({type(e).__name__})")
                continue

            is_test = _is_test_rel(rel)
            mod_name = rel[:-3].replace("/", ".")
            if mod_name.endswith(".__init__"):
                mod_name = mod_name[: -len(".__init__")]

            # 파일 안에서 getLogger() / Handler / inline dictConfig 변수를 미리 수집
            logger_vars = set(_DEFAULT_LOGGER_NAMES)
            root_logger_vars: set[str] = set()
            handler_vars: dict[str, str] = {}
            dict_vars: dict[str, ast.Dict] = {}
            has_getlogger = False

            for n in ast.walk(tree):
                if isinstance(n, ast.Assign):
                    val = n.value
                    for t in n.targets:
                        if not isinstance(t, ast.Name):
                            continue
                        if _is_any_getlogger(val):
                            logger_vars.add(t.id)
                            has_getlogger = True
                            if _is_root_getlogger(val):
                                root_logger_vars.add(t.id)
                        elif isinstance(val, ast.Call) and _tail(val.func).endswith("Handler"):
                            handler_vars[t.id] = _tail(val.func)
                        elif isinstance(val, ast.Dict):
                            dict_vars[t.id] = val
                elif isinstance(n, ast.Call) and _is_any_getlogger(n):
                    has_getlogger = True

            if has_getlogger and not is_test and mod_name not in logger_modules:
                logger_modules.append(mod_name)

            # 구조화(JSON) 포매터 & 요청 ID 감지
            for n in ast.walk(tree):
                if isinstance(n, ast.ClassDef):
                    bases = [_tail(b) for b in n.bases]
                    if any(b.endswith("Formatter") for b in bases):
                        for item in n.body:
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "format":
                                if any(isinstance(c, ast.Call) and _tail(c.func) == "dumps" for c in ast.walk(item)):
                                    structured_json = True
                    if "BaseHTTPMiddleware" in bases:
                        src_s = _u(n).lower()
                        if "request_id" in src_s or "x-request-id" in src_s:
                            request_id = True
                elif isinstance(n, ast.Call) and _tail(n.func) == "ContextVar" and n.args:
                    arg0 = n.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                        low = arg0.value.lower()
                        if "request_id" in low or "correlation" in low:
                            request_id = True
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    is_http_mw = any(
                        isinstance(d, ast.Call)
                        and _tail(d.func) == "middleware"
                        and d.args
                        and isinstance(d.args[0], ast.Constant)
                        and d.args[0].value == "http"
                        for d in n.decorator_list
                    )
                    if is_http_mw:
                        src_s = _u(n).lower()
                        if "request_id" in src_s or "x-request-id" in src_s:
                            request_id = True

            # 문장 트리 순회 (현재 함수·if 분기·except 안 추적)
            def walk_stmts(
                stmts: list[ast.stmt],
                cur_func: str | None,
                p_defaults: dict[str, str],
                in_if: bool,
                in_except: bool,
            ) -> None:
                nonlocal root_level
                for st in stmts:
                    if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        walk_stmts(st.body, st.name, _func_param_defaults(st), in_if, False)
                        continue
                    if isinstance(st, ast.ClassDef):
                        walk_stmts(st.body, cur_func, p_defaults, in_if, False)
                        continue
                    if isinstance(st, ast.If):
                        walk_stmts(st.body, cur_func, p_defaults, True, in_except)
                        walk_stmts(st.orelse, cur_func, p_defaults, True, in_except)
                        continue
                    if isinstance(st, ast.Try):
                        walk_stmts(st.body, cur_func, p_defaults, in_if, in_except)
                        for h in st.handlers:
                            if not is_test and _is_swallowed_except(h):
                                swallow_points.append((rel, h.lineno))
                            walk_stmts(h.body, cur_func, p_defaults, in_if, True)
                        walk_stmts(st.orelse, cur_func, p_defaults, in_if, in_except)
                        walk_stmts(st.finalbody, cur_func, p_defaults, in_if, in_except)
                        continue
                    if isinstance(st, (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
                        walk_stmts(st.body, cur_func, p_defaults, in_if, in_except)
                        if hasattr(st, "orelse"):
                            walk_stmts(getattr(st, "orelse"), cur_func, p_defaults, in_if, in_except)
                        continue

                    # 루트 로거 핸들러 직접 교체: root.handlers = [...] / root.handlers[:] = [...]
                    if isinstance(st, ast.Assign):
                        for tgt in st.targets:
                            attr_node = tgt.value if isinstance(tgt, ast.Subscript) else tgt
                            if isinstance(attr_node, ast.Attribute) and attr_node.attr == "handlers":
                                recv = attr_node.value
                                is_root = (
                                    (isinstance(recv, ast.Name) and recv.id in root_logger_vars)
                                    or _u(recv) == "logging.root"
                                    or _is_root_getlogger(recv)
                                )
                                if is_root:
                                    hs = _handler_names(st.value, handler_vars)
                                    for h in hs:
                                        if h not in handlers_found:
                                            handlers_found.append(h)
                                    if not is_test:
                                        config_points.append({
                                            "kind": "manual", "file": rel, "line": st.lineno, "func": cur_func,
                                            "detail": f"handlers 교체({', '.join(hs) or '목록'})",
                                        })

                    # 이 문장 안의 호출 검사
                    for sub in ast.walk(st):
                        if not isinstance(sub, ast.Call):
                            continue
                        fn_s = _u(sub.func)
                        tail = _tail(sub.func)

                        # basicConfig
                        if fn_s in ("logging.basicConfig", "basicConfig"):
                            kw = {k.arg: k.value for k in sub.keywords if k.arg}
                            lv, is_const = _extract_level(kw.get("level"), p_defaults)
                            hs = _handler_names(kw["handlers"], handler_vars) if "handlers" in kw else []
                            for h in hs:
                                if h not in handlers_found:
                                    handlers_found.append(h)
                            if lv and not is_test:
                                root_level = root_level or lv
                            if is_const and lv == "DEBUG" and not is_test:
                                const_debug_points.append((rel, sub.lineno, in_if))
                            parts = [f"level={lv}" if lv else None, f"handlers={hs}" if hs else None,
                                     "format 설정" if "format" in kw else None, "force=True" if "force" in kw else None]
                            if not is_test:
                                config_points.append({
                                    "kind": "basicConfig", "file": rel, "line": sub.lineno, "func": cur_func,
                                    "detail": ", ".join(p for p in parts if p) or "기본 설정",
                                })
                            continue

                        # dictConfig / fileConfig
                        if fn_s in ("logging.config.dictConfig", "dictConfig"):
                            arg0 = sub.args[0] if sub.args else None
                            dnode = arg0 if isinstance(arg0, ast.Dict) else (dict_vars.get(arg0.id) if isinstance(arg0, ast.Name) else None)
                            detail = "딕셔너리 설정"
                            if dnode is not None:
                                lv, is_const, hs, fmts = _shallow_dict_config(dnode)
                                for h in hs:
                                    if h not in handlers_found:
                                        handlers_found.append(h)
                                if lv and not is_test:
                                    root_level = root_level or lv
                                if is_const and lv == "DEBUG" and not is_test:
                                    const_debug_points.append((rel, sub.lineno, in_if))
                                detail = ", ".join(p for p in (
                                    f"level={lv}" if lv else None,
                                    f"handlers={hs}" if hs else None,
                                    f"formatters={fmts}" if fmts else None,
                                ) if p) or detail
                            if not is_test:
                                config_points.append({"kind": "dictConfig", "file": rel, "line": sub.lineno, "func": cur_func, "detail": detail})
                            continue

                        if fn_s in ("logging.config.fileConfig", "fileConfig"):
                            if not is_test:
                                config_points.append({"kind": "fileConfig", "file": rel, "line": sub.lineno, "func": cur_func, "detail": "설정 파일 로드"})
                            continue

                        # 루트 로거 수동 설정: setLevel / addHandler
                        if isinstance(sub.func, ast.Attribute) and tail in ("setLevel", "addHandler"):
                            recv = sub.func.value
                            is_root = (
                                (isinstance(recv, ast.Name) and recv.id in root_logger_vars)
                                or _u(recv) == "logging.root"
                                or _is_root_getlogger(recv)
                            )
                            if tail == "setLevel" and sub.args:
                                lv, is_const = _extract_level(sub.args[0], p_defaults)
                                if is_const and lv == "DEBUG" and not is_test:
                                    const_debug_points.append((rel, sub.lineno, in_if))
                                if is_root:
                                    if lv and not is_test:
                                        root_level = root_level or lv
                                    if not is_test:
                                        config_points.append({
                                            "kind": "manual", "file": rel, "line": sub.lineno, "func": cur_func,
                                            "detail": f"setLevel({lv or _u(sub.args[0])})",
                                        })
                                    continue
                            elif tail == "addHandler" and is_root:
                                hs = _handler_names(sub.args[0], handler_vars) if sub.args else []
                                for h in hs:
                                    if h not in handlers_found:
                                        handlers_found.append(h)
                                if not is_test:
                                    config_points.append({
                                        "kind": "manual", "file": rel, "line": sub.lineno, "func": cur_func,
                                        "detail": f"addHandler({', '.join(hs) or '핸들러'})",
                                    })
                                continue

                        # print() in routers/services/api
                        if isinstance(sub.func, ast.Name) and sub.func.id == "print" and not is_test and _PRINT_PATH_RE.search(rel):
                            print_locs.append({"file": rel, "line": sub.lineno, "func": cur_func})
                            continue

                        # 로거 수준별 호출
                        if isinstance(sub.func, ast.Attribute) and tail in _METHOD_TO_LEVEL and not is_test:
                            recv = sub.func.value
                            recv_name = recv.id if isinstance(recv, ast.Name) else ("logging.getLogger" if _is_any_getlogger(recv) else None)
                            if recv_name and (recv_name in logger_vars or recv_name == "logging.getLogger"):
                                lvl = _METHOD_TO_LEVEL[tail]
                                bucket = levels_used[lvl]
                                bucket["count"] += 1
                                if len(bucket["locations"]) < 5:
                                    bucket["locations"].append({"file": rel, "line": sub.lineno, "func": cur_func, "logger": recv_name})
                                if in_except and tail == "error" and not _has_truthy_exc_info(sub):
                                    error_no_exc_points.append((rel, sub.lineno))

            walk_stmts(tree.body, None, {}, False, False)

    # 배포 힌트 및 LOG_LEVEL 환경변수 연결: envflow_engine 결과 재사용
    ef = envflow_engine.analyze_env_flow(root)
    deploy_hints: list[dict[str, Any]] = []
    level_from_env = False
    for d in ef.get("dockerfiles", []):
        uv_lvl = (d.get("cmd") or {}).get("uvicorn", {}).get("log_level")
        if uv_lvl:
            deploy_hints.append({"source": "dockerfile.cmd", "file": d["file"], "line": 0, "key": "--log-level", "value": uv_lvl})
    for v in ef.get("variables", []):
        if v["name"].upper() == "LOG_LEVEL":
            level_from_env = bool(v.get("read_in_code"))
            for df in v.get("defined_in", []):
                if df["kind"] in ("dockerfile.env", "dockerfile.arg", "compose.environment", "workflow.env"):
                    deploy_hints.append({
                        "source": df["kind"], "file": df["file"], "line": df["line"],
                        "service": df.get("service"), "key": "LOG_LEVEL", "value": df.get("value_preview", ""),
                    })

    # 스타일 결정 (우선순위: dictConfig > fileConfig > basicConfig > manual > none)
    kinds = {cp["kind"] for cp in config_points}
    style = next((k for k in ("dictConfig", "fileConfig", "basicConfig", "manual") if k in kinds), "none")

    # 주의사항 (LOG-001 ~ LOG-005)
    findings: list[dict[str, Any]] = []
    total_log_calls = sum(b["count"] for b in levels_used.values())
    if style == "none" and (total_log_calls >= 1 or len(print_locs) >= 1):
        first_loc = next((loc for b in levels_used.values() for loc in b["locations"]), None) or print_locs[0]
        findings.append(_finding(
            "LOG-001", "LOW", "로깅 설정이 없는데 로거/print를 씀(의심)", first_loc["file"], first_loc["line"],
            "프로젝트에 logging.basicConfig / dictConfig / 루트 로거 설정이 보이지 않는데 로거 호출이나 print()가 있습니다.",
            "Python 루트 로거의 기본 수준은 WARNING이라 설정 없이 쓴 logger.info()·logger.debug() 로그는 화면에 보이지 않습니다.",
            "앱 시작 지점에 logging.basicConfig(level=logging.INFO) 또는 setup_logging(LOG_LEVEL) 설정을 추가하세요.",
        ))

    if not level_from_env:
        seen_dbg: set[tuple[str, int]] = set()
        for fpath, ln, in_if in const_debug_points:
            if in_if or (fpath, ln) in seen_dbg:
                continue
            seen_dbg.add((fpath, ln))
            findings.append(_finding(
                "LOG-002", "MEDIUM", "수준이 DEBUG로 고정됨(의심)", fpath, ln,
                "로그 수준이 코드에 DEBUG 상수로 고정되어 있습니다.",
                "운영 환경에서도 상세한 DEBUG 로그가 대량으로 쌓여 디스크를 채우거나 민감 정보가 섞일 수 있습니다.",
                "LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO') 로 환경변수에서 로그 수준을 받도록 바꾸세요.",
            ))

    if print_locs:
        findings.append(_finding(
            "LOG-003", "LOW", "라우터/서비스에 print() 사용(의심)", print_locs[0]["file"], print_locs[0]["line"],
            f"라우터·서비스 코드에서 print() 호출이 {len(print_locs)}건 발견되었습니다.",
            "print()는 로그 수준 필터링·타임스탬프·요청 ID·JSON 포맷을 쓸 수 없어 운영 추적에 불리합니다.",
            "logger = logging.getLogger(__name__) 를 만들고 logger.info(...) / logger.warning(...) 로 바꾸세요.",
            extra={"locations": print_locs[:10]},
        ))

    seen_sw: set[tuple[str, int]] = set()
    for fpath, ln in swallow_points:
        if (fpath, ln) in seen_sw:
            continue
        seen_sw.add((fpath, ln))
        findings.append(_finding(
            "LOG-004", "LOW", "예외를 삼키는 except(의심)", fpath, ln,
            "except 블록이 pass/continue 등으로 끝나고 아무 로그도 남기지 않습니다.",
            "예외가 발생해도 흔적이 남지 않아 장애 원인을 찾기 매우 어려워집니다.",
            "최소한 logger.warning('...', exc_info=True) 또는 logger.exception('...') 으로 원인을 기록하세요.",
        ))

    seen_ne: set[tuple[str, int]] = set()
    for fpath, ln in error_no_exc_points:
        if (fpath, ln) in seen_ne:
            continue
        seen_ne.add((fpath, ln))
        findings.append(_finding(
            "LOG-005", "LOW", "예외를 logger.error()로만 남김(스택트레이스 유실 의심)", fpath, ln,
            "except 블록 안에서 exc_info=True 없이 logger.error() 를 호출하고 있습니다.",
            "예외 메시지 한 줄만 남고 어느 줄에서 터졌는지(스택트레이스)가 사라져 디버깅이 어렵습니다.",
            "logger.exception('처리 실패') 또는 logger.error('처리 실패: %s', e, exc_info=True) 를 쓰세요.",
        ))

    findings.sort(key=lambda f: (f["id"], f["file"], f["line"]))
    return {
        "summary": {
            "configured": style != "none",
            "style": style,
            "root_level": root_level,
            "level_from_env": level_from_env,
            "handlers": handlers_found,
            "structured_json": structured_json,
            "request_id": request_id,
            "logger_modules": sorted(logger_modules),
            "print_calls": len(print_locs),
        },
        "config_points": config_points,
        "levels_used": levels_used,
        "deploy_hints": deploy_hints,
        "findings": findings,
        "warnings": warnings,
    }


if __name__ == "__main__":
    target = ensure_import_paths(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())
    print(json.dumps(analyze_logging_config(target), ensure_ascii=False, indent=2))
