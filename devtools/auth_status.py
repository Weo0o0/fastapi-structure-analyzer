"""인증 별칭과 함수 호출을 AST로 연결해 두 분석기가 함께 쓰는 인덱스입니다."""

from __future__ import annotations

import ast
from pathlib import Path
import re
from typing import Any

STATUS_CODES = {"CONTINUE": 100, "SWITCHING_PROTOCOLS": 101, "PROCESSING": 102, "EARLY_HINTS": 103,
 "OK": 200, "CREATED": 201, "ACCEPTED": 202, "NON_AUTHORITATIVE_INFORMATION": 203, "NO_CONTENT": 204,
 "RESET_CONTENT": 205, "PARTIAL_CONTENT": 206, "MULTIPLE_CHOICES": 300, "MOVED_PERMANENTLY": 301,
 "FOUND": 302, "SEE_OTHER": 303, "NOT_MODIFIED": 304, "TEMPORARY_REDIRECT": 307, "PERMANENT_REDIRECT": 308,
 "BAD_REQUEST": 400, "UNAUTHORIZED": 401, "PAYMENT_REQUIRED": 402, "FORBIDDEN": 403, "NOT_FOUND": 404,
 "METHOD_NOT_ALLOWED": 405, "NOT_ACCEPTABLE": 406, "PROXY_AUTHENTICATION_REQUIRED": 407, "REQUEST_TIMEOUT": 408,
 "CONFLICT": 409, "GONE": 410, "LENGTH_REQUIRED": 411, "PRECONDITION_FAILED": 412, "REQUEST_ENTITY_TOO_LARGE": 413,
 "REQUEST_URI_TOO_LONG": 414, "UNSUPPORTED_MEDIA_TYPE": 415, "REQUESTED_RANGE_NOT_SATISFIABLE": 416,
 "EXPECTATION_FAILED": 417, "IM_A_TEAPOT": 418, "UNPROCESSABLE_ENTITY": 422, "LOCKED": 423, "FAILED_DEPENDENCY": 424,
 "TOO_EARLY": 425, "UPGRADE_REQUIRED": 426, "PRECONDITION_REQUIRED": 428, "TOO_MANY_REQUESTS": 429,
 "REQUEST_HEADER_FIELDS_TOO_LARGE": 431, "UNAVAILABLE_FOR_LEGAL_REASONS": 451, "INTERNAL_SERVER_ERROR": 500,
 "NOT_IMPLEMENTED": 501, "BAD_GATEWAY": 502, "SERVICE_UNAVAILABLE": 503, "GATEWAY_TIMEOUT": 504,
 "HTTP_VERSION_NOT_SUPPORTED": 505}


def dep_callee_name(label: str) -> str:
    """호출 형태 라벨에서 호출 대상 이름만 꺼냅니다. 인자 문자열은 이름 판정에 쓰지 않습니다."""
    text = (label or "").strip()
    if "(" in text:
        text = text.split("(", 1)[0]
    return text.split(".")[-1].strip()


def status_code(expr: str) -> int | None:
    m = re.search(r"(?<![\w])([1-5]\d{2})(?!\w)", expr)
    if m:
        return int(m.group(1))
    m = re.search(r"HTTP_([1-5]\d{2})_", expr)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:HTTP_)?([A-Z][A-Z0-9_]*)$", expr)
    return STATUS_CODES.get(m.group(1)) if m else None


