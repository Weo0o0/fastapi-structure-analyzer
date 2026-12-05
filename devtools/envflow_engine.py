#!/usr/bin/env python3
"""
devtools/envflow_engine.py — 환경변수 흐름 지도 엔진 (4일차, 강의 P25~P27)

무엇을: DATABASE_URL 같은 설정값이 어디서 정해지고(.env / Dockerfile / compose / GitHub Actions)
        → 컨테이너로 어떻게 들어가고 → 코드의 어느 줄에서 읽히는지 변수 하나씩 이어 줍니다.
        "컨테이너 안의 localhost는 자기 자신이다" 같은 초보자 실수도 의심 항목(findings)으로 짚습니다.
왜: 표준 라이브러리만 쓰는 제약(PyYAML 금지) 때문에 아주 작은 YAML 파서(parse_yaml_lite)를 직접 둡니다.

분석 대상은 import/실행하지 않고 텍스트·AST로만 읽습니다. 비밀 값 원문은 결과(JSON)·경고 어디에도 담지 않습니다.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths
from audit_engine import SECRET_VAR_RE

MAX_CONFIG_BYTES = 200_000
MAX_CONFIG_LINES = 5000
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 5000
MAX_DEPTH = 4
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
IMAGE_PORTS = {"postgres": 5432, "redis": 6379, "mysql": 3306, "mariadb": 3306, "mongo": 27017}
ENV_WHITELIST_RE = re.compile(r"^(?:PYTHONUNBUFFERED|PYTHONDONTWRITEBYTECODE|TZ|PORT|WEB_CONCURRENCY|UVICORN_.*|LANG|PATH)$")
LIMITS = [
    "YAML은 표준 라이브러리만으로 읽는 간이 파서라 일부만 지원합니다: 블록 매핑/시퀀스, 한 줄 flow 리스트·맵, 따옴표 문자열, 주석, |·> 블록 스칼라, 첫 문서만.",
    "앵커·별칭·병합키(&x, *x, <<:), 복합 키(? ), 여러 줄 flow 컬렉션, 태그(!!str), 탭 들여쓰기, 들여쓰기가 일관되지 않은 파일은 지원하지 않습니다.",
    "지원하지 않는 부분을 만난 YAML 파일은 parsed=false 로 표시하고, 줄 단위로 대문자 변수 이름만 추출합니다(best effort).",
    "스캔 범위: 프로젝트 폴더 아래 깊이 4 이하, .github/workflows 만 점 폴더 예외, 파일당 200KB·5,000줄 상한.",
    "코드에서 읽는 변수는 os.getenv / os.environ / pydantic BaseSettings 만 찾습니다. 환경변수 값은 .env 파일에서 키 이름만 읽습니다.",
]

_REF_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)(?::?[-+?=][^}]*)?\}|([A-Za-z_]\w*))")
_SECRET_REF_RE = re.compile(r"\$\{\{\s*(?:secrets|vars)\.")
_NAME_SECRET_RE = re.compile(r"token|auth|credential|dsn", re.I)
_URL_CRED_RE = re.compile(r"([A-Za-z][\w+.\-]*://[^:/@\s]+:)([^@\s]+)(@)")
_URL_RE = re.compile(r"^([A-Za-z][\w+.\-]*)://(?:[^@/\s]*@)?(\[[^\]]+\]|[^:/\s@]+)(?::(\d+))?")
_DB_SCHEME_RE = re.compile(r"^(?:postgres|mysql|mariadb|redis|mongodb)", re.I)
_COMPOSE_NAME_RE = re.compile(r"^(?:docker-compose|compose)[\w.\-]*\.ya?ml$")
_DOTENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_KV_LINE_RE = re.compile(r"^(\s*(?:-\s+)?[\"']?)([A-Za-z_][\w.\-]*)(\s*[:=]\s*)(.*?)(\s+#.*)?$")
_PURE_REF_RE = re.compile(r"""^["']?\$\{\{?[^}]*\}\}?["']?$""")
_PAIR_RE = re.compile(r"""(\b[A-Za-z_]\w*=)("[^"]*"|'[^']*'|\S+)""")
_FALLBACK_KEY_RE = re.compile(r"^\s*(?:-\s+)?([A-Z][A-Z0-9_]*)\s*[:=]")


def _is_secret_name(name: str) -> bool:
    return bool(SECRET_VAR_RE.search(name) or _NAME_SECRET_RE.search(name))


# ---------------------------------------------------------------------------
# 마스킹 (codemap_xray.read_safe_text_file 도 사용)
# ---------------------------------------------------------------------------
def mask_config_text(text: str, filename: str) -> str:
    """Dockerfile/YAML/ini 의 비밀 값을 [가림]·**** 로 바꿉니다. 줄 수는 그대로 유지합니다(줄 번호 링크 보호)."""
    low = Path(filename).name.lower()
    is_docker = "dockerfile" in low
    if not (is_docker or low.endswith((".yml", ".yaml", ".ini"))):
        return text
    out: list[str] = []
    cont = False  # 앞 줄이 ENV/ARG 이고 \ 로 이어지는 중
    for ln in text.split("\n"):
        if not is_docker:
            m = _KV_LINE_RE.match(ln)
            if m and m.group(4) and _is_secret_name(m.group(2)) and not _PURE_REF_RE.match(m.group(4)):
                keep_quote = m.group(4)[-1] if m.group(4)[-1] in "\"'" and m.group(1)[-1:] in "\"'" else ""
                ln = f"{m.group(1)}{m.group(2)}{m.group(3)}[가림]{keep_quote}{m.group(5) or ''}"
        else:
            stmt = re.match(r"^\s*(ENV|ARG)\s+\S", ln, re.I)
            old = re.match(r"^(\s*ENV\s+)([A-Za-z_]\w*)(\s+)(\S.*)$", ln, re.I)  # 옛 형태: ENV K 값 값
            if old:
                if _is_secret_name(old.group(2)):
                    ln = f"{old.group(1)}{old.group(2)}{old.group(3)}[가림]"
            elif stmt or cont:
                ln = _PAIR_RE.sub(lambda m: m.group(1) + ("[가림]" if _is_secret_name(m.group(1)[:-1]) and not _PURE_REF_RE.match(m.group(2)) else m.group(2)), ln)
            cont = bool(stmt or cont) and ln.rstrip().endswith("\\")
        out.append(_URL_CRED_RE.sub(r"\1****\3", ln))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# .env
# ---------------------------------------------------------------------------
def parse_dotenv(text: str) -> list[dict[str, Any]]:
    """KEY=VALUE 의 키 이름·줄 번호·값 유무만 돌려줍니다(값은 저장하지 않음 — 마스킹 목적)."""
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        if raw.lstrip().startswith("#"):
            continue
        m = _DOTENV_LINE_RE.match(raw)
        if m:
            out.append({"name": m.group(1), "line": i, "has_value": bool(re.sub(r"\s+#.*$|[\"']", "", m.group(2)).strip())})
    return out


# ---------------------------------------------------------------------------
# Dockerfile
# ---------------------------------------------------------------------------
def _refs(text: str, line: int, where: str) -> list[dict[str, Any]]:
    return [{"name": m.group(1) or m.group(2), "line": line, "where": where} for m in _REF_RE.finditer(text)]


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """줄 끝 \\ 로 이어진 줄을 합치고 빈 줄·주석을 뺍니다. (시작 줄 번호, 문장)"""
    out: list[tuple[int, str]] = []
    buf, start = "", 0
    for i, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if not buf:
            start = i
        if s.endswith("\\"):
            buf += s[:-1].rstrip() + " "
        else:
            out.append((start, (buf + s).strip()))
            buf = ""
    if buf:
        out.append((start, buf.strip()))
    return out


def _split_words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def _uvicorn_opts(argv: list[str]) -> dict[str, Any] | None:
    flat: list[str] = []
    for a in argv:
        flat += a.split() if " " in a and "uvicorn" in a else [a]
    if "uvicorn" not in [os.path.basename(a) for a in flat]:
        return None
    names = {"--host": "host", "--port": "port", "--log-level": "log_level", "--workers": "workers"}
    opts: dict[str, Any] = {}
    for i, a in enumerate(flat):
        key, eq, val = a.partition("=")
        if key in names:
            opts[names[key]] = val if eq else (flat[i + 1] if i + 1 < len(flat) else "")
        elif a == "--reload":
            opts["reload"] = True
    return opts


def parse_dockerfile(text: str) -> dict[str, Any]:
    """Dockerfile → {base, args[{name,default,line,scope}], env[{name,value,line}], expose, cmd{uvicorn?}, cmd_line, refs[{name,line,where}]}
    scope: 첫 FROM 앞 ARG = from-only, 뒤 ARG = build, ENV = runtime (value 는 메모리에서만 쓰고 응답에는 싣지 않습니다)."""
    out: dict[str, Any] = {"base": None, "args": [], "env": [], "expose": [], "cmd": {}, "cmd_line": None, "refs": []}
    seen_from = False
    for line, stmt in _logical_lines(text):
        word, _, rest = stmt.partition(" ")
        op, rest = word.upper(), rest.strip()
        if op == "FROM":
            toks = [t for t in rest.split() if not t.startswith("--")]
            if toks:
                out["base"] = toks[0]
                out["refs"] += _refs(toks[0], line, "FROM")
            seen_from = True
        elif op in ("ARG", "ENV") and rest:
            if op == "ENV" and "=" not in rest.split(None, 1)[0]:  # 옛 형태: 첫 공백 뒤 전부가 값
                name, _, value = rest.partition(" ")
                pairs = [(name, value.strip().strip("\"'"))]
            else:
                pairs = [(t.partition("=")[0], t.partition("=")[2] if "=" in t else None) for t in _split_words(rest)]
            for name, value in pairs:
                if op == "ARG":
                    out["args"].append({"name": name, "default": value, "line": line, "scope": "build" if seen_from else "from-only"})
                else:
                    out["env"].append({"name": name, "value": value, "line": line})
                if value:
                    out["refs"] += _refs(value, line, op)
        elif op == "EXPOSE":
            out["expose"] += [int(m.group(1)) for t in rest.split() if (m := re.fullmatch(r"(\d{1,5})(?:/\w+)?", t))]
        elif op in ("CMD", "ENTRYPOINT"):
            argv = None
            if rest.startswith("["):
                try:
                    argv = [str(x) for x in json.loads(rest)]
                except ValueError:
                    pass
            argv = argv if argv is not None else _split_words(rest)
            out["refs"] += _refs(rest, line, op)
            uv = _uvicorn_opts(argv)
            if uv is not None:
                out["cmd"], out["cmd_line"] = {"uvicorn": uv}, line
        elif op == "RUN":
            out["refs"] += _refs(rest, line, "RUN")
    return out


# ---------------------------------------------------------------------------
# YAML 간이 파서
# ---------------------------------------------------------------------------
class _D(dict):
    """parse_yaml_lite 가 돌려주는 매핑. .lines[키] = 줄 번호 (일반 dict 와 == 비교는 그대로 됩니다)"""
    lines: dict[str, int]


class _L(list):
    """parse_yaml_lite 가 돌려주는 시퀀스. .lines[i] = 줄 번호"""
    lines: list[int]


_QUOTED_RE = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'')
_BLOCK_IND_RE = re.compile(r"[|>][-+]?\d?")
_UNSUPPORTED_RE = re.compile(r"(?:^|[\s\[{,:])(?:[&*][A-Za-z_][\w-]*|!{1,2}[A-Za-z]\S*)|(?:^|\s)<<\s*:|^\?\s")


