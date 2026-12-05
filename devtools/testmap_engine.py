#!/usr/bin/env python3
"""
devtools/testmap_engine.py — 테스트 지도 엔진 (4일차, 강의 P23~P24)

무엇을: 어떤 테스트가 어떤 API를 부르는지, 테스트가 쓰는 픽스처(준비물)와 헬퍼는 어디서 이어지는지,
        app.dependency_overrides 로 운영 DB 대신 테스트 DB를 꽂는 곳이 어디인지 AST로 찾아 냅니다.
왜: 기존 커버리지(outbound_coverage)는 최상위 test* 함수 안의 client.get(...)만 봐서
    픽스처·헬퍼·클래스 메서드 안의 호출을 놓쳤습니다. 이 엔진이 그 한계를 해결합니다.

분석 대상 테스트 코드는 import/실행하지 않고 읽기만 합니다. 문법 오류·1MB 초과 파일은 건너뛰고 warnings 에 적습니다.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths

HTTP_CALL_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}
TEST_CLIENT_NAMES = {"client", "async_client", "ac", "test_client", "http_client", "api_client"}
CLIENT_CLASSES = {"TestClient", "AsyncClient"}
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 5000
HELPER_DEPTH = 2
FIXTURE_DEPTH = 4
DB_DEP_RE = re.compile(r"Depends\(\s*[\w.]*(?:get_db|get_session|get_database|get_async_session|db_session)\w*")


# ---------------------------------------------------------------------------
# URL 매칭 (outbound_coverage 에서 옮겨 옴 — 복사본을 두지 않습니다)
# ---------------------------------------------------------------------------
def _path_template_to_regex(template: str) -> re.Pattern:
    # /books/{book_id}/cover -> ^/books/[^/]+/cover$
    escaped = re.escape(template.rstrip("/") or "/")
    pattern = re.sub(r"\\\{[^}]+\\\}", r"[^/]+", escaped)
    return re.compile(rf"^{pattern}$")


def _normalize_test_url(raw: str) -> str:
    s = raw.strip()
    s = re.sub(r"^https?://[^/]+", "", s)
    s = s.split("?", 1)[0]
    if not s.startswith("/"):
        s = "/" + s
    return s.rstrip("/") or "/"


def _static_segments(template: str) -> int:
    return sum(1 for s in template.split("/") if s and "{" not in s)


# ---------------------------------------------------------------------------
# AST 도우미
# ---------------------------------------------------------------------------
def _tail(node: ast.AST | None) -> str:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _is_client_ctor(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Call) and _tail(node.func) in CLIENT_CLASSES


def _is_client_name(name: str) -> bool:
    low = name.lower()
    return low in TEST_CLIENT_NAMES or "client" in low


def _url_parts(node: ast.AST, consts: dict[str, str]) -> list[str | None] | None:
    """URL 식을 [문자열 조각 | None(변수 자리)] 로 풉니다. 풀 수 없는 식이면 None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name) and node.id in consts:  # 상수는 한 번만 치환
        return [consts[node.id]]
    if isinstance(node, ast.JoinedStr):
        out: list[str | None] = []
        for v in node.values:
            out += [v.value] if isinstance(v, ast.Constant) else (_url_parts(v.value, consts) or [None])  # type: ignore[union-attr]
        return out
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return (_url_parts(node.left, consts) or [None]) + (_url_parts(node.right, consts) or [None])
    return None


def _url_text(node: ast.AST, consts: dict[str, str]) -> str | None:
    parts = _url_parts(node, consts)
    if not parts or all(p is None for p in parts):
        return None
    return "".join("{x}" if p is None else p for p in parts)


def _int_values(node: ast.AST) -> list[int]:
    items = node.elts if isinstance(node, (ast.Tuple, ast.List, ast.Set)) else [node]
    return [i.value for i in items if isinstance(i, ast.Constant) and isinstance(i.value, int) and not isinstance(i.value, bool)]


