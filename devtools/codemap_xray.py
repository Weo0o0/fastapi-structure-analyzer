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
from pathlib import Path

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