"""함수 해부실 코드 강의(참조 추적) 엔진·다중 파일 연동·화면·패리티 테스트."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEVTOOLS = ROOT / "devtools"
TESTS_DIR = ROOT / "tests"
SAMPLE = ROOT / "samples" / "mini-library"
for p in (str(DEVTOOLS), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import codemap_xray  # noqa: E402
import frontend_loader as fl  # noqa: E402
import run_studio  # noqa: E402
from studio_servers import HAS_FASTAPI, SKIP_FASTAPI, build_fastapi_server  # noqa: E402


class XrayLectureEngineTests(unittest.TestCase):
    def test_single_file_step_in_refs_chain_and_memory_read_write(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "main.py").write_text(
                "from typing import Annotated\n"
                "from fastapi import FastAPI, Depends, Query\n"
                "from pydantic import BaseModel, Field\n\n"
                "app = FastAPI()\n\n"
                "class Pagination:\n"
                "    def __init__(self, skip: int = Query(default=0), limit: int = Query(default=20)):\n"
                "        self.skip = skip\n"
                "        self.limit = limit\n\n"
                "PageDep = Annotated[Pagination, Depends()]\n\n"
                "def get_db():\n"
                "    db = 'conn'\n"
                "    try:\n"
                "        yield db\n"
                "    finally:\n"
                "        pass\n\n"
                "@app.get('/items')\n"
                "def list_items(page: PageDep, db = Depends(get_db)):\n"
                "    result = [page.skip, page.limit, db]\n"
                "    return result\n",
                encoding="utf-8",
            )
            data = codemap_xray.dissect_function(proj, "main.py", "list_items", 22)
            # 기존 하위 호환 키 유지
            for key in ("meta", "source_lines", "flowchart", "simulation", "oneliners", "sql_translations", "call_relay", "lecture"):
                self.assertIn(key, data)

            lec = data["lecture"]
            self.assertEqual(lec["file"], "main.py")
            self.assertEqual(len(lec["lines"]), 24)
            steps = lec["steps"]
            stages = [s["stage"] for s in steps]
            self.assertEqual(stages[0], "REQUEST")
            self.assertEqual(stages[-1], "RESPONSE")
            self.assertIn("GATE", stages)
            self.assertIn("FUNC", stages)

            # 같은 파일 내 별칭/클래스/Depends 함수는 해당 정의 줄로 Step-In
            gate_lines = [s["line"] for s in steps if s["stage"] == "GATE"]
            self.assertIn(12, gate_lines)  # PageDep 정의 줄
            self.assertIn(9, gate_lines)   # Pagination.__init__ 대입 줄
            self.assertIn(17, gate_lines)  # get_db() yield 줄

            # 본문 대입 줄에서 page/db READ, result WRITE 확인
            assign_step = next(s for s in steps if s["line"] == 23 and s["stage"] == "FUNC")
            mem_acc = {m["var_key"]: m["access"] for m in assign_step["memory"]}
            self.assertEqual(mem_acc["page"], "read")
            self.assertEqual(mem_acc["db"], "read")
            self.assertEqual(mem_acc["result"], "write")
            self.assertTrue(any("page.skip" in r["name"] for r in assign_step["refs"]))
            self.assertTrue(assign_step["chain"])

    def test_multifile_basemodel_inheritance_and_annotated_depends_without_direct_import(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td)
            (proj / "app").mkdir()
            (proj / "app" / "__init__.py").write_text("", encoding="utf-8")
            (proj / "app" / "routers").mkdir()
            (proj / "app" / "routers" / "__init__.py").write_text("", encoding="utf-8")

            # 대상 코드는 절대 import/실행되지 않아야 함 (최상위 raise 포함)
            (proj / "app" / "database.py").write_text(
                "raise RuntimeError('must not execute')\n\n"
                "def get_db():\n"
                "    db = object()\n"
                "    try:\n"
                "        yield db\n"
                "    finally:\n"
                "        pass\n",
                encoding="utf-8",
            )
            (proj / "app" / "schemas.py").write_text(
                "from pydantic import BaseModel, Field\n\n"
                "class BookBase(BaseModel):\n"
                "    title: str\n"
                "    pages: int = Field(default=320)\n\n"
                "class BookCreate(BookBase):\n"
                "    isbn: str\n",
                encoding="utf-8",
            )
            (proj / "app" / "dependencies.py").write_text(
                "from typing import Annotated\n"
                "from fastapi import Depends, Query\n"
                "from .database import get_db\n\n"
                "class Pagination:\n"
                "    def __init__(self, skip: int = Query(0), limit: int = Query(default=25)):\n"
                "        self.skip = skip\n"
                "        self.limit = limit\n\n"
                "SessionDep = Annotated[object, Depends(get_db)]\n"
                "PageDep = Annotated[Pagination, Depends()]\n",
                encoding="utf-8",
            )
            (proj / "app" / "routers" / "books.py").write_text(
                "from fastapi import APIRouter\n"
                "from ..schemas import BookCreate\n"
                "from ..dependencies import SessionDep, PageDep\n\n"
                "router = APIRouter(prefix='/books')\n\n"
                "@router.post('')\n"
                "def create_book(payload: BookCreate, db: SessionDep, page: PageDep):\n"
                "    summary = f'{payload.title}:{payload.pages}:{page.limit}'\n"
                "    return {'summary': summary, 'db': db}\n",
                encoding="utf-8",
            )

            data = codemap_xray.dissect_function(proj, "app/routers/books.py", "create_book", 8)
            steps = data["lecture"]["steps"]

            # 1) 외부 BaseModel (부모 상속 필드 포함) + 현재 파일 import 줄(2줄)로 def_line 연결
            schema_step = next(s for s in steps if "BookCreate" in s["stage_label"])
            self.assertEqual(schema_step["line"], 8)
            schema_ref = next(r for r in schema_step["refs"] if r["name"] == "BookCreate")
            self.assertEqual(schema_ref["def_line"], 2)
            self.assertEqual(schema_ref["file"], "app/schemas.py")
            self.assertEqual(schema_ref["file_line"], 7)
            payload_mem = next(m for m in schema_step["memory"] if m["var_key"] == "payload")
            self.assertIn("app/schemas.py:7", payload_mem["origin"])
            field_map = {f["k"]: f["v"] for f in payload_mem["fields"]}
            self.assertEqual(set(field_map.keys()), {"title", "pages", "isbn"})
            self.assertEqual(field_map["pages"], "320")

            # 2) 외부 Annotated 별칭(SessionDep) → 라우터에 get_db 직접 import 없어도 app/database.py:3 + yield 추적
            db_step = next(s for s in steps if "get_db()" in s["stage_label"])
            db_ref = next(r for r in db_step["refs"] if r["name"] == "get_db")
            self.assertEqual(db_ref["def_line"], 3)  # 라우터의 SessionDep import 줄
            self.assertEqual(db_ref["file"], "app/database.py")
            self.assertEqual(db_ref["file_line"], 3)
            db_mem = next(m for m in db_step["memory"] if m["var_key"] == "db")
            self.assertIn("app/database.py:3", db_mem["origin"])
            self.assertIn("yield", db_mem["origin"])

            # 3) 외부 Annotated 클래스 별칭(PageDep) → Pagination.__init__ 파라미터 + 기본값 추적
            page_step = next(s for s in steps if "Pagination.__init__" in s["stage_label"])
            page_ref = next(r for r in page_step["refs"] if r["name"] == "Pagination")
            self.assertEqual(page_ref["def_line"], 3)  # 라우터의 PageDep import 줄
            self.assertEqual(page_ref["file"], "app/dependencies.py")
            self.assertEqual(page_ref["file_line"], 5)
            page_mem = next(m for m in page_step["memory"] if m["var_key"] == "page")
            page_fields = {f["k"]: f["v"] for f in page_mem["fields"]}
            self.assertEqual(page_fields, {"skip": "0", "limit": "25"})

    def test_mini_library_multifile_router_create_book(self):
        data = codemap_xray.dissect_function(SAMPLE, "app/routers/books.py", "create_book", 21)
        lec = data["lecture"]
        self.assertEqual(lec["file"], "app/routers/books.py")
        steps = lec["steps"]
        schema_step = next(s for s in steps if "BookCreate" in s["stage_label"])
        schema_ref = next(r for r in schema_step["refs"] if r["name"] == "BookCreate")
        self.assertEqual(schema_ref["def_line"], 5)
        self.assertEqual(schema_ref["file"], "app/schemas/book.py")
        self.assertEqual(schema_ref["file_line"], 4)

        dep_step = next(s for s in steps if "get_db()" in s["stage_label"])
        dep_ref = next(r for r in dep_step["refs"] if r["name"] == "get_db")
        self.assertEqual(dep_ref["def_line"], 4)
        self.assertEqual(dep_ref["file"], "app/database.py")
        self.assertEqual(dep_ref["file_line"], 16)

    def test_blocks_path_outside_root(self):
        with self.assertRaises(ValueError):
            codemap_xray.dissect_function(SAMPLE, "../vuln-demo/main.py", "", 0)


class XrayLectureFrontendTests(unittest.TestCase):
    def test_xray_modal_has_exact_four_tabs_with_lecture_default(self):
        html = fl.render_page("studio")
        tabs = re.findall(r'<button class="xtab([^"]*)" data-xtab="([^"]+)"[^>]*>([^<]+)</button>', html)
        self.assertEqual(
            [(name, label) for _, name, label in tabs],
            [
                ("lecture", "코드 강의 (참조 추적)"),
                ("oneliner", "한 줄씩 읽기"),
                ("sql", "DB 질문으로 번역"),
                ("relay", "이 함수가 부르는 함수"),
            ],
        )
        self.assertIn("active", tabs[0][0])
        for old in ("실행 순서", "값이 바뀌는 과정"):
            self.assertNotIn(old, html)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_lecture_render_xss_reduced_motion_and_timer_cleanup(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('/* ================== 함수 해부실 ==================');
const slice = source.slice(start);

function makeEl(id = '') {
  const classes = new Set();
  return {
    id, innerHTML: '', textContent: '', dataset: {}, options: [], value: '',
    classList: {
      add(...cs) { cs.forEach(c => classes.add(c)); },
      remove(...cs) { cs.forEach(c => classes.delete(c)); },
      toggle(c, f) { if (f === undefined) { classes.has(c) ? classes.delete(c) : classes.add(c); } else if (f) classes.add(c); else classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    addEventListener() {},
    querySelectorAll() { return []; },
    getBoundingClientRect() { return { top: id === 'XL5' ? 100 : id === 'XL21' ? 420 : 0, height: 20 }; },
    scrollIntoView() {},
  };
}

const els = {
  xrayBg: makeEl('xrayBg'),
  xrayBody: makeEl('xrayBody'),
  xrayTitle: makeEl('xrayTitle'),
  xrayFuncSelect: makeEl('xrayFuncSelect'),
  xrayCodeView: makeEl('xrayCodeView'),
  xrayBoardPane: makeEl('xrayBoardPane'),
  xrayRefSvg: makeEl('xrayRefSvg'),
  xrayCodeInner: makeEl('xrayCodeInner'),
  XL5: makeEl('XL5'),
  XL21: makeEl('XL21'),
  XLT5: makeEl('XLT5'),
  XLT21: makeEl('XLT21'),
};

let reduced = false;
let cleared = 0;
const ctx = {
  document: {
    getElementById(id) { return els[id] || null; },
    querySelectorAll() { return []; },
    addEventListener() {},
  },
  window: {
    matchMedia() { return { matches: reduced }; },
    addEventListener() {},
  },
  MutationObserver: class { observe() {} },
  esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); },
  setInterval() { return 42; },
  clearInterval() { cleared++; },
  jumpCode() {},
  SELECTED_FILE: null,
  DATA: null,
};
vm.runInNewContext(slice + `
XRAY_DATA = {
  meta: { file: 'app/routers/books.py', name: 'create_book', line: 21, is_async: false },
  oneliners: [], sql_translations: [], call_relay: [],
  lecture: {
    file: 'app/routers/books.py',
    lines: ['from app.schemas import <img src=x onerror=alert(1)>'],
    steps: [
      {
        step_no: 1, stage: 'GATE', stage_label: '2. <script>x</script>', line: 21,
        call_stack: ['create_book() 준비 중'],
        lecture_title: '<b>title</b>',
        lecture_script: '<img src=x onerror=alert(1)>',
        refs: [{ name: 'BookCreate', def_line: 5, kind: 'Pydantic 스키마', label: '설계도', file: 'app/schemas.py', file_line: 4 }],
        chain: [{ role: '스키마 검증', name: 'BookCreate', line: 5, detail: '검사', file: 'app/schemas.py', file_line: 4 }],
        memory: [{ name: 'payload', var_key: 'payload', type: 'BookCreate', def_line: 21, origin: 'app/schemas.py:4', fields: [{ k: 'title', v: '<svg/onload=1>' }], access: 'write' }],
      },
      {
        step_no: 2, stage: 'RESPONSE', stage_label: '5. 반환', line: 21,
        call_stack: ['create_book()'], lecture_title: '끝', lecture_script: '완료',
        refs: [], chain: [], memory: [],
      },
    ],
  },
};
renderXrayTab();
`, ctx);

// 1) XSS 이스케이프 확인
const combined = els.xrayBody.innerHTML + els.xrayBoardPane.innerHTML;
if (combined.includes('<img src=x') || combined.includes('<script>x</script>') || combined.includes('<svg/onload=1>')) process.exit(11);
if (!combined.includes('&lt;img src=x onerror=alert(1)&gt;') || !combined.includes('app/schemas.py:4')) process.exit(12);

// 2) 일반 모드에서는 animateMotion 포함
if (!els.xrayRefSvg.innerHTML.includes('<animateMotion') || !els.xrayRefSvg.innerHTML.includes('marker-end="url(#xrayRefArr)"')) process.exit(13);

// 3) prefers-reduced-motion: reduce 에서는 animateMotion 제거 + 정적 점선 화살표 유지
reduced = true;
ctx.drawXrayRefArrows();
if (els.xrayRefSvg.innerHTML.includes('<animateMotion') || !els.xrayRefSvg.innerHTML.includes('stroke-dasharray="4 3"')) process.exit(14);

// 4) 자동 재생 타이머가 탭 전환/모달 닫기 시 정리되는지 확인
ctx.toggleXrayLecture();
ctx.setXrayTab('oneliner');
if (cleared !== 1) process.exit(15);
ctx.setXrayTab('lecture');
ctx.toggleXrayLecture();
ctx.closeXray();
if (cleared !== 2) process.exit(16);
"""
        proc = subprocess.run(["node", "-e", script, str(ROOT / "devtools/frontend/js/xray.js")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    @unittest.skipUnless(HAS_FASTAPI, SKIP_FASTAPI)
    def test_xray_lecture_parity_between_fastapi_and_legacy(self):
        legacy = run_studio.build_legacy_server(SAMPLE, 0)
        threading.Thread(target=legacy.serve_forever, daemon=True).start()
        fast = build_fastapi_server(SAMPLE, 0)
        try:
            url_path = "/api/xray?path=app/routers/books.py&func=create_book&line=21"
            with urllib.request.urlopen(f"http://127.0.0.1:{legacy.server_address[1]}{url_path}", timeout=15) as r1:
                body_legacy = json.loads(r1.read())
            with urllib.request.urlopen(f"http://127.0.0.1:{fast.server_address[1]}{url_path}", timeout=15) as r2:
                body_fast = json.loads(r2.read())
            self.assertEqual(body_legacy, body_fast)
            self.assertIn("lecture", body_fast)
            self.assertGreaterEqual(len(body_fast["lecture"]["steps"]), 5)
        finally:
            legacy.shutdown()
            legacy.server_close()
            fast.shutdown()


if __name__ == "__main__":
    unittest.main()
