"""진단 결과를 부록 F의 CSV·Markdown 표로 바꿔 다운로드할 수 있게 합니다."""
from __future__ import annotations

import ast
import csv
import io
import os
import re
import stat
from pathlib import Path
from typing import Any

import audit_engine
import codemap
import testmap_engine

COLUMNS = ["번호", "보안약점 유형", "보안약점 항목", "위치(파일, 함수)", "위험도", "진단 근거", "조치 내용", "확인 방법(테스트)"]
TYPES = ["입력데이터 검증 및 표현", "보안기능", "시간 및 상태", "에러처리", "코드오류", "캡슐화", "API 오용"]
RISK = {"CRITICAL": "높음", "HIGH": "높음", "MEDIUM": "중간", "LOW": "낮음"}


def _read_git_file(git: Path, path: Path, limit: int) -> bytes | None:
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(git.resolve()):
            return None
        info = path.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                return None
            value = stream.read(limit + 1)
            return value if len(value) <= limit else None
    except (OSError, RuntimeError, ValueError):
        return None


def read_git_commit(root: Path) -> str | None:
    """저장소 메타데이터를 실행 파일 없이 읽어 짧은 커밋 ID를 반환합니다."""
    current = root.resolve()
    for _ in range(6):
        git = current / ".git"
        if git.is_symlink():
            return None
        if git.is_dir():
            try:
                head_bytes = _read_git_file(git, git / "HEAD", 4096)
                if head_bytes is None:
                    return None
                head = head_bytes.decode("ascii").strip()
                if head.startswith("ref: "):
                    ref = head[5:]
                    target = git / ref
                    value_bytes = _read_git_file(git, target, 4096)
                    if value_bytes is None and (target.exists() or target.is_symlink()):
                        return None
                    if value_bytes is not None:
                        value = value_bytes.decode("ascii").strip()
                        if re.fullmatch(r"[0-9a-fA-F]{40,64}", value):
                            return value[:7]
                    packed = git / "packed-refs"
                    packed_bytes = _read_git_file(git, packed, 1_000_000)
                    if packed_bytes is not None:
                        for line in packed_bytes.decode("ascii").splitlines():
                            fields = line.split()
                            if len(fields) == 2 and fields[1] == ref and re.fullmatch(r"[0-9a-fA-F]{40,64}", fields[0]):
                                return fields[0][:7]
                    return None
                return head[:7] if re.fullmatch(r"[0-9a-fA-F]{40,64}", head) else None
            except (OSError, UnicodeError):
                return None
        if git.exists():
            return None
        parent = current.parent
        if parent == current:
            break
        current = parent
    return None


def _test_method(proj: dict[str, Any], finding: dict[str, Any], number: int, testmap: dict[str, Any]) -> str:
    try:
        endpoints = proj.get("endpoints", [])
        candidates = [e for e in endpoints if e.get("file") == finding["file"] and e.get("func_name") == finding.get("func")]
        if not candidates:
            candidates = [e for e in endpoints if any(s.get("file") == finding["file"] and s.get("stage") in ("SERVICE", "MODEL") for s in e.get("trace", []))][:3]
        if not candidates:
            return "테스트 없음 — 작성 필요(엔드포인트에 연결되지 않은 코드)"
        by_id = {e["id"]: e for e in testmap.get("endpoints", [])}
        covered = [by_id.get(f"{e['method']} {e['full_path']}") for e in candidates]
        covered = [e for e in covered if e and e.get("covered")]
        tests = []
        for ep in covered:
            for t in ep.get("tests", []):
                name = f"`{t['func']}` ({t['file']})"
                if t.get("via") != "direct":
                    name += " (간접)"
                if name not in tests:
                    tests.append(name)
        if tests:
            return ", ".join(tests[:3]) + (f", 외 {len(tests) - 3}개" if len(tests) > 3 else "")
        ep = candidates[0]
        return f"테스트 없음 — 작성 필요: test_{number:02d}_{finding.get('func') or 'handler'} ({ep['method']} {ep['full_path']})"
    except Exception:
        return "(테스트 지도를 만들지 못했습니다)"


