"""지도 연결선 종류와 범례가 강조·제외·저장 후에도 일치하는지 검증합니다."""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import threading
import unittest
from urllib.request import urlopen

from studio_servers import REPO, server_builders
import codemap
import exclude_filter
from frontend_loader import load_frontend, render_page

SAMPLE = REPO / "samples/mini-library"
LABELS = {
    "router": "라우터 연결·참조", "schema": "스키마 검증", "model": "DB 모델 사용",
    "service": "로직 호출", "db": "DB 세션 연결", "fk": "외래 키(FK)", "import": "일반 import",
}


def block(path):
    return load_frontend(path).split("/* edge-types:start */")[1].split("/* edge-types:end */")[0]


JS = block("js/studio.js")
CSS = block("css/studio.css")
RULES = [(selectors.strip().split(",\n"), body.strip())
         for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", CSS)]
MAP = load_frontend("js/map.js")
FUNCTIONS = "\n".join(re.search(r"^function " + name + r"\(.*?^}", MAP, re.M | re.S).group()
                      for name in ("esc", "visibleFiles", "makeCurvePath", "renderSvgEdges",
                                   "drawLaneEdges", "drawCanvasEdges"))
FUNCTIONS += "\n" + re.search(r"^function keyPrefix\(.*$", MAP, re.M).group()

DOM = r"""
const assert = require("node:assert/strict");
const types = Object.keys(labels);
const defaults = Object.fromEntries(types.map(t => [t, t !== "import"]));
let DATA = {root_path:"/a", lanes:[{id:1}], files:["a","b","c"].map(path => ({path, lane:1})),
            edges:[{from:"a", to:"b", type:"import"}, {from:"b", to:"c", type:"router"}]};
let MODE = "lane", SELECTED_FILE, GLOSSARY_HIGHLIGHT, ACTIVE_TRACE;
const TRACE_STEP_IDX = -1, NODE_POS = {canvas:{}};
const trace = {trace:[{file:"a"}, {file:"b"}]};
const saved = new Map(), key = "codemap_v3::/a::edge_types";
const localStorage = {getItem:k => saved.get(k), setItem:(k,v) => saved.set(k,v)};
function element() {
  const attrs = new Map();
  return {hidden:false, setAttribute:(k,v) => attrs.set(k,v), getAttribute:k => attrs.get(k),
          hasAttribute:k => attrs.has(k), removeAttribute:k => attrs.delete(k)};
}
const rect = () => ({left:0, top:0, width:120, height:60});
const cards = () => visibleFiles().map(f => ({dataset:{file:f.path}, getBoundingClientRect:rect}));
let viewport, legend, list, buttons, click, refresh, insertions;
const nodes = {hideEmptyInit:{checked:true}, laneEdges:element(), canvasEdges:element(),
               laneStage:{getBoundingClientRect:rect, querySelectorAll:cards}, subStats:{}, traceDock:{}};
const document = {
  getElementById:id => nodes[id], querySelectorAll:cards,
  createElement:() => ({
    contains:target => target === legend,
    addEventListener:(event, fn) => { assert.equal(event, "click"); click = fn; },
    querySelector:selector => selector === "#edgeTypeLegendList" ? list : null
  })
};
class MutationObserver {
  constructor(fn) { this.fn = fn; }
  observe(target, options) {
    if (target === viewport && options.childList && options.subtree)
      refresh = () => this.fn([{target:nodes.laneStage}]);
  }
}
function init() {
  insertions = 0;
  refresh = null;
  viewport = nodes.mapViewport = element();
  list = {hidden:false, querySelectorAll:s => s === "[data-edge-toggle]" ? buttons : []};
  viewport.insertBefore = (section, before) => {
    assert.equal(before, nodes.traceDock);
    insertions++;
    legend = section;
    buttons = [...section.innerHTML.matchAll(/<button [^>]*data-edge-toggle="([^"]+)"[^>]*>(.*?)<\/button>/gs)]
      .map(([,type,html]) => {
        const fields = {".edge-type-state":{}, ".edge-type-count":{}};
        return {...element(), dataset:{edgeToggle:type}, html, querySelector:s => fields[s]};
      });
  };
  start();
}
const button = type => buttons.find(b => b.dataset.edgeToggle === type);
function press(target, selector = "[data-edge-toggle]") {
  let stopped = false;
  click({target:{closest:s => s === selector ? target : null}, stopPropagation:() => stopped = true});
  assert.ok(stopped);
}
const hidden = t => viewport.getAttribute("data-hide-edge-" + t);
const counts = () => buttons.map(b => b.querySelector(".edge-type-count").textContent);
"""


class EdgeTypeTests(unittest.TestCase):
    def run_js(self, checks):
        if not shutil.which("node"):
            self.skipTest("node 미설치")
        script = "const labels = " + json.dumps(LABELS) + ";\n" + FUNCTIONS + DOM
        script += "\nfunction start() {\n" + JS + "\n}\n" + checks
        result = subprocess.run(["node"], input=script, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_l01_seven_types_and_labels(self):
        tree = ast.parse((REPO / "devtools/codemap.py").read_text(encoding="utf-8"))
        kinds = {ast.literal_eval(n.args[2]) for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "add_edge"}
        self.assertEqual(kinds, set(LABELS))
        self.run_js("""
          DATA.edges = ["라우터 연결","라우터 연결 (/x)","라우터 참조"].map(label =>
            ({from:"a", to:"b", type:"router", label}));
          init();
          assert.deepEqual(buttons.map(b => b.dataset.edgeToggle), types);
          assert.deepEqual(counts(), ["3","0","0","0","0","0","0"]);
        """)

    def test_l02_render_adds_type_to_both_modes(self):
        self.run_js(r"""
          DATA.edges = [...types, '"<&>\''].map(type => ({from:"a", to:"b", type}));
          for (const mode of ["lane","canvas"]) {
            MODE = mode;
            if (mode === "lane") drawLaneEdges(); else drawCanvasEdges();
            const paths = nodes[mode+"Edges"].innerHTML.match(/<path class="edge-line"[^>]*>/g);
            assert.deepEqual(paths.map(p => p.match(/data-edge-type="([^"]*)"/)[1]),
                             [...types, "&quot;&lt;&amp;&gt;&#39;"]);
          }
        """)

    def test_l03_css_colors_and_patterns(self):
        colors = ["accent", "purple", "green", "gold", "orange", "text", "muted"]
        patterns = ["none", "8 4", "2 3", "12 3 2 3", "4 4", "12 3 2 3 2 3", "1 5"]
        for kind, color, pattern in zip(LABELS, colors, patterns, strict=True):
            attr = f'[data-edge-type="{kind}"]'
            selectors, body = next(rule for rule in RULES if "#edgeTypeLegend line" + attr in rule[0])
            for mode in ("lane", "canvas"):
                self.assertIn(f"#mapViewport #{mode}Edges path.edge-line" + attr, selectors)
            self.assertIn(f"stroke: var(--{color});", body)
            self.assertIn(f"stroke-dasharray: {pattern};", body)

    def test_l04_default_state(self):
        self.run_js("""
          init();
          for (const t of types) assert.equal(hidden(t), defaults[t] ? undefined : "1");
          assert.equal(saved.size, 0);
        """)

    def test_l05_toggle_persists_per_project(self):
        self.run_js("""
          const excluded = "codemap_v3::/a::excluded";
          saved.set(excluded, "[]");
          init();
          press(button("router"));
          assert.equal(hidden("router"), "1");
          press(button("import"));
          assert.equal(hidden("import"), undefined);
          assert.deepEqual(JSON.parse(saved.get(key)), {...defaults, router:false, import:true});
          init();
          assert.equal(hidden("router"), "1");
          assert.equal(hidden("import"), undefined);
          DATA.root_path = "/b";
          refresh();
          for (const t of types) assert.equal(hidden(t), defaults[t] ? undefined : "1");
          assert.equal(saved.get(excluded), "[]");
        """)

    def test_l06_invalid_storage(self):
        self.run_js("""
          for (const raw of ["", "{", "[]", "null", '"x"', "1", "true", '{"router":0,"import":"true","fk":null}',
                             '{"db":false,"unknown":true,"constructor":false,"__proto__":{"import":true}}']) {
            saved.set(key, raw);
            init();
            press(button("model"));
            const expected = {...defaults, model:false};
            if (raw.includes('"db"')) expected.db = false;
            assert.deepEqual(JSON.parse(saved.get(key)), expected);
          }
          localStorage.getItem = localStorage.setItem = () => { throw Error("denied"); };
          init();
          for (const t of types) assert.equal(hidden(t), defaults[t] ? undefined : "1");
          press(button("import"));
          refresh();
          assert.equal(hidden("import"), undefined);
        """)

    def test_l07_hidden_edges_stay_hidden_during_highlight(self):
        hidden = {s for selectors, body in RULES if body == "display: none;" for s in selectors}
        for kind in LABELS:
            for mode in ("lane", "canvas"):
                selector = (f'#mapViewport[data-hide-edge-{kind}="1"] #{mode}Edges '
                            f'path.edge-line[data-edge-type="{kind}"]')
                self.assertIn(selector, hidden)
        self.run_js(r"""
          init();
          function check(states) {
            drawLaneEdges();
            const paths = nodes.laneEdges.innerHTML.match(/<path class="edge-line[^>]+>/g);
            assert.deepEqual(paths.map(p => p.match(/class="edge-line (\w+)"/)[1]), states);
            assert.match(paths[0], /data-edge-type="import"/);
            assert.equal(hidden("import"), "1");
          }
          SELECTED_FILE = "a";
          check(["active","dim"]);
          SELECTED_FILE = null;
          GLOSSARY_HIGHLIGHT = {files:new Set(["c"])};
          check(["dim","active"]);
          ACTIVE_TRACE = trace;
          check(["dim","dim"]);
        """)

    def test_l08_trace_erd_frontend_unchanged(self):
        self.run_js("""
          ACTIVE_TRACE = trace;
          drawLaneEdges();
          for (const tag of ['<path [^>]*class="edge-trace"', '<circle [^>]*class="trace-dot"']) {
            const match = nodes.laneEdges.innerHTML.match(new RegExp(tag + '[^>]*>'));
            assert.ok(match);
            assert.doesNotMatch(match[0], /data-edge-type/);
          }
        """)
        self.assertNotRegex(CSS, r"erd-edge|edge-trace|trace-dot|frontend-edge")
        for selectors, _ in RULES:
            for selector in selectors:
                self.assertRegex(selector, r"^(#mapViewport\S* #(lane|canvas)Edges |#edgeTypeLegend\b|#edgeTypeLegendList\b)")

    def test_l09_counts_follow_visible_files_and_exclusions(self):
        project = codemap.scan_project(SAMPLE)
        routers = {f["path"] for f in project["files"] if f["path"].startswith("app/routers/")}
        cases = []
        for removed, expected in [
            (set(), [2, 2, 2, 1, 4, 0, 5]),
            ({"app/config.py"}, [2, 2, 2, 1, 4, 0, 3]),
            (routers, [0, 1, 2, 0, 3, 0, 5]),
        ]:
            data = exclude_filter._filter_map(project, removed)
            cases.append(({k: data[k] for k in ("files", "lanes", "edges")}, expected))
        self.run_js("const cases = " + json.dumps(cases) + ";\n" + """
          init();
          for (const [data, expected] of cases) {
            DATA = data;
            const before = JSON.stringify(DATA);
            refresh();
            assert.equal(hidden("import"), "1");
            assert.deepEqual(counts(), expected.map(String));
            assert.equal(JSON.stringify(DATA), before);
          }
          const file = DATA.files.find(f => !f.is_empty_init);
          DATA.files.push({path:"empty", lane:file.lane, is_empty_init:true});
          DATA.edges.push({from:"empty", to:file.path, type:"fk"});
          const before = JSON.stringify(DATA);
          refresh();
          assert.equal(counts()[types.indexOf("fk")], "0");
          nodes.hideEmptyInit.checked = false;
          refresh();
          assert.equal(counts()[types.indexOf("fk")], "1");
          assert.equal(JSON.stringify(DATA), before);
        """)

    def test_l10_legend_markup_and_mode(self):
        self.run_js("""
          init();
          assert.equal(legend.id, "edgeTypeLegend");
          assert.equal(legend.hidden, false);
          assert.deepEqual(counts(), ["1","0","0","0","0","0","1"]);
          for (const t of types) {
            const b = button(t);
            assert.ok(b.html.includes('<line data-edge-type="' + t + '"'));
            assert.ok(b.html.includes(labels[t]));
            assert.ok(b.html.includes('class="edge-type-count"'));
            assert.ok(b.html.includes('class="edge-type-state"'));
            assert.equal(b.getAttribute("aria-pressed"), String(defaults[t]));
            assert.equal(b.querySelector(".edge-type-state").textContent, defaults[t] ? "켜짐" : "꺼짐");
          }
          press(button("import"));
          assert.equal(button("import").getAttribute("aria-pressed"), "true");
          assert.equal(button("import").querySelector(".edge-type-state").textContent, "켜짐");
          assert.match(legend.innerHTML, /data-edge-legend-collapse="1" aria-expanded="true"/);
          const collapse = element();
          for (const folded of [true,false]) {
            press(collapse, "[data-edge-legend-collapse]");
            assert.equal(list.hidden, folded);
            assert.equal(collapse.getAttribute("aria-expanded"), String(!folded));
            assert.equal(collapse.textContent, folded ? "펼치기" : "접기");
          }
          nodes.laneEdges = element();
          DATA.edges = [];
          drawLaneEdges();
          refresh();
          assert.deepEqual(counts(), Array(7).fill("0"));
          MODE = "erd";
          refresh();
          assert.equal(legend.hidden, true);
          MODE = "canvas";
          refresh();
          assert.equal(legend.hidden, false);
          assert.equal(insertions, 1);
        """)

    def test_l11_frontend_rules(self):
        scripts = re.findall(r'<script src="([^"]+)"', render_page("studio"))
        self.assertEqual(scripts, ["/static/js/map.js", "/static/js/xray.js", "/static/js/studio.js"])
        self.assertNotRegex(JS, r"(?i)\bon\w+\s*=|https?://|\bfetch\b|[\U0001f300-\U0001faff\u2600-\u27bf]")
        self.assertNotRegex(CSS, r"(?i)animation|transition|@keyframes|gradient|#[0-9a-f]{3,8}\b")

    def test_l12_both_servers_same_frontend(self):
        responses = {}
        for name, build in server_builders():
            server = build(SAMPLE, 0)
            self.addCleanup(server.server_close)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            base = f"http://127.0.0.1:{server.server_address[1]}"
            for path in ("/", "/static/js/map.js", "/static/js/studio.js", "/static/css/studio.css"):
                with urlopen(base + path, timeout=10) as response:
                    self.assertEqual(response.status, 200)
                    body = response.read()
                    self.assertTrue(body)
                    self.assertEqual(body, responses.setdefault(path, body), path)
            if name == "fastapi":
                with urlopen(base + "/openapi.json", timeout=10) as response:
                    paths = json.load(response)["paths"]
                    self.assertEqual(sum(map(len, paths.values())), 28)
