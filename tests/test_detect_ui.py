"""탐지 사각지대 화면(index.html · studio.js · studio.css) 구조·렌더·스타일 테스트."""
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

import frontend_loader as fl  # noqa: E402


# 명세 §3 C 원문 기반 합성 데이터(서버 없이 화면 렌더 검증용)
SYNTHETIC_SIGNALS = [
    {
        "id": "log",
        "title": "로그 남기기",
        "question": "사고가 나면 SIEM에 흔적이 남을까?",
        "why": "로그가 없으면 SIEM(보안 관제 도구)이 읽을 자료가 없어서, 공격이 지나가도 나중에 알 수 없습니다. 누가·언제·무엇을 했는지가 한 줄이라도 남아야 합니다.",
        "how": "API 함수, 그 함수가 부르는 함수, Depends 함수 안에서 logger나 logging 호출(info 이상)을 찾습니다. print()와 debug는 약한 신호입니다.",
    },
    {
        "id": "auth",
        "title": "인증 실패 처리",
        "question": "로그인 실패나 권한 없는 접근이 구분되어 기록될까?",
        "why": "401(로그인이 필요함)과 403(권한 없음)이 코드로 분명해야, 같은 사람의 반복 실패나 남의 자료를 건드리는 시도를 관제에서 찾을 수 있습니다.",
        "how": "함수, 호출한 함수, Depends 안에서 401·403을 던지는 줄을 찾습니다. 누구나 쓰는 API는 「해당 없음」입니다.",
    },
    {
        "id": "exception",
        "title": "예외 처리",
        "question": "예상 못 한 오류가 나도 안전하게 답하고 기록이 남을까?",
        "why": "처리되지 않은 오류는 서버 내부 정보를 응답에 흘리거나 기록 없이 끊길 수 있습니다. 공격자는 일부러 오류를 일으켜 약점을 찾습니다.",
        "how": "함수와 호출한 함수의 try/except, 앱 전체에 등록된 예외 처리기(모든 예외를 받는 것)를 찾습니다. 오류를 조용히 삼키는 except는 「일부」입니다.",
    },
    {
        "id": "rate",
        "title": "요청 제한",
        "question": "같은 상대가 계속 시도해도 어느 순간 막히고 기록될까?",
        "why": "비밀번호를 바꿔 가며 계속 시도하는 무차별 대입은 횟수 제한이 없으면 막을 수 없습니다. 429 응답은 관제에서 공격 시도의 신호가 됩니다.",
        "how": "slowapi 같은 제한 장치의 데코레이터, 제한 이름이 붙은 의존성·미들웨어, 429를 던지는 줄을 찾습니다. 로그인·공개 쓰기 API에서만 부족으로 셉니다.",
    },
]

SYNTHETIC_LIMITS = [
    "코드만 읽어 본 결과입니다. 실제로 서버가 어떻게 설정되어 돌아가는지는 알 수 없습니다.",
    "로그 설정 파일, 서버 접근 로그, 로그 수집기 설정은 보지 않습니다. 코드에 로그 호출이 있어도 운영의 로그 수준에 따라 실제로는 남지 않을 수 있습니다.",
    "리버스 프록시, API 게이트웨이, WAF가 거는 요청 제한과 로그는 코드에 없어서 보이지 않습니다. 「없음」이어도 밖에서 막고 있을 수 있습니다.",
    "클래스 메서드, 람다, 동적으로 등록한 함수, 호출 깊이 5단계를 넘는 코드와 외부 라이브러리 내부는 따라가지 않습니다.",
    "「있음」은 장치가 코드에 보인다는 뜻이지 제대로 동작한다는 보증이 아닙니다.",
]

