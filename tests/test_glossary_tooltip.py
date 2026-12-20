"""용어 툴팁(스튜디오 전용) 정적/동작 테스트."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "devtools"))
sys.path.insert(0, str(REPO / "tests"))
SAMPLE = REPO / "samples" / "mini-library"

import frontend_loader as fl  # noqa: E402
from studio_servers import server_builders  # noqa: E402

STUDIO_JS = REPO / "devtools/frontend/js/studio.js"
STUDIO_CSS = REPO / "devtools/frontend/css/studio.css"
INDEX_HTML = REPO / "devtools/frontend/index.html"


def _block(js: str) -> str:
    m = re.search(r"/\* glossary-tooltip:start \*/(.*?)/\* glossary-tooltip:end \*/", js, re.S)
    assert m, "glossary-tooltip block not found"
    return m.group(1)


def _node(script: str):
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"node failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


class GlossaryTooltipStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = STUDIO_JS.read_text(encoding="utf-8")
        cls.css = STUDIO_CSS.read_text(encoding="utf-8")
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.block = _block(cls.js)

    def test_g1_toggle_in_studio_html(self):
        html = fl.render_page("studio")
        for needle in [
            'id="glossaryTipToggle"',
            'data-glossary-tip-toggle="1"',
            'aria-pressed="false"',
            '? 용어 툴팁',
        ]:
            self.assertIn(needle, html)
        self.assertIn('class="btn btn-ghost glossary-tip-toggle"', html)

    def test_g2_toggle_absent_in_map_xray(self):
        for tier in ("map", "xray"):
            html = fl.render_page(tier)
            self.assertNotIn("glossaryTipToggle", html, tier)
            self.assertNotIn("glossary-tip-toggle", html, tier)
            self.assertNotIn("용어 툴팁", html, tier)

    def test_g3_script_order_unchanged(self):
        srcs = re.findall(r'<script src="([^"]+)"', fl.render_page("studio"))
        self.assertEqual(srcs, ["/static/js/map.js", "/static/js/xray.js", "/static/js/studio.js"])

    def test_g4_storage_key_and_default_off(self):
        self.assertIn("codemap_glossary_tooltip", self.block)
        # default off: saved value absent => false, only "1" turns on
        script = r"""
const localStorage = { _d:{}, getItem(k){ return Object.prototype.hasOwnProperty.call(this._d,k)?this._d[k]:null; }, setItem(k,v){ this._d[k]=String(v); } };
const document = { body:{ classList:{ toggle(){} }, appendChild(){} }, getElementById(){ return { setAttribute(){}, classList:{toggle(){}}, hidden:false, textContent:"", replaceChildren(){}, appendChild(){}, style:{}, offsetWidth:320, offsetHeight:100, isConnected:true }; }, addEventListener(){}, readyState:"loading" };
const window = { addEventListener(){} };
const Node = { TEXT_NODE:3, ELEMENT_NODE:1 };
const NodeFilter = { SHOW_TEXT:4, FILTER_REJECT:2, FILTER_ACCEPT:1 };
const MutationObserver = function(){ return { observe(){}, disconnect(){} }; };
const requestAnimationFrame = (fn)=>fn();
""" + self.block + r"""
console.log(JSON.stringify({saved: glossaryTipReadSaved(), on: GLOSSARY_TIP_ON}));
"""
        out = json.loads(_node(script))
        self.assertEqual(out["saved"], False)
        self.assertEqual(out["on"], False)

    def test_g5_token_matching_boundaries(self):
        script = r"""
const Node = { TEXT_NODE:3, ELEMENT_NODE:1 };
const NodeFilter = { SHOW_TEXT:4, FILTER_REJECT:2, FILTER_ACCEPT:1 };
""" + self.block + r"""
function keys(text){ return glossaryTipBuildMatches(text, 'code').map(m=>m.key); }
console.log(JSON.stringify({
  dep: keys('Depends(get_db)'),
  my: keys('MyDepends(get_db)'),
  depx: keys('DependsX(get_db)'),
  asyncdef: keys('async def foo():'),
  statusMod: keys('status.HTTP_404_NOT_FOUND'),
  statusCode: keys('status_code=404'),
  statusBare: keys('return status'),
}));
"""
        out = json.loads(_node(script))
        self.assertEqual(out["dep"], ["Depends"])
        self.assertEqual(out["my"], [])
        self.assertEqual(out["depx"], [])
        self.assertEqual(out["asyncdef"], ["async"])
        self.assertEqual(out["statusMod"], ["status"])
        self.assertEqual(out["statusCode"], [])
        self.assertEqual(out["statusBare"], [])

    def test_g6_term_matching(self):
        script = r"""