def _strip_comment(s: str) -> str:
    out, q, prev = [], "", " "
    for ch in s:
        if q:
            if ch == q and not (q == '"' and prev == "\\"):
                q = ""
        elif ch in "\"'" and prev in " \t[{,:-":
            q = ch
        elif ch == "#" and prev in " \t":
            break
        out.append(ch)
        prev = ch
    return "".join(out).rstrip()


def _split_kv(c: str) -> tuple[str, str] | None:
    if c[:1] in ("'", '"'):
        end = c.find(c[0], 1)
        rest = c[end + 1:].lstrip() if end > 0 else ""
        return (c[1:end], rest[1:].strip()) if rest.startswith(":") else None
    m = re.search(r":(?:\s|$)", c)
    key = c[: m.start()].strip() if m else ""
    if not key or key[0] in "[{" or '"' in key or "'" in key:
        return None
    return key, c[m.end():].strip()


def _split_top(inner: str) -> list[str]:
    parts, depth, q, cur = [], 0, "", ""
    for ch in inner:
        if q:
            q = "" if ch == q else q
        elif ch in "\"'":
            q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
            continue
        cur += ch
    return parts + [cur]


def parse_yaml_lite(text: str) -> tuple[Any, list[str]]:
    """들여쓰기 기반 간이 YAML 파서. (dict/list/str/None, warnings). 모든 스칼라는 문자열(따옴표만 벗김), eval 미사용.
    미지원(앵커·별칭·병합키·복합 키·태그·탭 들여쓰기·여러 줄 flow·일관되지 않은 들여쓰기)은 warnings 에 적고 그 부분을 건너뜁니다."""
    # shortcut: 앵커·별칭·병합키·여러 줄 flow 미지원, 복잡한 compose/Helm 지원이 필요하면 전용 파서로 교체
    warnings: list[str] = []
    raw = text.splitlines()[:MAX_CONFIG_LINES]
    toks: list[list[Any]] = []  # [들여쓰기, 내용, 줄 번호, 블록 스칼라 원문]
    i, started, skip_indent = 0, False, None
    while i < len(raw):
        line = raw[i]
        i += 1
        lineno = i
        body = _strip_comment(line)
        if not body.strip():
            continue
        lead = line[: len(line) - len(line.lstrip())]
        if "\t" in lead:
            return None, [f"{lineno}번 줄: 탭 들여쓰기는 지원하지 않습니다"]
        s, indent = body.strip(), len(lead)
        if s in ("---", "...") or s.startswith("--- "):
            if started:
                break  # 첫 문서만
            continue
        started = True
        if skip_indent is not None and indent > skip_indent:
            continue
        skip_indent = None
        plain = re.sub(r"\$\{\{.*?\}\}", '""', _QUOTED_RE.sub('""', s))  # GitHub 식 ${{ !x }} 는 태그가 아님
        if _UNSUPPORTED_RE.search(plain):
            warnings.append(f"{lineno}번 줄: 앵커/별칭/병합키/태그/복합 키는 지원하지 않아 건너뜀")
            skip_indent = indent
            continue
        block = None
        if re.search(r"(?:^|:\s|-\s)[|>][-+]?\d?$", s):
            dash = re.match(r"-\s+", s)
            col = indent + dash.end() if dash and _split_kv(s[dash.end():]) else indent
            blk: list[str] = []
            while i < len(raw) and (not raw[i].strip() or len(raw[i]) - len(raw[i].lstrip()) > col):
                blk.append(raw[i])
                i += 1
            while blk and not blk[-1].strip():
                blk.pop()
            cut = min((len(b) - len(b.lstrip()) for b in blk if b.strip()), default=0)
            block = "\n".join(b[cut:] for b in blk)
        toks.append([indent, s, lineno, block])
    n = len(toks)

    def is_item(c: str) -> bool:
        return c == "-" or c.startswith("- ")

    def scalar(s: str, lineno: int) -> Any:
        s = s.strip()
        if not s:
            return None
        if s[0] in "\"'":
            end = s.rfind(s[0])
            return s[1:end] if end > 0 else s
        if s[0] in "[{":
            if not s.endswith("]" if s[0] == "[" else "}"):
                warnings.append(f"{lineno}번 줄: 여러 줄 flow 컬렉션은 지원하지 않아 원문 문자열로 둠")
                return s
            parts = [p.strip() for p in _split_top(s[1:-1]) if p.strip()]
            if s[0] == "[":
                lst = _L(scalar(p, lineno) for p in parts)
                lst.lines = [lineno] * len(lst)
                return lst
            mp = _D()
            mp.lines = {}
            for p in parts:
                kv = _split_kv(p)
                if kv:
                    mp[kv[0]], mp.lines[kv[0]] = scalar(kv[1], lineno), lineno
            return mp
        return s

    def parse_block(i: int, min_indent: int) -> tuple[Any, int]:
        if i >= n or toks[i][0] < min_indent:
            return None, i
        ind = toks[i][0]
        if is_item(toks[i][1]):
            seq = _L()
            seq.lines = []
            while i < n and toks[i][0] == ind and is_item(toks[i][1]):
                t = toks[i]
                after = t[1][1:]
                rest = after.strip()
                col = ind + 1 + (len(after) - len(after.lstrip()))
                if not rest:
                    val, i = parse_block(i + 1, ind + 1)
                elif _split_kv(rest):  # "- key: v" = 항목 안의 매핑 시작 (같은 열의 다음 키가 이어짐)
                    toks[i] = [col, rest, t[2], t[3]]
                    val, i = parse_block(i, col)
                else:
                    val = (t[3] or "") if _BLOCK_IND_RE.fullmatch(rest) else scalar(rest, t[2])
                    i += 1
                seq.append(val)
                seq.lines.append(t[2])
            return seq, i
        d = _D()
        d.lines = {}
        while i < n and toks[i][0] == ind and not is_item(toks[i][1]):
            t = toks[i]
            kv = _split_kv(t[1])
            if kv is None:
                warnings.append(f"{t[2]}번 줄: 해석할 수 없는 줄을 건너뜀")
                i += 1
                continue
            key, v = kv
            if not v:
                if i + 1 < n and toks[i + 1][0] > ind:
                    val, i = parse_block(i + 1, ind + 1)
                elif i + 1 < n and toks[i + 1][0] == ind and is_item(toks[i + 1][1]):
                    val, i = parse_block(i + 1, ind)  # 키와 같은 들여쓰기의 시퀀스
                else:
                    val, i = None, i + 1
            elif _BLOCK_IND_RE.fullmatch(v):
                val, i = t[3] or "", i + 1
            else:
                val, i = scalar(v, t[2]), i + 1
            d[key], d.lines[key] = val, t[2]
        return d, i

    try:
        data, end = parse_block(0, 0)
    except RecursionError:
        return None, warnings + ["중첩이 너무 깊어 해석을 중단했습니다"]
    if end < n:
        warnings.append(f"{toks[end][2]}번 줄: 들여쓰기가 일관되지 않아 나머지를 건너뜀")
    return data if toks else {}, warnings