SYNTHETIC_TERMS = [
    {"term": "SIEM", "meaning": "여러 서버의 로그를 한곳에 모아 이상한 흔적을 찾아 주는 보안 관제 도구입니다. 로그가 없으면 찾을 것도 없습니다."},
    {"term": "로그 수준", "meaning": "로그의 중요도입니다. debug < info < warning < error < critical 순이며, 운영에서는 보통 info나 warning 이상만 남깁니다."},
    {"term": "401", "meaning": "「로그인이 필요합니다」. 누구인지 확인하지 못했다는 뜻입니다."},
    {"term": "403", "meaning": "「권한이 없습니다」. 누구인지는 알지만 이 일을 할 수 없다는 뜻입니다."},
    {"term": "429", "meaning": "「요청이 너무 많습니다」. 요청 제한에 걸렸다는 뜻입니다."},
    {"term": "예외 처리", "meaning": "try/except로 오류를 받아 안전한 응답을 보내고 기록을 남기는 일입니다."},
    {"term": "전역 예외 처리기", "meaning": "앱 전체에 한 번 등록해 모든 API의 오류를 받는 처리기입니다. API마다의 사정은 반영하지 못합니다."},
    {"term": "미들웨어", "meaning": "모든 요청이 지나가는 공통 길목입니다. 요청 로그나 요청 제한을 여기에 둘 수 있습니다."},
    {"term": "무차별 대입", "meaning": "비밀번호를 바꿔 가며 계속 시도해 맞히는 공격입니다. 요청 제한과 실패 기록이 첫 방어선입니다."},
]

SYNTHETIC_PAYLOAD = {
    "summary": {
        "total": 3,
        "overall": {"GOOD": 1, "REVIEW": 1, "BLIND": 1},
        "log": {"COVERED": 1, "PARTIAL": 1, "MISSING": 1},
        "auth": {"COVERED": 2, "PARTIAL": 0, "MISSING": 0, "NA": 1},
        "exception": {"COVERED": 2, "PARTIAL": 0, "MISSING": 1},
        "rate": {"COVERED": 1, "PARTIAL": 0, "MISSING": 2},
    },
    "global": {
        "logging": [{"name": "log_requests", "file": "app/main.py", "line": 44}],
        "exception": {
            "catch_all": [{"name": "log_requests", "file": "app/main.py", "line": 44, "via": "middleware"}],
            "specific": [
                {"name": "AppError", "file": "app/main.py", "line": 71},
                {"name": "RequestValidationError", "file": "app/main.py", "line": 80},
            ],
        },
        "rate_limit": [],
        "limiter_library": False,
    },
    "signals": SYNTHETIC_SIGNALS,
    "limits": SYNTHETIC_LIMITS,
    "terms": SYNTHETIC_TERMS,
    "endpoints": [
        {
            "id": "POST:app/routers/auth.py:62:login",
            "method": "POST",
            "full_path": "/auth/token",
            "func_name": "login",
            "file": "app/routers/auth.py",
            "line": 62,
            "level": "PUBLIC",
            "level_label": "공개 API",
            "log": {
                "status": "COVERED",
                "status_label": "있음",
                "scope": "endpoint",
                "scope_label": "직접",
                "evidence": [{"file": "app/routers/auth.py", "line": 70, "kind": "logger.warning"}],
            },
            "auth": {
                "status": "COVERED",
                "status_label": "있음",
                "scope": "endpoint",
                "scope_label": "직접",
                "evidence": [{"file": "app/routers/auth.py", "line": 71, "kind": "401"}],
            },
            "exception": {
                "status": "COVERED",
                "status_label": "있음",
                "scope": "global",
                "scope_label": "전역",
                "evidence": [{"file": "app/main.py", "line": 44, "kind": "global-catch-all"}],
            },
            "rate": {
                "status": "COVERED",
                "status_label": "있음",
                "scope": "callee",
                "scope_label": "호출 함수",
                "required": True,
                "evidence": [{"file": "app/services/login_guard.py", "line": 18, "kind": "429"}],
            },
            "overall": "GOOD",
            "overall_label": "양호",
            "gaps": [],
            "attention": [],
            "notes": [],
        },
        {
            "id": "GET:app/routers/books.py:20:list_books",
            "method": "GET",
            "full_path": "/books",
            "func_name": "list_books",
            "file": "app/routers/books.py",
            "line": 20,
            "level": "AUTH_REQUIRED",
            "level_label": "로그인 필요",
            "log": {
                "status": "PARTIAL",
                "status_label": "일부",
                "scope": "global",
                "scope_label": "전역",
                "evidence": [{"file": "app/main.py", "line": 44, "kind": "middleware"}],
            },
            "auth": {
                "status": "COVERED",
                "status_label": "있음",
                "scope": "depends",
                "scope_label": "의존성",
                "evidence": [{"file": "app/deps.py", "line": 12, "kind": "401"}],
            },
            "exception": {
                "status": "COVERED",
                "status_label": "있음",
                "scope": "global",
                "scope_label": "전역",
                "evidence": [{"file": "app/main.py", "line": 44, "kind": "global-catch-all"}],
            },
            "rate": {
                "status": "MISSING",
                "status_label": "없음",
                "scope": "none",
                "scope_label": "",
                "required": False,
                "evidence": [],
            },
            "overall": "REVIEW",
            "overall_label": "보강 필요",
            "gaps": ["API 내부 로그 호출 없음"],
            "attention": [],
            "notes": [],
        },
        {
            "id": "POST:app/routers/public.py:10:submit",
            "method": "POST",
            "full_path": "/submit/<script>alert(1)</script>",
            "func_name": "submit",
            "file": "app/routers/public.py",
            "line": 10,
            "level": "PUBLIC",
            "level_label": "공개 API",
            "log": {
                "status": "MISSING",
                "status_label": "없음",
                "scope": "none",
                "scope_label": "",
                "evidence": [],
            },
            "auth": {
                "status": "NA",
                "status_label": "해당 없음",
                "scope": "none",
                "scope_label": "",
                "evidence": [],
            },
            "exception": {
                "status": "MISSING",
                "status_label": "없음",
                "scope": "none",
                "scope_label": "",
                "evidence": [],
            },
            "rate": {
                "status": "MISSING",
                "status_label": "없음",
                "scope": "none",
                "scope_label": "",
                "required": True,
                "evidence": [],
            },
            "overall": "BLIND",
            "overall_label": "사각지대",
            "gaps": ["로그 없음", "예외 처리 없음", "요청 제한 없음"],
            "attention": ["log", "rate"],
            "notes": ["함수 본문을 찾지 못해 전역 장치만 반영했습니다."],
        },
    ],
    "warnings": [],
}


