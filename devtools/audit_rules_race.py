"""TOCTOU 읽기·쓰기 순서를 AST로 살펴 경쟁 조건 의심을 찾습니다."""
from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import rule_catalog
import testmap_engine
from audit_rules_kisa import _functions, _parse_project, _rule_fail, _text

COUNTER_ATTRS = re.compile(r"^(?:stock|quantity|qty|count|remaining|available|balance|seats|inventory|points|credits)$", re.I)
CHECK_NAME_RE = re.compile(r"^(?:(?:find|get|exists|has|count|is)_\w+|first|one_or_none|scalar|count|exists)$", re.I)
WHAT = rule_catalog.RACE_WHAT
_COMPARE = (ast.GtE, ast.Gt, ast.LtE, ast.Lt, ast.NotEq)


def _tail(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _attr(node: ast.AST) -> tuple[str, str] | None:
    if isinstance(node, ast.Attribute) and COUNTER_ATTRS.fullmatch(node.attr):
        return _text(node.value), node.attr
    return None


def _orm_vars(fn: ast.FunctionDef | ast.AsyncFunctionDef, model_names: set[str]) -> set[str]:
    known = {a.arg for a in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
             if _text(a.annotation).split(".")[-1] in model_names}
    for n in ast.walk(fn):
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            value = n.value
            made = isinstance(value, ast.Call) and (
                _tail(value.func) == "get" and any(_text(a).split(".")[-1] in model_names for a in value.args)
                or _tail(value.func) in model_names
                or any(_tail(x.func) in {"first", "one", "one_or_none", "all"} for x in ast.walk(value) if isinstance(x, ast.Call))
                or any(_tail(x.func) == "scalars" for x in ast.walk(value) if isinstance(x, ast.Call))
            )
            made |= isinstance(value, ast.Subscript) and any(isinstance(x, ast.Call) and _tail(x.func) == "all" and
                                                               any(_text(a).split(".")[-1] in model_names for a in x.args) for x in ast.walk(value))
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            known.update(t.id for t in targets if isinstance(t, ast.Name) and made)
    return known


def _safe(fn: ast.AST, attrs: set[str], models: dict[str, ast.ClassDef]) -> bool:
    src = ast.unparse(fn)
    if ".with_for_update(" in src or "SERIALIZABLE" in src.upper() or re.search(r"\bSELECT\b[\s\S]*\bFOR\s+UPDATE\b", src, re.I):
        return True
    has_update = any(isinstance(n, ast.Call) and _tail(n.func) == "update" for n in ast.walk(fn))
    if has_update and any(isinstance(n, ast.Call) and _tail(n.func) in {"where", "filter"} and
                          any(isinstance(c, ast.Compare) and any(isinstance(op, _COMPARE) for op in c.ops) and
                              any(isinstance(x, ast.Attribute) and x.attr in attrs for x in ast.walk(c)) for c in ast.walk(n))
                          for n in ast.walk(fn)):
        return True
    if any(re.search(rf"\bWHERE\b[\s\S]*\b{re.escape(attr)}\b\s*(?:>=|>|<=|<|!=)", src, re.I) for attr in attrs):
        return True
    if any(isinstance(n, ast.ExceptHandler) and _tail(n.type) == "IntegrityError" for n in ast.walk(fn)):
        for model in models.values():
            if any(isinstance(n, ast.Call) and _tail(n.func) == "CheckConstraint" and any(a in _text(n) and ">= 0" in _text(n) for a in attrs) for n in ast.walk(model)):
                return True
    return False


def _unique_fields(model: ast.ClassDef) -> list[set[str]]:
    unique: list[set[str]] = []
    for stmt in model.body:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target] if isinstance(stmt, ast.AnnAssign) else []
        value = stmt.value if isinstance(stmt, (ast.Assign, ast.AnnAssign)) else None
        if isinstance(value, ast.Call) and _tail(value.func) in {"Column", "mapped_column"} and any(k.arg == "unique" and _text(k.value) == "True" for k in value.keywords):
            unique.extend({t.id} for t in targets if isinstance(t, ast.Name))
    for n in ast.walk(model):
        if isinstance(n, ast.Call) and _tail(n.func) in {"UniqueConstraint", "Index"}:
            values = n.args[1:] if _tail(n.func) == "Index" else n.args
            args = {_text(a).strip("'\"") for a in values if isinstance(a, ast.Constant) and isinstance(a.value, str)}
            if args and (_tail(n.func) == "UniqueConstraint" or any(k.arg == "unique" and _text(k.value) == "True" for k in n.keywords)):
                unique.append(args)
    return unique