class SourceIndex:
    def __init__(self, root: Path, files: list[dict[str, Any]], codemap: Any):
        self.root = root.resolve()
        self.codemap = codemap
        self.trees: dict[str, ast.Module] = {}
        self.lines: dict[str, list[str]] = {}
        self.imports: dict[str, dict[str, tuple[str, str | None]]] = {}
        self.funcs: dict[tuple[str, str], ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self.classes: dict[tuple[str, str], ast.ClassDef] = {}
        self.aliases: dict[tuple[str, str], tuple[str | None, str | None]] = {}
        paths = {f["path"] for f in files}
        modules = {self._module(p): p for p in paths}
        for f in files:
            rel = f["path"]
            path = (self.root / rel).resolve()
            if not codemap._inside_root(path, self.root) or not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            src = path.read_text(encoding="utf-8", errors="replace")
            self.lines[rel] = src.splitlines()
            try:
                tree = ast.parse(src, filename=rel)
            except SyntaxError:
                continue
            self.trees[rel] = tree
            imports: dict[str, tuple[str, str | None]] = {}
            module = self._module(rel)
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        target = modules.get(a.name)
                        if target:
                            imports[a.asname or a.name.split(".")[0]] = (target, None)
                elif isinstance(n, ast.ImportFrom):
                    base = self._resolve_module(module, n.level, n.module)
                    for a in n.names:
                        if modules.get(f"{base}.{a.name}"):
                            imports[a.asname or a.name] = (modules[f"{base}.{a.name}"], None)
                        elif modules.get(base or ""):
                            imports[a.asname or a.name] = (modules[base], a.name)
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.funcs[(rel, n.name)] = n
                elif isinstance(n, ast.ClassDef):
                    self.classes[(rel, n.name)] = n
            self.imports[rel] = imports
        for rel, tree in self.trees.items():
            for n in tree.body:
                if isinstance(n, (ast.Assign, ast.AnnAssign)):
                    value = n.value
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                    for t in targets:
                        if isinstance(t, ast.Name) and value is not None and self._annotated_dep(value):
                            dep = self._annotated_dep(value)
                            self.aliases[(rel, t.id)] = dep

    @staticmethod
    def _module(rel: str) -> str:
        p = Path(rel).with_suffix("")
        return ".".join(p.parts[:-1] + (() if p.name == "__init__" else (p.name,)))

    @staticmethod
    def _resolve_module(module: str, level: int, name: str | None) -> str:
        parts = module.split(".") if module else []
        if not level:
            return name or ""
        parts = parts[:max(0, len(parts) - level)]
        if name:
            parts.extend(name.split("."))
        return ".".join(parts)

    def text(self, node: ast.AST | None) -> str:
        return self.codemap.safe_unparse(node)

    def _annotated_dep(self, node: ast.AST) -> tuple[str | None, str | None] | None:
        if not isinstance(node, ast.Subscript) or self.text(node.value).split(".")[-1] != "Annotated":
            return None
        args = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        base = self.text(args[0]).split(".")[-1] if args else None
        for arg in args[1:]:
            if isinstance(arg, ast.Call) and self.text(arg.func).split(".")[-1] in ("Depends", "Security"):
                dep = self.text(arg.args[0]).split(".")[-1] if arg.args else base
                return base, dep
        return None

    def resolve(self, rel: str, name: str) -> tuple[str, str]:
        seen: set[tuple[str, str]] = set()
        cur = (rel, name)
        while cur not in seen:
            seen.add(cur)
            alias = self.aliases.get(cur)
            if alias:
                target = alias[1] or alias[0]
                if target:
                    cur = (cur[0], target)
                    continue
            imp = self.imports.get(cur[0], {}).get(cur[1])
            if not imp:
                break
            target_rel, symbol = imp
            cur = (target_rel, symbol or cur[1])
        return cur

    def find_alias(self, rel: str, name: str) -> tuple[str, str, tuple[str | None, str | None]] | None:
        seen: set[tuple[str, str]] = set()
        cur = (rel, name)
        while cur not in seen:
            seen.add(cur)
            if cur in self.aliases:
                return cur[0], cur[1], self.aliases[cur]
            imp = self.imports.get(cur[0], {}).get(cur[1])
            if not imp:
                return None
            cur = (imp[0], imp[1] or cur[1])
        return None

    def dependency_names(self, node: ast.AST, rel: str) -> list[str]:
        out: list[str] = []
        for sub in ast.walk(node):
            name = None
            if isinstance(sub, ast.Call) and self.text(sub.func).split(".")[-1] in ("Depends", "Security"):
                name = self.text(sub.args[0]).split(".")[-1] if sub.args else None
            elif isinstance(sub, ast.Name):
                found = self.find_alias(rel, sub.id)
                if found:
                    name = found[2][1] or found[2][0]
            if name:
                file, symbol = self.resolve(rel, name)
                label = symbol or name
                if label not in out:
                    out.append(label)
        return out

    def annotation_info(self, rel: str, name: str) -> tuple[str, str | None, str, str] | None:
        found = self.find_alias(rel, name)
        if not found:
            return None
        target_rel, symbol, info = found
        return target_rel, info[1], info[0] or "", symbol

    def target(self, rel: str, call: ast.Call) -> tuple[str, str] | None:
        if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
            imp = self.imports.get(rel, {}).get(call.func.value.id)
            if imp and imp[1] is None:
                target = (imp[0], call.func.attr)
                return target if target in self.funcs else None
            return None
        if not isinstance(call.func, ast.Name):
            return None
        target = self.resolve(rel, call.func.id)
        return target if target in self.funcs else None

    def called_functions(self, rel: str, fn: ast.AST, depth: int = 5) -> list[tuple[str, ast.AST]]:
        found: list[tuple[str, ast.AST]] = []
        seen: set[tuple[str, str]] = set()

        def walk(file: str, node: ast.AST, level: int) -> None:
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    target = self.target(file, sub)
                    if target and target not in seen and level < depth:
                        seen.add(target)
                        called = self.funcs[target]
                        found.append((target[0], called))
                        walk(target[0], called, level + 1)
        walk(rel, fn, 0)
        return found