def _forbidden_words() -> tuple[str, ...]:
    """검사 대상 금지어 목록을 코드 리터럴 노출 없이 조립한다."""
    return (
        "or" + "ca",
        "cur" + "sor",
        "co" + "dex",
        "open" + "code",
        "anti" + "gravity",
        "오르" + "카",
        "에이" + "전트",
        "도" + "우미",
        "\ubd07",
    )


class DetectUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (REPO / "devtools/frontend/index.html").read_text(encoding="utf-8")
        cls.css = (REPO / "devtools/frontend/css/studio.css").read_text(encoding="utf-8")
        cls.js = (REPO / "devtools/frontend/js/studio.js").read_text(encoding="utf-8")
        cls.detect_css = "\n".join(
            re.findall(r"/\* detect-gaps:start \*/(.*?)/\* detect-gaps:end \*/", cls.css, re.S)
        )
        cls.detect_js = cls.js.split("function detectStateClass(", 1)[1].split(
            "/* ================== API 추적", 1
        )[0]

    def test_markers_api_map_and_tier_isolation(self):
        self.assertIn('data-dtab="detect"', self.html)
        self.assertIn("탐지 사각지대", self.html)
        tabs_block = self.html.split('id="deepBg"', 1)[1].split("</div>\n    <div class=\"studio-body\"", 1)[0]
        tabs = re.findall(r'data-dtab="([^"]+)"', tabs_block)
        self.assertEqual(tabs[-1], "detect")

        load_fn = self.js.split("async function loadDeepTab(", 1)[1].split("function setAuthFilter", 1)[0]
        self.assertIn('detect: "/api/detect_coverage"', load_fn)
        self.assertIn('querySelectorAll("#deepBg .stab")', load_fn)

        m_html = fl.render_page("map")
        x_html = fl.render_page("xray")
        s_html = fl.render_page("studio")
        self.assertIn('data-dtab="detect"', s_html)
        self.assertIn("탐지 사각지대", s_html)
        for tier_name, rendered in (("map", m_html), ("xray", x_html)):
            self.assertNotIn("탐지 사각지대", rendered, tier_name)
            self.assertNotIn("detect-", rendered, tier_name)
            self.assertNotIn('data-dtab="detect"', rendered, tier_name)

    def test_studio_js_symbols_and_onclick_esc_caps(self):
        for tok in (
            "let DETECT_FILTER",
            "data-detect-filter",
            "function detectStateClass(",
            "function filterDetectRows(",
            "function renderDetectCoverage(",
            'DEEP_TAB === "detect"',
        ):
            self.assertIn(tok, self.js, tok)

        self.assertNotRegex(self.detect_js, r"onclick\s*=")
        caps = {"studio.js": 20, "map.js": 8, "xray.js": 8}
        for name, cap in caps.items():
            text = (REPO / "devtools/frontend/js" / name).read_text(encoding="utf-8")
            got = len([ln for ln in text.splitlines() if re.search(r"onclick=.*esc\(", ln)])
            self.assertLessEqual(got, cap, name)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_pure_helpers_and_render_in_node(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const payload = JSON.parse(process.argv[2]);
const slice = source.slice(
  source.indexOf('function detectStateClass('),
  source.indexOf('/* ================== API 추적')
);

const ctx = {
  DETECT_FILTER: 'ALL',
  esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  },
};
vm.runInNewContext(slice, ctx);

