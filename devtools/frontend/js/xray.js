// js/xray.js — 파일 트리 사이드바 + 함수 해부실 (map.js의 loadMap/selectFile 등을 확장)
// 전역 함수/변수를 공유합니다. index.html에서 map.js → xray.js → studio.js 순서로 불러와야 합니다.
/* ================== 프로젝트 파일 트리 사이드바 ================== */
let TREE_DATA = null;
let TREE_OPEN = window.innerWidth > 1200;
let COLLAPSED_DIRS = new Set();
let ACTIVE_TREE_PATH = null;

function initTreeState() {
  try {
    const saved = localStorage.getItem("codemap_tree_open");
    if (saved !== null) TREE_OPEN = saved === "1";
  } catch {}
  applyTreeSidebarState(false);
}

function applyTreeSidebarState(redraw = true) {
  const sb = document.getElementById("treeSidebar");
  const btn = document.getElementById("btnTreeToggle");
  if (!sb) return;
  sb.classList.toggle("closed", !TREE_OPEN);
  if (btn) btn.classList.toggle("btn-tree-on", TREE_OPEN);
  try { localStorage.setItem("codemap_tree_open", TREE_OPEN ? "1" : "0"); } catch {}
  if (redraw) setTimeout(() => { if (MODE === "lane") drawLaneEdges(); }, 230);
}

function toggleTreeSidebar(force) {
  TREE_OPEN = (typeof force === "boolean") ? force : !TREE_OPEN;
  applyTreeSidebarState(true);
}

async function loadFileTree() {
  try {
    const res = await fetch("/api/tree");
    TREE_DATA = await res.json();
    const cntEl = document.getElementById("treeTotalCnt");
    if (cntEl && TREE_DATA) cntEl.textContent = String(TREE_DATA.count || 0);
    renderFileTree();
  } catch {}
}

function toggleDir(dirPath) {
  if (COLLAPSED_DIRS.has(dirPath)) COLLAPSED_DIRS.delete(dirPath);
  else COLLAPSED_DIRS.add(dirPath);
  renderFileTree();
}

function expandAllDirs(expand) {
  COLLAPSED_DIRS.clear();
  if (!expand && TREE_DATA) {
    const collect = (node) => {
      if (node.type === "dir" && node.path) COLLAPSED_DIRS.add(node.path);
      (node.children || []).forEach(collect);
    };
    collect(TREE_DATA);
  }
  renderFileTree();
}

function filterTreeNode(node, q) {
  if (!q) return node;
  if (node.type === "file") {
    return (node.name.toLowerCase().includes(q) || node.path.toLowerCase().includes(q)) ? node : null;
  }
  const kids = (node.children || []).map(c => filterTreeNode(c, q)).filter(Boolean);
  if (!kids.length && !node.name.toLowerCase().includes(q)) return null;
  return { ...node, children: kids };
}

function renderTreeNodeHtml(node, isRoot, query) {
  if (node.type === "dir") {
    const isCollapsed = !query && !isRoot && COLLAPSED_DIRS.has(node.path);
    const kidsHtml = (node.children || []).map(c => renderTreeNodeHtml(c, false, query)).join("");
    if (isRoot) return kidsHtml;
    return `
      <div class="tree-dir ${isCollapsed ? "collapsed" : ""}">
        <div class="tree-dir-row" onclick="toggleDir('${esc(node.path)}')">
          <span class="tree-chevron">${isCollapsed ? "▸" : "▾"}</span>
          ${typeIcon("file")}
          <span class="tree-name mono">${esc(node.name)}</span>
          <span class="tree-cnt">${node.count}</span>
        </div>
        <div class="tree-children">${kidsHtml}</div>
      </div>
    `;
  }

  const isActive = ACTIVE_TREE_PATH === node.path;
  const dotHtml = node.is_py
    ? `<span class="tree-dot" style="background:${esc(calmColor(node.color))};"></span>`
    : typeIcon("file");
  const tagHtml = node.endpoints
    ? `<span class="tree-meta-tag">API ${node.endpoints}</span>`
    : (node.models ? `<span class="tree-meta-tag">DB ${node.models}</span>` : "");

  return `
    <div class="tree-file-row ${isActive ? "active" : ""}" data-tree-path="${esc(node.path)}"
         title="${esc(node.path)}${node.role_label ? " (" + node.role_label + ")" : ""}"
         onclick="onTreeFileClick('${esc(node.path)}', ${node.is_py ? "true" : "false"})">
      ${dotHtml}
      <span class="tree-name mono">${esc(node.name)}</span>
      ${tagHtml}
    </div>
  `;
}