const Node = { TEXT_NODE:3, ELEMENT_NODE:1 };
const NodeFilter = { SHOW_TEXT:4, FILTER_REJECT:2, FILTER_ACCEPT:1 };
""" + self.block + r"""
function keys(text){ return glossaryTipBuildMatches(text, 'term').map(m=>m.key); }
console.log(JSON.stringify({
  pubWrite: keys('공개 쓰기 API 점검'),
  formOrm: keys('FORM'),
  ormWord: keys('ORM 모델'),
}));
"""
        out = json.loads(_node(script))
        self.assertEqual(out["pubWrite"].count("공개 쓰기"), 1)
        self.assertNotIn("공개 API", out["pubWrite"])
        self.assertEqual(out["formOrm"], [])
        self.assertEqual(out["ormWord"], ["ORM"])

    def test_g7_required_terms_and_tokens_have_meaning_point(self):
        required_terms = [
            "서버 진입","설정·인증","API 입구","라우터","검사표","스키마","핵심 로직","DB 테이블","DB 연결","마이그레이션","리비전","기본키","외래키","ERD","의존성","미들웨어",
            "공개 API","로그인 필수","권한·소유자 제한","확인 필요","공개 쓰기","RBAC","JWT","N+1","ORM",
            "위험도","CRITICAL","HIGH","MEDIUM","LOW","의심","감점","가중치","등급","안전 점수","커버리지","픽스처","오버라이드","마스킹","탐지 사각지대","기준점",
        ]
        required_tokens = ["FastAPI","APIRouter","Depends","Security","HTTPException","Query","Path","Body","Header","Cookie","Form","File","UploadFile","Request","Response","BackgroundTasks","status","OAuth2PasswordBearer","BaseModel","Field","Session","async","await","yield"]
        script = "const d=" + json.dumps({"block": None}) + ";\n" + r"""
const Node = { TEXT_NODE:3, ELEMENT_NODE:1 };
const NodeFilter = { SHOW_TEXT:4, FILTER_REJECT:2, FILTER_ACCEPT:1 };
""" + self.block + r"""
const terms = """ + json.dumps(required_terms) + r""";
const toks = """ + json.dumps(required_tokens) + r""";
function ok(dict, key){ const v=dict[key]; return !!(v && typeof v.meaning==='string' && v.meaning.trim() && typeof v.point==='string' && v.point.trim()); }
console.log(JSON.stringify({
  missingTerms: terms.filter(k=>!ok(GLOSSARY_TERMS,k)),
  missingToks: toks.filter(k=>!ok(GLOSSARY_TOKEN_DICT,k)),
}));
"""
        out = json.loads(_node(script))
        self.assertEqual(out["missingTerms"], [])
        self.assertEqual(out["missingToks"], [])

    def test_g8_no_biyu_word(self):
        self.assertNotIn("비유", self.block)

    def test_g9_no_raw_innerhtml_for_dict_text(self):
        # block must not inject dictionary/user text via innerHTML; allow none ideally.
        # if innerHTML appears, it must be on a line that also uses esc( (not used here) - so require none
        inner_lines = [ln for ln in self.block.splitlines() if "innerHTML" in ln]
        for ln in inner_lines:
            self.assertIn("esc(", ln, ln)
        # positive check: uses textContent/createElement
        self.assertIn("textContent", self.block)
        self.assertIn("createElement", self.block)

    def test_g10_unsafe_text_stays_text(self):
        # matching must operate on raw text and decorate by splitting text nodes only
        script = r"""
