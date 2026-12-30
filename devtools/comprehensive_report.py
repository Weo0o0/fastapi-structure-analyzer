"""기존 정적 분석 결과를 문제 종류별로 묶어 화면과 Markdown에 같은 내용을 제공합니다."""
from __future__ import annotations

import importlib.util
import json
import re
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path, PurePosixPath

import alembic_tracker
import audit_engine
import auth_matrix
import codemap
import contract_engine
import detect_coverage
import diagnosis_report
import rule_catalog
import testmap_engine

spec = importlib.util.spec_from_file_location("exclude_filter", Path(__file__).resolve().with_name("exclude_filter.py"))
exclude_filter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exclude_filter)

MD_TYPE = "text/markdown; charset=utf-8"
MD_HEADERS = {"Content-Disposition": 'attachment; filename="comprehensive-report.md"',
              "X-Content-Type-Options": "nosniff"}
KST = timezone(timedelta(hours=9))
STATUS = {"ok": "완료", "na": "해당 없음", "partial": "일부 분석하지 못함", "failed": "분석하지 못함"}
SOURCES = {
    "audit": "코드 진단", "alembic": "Alembic", "auth": "인증·인가", "detect": "탐지 사각지대",
    "contracts": "API 계약서 상태코드 불일치", "testmap": "테스트 지도",
}
STAGES = {
    "current": ("지금 문제", (1, 2), ("audit", "alembic")),
    "potential": ("잠재적 문제", (7, 8, 9, 10, 11), ("audit", "auth", "testmap")),
    "gap": ("허점", (3, 4, 5, 6), ("audit", "auth", "detect", "contracts")),
}
STAGE_ORDER = {"current": 0, "potential": 1, "gap": 2}
STAGE_MEANINGS = {
    "current": "배포하면 바로 오류가 날 수 있는 것",
    "potential": "데이터·트래픽이 늘거나 코드를 바꿀 때 터질 수 있는 것",
    "gap": "공격받거나 사고가 났을 때 막거나 알아채지 못하는 것",
}
RULE_STAGE = {rule: key for key, (_, rules, _) in STAGES.items() for rule in rules}
VERDICT_ORDER = {"확인됨": 0, "의심": 1, "판정 없음": 2}
RISKS = {
    1: "확인된 높은 위험의 문제로, 운영 중 데이터 유출이나 서비스 장애로 이어질 수 있습니다.",
    2: "DB 마이그레이션과 코드의 모델이 다르면 배포 후 조회나 저장 요청이 실패할 수 있습니다.",
    4: "인증 없이 누구나 호출할 수 있으면 허가되지 않은 사용자가 데이터를 생성·변경·삭제할 수 있습니다.",
    5: "탐지 장치가 부족하면 공격이나 오류가 발생해도 운영 중에 알아차리기 어렵습니다.",
    6: "계약서와 다른 상태코드가 나오면 호출하는 쪽이 성공과 실패를 잘못 처리할 수 있습니다.",
    7: "데이터나 코드 변경이 늘어나면 성능 저하, 유지보수 오류, 보안 문제로 이어질 수 있습니다.",
    10: "인증 검사가 실제로 동작하는지 확인되지 않아 권한 없는 요청이 통과할 수 있습니다.",
    11: "테스트가 없으면 코드를 바꾼 뒤 발생한 오류나 권한 문제를 배포 전에 발견하기 어렵습니다.",
}
LOG_PRIORITY_NAMES = frozenset({
    "auth", "authentication", "login", "logout", "signup", "register",
    "token", "tokens", "oauth", "oauth2", "password",
    "admin", "admins", "administrator",
    "file", "files", "upload", "uploads", "download", "downloads",
})
REPORT_GUIDANCE = {
    "audit": (
        "표시된 위치의 코드를 확인하고 해당 진단 규칙의 일반 권장 사항에 맞게 수정합니다.",
        "수정한 기능의 정상 입력과 잘못된 입력을 테스트하고, 다시 분석했을 때 이 묶음의 항목이 사라지는지 확인합니다. 의심 항목은 코드를 직접 읽어 실제 문제인지 확인합니다.",
    ),
    "unmigrated_tables": (
        'alembic revision --autogenerate -m "update schema"로 마이그레이션을 만들고, 생성된 파일에 빠진 테이블이나 컬럼이 맞게 들어갔는지 검토한 뒤 alembic upgrade head를 실행합니다.',
        "다시 분석했을 때 이 묶음의 항목이 사라지는지 확인하고, 테스트용 DB에 마이그레이션을 적용해 생성·조회 테스트가 통과하는지 확인합니다.",
    ),
    "unmigrated_columns": (
        'alembic revision --autogenerate -m "update schema"로 마이그레이션을 만들고, 생성된 파일에 빠진 테이블이나 컬럼이 맞게 들어갔는지 검토한 뒤 alembic upgrade head를 실행합니다.',
        "다시 분석했을 때 이 묶음의 항목이 사라지는지 확인하고, 테스트용 DB에 마이그레이션을 적용해 생성·조회 테스트가 통과하는지 확인합니다.",
    ),
    "orphan_tables": (
        "해당 테이블이나 컬럼을 실제로 사용하는지 확인합니다. 모델에서 빠진 것이면 모델에 복원하고, 더 쓰지 않으면 데이터를 백업한 뒤 제거하는 마이그레이션을 작성합니다.",
        "데이터를 보존해야 하는 테이블인지 확인하고, 다시 분석했을 때 차이가 사라지는지 확인합니다.",
    ),
    "orphan_columns": (
        "해당 테이블이나 컬럼을 실제로 사용하는지 확인합니다. 모델에서 빠진 것이면 모델에 복원하고, 더 쓰지 않으면 데이터를 백업한 뒤 제거하는 마이그레이션을 작성합니다.",
        "데이터를 보존해야 하는 테이블인지 확인하고, 다시 분석했을 때 차이가 사라지는지 확인합니다.",
    ),
    "auth_write": (
        "데이터를 생성·변경·삭제하는 API에 인증 의존성을 추가하고 필요한 권한을 검사합니다. 의도적으로 공개한 API라면 공개 이유를 기록합니다.",
        "로그인하지 않은 요청은 401, 권한이 없는 요청은 403 또는 404로 거부되고 권한이 있는 요청은 성공하는지 테스트합니다.",
    ),
    "log": (
        "요청 처리 함수에서 사용자 ID·요청 경로·결과(성공/실패)를 logger.info 또는 logger.warning으로 남깁니다. 공통 미들웨어 하나로 처리할 수도 있으며, 비밀번호·토큰 같은 비밀 값은 로그에 남기지 않습니다.",
        "표시된 API를 테스트 환경에서 호출해 로그가 남는지, 비밀 값이 기록되지 않는지 확인하고 다시 분석합니다.",
    ),
    "auth": (
        "인증이나 권한이 없는 요청에 401 또는 403 응답을 반환하고 인증 실패를 기록합니다.",
        "인증 없는 요청과 권한 없는 요청이 각각 거부되는지 테스트합니다.",
    ),
    "exception": (
        "예상할 수 있는 예외를 처리하고, 처리하지 못한 예외는 공통 예외 처리기에서 기록한 뒤 내부 정보가 없는 응답을 반환합니다.",
        "오류가 발생하는 상황을 테스트해 오류가 기록되고 응답에 내부 정보가 노출되지 않는지 확인합니다.",
    ),
    "rate": (
        "로그인이나 공개 쓰기 API에 요청 횟수 제한을 적용하고, 제한을 넘으면 429를 반환합니다.",
        "제한 횟수를 넘는 요청을 테스트해 429가 반환되는지 확인합니다.",
    ),
    "status_diff": (
        "테스트와 실제 API의 상태코드를 비교합니다. 의도한 응답이면 responses=에 문서화하고, 처리하지 못한 서버 오류이면 원인을 수정합니다.",
        "해당 API의 테스트를 다시 실행하고 /docs의 응답 상태코드와 테스트가 확인하는 상태코드를 비교합니다.",
    ),
    "auth_unverified": (
        "표시된 API의 인증 처리를 직접 확인하고, 인증 의존성이나 권한 검사를 명확하게 적용합니다.",
        "인증 없는 요청, 권한 없는 요청, 권한이 있는 요청으로 각각 테스트합니다.",
    ),
    "untested": (
        "데이터를 변경·삭제하거나 권한이 필요한 API부터 정상 요청, 권한 없음(401/403), 없는 대상(404) 테스트를 추가합니다.",
        "추가한 테스트를 실행해 통과하는지 확인하고, 다시 분석했을 때 테스트 없는 API 목록에서 빠지는지 확인합니다.",
    ),
}
DEFAULT_DETECT_GUIDANCE = (
    "표시된 API에 해당 탐지 신호를 추가합니다.",
    "다시 분석했을 때 이 묶음의 항목이 사라지는지 확인합니다.",
)
DETECT_GUIDANCE_KEYS = frozenset({"log", "auth", "exception", "rate"})
LIMITS_MESSAGES = [
    '코드를 실행하지 않는 정적 분석이라, "의심" 항목은 사람이 직접 확인해야 합니다. "확인됨"도 코드에서 차이를 찾았다는 뜻이며 실제 공격 가능 여부를 보증하지 않습니다.',
    "테스트와 계약서 비교는 ==와 !=를 구분하지 않습니다.",
    "기존 안전 점수(100점) 계산 방식은 바꾸지 않고 값만 표시했습니다.",
    '"조치 방법"과 "확인 방법"은 규칙별 일반 안내이며, 실제 코드에 맞게 다듬어야 합니다.',
    "분석 일시와 출력 일시가 다르면, 그 사이에 바뀐 코드는 이 보고서에 반영되지 않았습니다.",
    "문제가 몰린 API는 엔드포인트와 직접 연결된 항목만 모았습니다. 로그 부족의 우선순위는 경로와 파일 이름으로 정한 표시 순서이며 기존 위험도와 안전 점수에 영향을 주지 않습니다.",
]


