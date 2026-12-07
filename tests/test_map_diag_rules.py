"""studio.js 규칙 도감 연결 헬퍼(문자열/노드 실행) 테스트."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STUDIO = REPO / "devtools" / "frontend" / "js" / "studio.js"


def _node_load_rule_ids(mock_fetch: str) -> dict:
    src = STUDIO.read_text(encoding="utf-8")
    script = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
global.window = global;
global.document = {
  addEventListener() {},
  querySelectorAll() { return []; },
  getElementById() { return null; },
};
global.typeIcon = (k) => String(k);
global.esc = (s) => String(s ?? '');
global.showToast = () => {};
global.navigator = {};
global.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.sessionStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.fetch = __MOCK_FETCH__;
global.startTraceById = async () => {};
global.renderTraceDock = () => {};
global.focusTraceStep = () => {};
global.clearTrace = () => {};
global.selectFile = () => {};
global.renderDrawer = async () => {};
global.renderAll = () => {};
global.applyLiveErrorFlashing = () => {};
global.pollLiveErrors = () => {};
global.setInterval = () => 0;
global.DATA = null;
global.MODE = "lane";
global.setMode = () => {};
global.ACTIVE_TRACE = null;
global.SELECTED_FILE = null;
global.KEEP_TRACE_SCOPE = false;
global.STUDIO_TRACE_DETAIL = null;
global.TRACE_FOCUS_STEP_IDX = null;
eval(src);
(async () => {
  const out = {};
  try {
    const ids = await loadRuleIds();
    out.ok = true;
    out.ids = Array.from(ids);
    out.isSet = ids instanceof Set;
  } catch (e) {
    out.ok = false;
    out.error = String(e && e.message || e);
  }
  process.stdout.write(JSON.stringify(out));
})().catch((e) => {
  process.stdout.write(JSON.stringify({ ok: false, error: String(e && e.message || e) }));
});
"""
    script = script.replace("__MOCK_FETCH__", mock_fetch)
    proc = subprocess.run(
        ["node", "-e", script, str(STUDIO)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node failed: {proc.returncode}\nstdout={proc.stdout}\nstderr={proc.stderr}")
    return json.loads(proc.stdout.strip() or "{}")


class StudioRuleBridgeTests(unittest.TestCase):
    def test_bridge_functions_exist(self):
        src = STUDIO.read_text(encoding="utf-8")
        self.assertIn("async function loadRuleIds()", src)
        self.assertIn("async function openRuleInCatalog(ruleId)", src)
        self.assertIn('openAudit("rules")', src)
        self.assertIn("RULES_EXPANDED.add(id)", src)
        self.assertIn("data-rule-toggle", src)
        self.assertIn("scrollIntoView({ block: \"center\" })", src)

    def test_no_new_onclick_esc_added_by_bridge(self):
        src = STUDIO.read_text(encoding="utf-8")
        # bridge uses data-rule-toggle comparison, not selector interpolation
        self.assertIn("head.dataset.ruleToggle === id", src)
        self.assertNotIn("data-rule-open", src)

    def test_load_rule_ids_success_and_failure(self):
        ok = _node_load_rule_ids(
            "async () => ({ json: async () => ({ rules: [{id:'SEC-001'},{id:'DES-001'}] }) })"
        )
        self.assertTrue(ok.get("ok"), ok)
        self.assertTrue(ok.get("isSet"), ok)
        self.assertEqual(ok.get("ids"), ["SEC-001", "DES-001"])

        bad = _node_load_rule_ids("async () => { throw new Error('boom'); }")
        self.assertTrue(bad.get("ok"), bad)
        self.assertEqual(bad.get("ids"), [])

    def test_open_rule_stops_when_modal_changed_while_waiting(self):
        src = STUDIO.read_text(encoding="utf-8")
        body = src.split("async function openRuleInCatalog", 1)[1].split("function setRulesQuery", 1)[0]
        self.assertIn('AUDIT_TAB !== "rules"', body)


class MapRequestOrderTests(unittest.TestCase):
    def test_load_map_ignores_stale_responses_and_empty_rule_ids_not_cached(self):
        js = (REPO / "devtools" / "frontend" / "js" / "map.js").read_text(encoding="utf-8")
        body = js.split("async function loadMap(", 1)[1].split("async function", 1)[0]
        self.assertIn("reqSeq !== MAP_REQ_SEQ", body)
        ids = js.split("async function ensureDiagRuleIds", 1)[1].split("function refreshDiagCards", 1)[0]
        self.assertIn("if (ids.size)", ids)


_OPEN_RULE_JS = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const input = JSON.parse(process.argv[2]);
global.window = global;
const box = { classList: { contains: () => true, add() {}, remove() {}, toggle() {} }, innerHTML: "", value: "", dataset: {},
  querySelectorAll: () => [], querySelector: () => null, addEventListener() {}, appendChild() {}, style: {} };
global.document = { addEventListener() {}, querySelectorAll: () => [], getElementById: () => box, createElement: () => box, body: box };
global.typeIcon = (k) => String(k);
global.esc = (s) => String(s ?? '');
const toasts = [];
global.showToast = (m) => { toasts.push(m); };
global.navigator = {};
global.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
global.sessionStorage = global.localStorage;
global.fetch = async () => ({ json: async () => ({}) });
global.setInterval = () => 0;
global.DATA = null; global.MODE = "lane"; global.ACTIVE_TRACE = null; global.SELECTED_FILE = null;
for (const n of ["startTraceById","renderDrawer","pollLiveErrors"]) global[n] = async () => {};
for (const n of ["renderTraceDock","focusTraceStep","clearTrace","selectFile","renderAll","applyLiveErrorFlashing","setMode"]) global[n] = () => {};
eval(src + ";globalThis.__seed=(d,q,c)=>{RULES_DATA=d;RULES_QUERY=q;RULES_CAT=c;AUDIT_TAB='rules';};"
  + "globalThis.__probe=()=>({q:RULES_QUERY,cat:RULES_CAT,open:[...RULES_EXPANDED]});"
  + "openAudit=async()=>{AUDIT_TAB='rules';};");
__seed(input.data, input.query, input.cat);
(async () => {
  try {
    await openRuleInCatalog(input.id);
    process.stdout.write(JSON.stringify(Object.assign({ ok: true, toasts: toasts.length }, __probe())));
  } catch (e) {
    process.stdout.write(JSON.stringify({ ok: false, error: String(e && e.stack || e) }));
  }
})();
"""

_RULES_FIXTURE = {"rules": [
    {"id": "SEC-001", "category": "SEC", "catches": "비밀 값", "limits": "", "fix": "", "lesson": ""},
    {"id": "DES-001", "category": "DES", "catches": "응답 스키마", "limits": "", "fix": "", "lesson": ""},
]}


def _open_rule(query: str, cat: str, rule_id: str) -> dict:
    payload = json.dumps({"data": _RULES_FIXTURE, "query": query, "cat": cat, "id": rule_id})
    proc = subprocess.run(["node", "-e", _OPEN_RULE_JS, str(STUDIO), payload],
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise AssertionError(f"node failed: {proc.stdout}\n{proc.stderr}")
    out = json.loads(proc.stdout.strip())
    if not out.get("ok"):
        raise AssertionError(out)
    return out


class OpenRuleFilterTests(unittest.TestCase):
    """「규칙 보기」는 대상이 가려질 때만 검색·분류를 푼다."""

    def test_category_hides_target_resets_filters_once(self):
        # DES-001(DES)이 SEC 분류에 가려진다
        out = _open_rule("", "SEC", "DES-001")
        self.assertEqual((out["q"], out["cat"], out["toasts"]), ("", "ALL", 1), out)
        self.assertIn("DES-001", out["open"])

    def test_query_hides_target_resets_filters_once(self):
        out = _open_rule("zzzz", "ALL", "DES-001")
        self.assertEqual((out["q"], out["cat"], out["toasts"]), ("", "ALL", 1), out)
        self.assertIn("DES-001", out["open"])

    def test_visible_target_keeps_filters(self):
        out = _open_rule("스키마", "ALL", "DES-001")
        self.assertEqual((out["q"], out["cat"], out["toasts"]), ("스키마", "ALL", 0), out)
        self.assertIn("DES-001", out["open"])

    def test_unknown_id_changes_nothing(self):
        out = _open_rule("zzzz", "ALL", "NOPE-999")
        self.assertEqual((out["q"], out["cat"], out["toasts"], out["open"]), ("zzzz", "ALL", 0, []), out)


class DiagPopoverJumpTests(unittest.TestCase):
    def test_popover_jump_is_not_limited_to_map_files(self):
        js = (REPO / "devtools" / "frontend" / "js" / "map.js").read_text(encoding="utf-8")
        seg = js.split("const popJump =", 1)[1].split("    return;\n  }", 1)[0]
        msg = "진단 목록 이동은 지도에 보이는 파일로 제한하지 않는다(PR #8 결정)"
        self.assertIn("jumpCode(targetFile, line)", seg, msg)
        self.assertIn("onTreeFileClick", seg, msg)
        self.assertIn("// 의도:", js.split("const popJump =", 1)[0][-400:] + seg, msg)
        for banned in (".has(", ".includes(", ".some(", ".find(", ".filter(", "visibleFiles", "DATA.files"):
            self.assertNotIn(banned, seg, msg)


if __name__ == "__main__":
    unittest.main()