function renderFileTree() {
  const body = document.getElementById("treeBody");
  if (!body || !TREE_DATA) return;
  const q = (document.getElementById("treeFilter")?.value || "").trim().toLowerCase();
  const filtered = filterTreeNode(TREE_DATA, q);
  if (!filtered || !filtered.children || !filtered.children.length) {
    body.innerHTML = `<div class="empty-state">일치하는 파일이 없습니다.</div>`;
    return;
  }
  body.innerHTML = renderTreeNodeHtml(filtered, true, q);
}

function highlightTreeItem(filePath) {
  ACTIVE_TREE_PATH = filePath;
  document.querySelectorAll(".tree-file-row").forEach(el => {
    el.classList.toggle("active", el.dataset.treePath === filePath);
  });
}

async function onTreeFileClick(filePath, isPy) {
  highlightTreeItem(filePath);
  if (window.innerWidth <= 1200) toggleTreeSidebar(false);

  if (isPy && DATA && DATA.files.some(f => f.path === filePath)) {
    selectFile(filePath);
    const card = document.querySelector(`.node-card[data-file="${CSS.escape(filePath)}"]`);
    if (card && MODE === "lane") card.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
    return;
  }

  SELECTED_FILE = null;
  const drawer = document.getElementById("drawer");
  drawer.classList.remove("closed");
  document.getElementById("dPath").textContent = filePath;
  const metaEl = document.getElementById("dMeta");
  if (metaEl) metaEl.textContent = "읽기 전용 미리보기";
  document.getElementById("dRoleDesc").textContent = "프로젝트 설정·의존성·문서 파일입니다 (민감정보 자동 마스킹 적용).";

  const body = document.getElementById("drawerBody");
  body.innerHTML = `<div class="empty-state">파일을 불러오는 중...</div>`;
  const res = await fetch("/api/textfile?path=" + encodeURIComponent(filePath));
  const data = await res.json();
  if (data.error) {
    body.innerHTML = `<div class="empty-state" style="color:var(--red);">${esc(data.error)}</div>`;
    return;
  }
  const lines = String(data.content || "").split("\n");
  body.innerHTML = `
    <div style="font-size:var(--fs-meta);color:var(--muted);margin-bottom:var(--space-2);">비밀번호·토큰·.env 값은 자동 마스킹되어 안전하게 표시됩니다.</div>
    <div class="code-box mono">
      ${lines.map((ln, idx) => `<div class="cline"><span class="cln">${idx + 1}</span><span class="clc">${esc(ln)}</span></div>`).join("")}
    </div>
  `;
}

const _origLoadMap = loadMap;
loadMap = async function(manual = false) {
  await _origLoadMap(manual);
  await loadFileTree();
};

const _origSelectFile = selectFile;
selectFile = function(filePath, focusLine = 0) {
  _origSelectFile(filePath, focusLine);
  highlightTreeItem(filePath);
};

const _origCloseDrawer = closeDrawer;
closeDrawer = function() {
  _origCloseDrawer();
  highlightTreeItem(null);
};

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
    e.preventDefault();
    toggleTreeSidebar();
  }
});

initTreeState();
loadFileTree();

/* ================== 함수 해부실 ================== */
let XRAY_DATA = null;
let XRAY_TAB = "flow";
let XRAY_FLOW_MODE = "all";
let XRAY_SIM_IDX = 0;
let XRAY_SIM_TIMER = null;
let XRAY_CATALOG = null;

async function ensureXrayCatalog() {
  const res = await fetch("/api/xray_list");
  XRAY_CATALOG = await res.json();
  const sel = document.getElementById("xrayFuncSelect");
  let html = `<option value="">프로젝트 내 함수 선택...</option>`;
  XRAY_CATALOG.forEach(g => {
    html += `<optgroup label="${esc(g.file)} (${esc(g.role_label)})">`;
    g.items.forEach(it => {
      const val = JSON.stringify({ file: g.file, name: it.name, line: it.line });
      html += `<option value='${esc(val)}'>${it.is_api ? " " : " "}${esc(it.name)}() — ${esc(it.badge)}</option>`;
    });
    html += `</optgroup>`;
  });
  sel.innerHTML = html;
}

