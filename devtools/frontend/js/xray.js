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
let XRAY_TAB = "lecture";
let XRAY_LECTURE_STEP = 0;
let XRAY_LECTURE_SPEED = 3200;
let XRAY_LECTURE_TIMER = null;
let XRAY_LECTURE_REF_STATE = null;
let XRAY_CATALOG = null;

function xrayReducedMotion() {
  return Boolean(typeof window !== "undefined" && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

function xrayScheduleArrows() {
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(drawXrayRefArrows);
  else drawXrayRefArrows();
}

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
  stopXrayLecture();
  document.getElementById("xrayBg").classList.add("open");
  const body = document.getElementById("xrayBody");
  body.classList.remove("is-lecture");
  delete body.dataset.lectureKey;
  body.innerHTML = `<div class="empty-state"><b>${esc(funcName)}()</b> 함수 내부 구조를 불러오는 중...</div>`;
  if (!XRAY_CATALOG) await ensureXrayCatalog();
  const res = await fetch(`/api/xray?path=${encodeURIComponent(filePath)}&func=${encodeURIComponent(funcName)}&line=${encodeURIComponent(line)}`);
  const data = await res.json();
  if (data.error) { body.innerHTML = `<div class="empty-state" style="color:var(--red);">${esc(data.error)}</div>`; return; }
  XRAY_DATA = data;
  XRAY_LECTURE_STEP = 0;
  XRAY_LECTURE_REF_STATE = null;
  document.getElementById("xrayTitle").textContent = `${data.meta.is_async ? "async " : ""}${data.meta.name}() — ${data.meta.file}:${data.meta.line}`;
  const sel = document.getElementById("xrayFuncSelect");
  const targetVal = JSON.stringify({ file: data.meta.file, name: data.meta.name, line: data.meta.line });
  Array.from(sel.options).forEach(opt => { if (opt.value === targetVal) sel.value = targetVal; });
  updateXrayTabBadges();
  renderXrayTab();
}

function onXraySelectChange(raw) { if (!raw) return; stopXrayLecture(); try { const o = JSON.parse(raw); openXray(o.file, o.name, o.line); } catch {} }
function closeXray() { stopXrayLecture(); document.getElementById("xrayBg").classList.remove("open"); }
function xrayJumpToSource() { if (!XRAY_DATA) return; closeXray(); jumpCode(XRAY_DATA.meta.file, XRAY_DATA.meta.line); }
function setXrayTab(tab) {
  stopXrayLecture();
  XRAY_TAB = tab;
  document.querySelectorAll(".xtab").forEach(b => b.classList.toggle("active", b.dataset.xtab === tab));
  renderXrayTab();
}

function updateXrayTabBadges() {
  if (!XRAY_DATA) return;
  const lecSteps = (XRAY_DATA.lecture && Array.isArray(XRAY_DATA.lecture.steps)) ? XRAY_DATA.lecture.steps : [];
  const counts = { lecture: lecSteps.length, oneliner: XRAY_DATA.oneliners.length, sql: XRAY_DATA.sql_translations.length, relay: XRAY_DATA.call_relay.length };
  const labels = { lecture: "코드 강의 (참조 추적)", oneliner: "한 줄씩 읽기", sql: "DB 질문으로 번역", relay: "이 함수가 부르는 함수" };
  document.querySelectorAll(".xtab").forEach(b => {
    const k = b.dataset.xtab;
    if (!labels[k]) return;
    b.textContent = counts[k] > 0 ? `${labels[k]} (${counts[k]})` : labels[k];
  });
}

function formatXrayRefTag(r) {
  if (r.file && r.file_line) {
    const base = String(r.file).split("/").pop();
    return `${r.name} (${base}:${r.file_line})`;
  }
  return r.name || "";
}

function formatXrayChainLoc(c) {
  if (c.file && c.file_line) {
    const base = String(c.file).split("/").pop();
    return `${base}:${c.file_line}`;
  }
  return `${c.line}줄`;
}

function highlightXrayLectureLines(curLine, refs = []) {
  const view = document.getElementById("xrayCodeView");
  if (!view) return;
  view.querySelectorAll(".xl-cline").forEach(el => {
    el.classList.remove("active-line", "ref-line");
  });
  view.querySelectorAll(".xl-tag-slot").forEach(el => { el.innerHTML = ""; });

  const curEl = document.getElementById("XL" + curLine);
  if (curEl) {
    curEl.classList.add("active-line");
    const slot = document.getElementById("XLT" + curLine);
    if (slot) slot.innerHTML = `<span class="xl-tag cur">▶ 실행 중</span>`;
  }

  const refEls = [];
  (refs || []).forEach(r => {
    if (!r.def_line || r.def_line === curLine) return;
    const rel = document.getElementById("XL" + r.def_line);
    if (rel) {
      refEls.push(rel);
      rel.classList.add("ref-line");
      const slot = document.getElementById("XLT" + r.def_line);
      if (slot && !slot.innerHTML) {
        const fullTitle = r.file && r.file_line ? `${r.name} (${r.file}:${r.file_line})` : (r.name || "");
        slot.innerHTML = `<span class="xl-tag ref" title="${esc(fullTitle)}">참조: ${esc(formatXrayRefTag(r))}</span>`;
      }
    }
  });

  if (curEl) {
    const scroller = document.getElementById("xrayCodeScroll");
    const behavior = xrayReducedMotion() ? "auto" : "smooth";
    if (scroller && typeof scroller.scrollTo === "function" && scroller.clientHeight > 0) {
      const spanEls = [curEl, ...refEls];
      const minTop = Math.min(...spanEls.map(el => el.offsetTop));
      const maxBot = Math.max(...spanEls.map(el => el.offsetTop + el.offsetHeight));
      const targetTop = (maxBot - minTop <= scroller.clientHeight - 40)
        ? Math.max(0, minTop - (scroller.clientHeight - (maxBot - minTop)) / 2)
        : Math.max(0, curEl.offsetTop - (scroller.clientHeight - curEl.offsetHeight) / 2);
      // 좌측 SVG 화살표 여백(0~38px)이 가려지지 않도록 가로 스크롤은 항상 0으로 유지합니다.
      scroller.scrollTo({ top: targetTop, left: 0, behavior });
    } else if (typeof curEl.scrollIntoView === "function") {
      curEl.scrollIntoView({ block: "center", inline: "nearest", behavior });
    }
  }

  XRAY_LECTURE_REF_STATE = { curLine, refs: refs || [] };
  xrayScheduleArrows();
}

function drawXrayRefArrows() {
  const svg = document.getElementById("xrayRefSvg");
  const inner = document.getElementById("xrayCodeInner");
  if (!svg || !inner) return;
  const st = XRAY_LECTURE_REF_STATE;
  if (!st || !st.curLine || !st.refs || !st.refs.length) {
    svg.innerHTML = "";
    return;
  }

  const ir = inner.getBoundingClientRect();
  const curEl = document.getElementById("XL" + st.curLine);
  if (!curEl) { svg.innerHTML = ""; return; }
  const cr = curEl.getBoundingClientRect();
  const y1 = cr.top - ir.top + cr.height / 2;
  const reduced = xrayReducedMotion();

  const defs = `
    <defs>
      <marker id="xrayRefArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
        <path d="M 0 1 L 9 5 L 0 9 z" fill="var(--gold)" />
      </marker>
    </defs>
  `;

  let paths = "";
  const usedTargets = new Set();
  st.refs.forEach((r, idx) => {
    if (!r.def_line || r.def_line === st.curLine || usedTargets.has(r.def_line)) return;
    usedTargets.add(r.def_line);
    const tEl = document.getElementById("XL" + r.def_line);
    if (!tEl) return;
    const tr = tEl.getBoundingClientRect();
    const y2 = tr.top - ir.top + tr.height / 2;
    const xAnchor = 35;
    const curveX = Math.max(5, 22 - idx * 7);
    const pid = "xlref_" + idx;
    const d = `M ${xAnchor} ${y1} C ${curveX} ${y1}, ${curveX} ${y2}, ${xAnchor} ${y2}`;
    paths += `<path id="${pid}" d="${d}" fill="none" stroke="var(--gold)" stroke-width="2.2" stroke-dasharray="4 3" marker-end="url(#xrayRefArr)" />`;
    if (!reduced) {
      paths += `<circle r="3.5" fill="var(--gold)"><animateMotion dur="1.15s" repeatCount="indefinite"><mpath href="#${pid}" /></animateMotion></circle>`;
    }
  });

  svg.innerHTML = paths ? (defs + paths) : "";
}

function renderXrayLecture() {
  const body = document.getElementById("xrayBody");
  const lecture = XRAY_DATA && XRAY_DATA.lecture;
  const steps = (lecture && Array.isArray(lecture.steps)) ? lecture.steps : [];
  if (!steps.length) {
    body.classList.remove("is-lecture");
    delete body.dataset.lectureKey;
    body.innerHTML = `<div class="empty-state">코드 강의를 진행할 실행 단계가 없습니다.</div>`;
    return;
  }

  body.classList.add("is-lecture");
  const meta = XRAY_DATA.meta || {};
  const lectureKey = `${meta.file || ""}:${meta.name || ""}:${meta.line || 0}`;
  if (body.dataset.lectureKey !== lectureKey || !document.getElementById("xrayCodeView") || !document.getElementById("xrayBoardPane")) {
    body.dataset.lectureKey = lectureKey;
    const codeLines = Array.isArray(lecture.lines) ? lecture.lines : [];
    const codeHtml = codeLines.map((ln, idx) => {
      const n = idx + 1;
      return `<div class="xl-cline" id="XL${n}"><span class="xl-cln">${n}</span><span class="xl-clc">${esc(ln)}</span><span class="xl-tag-slot" id="XLT${n}"></span></div>`;
    }).join("");
    body.innerHTML = `
      <div class="xl-workspace">
        <section class="xl-code-pane" aria-label="전체 파일 코드와 참조 화살표">
          <div class="xl-pane-bar">
            <span class="xl-pane-file mono">${esc(lecture.file || meta.file || "")}</span>
            <span class="xl-pane-legend">
              <span><span class="xl-legend-dot cur" aria-hidden="true"></span>실행 중</span>
              <span><span class="xl-legend-dot ref" aria-hidden="true"></span>참조 위치</span>
            </span>
          </div>
          <div class="xl-code-scroll" id="xrayCodeScroll">
            <div class="xl-code-inner mono" id="xrayCodeInner">
              <svg id="xrayRefSvg" aria-hidden="true"></svg>
              <div id="xrayCodeView">${codeHtml}</div>
            </div>
          </div>
        </section>
        <section class="xl-board-pane" id="xrayBoardPane" aria-label="코드 강의 보드"></section>
      </div>
    `;
  }

  XRAY_LECTURE_STEP = Math.max(0, Math.min(XRAY_LECTURE_STEP, steps.length - 1));
  const st = steps[XRAY_LECTURE_STEP];

  const stackHtml = (st.call_stack || []).map((item, i, arr) =>
    `${i > 0 ? '<span class="xl-stack-sep">→</span>' : ''}<span class="xl-stack-pill mono ${i === arr.length - 1 ? "top" : ""}">${esc(item)}</span>`
  ).join("");

  const chainHtml = (st.chain || []).map((c, i) => {
    const role = String(c.role || "");
    const rCls = (role.includes("참조") || role.includes("별명") || role.includes("스키마") || role.includes("다른 파일"))
      ? "role-ref"
      : ((role.includes("저장") || role.includes("반환") || role.includes("완료")) ? "role-save" : "");
    const locTitle = (c.file && c.file_line) ? `${c.file}:${c.file_line}` : `${c.line}줄`;
    return `
      ${i > 0 ? '<div class="xl-chain-arrow" aria-hidden="true">→</div>' : ''}
      <button type="button" class="xl-chain-card ${rCls}" data-xl-focus="${Number(c.line) || 1}" title="${esc(locTitle)}">
        <div class="xl-chain-role">
          <span>${esc(role)}</span>
          <span class="xl-chain-loc mono">${esc(formatXrayChainLoc(c))}</span>
        </div>
        <div class="xl-chain-name mono">${esc(c.name)}</div>
        <div class="xl-chain-detail">${esc(c.detail)}</div>
      </button>
    `;
  }).join("");

  const memList = st.memory || [];
  const memHtml = memList.length ? memList.map(m => {
    const accCls = m.access === "write" ? "acc-write" : (m.access === "read" ? "acc-read" : "");
    const badge = m.access === "write"
      ? `<span class="xl-mem-badge write">새로 저장</span>`
      : (m.access === "read"
        ? `<span class="xl-mem-badge read">값 참조 중</span>`
        : `<span class="xl-mem-type">${esc(m.type)}</span>`);
    return `
      <div class="xl-mem-card ${accCls}" data-xl-focus="${Number(m.def_line) || 1}">
        <div class="xl-mem-head mono">
          <span>${esc(m.name)}</span>
          ${badge}
        </div>
        <div class="xl-mem-origin">${esc(m.origin)}</div>
        ${(m.fields || []).map(f => `
          <div class="xl-mem-row mono">
            <span class="xl-mem-k">${esc(f.k)}</span>
            <span class="xl-mem-v">${esc(f.v)}</span>
          </div>
        `).join("")}
      </div>
    `;
  }).join("") : '<div class="xl-sec-sub">아직 메모리에 생성된 변수가 없습니다. [다음 ▶]을 눌러 시작하세요.</div>';

  const board = document.getElementById("xrayBoardPane");
  if (board) {
    board.innerHTML = `
      <div class="xl-sec">
        <div class="xl-controls">
          <div class="xl-ctrl-group">
            <button type="button" class="xl-btn" data-xact="prev">◀ 이전</button>
            <button type="button" class="xl-btn primary" data-xact="toggle">${XRAY_LECTURE_TIMER ? "⏸ 강의 정지" : "▶ 강의 자동 재생"}</button>
            <button type="button" class="xl-btn" data-xact="next">다음 ▶</button>
            <select id="xrayLectureSpeed" class="xl-speed" aria-label="강의 재생 속도">
              <option value="3200" ${XRAY_LECTURE_SPEED === 3200 ? "selected" : ""}>보통</option>
              <option value="4800" ${XRAY_LECTURE_SPEED === 4800 ? "selected" : ""}>천천히</option>
              <option value="1800" ${XRAY_LECTURE_SPEED === 1800 ? "selected" : ""}>빠르게</option>
            </select>
          </div>
          <span class="xl-step-counter mono">STEP ${XRAY_LECTURE_STEP + 1} / ${steps.length}</span>
        </div>

        <div class="xl-stack-bar">
          <span class="xl-stack-label">실행 위치(Call Stack):</span>
          ${stackHtml}
        </div>

        <div class="xl-lecture-board">
          <div class="xl-lecture-kicker">
            <span>코드 강의 해설 · ${Number(st.line) || 1}번 줄 실행 중</span>
            <span>${(st.refs || []).length ? "왼쪽 노란 화살표가 참조 위치입니다" : ""}</span>
          </div>
          <div class="xl-lecture-title">${esc(st.lecture_title)}</div>
          <div class="xl-lecture-script">${esc(st.lecture_script)}</div>
        </div>

        <div class="xl-step-chips">
          ${steps.map((s, i) => `<button type="button" class="xl-chip ${i === XRAY_LECTURE_STEP ? "active" : ""}" data-xstep="${i}">${esc(s.stage_label)}</button>`).join("")}
        </div>
      </div>

      <div class="xl-sec">
        <div class="xl-sec-h">
          <span>이 줄의 변수 · 함수 참조 흐름</span>
          <span class="xl-sec-sub">카드를 누르면 좌측 코드 해당 줄로 이동</span>
        </div>
        <div class="xl-chain-flow">${chainHtml}</div>
      </div>

      <div class="xl-sec">
        <div class="xl-sec-h">
          <span>실시간 메모리 상자</span>
          <span class="xl-sec-sub">노랑 = 값 참조 중 · 초록 = 새로 저장</span>
        </div>
        <div class="xl-mem-grid">${memHtml}</div>
      </div>
    `;
  }

  highlightXrayLectureLines(st.line, st.refs || []);
}

function renderXrayTab() {
  if (!XRAY_DATA) return;
  const body = document.getElementById("xrayBody");

  if (XRAY_TAB === "lecture") {
    renderXrayLecture();
    return;
  }

  body.classList.remove("is-lecture");
  delete body.dataset.lectureKey;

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

function stopXrayLecture() {
  if (XRAY_LECTURE_TIMER) {
    clearInterval(XRAY_LECTURE_TIMER);
    XRAY_LECTURE_TIMER = null;
  }
}

function stepXrayLecture(delta) {
  stopXrayLecture();
  const steps = (XRAY_DATA && XRAY_DATA.lecture && XRAY_DATA.lecture.steps) || [];
  if (!steps.length) return;
  XRAY_LECTURE_STEP = (XRAY_LECTURE_STEP + delta + steps.length) % steps.length;
  renderXrayLecture();
}

function jumpXrayLectureStep(idx) {
  stopXrayLecture();
  const steps = (XRAY_DATA && XRAY_DATA.lecture && XRAY_DATA.lecture.steps) || [];
  if (!steps.length) return;
  XRAY_LECTURE_STEP = Math.max(0, Math.min(idx, steps.length - 1));
  renderXrayLecture();
}

function toggleXrayLecture() {
  if (XRAY_LECTURE_TIMER) { stopXrayLecture(); renderXrayLecture(); return; }
  const steps = (XRAY_DATA && XRAY_DATA.lecture && XRAY_DATA.lecture.steps) || [];
  if (!steps.length) return;
  if (XRAY_LECTURE_STEP >= steps.length - 1) XRAY_LECTURE_STEP = 0;
  XRAY_LECTURE_TIMER = setInterval(() => {
    const curSteps = (XRAY_DATA && XRAY_DATA.lecture && XRAY_DATA.lecture.steps) || [];
    if (!curSteps.length || XRAY_LECTURE_STEP + 1 >= curSteps.length) {
      stopXrayLecture();
      renderXrayLecture();
      return;
    }
    XRAY_LECTURE_STEP++;
    renderXrayLecture();
  }, XRAY_LECTURE_SPEED);
  renderXrayLecture();
}

const _xrayBodyEl = document.getElementById("xrayBody");
if (_xrayBodyEl) {
  _xrayBodyEl.addEventListener("click", (e) => {
    const actBtn = e.target.closest("[data-xact]");
    if (actBtn) {
      const act = actBtn.dataset.xact;
      if (act === "prev") stepXrayLecture(-1);
      else if (act === "next") stepXrayLecture(1);
      else if (act === "toggle") toggleXrayLecture();
      return;
    }
    const stepBtn = e.target.closest("[data-xstep]");
    if (stepBtn) {
      jumpXrayLectureStep(Number(stepBtn.dataset.xstep) || 0);
      return;
    }
    const focusEl = e.target.closest("[data-xl-focus]");
    if (focusEl) {
      const ln = Number(focusEl.dataset.xlFocus) || 1;
      highlightXrayLectureLines(ln, []);
    }
  });
  _xrayBodyEl.addEventListener("change", (e) => {
    if (e.target && e.target.id === "xrayLectureSpeed") {
      XRAY_LECTURE_SPEED = Number(e.target.value) || 3200;
      if (XRAY_LECTURE_TIMER) {
        stopXrayLecture();
        toggleXrayLecture();
      }
    }
  });
}

window.addEventListener("resize", () => {
  const bg = document.getElementById("xrayBg");
  if (XRAY_TAB === "lecture" && bg && bg.classList.contains("open")) {
    xrayScheduleArrows();
  }
});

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