# ---------------------------------------------------------------------------
# 코드에서 읽는 변수 (AST)
# ---------------------------------------------------------------------------
def _default_kind(node: ast.AST | None) -> str:
    if node is None or (isinstance(node, ast.Constant) and node.value is None):
        return "none"
    return "literal" if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)) else "expr"


def _const_str(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


class _EnvReads(ast.NodeVisitor):
    def __init__(self, rel: str):
        self.rel, self.stack, self.reads = rel, [], []

    def _add(self, name: str, line: int, how: str, dk: str, **extra: Any) -> None:
        self.reads.append({"name": name.upper(), "file": self.rel, "line": line, "func": self.stack[-1] if self.stack else None,
                           "how": how, "default_kind": dk, **extra})

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_Call(self, node: ast.Call) -> None:
        fn = ast.unparse(node.func)
        name = _const_str(node.args[0]) if node.args else None
        if name and fn in ("os.getenv", "getenv", "os.environ.get", "environ.get"):
            default = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "default"), None)
            self._add(name, node.lineno, "os.getenv" if fn.endswith("getenv") else "os.environ.get", _default_kind(default))
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        name = _const_str(node.slice)
        if name and isinstance(node.ctx, ast.Load) and ast.unparse(node.value) in ("os.environ", "environ"):
            self._add(name, node.lineno, "os.environ[]", "none")
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if any(isinstance(b, (ast.Name, ast.Attribute)) and ast.unparse(b).split(".")[-1] == "BaseSettings" for b in node.bases):
            cfg: dict[str, str] = {}
            for item in node.body:  # model_config = SettingsConfigDict(...) / {...} / class Config
                if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "model_config" for t in item.targets):
                    v = item.value
                    pairs = [(k.arg, k.value) for k in v.keywords] if isinstance(v, ast.Call) else list(zip([_const_str(k) for k in v.keys], v.values)) if isinstance(v, ast.Dict) else []
                    cfg |= {k: s for k, val in pairs if k and (s := _const_str(val)) is not None}
                elif isinstance(item, ast.ClassDef) and item.name == "Config":
                    cfg |= {t.id: s for a in item.body if isinstance(a, ast.Assign) for t in a.targets
                            if isinstance(t, ast.Name) and (s := _const_str(a.value)) is not None}
            prefix = cfg.get("env_prefix", "")
            for item in node.body:
                if not (isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)):
                    continue
                field = item.target.id
                if field.startswith("_") or field == "model_config" or "ClassVar" in ast.unparse(item.annotation):
                    continue
                v, alias = item.value, None
                if isinstance(v, ast.Call) and isinstance(v.func, (ast.Name, ast.Attribute)) and ast.unparse(v.func).split(".")[-1] == "Field":
                    alias = next((_const_str(k.value) for k in v.keywords if k.arg in ("alias", "validation_alias") and _const_str(k.value)), None)
                    first = v.args[0] if v.args else next((k.value for k in v.keywords if k.arg == "default"), None)
                    dk = "none" if isinstance(first, ast.Constant) and first.value is Ellipsis else _default_kind(first)
                else:
                    dk = _default_kind(v)
                extra = {"env_file": cfg["env_file"]} if "env_file" in cfg else {}
                self._add(alias or prefix + field, item.lineno, "Settings.field", dk, **extra)
        self.generic_visit(node)