def _report_now() -> datetime:
    return datetime.now(KST)


def _clean_text(value) -> str:
    return " ".join(value.split()) if isinstance(value, str) and value.strip() else ""


def _mask(value: str) -> str:
    return codemap.mask_code_secrets(value)


def _join_unique(values) -> str:
    seen = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return " / ".join(seen)


def _sev_label(severity: str) -> str:
    return "위험도 없음" if severity == "-" else severity


def _sev_verdict(severity: str, verdict: str) -> str:
    return f"{_sev_label(severity)} · {verdict}"


def _audit_verdict(raw) -> str:
    if raw == "confirmed":
        return "확인됨"
    if raw == "suspected":
        return "의심"
    return "판정 없음"


def _log_priority(path: str, file: str) -> tuple[int, str]:
    segments = [seg.lower() for seg in path.split("/") if seg and not seg.startswith("{")]
    if any(seg in LOG_PRIORITY_NAMES for seg in segments):
        return 0, "높음"
    if file:
        stem = PurePosixPath(file.replace("\\", "/")).stem.lower()
        if stem in LOG_PRIORITY_NAMES:
            return 0, "높음"
    return 1, "보통"


def _commit_info(root: Path) -> tuple[str | None, str]:
    try:
        raw = diagnosis_report.read_git_commit(root)
    except Exception:
        return None, "(알 수 없음) — 커밋 정보를 읽는 중 오류가 발생함"
    commit = _mask(raw) if isinstance(raw, str) and raw else None
    if commit:
        return commit, commit
    try:
        current = root.resolve()
        for _ in range(6):
            git = current / ".git"
            if git.is_symlink():
                return None, "(알 수 없음) — .git이 심볼릭 링크라 읽지 않음"
            if git.is_dir():
                return None, "(알 수 없음) — .git 안에서 커밋 정보를 확인하지 못함"
            if git.exists():
                return None, "(알 수 없음) — .git이 파일 형태라 커밋을 확인하지 못함"
            parent = current.parent
            if parent == current:
                break
            current = parent
        return None, "(알 수 없음) — 프로젝트와 상위 폴더에서 저장소 정보를 찾지 못함"
    except Exception:
        return None, "(알 수 없음) — 커밋 정보를 읽는 중 오류가 발생함"