async function openXrayPicker() {
  document.getElementById("xrayBg").classList.add("open");
  await ensureXrayCatalog();
  if (SELECTED_FILE && DATA) {
    const f = DATA.files.find(x => x.path === SELECTED_FILE);
    if (f && (f.endpoints.length || f.functions.length)) {
      const first = f.endpoints[0]
        ? { name: f.endpoints[0].func_name, line: f.endpoints[0].line }
        : { name: f.functions[0].name, line: f.functions[0].line };
      await openXray(f.path, first.name, first.line);
      return;
    }
  }
  if (XRAY_CATALOG && XRAY_CATALOG.length && XRAY_CATALOG[0].items.length) {
    const g = XRAY_CATALOG[0], it = g.items[0];
    await openXray(g.file, it.name, it.line);
  }
}

async function openXray(filePath, funcName, line = 0) {
  stopXraySim();
  document.getElementById("xrayBg").classList.add("open");
  document.getElementById("xrayBody").innerHTML = `<div class="empty-state"><b>${esc(funcName)}()</b> 함수 내부 구조를 불러오는 중...</div>`;
  if (!XRAY_CATALOG) await ensureXrayCatalog();
  const res = await fetch(`/api/xray?path=${encodeURIComponent(filePath)}&func=${encodeURIComponent(funcName)}&line=${encodeURIComponent(line)}`);
  const data = await res.json();
  if (data.error) { document.getElementById("xrayBody").innerHTML = `<div class="empty-state" style="color:var(--red);">${esc(data.error)}</div>`; return; }
  XRAY_DATA = data;
  XRAY_FLOW_MODE = "all";
  XRAY_SIM_IDX = 0;
  document.getElementById("xrayTitle").textContent = `${data.meta.is_async ? "async " : ""}${data.meta.name}() — ${data.meta.file}:${data.meta.line}`;
  const sel = document.getElementById("xrayFuncSelect");
  const targetVal = JSON.stringify({ file: data.meta.file, name: data.meta.name, line: data.meta.line });
  Array.from(sel.options).forEach(opt => { if (opt.value === targetVal) sel.value = targetVal; });
  updateXrayTabBadges();
  renderXrayTab();
}

function onXraySelectChange(raw) { if (!raw) return; try { const o = JSON.parse(raw); openXray(o.file, o.name, o.line); } catch {} }
function closeXray() { stopXraySim(); document.getElementById("xrayBg").classList.remove("open"); }
function xrayJumpToSource() { if (!XRAY_DATA) return; closeXray(); jumpCode(XRAY_DATA.meta.file, XRAY_DATA.meta.line); }
function setXrayTab(tab) { stopXraySim(); XRAY_TAB = tab; document.querySelectorAll(".xtab").forEach(b => b.classList.toggle("active", b.dataset.xtab === tab)); renderXrayTab(); }

function updateXrayTabBadges() {
  if (!XRAY_DATA) return;
  const counts = { flow: XRAY_DATA.flowchart.length, sim: XRAY_DATA.simulation.length, oneliner: XRAY_DATA.oneliners.length, sql: XRAY_DATA.sql_translations.length, relay: XRAY_DATA.call_relay.length };
  const labels = { flow: "실행 순서", sim: "값이 바뀌는 과정", oneliner: "한 줄씩 읽기", sql: "DB 질문으로 번역", relay: "이 함수가 부르는 함수" };
  document.querySelectorAll(".xtab").forEach(b => {
    const k = b.dataset.xtab;
    b.textContent = counts[k] > 0 ? `${labels[k]} (${counts[k]})` : labels[k];
  });
}