def build_rows(root: Path, scope: str = "security") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """진단·테스트 지도를 합쳐 고정 열의 결과를 생성합니다."""
    root = root.resolve()
    proj = codemap.scan_project(root)
    audit = audit_engine.run_audit(root)
    try:
        testmap = testmap_engine.analyze_test_map(root, proj)
    except Exception:
        testmap = {"error": "test map failed"}
    findings = [f for f in audit["findings"] if scope == "all" or f["id"] in audit_engine.KISA_ITEM]
    findings.sort(key=lambda f: ({"높음": 0, "중간": 1, "낮음": 2}.get(RISK.get(f["severity"], "낮음"), 3), f["file"], f["line"]))
    rows = []
    by_risk = {k: 0 for k in ("높음", "중간", "낮음")}
    by_type = {t: 0 for t in TYPES}
    for index, f in enumerate(findings, 1):
        meta = audit_engine.RULE_META.get(f["id"], {})
        is_non_security = f["id"] not in audit_engine.KISA_ITEM
        kind = "해당 없음(설계·성능)" if is_non_security else meta["kisa_type"]
        severity = RISK.get(f["severity"], "낮음")
        by_risk[severity] += 1
        if kind in by_type:
            by_type[kind] += 1
        position = f["file"] + (f", {f['func']}" if f.get("func") else "") + f" ({f['line']}행)"
        prefix = "의심 — " if f.get("verdict") == "suspected" else "확인됨 — "
        evidence = prefix + f["title"] + " / 근거 코드: " + f.get("snippet", "")[:100]
        fix = f.get("fix", "").split("\n\n", 1)[0][:300] + " (자동 제안 — 실제 조치 후 직접 다듬으세요)"
        rows.append(dict(zip(COLUMNS, [index, kind, audit_engine.KISA_ITEM.get(f["id"], "해당 없음(설계·성능)"), position,
                                       severity, evidence, fix, _test_method(proj, f, index, testmap)])))
    meta = {"project": root.name, "commit": read_git_commit(root),
            "basis": "KISA 소프트웨어 보안약점 7개 유형 · 자동 진단(의심 항목은 직접 확인 필요)",
            "scope": scope, "total": len(rows), "by_risk": by_risk, "by_type": by_type}
    return meta, rows


def _csv_safe(value: Any) -> str:
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def render_csv(rows: list[dict[str, Any]]) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    writer.writerows([_csv_safe(row.get(col, "")) for col in COLUMNS] for row in rows)
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def _md(value: Any) -> str:
    return str(value).replace("|", r"\|").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(_md(x) for x in headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(_md(x) for x in row) + " |" for row in rows)
    return lines


def render_markdown(meta: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    sections = ["# 진단·조치 결과표", "", "- 이름: (직접 작성)", f"- 프로젝트: {_md(meta['project'])}",
                f"- 진단한 커밋: {_md(meta['commit'] or '(알 수 없음)')}", f"- 기준: {_md(meta['basis'])}", "",
                "## 1. 자동 점검 도구", *_table(["도구", "실행 여부", "결과 요약"], [
                    ["bandit", "이 도구는 실행하지 않습니다", "`bandit -r .`를 직접 실행해 결과를 적으세요 (P37)"],
                    ["pip-audit", "이 도구는 실행하지 않습니다", "`pip-audit -r requirements.txt`를 직접 실행해 결과를 적으세요 (P37)"]]), "",
                "## 2. 유형별 점검"]
    type_rows = []
    for kind in TYPES:
        hits = [r["번호"] for r in rows if r["보안약점 유형"] == kind]
        result = f"의심 {len(hits)}건 — 아래 표 확인" if hits else "자동 점검에서 발견 없음 (사람이 직접 확인 필요)"
        type_rows.append([kind, len(hits), ", ".join(map(str, hits)) or "-", result])
    sections.extend(_table(["유형", "의심 건수", "해당 번호", "결과"], type_rows))
    sections.extend(["", "## 3. 진단과 조치 결과", *_table(COLUMNS, [[r[c] for c in COLUMNS] for r in rows]), "",
                     "## 4. 조치하지 못한 것", *_table(["항목", "이유", "계획"], [["", "", ""]]), ""])
    return "\n".join(sections)
