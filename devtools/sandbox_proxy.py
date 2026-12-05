#!/usr/bin/env python3
"""
devtools/sandbox_proxy.py — 내장 API 실행 샌드박스 (② 미니 Postman + OAuth2 폼 + JWT 자동 추출 + SQLite DB Diff)
보안상 로컬 개발 서버(127.0.0.1 / localhost)로만 요청을 허용합니다.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEVTOOLS_DIR = Path(__file__).resolve().parent
if str(DEVTOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(DEVTOOLS_DIR))

from project_root import ensure_import_paths
import db_diff

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}

STATUS_GUIDE_KO = {
    200: "200 OK — 요청이 정상적으로 처리되어 응답을 돌려받았습니다.",
    201: "201 Created — 새 리소스(데이터)가 성공적으로 생성되었습니다.",
    204: "204 No Content — 작업(보통 삭제/수정)이 성공했고 응답 본문은 비어 있습니다.",
    400: "400 Bad Request — 요청 형식이나 비즈니스 규칙에 어긋났습니다.",
    401: "401 Unauthorized — 로그인이 필요하거나 JWT 토큰(Authorization 헤더)이 없거나 만료되었습니다.",
    403: "403 Forbidden — 로그인은 되었지만 이 리소스에 대한 권한(관리자/소유자)이 없습니다.",
    404: "404 Not Found — 요청한 URL 경로나 대상 ID 데이터가 존재하지 않습니다.",
    405: "405 Method Not Allowed — 경로는 있지만 HTTP 메서드(GET/POST 등)가 다릅니다.",
    409: "409 Conflict — 이미 존재하는 데이터와 충돌했습니다(중복 이메일/ISBN 등).",
    301: "301 Moved Permanently — 주소가 영구 이동했습니다. 안전을 위해 샌드박스는 리다이렉트를 따라가지 않습니다(Location 헤더 확인).",
    302: "302 Found — 다른 주소로 이동하라는 응답입니다. 안전을 위해 샌드박스는 리다이렉트를 따라가지 않습니다(Location 헤더 확인).",
    307: "307 Temporary Redirect — 임시 이동 응답입니다. 샌드박스는 리다이렉트를 따라가지 않습니다(Location 헤더 확인).",
    308: "308 Permanent Redirect — 영구 이동 응답입니다. 샌드박스는 리다이렉트를 따라가지 않습니다(Location 헤더 확인).",
    422: "422 Unprocessable Entity — 요청 필드명·자료형·필수값이 Pydantic 스키마 또는 폼 규칙과 다릅니다.",
    500: "500 Internal Server Error — 백엔드 코드 내부에서 예외가 터졌습니다. 서버 로그(logclean)를 확인하세요.",
}


def _sample_primitive(name: str, type_str: str) -> Any:
    low_n = name.lower()
    low_t = type_str.lower()

    if "bool" in low_t:
        return True
    if "int" in low_t:
        if any(k in low_n for k in ("price", "cost", "amount")):
            return 18000
        if "year" in low_n:
            return 2026
        if "page" in low_n and "size" not in low_n:
            return 1
        if any(k in low_n for k in ("limit", "size")):
            return 10
        if any(k in low_n for k in ("skip", "offset")):
            return 0
        return 1
    if "float" in low_t or "decimal" in low_t:
        return 4.5
    if "list" in low_t:
        return []
    if "dict" in low_t:
        return {}
    if "date" in low_t and "time" in low_t:
        return "2026-12-04T18:00:00"
    if "date" in low_t:
        return "2026-12-04"

    if "email" in low_n or "username" in low_n:
        return "dev@example.com"
    if "title" in low_n:
        return "파이썬 백엔드 API 입문"
    if "author" in low_n:
        return "김개발"
    if "isbn" in low_n:
        # 샘플 DB에 이미 들어 있는 978-89-12345-67-8 과 겹치지 않는 값
        return "978-89-76543-21-0"
    if "publisher" in low_n:
        return "코딩출판사"
    if "desc" in low_n or "summary" in low_n or "content" in low_n:
        return "FastAPI 실습용 샘플 데이터입니다."
    if "name" in low_n or "user" in low_n:
        return "hong_gildong"
    if "pass" in low_n or "pw" in low_n:
        return "SamplePass123!"
    if "status" in low_n:
        return "available"
    return f"sample_{name}"


def _build_schema_sample(schema_name: str, schema_map: dict[str, dict[str, Any]], depth: int = 0) -> dict[str, Any]:
    sc = schema_map.get(schema_name)
    if not sc or depth > 2:
        return {}
    out: dict[str, Any] = {}
    for f in sc.get("fields", []):
        ftype = f.get("type", "str")
        matched_nested = next((k for k in schema_map if re.search(rf"\b{re.escape(k)}\b", ftype)), None)
        if matched_nested:
            val: Any = _build_schema_sample(matched_nested, schema_map, depth + 1)
            out[f["name"]] = [val] if "list[" in ftype.lower() else val
        else:
            out[f["name"]] = _sample_primitive(f["name"], ftype)
    return out


def _build_curl(
    method: str,
    url: str,
    body: Any = None,
    headers: dict[str, str] | None = None,
    body_mode: str = "json",
) -> str:
    parts = [f"curl -i -X {method} '{url}'"]
    if headers:
        for k, v in headers.items():
            parts.append(f"  -H '{k}: {v}'")
    if body is not None and method in ("POST", "PUT", "PATCH"):
        if body_mode == "form" and isinstance(body, dict):
            parts.append("  -H 'Content-Type: application/x-www-form-urlencoded'")
            parts.append(f"  -d '{urllib.parse.urlencode(body)}'")
        else:
            parts.append("  -H 'Content-Type: application/json'")
            body_json = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
            parts.append(f"  -d '{body_json}'")
    return " \\\n".join(parts)


def build_sandbox_spec(root: Path, ep_id: str, base_url: str = "http://127.0.0.1:8000") -> dict[str, Any]:
    root = ensure_import_paths(root)
    import codemap

    proj = codemap.scan_project(root)
    ep = next((e for e in proj["endpoints"] if e["id"] == ep_id), None)
    if not ep:
        return {"error": f"엔드포인트를 찾을 수 없습니다: {ep_id}"}

    schema_map = {sc["name"]: sc for f in proj["files"] for sc in f["schemas"]}
    path_vars = set(re.findall(r"\{([^}:]+)", ep["full_path"]))

    path_params: list[dict[str, Any]] = []
    query_params: list[dict[str, Any]] = []
    body_schema_name = ""
    body_sample: dict[str, Any] | None = None
    body_mode = "json"
    requires_auth_hint = False

    for p in ep["params"]:
        pname = p["name"]
        ptype = p["type"]
        pdef = p.get("default", "")
        prole = p["role"]
        combined = f"{ptype} {pdef}"

        if "OAuth2PasswordRequestForm" in combined:
            body_mode = "form"
            body_schema_name = "OAuth2PasswordRequestForm (Form)"
            body_sample = {"username": "dev@example.com", "password": "SamplePass123!"}
            continue
        if "Form(" in combined:
            body_mode = "form"
            body_sample = body_sample or {}
            body_sample[pname] = _sample_primitive(pname, ptype)
            continue
        if "의존성" in prole or "Depends(" in combined or "Security(" in combined:
            if re.search(r"(auth|user|token|jwt|admin|role|me)", combined, re.I):
                requires_auth_hint = True
            continue
        if "UploadFile" in combined or "File(" in combined:
            continue

        if pname in path_vars:
            path_params.append({"name": pname, "type": ptype, "sample": str(_sample_primitive(pname, ptype))})
        elif ptype in schema_map or ("요청 JSON 스키마" in prole):
            body_schema_name = ptype
            body_sample = _build_schema_sample(ptype, schema_map)
        else:
            is_optional = bool(pdef) or ("None" in ptype) or ("Optional" in ptype)
            query_params.append({
                "name": pname,
                "type": ptype,
                "default": pdef,
                "optional": is_optional,
                "sample": "" if is_optional else str(_sample_primitive(pname, ptype)),
            })

    resolved_path = ep["full_path"]
    for pp in path_params:
        resolved_path = re.sub(rf"\{{{re.escape(pp['name'])}(?::[^}}]+)?\}}", pp["sample"], resolved_path)

    preview_url = base_url.rstrip("/") + resolved_path
    q_pairs = [(qp["name"], qp["sample"]) for qp in query_params if qp["sample"]]
    if q_pairs:
        preview_url += "?" + urllib.parse.urlencode(q_pairs)

    if body_sample is None and ep["method"] in ("POST", "PUT", "PATCH"):
        body_sample = {}

    return {
        "endpoint": {
            "id": ep["id"],
            "method": ep["method"],
            "full_path": ep["full_path"],
            "func_name": ep["func_name"],
            "file": ep["file"],
            "line": ep["line"],
            "response": ep["response"],
            "summary_ko": ep["summary_ko"],
        },
        "base_url": base_url.rstrip("/"),
        "resolved_path": resolved_path,
        "path_params": path_params,
        "query_params": query_params,
        "body_mode": body_mode,
        "body_schema": body_schema_name,
        "body_sample": body_sample,
        "requires_auth_hint": requires_auth_hint,
        "curl": _build_curl(ep["method"], preview_url, body_sample, body_mode=body_mode),
    }


def _validate_local_url(url: str, studio_port: int | None = None) -> tuple[bool, str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False, "http 또는 https 주소만 허용됩니다."
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        return False, f"보안 정책(SSRF 차단): 샌드박스는 로컬 서버({', '.join(sorted(ALLOWED_HOSTS))})만 호출할 수 있습니다."
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        return False, "포트 번호 형식이 잘못되었습니다."
    if studio_port is not None and port == studio_port:
        # 스튜디오 자신의 API(/api/live_errors 등)를 샌드박스로 호출하지 못하게 막습니다.
        return False, f"보안 정책: 스튜디오 자체 포트({studio_port})는 샌드박스로 호출할 수 없습니다. 분석할 백엔드 포트(예: 8000)를 입력하세요."
    return True, ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """3xx 응답을 따라가지 않고 그대로 돌려줍니다.

    로컬 서버가 외부 주소로 302를 보내도 샌드박스가 따라가면 SSRF 허용 목록이 무력화되므로,
    리다이렉트는 응답(상태코드 + Location 헤더)으로만 보여줍니다.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _extract_jwt_token(parsed_json: Any) -> str:
    if isinstance(parsed_json, dict):
        for key in ("access_token", "token", "jwt"):
            val = parsed_json.get(key)
            if isinstance(val, str) and len(val) > 12:
                return val
        nested = parsed_json.get("data")
        if isinstance(nested, dict):
            return _extract_jwt_token(nested)
    return ""