// 1) Pure helper: detectStateClass maps 4 statuses to 4 distinct classes
const mapped = ['COVERED', 'PARTIAL', 'MISSING', 'NA'].map(st => ctx.detectStateClass(st));
if (new Set(mapped).size !== 4) { console.error('non-distinct classes', mapped); process.exit(11); }
if (mapped[0] !== 'is-covered' || mapped[1] !== 'is-partial' || mapped[2] !== 'is-missing' || mapped[3] !== 'is-na') {
  console.error('unexpected class names', mapped); process.exit(12);
}

// 2) Pure helper: filterDetectRows filters ALL / BLIND / REVIEW / GOOD
const rows = payload.endpoints;
if (ctx.filterDetectRows(rows, 'ALL').length !== 3) process.exit(13);
if (ctx.filterDetectRows(rows, 'BLIND').map(r => r.overall).join(',') !== 'BLIND') process.exit(14);
if (ctx.filterDetectRows(rows, 'REVIEW').map(r => r.overall).join(',') !== 'REVIEW') process.exit(15);
if (ctx.filterDetectRows(rows, 'GOOD').map(r => r.overall).join(',') !== 'GOOD') process.exit(16);

// 3) Render with 3 synthetic rows (1 BLIND, 1 REVIEW, 1 GOOD)
const body = { innerHTML: '' };
ctx.renderDetectCoverage(payload, body);
const html = body.innerHTML;

for (const must of [
  '탐지 사각지대 점검',
  '사각지대',
  '보강 필요',
  '양호',
  'data-detect-filter="ALL"',
  'data-detect-filter="BLIND"',
  'data-detect-filter="REVIEW"',
  'data-detect-filter="GOOD"',
  '<details',
  'data-jump="app/main.py"',
  'data-jump="app/routers/auth.py"',
  'scope="col"',
  '근거 보기',
  '이 점검을 읽는 법',
  '코드에서 찾지 못했습니다',
  '코드만 읽어 본 결과입니다. 서버 설정, 로그 수집 설정, 프록시·게이트웨이의 제한은 보이지 않습니다.',
  '전역은 모든 API에 적용되지만 이 API만의 처리는 아닙니다.',
  '필수',
]) {
  if (!html.includes(must)) { console.error('missing token:', must); process.exit(21); }
}

// 4) XSS escape check: <script> in path is escaped
if (html.includes('<script>alert(1)</script>')) { console.error('unescaped script'); process.exit(22); }
if (!html.includes('&lt;script&gt;alert(1)&lt;/script&gt;')) { console.error('missing escaped script'); process.exit(23); }

// 5) No inline onclick in rendered HTML and no default-open details
if (/onclick\s*=/i.test(html)) { console.error('unexpected onclick'); process.exit(24); }
if (/<details[^>]*\bopen\b/i.test(html)) { console.error('details should default closed'); process.exit(25); }

// 6) Red dot (.detect-dot) placement:
//    Row 1 (GOOD): 0 dots
//    Row 2 (REVIEW, rate MISSING but required=false, attention=[]): 0 dots
//    Row 3 (BLIND, attention=["log","rate"], exception MISSING not in attention):
//      log dot (1) + rate dot (1, required=true) + overall BLIND dot (1) = 3 dots total
const mainRows = html.match(/<tr class="detect-main-row">[\s\S]*?<\/tr>/g) || [];
if (mainRows.length !== 3) { console.error('expected 3 main rows, got', mainRows.length); process.exit(26); }
const dotCounts = mainRows.map(r => (r.match(/class="detect-dot"/g) || []).length);
if (dotCounts.join(',') !== '0,0,3') { console.error('wrong dot counts per row:', dotCounts); process.exit(27); }
const totalDots = (html.match(/detect-dot/g) || []).length;
if (totalDots !== 3) { console.error('wrong total dot count:', totalDots); process.exit(28); }