def _unwrap(node: ast.AST | None) -> ast.AST | None:
    return node.value if isinstance(node, ast.Await) else node


def _is_overrides(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "dependency_overrides"


def _fixture_spec(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, Any] | None:
    for dec in node.decorator_list:
        call = dec if isinstance(dec, ast.Call) else None
        if _tail(call.func if call else dec) != "fixture":
            continue
        kw = {k.arg: k.value for k in call.keywords} if call else {}
        scope, autouse, name = kw.get("scope"), kw.get("autouse"), kw.get("name")
        return {
            "name": name.value if isinstance(name, ast.Constant) else node.name,
            "scope": scope.value if isinstance(scope, ast.Constant) else "function",
            "autouse": isinstance(autouse, ast.Constant) and autouse.value is True,
        }
    return None


def _param_info(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> tuple[bool, int, set[str], list[str]]:
    """(parametrize 여부, 실행 케이스 수, parametrize 인자 이름, usefixtures 이름)"""
    parametrized, cases, names, uses = False, 1, set(), []
    for dec in node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        if _tail(dec.func) == "parametrize" and dec.args:
            parametrized = True
            if isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                names |= {n.strip() for n in dec.args[0].value.split(",")}
            if len(dec.args) > 1 and isinstance(dec.args[1], (ast.List, ast.Tuple)):
                cases *= max(1, len(dec.args[1].elts))  # shortcut: 값 목록이 리터럴이 아니면 1건으로 셈, 필요하면 상수 추적 추가
        elif _tail(dec.func) == "usefixtures":
            uses += [a.value for a in dec.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    return parametrized, cases, names, uses


# ---------------------------------------------------------------------------
# 파일 하나의 요약
# ---------------------------------------------------------------------------
class _Mod:
    def __init__(self, rel: str, tree: ast.Module):
        self.rel = rel
        self.consts: dict[str, str] = {}
        self.funcs: dict[str, tuple[ast.FunctionDef | ast.AsyncFunctionDef, str | None]] = {}
        self.classes: dict[str, ast.ClassDef] = {}
        self.class_clients: dict[str, set[str]] = {}
        self.module_clients: set[str] = set()
        self.imports: dict[str, str] = {}
        self.from_imports: dict[str, tuple[str, str]] = {}
        self.tree = tree
        pkg = rel.split("/")[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for al in node.names:
                    self.imports[al.asname or al.name.split(".")[0]] = al.name if al.asname else al.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom):
                base = pkg[: max(0, len(pkg) - (node.level - 1))] if node.level else []
                module = ".".join(base + ([node.module] if node.module else []))
                for al in node.names:
                    self.from_imports[al.asname or al.name] = (module, al.name)
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(t, ast.Name):
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            self.consts[t.id] = node.value.value
                        if _is_client_ctor(node.value):
                            self.module_clients.add(t.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs[node.name] = (node, None)
            elif isinstance(node, ast.ClassDef):
                self.classes[node.name] = node
                attrs: set[str] = set()
                for m in node.body:
                    if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    self.funcs[f"{node.name}.{m.name}"] = (m, node.name)
                    if m.name in ("setUp", "setUpClass", "asyncSetUp"):
                        for a in ast.walk(m):
                            if isinstance(a, ast.Assign) and _is_client_ctor(a.value):
                                attrs |= {t.attr for t in a.targets if isinstance(t, ast.Attribute)}
                self.class_clients[node.name] = attrs


# ---------------------------------------------------------------------------
# 분석기
# ---------------------------------------------------------------------------
class _Analyzer:
    def __init__(self, mods: dict[str, _Mod]):
        self.mods = mods
        self.index = {self._dotted(rel): rel for rel in mods}
        self.scan_cache: dict[tuple, dict[str, Any]] = {}
        self.seen: dict[tuple, dict[str, Any]] = {}  # 발견한 모든 HTTP 호출 (줄 단위 중복 제거)
        self.fixtures: dict[str, dict[str, dict[str, Any]]] = {rel: {} for rel in mods}
        self.fixture_calls: dict[int, list[dict[str, Any]]] = {}
        for rel, mod in mods.items():
            for qual, (node, cls) in mod.funcs.items():
                spec = _fixture_spec(node)
                if spec:
                    self.fixtures[rel][spec["name"]] = {**spec, "file": rel, "line": node.lineno, "node": node, "cls": cls}

    @staticmethod
    def _dotted(rel: str) -> str:
        mod = rel[:-3].replace("/", ".")
        return mod[:-9] if mod.endswith(".__init__") else mod

    # --- 호출 대상 해석 -----------------------------------------------------
    def _module_file(self, mod: _Mod, dotted: str) -> str | None:
        head, _, rest = dotted.partition(".")
        if head in mod.imports:
            full = mod.imports[head]
        elif head in mod.from_imports:
            full = ".".join(mod.from_imports[head])
        else:
            return None
        return self.index.get(full + ("." + rest if rest else ""))

    def _callee(self, mod: _Mod, func: ast.AST) -> tuple[str, str] | None:
        """헬퍼 호출 대상 (파일, 최상위 함수 이름). 못 찾으면 None"""
        if isinstance(func, ast.Name):
            if func.id in mod.funcs and "." not in func.id:
                return mod.rel, func.id
            if func.id in mod.from_imports:
                m, orig = mod.from_imports[func.id]
                rel = self.index.get(m)
                return (rel, orig) if rel and orig in self.mods[rel].funcs else None
        elif isinstance(func, ast.Attribute):
            rel = self._module_file(mod, ast.unparse(func.value))
            return (rel, func.attr) if rel and func.attr in self.mods[rel].funcs else None
        return None

    # --- 함수 한 개 훑기 ---------------------------------------------------
    def scan(self, rel: str, qual: str, extra: frozenset[str] = frozenset()) -> dict[str, Any]:
        """함수 본문의 직접 HTTP 호출·헬퍼 호출·단언 여부. extra 는 클라이언트로 넘어온 인자 이름."""
        key = (rel, qual, extra)
        if key in self.scan_cache:
            return self.scan_cache[key]
        mod = self.mods[rel]
        node, cls = mod.funcs[qual]
        attrs = mod.class_clients.get(cls or "", set())
        names = set(extra) | mod.module_clients | {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs if _is_client_name(a.arg)}
        for n in ast.walk(node):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and _is_client_ctor(n.value):
                names |= {t.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
            elif isinstance(n, (ast.With, ast.AsyncWith)):
                names |= {i.optional_vars.id for i in n.items if _is_client_ctor(i.context_expr) and isinstance(i.optional_vars, ast.Name)}

        def is_client(e: ast.AST) -> bool:
            e = _unwrap(e)
            if isinstance(e, ast.Name):
                return e.id in names or _is_client_name(e.id)
            if isinstance(e, ast.Attribute):
                return e.attr in attrs or _is_client_name(e.attr)
            return _is_client_ctor(e)

        calls: list[dict[str, Any]] = []
        by_node: dict[int, dict[str, Any]] = {}
        helpers: list[dict[str, Any]] = []
        for n in ast.walk(node):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            if isinstance(f, ast.Attribute) and (f.attr in HTTP_CALL_METHODS or f.attr == "request") and is_client(f.value):
                kws = {k.arg: k.value for k in n.keywords}
                if f.attr == "request":
                    m_node = n.args[0] if n.args else kws.get("method")
                    u_node = n.args[1] if len(n.args) > 1 else kws.get("url")
                    method = m_node.value.upper() if isinstance(m_node, ast.Constant) and isinstance(m_node.value, str) else None
                else:
                    u_node = n.args[0] if n.args else kws.get("url")
                    method = f.attr.upper()
                if u_node is None:
                    continue
                text = _url_text(u_node, mod.consts)
                rec: dict[str, Any] = {
                    "method": method, "path": _normalize_test_url(text) if text is not None else None,
                    "line": n.lineno, "file": rel, "via": "direct", "status_asserts": [],
                }
                if method is None:
                    rec["reason"] = "메서드를 정적으로 알 수 없음"
                elif text is None:
                    rec["reason"] = "경로를 정적으로 알 수 없음"
                calls.append(rec)
                by_node[id(n)] = rec
                self.seen[(rel, n.lineno, method, rec["path"])] = rec
            else:
                args = list(n.args) + [k.value for k in n.keywords]
                target = self._callee(mod, f) if any(is_client(a) for a in args) else None
                if target and target != (rel, qual):
                    params = [a.arg for a in self.mods[target[0]].funcs[target[1]][0].args.posonlyargs + self.mods[target[0]].funcs[target[1]][0].args.args]
                    extra_names = {params[i] for i, a in enumerate(n.args) if i < len(params) and is_client(a)}
                    extra_names |= {k.arg for k in n.keywords if k.arg in params and is_client(k.value)}
                    helpers.append({"target": target, "extra": frozenset(extra_names), "line": n.lineno})

        # 상태코드 단언: r = client.get(...) 뒤의 r.status_code, 또는 client.get(...).status_code 를 직접 비교
        var_calls: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for n in ast.walk(node):
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and id(_unwrap(n.value)) in by_node:
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    if isinstance(t, ast.Name):
                        var_calls.setdefault(t.id, []).append((n.lineno, by_node[id(_unwrap(n.value))]))
        has_assert = False
        for a in ast.walk(node):
            if isinstance(a, ast.Call) and (_tail(a.func).startswith("assert") or _tail(a.func) == "raises"):
                has_assert = True
            if not isinstance(a, ast.Assert):
                continue
            has_assert = True
            for cmp in (c for c in ast.walk(a.test) if isinstance(c, ast.Compare)):
                sides = [cmp.left, *cmp.comparators]
                for i, s in enumerate(sides):
                    if not (isinstance(s, ast.Attribute) and s.attr == "status_code"):
                        continue
                    owner = _unwrap(s.value)
                    if isinstance(owner, ast.Name):
                        prior = [r for ln, r in var_calls.get(owner.id, []) if ln <= a.lineno]
                        target_rec = prior[-1] if prior else None
                    else:
                        target_rec = by_node.get(id(owner))
                    if target_rec is not None:
                        target_rec["status_asserts"] += [c for j, o in enumerate(sides) if j != i for c in _int_values(o)]

        result = {"calls": sorted(calls, key=lambda r: r["line"]), "helpers": helpers, "has_assert": has_assert}
        self.scan_cache[key] = result
        return result

    def expand(self, rel: str, qual: str, extra: frozenset[str] = frozenset(), depth: int = 0,
               visited: frozenset[tuple[str, str]] = frozenset()) -> tuple[list[dict[str, Any]], bool]:
        """직접 호출 + 헬퍼 호출(최대 2단계)을 줄 순서대로. 헬퍼 안의 호출은 via='helper:가장 바깥 헬퍼 이름'."""
        sc = self.scan(rel, qual, extra)
        visited = visited | {(rel, qual)}
        items = [(r["line"], r, None) for r in sc["calls"]] + [(h["line"], None, h) for h in sc["helpers"]]
        out: list[dict[str, Any]] = []
        has_assert = sc["has_assert"]
        for _, rec, h in sorted(items, key=lambda x: x[0]):
            if rec is not None:
                out.append(rec)
            elif depth < HELPER_DEPTH and h["target"] not in visited:
                sub, sub_assert = self.expand(*h["target"], h["extra"], depth + 1, visited)
                has_assert = has_assert or sub_assert
                out += [{**x, "via": f"helper:{h['target'][1]}"} for x in sub]
        return out, has_assert

    # --- 픽스처 --------------------------------------------------------------
    def find_fixture(self, name: str, rel: str) -> dict[str, Any] | None:
        """pytest 규칙: 같은 파일 → 같은 폴더 conftest.py → 상위 폴더 conftest.py (가까운 것 우선)"""
        d = Path(rel).parent
        chain = [rel]
        while True:
            chain.append((d / "conftest.py").as_posix())
            if str(d) in (".", ""):
                break
            d = d.parent
        return next((self.fixtures[c][name] for c in chain if c in self.fixtures and name in self.fixtures[c]), None)

    def visible_autouse(self, rel: str) -> list[str]:
        d = Path(rel).parent
        chain = [rel]
        while True:
            chain.append((d / "conftest.py").as_posix())
            if str(d) in (".", ""):
                break
            d = d.parent
        return [n for c in chain if c in self.fixtures for n, f in self.fixtures[c].items() if f["autouse"]]

    def fixture_args(self, fx: dict[str, Any]) -> list[str]:
        a = fx["node"].args
        names = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs if x.arg not in ("self", "cls")]
        return [n for n in names if n != fx["name"] and self.find_fixture(n, fx["file"])]

    def chain(self, names: list[str], rel: str) -> list[dict[str, Any]]:
        """필요한 픽스처를 의존하는 것부터 순서대로 (최대 4단계, 순환 방지)"""
        order: list[dict[str, Any]] = []
        seen: set[int] = set()

        def visit(name: str, from_rel: str, depth: int) -> None:
            fx = self.find_fixture(name, from_rel)
            if not fx or depth > FIXTURE_DEPTH or id(fx) in seen:
                return
            seen.add(id(fx))
            for dep in self.fixture_args(fx):
                visit(dep, fx["file"], depth + 1)
            order.append(fx)

        for n in names:
            visit(n, rel, 1)
        return order

    def own_fixture_calls(self, fx: dict[str, Any]) -> list[dict[str, Any]]:
        if id(fx) not in self.fixture_calls:
            qual = f"{fx['cls']}.{fx['node'].name}" if fx["cls"] else fx["node"].name
            self.fixture_calls[id(fx)] = self.expand(fx["file"], qual)[0]
        return self.fixture_calls[id(fx)]

    # --- 의존성 오버라이드 ----------------------------------------------------
    def overrides_in(self, nodes: list[ast.AST], rel: str, in_fixture: str | None, teardown: list[ast.AST]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        clears: list[ast.AST] = []
        in_finally: set[int] = set()
        yield_line: int | None = None
        for root in nodes:
            for n in ast.walk(root):
                if isinstance(n, ast.Try):
                    in_finally |= {id(x) for s in n.finalbody for x in ast.walk(s)}
                elif isinstance(n, (ast.Yield, ast.YieldFrom)):
                    yield_line = n.lineno if yield_line is None else min(yield_line, n.lineno)
        for root in nodes:
            for n in ast.walk(root):
                rec = {"file": rel, "line": getattr(n, "lineno", 0), "in_fixture": in_fixture}
                if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                    for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                        if isinstance(t, ast.Subscript) and _is_overrides(t.value):
                            found.append({**rec, "kind": "assign", "target": ast.unparse(t.slice), "replacement": ast.unparse(n.value)[:60]})
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                    if n.func.attr == "update" and _is_overrides(n.func.value) and n.args and isinstance(n.args[0], ast.Dict):
                        for k, v in zip(n.args[0].keys, n.args[0].values):
                            if k is not None:
                                found.append({**rec, "kind": "update", "target": ast.unparse(k), "replacement": ast.unparse(v)[:60]})
                    elif n.func.attr == "setitem" and len(n.args) >= 3 and _is_overrides(n.args[0]):
                        found.append({**rec, "kind": "monkeypatch", "target": ast.unparse(n.args[1]), "replacement": ast.unparse(n.args[2])[:60]})
                    elif n.func.attr in ("clear", "pop") and _is_overrides(n.func.value):
                        clears.append(n)
                elif isinstance(n, ast.Delete) and any(isinstance(t, ast.Subscript) and _is_overrides(t.value) for t in n.targets):
                    clears.append(n)
        teardown_clears = any(
            (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("clear", "pop") and _is_overrides(n.func.value))
            or isinstance(n, ast.Delete)
            for root in teardown for n in ast.walk(root)
        )
        cleared = teardown_clears or any(id(c) in in_finally or (yield_line is not None and c.lineno > yield_line) for c in clears)
        # monkeypatch.setitem 은 테스트가 끝나면 pytest 가 알아서 되돌립니다
        return [{**o, "cleared": True if o["kind"] == "monkeypatch" else cleared} for o in found]


# ---------------------------------------------------------------------------
# 결과 조립
# ---------------------------------------------------------------------------
def _collect(root: Path, codemap: Any, warnings: list[str]) -> dict[str, tuple[Path, bool]]:
    """분석할 .py 파일 {상대경로: (경로, 테스트 파일 여부)}: test_*.py / *_test.py / conftest.py / tests·test 폴더 안 파일"""
    files: dict[str, tuple[Path, bool]] = {}
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in codemap.IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
                             and not (Path(dirpath) / d).is_symlink())
        in_tests = any(p in ("tests", "test") for p in Path(dirpath).relative_to(root).parts)
        for fn in sorted(filenames):
            is_test = fn.endswith(".py") and (fn.startswith("test_") or fn.endswith("_test.py"))
            if fn.endswith(".py") and (is_test or fn == "conftest.py" or in_tests):
                if len(files) >= MAX_FILES:
                    warnings.append(f"파일이 {MAX_FILES}개를 넘어 나머지는 건너뜀")
                    return files
                path = Path(dirpath) / fn
                if not codemap._inside_root(path, root_res):
                    continue
                files[path.relative_to(root).as_posix()] = (path, is_test)
    return files


def _parse_all(files: dict[str, tuple[Path, bool]], warnings: list[str]) -> dict[str, _Mod]:
    mods: dict[str, _Mod] = {}
    for rel, (path, _) in files.items():
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                warnings.append(f"{rel}: 건너뜀(1MB 초과)")
                continue
            mods[rel] = _Mod(rel, ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=rel))
        except SyntaxError as e:
            warnings.append(f"{rel}: 건너뜀(문법 오류 {e.lineno}번 줄: {e.msg})")
        except (OSError, ValueError, RecursionError) as e:
            warnings.append(f"{rel}: 건너뜀({type(e).__name__})")
    return mods


def _note(id_: str, title: str, file: str, line: int, what: str, why: str, fix: str, lesson: str) -> dict[str, Any]:
    return {"id": id_, "suspected": True, "title": title, "file": file, "line": line, "what": what, "why": why, "fix": fix, "lesson": lesson}


def _build(root: Path, routes: list[dict[str, Any]], codemap: Any, warnings: list[str]) -> dict[str, Any]:
    files = _collect(root, codemap, warnings)
    mods = _parse_all(files, warnings)
    an = _Analyzer(mods)

    compiled = [(_path_template_to_regex(r["full_path"]), r, _static_segments(r["full_path"])) for r in routes]

    def match(rec: dict[str, Any]) -> str | None:
        if rec["path"] is None or rec["method"] is None:
            return None
        hits = [(seg, r) for rx, r, seg in compiled if r["method"] == rec["method"] and rx.match(rec["path"])]
        if not hits:
            return None
        best = max(hits, key=lambda h: h[0])[1]  # 정적 세그먼트가 많은 쪽 (max 는 동점이면 먼저 나온 것)
        return f"{best['method']} {best['full_path']}"

    def public(rec: dict[str, Any], via: str | None = None) -> dict[str, Any]:
        return {
            "method": rec["method"] or "", "path": rec["path"] or "", "line": rec["line"], "file": rec["file"],
            "via": via or rec["via"], "endpoint": match(rec), "status_asserts": sorted(set(rec["status_asserts"])),
        }

    tests: list[dict[str, Any]] = []
    fixtures: list[dict[str, Any]] = []
    overrides: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    test_files = 0

    for rel in sorted(mods):
        mod = mods[rel]
        is_test_file = files[rel][1]
        test_files += is_test_file
        # 오버라이드 (함수마다 한 번, 모듈 최상위 문장 포함)
        top_stmts = [s for s in mod.tree.body if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        overrides += an.overrides_in(top_stmts, rel, None, [])
        fx_by_node = {id(f["node"]): f for f in an.fixtures[rel].values()}
        for qual, (node, cls) in mod.funcs.items():
            an.scan(rel, qual)  # 모든 호출을 an.seen 에 모음 (unmatched 용)
            fx = fx_by_node.get(id(node))
            teardown = [m for m in mod.classes[cls].body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name in ("tearDown", "tearDownClass")] if cls else []
            ovs = an.overrides_in([node], rel, fx["name"] if fx else None, teardown)
            overrides += ovs
            if fx:
                fixtures.append({
                    "name": fx["name"], "file": rel, "line": node.lineno, "scope": fx["scope"], "autouse": fx["autouse"],
                    "depends_on": an.fixture_args(fx),
                    "yields": any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(node)),
                    "calls": [public(c) for c in an.own_fixture_calls(fx)],
                    "overrides": ovs,
                })
                continue
            cls_ok = cls is None or cls.startswith("Test") or any(_tail(b).endswith("TestCase") for b in mod.classes[cls].bases)
            if not (is_test_file and node.name.startswith("test") and cls_ok):
                continue
            parametrized, cases, param_names, uses = _param_info(node)
            if cls:
                uses = uses + _param_info(mod.classes[cls])[3]  # 클래스에 붙인 usefixtures 도 포함
            args = [a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs if a.arg not in ("self", "cls") and a.arg not in param_names]
            wanted = an.visible_autouse(rel) + uses + args
            chain = an.chain(wanted, rel)
            body, body_assert = an.expand(rel, qual)
            calls = [public(c, f"fixture:{f['name']}") for f in chain for c in an.own_fixture_calls(f)] + [public(c) for c in body]
            tests.append({
                "file": rel, "class": cls, "func": node.name, "line": node.lineno,
                "fixtures": [f["name"] for f in chain if f["name"] in uses + args], "parametrized": parametrized, "cases": cases,
                "has_assert": body_assert, "calls": calls,
            })

    tests.sort(key=lambda t: (t["file"], t["line"]))
    fixtures.sort(key=lambda f: (f["file"], f["line"]))
    overrides.sort(key=lambda o: (o["file"], o["line"]))

    unmatched = [
        {"file": r["file"], "line": r["line"], "method": r["method"] or "", "path": r["path"] or "", "reason": r.get("reason", "일치하는 API 없음")}
        for r in sorted(an.seen.values(), key=lambda r: (r["file"], r["line"])) if match(r) is None
    ]

    for o in overrides:
        if not o["cleared"]:
            notes.append(_note(
                "TST-001", "의존성 오버라이드를 정리하지 않음(의심)", o["file"], o["line"],
                "app.dependency_overrides 로 바꿔치기한 의존성을 테스트가 끝난 뒤 되돌리지 않았습니다.",
                "다른 테스트가 같은 앱을 쓰므로 바뀐 상태가 이어져 결과가 오염될 수 있습니다(의심).",
                "픽스처의 yield 뒤나 finally 에서 app.dependency_overrides.clear() 를 호출하세요.", "P23"))
    for t in tests:
        if not t["has_assert"]:
            notes.append(_note(
                "TST-002", "호출만 하고 확인하지 않는 테스트 의심", t["file"], t["line"],
                f"{t['func']} 에 assert · pytest.raises · self.assert* 가 하나도 없습니다.",
                "응답을 확인하지 않으면 API가 망가져도 테스트가 통과합니다(의심).",
                "assert response.status_code == 200 처럼 기대하는 결과를 한 줄 이상 확인하세요.", "P24"))
    db_route = next((r for r in routes if any(DB_DEP_RE.search(p.get("default", "")) for p in r.get("params", []))), None)
    if db_route and tests and not overrides:
        notes.append(_note(
            "TST-003", "테스트가 운영(또는 개발) DB를 건드릴 수 있음(의심)", db_route["file"], db_route["line"],
            "라우트가 Depends(get_db) 로 DB를 받는데 프로젝트 어디에도 dependency_overrides 가 없습니다.",
            "테스트가 실제 DB 파일에 쓰고 지울 수 있어 운영 데이터가 망가질 수 있습니다(의심).",
            "테스트 전용 DB(sqlite 메모리 등)로 get_db 를 app.dependency_overrides 로 바꿔치기하세요.", "P23"))

    return _result(routes, tests, fixtures, overrides, unmatched, notes, warnings, test_files)


def _result(routes: list[dict[str, Any]], tests: list[dict[str, Any]], fixtures: list[dict[str, Any]], overrides: list[dict[str, Any]],
            unmatched: list[dict[str, Any]], notes: list[dict[str, Any]], warnings: list[str], test_files: int) -> dict[str, Any]:
    by_ep: dict[str, dict[str, Any]] = {}
    for t in tests:
        for c in t["calls"]:
            if c["endpoint"]:
                e = by_ep.setdefault(c["endpoint"], {"tests": {}, "codes": set()})
                e["tests"].setdefault((t["file"], t["class"], t["func"], c["via"]), {
                    "file": t["file"], "class": t["class"], "func": t["func"], "line": t["line"], "via": c["via"]})
                e["codes"].update(c["status_asserts"])
    endpoints = []
    for r in routes:
        eid = f"{r['method']} {r['full_path']}"
        e = by_ep.get(eid)
        endpoints.append({
            "id": eid, "method": r["method"], "path": r["full_path"], "covered": e is not None,
            "tests": list(e["tests"].values()) if e else [], "status_asserts": sorted(e["codes"]) if e else [],
        })
    covered = sum(1 for e in endpoints if e["covered"])
    return {
        "summary": {
            "test_files": test_files, "tests": sum(t["cases"] for t in tests), "endpoints": len(endpoints), "covered": covered,
            "percent": round(covered / len(endpoints) * 100, 1) if endpoints else 0.0,
            "fixtures": len(fixtures), "overrides": len(overrides), "unmatched_calls": len(unmatched),
        },
        "tests": tests, "fixtures": fixtures, "overrides": overrides, "endpoints": endpoints,
        "unmatched_calls": unmatched, "notes": notes, "warnings": warnings,
    }


def analyze_test_map(root: Path, proj: dict[str, Any] | None = None) -> dict[str, Any]:
    """테스트 지도. proj 는 이미 scan_project 를 했을 때 다시 하지 않으려고 넘기는 값(선택)."""
    root = ensure_import_paths(root)
    import codemap

    routes = (proj or codemap.scan_project(root))["endpoints"]
    warnings: list[str] = []
    try:
        return _build(root, routes, codemap, warnings)
    except Exception as exc:  # 이상한 테스트 코드 때문에 서버가 500을 내지 않게
        warnings.append(f"테스트 분석 중 오류로 중단했습니다({type(exc).__name__})")
        return _result(routes, [], [], [], [], [], warnings, 0)