def execute_sandbox_request(
    payload: dict[str, Any],
    root: Path | None = None,
    studio_port: int | None = None,
) -> dict[str, Any]:
    method = str(payload.get("method", "GET")).upper().strip()
    if method not in ALLOWED_METHODS:
        return {"ok": False, "error": f"지원하지 않는 HTTP 메서드입니다: {method}"}

    base_url = str(payload.get("base_url", "http://127.0.0.1:8000")).strip().rstrip("/")
    path = str(payload.get("path", "/")).strip()
    if not path.startswith("/"):
        path = "/" + path

    query = payload.get("query") or {}
    full_url = base_url + path
    if isinstance(query, dict):
        clean_q = {k: str(v) for k, v in query.items() if str(v).strip() != ""}
        if clean_q:
            sep = "&" if "?" in full_url else "?"
            full_url = full_url + sep + urllib.parse.urlencode(clean_q)

    ok_url, err_msg = _validate_local_url(full_url, studio_port)
    if not ok_url:
        return {"ok": False, "error": err_msg}

    headers: dict[str, str] = {"Accept": "application/json"}
    raw_headers = payload.get("headers") or {}
    if isinstance(raw_headers, dict):
        for k, v in raw_headers.items():
            if str(k).strip() and str(v).strip():
                headers[str(k).strip()] = str(v).strip()

    body_mode = str(payload.get("body_mode", "json")).lower()
    body_bytes: bytes | None = None
    body_obj = payload.get("body")
    body_for_curl: Any = None

    if method in ("POST", "PUT", "PATCH") and body_obj is not None:
        if body_mode == "form":
            if isinstance(body_obj, str):
                s = body_obj.strip()
                if s.startswith("{"):
                    try:
                        parsed_dict = json.loads(s)
                        if isinstance(parsed_dict, dict):
                            body_for_curl = parsed_dict
                            body_bytes = urllib.parse.urlencode(parsed_dict).encode("utf-8")
                    except json.JSONDecodeError as je:
                        return {"ok": False, "error": f"폼 데이터 JSON 형식 오류: {je.msg}"}
                else:
                    body_bytes = s.encode("utf-8")
            elif isinstance(body_obj, dict):
                body_for_curl = body_obj
                body_bytes = urllib.parse.urlencode(body_obj).encode("utf-8")
            if body_bytes is not None:
                headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            if isinstance(body_obj, str):
                s = body_obj.strip()
                if s:
                    try:
                        body_for_curl = json.loads(s)
                    except json.JSONDecodeError as je:
                        return {"ok": False, "error": f"요청 JSON 문법 오류: {je.msg} ({je.lineno}번 줄)"}
                    body_bytes = s.encode("utf-8")
                    headers.setdefault("Content-Type", "application/json; charset=utf-8")
            else:
                body_for_curl = body_obj
                body_bytes = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
                headers.setdefault("Content-Type", "application/json; charset=utf-8")

    # 요청 전 SQLite 스냅샷 캡처 (④ 실제 DB 변화 감지)
    before_snap = db_diff.capture_sqlite_snapshot(root) if root is not None else None

    req = urllib.request.Request(full_url, data=body_bytes, headers=headers, method=method)
    t0 = time.perf_counter()

    try:
        with _OPENER.open(req, timeout=8.0) as resp:
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
            raw_body = resp.read().decode("utf-8", errors="replace")
            status = resp.status
            reason = resp.reason
            resp_headers = dict(resp.headers.items())
    except urllib.error.HTTPError as he:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        raw_body = he.read().decode("utf-8", errors="replace")
        status = he.code
        reason = he.reason
        resp_headers = dict(he.headers.items()) if he.headers else {}
        he.close()  # 에러 응답 연결도 닫아 소켓 누수를 막습니다.
    except urllib.error.URLError as ue:
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "ok": False,
            "status_code": 0,
            "elapsed_ms": elapsed_ms,
            "url": full_url,
            "method": method,
            "error": f"로컬 백엔드 서버({base_url})에 연결할 수 없습니다: {ue.reason}",
            "diagnosis": "터미널에서 FastAPI 서버(`uvicorn app.main:app --reload`)가 켜져 있는지와 포트(기본 8000)를 확인하세요.",
        }
    except Exception as exc:
        return {"ok": False, "error": f"요청 전송 중 오류: {exc}"}

    # 요청 후 SQLite 스냅샷 비교
    db_changes = None
    if before_snap is not None and root is not None:
        after_snap = db_diff.capture_sqlite_snapshot(root)
        db_changes = db_diff.diff_sqlite_snapshots(before_snap, after_snap)

    is_json = False
    pretty_body = raw_body
    extracted_token = ""
    try:
        parsed_json = json.loads(raw_body)
        pretty_body = json.dumps(parsed_json, ensure_ascii=False, indent=2)
        is_json = True
        if 200 <= status < 300:
            extracted_token = _extract_jwt_token(parsed_json)
    except Exception:
        pass

    masked_curl_headers = {
        k: ("[MASKED]" if k.lower() in ("authorization", "x-api-key", "cookie") else v)
        for k, v in headers.items()
        if k.lower() not in ("accept", "content-type")
    }

    return {
        "ok": 200 <= status < 300,
        "status_code": status,
        "status_text": reason,
        "elapsed_ms": elapsed_ms,
        "url": full_url,
        "method": method,
        "is_json": is_json,
        "response_body": pretty_body,
        "response_headers": resp_headers,
        "extracted_token": extracted_token,
        "db_diff": db_changes,
        "diagnosis": STATUS_GUIDE_KO.get(status, f"HTTP {status} 응답을 수신했습니다."),
        "curl": _build_curl(method, full_url, body_for_curl, masked_curl_headers, body_mode=body_mode),
    }