def _query_info(node: ast.AST) -> tuple[str, set[str], str] | None:
    calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
    terminal = next((_tail(n.func) for n in calls if _tail(n.func) in {"first", "one_or_none", "scalar", "count", "all"} or CHECK_NAME_RE.fullmatch(_tail(n.func))), "")
    if not terminal:
        return None
    model = next((_text(n.args[0]).split(".")[-1] for n in calls if _tail(n.func) in {"query", "select"} and n.args), "")
    filters: set[str] = set()
    for n in calls:
        if _tail(n.func) == "filter_by":
            filters.update(k.arg for k in n.keywords if k.arg)
        if _tail(n.func) in {"where", "filter"}:
            for sub in ast.walk(n):
                if isinstance(sub, ast.Compare) and isinstance(sub.left, ast.Attribute) and isinstance(sub.left.value, ast.Name) and sub.left.value.id == model:
                    filters.add(sub.left.attr)
    return (model, filters, terminal) if model else None


def _rule_duplicate_add(ctx: Any, models: dict[str, ast.ClassDef], errors: list[dict[str, str]] | None = None) -> None:
    for fn in _functions(ctx.tree):
        try:
            _duplicate_add_fn(ctx, models, fn)
        except Exception as e:
            if errors is not None:
                errors.append(_rule_fail("TOC-002", "race", ctx.rel, e))


def _duplicate_add_fn(ctx: Any, models: dict[str, ast.ClassDef], fn: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        queries: dict[str, tuple[ast.AST, str, set[str], str]] = {}
        for n in ast.walk(fn):
            if isinstance(n, (ast.Assign, ast.AnnAssign)):
                if n.value is None:
                    continue
                info = _query_info(n.value)
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                if info:
                    for t in targets:
                        if isinstance(t, ast.Name):
                            queries[t.id] = (n, *info)
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and _tail(n.func) in {"add", "add_all", "insert"}]
        for name, (query, model, filters, terminal) in queries.items():
            matching_adds = [c for c in calls if c.lineno > query.lineno and (not model or any(isinstance(x, ast.Call) and _tail(x.func) == model for x in ast.walk(c)))]
            if not any(isinstance(n, ast.If) and name in {x.id for x in ast.walk(n.test) if isinstance(x, ast.Name)} and n.lineno > query.lineno
                       and any(c.lineno > n.lineno for c in matching_adds) for n in ast.walk(fn)):
                continue
            add = next((c for c in matching_adds), None)
            if add is None:
                continue
            is_count = terminal == "count" or terminal == "all" and any(isinstance(c, ast.Call) and _tail(c.func) == "len" for c in ast.walk(query))
            if not is_count and model in models and any(u <= filters for u in _unique_fields(models[model])):
                continue
            if _safe(fn, set(), models):
                continue
            if is_count:
                _emit(ctx.add_finding, "TOC-002", "MEDIUM", ctx.rel, query.lineno, fn.name,
                      f"경쟁 조건(TOCTOU) 의심 — 개수를 확인한 뒤 추가하는 사이 한도를 넘을 수 있습니다 (개수 제한, {fn.name})",
                      ctx.lines[query.lineno - 1] if query.lineno <= len(ctx.lines) else "")
            else:
                _emit(ctx.add_finding, "TOC-002", "HIGH", ctx.rel, query.lineno, fn.name,
                      f"경쟁 조건(TOCTOU) 의심 — 있는지 확인한 뒤 추가하는 사이에 같은 행이 두 번 만들어질 수 있습니다 ({fn.name})",
                      ctx.lines[query.lineno - 1] if query.lineno <= len(ctx.lines) else "")


def _writes(fn: ast.AST, known: set[str]) -> list[tuple[ast.AST, tuple[str, str]]]:
    out = []
    for n in ast.walk(fn):
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, (ast.AugAssign, ast.AnnAssign)) else []
        for t in targets:
            ref = _attr(t)
            if ref and ref[0] in known:
                out.append((n, ref))
    return out


def _emit(add: Callable[..., Any], rid: str, sev: str, rel: str, line: int, func: str, title: str, snippet: str = ""):
    add(rid, sev, "SECURITY", title, rel, line, snippet, WHAT[1], WHAT[2], what=WHAT[0])