def _read_code_env(root: Path, codemap: Any, warnings: list[str]) -> list[dict[str, Any]]:
    reads: list[dict[str, Any]] = []
    count = 0
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in codemap.IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
                             and not (Path(dirpath) / d).is_symlink())
        for fn in sorted(filenames):
            if not fn.endswith(".py") or fn in codemap.IGNORE_FILES:
                continue
            path = Path(dirpath) / fn
            if not codemap._inside_root(path, root_res):
                continue
            count += 1
            if count > MAX_FILES:
                warnings.append(f"파이썬 파일이 {MAX_FILES}개를 넘어 나머지는 건너뜀")
                return reads
            rel = path.relative_to(root).as_posix()
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    warnings.append(f"{rel}: 건너뜀(1MB 초과)")
                    continue
                visitor = _EnvReads(rel)
                visitor.visit(ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=rel))
                reads += visitor.reads
            except SyntaxError as e:
                warnings.append(f"{rel}: 건너뜀(문법 오류 {e.lineno}번 줄)")
            except (OSError, ValueError, RecursionError) as e:
                warnings.append(f"{rel}: 건너뜀({type(e).__name__})")
    return reads


# ---------------------------------------------------------------------------
# 설정 파일 찾기 · 정의처 모으기
# ---------------------------------------------------------------------------
def _file_kind(rel_dir: tuple[str, ...], fn: str) -> str | None:
    if rel_dir == (".github", "workflows"):
        return "workflow" if fn.endswith((".yml", ".yaml")) else None
    if rel_dir[:1] == (".github",):
        return None
    if fn == "Dockerfile" or fn.startswith("Dockerfile.") or fn.endswith(".Dockerfile"):
        return "dockerfile"
    if _COMPOSE_NAME_RE.match(fn):
        return "compose"
    return "dotenv" if fn == ".env" or fn.startswith(".env.") else None


