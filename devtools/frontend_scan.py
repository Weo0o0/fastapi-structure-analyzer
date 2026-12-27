"""선택적 프론트엔드 폴더 스캔·API 호출 매칭·프론트 보안 위험 점검 엔진.

React(.js/.jsx/.ts/.tsx)와 단일 HTML의 <script>·Vanilla JS 코드를 표준 라이브러리(os.walk+정규식)로만
읽어 fetch/apiFetch/axios 호출을 찾고, 백엔드 FastAPI 라우트와 매칭합니다. 프론트 위험 3종은 백엔드
안전 점수와 분리된 목록으로만 돌려줍니다(대상 코드는 import·실행하지 않음).
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

import codemap

TARGET_EXTS = {".js", ".jsx", ".ts", ".tsx", ".html", ".htm"}
HTML_EXTS = {".html", ".htm"}
SKIP_DIRS = {
    "node_modules", ".git", "dist", "build", ".venv", "venv", "__pycache__",
    ".next", ".vite", "coverage",
}
MAX_FILE_BYTES = 1024 * 1024
MAX_FILES = 2000
MAX_DEPTH = 20
MAX_SNIPPET = 200

STATIC_EXT_RE = re.compile(
    r"\.(?:js|mjs|css|png|jpe?g|gif|svg|ico|json|map|woff2?|ttf|eot|webp|html?|txt|xml|pdf|zip|wasm|mp[34]|webm)$",
    re.I,
)
BASE_NAME_RE = re.compile(r"(base|api|url|host|origin)", re.I)
FETCH_CALL_RE = re.compile(r"(?<![\w$.])(?:window\s*\.\s*)?(apiFetch|fetch)\s*\(")
AXIOS_CALL_RE = re.compile(
    r"(?<![\w$.])(?:window\s*\.\s*)?axios\s*\.\s*(get|post|put|patch|delete)\s*\("
)
METHOD_OPT_RE = re.compile(r"\bmethod\s*:\s*['\"`]([A-Za-z]+)['\"`]", re.I)
SCRIPT_BLOCK_RE = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.DOTALL | re.I)

STORAGE_SETITEM_RE = re.compile(
    r"(?:local|session)Storage\s*\.\s*setItem\s*\(\s*(['\"`])([^'\"`]*)\1", re.I
)
STORAGE_KEY_RE = re.compile(r"access_token|refresh_token|token|jwt|auth", re.I)
STORAGE_PROP_RE = re.compile(
    r"(?:local|session)Storage\s*\.\s*([A-Za-z_$][\w$]*)\s*=(?!=)", re.I
)
INNER_HTML_RE = re.compile(r"\.innerHTML\s*=(?!=)\s*([^\n;]*)")
OUTER_HTML_RE = re.compile(r"\.outerHTML\s*=(?!=)")
DOC_WRITE_RE = re.compile(r"\bdocument\s*\.\s*write\s*\(")
KEY_TOKEN_RES = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}"),
)
KEY_ASSIGN_RE = re.compile(
    r"(?P<name>[A-Za-z_$][\w$]*)\s*(?P<sep>[:=])\s*(?P<q>['\"`])(?P<val>[^'\"`]*)(?P=q)",
    re.I,
)

FINDING_META = {
    "FE-SEC-001": ("HIGH", "브라우저 저장소에 인증 토큰 저장", "XSS가 생기면 토큰이 그대로 읽힐 수 있습니다."),
    "FE-SEC-002": ("MEDIUM", "원시 HTML 삽입으로 인한 XSS 의심", "사용자 입력이 섞이면 스크립트가 실행될 수 있습니다."),
    "FE-SEC-003": ("HIGH", "하드코딩된 비밀키 의심", "소스에 저장된 키는 번들·저장소를 통해 유출될 수 있습니다."),
}


class FrontendPathError(ValueError):
    """프론트엔드 폴더 경로 검증 실패 (한국어 메시지)."""


def resolve_frontend_dir(raw: Any) -> Path:
    """프론트엔드 폴더 경로를 검증해 실제 경로로 돌려줍니다.

    상대 경로는 현재 작업 폴더 기준, ~는 사용자 홈으로 풉니다. 마지막 요소 자체가 심볼릭 링크면
    거절하고(상위 폴더의 심볼릭 링크는 실제 경로로 풀어 허용), 존재하는 디렉터리만 받습니다.
    """
    if not isinstance(raw, str):
        raise FrontendPathError("프론트엔드 폴더 경로는 문자열이어야 합니다.")
    text = raw.strip()
    if not text:
        raise FrontendPathError("프론트엔드 폴더 경로가 비어 있습니다.")
    if len(text) > 1024:
        raise FrontendPathError("프론트엔드 폴더 경로가 너무 깁니다 (최대 1024자).")
    if "\x00" in text:
        raise FrontendPathError("경로에 널 문자가 포함되어 있습니다.")
    try:
        candidate = Path(text).expanduser()
    except RuntimeError:
        raise FrontendPathError("프론트엔드 폴더 경로를 해석할 수 없습니다.")
    if candidate.is_symlink():
        raise FrontendPathError("심볼릭 링크 경로는 프론트엔드 폴더로 지정할 수 없습니다.")
    try:
        resolved = candidate.resolve()
    except OSError:
        raise FrontendPathError("프론트엔드 폴더 경로를 해석할 수 없습니다.")
    if not resolved.exists():
        raise FrontendPathError("프론트엔드 폴더를 찾을 수 없습니다.")
    if not resolved.is_dir():
        raise FrontendPathError("프론트엔드 경로가 폴더가 아닙니다.")
    return resolved


def _skip_quoted(text: str, i: int, quote: str) -> int:
    n = len(text)
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == quote:
            return i + 1
        if quote != "`" and ch == "\n":
            return i
        i += 1
    return n


def _skip_template(text: str, i: int) -> int:
    n = len(text)
    i += 1
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "`":
            return i + 1
        if ch == "$" and i + 1 < n and text[i + 1] == "{":
            i += 2
            depth = 1
            while i < n and depth:
                c2 = text[i]
                if c2 in "'\"":
                    i = _skip_quoted(text, i, c2)
                    continue
                if c2 == "`":
                    i = _skip_template(text, i)
                    continue
                if c2 == "{":
                    depth += 1
                elif c2 == "}":
                    depth -= 1
                i += 1
            continue
        i += 1
    return n


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    start = 0
    i = 0
    n = len(text)
    depth = 0
    while i < n:
        ch = text[i]
        if ch in "'\"":
            i = _skip_quoted(text, i, ch)
            continue
        if ch == "`":
            i = _skip_template(text, i)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts]


def _matching_paren(text: str, open_idx: int) -> int:
    stack = [")"]
    i = open_idx + 1
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in "'\"":
            i = _skip_quoted(text, i, ch)
            continue
        if ch == "`":
            i = _skip_template(text, i)
            continue
        if ch == "(":
            stack.append(")")
        elif ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in ")]}":
            if stack and stack[-1] == ch:
                stack.pop()
                if not stack:
                    return i
        i += 1
    return n - 1


def _parse_url_arg(arg: str) -> tuple[str, str, str]:
    """첫 인자 표현식을 (상태, 표시용 url, 정규화 입력)으로 바꿉니다."""
    expr = arg.strip()
    if not expr:
        return "skip", "", ""
    if expr[0] in "'\"":
        end = _skip_quoted(expr, 0, expr[0])
        if end == len(expr) and end > 1:
            content = expr[1:-1]
            return "ok", content, content
    if expr[0] == "`":
        end = _skip_template(expr, 0)
        if end == len(expr) and end > 1:
            content = expr[1:-1]
            return "ok", content, content

    parts = _split_top_level(expr, "+")
    if len(parts) == 1:
        return "dynamic", "", ""
    pieces: list[str] = []
    for part in parts:
        if not part:
            return "dynamic", "", ""
        if part[0] in "'\"" and _skip_quoted(part, 0, part[0]) == len(part):
            pieces.append(part[1:-1])
        elif part[0] == "`" and _skip_template(part, 0) == len(part):
            pieces.append(part[1:-1])
        elif re.fullmatch(r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*", part):
            pieces.append("${" + part + "}")
        elif re.fullmatch(r"\d+", part):
            pieces.append(part)
        else:
            return "dynamic", "", ""
    return "ok", expr, "".join(pieces)


def normalize_url(raw: str) -> str | None:
    """API 호출 URL을 백엔드 라우트와 비교할 수 있는 모양으로 정규화합니다."""
    s = raw.strip()
    if not s:
        return None
    if s[0] in "'\"`" and s[-1] == s[0] and len(s) >= 2:
        s = s[1:-1].strip()
    if not s:
        return None

    while True:
        m = re.match(r"^\$\{([^{}]*)\}", s)
        if m and BASE_NAME_RE.search(m.group(1)):
            s = s[m.end():]
            continue
        break

    if re.match(r"(?i)^https?://", s):
        s = re.sub(r"(?i)^https?://[^/]*", "", s)

    cut = len(s)
    for sep in "?#":
        pos = s.find(sep)
        if pos != -1:
            cut = min(cut, pos)
    s = s[:cut]

    s = re.sub(r"\$\{[^{}]*\}", "{param}", s)
    s = re.sub(r"\{[^{}/]+\}", "{param}", s)
    s = "/".join("{param}" if re.fullmatch(r"\d+", seg) else seg for seg in s.split("/"))

    if s.startswith("./") or s.startswith("../"):
        return None
    if not s.startswith("/"):
        s = "/" + s
    s = re.sub(r"/{2,}", "/", s)
    if len(s) > 1:
        s = s.rstrip("/") or "/"
    if not s or not s.startswith("/"):
        return None
    if STATIC_EXT_RE.search(s):
        return None
    return s


def _extract_chunk_calls(
    text: str, offset: int, rel: str, warnings: list[str]
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    matches: list[tuple[int, str, str | None]] = []

    for m in FETCH_CALL_RE.finditer(text):
        matches.append((m.start(), "fetch", m.group(1)))
    for m in AXIOS_CALL_RE.finditer(text):
        matches.append((m.start(), "axios", m.group(1)))
    matches.sort(key=lambda item: item[0])

    for pos, family, extra in matches:
        open_idx = text.find("(", pos)
        if open_idx == -1:
            continue
        close_idx = _matching_paren(text, open_idx)
        inner = text[open_idx + 1:close_idx]
        args = _split_top_level(inner, ",")
        first_arg = args[0] if args else ""
        line = offset + text.count("\n", 0, pos) + 1
        status, display, combined = _parse_url_arg(first_arg)
        if status == "dynamic":
            warnings.append(f"동적 URL이라 건너뜀: {rel}:{line}")
            continue
        if status != "ok":
            continue
        normalized = normalize_url(combined)
        if normalized is None:
            continue

        if family == "fetch":
            kind = extra or "fetch"
            span_end = min(close_idx, open_idx + 400)
            opt = text[open_idx:span_end]
            method_match = METHOD_OPT_RE.search(opt)
            method = method_match.group(1).upper() if method_match else "GET"
        else:
            method_name = (extra or "get").lower()
            kind = f"axios.{method_name}"
            method = method_name.upper()

        calls.append({
            "file": rel,
            "line": line,
            "kind": kind,
            "method": method,
            "url": display,
            "normalized": normalized,
        })
    return calls


def _is_empty_literal(rhs: str) -> bool:
    return rhs.strip() in ("", '""', "''", "``")


def _is_secret_name(name: str) -> bool:
    lower = name.lower()
    return any(tok in lower for tok in ("secret", "api_key", "apikey", "password"))


def _is_placeholder_value(val: str) -> bool:
    text = val.strip()
    lower = text.lower()
    if not text:
        return True
    if "process.env" in lower or "import.meta.env" in lower:
        return True
    if lower.startswith(("changeme", "your-", "fake-")):
        return True
    if text.startswith("<") and text.endswith(">"):
        return True
    return False


def _mask_snippet(line: str) -> str:
    out = codemap.mask_code_secrets(line)

    def _mask_key(match: re.Match[str]) -> str:
        if not _is_secret_name(match.group("name")) or _is_placeholder_value(match.group("val")):
            return match.group(0)
        return f"{match.group('name')}{match.group('sep')}{match.group('q')}[MASKED]{match.group('q')}"

    out = KEY_ASSIGN_RE.sub(_mask_key, out)
    out = re.sub(r"sk-[A-Za-z0-9_-]{16,}", "[MASKED]", out)
    out = re.sub(r"AIza[0-9A-Za-z_-]{30,}", "[MASKED]", out)
    out = re.sub(r"ghp_[A-Za-z0-9]{30,}", "[MASKED]", out)
    out = re.sub(
        r"((?:local|session)Storage\s*\.\s*setItem\s*\(\s*['\"`][^'\"`]*(?:access_token|refresh_token|token|jwt|auth)[^'\"`]*['\"`]\s*,\s*)([^)]*)(\))",
        r"\1[MASKED]\3",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"((?:local|session)Storage\s*\.\s*[\w$]*(?:access_token|refresh_token|token|jwt|auth)[\w$]*\s*=\s*)([^;\n]+)",
        r"\1[MASKED]",
        out,
        flags=re.I,
    )
    return out[:MAX_SNIPPET]


def _extract_chunk_findings(
    text: str, offset: int, rel: str, seen: set[tuple[str, str, int]], findings: list[dict[str, Any]]
) -> None:
    for idx, line in enumerate(text.splitlines(), start=1):
        file_line = offset + idx
        line_ids: list[str] = []

        if STORAGE_SETITEM_RE.search(line):
            for m in STORAGE_SETITEM_RE.finditer(line):
                if STORAGE_KEY_RE.search(m.group(2)):
                    line_ids.append("FE-SEC-001")
                    break
        if "FE-SEC-001" not in line_ids:
            for m in STORAGE_PROP_RE.finditer(line):
                if STORAGE_KEY_RE.search(m.group(1)):
                    line_ids.append("FE-SEC-001")
                    break

        hit_002 = "dangerouslySetInnerHTML" in line or "document.write(" in line
        if not hit_002:
            m = INNER_HTML_RE.search(line)
            if m and not _is_empty_literal(m.group(1)):
                hit_002 = True
        if not hit_002 and OUTER_HTML_RE.search(line):
            hit_002 = True
        if not hit_002 and DOC_WRITE_RE.search(line):
            hit_002 = True
        if hit_002:
            line_ids.append("FE-SEC-002")

        hit_003 = any(rx.search(line) for rx in KEY_TOKEN_RES)
        if not hit_003:
            for m in KEY_ASSIGN_RE.finditer(line):
                if not _is_secret_name(m.group("name")):
                    continue
                val = m.group("val")
                if len(val) >= 8 and not _is_placeholder_value(val):
                    hit_003 = True
                    break
        if hit_003:
            line_ids.append("FE-SEC-003")

        for fid in line_ids:
            key = (fid, rel, file_line)
            if key in seen:
                continue
            seen.add(key)
            severity, title, detail = FINDING_META[fid]
            findings.append({
                "id": fid,
                "severity": severity,
                "file": rel,
                "line": file_line,
                "snippet": _mask_snippet(line.strip()),
                "title": title,
                "detail": detail,
            })


def _collect_files(frontend_dir: Path, warnings: list[str]) -> list[tuple[str, Path]]:
    collected: list[tuple[str, Path]] = []
    stop = False
    for dirpath, dirnames, filenames in os.walk(frontend_dir):
        current = Path(dirpath)
        try:
            depth = len(current.relative_to(frontend_dir).parts)
        except ValueError:
            depth = 0
        kept_dirs = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS or d.startswith("."):
                continue
            if depth >= MAX_DEPTH:
                continue
            if (current / d).is_symlink():
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for name in sorted(filenames):
            if name.endswith(".min.js") or name.endswith(".map"):
                continue
            suffix = Path(name).suffix.lower()
            if suffix not in TARGET_EXTS:
                continue
            p = current / name
            if p.is_symlink():
                continue
            rel = p.relative_to(frontend_dir).as_posix()
            try:
                if p.stat().st_size > MAX_FILE_BYTES:
                    warnings.append(f"파일 크기가 1MB를 넘어 건너뜀: {rel}")
                    continue
            except OSError:
                warnings.append(f"파일 정보를 읽지 못해 건너뜀: {rel}")
                continue
            if len(collected) >= MAX_FILES:
                warnings.append("파일 수가 2,000개를 넘어 나머지를 건너뜀")
                stop = True
                break
            collected.append((rel, p))
        if stop:
            break
    return collected


def _scan_chunks(rel: str, source: str) -> list[tuple[str, int]]:
    suffix = Path(rel).suffix.lower()
    if suffix not in HTML_EXTS:
        return [(source, 0)]
    chunks: list[tuple[str, int]] = []
    for m in SCRIPT_BLOCK_RE.finditer(source):
        content = m.group(1)
        if not content.strip():
            continue
        offset = source.count("\n", 0, m.start(1))
        chunks.append((content, offset))
    return chunks


def _build_backend_index(endpoints: list[dict[str, Any]]):
    by_method: dict[tuple[str, str], dict[str, Any]] = {}
    by_path: dict[str, dict[str, Any]] = {}
    for ep in endpoints:
        method = str(ep.get("method", "")).upper()
        if method in ("OPTIONS", "HEAD"):
            continue
        norm = normalize_url(str(ep.get("full_path", "")))
        if not norm:
            continue
        entry = {
            "id": ep.get("id"),
            "file": ep.get("file"),
            "path": ep.get("full_path", ""),
        }
        by_method.setdefault((method, norm), entry)
        by_path.setdefault(norm, entry)
    return by_method, by_path


def analyze_frontend(root: Path, frontend_dir: Path) -> dict[str, Any]:
    """프론트엔드 폴더를 훑어 백엔드 FastAPI 라우트와의 연결·미연결·위험 목록을 돌려줍니다."""
    warnings: list[str] = []
    calls: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    seen_findings: set[tuple[str, str, int]] = set()
    scanned_files = _collect_files(frontend_dir, warnings)

    for rel, path in scanned_files:
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            warnings.append(f"파일을 읽지 못해 건너뜀: {rel}")
            continue
        for chunk, offset in _scan_chunks(rel, source):
            calls.extend(_extract_chunk_calls(chunk, offset, rel, warnings))
            _extract_chunk_findings(chunk, offset, rel, seen_findings, findings)

    calls.sort(key=lambda c: (c["file"], c["line"]))
    findings.sort(key=lambda f: (f["file"], f["line"], f["id"]))

    endpoints = codemap.scan_project(root).get("endpoints", [])
    by_method, by_path = _build_backend_index(endpoints)

    links: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    for call in calls:
        ep = by_method.get((call["method"], call["normalized"]))
        match_kind = "method"
        if ep is None:
            ep = by_path.get(call["normalized"])
            match_kind = "path"
        if ep is None:
            unmatched.append({
                "file": call["file"],
                "line": call["line"],
                "method": call["method"],
                "url": call["url"],
                "normalized": call["normalized"],
            })
            continue
        link = {
            "file": call["file"],
            "line": call["line"],
            "method": call["method"],
            "normalized": call["normalized"],
            "endpoint_id": ep["id"],
            "backend_file": ep["file"],
            "backend_path": ep["path"],
            "match": match_kind,
        }
        if match_kind == "path":
            link["method_mismatch"] = True
        links.append(link)

    links.sort(key=lambda x: (x["file"], x["line"]))
    unmatched.sort(key=lambda x: (x["file"], x["line"]))

    call_counts: dict[str, int] = {}
    for call in calls:
        call_counts[call["file"]] = call_counts.get(call["file"], 0) + 1
    finding_counts: dict[str, int] = {}
    for finding in findings:
        finding_counts[finding["file"]] = finding_counts.get(finding["file"], 0) + 1

    files = [
        {
            "path": rel,
            "calls": call_counts.get(rel, 0),
            "findings": finding_counts.get(rel, 0),
        }
        for rel, _ in scanned_files
    ]
    files.sort(key=lambda x: x["path"])

    return {
        "connected": True,
        "frontend_path": str(frontend_dir),
        "files": files,
        "calls": calls,
        "links": links,
        "unmatched": unmatched,
        "findings": findings,
        "summary": {
            "files": len(files),
            "calls": len(calls),
            "links": len(links),
            "unmatched": len(unmatched),
            "findings": len(findings),
        },
        "warnings": warnings,
    }


scan_frontend = analyze_frontend


class FrontendState:
    """서버 하나가 메모리에 들고 있는 프론트엔드 연결 상태 (디스크 저장 없음)."""

    def __init__(self, initial: Path | str | None = None):
        self._lock = threading.Lock()
        self._dir: Path | None = None
        if initial is not None:
            self._dir = resolve_frontend_dir(str(initial))

    def current(self, root: Path) -> dict[str, Any]:
        with self._lock:
            if self._dir is None:
                return {"connected": False}
            return analyze_frontend(root, self._dir)

    def clear(self) -> dict[str, Any]:
        with self._lock:
            self._dir = None
            return {"connected": False}

    def connect(self, root: Path, raw_path: str) -> dict[str, Any]:
        path = resolve_frontend_dir(raw_path)
        with self._lock:
            result = analyze_frontend(root, path)
            self._dir = path
            return result