def _audit_group_title(rep: dict) -> str:
    title = rep["raw_title"]
    candidates = [f"{method} {path}" for method, path in rep["endpoints"]]
    if rep["func"]:
        candidates.append(rep["func"])
    for cand in candidates:
        suffix = f" ({cand})"
        if title.endswith(suffix):
            stripped = title[:-len(suffix)].strip()
            if stripped:
                return stripped
    if rep["kind"] == "SEC-004" and title.endswith(")"):
        idx = title.rfind(" (")
        if idx > 0:
            inner = title[idx + 2:-1]
            if inner in ("eval", "exec", "builtins.eval", "builtins.exec", "pickle.loads") or inner.endswith(".pickle.loads"):
                stripped = title[:idx].strip()
                if stripped:
                    return stripped
    return title


def parse_report_request(raw: bytes) -> tuple[list[dict], str]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("올바른 JSON이 아닙니다.") from None
    if not isinstance(payload, dict) or payload.keys() - {"items", "format"}:
        raise ValueError("items와 format만 포함하는 객체를 입력하세요.")
    fmt = payload.get("format", "json")
    if fmt not in ("json", "md"):
        raise ValueError("format은 json 또는 md여야 합니다.")
    return exclude_filter.normalize_items(payload.get("items")), fmt


def _list(value):
    if not isinstance(value, list):
        raise TypeError
    return value


def _result(data):
    if not isinstance(data, dict) or "error" in data:
        raise ValueError
    return data


def _audit_rule(f):
    if f["verdict"] == "confirmed" and f["severity"] in ("CRITICAL", "HIGH"):
        return 1
    if f["id"] == "SEC-014":
        return 3
    if f["category"] in ("PERF_DB", "DESIGN"):
        return 7
    return 8 if f["verdict"] == "suspected" else 9


def _drift(data, project, add):
    models = {m["tablename"]: m for m in project["models"]} if project else {}
    last = {}
    errors = 0
    for rev in _list(data["revisions"]):
        errors += bool(rev.get("syntax_error"))
        for op in rev["operations"]:
            last[op["table"]] = {"file": rev["file"], "line": op.get("line")}
    fallback = {"file": data.get("versions_dir") or ("alembic.ini" if data.get("has_ini") else "")}
    for key, label in (("unmigrated_tables", "마이그레이션에 없는 테이블"),
                       ("unmigrated_columns", "마이그레이션에 없는 컬럼"),
                       ("orphan_tables", "모델에 없는 테이블"), ("orphan_columns", "모델에 없는 컬럼")):
        fix_text, verify_text = REPORT_GUIDANCE[key]
        for item in _list(data["drift"][key]):
            table = item["table"]
            name = table + ("." + item["column"] if key.endswith("columns") else "")
            location = item
            if key.startswith("orphan"):
                location = last.get(table, fallback)
                if key == "orphan_columns":
                    location = models.get(table, location)
            add(2, f"{label}: {name}", location, meta={
                "source_id": "alembic", "kind": key, "group_title": label, "end_label": "Alembic",
                "target": name, "verdict": "확인됨", "fix": fix_text, "verify": verify_text,
            })
    return errors


def _codes(values):
    if any(type(code) is not int for code in _list(values)):
        raise TypeError
    return set(values)


def _by_pattern(keys):
    groups = defaultdict(set)
    for method, path in keys:
        groups[method, re.sub(r"\{[^}]+\}", "{}", path)].add((method, path))
    return groups