def _find_files(root: Path, codemap: Any, warnings: list[str]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    root_res = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        parts = Path(dirpath).relative_to(root).parts
        if parts[:1] == (".github",):
            dirnames[:] = [d for d in dirnames if d == "workflows" and not (Path(dirpath) / d).is_symlink()] if parts == (".github",) else []
        else:
            dirnames[:] = sorted(
                d for d in dirnames if len(parts) < MAX_DEPTH and (
                    (d == ".github" and not parts)
                    or (d not in codemap.IGNORE_DIRS and not d.startswith(".") and not d.endswith(".egg-info")))
                and not (Path(dirpath) / d).is_symlink())
        for fn in sorted(filenames):
            kind = _file_kind(parts, fn)
            if kind:
                path = Path(dirpath) / fn
                if not codemap._inside_root(path, root_res):
                    continue
                if len(found) >= MAX_FILES:
                    warnings.append(f"설정 파일이 {MAX_FILES}개를 넘어 나머지는 건너뜀")
                    return found
                found.append((path.relative_to(root).as_posix(), kind))
    return found


def _value_kind(value: str | None) -> str:
    if value is None or value == "":
        return "empty"
    if _SECRET_REF_RE.search(value):
        return "secret_ref"
    return "interpolated" if _REF_RE.search(value) or "${{" in value else "literal"


def _preview(name: str, value: str | None) -> str:
    if not value:
        return ""
    if _URL_CRED_RE.search(value):
        return _URL_CRED_RE.sub(r"\1****\3", value)[:80]
    return "[가림]" if _is_secret_name(name) else value[:80]


def _int(x: Any) -> int | None:
    return int(x) if isinstance(x, (str, int)) and str(x).isdigit() else None


def _parse_port(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return {"host_ip": item.get("host_ip"), "host": _int(item.get("published")), "container": _int(item.get("target"))}
    parts = str(item).split("/")[0].split(":")
    return {"host_ip": parts[0] if len(parts) == 3 else None, "host": _int(parts[-2]) if len(parts) >= 2 else None, "container": _int(parts[-1])}


def _env_items(node: Any) -> list[tuple[str, str | None, int]]:
    """매핑형(K: v)·리스트형(- K=v, - K) environment 를 [(이름, 값, 줄)] 로"""
    lines = getattr(node, "lines", None)
    items: list[tuple[str, str | None, int]] = []
    if isinstance(node, dict):
        items = [(k, v, lines.get(k, 0)) for k, v in node.items() if v is None or isinstance(v, str)]
    elif isinstance(node, list):
        for idx, v in enumerate(node):
            if isinstance(v, str):
                k, eq, val = v.partition("=")
                items.append((k.strip(), val if eq else None, lines[idx] if lines else 0))
    return items


def _url_info(value: str | None) -> tuple[str, str, int | None] | None:
    m = _URL_RE.match((value or "").strip())
    return (m.group(1), m.group(2).strip("[]"), int(m.group(3)) if m.group(3) else None) if m else None


def _strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _finding(id_: str, sev: str, title: str, file: str, line: int, variable: str | None, service: str | None,
             what: str, why: str, fix: str, lesson: str) -> dict[str, Any]:
    return {"id": id_, "suspected": True, "severity": sev, "title": title, "file": file, "line": line,
            "variable": variable, "service": service, "what": what, "why": why, "fix": fix, "lesson": lesson}


_LOCALHOST_WHAT = (
    "컨테이너 안의 localhost 는 그 컨테이너 자기 자신입니다. 같은 compose 네트워크의 다른 컨테이너는 서비스 이름(예: db)이 곧 주소(DNS)입니다. "
    "포트는 ports 의 오른쪽(컨테이너) 값을 쓰고, 왼쪽은 내 컴퓨터(호스트)에서 접속할 때만 씁니다. "
    "내 컴퓨터 터미널에서는 localhost:왼쪽포트 가 맞습니다. 안전한 예: postgresql+psycopg2://library:${POSTGRES_PASSWORD}@db:5432/library"
)


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------
def _empty(warnings: list[str]) -> dict[str, Any]:
    return {
        "summary": {"variables": 0, "services": 0, "workflows": 0, "dockerfiles": 0, "findings": 0, "files_scanned": 0},
        "limits": LIMITS, "files": [], "variables": [], "services": [], "workflows": [], "dockerfiles": [],
        "hostname_notes": [], "findings": [], "warnings": warnings,
    }


def analyze_env_flow(root: Path) -> dict[str, Any]:
    root = ensure_import_paths(root)
    import codemap

    warnings: list[str] = []
    try:
        return _analyze(root, codemap, warnings)
    except Exception as exc:  # 이상한 설정 파일 때문에 서버가 500을 내지 않게
        return _empty(warnings + [f"환경변수 분석 중 오류로 중단했습니다({type(exc).__name__})"])


def _analyze(root: Path, codemap: Any, warnings: list[str]) -> dict[str, Any]:
    files_out: list[dict[str, Any]] = []
    defs: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    dotenv_keys: dict[str, dict[str, int]] = {}  # 파일 → {이름: 줄}
    dockerfiles: list[dict[str, Any]] = []
    docker_arg_scope: dict[str, str] = {}
    refs_seen: set[str] = set()
    services: list[dict[str, Any]] = []
    workflows: list[dict[str, Any]] = []
    texts: dict[str, tuple[str, str]] = {}

    found = _find_files(root, codemap, warnings)
    for rel, kind in found:
        path = root / rel
        try:
            if path.stat().st_size > MAX_CONFIG_BYTES:
                warnings.append(f"{rel}: 건너뜀(200KB 초과)")
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as e:
            warnings.append(f"{rel}: 건너뜀({type(e).__name__})")
            continue
        if len(lines) > MAX_CONFIG_LINES:
            warnings.append(f"{rel}: {MAX_CONFIG_LINES}줄까지만 읽음")
            lines = lines[:MAX_CONFIG_LINES]
        texts[rel] = ("\n".join(lines), kind)
        files_out.append({"path": rel, "kind": kind, "lines": len(lines), "parsed": True})
    file_row = {f["path"]: f for f in files_out}

    def add(name: str, file: str, line: int, kind: str, service: str | None = None, value: str | None = None, *, scope: str = "runtime",
            vk: str | None = None, preview: str | None = None, flow: str = "", consumer: str | None = None) -> None:
        refs_seen.update(m.group(1) or m.group(2) for m in _REF_RE.finditer(value or ""))
        defs.append({
            "name": name.upper(), "file": file, "line": line, "kind": kind, "service": service,
            "value_kind": vk or _value_kind(value), "value_preview": _preview(name, value) if preview is None else preview,
            "_value": value, "_scope": scope, "_flow": flow, "_consumer": consumer,
        })

    # 1) dotenv
    for rel, (text, kind) in texts.items():
        if kind == "dotenv":
            keys = parse_dotenv(text)
            dotenv_keys[rel] = {k["name"]: k["line"] for k in keys}
            for k in keys:
                add(k["name"], rel, k["line"], "dotenv", vk="literal" if k["has_value"] else "empty",
                    preview="[가림]" if k["has_value"] else "", flow=f"{rel}:{k['line']} 에 정의")

    # 2) Dockerfile
    for rel, (text, kind) in texts.items():
        if kind != "dockerfile":
            continue
        d = parse_dockerfile(text)
        refs_seen.update(r["name"] for r in d["refs"])
        for a in d["args"]:
            docker_arg_scope[a["name"].upper()] = a["scope"]
            add(a["name"], rel, a["line"], "dockerfile.arg", None, a["default"], scope=a["scope"],
                flow=f"{rel}:{a['line']} ARG ({'FROM 줄에서만' if a['scope'] == 'from-only' else '빌드 중에만'} 쓰임)")
        for e in d["env"]:
            add(e["name"], rel, e["line"], "dockerfile.env", None, e["value"], flow=f"{rel}:{e['line']} ENV (이미지에 남아 실행 중에도 보임)")
        dockerfiles.append({"file": rel, "base": d["base"], "args": [a["name"] for a in d["args"]], "env": [e["name"] for e in d["env"]],
                            "expose": d["expose"], "cmd": d["cmd"]})
        uv = d["cmd"].get("uvicorn")
        if uv is not None and uv.get("host") in (None, "127.0.0.1", "localhost"):
            findings.append(_finding(
                "ENV-006", "MEDIUM", "Dockerfile CMD가 컨테이너 밖에서 안 열릴 수 있음(의심)", rel, d["cmd_line"] or 0, None, None,
                "uvicorn 이 127.0.0.1 에서만 요청을 받습니다(--host 를 안 쓴 경우 기본값도 127.0.0.1).",
                "컨테이너 안의 127.0.0.1 은 컨테이너 자기 자신이라 밖(내 컴퓨터)에서 접속할 수 없습니다.",
                "CMD 에 --host 0.0.0.0 을 쓰고, 내 컴퓨터에 열리는 범위는 compose ports 의 127.0.0.1:8000:8000 으로 제한하세요.", "P26"))

    # 3) compose / 워크플로 (간이 YAML)
    parsed_yaml: dict[str, Any] = {}
    for rel, (text, kind) in texts.items():
        if kind not in ("compose", "workflow"):
            continue
        try:
            data, ywarn = parse_yaml_lite(text)
        except Exception as e:  # 파서 버그가 서버를 죽이지 않게
            data, ywarn = None, [f"해석 중 오류({type(e).__name__})"]
        if ywarn or not isinstance(data, dict):
            file_row[rel]["parsed"] = False
            warnings += [f"{rel}: {w}" for w in ywarn] or [f"{rel}: 최상위가 매핑이 아니라 건너뜀"]
            for i, ln in enumerate(text.split("\n"), 1):  # best effort: 대문자 변수 이름만
                m = _FALLBACK_KEY_RE.match(ln)
                if m:
                    add(m.group(1), rel, i, "fallback", vk="empty", preview="", flow=f"{rel}:{i} (간이 추출)")
            continue
        parsed_yaml[rel] = data

    for rel, data in parsed_yaml.items():
        if file_row[rel]["kind"] == "compose":
            _compose(rel, data, add, services, findings, dotenv_keys, docker_arg_scope)
        else:
            _workflow(rel, data, add, workflows, findings)

    # shortcut: 같은 파일의 동일 URL 비밀번호는 ENV-001 1건만 보고, 변수별 개별 보고가 필요하면 seen_pw 제거
    seen_pw: set[tuple[str, str]] = set()
    for d in defs:
        value = d["_value"]
        if d["kind"] not in ("dockerfile.env", "dockerfile.arg", "compose.environment", "workflow.env") or d["value_kind"] != "literal":
            continue
        url_pw = (m.group(2) if (m := _URL_CRED_RE.search(value)) and "$" not in m.group(2) else None)
        by_name = bool(SECRET_VAR_RE.search(d["name"]))
        if by_name or (url_pw and (d["file"], url_pw) not in seen_pw):
            if not by_name:
                seen_pw.add((d["file"], url_pw))
            fake = (value if by_name else url_pw).startswith("FAKE-")
            findings.append(_finding(
                "ENV-001", "LOW" if fake else "HIGH", "비밀값이 파일에 그대로 적힘(의심)", d["file"], d["line"], d["name"], d["service"],
                "비밀번호·키 같은 값이 설정 파일에 그대로 적혀 있습니다.",
                "파일이 저장소에 올라가면 누구나 값을 볼 수 있고, 한 번 올라간 값은 기록에서 지우기 어렵습니다."
                + (" FAKE 값(학습용)이라 실제 위험은 없지만 패턴은 같습니다." if fake else ""),
                "값은 .env(저장소 제외)나 CI secrets 에 두고, 설정 파일에서는 ${POSTGRES_PASSWORD} 처럼 이름으로 참조하세요.", "P26"))

    # 4) 코드 읽기
    reads = _read_code_env(root, codemap, warnings)
    read_names = {r["name"] for r in reads}
    defined = {d["name"] for d in defs}
    seen3: set[str] = set()
    for r in reads:
        if r["default_kind"] == "none" and r["name"] not in defined and r["name"] not in seen3:
            seen3.add(r["name"])
            findings.append(_finding(
                "ENV-003", "MEDIUM", "코드가 필수로 읽는 변수가 어디에도 정의되지 않음", r["file"], r["line"], r["name"], None,
                f"코드({r['file']}:{r['line']})가 {r['name']} 를 꼭 필요로 하는데 Dockerfile·compose·워크플로·.env 어디에도 정의되어 있지 않습니다.",
                "컨테이너나 CI 에서 실행하면 값이 없어 KeyError 로 시작하지 못하거나 None 으로 동작할 수 있습니다.",
                f"compose 의 environment 또는 .env.example 에 {r['name']} 를 추가하세요.", "P26"))

    # ENV-004 (compose 서비스 중 build 가 있는 것 = 우리 앱)
    for s in services:
        if s["build"] is None:
            continue
        for name, line in s["_env_names"]:
            if name.upper() not in read_names and not ENV_WHITELIST_RE.match(name.upper()):
                findings.append(_finding(
                    "ENV-004", "LOW", "설정에 넣은 변수를 코드가 읽지 않음(이름 오타 의심)", s["file"], line, name.upper(), s["name"],
                    f"compose 서비스 {s['name']} 의 environment 에 넣은 {name.upper()} 를 앱 코드가 어디서도 읽지 않습니다.",
                    "변수 이름 철자가 코드와 달라서 설정이 적용되지 않을 수 있습니다(의심).",
                    "코드의 os.getenv(...) 이름과 철자를 맞추거나, 쓰지 않는 변수라면 지우세요.", "P27"))

    findings.sort(key=lambda f: (f["id"], f["file"], f["line"]))

    # 5) 변수별로 모으기
    by_def: dict[str, list[dict[str, Any]]] = {}
    for d in defs:
        by_def.setdefault(d["name"], []).append(d)
    by_read: dict[str, list[dict[str, Any]]] = {}
    for r in reads:
        by_read.setdefault(r["name"], []).append(r)
    secret_vars = {f["variable"] for f in findings if f["id"] == "ENV-001"}
    undefined_vars = {f["variable"] for f in findings if f["id"] == "ENV-003"}
    rank = {"runtime": 2, "build": 1, "from-only": 0}
    variables = []
    for name in sorted(set(by_def) | set(by_read)):
        ds, rs = by_def.get(name, []), by_read.get(name, [])
        consumer = next((d["_consumer"] for d in ds if d["_consumer"]), None)
        only_dotenv = all(d["kind"] == "dotenv" for d in ds)
        flow = [x for d in ds if d["_flow"] and (only_dotenv or d["kind"] != "dotenv") for x in d["_flow"].split("\n")]
        flow += [f"→ {r['file']}:{r['line']} {r['how']}" + (f" (env_file {r['env_file']})" if r.get("env_file") else "") for r in rs]
        if consumer:
            flow.append(f"→ {consumer} 이(가) 읽음")
        if name in secret_vars:
            status = "literal_secret"
        elif name in undefined_vars:
            status = "undefined_for_code"
        elif ds and not rs and not consumer and name not in refs_seen and not ENV_WHITELIST_RE.match(name):
            status = "unused_in_code"
        else:
            status = "ok"
        variables.append({
            "name": name,
            "scope": max((d["_scope"] for d in ds), key=rank.get, default="runtime"),
            "defined_in": [{k: d[k] for k in ("file", "line", "kind", "service", "value_kind", "value_preview")} for d in ds],
            "read_in_code": [{k: r.get(k) for k in ("file", "line", "func", "how", "default_kind")} for r in rs],
            "consumer": consumer, "flow": flow, "status": status,
        })

    notes = []
    for s in services:
        pub = next((p for p in s["ports"] if p["host"]), None)
        cport = next((p["container"] for p in s["ports"] if p["container"]), None) or (s["_ports_all"][0] if s["_ports_all"] else None)
        notes.append({
            "service": s["name"], "file": s["file"],
            "from_host": f"localhost:{pub['host']}" if pub else None,
            "from_other_container": f"{s['name']}:{cport}" if cport else s["name"],
        })
    services_out = [{k: v for k, v in s.items() if not k.startswith("_")} for s in services]
    return {
        "summary": {"variables": len(variables), "services": len(services_out), "workflows": len(workflows),
                    "dockerfiles": len(dockerfiles), "findings": len(findings), "files_scanned": len(files_out)},
        "limits": LIMITS, "files": files_out, "variables": variables, "services": services_out, "workflows": workflows,
        "dockerfiles": dockerfiles, "hostname_notes": notes, "findings": findings, "warnings": warnings,
    }


def _compose(rel: str, data: dict[str, Any], add: Any, services_out: list[dict[str, Any]], findings: list[dict[str, Any]],
             dotenv_keys: dict[str, dict[str, int]], docker_arg_scope: dict[str, str]) -> None:
    svcs = data.get("services")
    if not isinstance(svcs, dict):
        return
    folder = Path(rel).parent
    local_env = dotenv_keys.get((folder / ".env").as_posix(), {})  # compose 는 같은 폴더 .env 로 ${VAR} 를 채웁니다
    infos: dict[str, dict[str, Any]] = {}
    for sname, svc in svcs.items():
        if not isinstance(svc, dict):
            continue
        build, image = svc.get("build"), svc.get("image") if isinstance(svc.get("image"), str) else None
        ctx = build.get("context", ".") if isinstance(build, dict) else build
        hc = svc.get("healthcheck")
        ports = [_parse_port(p) for p in svc.get("ports") or [] if isinstance(p, (str, dict))]
        default_port = IMAGE_PORTS.get((image or "").split("/")[-1].split(":")[0])
        all_ports = [p["container"] for p in ports if p["container"]] + [x for x in (_int(e) for e in (svc.get("expose") or []) if isinstance(e, str)) if x]
        if default_port:
            all_ports.append(default_port)
        dep = svc.get("depends_on")
        deps = [{"service": d, "condition": None, "_line": getattr(dep, "lines", [0] * len(dep))[i]} for i, d in enumerate(dep) if isinstance(d, str)] if isinstance(dep, list) else [
            {"service": d, "condition": v.get("condition") if isinstance(v, dict) else None, "_line": dep.lines.get(d, 0)} for d, v in dep.items()] if isinstance(dep, dict) else []
        env_files = [e if isinstance(e, str) else e.get("path", "") for e in ([svc["env_file"]] if isinstance(svc.get("env_file"), str) else svc.get("env_file") or []) if isinstance(e, (str, dict))]
        env = _env_items(svc.get("environment"))
        info = {
            "name": sname, "file": rel, "build": (ctx if isinstance(ctx, str) else ".") if build is not None else None, "image": image, "ports": ports,
            "depends_on": [{"service": d["service"], "condition": d["condition"]} for d in deps], "env_file": env_files,
            "healthcheck": bool(hc) and not (isinstance(hc, dict) and str(hc.get("disable", "")).lower() == "true"),
            "_ports_all": all_ports, "_env": env, "_env_names": [(n, ln) for n, _, ln in env], "_deps": deps,
        }
        infos[sname] = info
        services_out.append(info)
        consumer = f"image:{image}" if image and build is None else None
        for name, value, line in env:
            flow = f"{rel}:{sname}.environment"
            refs = [m.group(1) or m.group(2) for m in _REF_RE.finditer(value or "")]
            if refs:
                flow += f" (보간 ${{{refs[0]}}})"
                if refs[0] in local_env:
                    flow += f"\n→ {(folder / '.env').as_posix()}:{local_env[refs[0]]} 에서 채워짐"
                elif re.search(r"\$\{" + re.escape(refs[0]) + r":?-", value or ""):
                    flow += "\n→ 기본값을 씀"
                else:
                    flow += "\n→ 호스트 환경에서 채워져야 함"
            add(name, rel, line, "compose.environment", sname, value, flow=flow + "\n→ 컨테이너 환경변수", consumer=consumer)
        for e in env_files:
            target = (folder / e).as_posix() if e else ""
            for k, ln in dotenv_keys.get(target, {}).items():
                add(k, target, ln, "compose.env_file", sname, None, vk="literal", preview="[가림]", flow=f"{rel}:{sname}.env_file → {target}:{ln}", consumer=consumer)
        bargs = build.get("args") if isinstance(build, dict) else None
        for name, value, line in _env_items(bargs):
            add(name, rel, line, "compose.build_args", sname, value, scope=docker_arg_scope.get(name.upper(), "build"),
                flow=f"{rel}:{sname}.build.args → Dockerfile ARG")
    # 이 파일 안에서 서로 부르는 주소 검사 (ENV-002/005/007)
    for sname, s in infos.items():
        own = set(s["_ports_all"])
        others = {p for n, o in infos.items() if n != sname for p in o["_ports_all"]}
        for name, value, line in s["_env"]:
            if not value:
                continue
            url = _url_info(value)
            if not url:
                continue
            scheme, host, port = url
            if host in LOCAL_HOSTS and not (port in own) and (_DB_SCHEME_RE.match(scheme) or port in others):
                findings.append(_finding(
                    "ENV-002", "MEDIUM", "컨테이너 안에서 localhost로 다른 서비스에 접속(의심)", rel, line, name.upper(), sname,
                    _LOCALHOST_WHAT, "컨테이너가 자기 자신에게 접속하려 해서 연결이 거절됩니다.",
                    "호스트 부분을 서비스 이름으로 바꾸세요(예: @db:5432). 포트는 ports 의 오른쪽(컨테이너) 값입니다.", "P27"))
            target = infos.get(host)
            if target and port and any(p["host"] == port and p["container"] != port for p in target["ports"]):
                cport = next(p["container"] for p in target["ports"] if p["host"] == port)
                findings.append(_finding(
                    "ENV-005", "MEDIUM", "컨테이너끼리 부를 때 호스트 공개 포트를 씀(의심)", rel, line, name.upper(), sname,
                    f"컨테이너끼리 접속하는 주소가 {host} 서비스의 호스트 공개 포트({port})를 쓰고 있습니다.",
                    f"컨테이너 사이에서는 서비스의 컨테이너 포트({cport})를 써야 해서 연결이 안 될 수 있습니다.",
                    f"@{host}:{port} 를 @{host}:{cport} 로 바꾸세요. 호스트 포트는 내 컴퓨터에서 접속할 때만 씁니다.", "P27"))
        for d in s["_deps"]:
            if d["condition"] != "service_healthy":
                findings.append(_finding(
                    "ENV-007", "LOW", "depends_on이 준비 완료까지는 기다리지 않음", rel, d["_line"], None, sname,
                    "depends_on 은 컨테이너를 켜는 순서만 정하고, 상대가 준비될 때까지는 기다리지 않습니다.",
                    f"{d['service']} 가 아직 준비되지 않았는데 {sname} 가 접속하면 실패할 수 있습니다.",
                    "상대 서비스에 healthcheck 를 두고 depends_on 에 condition: service_healthy 를 쓰세요.", "P27"))


def _workflow(rel: str, data: dict[str, Any], add: Any, workflows_out: list[dict[str, Any]], findings: list[dict[str, Any]]) -> None:
    wf_env = _env_items(data.get("env"))
    for name, value, line in wf_env:
        add(name, rel, line, "workflow.env", None, value, flow=f"{rel}:워크플로 env")
    on = data.get("on")
    triggers = [on] if isinstance(on, str) else [x for x in on if isinstance(x, str)] if isinstance(on, list) else list(on) if isinstance(on, dict) else []
    jobs_out = []
    jobs = data.get("jobs")
    for jid, job in (jobs.items() if isinstance(jobs, dict) else []):
        if not isinstance(job, dict):
            continue
        container = job.get("container")
        image = container if isinstance(container, str) else container.get("image") if isinstance(container, dict) else None
        steps = [s for s in job.get("steps") or [] if isinstance(s, dict)] if isinstance(job.get("steps"), list) else []
        job_env = _env_items(job.get("env"))
        step_env = [it for s in steps for it in _env_items(s.get("env"))]
        for name, value, line in job_env + step_env:
            add(name, rel, line, "workflow.env", jid, value, flow=f"{rel}:{jid} env")
        secrets: list[str] = []
        for text in list(_strings(job)) + [v for _, v, _ in wf_env if v]:
            secrets += [s for s in re.findall(r"secrets\.([A-Za-z_]\w*)", text) if s not in secrets]
        runs_on = job.get("runs-on")
        jobs_out.append({
            "id": jid, "runs_on": runs_on if isinstance(runs_on, str) else list(runs_on) if isinstance(runs_on, list) else None,
            "container": image, "uses": [s["uses"] for s in steps if isinstance(s.get("uses"), str)], "secrets_used": secrets,
            "env": list(dict.fromkeys(n for n, _, _ in wf_env + job_env)),
        })
        if image:  # 러너 자체가 아닌 컨테이너 안에서 도는 잡만 localhost 가 "자기 자신" 문제를 만듭니다
            for name, value, line in wf_env + job_env + step_env:
                url = _url_info(value)
                if url and url[1] in LOCAL_HOSTS and (_DB_SCHEME_RE.match(url[0]) or url[2] in IMAGE_PORTS.values()):
                    findings.append(_finding(
                        "ENV-002", "MEDIUM", "컨테이너 안에서 localhost로 다른 서비스에 접속(의심)", rel, line, name.upper(), jid,
                        _LOCALHOST_WHAT, "컨테이너 잡 안의 localhost 는 그 잡 컨테이너 자신이라 서비스 컨테이너에 닿지 않습니다.",
                        "services 에 적은 서비스 이름(예: postgres)을 호스트로 쓰세요.", "P27"))
    workflows_out.append({"file": rel, "name": data.get("name") if isinstance(data.get("name"), str) else Path(rel).stem, "triggers": triggers, "jobs": jobs_out})