def run_rules(root: Path, proj: dict[str, Any], add_finding: Callable[..., Any]) -> list[dict[str, str]]:
    """KISA와 같은 파싱/테스트 제외 컨텍스트를 사용해 보수적으로 검사합니다."""
    root = root.resolve()
    parsed = list(_parse_project(root, proj))
    model_names = {m["name"] for m in proj.get("models", [])}
    models: dict[str, ast.ClassDef] = {}
    funcs: dict[tuple[str, str], ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for rel, tree, _ in parsed:
        for n in tree.body:
            if isinstance(n, ast.ClassDef) and n.name in model_names:
                models[n.name] = n
        for fn in _functions(tree):
            funcs[(rel, fn.name)] = fn
    caller = testmap_engine._Analyzer({rel: testmap_engine._Mod(rel, tree) for rel, tree, _ in parsed})
    model_nodes = {n.name: n for _, tree, _ in parsed for n in ast.walk(tree)
                   if isinstance(n, ast.ClassDef) and n.name in model_names}
    # shortcut: 비동기(await) 사이 끼어듦·이벤트 루프 내 경쟁·다중 테이블 불변식은 보지 않으며, 지원 요구가 생기면 보강합니다.
    errors: list[dict[str, str]] = []
    for rel, tree, lines in parsed:
        try:
            _rule_duplicate_add(SimpleNamespace(rel=rel, tree=tree, lines=lines, add_finding=add_finding), model_nodes, errors)
        except Exception as e:
            errors.append(_rule_fail("TOC-002", "race", rel, e))
        for fn in _functions(tree):
            try:
                known = _orm_vars(fn, model_names)
                writes = _writes(fn, known)
                local_reads = {}
                for assign in ast.walk(fn):
                    if isinstance(assign, (ast.Assign, ast.AnnAssign)):
                        ref = _attr(assign.value)
                        targets = assign.targets if isinstance(assign, ast.Assign) else [assign.target]
                        if ref and ref[0] in known:
                            local_reads.update({t.id: ref for t in targets if isinstance(t, ast.Name)})
                safe_models = models
                if _safe(fn, {a for _, (_, a) in writes}, safe_models):
                    continue
                checks = []
                for n in ast.walk(fn):
                    if not isinstance(n, ast.If):
                        continue
                    refs = {_attr(x) for x in ast.walk(n.test)}
                    refs = {x for x in refs if x and x[0] in known}
                    refs.update(local_reads[x.id] for x in ast.walk(n.test) if isinstance(x, ast.Name) and x.id in local_reads)
                    following = [w for w, ref in writes if w.lineno > n.lineno and ref in refs]
                    for call in (c for c in ast.walk(fn) if isinstance(c, ast.Call) and c.lineno > n.lineno):
                        callee = caller._callee(caller.mods[rel], call.func)
                        target = funcs.get(callee) if callee else None
                        if not target:
                            continue
                        params = [a.arg for a in target.args.posonlyargs + target.args.args]
                        passed = {params[i] for i, arg in enumerate(call.args) if i < len(params) and isinstance(arg, ast.Name) and any(arg.id == owner for owner, _ in refs)}
                        target_writes = _writes(target, _orm_vars(target, model_names) | passed)
                        if target_writes and not _safe(target, {attr for _, (_, attr) in target_writes}, models):
                            following.extend(call for ref in refs if any(target_ref[1] == ref[1] for _, target_ref in target_writes))
                    if following:
                        checks.append((n, refs, following))
                checks = [check for check in checks if not any(
                    later.lineno > check[0].lineno and check[1] & later_refs and
                    {id(w) for w in check[2]} & {id(w) for w in later_writes}
                    for later, later_refs, later_writes in checks)]
                emitted: set[int] = set()
                for check, refs, following in checks:
                    line = check.lineno
                    severity = "LOW" if re.search(r"\b(?:threading|asyncio)\.Lock\s*\(|\bwith\s+\w*lock\w*\s*:", ast.unparse(fn), re.I) else "HIGH"
                    title = f"경쟁 조건(TOCTOU) 의심 — 재고를 확인한 뒤 줄이는 사이에 다른 요청이 끼어들 수 있습니다 ({fn.name})"
                    if severity == "LOW":
                        title += " (프로세스 내 락 — 서버를 여러 개 띄우면 소용없음)"
                    _emit(add_finding, "TOC-001", severity, rel, line, fn.name, title, lines[line - 1] if line <= len(lines) else "")
                    emitted.update(id(w) for w in following)
                for write, (owner, attr) in writes:
                    if id(write) in emitted or any(check.lineno < write.lineno and attr in {a for _, a in refs} for check, refs, _ in checks):
                        continue
                    _emit(add_finding, "TOC-001", "MEDIUM", rel, write.lineno, fn.name,
                          "덮어쓰기 손실 의심 — 동시에 두 요청이 같은 값을 읽고 각각 더하면 한 번이 사라집니다",
                          lines[write.lineno - 1] if write.lineno <= len(lines) else "")
            except Exception as e:
                errors.append(_rule_fail("TOC-001", "race", rel, e))
                continue
    return errors