def _compare(contracts, testmap, matches, filtered, add):
    calls = defaultdict(set)
    if filtered:
        for test in _list(testmap["tests"]):
            if matches(test["file"]):
                continue
            for call in _list(test["calls"]):
                if not matches(call["file"]) and call["endpoint"] is not None:
                    calls[call["endpoint"]].update(_codes(call["status_asserts"]))

    assertions = defaultdict(set)
    for ep in testmap["endpoints"]:
        codes = _codes(ep["status_asserts"])
        assertions[ep["method"], ep["path"]].update(calls[ep["id"]] if filtered else codes)

    # 제외 전 경로 전체에서 정확히 일치하는 짝을 먼저 확보합니다.
    keys = {(c["method"], c["full_path"]) for c in contracts}
    candidates = _by_pattern(assertions.keys() - keys)
    for pattern, originals in _by_pattern(keys).items():
        if len(originals) == len(candidates[pattern]) == 1:
            original, = originals
            candidate, = candidates[pattern]
            assertions.setdefault(original, assertions[candidate])

    fix_text, verify_text = REPORT_GUIDANCE["status_diff"]
    for c in contracts:
        expected = _codes([s["code"] for s in _list(c["status_codes"])])
        key = c["method"], c["full_path"]
        diff = assertions.get(key, set()) - expected
        if diff:
            actual = ", ".join(map(str, sorted(diff)))
            listed = ", ".join(map(str, sorted(expected - {0}))) or "-"
            add(6, f"{key[0]} {key[1]} — 테스트와 계약서의 차이: 테스트 단언 {actual} (계약서 상태코드 {listed})", c, meta={
                "source_id": "contracts", "kind": "status_diff",
                "group_title": "테스트와 계약서의 상태코드 차이", "end_label": "API 계약서",
                "target": f"{key[0]} {key[1]}", "endpoint": key,
                "func": _clean_text(c.get("func_name")),
                "actual_codes": actual, "expected_codes": listed,
                "verdict": "의심", "fix": fix_text, "verify": verify_text,
            })


def _build_endpoint_index(project, entries, matches) -> dict[str, list[tuple[str, str, str, int]]]:
    by_file: dict[str, list[tuple[str, str, str, int]]] = defaultdict(list)
    seen: set[tuple[str, str, str, str, int]] = set()

    def register(file, method, path, func_name, line):
        if not isinstance(file, str) or not file or matches(file):
            return
        if not isinstance(method, str) or not method.strip() or not isinstance(path, str) or not path.strip():
            return
        fn = func_name.strip() if isinstance(func_name, str) and func_name.strip() else ""
        ln = line if type(line) is int else 0
        key = (file, method, path, fn, ln)
        if key not in seen:
            seen.add(key)
            by_file[file].append((method, path, fn, ln))

    if isinstance(project, dict) and isinstance(project.get("endpoints"), list):
        for ep in project["endpoints"]:
            if isinstance(ep, dict):
                register(ep.get("file"), ep.get("method"), ep.get("full_path"), ep.get("func_name"), ep.get("line"))

    for entry in entries:
        ep = entry.get("endpoint")
        if ep is not None:
            register(entry["file"], ep[0], ep[1], entry.get("func", ""), entry["line"])

    return by_file


def _link_audit_endpoints(entry: dict, by_file: dict[str, list[tuple[str, str, str, int]]]) -> list[tuple[str, str]]:
    candidates = by_file.get(entry["file"], ())
    if not candidates:
        return []
    raw_title = entry["raw_title"]
    matched = [(m, p) for m, p, _, _ in candidates if raw_title.endswith(f" ({m} {p})")]
    if not matched and entry["func"]:
        matched = [(m, p) for m, p, fn, _ in candidates if fn == entry["func"]]
    if not matched and not entry["func"] and entry["line"]:
        matched = [(m, p) for m, p, _, ln in candidates if ln and ln == entry["line"]]
    unique = []
    for pair in matched:
        if pair not in unique:
            unique.append(pair)
    return unique


def _build_location_table(group: dict, mixed_combos: bool) -> tuple[list[str], list[list[str]]]:
    items = group["items"]
    src = group["source_id"]
    kind = group["kind"]

    if src == "contracts":
        columns = ["번호", "API", "위치", "테스트가 확인하는 코드", "계약서의 코드"]
        rows = [[str(i), _mask(it["target"]), it["position"], it["actual_codes"], it["expected_codes"]]
                for i, it in enumerate(items, 1)]
        return columns, rows

    is_log = src == "detect" and kind == "log"
    use_router = is_log or (src in ("auth", "detect", "testmap") and len(items) >= 5)
    if use_router:
        buckets: dict[tuple[int, str, str], list[dict]] = defaultdict(list)
        for it in items:
            router = it["file"] or "-"
            prio_rank, prio_label = _log_priority(it["endpoint"][1], it["file"]) if is_log else (0, "")
            buckets[prio_rank, prio_label, router].append(it)
        ordered = sorted(buckets.items(), key=lambda kv: (kv[0][0], -len(kv[1]), kv[0][2]))
        columns = ["우선순위", "라우터", "API (위치)", "건수"] if is_log else ["라우터", "API (위치)", "건수"]
        rows = []
        for (_, prio_label, router), bucket in ordered:
            bucket.sort(key=lambda it: (it["line"], it["endpoint"][1], it["endpoint"][0]))
            parts = []
            for it in bucket:
                method, path = it["endpoint"]
                base = PurePosixPath(it["file"].replace("\\", "/")).name if it["file"] else ""
                loc = f"{base}:{it['line']}" if base and it["line"] else (base or "-")
                if src == "detect":
                    parts.append(f"{method} {path} ({loc}, {it['status_label']})")
                else:
                    parts.append(f"{method} {path} ({loc})")
            apis_text = _mask(" · ".join(parts))
            router_text = _mask(router)
            row = [prio_label, router_text, apis_text, str(len(bucket))] if is_log else [router_text, apis_text, str(len(bucket))]
            rows.append(row)
        return columns, rows

    columns = ["번호", "대상", "위치"]
    if src == "detect":
        columns.append("상태")
    if mixed_combos:
        columns.append("위험도 · 판정")
    rows = []
    for i, it in enumerate(items, 1):
        row = [str(i), _mask(it["target"]), it["position"]]
        if src == "detect":
            row.append(_mask(it["status_label"]))
        if mixed_combos:
            row.append(_sev_verdict(it["severity"], it["verdict"]))
        rows.append(row)
    return columns, rows