function renderXrayTab() {
  if (!XRAY_DATA) return;
  const body = document.getElementById("xrayBody");

  if (XRAY_TAB === "flow") {
    const nodes = XRAY_DATA.flowchart;
    body.innerHTML = `
      <div class="sec-head" style="margin-bottom:var(--space-3);">
        <div>
          <div class="sec-head-desc">함수 내부의 분기·DB 작업·반환 흐름을 순서대로 보여 줍니다. 항목을 클릭하면 원본 줄로 이동합니다.</div>
        </div>
        <div class="seg-toggle">
          <button class="seg-btn ${XRAY_FLOW_MODE === 'all' ? 'active' : ''}" onclick="setFlowMode('all')">전체 흐름</button>
          <button class="seg-btn ${XRAY_FLOW_MODE === 'happy' ? 'active' : ''}" onclick="setFlowMode('happy')">정상 성공 길</button>
          <button class="seg-btn ${XRAY_FLOW_MODE === 'error' ? 'active' : ''}" onclick="setFlowMode('error')">에러 탈출 길</button>
        </div>
      </div>
      <div class="flow-wrap">
        ${nodes.map((n, idx) => {
          const isDim = (XRAY_FLOW_MODE === "happy" && n.path_type === "error") || (XRAY_FLOW_MODE === "error" && n.path_type === "happy");
          return `${idx > 0 ? '<div class="flow-arrow">↓</div>' : ''}
            <div class="flow-node k-${esc(n.kind)} ${isDim ? 'dim' : ''}" onclick="closeXray(); jumpCode('${esc(XRAY_DATA.meta.file)}', ${n.line});">
              <span class="flow-dot" aria-hidden="true"></span>
              <div class="flow-head">
                <strong class="flow-title">${esc(stripEmoji(n.title))}</strong>
                <span class="flow-line mono">L${n.line}</span>
              </div>
              <div style="font-size:var(--fs-desc);color:var(--muted);margin-top:var(--space-1);">${esc(n.detail)}</div>
              <pre class="flow-code mono">${esc(n.code)}</pre>
              ${n.yes_label ? `<div class="branch-pills"><span class="branch-pill">${esc(n.yes_label)}</span><span class="branch-pill">${esc(n.no_label)}</span></div>` : ""}
            </div>`;
        }).join("")}
      </div>`;
    return;
  }

  if (XRAY_TAB === "sim") {
    const steps = XRAY_DATA.simulation;
    if (!steps.length) { body.innerHTML = `<div class="empty-state">시뮬레이션할 실행 단계가 없습니다.</div>`; return; }
    const cur = steps[Math.min(XRAY_SIM_IDX, steps.length - 1)];
    body.innerHTML = `
      <div class="sec-head" style="margin-bottom:var(--space-3);">
        <div style="display:flex;gap:var(--space-2);align-items:center;flex-wrap:wrap;">
          <button class="btn btn-ghost" onclick="stepXraySim(-1)" ${XRAY_SIM_IDX <= 0 ? "disabled" : ""}>이전</button>
          <button class="btn btn-ghost" onclick="stepXraySim(1)" ${XRAY_SIM_IDX >= steps.length - 1 ? "disabled" : ""}>다음 단계</button>
          <button class="btn btn-ghost" onclick="togglePlayXraySim()">${XRAY_SIM_TIMER ? "일시정지" : "자동 재생"}</button>
          <span style="font-size:var(--fs-desc);color:var(--muted);margin-left:var(--space-1);">단계 <b style="color:var(--text);font-weight:600;">${XRAY_SIM_IDX + 1}</b> / ${steps.length}</span>
        </div>
        <span style="font-size:var(--fs-desc);color:var(--gold);">강조 테두리 = 방금 값이 바뀐 변수</span>
      </div>
      <div class="sim-banner">
        <strong style="font-size:var(--fs-body);font-weight:600;color:var(--text);">${esc(cur.title)}</strong>
        <div style="font-size:var(--fs-desc);color:var(--muted);margin-top:var(--space-1);line-height:1.55;">${esc(cur.explanation)}</div>
      </div>
      <div class="sim-grid">
        <div>
          <div style="font-size:var(--fs-desc);font-weight:600;color:var(--muted);margin-bottom:var(--space-2);">현재 실행 줄 (L${cur.line})</div>
          <div class="code-box mono" style="max-height:420px;">
            ${XRAY_DATA.source_lines.map(sl => `<div class="cline ${sl.no === cur.line ? "hl" : ""}"><span class="cln">${sl.no}</span><span class="clc">${esc(sl.text)}</span></div>`).join("")}
          </div>
        </div>
        <div>
          <div style="font-size:var(--fs-desc);font-weight:600;color:var(--muted);margin-bottom:var(--space-2);">파이썬 메모리 상자</div>
          ${cur.memory.map(m => `
            <div class="mem-box ${m.changed ? "changed" : ""}">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);">
                <strong class="mono" style="color:${m.changed ? "var(--gold)" : "var(--accent)"};font-size:var(--fs-body);font-weight:600;">${esc(m.name)}</strong>
                <span class="mini-chip">${esc(m.type)}</span>
              </div>
              <div class="mono text-path" style="font-size:var(--fs-desc);color:var(--text);margin-top:var(--space-1);">${esc(m.value)}</div>
              <div style="font-size:var(--fs-meta);color:var(--muted);margin-top:var(--space-1);">${esc(m.note)}</div>
            </div>`).join("")}
        </div>
      </div>`;
    return;
  }

  if (XRAY_TAB === "oneliner") {
    const list = XRAY_DATA.oneliners;
    if (!list.length) { body.innerHTML = `<div class="empty-state">이 함수는 압축 문법 없이 이미 직관적으로 작성되어 있습니다.</div>`; return; }
    body.innerHTML = list.map(it => `
      <div class="dissect-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);margin-bottom:var(--space-2);">
          <strong style="font-size:var(--fs-body);font-weight:600;color:var(--text);">${esc(it.title)}</strong>
          <span class="line-jump mono" onclick="closeXray(); jumpCode('${esc(XRAY_DATA.meta.file)}', ${it.line});">${it.line}번 줄로 이동</span>
        </div>
        <div style="font-size:var(--fs-desc);color:var(--muted);margin-bottom:var(--space-2);">${esc(it.summary)}</div>
        <div class="dissect-breakdown">
          ${it.breakdown.map(b => `<div>${esc(b)}</div>`).join("")}
        </div>
        <div class="compare-2col">
          <div><div style="font-size:var(--fs-meta);color:var(--orange);font-weight:600;margin-bottom:var(--space-1);">원래 압축된 한 줄</div><pre class="mini-pre mono">${esc(it.original)}</pre></div>
          <div><div style="font-size:var(--fs-meta);color:var(--green);font-weight:600;margin-bottom:var(--space-1);">풀어 쓴 코드</div><pre class="mini-pre mono">${esc(it.expanded)}</pre></div>
        </div>
      </div>`).join("");
    return;
  }

  if (XRAY_TAB === "sql") {
    const list = XRAY_DATA.sql_translations;
    if (!list.length) { body.innerHTML = `<div class="empty-state">이 함수 안에는 직접적인 SQLAlchemy ORM 쿼리가 없습니다. 이 함수가 부르는 함수 탭에서 내부 호출 함수를 확인해 보세요.</div>`; return; }
    body.innerHTML = list.map(it => `
      <div class="dissect-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);margin-bottom:var(--space-2);">
          <div style="display:flex;align-items:center;gap:var(--space-2);"><span class="sql-badge ${esc(it.op)}">${esc(it.op)}</span><strong style="font-size:var(--fs-body);font-weight:600;color:var(--text);">${esc(it.meaning)}</strong></div>
          <span class="line-jump mono" onclick="closeXray(); jumpCode('${esc(XRAY_DATA.meta.file)}', ${it.line});">L${it.line}</span>
        </div>
        <div class="compare-2col">
          <div><div style="font-size:var(--fs-meta);color:var(--accent);font-weight:600;margin-bottom:var(--space-1);">파이썬 ORM 코드</div><pre class="mini-pre mono">${esc(it.orm)}</pre></div>
          <div><div style="font-size:var(--fs-meta);color:var(--green);font-weight:600;margin-bottom:var(--space-1);">실제 DB SQL</div><pre class="mini-pre mono" style="color:var(--green);">${esc(it.sql)}</pre></div>
        </div>
      </div>`).join("");
    return;
  }

  if (XRAY_TAB === "relay") {
    const list = XRAY_DATA.call_relay;
    if (!list.length) { body.innerHTML = `<div class="empty-state">이 함수는 다른 내부 프로젝트 함수를 호출하지 않고 스스로 마무리합니다.</div>`; return; }
    body.innerHTML = list.map((it, idx) => `
      <div class="relay-acc ${idx === 0 ? "open" : ""}" id="relAcc${idx}">
        <div class="relay-head" onclick="document.getElementById('relAcc${idx}').classList.toggle('open')">
          <div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;">
            <span class="role-pill" style="--node-color:${esc(it.color)};">${esc(it.role_label)}</span>
            <strong class="mono" style="color:var(--text);font-size:var(--fs-body);font-weight:600;">${esc(it.name)}()</strong>
            <span class="mono" style="font-size:var(--fs-meta);color:var(--muted);">${esc(it.file)}:${it.line} (L${it.call_line}에서 호출)</span>
          </div>
          <button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="event.stopPropagation(); openXray('${esc(it.file)}', '${esc(it.name)}', ${it.line});">이 함수 해부</button>
        </div>
        <div class="relay-body">
          <div style="font-size:var(--fs-desc);color:var(--muted);margin-bottom:var(--space-2);">${esc(it.doc)}</div>
          <pre class="mini-pre mono">${esc(it.code)}</pre>
          ${it.sub_calls.length ? `<div style="margin-top:var(--space-2);font-size:var(--fs-desc);color:var(--muted);">추가 호출: ${it.sub_calls.map(sc => `<span class="xray-chip mono" onclick="openXray('${esc(sc.file)}', '${esc(sc.name)}', ${sc.line})">${esc(sc.name)}()</span>`).join("")}</div>` : ""}
        </div>
      </div>`).join("");
  }
}

