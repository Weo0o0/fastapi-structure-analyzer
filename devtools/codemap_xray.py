#!/usr/bin/env python3
"""
codemap_xray.py — FastAPI 구조 분석기 확장 모듈 (프로젝트 파일 트리 사이드바 + 함수 해부실)
위치: devtools/codemap_xray.py
사용 방법: python devtools/codemap_xray.py <백엔드 폴더>
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath

import local_guard  # Host 헤더 검사(DNS 리바인딩 차단) 공용 도우미
from frontend_loader import render_page, send_static  # 화면(HTML/CSS/JS)은 devtools/frontend/ 폴더의 파일입니다
from typing import Any

_SNIPPET_LIMIT = 2000


def _clip_snippet(code: str, limit: int = _SNIPPET_LIMIT) -> str:
    """표시용 코드 조각. 길이 상한을 넘으면 식별자 중간이 아니라 토큰 경계에서 자릅니다."""
    text = str(code or "")
    if len(text) <= limit:
        return text
    cut = text[:limit]
    m = re.search(r"(?s)^(.*?)[\w]+$", cut)
    if m and len(m.group(1).rstrip()) >= limit // 2:
        cut = m.group(1)
    return cut.rstrip() + "…"


THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

try:
    import codemap
    import envflow_engine
except ImportError as exc:
    print(f"⚠️ 같은 폴더({THIS_DIR})에 codemap.py가 있어야 합니다: {exc}", file=sys.stderr)
    sys.exit(1)

codemap.IGNORE_FILES.add(Path(__file__).name)
codemap.IGNORE_DIRS.add("devtools")

BINARY_EXTS = {
    ".db", ".sqlite", ".sqlite3", ".pyc", ".pyo", ".so", ".dll", ".exe",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".tar", ".pcap",
}
ENV_LINE_RE = re.compile(r"^(\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*)(.+)$")


# ---------------------------------------------------------------------------
# 프로젝트 파일 트리 빌더 & 비파이썬 설정 파일 안전 뷰어
# ---------------------------------------------------------------------------
def _pick_file_icon(name: str, ext: str) -> str:
    low = name.lower()
    if ext == ".py":
        return "🐍"
    if low.startswith(".env"):
        return "🔐"
    if "docker" in low:
        return "🐳"
    if ext in (".db", ".sqlite", ".sqlite3", ".sql"):
        return "🗄️"
    if ext in (".ini", ".toml", ".yaml", ".yml", ".json", ".cfg"):
        return "⚙️"
    if ext in (".md", ".txt", ".rst"):
        return "📝"
    if ext in (".sh", ".ps1"):
        return "💻"
    if ext in (".html", ".css", ".js", ".ts"):
        return "🌐"
    return "📄"


def build_file_tree(root: Path, proj_data: dict[str, Any] | None = None) -> dict[str, Any]:
    if proj_data is None:
        proj_data = codemap.scan_project(root)

    py_meta = {f["path"]: f for f in proj_data["files"]}
    ignore_dirs = set(codemap.IGNORE_DIRS) | {".DS_Store", "devtools"}
    ignore_files = set(codemap.IGNORE_FILES) | {".DS_Store"}

    def walk_dir(dir_path: Path, depth: int = 0) -> dict[str, Any]:
        rel = "" if dir_path == root else dir_path.relative_to(root).as_posix()
        children: list[dict[str, Any]] = []
        file_count = 0

        try:
            entries = list(dir_path.iterdir())
        except OSError:
            entries = []

        dirs = sorted(
            [e for e in entries if e.is_dir() and e.name not in ignore_dirs and not e.name.endswith(".egg-info") and not e.name.startswith(".")],
            key=lambda p: p.name.lower(),
        )
        files = sorted(
            [e for e in entries if e.is_file() and e.name not in ignore_files],
            key=lambda p: p.name.lower(),
        )

        for d in dirs:
            if depth < 8:
                sub = walk_dir(d, depth + 1)
                if sub["count"] > 0 or d.name in ("app", "routers", "models", "schemas", "migrations", "tests"):
                    children.append(sub)
                    file_count += sub["count"]

        for f in files:
            f_rel = f.relative_to(root).as_posix()
            ext = f.suffix.lower()
            meta = py_meta.get(f_rel)
            children.append({
                "type": "file",
                "name": f.name,
                "path": f_rel,
                "ext": ext,
                "icon": _pick_file_icon(f.name, ext),
                "is_py": ext == ".py",
                "is_binary": ext in BINARY_EXTS,
                "role": meta["role"] if meta else "",
                "role_label": meta["role_label"] if meta else "",
                "color": meta["color"] if meta else "#64748B",
                "lines": meta["lines"] if meta else 0,
                "endpoints": len(meta["endpoints"]) if meta else 0,
                "models": len(meta["models"]) if meta else 0,
                "mtime_tier": meta["mtime_tier"] if meta else "old",
            })
            file_count += 1

        return {
            "type": "dir",
            "name": root.name if not rel else dir_path.name,
            "path": rel,
            "count": file_count,
            "children": children,
        }

    return walk_dir(root)


def read_safe_text_file(root: Path, rel_path: str) -> dict[str, Any]:
    target = (root / rel_path).resolve()
    target.relative_to(root.resolve())
    if not target.is_file():
        return {"error": "파일을 찾을 수 없습니다."}

    size = target.stat().st_size
    ext = target.suffix.lower()
    if ext in BINARY_EXTS:
        return {
            "path": rel_path,
            "is_binary": True,
            "size": size,
            "content": f"[바이너리 파일입니다 ({size:,} bytes) — 텍스트 미리보기를 지원하지 않습니다.]",
        }

    raw_bytes = target.read_bytes()[:200_000]
    if b"\x00" in raw_bytes[:2048]:
        return {
            "path": rel_path,
            "is_binary": True,
            "size": size,
            "content": f"[바이너리 데이터 감지 ({size:,} bytes) — 텍스트 미리보기를 건너뜁니다.]",
        }

    text = raw_bytes.decode("utf-8", errors="replace")
    if size > 200_000:
        text += "\n\n... (200KB 초과분 생략됨)"

    if target.name.lower().startswith(".env"):
        masked_lines = []
        for ln in text.splitlines():
            m = ENV_LINE_RE.match(ln)
            masked_lines.append(f"{m.group(1)}[MASKED]" if m else ln)
        text = "\n".join(masked_lines)
    else:
        text = envflow_engine.mask_config_text(text, target.name)
        text = codemap.mask_code_secrets(text)

    return {"path": rel_path, "is_binary": False, "size": size, "content": text}


# ---------------------------------------------------------------------------
# 함수 해부실(X-Ray) 분석 엔진
# ---------------------------------------------------------------------------
def _u(node: ast.AST | None) -> str:
    return codemap.safe_unparse(node)


def _line_slice(lines: list[str], start: int, end: int) -> list[dict[str, Any]]:
    s = max(1, start)
    e = min(len(lines), end)
    return [{"no": i, "text": lines[i - 1]} for i in range(s, e + 1)]


def _extract_http_status(node: ast.AST) -> str:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            fname = _u(sub.func).split(".")[-1]
            if fname == "HTTPException":
                if sub.args:
                    return _u(sub.args[0])
                for kw in sub.keywords:
                    if kw.arg == "status_code":
                        return _u(kw.value)
    return ""


def _contains_raise(stmts: list[ast.stmt]) -> tuple[bool, str]:
    for st in stmts:
        for sub in ast.walk(st):
            if isinstance(sub, ast.Raise):
                return True, _extract_http_status(sub)
    return False, ""


def _guess_sample_value(name: str, type_str: str, schema_map: dict[str, dict[str, Any]]) -> tuple[str, str]:
    low_name = name.lower()
    clean_type = type_str.strip()

    if "Session" in clean_type or "AsyncSession" in clean_type or low_name in ("db", "session"):
        return "<열린 DB 세션 (Session)>", "DB 연결"
    if "Request" in clean_type:
        return "<HTTP 요청 객체>", "요청"
    if clean_type in schema_map:
        fields = schema_map[clean_type].get("fields", [])
        sample_pairs = []
        for f in fields[:4]:
            v, _ = _guess_sample_value(f["name"], f["type"], {})
            sample_pairs.append(f"{f['name']}={v}")
        return f"{clean_type}({', '.join(sample_pairs)})", f"검증 완료 스키마({clean_type})"

    if "int" in clean_type.lower():
        if "price" in low_name or "amount" in low_name:
            return "18000", "int"
        if "skip" in low_name or "offset" in low_name:
            return "0", "int"
        if "limit" in low_name or "size" in low_name:
            return "10", "int"
        return "1", "int"
    if "float" in clean_type.lower():
        return "4.5", "float"
    if "bool" in clean_type.lower():
        return "True", "bool"
    if "str" in clean_type.lower():
        if "email" in low_name:
            return '"user@example.com"', "str"
        if "title" in low_name:
            return '"파이썬 백엔드 입문"', "str"
        if "author" in low_name or "name" in low_name:
            return '"김개발"', "str"
        if "isbn" in low_name:
            return '"978-89-12345-67-8"', "str"
        if "pass" in low_name or "pw" in low_name:
            return '"[MASKED]"', "str"
        return f'"{name}_샘플"', "str"
    if "list" in clean_type.lower():
        return "[]", "list"
    if "dict" in clean_type.lower():
        return "{}", "dict"
    return f"<{name} 값>", clean_type or "Any"


def _find_target_function(tree: ast.AST, func_name: str, lineno: int) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    candidates = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not candidates:
        return None
    if not func_name:
        return candidates[0]
    matched = [c for c in candidates if c.name == func_name]
    if not matched:
        return candidates[0]
    if lineno:
        matched.sort(key=lambda c: abs(c.lineno - lineno))
    return matched[0]


def build_flowchart(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    seq = 1

    def add_node(kind: str, title: str, detail: str, code: str, line: int, path_type: str = "both", extra: dict[str, Any] | None = None):
        nonlocal seq
        item = {
            "id": f"n{seq}", "step": seq, "kind": kind, "title": title,
            "detail": detail, "code": _clip_snippet(code), "line": line, "path_type": path_type,
        }
        if extra:
            item.update(extra)
        nodes.append(item)
        seq += 1

    params = [a.arg for a in fn.args.args if a.arg not in ("self", "cls")]
    param_txt = ", ".join(params) if params else "(입력 인자 없음)"
    add_node(
        "input", f"📥 함수 입구: {fn.name}() 시작", f"전달받는 재료: {param_txt}",
        f"{'async ' if isinstance(fn, ast.AsyncFunctionDef) else ''}def {fn.name}({param_txt}):", fn.lineno, "both",
    )

    def describe_expr_ko(expr_s: str) -> tuple[str, str]:
        if any(k in expr_s for k in (".query(", "select(", ".execute(", ".scalars(", ".get(")):
            return "db", "DB에서 조건에 맞는 데이터를 조회합니다."
        if ".model_dump(" in expr_s or ".dict(" in expr_s:
            return "assign", "Pydantic 입력 스키마를 파이썬 딕셔너리(dict)로 변환합니다."
        if "**" in expr_s:
            return "assign", "딕셔너리 필드를 자동으로 펼쳐 새 객체를 조립합니다."
        return "assign", "계산·호출 결과를 변수 상자에 담아 다음 단계에서 씁니다."

    def walk_body(stmts: list[ast.stmt], inherited_path: str = "both", depth: int = 0):
        for st in stmts:
            if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
                continue
            if isinstance(st, ast.If):
                cond = _u(st.test)
                has_raise, status_code = _contains_raise(st.body)
                if has_raise:
                    sc_label = f" ({status_code} 에러)" if status_code else ""
                    add_node(
                        "branch", f"🔍 방어 검문: if {cond}",
                        f"조건이 참이면 실행을 즉시 중단{sc_label}하고, 정상 통과하면 아래로 계속 진행합니다.",
                        f"if {cond}:", st.lineno, "both",
                        {"is_guard": True, "yes_label": f"🔴 참(True) ➔ 즉시 에러 중단{sc_label}", "no_label": "🟢 거짓(False) ➔ 정상 통과"},
                    )
                    if depth < 2:
                        walk_body(st.body, "error", depth + 1)
                        if st.orelse:
                            walk_body(st.orelse, "happy", depth + 1)
                else:
                    add_node(
                        "branch", f"🔍 조건 갈림길: if {cond}", "조건의 참/거짓에 따라 실행할 코드가 나뉩니다.",
                        f"if {cond}:", st.lineno, inherited_path,
                        {"is_guard": False, "yes_label": "참(True) 경로", "no_label": "거짓(False) 경로" if st.orelse else "건너뜀"},
                    )
                    if depth < 2:
                        walk_body(st.body, inherited_path, depth + 1)
                        if st.orelse:
                            walk_body(st.orelse, inherited_path, depth + 1)
            elif isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
                title = f"🔁 반복문: while {_u(st.test)}" if isinstance(st, ast.While) else f"🔁 반복문: for {_u(st.target)} in {_u(st.iter)}"
                detail = "조건이 참인 동안 안쪽 코드를 반복 실행합니다." if isinstance(st, ast.While) else f"{_u(st.iter)} 목록에서 항목을 하나씩 꺼내 처리합니다."
                add_node("loop", title, detail, _u(st).splitlines()[0], st.lineno, inherited_path)
                if depth < 1:
                    walk_body(st.body, inherited_path, depth + 1)
            elif isinstance(st, ast.Try):
                add_node("try", "🛡️ 예외 안전망 (try / except)", "오류가 나도 except 구역으로 안전하게 복구합니다.", "try: ... except ...", st.lineno, inherited_path)
                if depth < 2:
                    walk_body(st.body, "happy", depth + 1)
                    for h in st.handlers:
                        h_type = _u(h.type) if h.type else "Exception"
                        add_node("branch", f"🧯 에러 포착: except {h_type}", "오류 발생 시 복구를 수행합니다.", f"except {h_type}:", h.lineno, "error")
                        walk_body(h.body, "error", depth + 1)
            elif isinstance(st, ast.Raise):
                sc = _extract_http_status(st)
                add_node("raise", f"🚨 에러 중단 ({sc or 'raise'})", "함수 실행을 즉시 멈추고 실패 응답을 돌려줍니다.", _u(st), st.lineno, "error")
            elif isinstance(st, ast.Return):
                ret_s = _u(st.value) if st.value else "None"
                add_node("return", f"📤 최종 결과 반환: {ret_s[:42]}", "정상 처리를 마치고 결과를 반환합니다.", f"return {ret_s}", st.lineno, "happy" if inherited_path == "both" else inherited_path)
            elif isinstance(st, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                code_s = _u(st)
                target_s = ", ".join(_u(t) for t in st.targets) if isinstance(st, ast.Assign) else _u(st.target)
                val_s = _u(st.value) if st.value else ""
                kind, detail = describe_expr_ko(val_s)
                add_node(kind, f"{'🗄️' if kind == 'db' else '📦'} {target_s} 준비", detail, code_s, st.lineno, inherited_path)
            elif isinstance(st, ast.Expr):
                code_s = _u(st)
                if ".commit(" in code_s:
                    add_node("db", "💾 DB 영구 저장 (commit)", "대기열의 변경사항을 실제 DB에 확정 반영합니다.", code_s, st.lineno, inherited_path)
                elif ".rollback(" in code_s:
                    add_node("db", "↩️ DB 되돌리기 (rollback)", "오류로 인해 DB 변경을 취소합니다.", code_s, st.lineno, "error")
                elif ".refresh(" in code_s:
                    add_node("db", "🔄 DB 최신값 동기화 (refresh)", "DB가 자동 발급한 id·시간 값을 객체에 다시 채웁니다.", code_s, st.lineno, inherited_path)
                elif ".add(" in code_s:
                    add_node("db", "➕ DB 저장 대기열 추가 (add)", "새 모델 객체를 세션 장바구니에 올립니다.", code_s, st.lineno, inherited_path)
                elif ".delete(" in code_s:
                    add_node("db", "🗑️ DB 삭제 예약 (delete)", "대상 행을 삭제 대기열에 올립니다.", code_s, st.lineno, inherited_path)
                else:
                    add_node("call", f"📞 동작 실행: {code_s[:36]}", "내부 함수 또는 메서드를 호출합니다.", code_s, st.lineno, inherited_path)

    walk_body(fn.body)
    return nodes


def build_simulation(fn: ast.FunctionDef | ast.AsyncFunctionDef, schema_map: dict[str, dict[str, Any]], model_names: set[str]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    mem: dict[str, dict[str, str]] = {}

    def snapshot(line: int, title: str, explanation: str, code: str, changed_keys: list[str], status: str = "normal"):
        boxes = [{"name": k, "value": v["value"], "type": v["type"], "note": v["note"], "changed": k in changed_keys} for k, v in mem.items()]
        steps.append({"idx": len(steps), "line": line, "title": title, "explanation": explanation, "code": _clip_snippet(code), "status": status, "memory": boxes})

    args_list = fn.args.args
    defaults_pad = [None] * (len(args_list) - len(fn.args.defaults)) + list(fn.args.defaults)
    init_keys: list[str] = []
    for arg, dval in zip(args_list, defaults_pad):
        if arg.arg in ("self", "cls"):
            continue
        ann = _u(arg.annotation)
        d_str = _u(dval) if dval else ""
        if "Depends(" in d_str or "Depends(" in ann:
            val, typ = ("<열린 DB 세션 (Session)>", "Depends 주입") if "db" in arg.arg.lower() else (f"<{d_str} 결과값>", "Depends 주입")
            note = "함수 실행 전 FastAPI가 자동 준비"
        else:
            val, typ = _guess_sample_value(arg.arg, ann, schema_map)
            note = "클라이언트 요청으로 들어온 입력값"
        mem[arg.arg] = {"value": val, "type": typ, "note": note}
        init_keys.append(arg.arg)

    snapshot(fn.lineno, f"① 함수 호출 & 입력 상자 세팅 ({fn.name})", "요청이 들어오면 매개변수 상자들에 실제 값과 Depends 객체가 먼저 채워집니다.", f"def {fn.name}({', '.join(init_keys)}):", init_keys)

    pending_db_vars: list[str] = []
    for st in fn.body:
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
            continue
        code_s = _u(st).splitlines()[0]
        if isinstance(st, (ast.Assign, ast.AnnAssign)):
            t_name = _u(st.targets[0]) if isinstance(st, ast.Assign) else _u(st.target)
            val_node = st.value
            val_s = _u(val_node) if val_node else ""
            base_var = t_name.split(".")[0]
            if "." in t_name and base_var in mem:
                attr = t_name.split(".", 1)[1]
                mem[base_var]["note"] = f"'{attr}' 필드가 새 값으로 수정됨 (commit 전)"
                snapshot(st.lineno, f"✏️ 객체 필드 수정 ({t_name})", f"{base_var} 객체의 '{attr}' 값을 `{val_s}`로 변경했습니다.", code_s, [base_var])
                continue
            called_cls = _u(val_node.func).split(".")[-1] if isinstance(val_node, ast.Call) else ""
            if called_cls in model_names:
                mem[t_name] = {"value": f"{called_cls}(id=None, ...)", "type": f"DB 모델({called_cls})", "note": "메모리에 새 행 객체 생성됨 (저장 전)"}
                snapshot(st.lineno, f"🧱 새 DB 모델 객체 생성 ({t_name})", f"입력 데이터로 DB 모델 객체 `{called_cls}`를 메모리에 생성했습니다.", code_s, [t_name])
            elif any(k in val_s for k in (".all()", ".scalars().all()")):
                mem[t_name] = {"value": "[<항목 id=1>, <항목 id=2>, ...]", "type": "list[Model]", "note": "DB 목록 조회 결과"}
                snapshot(st.lineno, f"🔍 DB 목록 조회 ({t_name})", "조건에 맞는 여러 행을 리스트에 담았습니다.", code_s, [t_name], "db")
            elif any(k in val_s for k in (".first()", ".one_or_none()", ".scalar_one_or_none()", ".get(")):
                mem[t_name] = {"value": "<조회된 객체 id=1> (없으면 None)", "type": "Model | None", "note": "DB 단건 조회 결과"}
                snapshot(st.lineno, f"🔍 DB 단건 조회 ({t_name})", "일치하는 맨 앞 1건을 조회해 담았습니다(없으면 None).", code_s, [t_name], "db")
            else:
                mem[t_name] = {"value": f"<{val_s[:42]} 결과>", "type": "결과값", "note": "계산/호출 결과 저장"}
                snapshot(st.lineno, f"📦 변수 저장 ({t_name})", f"`{val_s[:50]}` 결과를 `{t_name}` 상자에 저장합니다.", code_s, [t_name])
        elif isinstance(st, ast.Expr):
            if ".add(" in code_s:
                m_arg = code_s.split(".add(", 1)[1].rstrip(")")
                pending_db_vars.append(m_arg)
                if m_arg in mem:
                    mem[m_arg]["note"] = "🛒 DB 저장 대기열(장바구니)에 올라감"
                snapshot(st.lineno, "➕ DB 장바구니 담기 (add)", f"`{m_arg}`를 DB 세션 대기열에 올렸습니다.", code_s, [m_arg] if m_arg in mem else [], "db")
            elif ".delete(" in code_s:
                m_arg = code_s.split(".delete(", 1)[1].rstrip(")")
                if m_arg in mem:
                    mem[m_arg]["note"] = "🗑️ DB 삭제 예약됨"
                snapshot(st.lineno, "🗑️ DB 삭제 예약 (delete)", f"`{m_arg}` 삭제를 예약했습니다.", code_s, [m_arg] if m_arg in mem else [], "db")
            elif ".commit(" in code_s:
                changed = [v for v in mem if v in pending_db_vars or "수정됨" in mem[v]["note"] or "삭제 예약" in mem[v]["note"]]
                for v in changed:
                    mem[v]["note"] = "💾 실제 DB에 영구 확정(COMMIT) 완료!"
                snapshot(st.lineno, "💾 DB 영구 확정 (commit)", "대기열의 변경 작업을 실제 DB에 영구 저장했습니다.", code_s, changed, "db")
            elif ".refresh(" in code_s:
                m_arg = code_s.split(".refresh(", 1)[1].rstrip(")")
                if m_arg in mem:
                    mem[m_arg]["value"] = mem[m_arg]["value"].replace("id=None", "id=1")
                    mem[m_arg]["note"] = "🔄 DB가 발급한 id=1 동기화 완료!"
                snapshot(st.lineno, "🔄 최신값 동기화 (refresh)", f"DB가 자동 발급한 id·시간 값을 `{m_arg}`에 채웠습니다.", code_s, [m_arg] if m_arg in mem else [], "db")
        elif isinstance(st, ast.If):
            cond = _u(st.test)
            has_raise, sc = _contains_raise(st.body)
            snapshot(st.lineno, f"{'🛡️ 안전 검문 통과' if has_raise else '🔍 조건 분기'} (if {cond})", f"조건 `{cond}`를 검사합니다." + (f" 참이면 HTTP {sc or '에러'}로 중단됩니다." if has_raise else ""), f"if {cond}:", [], "guard" if has_raise else "normal")
        elif isinstance(st, ast.Return):
            ret_s = _u(st.value) if st.value else "None"
            snapshot(st.lineno, f"📤 최종 응답 반환 (return {ret_s[:30]})", f"`{ret_s}` 값을 호출자/JSON 응답으로 반환합니다.", f"return {ret_s}", [ret_s] if ret_s in mem else [], "return")
    return steps


def _flatten_chain(call: ast.Call) -> list[str]:
    parts: list[str] = []
    cur: ast.AST = call
    while isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
        args_txt = ", ".join([_u(a) for a in cur.args] + [f"{k.arg}={_u(k.value)}" for k in cur.keywords if k.arg])
        parts.append(f".{cur.func.attr}({args_txt})")
        cur = cur.func.value
    parts.append(_u(cur))
    parts.reverse()
    return parts


def dissect_oneliners(fn: ast.FunctionDef | ast.AsyncFunctionDef, lines: list[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    seen_keys: set[tuple[int, str]] = set()

    def add_item(line: int, kind: str, title: str, summary: str, breakdown: list[str], expanded: str):
        if (line, kind) in seen_keys:
            return
        seen_keys.add((line, kind))
        raw_line = lines[line - 1].strip() if 1 <= line <= len(lines) else ""
        results.append({"line": line, "kind": kind, "title": title, "original": raw_line, "summary": summary, "breakdown": breakdown, "expanded": expanded})

    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg is None:
                    cls_name, src_expr = _u(node.func), _u(kw.value)
                    add_item(
                        node.lineno, "unpack", "딕셔너리 포장지 뜯어 넘기기 (** 언패킹)",
                        f"`**`는 딕셔너리 안의 모든 `키: 값`을 자동으로 펼쳐 `{cls_name}(...)`의 인자로 한꺼번에 넘겨줍니다.",
                        [f"① `{src_expr}` 실행 ➔ 딕셔너리 생성", "② `**`로 중괄호를 풀어 이름표별 인자로 전개", f"③ `{cls_name}(...)`에 자동 전달"],
                        f"data = {src_expr}\nresult = {cls_name}(\n    title=data['title'],\n    # ... 나머지 모든 키 자동 전달\n)",
                    )
            chain = _flatten_chain(node)
            if len(chain) >= 3:
                step_ko, exp_lines = [], [f"step1 = {chain[0]}"]
                for i, seg in enumerate(chain[1:], start=2):
                    mname = seg.split("(", 1)[0].lstrip(".")
                    hint = {"query": "대상 DB 테이블 선택", "filter": "WHERE 조건 필터", "filter_by": "키=값 조건 필터", "where": "WHERE 조건 필터", "order_by": "정렬 기준 지정", "offset": "앞 N개 건너뛰기", "limit": "최대 N개 제한", "first": "맨 앞 1개 꺼내기(없으면 None)", "all": "전체 리스트 꺼내기", "scalars": "ORM 모델 객체 추출", "options": "연관 테이블 미리 로드(N+1 방지)", "execute": "SQL 쿼리 실행", "count": "개수 세기"}.get(mname, f"`{mname}` 실행")
                    step_ko.append(f"단계 {i-1}: `{seg}` ➔ {hint}")
                    exp_lines.append(f"step{i} = step{i-1}{seg}")
                add_item(node.lineno, "chain", f"메서드 기차 연결 ({len(chain)-1}단계 체이닝)", "점(`.`)으로 여러 메서드를 왼쪽에서 오른쪽 순서대로 이어 붙인 문법입니다.", [f"출발점: `{chain[0]}`"] + step_ko, "\n".join(exp_lines))
        elif isinstance(node, ast.ListComp):
            elt, gen = _u(node.elt), node.generators[0]
            tgt, itr, conds = _u(gen.target), _u(gen.iter), [_u(c) for c in gen.ifs]
            cond_line = f"\n    if {' and '.join(conds)}:\n        result.append({elt})" if conds else f"\n    result.append({elt})"
            add_item(node.lineno, "listcomp", "한 줄 리스트 압축문 (List Comprehension)", "`for`문과 `.append()`를 대괄호 한 줄로 압축한 문법입니다.", [f"① `{itr}`에서 `{tgt}`를 하나씩 꺼냄", f"② `{elt}` 값을 만들어 새 리스트에 수집"], f"result = []\nfor {tgt} in {itr}:{cond_line}")
        elif isinstance(node, ast.IfExp):
            body_s, test_s, else_s = _u(node.body), _u(node.test), _u(node.orelse)
            add_item(node.lineno, "ternary", "한 줄 조건 선택식 (삼항 연산자)", f"조건 `{test_s}`가 참이면 왼쪽, 거짓이면 오른쪽 값을 선택합니다.", [f"① `{test_s}` 검사", f"② 참 ➔ `{body_s}` / 거짓 ➔ `{else_s}`"], f"if {test_s}:\n    value = {body_s}\nelse:\n    value = {else_s}")
        elif isinstance(node, ast.Lambda):
            add_item(node.lineno, "lambda", "이름 없는 1회용 미니 함수 (lambda)", "짧은 한 줄짜리 함수를 즉석에서 만듭니다.", [f"입력 `{_u(node.args)}` ➔ 반환 `{_u(node.body)}`"], f"def temp_func({_u(node.args)}):\n    return {_u(node.body)}")

    results.sort(key=lambda x: x["line"])
    return results


def translate_orm_to_sql(fn: ast.FunctionDef | ast.AsyncFunctionDef, model_to_table: dict[str, str]) -> list[dict[str, Any]]:
    translations: list[dict[str, Any]] = []
    seen_lines: set[int] = set()

    def tbl(m: str) -> str:
        c = m.split(".")[-1]
        return model_to_table.get(c, c.lower() + "s")

    def add_sql(line: int, op: str, orm: str, sql: str, meaning: str):
        if line not in seen_lines:
            seen_lines.add(line)
            translations.append({"line": line, "op": op, "orm": orm[:130], "sql": sql, "meaning": meaning})

    var_model: dict[str, str] = {}
    mutated_vars: set[str] = set()
    for st in ast.walk(fn):
        if isinstance(st, ast.Assign) and isinstance(st.value, ast.Call):
            cname = _u(st.value.func).split(".")[-1]
            if cname in model_to_table and isinstance(st.targets[0], ast.Name):
                var_model[st.targets[0].id] = cname
        elif isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Attribute) and isinstance(st.targets[0].value, ast.Name):
            mutated_vars.add(st.targets[0].value.id)

    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        code_s = _u(node)
        if ".query(" in code_s:
            chain = _flatten_chain(node)
            if any(c.startswith(".query(") for c in chain):
                q_seg = next(c for c in chain if c.startswith(".query("))
                tname = tbl(q_seg[7:-1].split(",")[0].strip())
                where_parts, order_part, limit_part, offset_part, is_count, is_delete = [], "", "", "", False, False
                for seg in chain:
                    if seg.startswith(".filter("): where_parts.append(seg[8:-1].replace("==", "="))
                    elif seg.startswith(".filter_by("): where_parts.append(seg[11:-1].replace(",", " AND "))
                    elif seg.startswith(".order_by("): order_part = f" ORDER BY {seg[10:-1]}"
                    elif seg.startswith(".offset("): offset_part = f" OFFSET {seg[8:-1]}"
                    elif seg.startswith(".limit("): limit_part = f" LIMIT {seg[7:-1]}"
                    elif seg == ".first()": limit_part = limit_part or " LIMIT 1"
                    elif seg == ".count()": is_count = True
                    elif seg.startswith(".delete("): is_delete = True
                w_sql = f" WHERE {' AND '.join(where_parts)}" if where_parts else ""
                if is_delete: add_sql(node.lineno, "DELETE", code_s, f"DELETE FROM {tname}{w_sql};", f"`{tname}` 테이블에서 조건 일치 행을 삭제합니다.")
                elif is_count: add_sql(node.lineno, "SELECT", code_s, f"SELECT COUNT(*) FROM {tname}{w_sql};", f"`{tname}` 테이블의 행 개수를 셉니다.")
                else: add_sql(node.lineno, "SELECT", code_s, f"SELECT * FROM {tname}{w_sql}{order_part}{limit_part}{offset_part};", f"`{tname}` 테이블에서 데이터를 조회합니다.")
                continue
        if code_s.startswith("select("):
            chain = _flatten_chain(node)
            tname = tbl(chain[0][7:-1].split(",")[0].strip())
            where_parts, order_part, limit_part, offset_part, eager = [], "", "", "", ""
            for seg in chain[1:]:
                if seg.startswith(".where("): where_parts.append(seg[7:-1].replace("==", "="))
                elif seg.startswith(".order_by("): order_part = f" ORDER BY {seg[10:-1]}"
                elif seg.startswith(".offset("): offset_part = f" OFFSET {seg[8:-1]}"
                elif seg.startswith(".limit("): limit_part = f" LIMIT {seg[7:-1]}"
                elif "selectinload(" in seg or "joinedload(" in seg: eager = " (+ 연관 테이블 미리 조회: N+1 방지)"
            w_sql = f" WHERE {' AND '.join(where_parts)}" if where_parts else ""
            add_sql(node.lineno, "SELECT", code_s, f"SELECT {tname}.* FROM {tname}{w_sql}{order_part}{limit_part}{offset_part};", f"`{tname}` 테이블 조회 쿼리를 생성합니다{eager}.")
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get" and len(node.args) >= 2:
            m_arg, pk_arg = _u(node.args[0]), _u(node.args[1])
            if m_arg.split(".")[-1] in model_to_table or (m_arg and m_arg[0].isupper()):
                tname = tbl(m_arg)
                add_sql(node.lineno, "SELECT", code_s, f"SELECT * FROM {tname} WHERE id = :{pk_arg} LIMIT 1;", f"`{tname}` 테이블에서 PK로 단건 1줄을 조회합니다.")
                continue
        if isinstance(node.func, ast.Attribute):
            attr = node.func.attr
            if attr == "add" and node.args:
                arg0 = _u(node.args[0])
                tname = tbl(var_model.get(arg0, arg0))
                add_sql(node.lineno, "INSERT", code_s, f"INSERT INTO {tname} (...) VALUES (...);", f"`{tname}` 테이블에 새 행 추가를 대기열에 등록합니다.")
            elif attr == "delete" and node.args:
                arg0 = _u(node.args[0])
                tname = tbl(var_model.get(arg0, arg0))
                add_sql(node.lineno, "DELETE", code_s, f"DELETE FROM {tname} WHERE id = :{arg0}_id;", f"`{tname}` 테이블에서 행 삭제를 예약합니다.")
            elif attr == "commit":
                add_sql(node.lineno, "TX", code_s, "COMMIT;", "대기열의 INSERT/UPDATE/DELETE를 실제 DB에 영구 확정합니다." + (" (속성 수정 UPDATE 포함)" if mutated_vars else ""))
            elif attr == "rollback":
                add_sql(node.lineno, "TX", code_s, "ROLLBACK;", "오류 발생으로 현재 트랜잭션의 변경을 전부 되돌립니다.")
            elif attr == "refresh" and node.args:
                arg0 = _u(node.args[0])
                tname = tbl(var_model.get(arg0, arg0))
                add_sql(node.lineno, "SELECT", code_s, f"SELECT * FROM {tname} WHERE id = :{arg0}_id;", f"DB가 자동 발급한 최신 컬럼 값(id 등)을 `{arg0}`에 다시 채웁니다.")

    translations.sort(key=lambda x: x["line"])
    return translations


def build_call_relay(root: Path, rel_path: str, fn: ast.FunctionDef | ast.AsyncFunctionDef, proj_data: dict[str, Any]) -> list[dict[str, Any]]:
    fn_index: dict[str, list[dict[str, Any]]] = {}
    file_role_map = {f["path"]: (f["role_label"], f["color"]) for f in proj_data["files"]}
    file_sources: dict[str, list[str]] = {}

    for f in proj_data["files"]:
        fp = root / f["path"]
        if not fp.is_file():
            continue
        safe_src = codemap.mask_code_secrets(fp.read_text(encoding="utf-8", errors="replace"))
        file_sources[f["path"]] = safe_src.splitlines()
        try:
            tree = ast.parse(safe_src)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end_ln = getattr(node, "end_lineno", node.lineno + 10)
                doc = (ast.get_docstring(node) or "").splitlines()[0] if ast.get_docstring(node) else ""
                fn_index.setdefault(node.name, []).append({
                    "name": node.name, "file": f["path"], "line": node.lineno, "end_line": end_ln,
                    "doc": doc, "role_label": file_role_map.get(f["path"], ("모듈", "#94A3B8"))[0],
                    "color": file_role_map.get(f["path"], ("모듈", "#94A3B8"))[1], "node": node,
                })

    def extract_called_names(target_fn: ast.AST) -> list[tuple[str, int]]:
        found, seen_local = [], set()
        for sub in ast.walk(target_fn):
            if isinstance(sub, ast.Call):
                cname = _u(sub.func).split(".")[-1]
                if cname and cname not in seen_local:
                    seen_local.add(cname)
                    found.append((cname, sub.lineno))
        return found

    relay_items: list[dict[str, Any]] = []
    visited: set[tuple[str, str]] = {(rel_path, fn.name)}
    for cname, call_line in extract_called_names(fn):
        matches = fn_index.get(cname, [])
        if not matches:
            continue
        picked = next((m for m in matches if m["file"] != rel_path), matches[0])
        key = (picked["file"], picked["name"])
        if key in visited:
            continue
        visited.add(key)
        src_lines = file_sources.get(picked["file"], [])
        snippet = "\n".join(src_lines[picked["line"] - 1 : min(picked["end_line"], picked["line"] + 34)])
        sub_calls = []
        for sub_name, _ in extract_called_names(picked["node"]):
            sub_m = fn_index.get(sub_name, [])
            if sub_m and (sub_m[0]["file"], sub_m[0]["name"]) != key:
                sub_calls.append({"name": sub_m[0]["name"], "file": sub_m[0]["file"], "line": sub_m[0]["line"]})
        relay_items.append({
            "call_line": call_line, "name": picked["name"], "file": picked["file"], "line": picked["line"],
            "role_label": picked["role_label"], "color": picked["color"],
            "doc": picked["doc"] or f"{picked['file']}에 정의된 내부 호출 함수",
            "code": snippet, "sub_calls": sub_calls[:4],
        })

    relay_items.sort(key=lambda x: x["call_line"])
    return relay_items


# ---------------------------------------------------------------------------
# 코드 강의(참조 추적): 줄마다 읽는 변수·참조하는 정의(다른 파일 포함)를 단계별로 보여 줍니다.
# 분석 대상은 import/실행하지 않고, 프로젝트 안 .py 파일만 ast.parse로 읽습니다.
# ---------------------------------------------------------------------------
_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
_DEP_CALLS = {"Depends", "Security"}
_IDENT_RE = re.compile(r"[A-Za-z_]\w*")


def _lit(node: ast.AST | None) -> Any:
    return node.value if isinstance(node, ast.Constant) else None


def _sample_val(type_str: str, name: str = "", default_val: Any = None) -> Any:
    if default_val is not None:
        return default_val
    low = (type_str + " " + name).lower()
    if "bool" in low:
        return True
    if "int" in low or any(k in low for k in ("id", "price", "skip", "limit")):
        return 0 if "skip" in low else 10 if "limit" in low else 18000 if "price" in low else 1
    if "float" in low:
        return 4.5
    if "isbn" in low:
        return "978-89-12345-67-8"
    if "email" in low:
        return "user@example.com"
    if "pass" in low or "secret" in low or "token" in low:
        return "[MASKED]"
    if "author" in low or "user" in low:
        return "김개발"
    if "title" in low or "name" in low:
        return "파이썬 백엔드 입문"
    return f"sample_{name or 'val'}"


def _dep_call_target(node: ast.AST | None) -> str | None:
    """Depends(x) / Security(x) 호출에서 대상 이름(또는 빈 문자열)을 꺼냅니다."""
    if not (isinstance(node, ast.Call) and _u(node.func).split(".")[-1] in _DEP_CALLS):
        return None
    dep = _u(node.args[0]) if node.args else ""
    for kw in node.keywords:
        if kw.arg == "dependency":
            dep = _u(kw.value)
    return dep


def _annotated_parts(node: ast.AST | None) -> dict[str, Any] | None:
    """Annotated[T, Depends(x)] → {inner_type: T, dep: x | "" (Depends()) | None (Depends 없음)}"""
    if not (isinstance(node, ast.Subscript) and _u(node.value).split(".")[-1] == "Annotated"):
        return None
    sl = node.slice
    if not isinstance(sl, ast.Tuple) or len(sl.elts) < 2:
        return None
    dep = None
    for meta in sl.elts[1:]:
        found = _dep_call_target(meta)
        if found is not None:
            dep = found
            break
    return {"inner_type": _u(sl.elts[0]), "dep": dep}


def _unwrap_type_name(type_str: str) -> str:
    """Optional[Foo] / Foo | None 에서 핵심 클래스 이름을 꺼냅니다."""
    t = (type_str or "").strip()
    m = re.fullmatch(r"(?:typing\.)?Optional\[(.+)\]", t)
    if m:
        t = m.group(1).strip()
    if "|" in t:
        parts = [p.strip() for p in t.split("|") if p.strip() != "None"]
        if len(parts) == 1:
            t = parts[0]
    return t


def _field_default(node: ast.AST | None) -> Any:
    """`= 3`, `= Field(default=3)`, `= Field(3)`, `= Query(10)` 의 기본값(상수만)"""
    if isinstance(node, ast.Call):
        for kw in node.keywords:
            if kw.arg == "default":
                return _lit(kw.value)
        return _lit(node.args[0]) if node.args and _lit(node.args[0]) is not Ellipsis else None
    return _lit(node)


def _module_symbols(tree: ast.Module) -> dict[str, dict[str, Any]]:
    """파일 최상위의 import·클래스(필드/__init__)·Annotated 별칭·함수를 모읍니다."""
    syms: dict[str, dict[str, Any]] = {"imports": {}, "classes": {}, "aliases": {}, "funcs": {}}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for al in node.names:
                syms["imports"][al.asname or al.name] = {
                    "line": node.lineno, "module": node.module or "", "level": node.level, "orig": al.name,
                }
        elif isinstance(node, ast.Import):
            for al in node.names:
                key = al.asname or al.name.split(".")[0]
                syms["imports"][key] = {
                    "line": node.lineno, "module": al.name if al.asname else al.name.split(".")[0], "level": 0, "orig": "",
                }
        elif isinstance(node, ast.ClassDef):
            fields, init = [], None
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    fields.append({"name": item.target.id, "type": _u(item.annotation) or "Any", "default": _field_default(item.value)})
                elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "__init__":
                    args = item.args.args
                    pads = [None] * (len(args) - len(item.args.defaults)) + list(item.args.defaults)
                    params = [
                        {"name": a.arg, "type": _u(a.annotation) or "Any", "default": _field_default(d)}
                        for a, d in zip(args, pads) if a.arg != "self"
                    ]
                    for a, d in zip(item.args.kwonlyargs, item.args.kw_defaults):
                        params.append({"name": a.arg, "type": _u(a.annotation) or "Any", "default": _field_default(d)})
                    assigns = [s.lineno for s in item.body if isinstance(s, (ast.Assign, ast.AnnAssign))]
                    init = {"line": item.lineno, "params": params, "assign_line": assigns[0] if assigns else item.lineno}
            syms["classes"][node.name] = {
                "name": node.name, "line": node.lineno,
                "bases": [_u(b).split(".")[-1] for b in node.bases], "fields": fields, "init": init,
            }
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else getattr(node, "target", None)
            parts = _annotated_parts(node.value)
            if isinstance(target, ast.Name) and parts:
                syms["aliases"][target.id] = {"name": target.id, "line": node.lineno, **parts}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield_ln = next((s.lineno for s in ast.walk(node) if isinstance(s, (ast.Yield, ast.YieldFrom))), 0)
            syms["funcs"][node.name] = {"name": node.name, "line": node.lineno, "yield_line": yield_ln}
    return syms


def _module_to_rels(module: str, level: int, cur_rel: str, py_paths: set[str]) -> list[str]:
    """import 문의 모듈 이름 → 프로젝트 안 .py 경로 후보 (프로젝트 밖은 py_paths에 없으므로 자동 제외)"""
    if level:
        base = PurePosixPath(cur_rel).parent
        for _ in range(level - 1):
            base = base.parent
        parts = [p for p in base.parts if p not in ("", ".")] + (module.split(".") if module else [])
    else:
        parts = module.split(".") if module else []
    if not parts:
        return []
    stem = "/".join(parts)
    cands = [stem + ".py", stem + "/__init__.py"]
    found = [c for c in cands if c in py_paths]
    if not found and not level:
        # 프로젝트 루트가 패키지 루트보다 위일 때 (예: backend/app/...)
        found = sorted(p for p in py_paths if any(p.endswith("/" + c) for c in cands))[:1]
    return found


def _make_resolver(root: Path, rel_path: str, py_paths: set[str]):
    """현재 파일 기준으로 이름을 정의 위치(같은 파일 줄 또는 다른 파일:줄)로 해석하는 함수를 만듭니다."""
    root_res = root.resolve()
    cache: dict[str, dict[str, Any] | None] = {}
    by_name: dict[str, list[dict[str, Any]]] | None = None

    def load(rel: str) -> dict[str, Any] | None:
        if rel not in cache:
            cache[rel] = None
            target = (root / rel).resolve()
            try:
                target.relative_to(root_res)
                cache[rel] = _module_symbols(ast.parse(codemap.mask_code_secrets(target.read_text(encoding="utf-8", errors="replace"))))
            except (OSError, ValueError, SyntaxError):
                pass
        return cache[rel]

    def project_local(module: str, level: int) -> bool:
        top = (module or "").split(".")[0]
        return bool(level) or any(top in p.split("/")[:-1] or p.split("/")[-1] == top + ".py" for p in py_paths)

    def by_name_lookup(name: str) -> dict[str, Any] | None:
        nonlocal by_name
        if by_name is None:
            by_name = {}
            for p in sorted(py_paths):
                s = load(p)
                for kind in ("classes", "aliases", "funcs"):
                    for nm, info in (s or {}).get(kind, {}).items():
                        by_name.setdefault(nm, []).append({"file": p, "kind": kind, "info": info})
        hits = by_name.get(name, [])
        return hits[0] if len(hits) == 1 else None

    def module_file(imp: dict[str, Any], from_rel: str = rel_path) -> str:
        """`from app.services import book_service` / `import x` 처럼 모듈 자체를 가져온 경우 그 파일"""
        mod = ".".join(p for p in (imp["module"], imp["orig"]) if p)
        rels = _module_to_rels(mod, imp["level"], from_rel, py_paths)
        return rels[0] if rels else ""

    def lookup(rel: str, name: str, depth: int = 0) -> dict[str, Any] | None:
        syms = load(rel)
        if not syms or depth > 4:
            return None
        if "." in name:
            head, tail = name.split(".", 1)
            imp = syms["imports"].get(head)
            if imp:
                mf = module_file(imp, rel)
                if mf:
                    return lookup(mf, tail, depth + 1)
            return None
        for kind in ("classes", "aliases", "funcs"):
            if name in syms[kind]:
                return {"file": rel, "kind": kind, "info": syms[kind][name]}
        imp = syms["imports"].get(name)
        if imp and imp["orig"]:
            for target in _module_to_rels(imp["module"], imp["level"], rel, py_paths):
                hit = lookup(target, imp["orig"], depth + 1)
                if hit:
                    return hit
            if project_local(imp["module"], imp["level"]):
                return by_name_lookup(imp["orig"])
        return None

    def class_info(hit: dict[str, Any], depth: int = 0) -> dict[str, Any]:
        """클래스 필드에 같은 프로젝트 부모 클래스 필드를 합치고, Pydantic 여부를 판정합니다."""
        info = hit["info"]
        fields: list[dict[str, Any]] = []
        is_pyd = any("BaseModel" in b or "Schema" in b for b in info["bases"])
        for b in info["bases"]:
            parent = lookup(hit["file"], b) if depth < 4 else None
            if parent and parent["kind"] == "classes":
                p_info = class_info(parent, depth + 1)
                is_pyd = is_pyd or p_info["is_pydantic"]
                fields.extend(p_info["fields"])
        own = {f["name"] for f in info["fields"]}
        fields = [f for f in fields if f["name"] not in own] + info["fields"]
        return {**info, "fields": fields, "is_pydantic": is_pyd}

    cur = load(rel_path) or {"imports": {}, "classes": {}, "aliases": {}, "funcs": {}}

    def sym(name: str, from_rel: str = rel_path, fallback_def_line: int = 0) -> dict[str, Any] | None:
        """→ {hit, def_line(현재 파일에서 화살표가 가리킬 줄), file/file_line(외부 원본), module_file}"""
        cleaned = _unwrap_type_name(name)
        if not cleaned or not all(_IDENT_RE.fullmatch(p) for p in cleaned.split(".")):
            return None
        hit = lookup(from_rel, cleaned)
        head = cleaned.split(".", 1)[0]
        imp = cur["imports"].get(head)
        if hit is None and (from_rel != rel_path or imp is None):
            return None
        external = bool(hit and hit["file"] != rel_path)
        if imp and (external or hit is None):
            def_line = imp["line"]
        elif external and fallback_def_line:
            def_line = fallback_def_line
        elif hit:
            def_line = hit["info"]["line"]
        else:
            def_line = 0
        return {
            "name": cleaned, "hit": hit,
            "def_line": def_line,
            "file": hit["file"] if external else "", "file_line": hit["info"]["line"] if external else 0,
            "module": imp["module"] if imp else "",
            "module_file": module_file(imp) if imp and hit is None and "." not in cleaned else "",
        }

    return sym, lookup, class_info


def _loc(s: dict[str, Any]) -> str:
    return f"{s['file']}:{s['file_line']}" if s.get("file") else f"{s['def_line']}번 줄"


def _explain_stmt(raw: str) -> str:
    for key, text in (
        (".commit(", "대기 중인 변경을 DB에 확정(COMMIT)합니다."),
        (".rollback(", "DB 변경을 되돌립니다."),
        (".refresh(", "DB가 채운 id 등 최신값을 객체에 다시 읽어 옵니다."),
        (".add(", "새 객체를 DB 저장 대기열에 올립니다."),
        (".delete(", "대상을 삭제 대기열에 올립니다."),
        (".execute(", "SQL 문을 실행합니다."),
        (".query(", "DB에서 데이터를 조회합니다."),
    ):
        if key in raw:
            return text
    return ""


def build_lecture(root: Path, rel_path: str, fn: ast.FunctionDef | ast.AsyncFunctionDef, proj_data: dict[str, Any]) -> list[dict[str, Any]]:
    """강사가 코드를 짚어 가며 설명하듯 단계(step)마다 실행 줄·참조(refs)·참조 사슬(chain)·메모리(read/write)를 만듭니다."""
    py_paths = {f["path"] for f in proj_data["files"]} | {rel_path}
    sym, lookup, class_info = _make_resolver(root, rel_path, py_paths)
    steps: list[dict[str, Any]] = []
    mem: dict[str, dict[str, Any]] = {}

    def ref(s: dict[str, Any], kind: str, label: str, name: str = "") -> dict[str, Any]:
        return {
            "name": name or s["name"], "def_line": s["def_line"], "kind": kind,
            "label": label, "file": s.get("file", ""), "file_line": s.get("file_line", 0),
        }

    def node(role: str, name: str, line: int, detail: str, s: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "role": role, "name": _clip_snippet(name, 60), "line": line, "detail": detail,
            "file": (s or {}).get("file", ""), "file_line": (s or {}).get("file_line", 0),
        }

    def add_step(
        stage: str, label: str, line: int, stack: list[str], title: str, script: str,
        refs: list[dict[str, Any]], chain: list[dict[str, Any]],
        read: set[str] | None = None, write: set[str] | None = None,
    ):
        read, write = read or set(), write or set()
        memory = [{
            "name": v["name"], "var_key": k, "type": v["type"], "def_line": v["def_line"], "origin": v["origin"],
            "fields": [dict(f) for f in v["fields"]],
            "access": "write" if k in write else ("read" if k in read else "idle"),
        } for k, v in mem.items()]
        steps.append({
            "step_no": len(steps) + 1, "stage": stage, "stage_label": label, "line": line, "call_stack": stack,
            "lecture_title": title, "lecture_script": script, "refs": refs[:6], "chain": chain[:6], "memory": memory,
        })

    # 엔드포인트 정보 (메서드·경로·상태 코드)
    method, path, status = "", "", "200"
    for dec in fn.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr.lower() in _HTTP_METHODS:
            method = dec.func.attr.upper()
            path = str(_lit(dec.args[0]) if dec.args and _lit(dec.args[0]) is not None else "/")
            status = "201" if method == "POST" else "200"
            for kw in dec.keywords:
                if kw.arg == "status_code":
                    m = re.search(r"\d{3}", _u(kw.value))
                    status = m.group(0) if m else status
            break
    ep = next((e for f in proj_data["files"] if f["path"] == rel_path for e in f["endpoints"] if e["func_name"] == fn.name), None)
    if ep:
        path = ep.get("full_path") or path
    dec_line = fn.decorator_list[0].lineno if fn.decorator_list else fn.lineno
    route = f"{method} {path}" if method else f"{fn.name}()"

    add_step(
        "REQUEST", "1. 입구 도착", dec_line, ["클라이언트 요청", f"FastAPI 라우터 ({route})" if method else f"{fn.name}() 호출"],
        f"자, 먼저 {dec_line}번 줄 입구로 요청이 들어왔습니다." if method else f"{fn.lineno}번 줄 `{fn.name}()`가 호출되었습니다.",
        (f"클라이언트가 '{route}' 주소로 요청을 보내면 FastAPI는 데코레이터(@) 주소표를 훑어봅니다. {dec_line}번 줄이 일치하므로 "
         f"{fn.lineno}번 줄 `{fn.name}()`를 담당자로 지목하고, 실행 전에 괄호 안의 재료(매개변수)부터 준비합니다.")
        if method else f"파이썬이 {fn.lineno}번 줄의 `{fn.name}()`를 호출하면서 매개변수 재료부터 순서대로 준비합니다.",
        [{"name": fn.name, "def_line": fn.lineno, "kind": "담당 함수", "label": f"{fn.name}()로 연결", "file": "", "file_line": 0}] if dec_line != fn.lineno else [],
        [node("외부 요청", route, dec_line, "브라우저/curl 요청 도착" if method else "호출자에서 실행"), node("담당 함수", f"{fn.name}()", fn.lineno, f"{fn.lineno}번 줄 함수 발견")],
    )

    # 매개변수 검문소(GATE): 별칭 해독 → 의존성/스키마 원본(다른 파일 포함)까지 추적
    prep = [f"{fn.name}() 준비 중"]
    args = fn.args.args
    pads = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
    all_params = list(zip(args, pads)) + list(zip(fn.args.kwonlyargs, fn.args.kw_defaults))
    for a, d in all_params:
        if a.arg in ("self", "cls"):
            continue
        ann = _u(a.annotation) or "Any"
        inline = _annotated_parts(a.annotation)
        alias, alias_s = None, None
        if inline:
            alias = {"name": ann, "line": fn.lineno, **inline}
        else:
            s = sym(ann)
            if s and s["hit"] and s["hit"]["kind"] == "aliases":
                alias, alias_s = s["hit"]["info"], s
        dep = alias.get("dep") if alias and alias.get("dep") is not None else _dep_call_target(d)
        cls_name = alias["inner_type"] if alias else ann
        dep_name = dep or (cls_name if dep == "" else "")

        # 외부 별칭이 참조하는 의존성/클래스는 별칭 정의 파일 기준으로도 추적 (화살표는 현재 파일의 별칭 import 줄로 연결)
        alias_origin = alias_s["hit"]["file"] if alias_s and alias_s["hit"] else rel_path
        alias_arrow_line = alias_s["def_line"] if alias_s else 0
        dep_s = sym(dep_name) if dep_name else None
        if dep_name and (not dep_s or not dep_s["hit"]) and alias_origin != rel_path:
            dep_s = sym(dep_name, from_rel=alias_origin, fallback_def_line=alias_arrow_line) or dep_s
        cls_s = sym(cls_name)
        if (not cls_s or not cls_s["hit"]) and alias_origin != rel_path:
            cls_s = sym(cls_name, from_rel=alias_origin, fallback_def_line=alias_arrow_line) or cls_s
        decl = f"{a.arg}: {ann}" + (f" = {_u(d)}" if d is not None else "")

        if alias:  # 별칭 해독 단계
            a_loc = _loc(alias_s) if alias_s else f"{fn.lineno}번 줄"
            dep_txt = f"Depends({dep})" if dep is not None else "메타데이터"
            add_step(
                "GATE", f"2. {alias['name'][:24]} 해독", alias_s["def_line"] if alias_s and not alias_s["file"] else fn.lineno, prep + [f"{alias['name'][:24]} 해독"],
                f"'{a.arg}: {alias['name']}'의 정체를 찾으러 {a_loc}로 갑니다.",
                f"{fn.lineno}번 줄의 `{a.arg}` 타입 `{alias['name']}`은 {a_loc}에 정의된 `Annotated[{cls_name}, {dep_txt}]`의 별명입니다. "
                + (f"그래서 FastAPI는 본 함수 실행 전에 `{dep_name}`을(를) 먼저 실행해 `{a.arg}` 상자를 채웁니다." if dep_name else "타입은 그대로 쓰고 추가 정보만 붙습니다."),
                ([ref(alias_s, "타입 별칭(Annotated)", f"{alias['name']} 정의")] if alias_s else [])
                + [{"name": a.arg, "def_line": fn.lineno, "kind": "요청 위치", "label": f"{a.arg} 매개변수", "file": "", "file_line": 0}],
                [node("매개변수", decl, fn.lineno, f"{fn.lineno}번 줄에서 필요"),
                 node("별명 해독", alias["name"], alias_s["def_line"] if alias_s else fn.lineno, f"Annotated[{cls_name}, {dep_txt}]", alias_s)],
            )

        dep_kind = dep_s["hit"]["kind"] if dep_s and dep_s["hit"] else ""
        cls_hit = cls_s["hit"] if cls_s and cls_s["hit"] and cls_s["hit"]["kind"] == "classes" else None
        cls_full = class_info(cls_hit) if cls_hit else None

        if dep_kind == "funcs":  # Depends(get_db) — yield 대여 여부까지
            info = dep_s["hit"]["info"]
            src = _loc(dep_s)
            y_ln = info["yield_line"]
            how = f"{y_ln}번 줄 yield로 대여 → 응답 뒤 정리" if y_ln else "return 값 주입"
            mem[a.arg] = {
                "name": f"{a.arg} ({cls_name})", "type": cls_name, "def_line": fn.lineno,
                "origin": f"{src} {dep_name}()가 {'yield로 대여' if y_ln else '반환'}",
                "fields": [{"k": "자원", "v": cls_name}, {"k": "출처", "v": f"{dep_name}() @ {src}"}, {"k": "방식", "v": how}],
            }
            local_jump = not dep_s["file"]
            add_step(
                "GATE", f"2. {dep_name}() 점프", (y_ln or info["line"]) if local_jump else fn.lineno, prep + [f"Depends({dep_name}) 실행"],
                f"잠깐! {src} `{dep_name}()`로 점프해서 '{a.arg}' 자원을 빌려옵니다.",
                f"`{decl}`를 보고 FastAPI는 본 함수보다 먼저 {src}의 `{dep_name}()`를 실행합니다. "
                + (f"{dep_name}() 안의 yield가 만든 `{cls_name}` 자원을 `{a.arg}` 상자에 잠깐 빌려주고, 응답이 끝나면 다시 돌아가 finally 등으로 정리합니다."
                   if y_ln else f"{dep_name}()가 돌려준 값이 `{a.arg}` 상자에 꽂힙니다."),
                [ref(dep_s, "의존성 함수", f"{dep_name}() 정의"), {"name": a.arg, "def_line": fn.lineno, "kind": "주입 대상", "label": f"{fn.name}({a.arg})", "file": "", "file_line": 0}],
                [node("의존성 선언", f"Depends({dep_name})", fn.lineno, f"{fn.name}() 실행 전 필요"),
                 node("함수 점프", f"{dep_name}()", dep_s["def_line"], how, dep_s),
                 node("메모리 저장", f"변수 {a.arg}", fn.lineno, "함수 안에서 바로 사용")],
                write={a.arg},
            )
        elif dep_kind == "classes" and dep_s["hit"]["info"].get("init"):  # Depends() 클래스 — __init__ 파라미터
            c_full = class_info(dep_s["hit"])
            init = c_full["init"]
            src = _loc(dep_s)
            fields = [{"k": p["name"], "v": repr(_sample_val(p["type"], p["name"], p["default"]))} for p in init["params"]][:8]
            summary = ", ".join(f"self.{f['k']}={f['v']}" for f in fields)
            mem[a.arg] = {
                "name": f"{a.arg} ({dep_name} 객체)", "type": dep_name, "def_line": fn.lineno,
                "origin": f"{src} {dep_name}.__init__()가 조립", "fields": fields,
            }
            local_jump = not dep_s["file"]
            add_step(
                "GATE", f"2. {dep_name}.__init__ 실행", init["assign_line"] if local_jump else fn.lineno, prep + [f"{dep_name}.__init__() 실행"],
                f"{src} {dep_name}.__init__()가 요청 값을 검증하고 '{a.arg}' 상자를 만듭니다.",
                f"FastAPI가 URL 쿼리에서 값을 꺼내 Query 규칙을 검사한 뒤 `{dep_name}.__init__`을 자동 실행합니다. `{summary or '필드 없음'}`가 객체 칸에 저장되어 `{a.arg}` 상자가 됩니다.",
                [ref(dep_s, "의존성 클래스", f"{dep_name} 설계도")],
                [node("URL 쿼리", "?" + "&".join(f"{f['k']}={f['v']}" for f in fields), fn.lineno, "Query 검증 통과"),
                 node("생성자 실행", f"{dep_name}.__init__()", dep_s["def_line"], summary or "인자 없음", dep_s),
                 node("메모리 저장", f"변수 {a.arg}", fn.lineno, f"{a.arg}.필드로 꺼내 씀")],
                write={a.arg},
            )
        elif dep is not None:  # 해석 못 한 외부 의존성
            mem[a.arg] = {
                "name": f"{a.arg} ({cls_name})", "type": cls_name, "def_line": fn.lineno,
                "origin": f"Depends({dep_name or ''}) 주입",
                "fields": [{"k": "출처", "v": f"{dep_name or cls_name}() 실행 결과"}],
            }
            add_step(
                "GATE", f"2. Depends({(dep_name or '')[:20]})", fn.lineno, prep + [f"Depends({dep_name})"],
                f"의존성 `{dep_name or cls_name}`가 먼저 실행되어 '{a.arg}' 상자를 채웁니다.",
                f"`{decl}`를 보고 FastAPI가 프로젝트 밖(라이브러리)에 정의된 `{dep_name or cls_name}`를 먼저 실행하고, 결과를 `{a.arg}`에 꽂아 줍니다.",
                [ref(dep_s, "외부 도구(import)", f"{dep_s['module']}에서 가져옴")] if dep_s else [],
                [node("의존성 호출", f"{dep_name or cls_name}()", dep_s["def_line"] if dep_s else fn.lineno, "라이브러리에서 실행", dep_s),
                 node("메모리 저장", f"변수 {a.arg}", fn.lineno, f"{cls_name} 타입으로 주입")],
                write={a.arg},
            )
        elif cls_full and cls_full["is_pydantic"]:  # BaseModel 스키마 검문소
            src = _loc(cls_s)
            fields = [{"k": f["name"], "v": repr(_sample_val(f["type"], f["name"], f["default"]))} for f in cls_full["fields"]][:8]
            mem[a.arg] = {
                "name": f"{a.arg} ({cls_name} 스키마)", "type": cls_name, "def_line": fn.lineno,
                "origin": f"{src} {cls_name}(BaseModel) 검증 통과", "fields": fields,
            }
            names = ", ".join(f"{f['name']}: {f['type']}" for f in cls_full["fields"][:6]) or "필드 없음"
            add_step(
                "GATE", f"2. {cls_name} 검문소", cls_s["def_line"] if not cls_s["file"] else fn.lineno, prep + [f"Pydantic({cls_name}) 검증"],
                f"요청 JSON이 {src} '{cls_name}' 검문소를 통과해 '{a.arg}' 객체가 됩니다.",
                f"매개변수 `{a.arg}: {cls_name}`을 보고 FastAPI는 {src}의 `{cls_name}(BaseModel)` 설계도({names})를 펼칩니다. "
                f"필수 필드가 다 있는지, 타입이 맞는지 검사하고 통과하면 `{a.arg}` 메모리 상자에 담습니다.",
                [ref(cls_s, "Pydantic 스키마", f"{cls_name} 설계도"), {"name": a.arg, "def_line": fn.lineno, "kind": "주입 대상", "label": f"{fn.name}({a.arg})", "file": "", "file_line": 0}],
                [node("요청 JSON", "HTTP Body", dec_line, "클라이언트가 보낸 JSON"),
                 node("스키마 검증", cls_name, cls_s["def_line"], ", ".join(f["k"] for f in fields) + " 규칙 검사", cls_s),
                 node("메모리 저장", f"변수 {a.arg}", fn.lineno, f"{a.arg}.{fields[0]['k'] if fields else 'field'}로 접근")],
                write={a.arg},
            )
        else:  # 경로/쿼리 매개변수
            mem[a.arg] = {
                "name": f"{a.arg} ({ann})", "type": ann, "def_line": fn.lineno,
                "origin": f"{fn.lineno}줄 매개변수(URL/쿼리에서 추출)",
                "fields": [{"k": a.arg, "v": repr(_sample_val(ann, a.arg, _field_default(d)))}],
            }

    ready = list(mem)
    stack = ["FastAPI 라우터" if method else "호출자", f"{fn.name}()"]
    add_step(
        "FUNC", "3. 본문 진입", fn.lineno, stack,
        f"재료 준비 끝! 이제 {fn.lineno}번 줄 `{fn.name}()` 본문 안으로 들어갑니다.",
        f"메모리 상자를 보세요. `{', '.join(ready) or '매개변수 없음'}` 재료가 준비되었습니다. 이제 본문을 위에서 아래로 한 줄씩 밟으며 각 변수가 어디서 값을 가져오는지 확인합니다.",
        [], [node("준비된 재료", ", ".join(ready) or "없음", fn.lineno, "검증·주입 완료"), node("함수 시작", f"{fn.name}()", fn.lineno, "본문 실행 시작")],
        read=set(ready),
    )

    for stmt in fn.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
            continue
        raw = _u(stmt).splitlines()[0] if _u(stmt) else ""
        refs: list[dict[str, Any]] = []
        chain: list[dict[str, Any]] = []
        read: set[str] = set()
        seen: set[tuple[str, int]] = set()

        def add_ref(r: dict[str, Any]):
            key = (r["name"], r["def_line"])
            if key not in seen and r["def_line"] and r["def_line"] != stmt.lineno:
                seen.add(key)
                refs.append(r)

        attrs, names, calls = [], [], []
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and (sub.value.id, sub.attr) not in attrs:
                attrs.append((sub.value.id, sub.attr))
            elif isinstance(sub, ast.Call) and _u(sub.func) not in calls:
                calls.append(_u(sub.func))
            elif isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id not in names:
                names.append(sub.id)

        mem_attrs: dict[str, list[str]] = {}
        for obj, attr in attrs:
            if obj in mem:
                mem_attrs.setdefault(obj, []).append(attr)
        for obj, attr_list in mem_attrs.items():  # 같은 객체의 여러 칸은 카드 하나로 묶습니다
            read.add(obj)
            m = mem[obj]
            label = f"{obj}." + " · ".join(attr_list)
            add_ref({"name": label, "def_line": m["def_line"], "kind": "객체 속성 참조", "label": f"{m['origin']}의 칸", "file": "", "file_line": 0})
            chain.append(node("객체 속성 참조", label, m["def_line"], f"{m['origin']}에서 값 꺼냄"))
        for obj, attr in attrs:
            if obj not in mem:
                s = sym(obj)
                hit = lookup(s["module_file"], attr) if s and s["module_file"] else None
                if hit:  # 모듈.함수 (예: book_service.create_book) → 원본 파일:줄
                    t = {**s, "name": f"{obj}.{attr}", "file": hit["file"], "file_line": hit["info"]["line"]}
                    add_ref(ref(t, "다른 파일 함수", f"{obj}.{attr} 정의"))
                    chain.append(node("다른 파일 함수", f"{obj}.{attr}()", s["def_line"], f"{_loc(t)}에 정의", t))
        for nm in names:
            if nm in mem:
                if nm not in read:
                    read.add(nm)
                    m = mem[nm]
                    add_ref({"name": nm, "def_line": m["def_line"], "kind": "변수 참조", "label": f"{m['def_line']}줄 '{nm}' 상자에서 읽음", "file": "", "file_line": 0})
                    chain.append(node("변수 참조", nm, m["def_line"], m["origin"]))
                continue
            s = sym(nm)
            if not s or any(r["name"].startswith(nm + ".") for r in refs):
                continue
            kind = {"classes": "클래스 설계도", "aliases": "타입 별칭(Annotated)", "funcs": "함수 정의"}.get(s["hit"]["kind"] if s["hit"] else "", "외부 도구(import)")
            if s["hit"] and s["hit"]["kind"] == "classes" and class_info(s["hit"])["is_pydantic"]:
                kind = "Pydantic 스키마"
            detail = f"{_loc(s)}에 정의" if s["hit"] else f"{s['module'] or nm}에서 가져옴"
            add_ref(ref(s, kind, detail))
            chain.append(node(kind, nm, s["def_line"], detail, s))

        intro = ""
        if refs:
            intro = "이 줄은 " + ", ".join(
                f"`{r['name']}`(→ {r['file'] + ':' + str(r['file_line']) if r['file'] else str(r['def_line']) + '번 줄'} {r['kind']})"
                for r in refs[:3]
            ) + "을(를) 참조합니다. "

        if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and getattr(stmt, "value", None) is not None:
            lhs = ", ".join(_u(t) for t in stmt.targets) if isinstance(stmt, ast.Assign) else _u(stmt.target)
            rhs = _u(stmt.value)
            base = lhs.split(".")[0].split("[")[0]
            read.discard(lhs)
            if base in mem and base != lhs:  # 객체 필드 수정
                mem[base]["fields"] = [f for f in mem[base]["fields"] if f["k"] != lhs.split(".", 1)[-1]] + [{"k": lhs.split(".", 1)[-1], "v": _clip_snippet(rhs, 52)}]
                key = base
            else:
                key = lhs
                mem[lhs] = {"name": f"{lhs} (지역 변수)", "type": "계산 결과", "def_line": stmt.lineno, "origin": f"{stmt.lineno}줄에서 계산·저장", "fields": [{"k": lhs, "v": _clip_snippet(rhs, 52)}]}
            chain += [node("현재 줄 실행", raw, stmt.lineno, _explain_stmt(raw) or "계산 수행"), node("메모리 저장", f"변수 {lhs}", stmt.lineno, f"'{lhs}' 상자에 결과 보관")]
            call_note = f" 내부적으로 `{calls[0]}()`를 호출해 결과를 얻은 뒤," if calls else ""
            add_step(
                "FUNC", f"4. {lhs[:20]} 저장", stmt.lineno, stack,
                f"{stmt.lineno}번 줄: 참조한 값으로 계산해서 `{lhs}` 상자에 담습니다.",
                f"{stmt.lineno}번 줄을 보세요. {intro}{call_note} 오른쪽 `{_clip_snippet(rhs, 60)}`의 결과를 `{lhs}` 상자에 저장합니다. 아래 줄에서는 `{lhs}` 이름으로 이 값을 꺼내 씁니다.",
                refs, chain[-6:], read, {key},
            )
        elif isinstance(stmt, ast.If):
            cond = _u(stmt.test)
            has_raise = any(isinstance(s, ast.Raise) for s in ast.walk(stmt))
            chain.append(node("조건 판정", f"if {cond}", stmt.lineno, "참이면 에러 중단, 거짓이면 통과" if has_raise else "참/거짓에 따라 분기"))
            add_step(
                "FUNC", "4. 조건 검문(if)", stmt.lineno, stack, f"{stmt.lineno}번 줄: `if {_clip_snippet(cond, 40)}:` 검문소를 확인합니다.",
                f"{stmt.lineno}번 줄은 검문소입니다. {intro}"
                + (f"`{cond}`가 참이면 안쪽 raise로 즉시 멈추고 에러 응답을 보냅니다. 정상 데이터라면 거짓이 되어 다음 줄로 넘어갑니다." if has_raise
                   else f"`{cond}`가 참일 때만 안쪽 들여쓰기 코드를 실행합니다."),
                refs, chain[-6:], read,
            )
        elif isinstance(stmt, ast.Return):
            ret = _u(stmt.value) or "None"
            chain.append(node("최종 반환", f"return {ret}", stmt.lineno, f"JSON으로 변환해 HTTP {status} 응답" if method else "호출자에게 반환"))
            add_step(
                "RESPONSE", f"5. 응답 반환({status})" if method else "5. 결과 반환", stmt.lineno, stack + ([f"JSON 직렬화 ({status})"] if method else []),
                f"마무리! {stmt.lineno}번 줄에서 `{_clip_snippet(ret, 36)}`을 돌려줍니다.",
                f"마지막 {stmt.lineno}번 줄 `return`입니다. {intro}" + (f"최종 결과를 FastAPI가 JSON으로 포장해 HTTP `{status}` 상태 코드와 함께 보냅니다." if method else "결과를 호출한 쪽으로 돌려줍니다."),
                refs, chain[-6:], read,
            )
        elif isinstance(stmt, ast.Try):
            has_yield = any(isinstance(s, ast.Yield) for s in ast.walk(stmt))
            chain.append(node("예외 안전망", "try → yield → finally" if has_yield else "try → except", stmt.lineno, "자원 대여 후 정리 보장" if has_yield else "에러 시 안전 복구"))
            add_step(
                "FUNC", "4. try 안전망", stmt.lineno, stack + ["try 안전망"], f"{stmt.lineno}번 줄: 안전망(try) 안에서 실행합니다.",
                f"{stmt.lineno}번 줄의 `try`는 안전장치입니다. {intro}" + ("yield로 자원을 빌려주고, 끝나면 finally에서 무조건 정리합니다." if has_yield else "오류가 나면 except 블록에서 복구합니다."),
                refs, chain[-6:], read,
            )
        elif isinstance(stmt, ast.For):
            tgt, it = _u(stmt.target), _u(stmt.iter)
            chain.append(node("반복 실행", f"for {tgt} in {it}", stmt.lineno, "목록을 하나씩 꺼내 반복"))
            add_step(
                "FUNC", "4. 반복 처리(for)", stmt.lineno, stack, f"{stmt.lineno}번 줄: `{it}` 항목을 하나씩 `{tgt}`에 꺼내 반복합니다.",
                f"{stmt.lineno}번 줄은 반복문입니다. {intro}`{it}`에서 항목을 하나씩 `{tgt}` 이름으로 꺼내 안쪽 코드를 차례대로 실행합니다.",
                refs, chain[-6:], read,
            )
        elif isinstance(stmt, ast.Raise):
            exc = _u(stmt.exc) or "예외"
            chain.append(node("예외 중단", f"raise {exc}", stmt.lineno, "흐름 중단 후 에러 전달"))
            add_step(
                "FUNC", "4. 예외 발생(raise)", stmt.lineno, stack, f"{stmt.lineno}번 줄: `{_clip_snippet(exc, 40)}` 예외를 발생시킵니다.",
                f"{stmt.lineno}번 줄에서 `{_clip_snippet(exc, 56)}` 예외를 일으켜 현재 함수 실행을 즉시 중단하고 호출자/FastAPI 예외 처리기로 넘깁니다.",
                refs, chain[-6:], read,
            )
        else:
            chain.append(node("함수/메서드 실행", raw, stmt.lineno, _explain_stmt(raw) or "명령 실행"))
            write = {v for v in read if v in mem} if any(k in raw for k in (".commit(", ".add(", ".refresh(", ".delete(")) else set()
            add_step(
                "FUNC", f"4. {calls[0].split('.')[-1][:20] if calls else '명령'} 실행", stmt.lineno, stack, f"{stmt.lineno}번 줄: `{_clip_snippet(raw, 48)}`을 실행합니다.",
                f"{stmt.lineno}번 줄을 실행합니다. {intro}{_explain_stmt(raw) or '앞에서 준비한 값으로 작업을 처리합니다.'}",
                refs, chain[-6:], read, write,
            )

    if steps[-1]["stage"] != "RESPONSE":
        add_step(
            "RESPONSE", "5. 종료", getattr(fn, "end_lineno", fn.lineno), stack + ["완료"], f"`{fn.name}()` 실행을 모두 마쳤습니다.",
            f"{fn.name}()의 마지막 줄까지 실행하고 호출자에게 돌아갑니다.", [], [node("완료", f"{fn.name}() 종료", fn.lineno, f"상태: {status}" if method else "반환")],
        )
    return steps


def dissect_function(root: Path, rel_path: str, func_name: str = "", lineno: int = 0) -> dict[str, Any]:
    target = (root / rel_path).resolve()
    target.relative_to(root.resolve())
    if not target.is_file() or target.suffix != ".py":
        return {"error": "파이썬 파일을 찾을 수 없습니다."}

    safe_src = codemap.mask_code_secrets(target.read_text(encoding="utf-8", errors="replace"))
    lines = safe_src.splitlines()
    try:
        tree = ast.parse(safe_src, filename=rel_path)
    except SyntaxError as e:
        return {"error": f"{e.lineno}번 줄 문법 오류로 함수를 해부할 수 없습니다: {e.msg}"}

    fn = _find_target_function(tree, func_name, lineno)
    if fn is None:
        return {"error": f"'{rel_path}' 파일에 분석할 함수(def)가 없습니다."}

    proj_data = codemap.scan_project(root)
    schema_map = {sc["name"]: sc for f in proj_data["files"] for sc in f["schemas"]}
    model_to_table = {m["name"]: m["tablename"] for m in proj_data["models"]}
    start_ln = fn.decorator_list[0].lineno if fn.decorator_list else fn.lineno
    end_ln = getattr(fn, "end_lineno", fn.lineno + 15)

    return {
        "meta": {
            "file": rel_path, "name": fn.name, "is_async": isinstance(fn, ast.AsyncFunctionDef),
            "line": fn.lineno, "start_line": start_ln, "end_line": end_ln,
            "doc": (ast.get_docstring(fn) or "").splitlines()[0] if ast.get_docstring(fn) else "",
        },
        "source_lines": _line_slice(lines, start_ln, end_ln),
        "flowchart": build_flowchart(fn),
        "simulation": build_simulation(fn, schema_map, set(model_to_table.keys())),
        "oneliners": dissect_oneliners(fn, lines),
        "sql_translations": translate_orm_to_sql(fn, model_to_table),
        "call_relay": build_call_relay(root, rel_path, fn, proj_data),
        "lecture": {"file": rel_path, "lines": lines, "steps": build_lecture(root, rel_path, fn, proj_data)},
    }


def list_all_functions(root: Path) -> list[dict[str, Any]]:
    proj = codemap.scan_project(root)
    groups = []
    for f in proj["files"]:
        items = [
            {"name": ep["func_name"], "line": ep["line"], "badge": f"{ep['method']} {ep['full_path']}", "is_api": True}
            for ep in f["endpoints"]
        ] + [
            {"name": fn["name"], "line": fn["line"], "badge": "함수", "is_api": False}
            for fn in f["functions"]
        ]
        if items:
            groups.append({"file": f["path"], "role_label": f["role_label"], "color": f["color"], "items": items})
    return groups


# ---------------------------------------------------------------------------
# 화면: frontend/index.html의 xray 단계 (기본 지도 + 파일 트리 + 함수 해부실)
# ---------------------------------------------------------------------------
def build_enhanced_html() -> str:
    return render_page("xray")


def build_enhanced_server(root: Path, port: int) -> ThreadingHTTPServer:
    """X-Ray 단독 서버 객체를 만듭니다 (테스트에서도 재사용). 항상 127.0.0.1에만 바인딩합니다."""
    enhanced_html_bytes = build_enhanced_html().encode("utf-8")

    class XRayCodeMapHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any):
            return

        def _send_json(self, obj: Any, status: int = 200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self) -> bool:
            """Host 헤더가 127.0.0.1/localhost + 이 서버 포트가 아니면 403 (DNS 리바인딩 차단)."""
            if local_guard.host_header_ok(self.headers.get("Host"), self.server.server_address[1]):
                return True
            self._send_json({"error": local_guard.HOST_REJECT_MESSAGE}, status=403)
            return False

        def do_GET(self):
            if not self._host_ok():
                return
            parsed = urllib.parse.urlparse(self.path)

            if parsed.path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(enhanced_html_bytes)))
                self.end_headers()
                self.wfile.write(enhanced_html_bytes)
                return

            if send_static(self, parsed.path):  # /static/css/*.css, /static/js/*.js
                return

            if parsed.path == "/favicon.ico":  # 브라우저가 자동으로 묻는 아이콘: 콘솔 404 에러 대신 "내용 없음"
                self.send_response(204)
                self.end_headers()
                return

            if parsed.path == "/api/status":
                self._send_json({"fingerprint": codemap.compute_fingerprint(root)})
                return

            if parsed.path == "/api/map":
                self._send_json(codemap.scan_project(root))
                return

            if parsed.path == "/api/tree":
                self._send_json(build_file_tree(root))
                return

            if parsed.path == "/api/textfile":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = qs.get("path", [""])[0]
                try:
                    self._send_json(read_safe_text_file(root, rel))
                except Exception:
                    self._send_json({"error": "허용되지 않은 경로입니다."}, status=403)
                return

            if parsed.path == "/api/glossary":
                self._send_json(codemap.build_project_glossary(root))
                return

            if parsed.path == "/api/xray_list":
                self._send_json(list_all_functions(root))
                return

            if parsed.path == "/api/xray":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = qs.get("path", [""])[0]
                fn_name = qs.get("func", [""])[0]
                try:
                    ln = int(qs.get("line", ["0"])[0])
                except ValueError:
                    ln = 0
                try:
                    self._send_json(dissect_function(root, rel, fn_name, ln))
                except Exception as exc:
                    self._send_json({"error": f"해부 중 오류: {exc}"}, status=400)
                return

            if parsed.path == "/api/file":
                qs = urllib.parse.parse_qs(parsed.query)
                rel = qs.get("path", [""])[0]
                try:
                    target = (root / rel).resolve()
                    target.relative_to(root.resolve())
                except Exception:
                    self._send_json({"error": "허용되지 않은 경로입니다."}, status=403)
                    return
                if not target.is_file() or target.suffix != ".py":
                    self._send_json({"error": "파이썬 파일을 찾을 수 없습니다."}, status=404)
                    return

                safe_content = codemap.mask_code_secrets(target.read_text(encoding="utf-8", errors="replace"))
                proj = codemap.scan_project(root)
                finfo = next((x for x in proj["files"] if x["path"] == rel), None)
                role = finfo["role"] if finfo else "UTIL"
                self._send_json({
                    "path": rel,
                    "content": safe_content,
                    "hints": codemap.explain_python_lines(safe_content),
                    "principles": codemap.analyze_file_principles(rel, role, safe_content, finfo),
                })
                return

            self.send_error(404)

    return ThreadingHTTPServer(("127.0.0.1", port), XRayCodeMapHandler)


def run_enhanced_server(root: Path, port: int, open_browser: bool):
    server = build_enhanced_server(root, port)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print("=" * 72)
    print(f" 🗺️  FastAPI 구조 분석기 + 파일 트리 + 함수 해부실 실행 중: {url}")
    print(f" 📁 감시 폴더: {root}")
    print(" ⌨️  사이드바 단축키: Cmd+B (Windows: Ctrl+B) · 종료: Ctrl+C")
    print("=" * 72)

    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 종료했습니다.")
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description="FastAPI 구조 분석기 + 파일 트리 + 함수 해부실")
    parser.add_argument("target", nargs="?", default=str(THIS_DIR), help="분석할 프로젝트 폴더 경로")
    parser.add_argument("-p", "--port", type=int, default=8765, help="로컬 서버 포트 (기본 8765)")
    parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 실행 끄기")
    args = parser.parse_args()

    root = Path(args.target).expanduser().resolve()
    if not root.is_dir():
        print(f"⚠️ 폴더를 찾을 수 없습니다: {root}", file=sys.stderr)
        sys.exit(1)

    run_enhanced_server(root, args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()