def build_comprehensive_report(root: Path, items: list[dict], *, clock=None) -> dict:
    items = exclude_filter.normalize_items(items)
    now = clock if clock is not None else _report_now
    analyzed_at = now().astimezone(KST).strftime("%Y-%m-%d %H:%M KST")

    paths = {item["path"] for item in items}
    prefixes = tuple(item["path"] + "/" for item in items if item["kind"] == "dir")

    def matches(path):
        return bool(path) and (path in paths or path.startswith(prefixes))

    sources = {key: {"id": key, "title": title, "status": "ok", "message": "완료"}
               for key, title in SOURCES.items()}
    findings = []

    @contextmanager
    def source(key):
        pending = {}
        info = sources[key]
        label = "API 계약서" if key == "contracts" else info["title"]

        def add(rule, title, location, severity="-", why=None, *, meta=None):
            file = location.get("file") or ""
            line = location.get("line") or 0
            if matches(file):
                return
            if not isinstance(file, str) or type(line) is not int:
                raise TypeError
            rank = audit_engine.SEVERITY_ORDER[severity] if severity != "-" else 4
            risk = " ".join((why or "").split()) or RISKS.get(rule, RISKS[7])
            position = (file + (f":{line}" if line else "")) if file else "-"
            cells = [_mask(s) for s in (title, position, severity, label, risk)]
            info_meta = dict(meta) if meta else {}
            info_meta.update({
                "rule": rule, "stage": RULE_STAGE[rule], "orig_title": title,
                "file": file, "line": line, "position": cells[1],
                "severity": severity, "rank": rank, "source_label": label, "risk": cells[4],
            })
            pending.setdefault((rule, title, file, line), ((rank, file, line, rule, title), cells, info_meta))

        try:
            yield add
        except Exception as exc:
            info.update(status="failed", message=f"분석하지 못함 ({type(exc).__name__})")
        else:
            findings.extend(pending.values())

    try:
        project = _result(codemap.scan_project(root))
    except Exception:
        project = None

    score = grade = None
    with source("audit") as add:
        audit = _result(audit_engine.run_audit(root))
        if items:
            audit = exclude_filter._filter_audit(audit, matches)
        default_fix, default_verify = REPORT_GUIDANCE["audit"]
        for f in _list(audit["findings"]):
            rule_id = f["id"]
            reasons = (f.get("risk"), f.get("what"), rule_catalog.KISA_WHAT.get(rule_id) if isinstance(rule_id, str) else None)
            why = next((s for s in reasons if isinstance(s, str) and s.strip()), None)
            fix_candidates = (
                f.get("fix"),
                rule_catalog.KISA_FIX.get(rule_id) if isinstance(rule_id, str) else None,
                rule_catalog.get_fix(rule_id) if isinstance(rule_id, str) else None,
            )
            fix_text = next((_clean_text(s) for s in fix_candidates if _clean_text(s)), default_fix)
            raw_title = _clean_text(f.get("title")) or str(f["title"])
            add(_audit_rule(f), f"{rule_id} {f['title']}", f, f["severity"], why, meta={
                "source_id": "audit", "kind": rule_id, "end_label": str(rule_id),
                "raw_title": raw_title, "target": raw_title,
                "verdict": _audit_verdict(f.get("verdict")),
                "func": _clean_text(f.get("func")),
                "fix": fix_text, "verify": default_verify,
                "is_sec": isinstance(rule_id, str) and rule_id.startswith("SEC-"),
            })
        errors = len(_list(audit.get("rule_errors", [])))
        if errors:
            sources["audit"].update(status="partial", message=f"일부 진단 규칙 {errors}건을 분석하지 못했습니다.")
        if type(audit["score"]) is not int:
            raise TypeError
        score, grade = audit["score"], _mask(audit["grade"])

    with source("alembic") as add:
        data = _result(alembic_tracker.track_alembic(root))
        if not data["initialized"]:
            sources["alembic"].update(status="na", message="해당 없음")
        else:
            errors = _drift(data, project, add)
            notes = [f"리비전 {errors}건을 분석하지 못했습니다."] if errors else []
            if project is None:
                notes.append("모델 위치를 확인하지 못했습니다.")
            if notes:
                sources["alembic"].update(status="partial", message=" ".join(notes))

    with source("auth") as add:
        auth = _result(auth_matrix.analyze_auth_matrix(root))
        w_fix, w_verify = REPORT_GUIDANCE["auth_write"]
        u_fix, u_verify = REPORT_GUIDANCE["auth_unverified"]
        for ep in _list(auth["warnings"]):
            if matches(ep.get("file")):
                continue
            target = f"{ep['method']} {ep['full_path']}"
            add(4, f"{target} — 인증 없는 쓰기 API", ep, meta={
                "source_id": "auth", "kind": "auth_write",
                "group_title": "인증 없는 쓰기 API", "end_label": "인증·인가",
                "target": target, "endpoint": (ep["method"], ep["full_path"]),
                "func": _clean_text(ep.get("func_name")),
                "verdict": "의심", "fix": w_fix, "verify": w_verify,
            })
        for ep in _list(auth["endpoints"]):
            if not matches(ep.get("file")) and ep["level"] == "UNVERIFIED":
                target = f"{ep['method']} {ep['full_path']}"
                add(10, f"{target} — 인증 확인 필요", ep, meta={
                    "source_id": "auth", "kind": "auth_unverified",
                    "group_title": "인증 확인 필요", "end_label": "인증·인가",
                    "target": target, "endpoint": (ep["method"], ep["full_path"]),
                    "func": _clean_text(ep.get("func_name")),
                    "verdict": "의심", "fix": u_fix, "verify": u_verify,
                })

    with source("detect") as add:
        data = _result(detect_coverage.analyze_detect_coverage(root))
        signals = {s["id"]: s for s in _list(data["signals"])}
        for ep in _list(data["endpoints"]):
            if matches(ep.get("file")):
                continue
            for sid in _list(ep["gaps"]):
                signal, state = signals[sid], ep[sid]
                if state.get("status") in ("NA", "COVERED") or (sid == "rate" and not state.get("required", True)):
                    continue
                target = f"{ep['method']} {ep['full_path']}"
                title = f"{target} — {signal['title']} ({state['status_label']})"
                g_fix, g_verify = REPORT_GUIDANCE[sid] if sid in DETECT_GUIDANCE_KEYS else DEFAULT_DETECT_GUIDANCE
                how = _clean_text(signal.get("how"))
                verify_text = f"점검 대상(일반 안내): {how} / {g_verify}" if how else g_verify
                add(5, title, ep, why=signal.get("why"), meta={
                    "source_id": "detect", "kind": sid,
                    "group_title": f"{signal['title']} 부족", "end_label": "탐지 사각지대",
                    "target": target, "endpoint": (ep["method"], ep["full_path"]),
                    "func": _clean_text(ep.get("func_name")),
                    "status_label": str(state["status_label"]),
                    "verdict": "의심", "fix": g_fix, "verify": verify_text,
                })
        errors = len(_list(data.get("warnings", [])))
        if errors:
            sources["detect"].update(status="partial", message=f"엔드포인트 {errors}건을 분석하지 못했습니다.")

    with source("testmap") as add:
        if project is None:
            raise ValueError
        routes = _list(project["endpoints"])
        testmap = _result(testmap_engine.analyze_test_map(root, project))
        warnings = _list(testmap.get("warnings", []))
        if any("테스트 분석 중 오류로 중단했습니다(" in w for w in warnings):
            raise ValueError
        t_fix, t_verify = REPORT_GUIDANCE["untested"]
        for route, ep in zip(routes, _list(testmap["endpoints"]), strict=True):
            if f"{route['method']} {route['full_path']}" != ep["id"] or type(ep["covered"]) is not bool:
                raise ValueError
            if not ep["covered"]:
                target = f"{ep['method']} {ep['path']}"
                add(11, f"{target} — 테스트 없음", route, meta={
                    "source_id": "testmap", "kind": "untested",
                    "group_title": "테스트 없는 API", "end_label": "테스트 지도",
                    "target": target, "endpoint": (ep["method"], ep["path"]),
                    "func": _clean_text(route.get("func_name")),
                    "verdict": "의심", "fix": t_fix, "verify": t_verify,
                })
        if warnings:
            sources["testmap"].update(status="partial", message=f"테스트 분석 경고 {len(warnings)}건입니다.")

    with source("contracts") as add:
        contracts = _list(_result(contract_engine.analyze_contracts_and_pipeline(root))["contracts"])
        tests = sources["testmap"]
        if tests["status"] == "failed":
            sources["contracts"]["status"] = "failed"
        else:
            _compare(contracts, testmap, matches, bool(items), add)
            if tests["status"] == "partial":
                sources["contracts"].update(status="partial", message=tests["message"])
    if sources["contracts"]["status"] == "failed":
        missing = "테스트 지도" if sources["testmap"]["status"] == "failed" else "API 계약서"
        sources["contracts"]["message"] = f"{missing}를 분석하지 못해 비교할 수 없습니다."

    commit, commit_display = _commit_info(root)
    output_at = now().astimezone(KST).strftime("%Y-%m-%d %H:%M KST")

    # 기존 정렬 키만 비교해 표시용 메타데이터끼리 비교하지 않습니다.
    findings.sort(key=lambda item: item[0])
    entries = [meta for _, _, meta in findings]
    endpoint_index = _build_endpoint_index(project, entries, matches)
    for entry in entries:
        if entry["source_id"] == "audit":
            entry["endpoints"] = _link_audit_endpoints(entry, endpoint_index)
        elif entry.get("endpoint") is not None:
            entry["endpoints"] = [entry["endpoint"]]
        else:
            entry["endpoints"] = []

    # (단계, 출처 ID, 문제 종류)로 묶고 묶음 안 항목과 묶음 순서를 확정합니다.
    grouped: dict[tuple[str, str, object], list[dict]] = defaultdict(list)
    for entry in entries:
        grouped[entry["stage"], entry["source_id"], entry["kind"]].append(entry)

    groups: list[dict] = []
    for (stage, src_id, kind), g_items in grouped.items():
        g_items.sort(key=lambda it: (it["rank"], VERDICT_ORDER[it["verdict"]], it["file"], it["line"], it["orig_title"]))
        rep = g_items[0]
        title = _audit_group_title(rep) if src_id == "audit" else rep["group_title"]
        is_priority_sec = src_id == "audit" and bool(rep.get("is_sec")) and rep["severity"] in ("CRITICAL", "HIGH")
        high_log_items = [it for it in g_items if src_id == "detect" and kind == "log"
                          and _log_priority(it["endpoint"][1], it["file"])[0] == 0]
        sort_key = (
            0 if is_priority_sec else 1,
            STAGE_ORDER[stage],
            rep["rank"],
            VERDICT_ORDER[rep["verdict"]],
            0 if high_log_items else 1,
            -len(g_items),
            rep["file"],
            rep["line"],
            src_id,
            str(kind),
        )
        groups.append({
            "key": (stage, src_id, kind), "stage": stage, "source_id": src_id, "kind": kind,
            "title": _mask(title), "end_label": _mask(rep["end_label"]),
            "items": g_items, "rep": rep, "high_log_items": high_log_items, "sort_key": sort_key,
        })
    groups.sort(key=lambda g: g["sort_key"])

    stage_groups = {key: [g for g in groups if g["stage"] == key] for key in STAGES}
    stage_counts = {key: sum(len(g["items"]) for g in stage_groups[key]) for key in STAGES}
    stage_partial = {key: any(sources[d]["status"] in ("failed", "partial") for d in deps)
                     for key, (_, _, deps) in STAGES.items()}
    any_partial = any(s["status"] in ("failed", "partial") for s in sources.values())

    name = _mask(root.resolve().name)
    summary = {"project": name, "commit": commit, "score": score, "grade": grade,
               "counts": dict(stage_counts), "excluded_count": len(items)}
    scope_text = (f"제외된 파일·폴더 {len(items)}개 (파일 {len(items) - len(prefixes)}개, 폴더 {len(prefixes)}개)"
                  if items else "전체 파일 (제외된 파일·폴더 0개)")
    score_text = f"{score} / 100 ({grade}) — 기존 코드 진단 점수 그대로" if score is not None else STATUS["failed"]

    info_rows = [
        ["프로젝트", name],
        ["커밋", commit_display],
        ["분석 일시", analyzed_at],
        ["출력 일시", output_at],
        ["분석 방식", "코드를 실행하지 않고 읽어서 만든 정적 분석"],
        ["분석 범위", scope_text],
        ["안전 점수", score_text],
    ]

    overview_rows = []
    for key, (label, _, _) in STAGES.items():
        cnt_text = f"{stage_counts[key]}건" + (" (일부 분석하지 못함)" if stage_partial[key] else "")
        overview_rows.append([label, cnt_text, f"{len(stage_groups[key])}종", STAGE_MEANINGS[key]])
    total_items = sum(stage_counts.values())
    total_kinds = sum(len(stage_groups[k]) for k in STAGES)
    total_cnt_text = f"{total_items}건" + (" (일부 분석하지 못함)" if any_partial else "")
    overview_rows.append(["합계", total_cnt_text, f"{total_kinds}종", ""])

    # 먼저 고칠 3가지
    top_groups = groups[:3]
    priority_rows = []
    for idx, g in enumerate(top_groups, 1):
        rep = g["rep"]
        if g["high_log_items"]:
            high_files = sorted({it["file"] or "-" for it in g["high_log_items"]})
            loc_text = _mask(f"{', '.join(high_files)} · {len(g['high_log_items'])}건 / 전체 {len(g['items'])}건")
        elif len(g["items"]) == 1:
            loc_text = rep["position"]
        else:
            loc_text = f"{rep['position']} 외 {len(g['items']) - 1}건"
        stage_sev_verdict = f"{STAGES[g['stage']][0]} · {_sev_verdict(rep['severity'], rep['verdict'])}"
        priority_rows.append([str(idx), f"{g['title']} ({len(g['items'])}건)", loc_text, stage_sev_verdict, rep["risk"]])
    priority_messages = []
    if not priority_rows:
        priority_messages.append("해당하는 항목이 없습니다.")
        if any_partial:
            priority_messages.append("분석하지 못한 항목이 있어 문제 유무를 판단할 수 없습니다.")

    # 문제가 몰린 API (2개 이상 겹침)
    api_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    api_items: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for g in groups:
        seen_apis: set[tuple[str, str]] = set()
        for it in g["items"]:
            for pair in it["endpoints"]:
                api_items[pair].append(it)
                if pair not in seen_apis:
                    seen_apis.add(pair)
                    api_groups[pair].append(g)

    overlap_records = []
    for (method, path), g_list in api_groups.items():
        if len(g_list) < 2:
            continue
        linked = api_items[method, path]
        positioned = sorted((it for it in linked if it["file"]), key=lambda it: (it["file"], it["line"]))
        if positioned:
            pos_file, pos_line, pos_text = positioned[0]["file"], positioned[0]["line"], positioned[0]["position"]
        else:
            pos_file, pos_line, pos_text = "", 0, "-"
        sort_key = (
            -len(g_list),
            min(STAGE_ORDER[g["stage"]] for g in g_list),
            min(it["rank"] for it in linked),
            pos_file,
            pos_line,
            path,
            method,
        )
        overlap_text = " · ".join(g["title"] for g in g_list) + f" ({len(g_list)})"
        overlap_records.append((sort_key, [_mask(f"{method} {path}"), pos_text, overlap_text]))
    overlap_records.sort(key=lambda r: r[0])
    overlap_rows = [row for _, row in overlap_records]
    overlap_messages = [] if overlap_rows else ["문제가 2종 이상 겹친 API가 없습니다."]

    # 2. 분석 현황
    src_stage_counts: dict[str, dict[str, int]] = {k: {sk: 0 for sk in STAGES} for k in SOURCES}
    for entry in entries:
        src_stage_counts[entry["source_id"]][entry["stage"]] += 1
    source_rows = []
    source_messages = []
    for src_id, info in sources.items():
        st = info["status"]
        total_src = sum(src_stage_counts[src_id].values())
        if st == "ok":
            found_text = "0건 (발견 없음)" if total_src == 0 else f"{total_src}건"
        elif st == "partial":
            found_text = f"{total_src}건 (일부 분석하지 못함)"
        elif st == "failed":
            found_text = STATUS["failed"]
        else:
            found_text = STATUS["na"]
        stage_parts = [f"{STAGES[sk][0]} {src_stage_counts[src_id][sk]}"
                       for sk in STAGES if src_stage_counts[src_id][sk] > 0]
        source_rows.append([info["title"], STATUS[st], found_text, " · ".join(stage_parts) or "—"])
        if st in ("partial", "failed"):
            source_messages.append(f"{info['title']}: {_mask(info['message'])}")

    document = [
        {"id": "summary", "level": 2, "title": "0. 보고서 정보",
         "columns": ["항목", "내용"], "rows": info_rows, "tables": [], "messages": []},
        {"id": "overview", "level": 2, "title": "1. 한눈에 보기",
         "columns": ["단계", "건수", "묶은 문제 종류", "의미"], "rows": overview_rows, "tables": [], "messages": []},
        {"id": "priority", "level": 3, "title": "먼저 고칠 3가지",
         "columns": ["순서", "문제", "위치", "단계 · 위험도 · 판정", "왜 위험한지"] if priority_rows else [],
         "rows": priority_rows, "tables": [], "messages": priority_messages},
        {"id": "overlap", "level": 3, "title": "문제가 몰린 API (2개 이상 겹침)",
         "columns": ["API", "위치", "겹친 문제"] if overlap_rows else [],
         "rows": overlap_rows, "tables": [], "messages": overlap_messages},
        {"id": "sources", "level": 2, "title": "2. 분석 현황",
         "columns": ["분석", "상태", "찾은 건수", "들어간 단계"], "rows": source_rows,
         "tables": [], "messages": source_messages},
    ]

    for stage_num, (key, (label, _, _)) in enumerate(STAGES.items(), 3):
        s_groups = stage_groups[key]
        s_partial = stage_partial[key]
        count_label = f"{stage_counts[key]}건 · {len(s_groups)}종" + (" · 일부 분석하지 못함" if s_partial else "")
        stage_messages = []
        if not s_groups:
            stage_messages.append("해당하는 항목이 없습니다.")
            if s_partial:
                stage_messages.append("분석하지 못한 항목이 있어 문제 유무를 판단할 수 없습니다.")
        document.append({
            "id": key, "level": 2, "title": f"{stage_num}. {label} ({count_label})",
            "columns": [], "rows": [], "tables": [], "messages": stage_messages,
        })
        for idx, g in enumerate(s_groups, 1):
            combo_counts: dict[str, int] = {}
            for it in g["items"]:
                lbl = _sev_verdict(it["severity"], it["verdict"])
                combo_counts[lbl] = combo_counts.get(lbl, 0) + 1
            mixed_combos = len(combo_counts) > 1
            if not mixed_combos:
                combo_text = f"{next(iter(combo_counts))} (출처: {g['rep']['source_label']})"
            else:
                parts = "; ".join(f"{lbl} {cnt}건" for lbl, cnt in combo_counts.items())
                combo_text = f"{parts} (출처: {g['rep']['source_label']})"

            loc_cols, loc_rows = _build_location_table(g, mixed_combos)
            explain_rows = [
                ["위험도 · 판정", combo_text],
                ["왜 위험한지", _join_unique(it["risk"] for it in g["items"])],
                ["조치 방법 (일반 안내)", _mask(_join_unique(it["fix"] for it in g["items"]))],
                ["확인 방법 (일반 안내)", _mask(_join_unique(it["verify"] for it in g["items"]))],
            ]
            document.append({
                "id": f"{key}-{idx}", "level": 3,
                "title": f"{stage_num}-{idx}. {g['title']} ({len(g['items'])}건) — {g['end_label']}",
                "columns": loc_cols, "rows": loc_rows,
                "tables": [{"columns": ["항목", "내용"], "rows": explain_rows}],
                "messages": [],
            })

    document.append({
        "id": "limits", "level": 2, "title": "6. 기준과 한계",
        "columns": [], "rows": [], "tables": [], "messages": list(LIMITS_MESSAGES),
    })

    exclusions = [dict(item, path=_mask(item["path"])) for item in items]
    return {
        "analyzed_at": analyzed_at,
        "output_at": output_at,
        "exclusions": exclusions,
        "summary": summary,
        "sources": list(sources.values()),
        "document": document,
        "markdown": render_comprehensive_markdown(document),
    }


def render_comprehensive_markdown(document: list[dict]) -> str:
    def cell(value):
        value = escape(value, quote=False).replace("\\", "\\\\")
        value = re.sub(r"([|\[\]`])", r"\\\1", value)
        return re.sub(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", " ", value)

    def append_table(lines, columns, rows):
        for row in (columns, ["---"] * len(columns), *rows):
            lines.append("| " + " | ".join(map(cell, row)) + " |")

    lines = ["# 백엔드 API 운영 점검 종합 보고서"]
    for section in document:
        prefix = "### " if section.get("level") == 3 else "## "
        lines.extend(["", prefix + cell(section["title"])])
        if section.get("rows"):
            lines.append("")
            append_table(lines, section["columns"], section["rows"])
        for table in section.get("tables", ()):
            if table.get("rows"):
                lines.append("")
                append_table(lines, table["columns"], table["rows"])
        for message in section.get("messages", ()):
            lines.extend(["", cell(message)])
    return "\n".join(lines) + "\n"