function setFlowMode(m) { XRAY_FLOW_MODE = m; renderXrayTab(); }
function stepXraySim(d) { if (!XRAY_DATA) return; XRAY_SIM_IDX = Math.max(0, Math.min(XRAY_DATA.simulation.length - 1, XRAY_SIM_IDX + d)); renderXrayTab(); }
function stopXraySim() { if (XRAY_SIM_TIMER) { clearInterval(XRAY_SIM_TIMER); XRAY_SIM_TIMER = null; } }
function togglePlayXraySim() {
  if (XRAY_SIM_TIMER) { stopXraySim(); renderXrayTab(); return; }
  if (!XRAY_DATA || !XRAY_DATA.simulation.length) return;
  if (XRAY_SIM_IDX >= XRAY_DATA.simulation.length - 1) XRAY_SIM_IDX = 0;
  XRAY_SIM_TIMER = setInterval(() => {
    if (!XRAY_DATA || XRAY_SIM_IDX >= XRAY_DATA.simulation.length - 1) { stopXraySim(); renderXrayTab(); return; }
    XRAY_SIM_IDX++; renderXrayTab();
  }, 1500);
  renderXrayTab();
}

function injectDrawerXrayBar() {
  const body = document.getElementById("drawerBody");
  if (!body || !SELECTED_FILE || !DATA || body.querySelector(".xray-quick-bar")) return;
  const f = DATA.files.find(x => x.path === SELECTED_FILE);
  if (!f) return;
  const funcs = [
    ...f.endpoints.map(ep => ({ name: ep.func_name, line: ep.line, label: `${ep.method} ${ep.full_path}` })),
    ...f.functions.map(fn => ({ name: fn.name, line: fn.line, label: `${fn.name}()` })),
  ];
  if (!funcs.length) return;
  const bar = document.createElement("div");
  bar.className = "xray-quick-bar";
  bar.innerHTML = `<div style="font-size:var(--fs-desc);font-weight:600;color:var(--text);">함수 해부실 바로 열기</div>
    <div>${funcs.map(it => `<span class="xray-chip mono" onclick="openXray('${esc(f.path)}', '${esc(it.name)}', ${it.line})">${esc(it.label)}</span>`).join("")}</div>`;
  body.insertBefore(bar, body.firstChild);
}

const _xrayObs = new MutationObserver(() => injectDrawerXrayBar());
const _drawerBodyEl = document.getElementById("drawerBody");
if (_drawerBodyEl) _xrayObs.observe(_drawerBodyEl, { childList: true });

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && document.getElementById("xrayBg").classList.contains("open")) {
    e.stopImmediatePropagation();
    closeXray();
  }
}, true);