const Node = { TEXT_NODE:3, ELEMENT_NODE:1 };
const NodeFilter = { SHOW_TEXT:4, FILTER_REJECT:2, FILTER_ACCEPT:1 };
""" + self.block + r"""
const text = '<img src=x onerror=alert(1)> Depends(get_db) <script>alert(1)</script>';
const m = glossaryTipBuildMatches(text, 'code').map(x=>({k:x.key,s:x.start,e:x.end}));
console.log(JSON.stringify({m, same: text.slice(m[0].s, m[0].e)}));
"""
        out = json.loads(_node(script))
        self.assertEqual(len(out["m"]), 1)
        self.assertEqual(out["m"][0]["k"], "Depends")
        self.assertEqual(out["same"], "Depends")

    def test_g11_no_inline_handler_creation(self):
        # no inline handler attributes like onclick= / onmouseover= in block
        self.assertNotRegex(self.block, r"\bon(click|mouseover|mouseout|focus|blur|keydown|keyup|load|error)\s*=")
        self.assertNotIn('setAttribute("on', self.block)

    def test_g12_css_no_forbidden_props_or_hex(self):
        # check added CSS block only
        m = re.search(r"/\* glossary-tooltip:start \*/(.*?)/\* glossary-tooltip:end \*/", self.css, re.S)
        self.assertTrue(m)
        block = m.group(1)
        forbidden = ["animation", "@keyframes", "transition", "gradient"]
        for name in forbidden:
            self.assertNotIn(name, block.lower(), name)
        # allow no new hex colors
        hexes = re.findall(r"#[0-9a-fA-F]{3,8}\b", block)
        self.assertEqual(hexes, [], hexes)

    def test_g13_inline_on_attrs_not_increased(self):
        # baseline main currently has inline handlers; this change must not add more.
        r = subprocess.run(["git", "show", "origin/main:devtools/frontend/index.html"], cwd=REPO, capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("git baseline not available")
        base = len(re.findall(r"""\son[a-z]+\s*=""", r.stdout, re.I))
        now = len(re.findall(r"""\son[a-z]+\s*=""", self.html, re.I))
        self.assertLessEqual(now, base, (now, base))

    def test_g14_fastapi_and_legacy_same_responses(self):
        import http.client
        import threading
        for name, builder in server_builders():
            # sanity: builder exists; actual server compare done below by paired run
            pass
        builders = list(server_builders())
        self.assertGreaterEqual(len(builders), 1)
        # run each server and compare root/static/js
        responses = {}
        for name, builder in builders:
            srv = builder(SAMPLE, 0)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("GET", "/")
                r = conn.getresponse()
                body = r.read().decode("utf-8", "ignore")
                responses.setdefault("/", {})[name] = (r.status, body)
                conn.close()
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request("GET", "/static/js/studio.js")
                r2 = conn.getresponse()
                body2 = r2.read().decode("utf-8", "ignore")
                responses.setdefault("/static/js/studio.js", {})[name] = (r2.status, body2)
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()
        for path, by_name in responses.items():
            statuses = {n: s for n, (s, _) in by_name.items()}
            self.assertEqual(len(set(statuses.values())), 1, (path, statuses))
            bodies = list(by_name.values())
            first = bodies[0][1]
            for _, b in bodies[1:]:
                self.assertEqual(first, b, path)
            self.assertIn("glossaryTipToggle", first, path)

    def test_g15_changed_files_within_allowlist(self):
        r = subprocess.run(["git", "diff", "--name-only", "origin/main"], cwd=REPO, capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("git diff not available")
        changed = {ln.strip() for ln in r.stdout.splitlines() if ln.strip()}
        allowed = {
            "devtools/frontend/index.html",
            "devtools/frontend/js/studio.js",
            "devtools/frontend/css/studio.css",
            "tests/test_glossary_tooltip.py",
            "CHANGELOG.md",
            "README.md",
            "README.en.md",
            "HANDOFF.md",
        }
        unexpected = sorted(changed - allowed)
        self.assertEqual(unexpected, [], unexpected)

    def test_g16_escape_key_closes_only_tooltip(self):
        self.assertIn("e.key !== \"Escape\"", self.block)
        self.assertIn("glossaryTipHide()", self.block)
        # Escape must not block the existing modal/drawer Escape behavior
        self.assertNotIn("stopPropagation", self.block)
        # and only when tooltip visible
        self.assertIn("GLOSSARY_TIP_EL.hidden", self.block)

    def test_g17_term_decorate_skips_code_blocks(self):
        self.assertIn('p.closest(".clc, .xl-clc, pre, code, .code-box, .mini-pre, .flow-code")', self.block)


if __name__ == "__main__":
    unittest.main()