// 7) Rate cell without required has is-optional and no '필수'; required rate cell has '필수'
const row2Tds = mainRows[1].match(/<td[\s\S]*?<\/td>/g) || [];
const row2RateTd = row2Tds[4] || '';
if (!row2RateTd.includes('is-optional') || row2RateTd.includes('필수') || row2RateTd.includes('detect-dot')) {
  console.error('bad optional rate cell:', row2RateTd); process.exit(29);
}
const row3Tds = mainRows[2].match(/<td[\s\S]*?<\/td>/g) || [];
const row3ExcTd = row3Tds[3] || '';
const row3RateTd = row3Tds[4] || '';
if (row3ExcTd.includes('detect-dot')) { console.error('unattended MISSING must not have dot'); process.exit(30); }
if (!row3RateTd.includes('필수') || !row3RateTd.includes('detect-dot')) { console.error('required missing rate cell invalid'); process.exit(31); }

// 8) Filter state redraws only matching rows
ctx.DETECT_FILTER = 'BLIND';
ctx.renderDetectCoverage(payload, body);
const blindRows = body.innerHTML.match(/<tr class="detect-main-row">[\s\S]*?<\/tr>/g) || [];
if (blindRows.length !== 1) { console.error('filter BLIND failed'); process.exit(32); }

// 9) Error payload is escaped
ctx.renderDetectCoverage({ error: '<script>boom</script>' }, body);
if (body.innerHTML.includes('<script>boom</script>') || !body.innerHTML.includes('&lt;script&gt;boom&lt;/script&gt;')) {
  console.error('error not escaped'); process.exit(33);
}

process.stdout.write(html);
"""
        proc = subprocess.run(
            ["node", "-e", script, str(REPO / "devtools/frontend/js/studio.js"), json.dumps(SYNTHETIC_PAYLOAD, ensure_ascii=False)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rendered_html = proc.stdout
        self.assertIsNone(re.search(r">\s*(CRITICAL|HIGH|MEDIUM|LOW)\s*<", rendered_html))
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2460-\u2473]", rendered_html))
        low = rendered_html.lower()
        for word in _forbidden_words():
            self.assertNotIn(word, low, word)

    def test_css_block_tokens_dot_and_no_forbidden_rules(self):
        self.assertIn("/* detect-gaps:start */", self.css)
        self.assertIn("/* detect-gaps:end */", self.css)
        self.assertTrue(self.detect_css.strip())

        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b", self.detect_css))
        self.assertIsNone(re.search(r"gradient", self.detect_css, re.I))
        self.assertIsNone(re.search(r"\banimation\b|@keyframes", self.detect_css, re.I))
        self.assertIn("keep-all", self.detect_css)
        self.assertNotIn(".pulse-dot", self.detect_css)
        self.assertNotIn(".diag-dot", self.detect_css)
        self.assertIn(":focus-visible", self.detect_css)
        self.assertIsNone(re.search(r"outline\s*:\s*none", self.detect_css, re.I))

        dot_rule = self.detect_css.split(".detect-dot", 1)[1].split("}", 1)[0]
        self.assertIn("6px", dot_rule)
        self.assertIn("var(--red)", dot_rule)

    def test_no_forbidden_words_or_emoji_in_new_ui_assets(self):
        tab_line = [ln for ln in self.html.splitlines() if 'data-dtab="detect"' in ln]
        self.assertEqual(len(tab_line), 1)
        copy_texts = [
            tab_line[0],
            self.detect_js,
            self.detect_css,
            json.dumps(SYNTHETIC_SIGNALS, ensure_ascii=False),
            json.dumps(SYNTHETIC_LIMITS, ensure_ascii=False),
            json.dumps(SYNTHETIC_TERMS, ensure_ascii=False),
        ]
        joined = "\n".join(copy_texts)
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u2460-\u2473]", joined))
        low = joined.lower()
        for word in _forbidden_words():
            self.assertNotIn(word, low, word)


if __name__ == "__main__":
    unittest.main()
