// js/map.js — 기본 지도(레인/캔버스/ERD/코드 서랍) 동작
// 전역 함수/변수를 공유합니다. index.html에서 map.js → xray.js → studio.js 순서로 불러와야 합니다.
let DATA = null;
let MODE = "lane";
let SELECTED_FILE = null;
let SELECTED_ERD_MODEL = null;
let ACTIVE_TRACE = null;
let TRACE_STEP_IDX = -1;
let TRACE_TIMER = null;
let DRAWER_TAB = "info"; // "info" | "code" | "principle"
let SHOW_HINTS = false;
let ONLY_CHANGED = false;
let SNAPSHOT = null;
let CODE_CACHE = {}; // path -> { content, hints, principles }
let LAST_FP = "";

const CAMS = {
  canvas: { x: 24, y: 58, zoom: 0.9 },
  erd: { x: 28, y: 66, zoom: 0.95 },
};
let NODE_POS = { canvas: {}, erd: {} };
let DRAG_NODE = null;
let PAN_STATE = null;

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
  }[c]));
}

function stripEmoji(s) {
  return String(s ?? "").replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/gu, "").replace(/ {2,}/g, " ").trim();
}

function typeIcon(kind) {
  const paths = {
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
    function: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 17c2 0 2.8-1 2.8-2.8V10c0-2 1-3.3 3.2-3"/><path d="M9 11.2h5.7"/>',
    route: '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/><circle cx="18" cy="5" r="3"/>',
    db: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5V19A9 3 0 0 0 21 19V5"/><path d="M3 12A9 3 0 0 0 21 12"/>',
  };
  return `<svg class="type-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[kind] || paths.file}</svg>`;
}

function iconForFile(f) {
  const role = f.role || "";
  if (role === "ROUTER") return typeIcon("route");
  if (role === "MODEL" || role === "DB_CONFIG" || role === "MIGRATION") return typeIcon("db");
  if (role === "SERVICE" || ((f.functions || []).length && !(f.endpoints || []).length && !(f.models || []).length)) return typeIcon("function");
  return typeIcon("file");
}

function calmColor(hex) {
  const map = {
    "#E040FB": "#a78bba", "#BA68C8": "#a78bba",
    "#00E5FF": "#6ea8fe", "#38BDF8": "#6ea8fe",
    "#FFD600": "#b8a56a", "#FF9100": "#c09a7a",
    "#00E676": "#7a8fa0", "#26A69A": "#7a8fa0", "#69F0AE": "#7a8fa0",
    "#FF5252": "#d15c5c", "#94A3B8": "#8b93a1", "#64748B": "#8b93a1",
  };
  const key = String(hex || "").toUpperCase();
  return map[key] || "#8b93a1";
}

function toggleMoreMenu(e) {
  if (e) e.stopPropagation();
  const wrap = document.getElementById("moreWrap");
  if (!wrap) return;
  wrap.classList.toggle("open");
}

function closeMoreMenu() {
  const wrap = document.getElementById("moreWrap");
  if (wrap) wrap.classList.remove("open");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2700);
}

function keyPrefix() { return "codemap_v3::" + (DATA ? DATA.root_path : "default"); }

function loadLocalState() {
  try { NODE_POS.canvas = JSON.parse(localStorage.getItem(keyPrefix() + "::pos_canvas") || "{}"); } catch { NODE_POS.canvas = {}; }
  try { NODE_POS.erd = JSON.parse(localStorage.getItem(keyPrefix() + "::pos_erd") || "{}"); } catch { NODE_POS.erd = {}; }
  try { SNAPSHOT = JSON.parse(localStorage.getItem(keyPrefix() + "::snapshot") || "null"); } catch { SNAPSHOT = null; }
}

function savePositions(kind) {
  try { localStorage.setItem(keyPrefix() + "::pos_" + kind, JSON.stringify(NODE_POS[kind])); } catch {}
}

/* ------------------ 진도 스냅샷 & 변경 필터 ------------------ */
function saveSnapshot() {
  if (!DATA) return;
  const now = new Date();
  const timeStr = `${String(now.getMonth()+1).padStart(2,"0")}/${String(now.getDate()).padStart(2,"0")} ${String(now.getHours()).padStart(2,"0")}:${String(now.getMinutes()).padStart(2,"0")}`;
  const filesMap = {};
  DATA.files.forEach(f => {
    filesMap[f.path] = { hash: f.content_hash, lines: f.lines };
  });
  SNAPSHOT = { savedAt: timeStr, files: filesMap };
  try { localStorage.setItem(keyPrefix() + "::snapshot", JSON.stringify(SNAPSHOT)); } catch {}
  renderAll();
  showToast(` 기준점 저장 완료 (${timeStr})! 앞으로 추가·수정되는 파일에 배지가 표시됩니다.`);
}

function clearSnapshot() {
  SNAPSHOT = null;
  try { localStorage.removeItem(keyPrefix() + "::snapshot"); } catch {}
  renderAll();
  showToast("기준점을 초기화했습니다. 오늘 수정된 파일 기준으로 표시합니다.");
}

function getFileDiff(f) {
  if (SNAPSHOT && SNAPSHOT.files) {
    const prev = SNAPSHOT.files[f.path];
    if (!prev) return { status: "new", label: "NEW", delta: `+${f.lines}줄` };
    if (prev.hash !== f.content_hash) {
      const dl = f.lines - prev.lines;
      const dTxt = dl > 0 ? `+${dl}줄` : (dl < 0 ? `${dl}줄` : "수정");
      return { status: "mod", label: `수정 ${dTxt}`, delta: dTxt };
    }
    return { status: "same", label: "", delta: "" };
  }
  if (f.mtime_tier === "just" || f.mtime_tier === "recent" || f.mtime_tier === "today") {
    return { status: "mod", label: "오늘", delta: f.mtime_label };
  }
  return { status: "same", label: "", delta: "" };
}

function toggleOnlyChanged() {
  ONLY_CHANGED = !ONLY_CHANGED;
  document.getElementById("btnChanged").classList.toggle("btn-fire", ONLY_CHANGED);
  applyHighlightState();
  if (ONLY_CHANGED) {
    const changedCnt = visibleFiles().filter(f => getFileDiff(f).status !== "same").length;
    showToast(SNAPSHOT
      ? ` 기준점(${SNAPSHOT.savedAt}) 이후 변경된 파일 ${changedCnt}개만 강조합니다.`
      : ` 오늘 수정된 파일 ${changedCnt}개만 강조합니다.`);
  }
}

/* ------------------ 데이터 로드 & 실시간 폴링 ------------------ */
function visibleFiles() {
  if (!DATA) return [];
  const hideInit = document.getElementById("hideEmptyInit").checked;
  return DATA.files.filter(f => !(hideInit && f.is_empty_init));
}

function ensureCanvasPositions(files) {
  const byLane = {};
  files.forEach(f => { (byLane[f.lane] = byLane[f.lane] || []).push(f); });
  Object.entries(byLane).forEach(([laneId, list]) => {
    const col = Number(laneId);
    list.forEach((f, idx) => {
      if (!NODE_POS.canvas[f.path]) NODE_POS.canvas[f.path] = { x: 40 + col * 305, y: 64 + idx * 165 };
    });
  });
}

function ensureErdPositions(models) {
  models.forEach((m, idx) => {
    if (!NODE_POS.erd[m.id]) {
      NODE_POS.erd[m.id] = { x: 40 + (idx % 3) * 360, y: 60 + Math.floor(idx / 3) * 310 };
    }
  });
}

async function loadMap(manual = false) {
  const res = await fetch("/api/map");
  DATA = await res.json();
  CODE_CACHE = {};
  loadLocalState();
  ensureCanvasPositions(visibleFiles());
  ensureErdPositions(DATA.models || []);
  populateApiSelect();
  renderAll();
  if (SELECTED_FILE && DATA.files.some(f => f.path === SELECTED_FILE)) renderDrawer();
  if (ACTIVE_TRACE) {
    const updated = DATA.endpoints.find(e => e.id === ACTIVE_TRACE.id);
    if (updated) { ACTIVE_TRACE = updated; renderTraceDock(); }
    else clearTrace();
  }
  if (manual) showToast("최신 코드로 지도를 새로고침했습니다.");
}

async function pollChanges() {
  try {
    const res = await fetch("/api/status");
    const st = await res.json();
    if (LAST_FP && st.fingerprint !== LAST_FP) {
      LAST_FP = st.fingerprint;
      await loadMap(false);
      showToast(" 파일 변경 감지! 지도가 자동 업데이트되었습니다.");
    } else if (!LAST_FP) {
      LAST_FP = st.fingerprint;
    }
  } catch {}
}

function populateApiSelect() {
  const sel = document.getElementById("apiSelect");
  const prev = sel.value;
  sel.innerHTML = `<option value="">API 경로 추적 (${DATA.endpoints.length}개)</option>` +
    DATA.endpoints.map(ep =>
      `<option value="${esc(ep.id)}">[${esc(ep.method)}] ${esc(ep.full_path)} (${esc(ep.func_name)})</option>`
    ).join("");
  if (prev && DATA.endpoints.some(e => e.id === prev)) sel.value = prev;
}

function setMode(mode) {
  MODE = mode;
  document.getElementById("btnLane").classList.toggle("active", mode === "lane");
  document.getElementById("btnCanvas").classList.toggle("active", mode === "canvas");
  document.getElementById("btnErd").classList.toggle("active", mode === "erd");
  document.getElementById("laneView").style.display = mode === "lane" ? "block" : "none";
  document.getElementById("canvasView").style.display = mode === "canvas" ? "block" : "none";
  document.getElementById("erdView").style.display = mode === "erd" ? "block" : "none";
  renderAll();
}

function buildCardInner(f) {
  const methods = [];
  const seen = new Set();
  (f.endpoints || []).forEach(ep => {
    const m = ep.method || "";
    if (m && !seen.has(m)) { seen.add(m); methods.push(m); }
  });
  const methodHtml = methods.map(m => `<span class="node-method mono" title="HTTP 메서드">${esc(m)}</span>`).join("");
  const dir = f.dir === "." ? "/" : f.dir;
  const metaExtra = getFileDiff(f).status === "new" ? " · 새 파일" : (getFileDiff(f).status === "mod" ? " · 수정됨" : "");
  return `
    <div class="node-title-row">
      ${iconForFile(f)}
      <span class="node-name">${esc(f.name)}</span>
    </div>
    <div class="node-dir">${esc(dir)} · ${f.lines}줄${metaExtra}</div>
    ${methodHtml ? `<div class="node-methods">${methodHtml}</div>` : ""}
  `;
}

function renderAll() {
  if (!DATA) return;
  const s = DATA.stats;
  document.getElementById("projTitle").textContent = DATA.project_name;

  const changedCount = visibleFiles().filter(f => getFileDiff(f).status !== "same").length;
  const bits = [`파일 ${s.files}`, `API ${s.endpoints}`, `모델 ${s.models}`, `스키마 ${s.schemas}`, `연결 ${s.edges}`];
  if (changedCount) bits.push(`변경 ${changedCount}`);
  document.getElementById("subStats").innerHTML = `<span>${bits.join(" · ")}</span>`;

  const snapWrap = document.getElementById("snapBadgeWrap");
  snapWrap.innerHTML = SNAPSHOT
    ? `<span class="snap-tag">${esc(SNAPSHOT.savedAt)} 기준 <a style="color:var(--muted);cursor:pointer;margin-left:4px;text-decoration:none;" onclick="clearSnapshot()" title="기준점 지우기">지우기</a></span>`
    : "";

  if (MODE === "lane") renderLaneMode();
  else if (MODE === "canvas") renderCanvasMode();
  else renderErdMode();
  applyHighlightState();
}

/* ------------------ 모드 1: 구역 레인 지도 ------------------ */
function renderLaneMode() {
  const stage = document.getElementById("laneStage");
  const files = visibleFiles();
  stage.innerHTML = `<svg class="edges-layer" id="laneEdges"></svg>`;

  DATA.lanes.forEach(lane => {
    const laneFiles = files.filter(f => f.lane === lane.id);
    const col = document.createElement("div");
    col.className = "lane-col";
    col.style.setProperty("--lane-color", calmColor(lane.color));
    col.innerHTML = `
      <div class="lane-head">
        <span class="lane-dot" aria-hidden="true"></span>
        <div>
          <div class="lane-title">${esc(lane.title)}</div>
          <div class="lane-sub">${esc(lane.sub)}</div>
        </div>
      </div>
      <div class="lane-cards"></div>
    `;
    const listEl = col.querySelector(".lane-cards");
    if (!laneFiles.length) {
      listEl.innerHTML = `<div class="lane-empty">이 구역 파일 없음</div>`;
    } else {
      laneFiles.forEach(f => {
        const card = document.createElement("div");
        card.className = "node-card";
        card.dataset.file = f.path;
        card.style.setProperty("--node-color", calmColor(f.color));
        card.innerHTML = buildCardInner(f);
        card.onclick = (e) => { e.stopPropagation(); selectFile(f.path); };
        listEl.appendChild(card);
      });
    }
    stage.appendChild(col);
  });

  requestAnimationFrame(drawLaneEdges);
}

function drawLaneEdges() {
  if (MODE !== "lane" || !DATA) return;
  const stage = document.getElementById("laneStage");
  const svg = document.getElementById("laneEdges");
  if (!stage || !svg) return;

  const sRect = stage.getBoundingClientRect();
  svg.setAttribute("width", stage.scrollWidth);
  svg.setAttribute("height", stage.scrollHeight);

  const boxes = {};
  stage.querySelectorAll(".node-card").forEach(el => {
    const r = el.getBoundingClientRect();
    boxes[el.dataset.file] = { x: r.left - sRect.left, y: r.top - sRect.top, w: r.width, h: r.height };
  });
  renderSvgEdges(svg, boxes);
}

/* ------------------ 모드 2: 자유 캔버스 ------------------ */
function renderCanvasMode() {
  const files = visibleFiles();
  ensureCanvasPositions(files);
  document.getElementById("canvasZones").innerHTML = DATA.lanes.map(lane => `
    <div class="canvas-zone-box" style="left:${20 + lane.id * 305}px;top:18px;width:280px;height:1400px;border-color:${calmColor(lane.color)}44;">
      <div class="canvas-zone-label" style="color:${calmColor(lane.color)};">${esc(lane.title)}</div>
    </div>
  `).join("");

  const nodesEl = document.getElementById("canvasNodes");
  nodesEl.innerHTML = "";
  files.forEach(f => {
    const pos = NODE_POS.canvas[f.path] || { x: 40, y: 64 };
    const card = document.createElement("div");
    card.className = "node-card canvas-node";
    card.dataset.file = f.path;
    card.style.setProperty("--node-color", calmColor(f.color));
    card.style.left = pos.x + "px";
    card.style.top = pos.y + "px";
    card.innerHTML = buildCardInner(f);

    let moved = false;
    card.onmousedown = (e) => {
      if (e.target.closest(".api-chip")) return;
      e.stopPropagation();
      moved = false;
      DRAG_NODE = { kind: "canvas", id: f.path, el: card, startX: e.clientX, startY: e.clientY, origX: pos.x, origY: pos.y, onMove: () => { moved = true; } };
    };
    card.onclick = (e) => { e.stopPropagation(); if (!moved) selectFile(f.path); };
    nodesEl.appendChild(card);
  });

  applyCamera("canvas");
  requestAnimationFrame(drawCanvasEdges);
}

function drawCanvasEdges() {
  if (MODE !== "canvas" || !DATA) return;
  const svg = document.getElementById("canvasEdges");
  const boxes = {};
  document.querySelectorAll("#canvasNodes .node-card").forEach(el => {
    const p = NODE_POS.canvas[el.dataset.file] || { x: 0, y: 0 };
    boxes[el.dataset.file] = { x: p.x, y: p.y, w: el.offsetWidth || 244, h: el.offsetHeight || 110 };
  });
  renderSvgEdges(svg, boxes);
}

/* ------------------ 모드 3: DB ERD ------------------ */
function renderErdMode() {
  const models = DATA.models || [];
  ensureErdPositions(models);
  const nodesEl = document.getElementById("erdNodes");
  nodesEl.innerHTML = "";

  if (!models.length) {
    nodesEl.innerHTML = `<div style="position:absolute;left:60px;top:90px;padding:24px;border:1px dashed #334155;border-radius:12px;color:var(--muted);">감지된 SQLAlchemy DB 모델이 없습니다.</div>`;
    document.getElementById("erdEdges").innerHTML = "";
    return;
  }

  models.forEach(m => {
    const pos = NODE_POS.erd[m.id] || { x: 40, y: 60 };
    const card = document.createElement("div");
    card.className = "erd-card";
    card.dataset.modelId = m.id;
    card.dataset.file = m.file;
    card.style.left = pos.x + "px";
    card.style.top = pos.y + "px";

    const rowsHtml = m.columns.map(c => {
      const isPk = c.flags.includes("PK");
      const isFk = Boolean(c.fk);
      const badge = isPk ? `<span class="erd-key k-pk">PK</span>` : (isFk ? `<span class="erd-key k-fk">FK</span>` : "");
      return `<div class="erd-row"><span class="mono" style="color:#f8fafc;">${badge}${esc(c.name)}</span><span class="mono" style="color:#8dffbe;font-size:10.5px;">${esc(c.type)}</span></div>`;
    }).join("") || `<div class="erd-row" style="color:var(--muted);">컬럼 없음</div>`;

    const relHtml = m.relationships.length
      ? `<div style="padding:5px 12px;border-top:1px dashed #243247;font-size:10.5px;color:#e0aaff;"> ${m.relationships.map(r => `${esc(r.name)}→${esc(r.target)}`).join(", ")}</div>`
      : "";

    card.innerHTML = `
      <div class="erd-head">
        <div>
          <div class="erd-title">${esc(m.name)}</div>
          <div class="erd-table-name mono">TABLE: ${esc(m.tablename)}</div>
        </div>
        <span class="mini-chip model-chip">${m.columns.length}열</span>
      </div>
      <div class="erd-cols">${rowsHtml}</div>
      ${relHtml}
      <div class="erd-foot mono"><span>${esc(m.file)}:${m.line}</span><span style="color:var(--cyan);">클릭: 상세 보기</span></div>
    `;

    let moved = false;
    card.onmousedown = (e) => {
      e.stopPropagation();
      moved = false;
      DRAG_NODE = { kind: "erd", id: m.id, el: card, startX: e.clientX, startY: e.clientY, origX: pos.x, origY: pos.y, onMove: () => { moved = true; } };
    };
    card.onclick = (e) => {
      e.stopPropagation();
      if (!moved) { SELECTED_ERD_MODEL = m.id; selectFile(m.file, m.line); drawErdEdges(); }
    };
    nodesEl.appendChild(card);
  });

  applyCamera("erd");
  requestAnimationFrame(drawErdEdges);
}

function drawErdEdges() {
  if (MODE !== "erd" || !DATA) return;
  const svg = document.getElementById("erdEdges");
  const boxes = {};
  document.querySelectorAll("#erdNodes .erd-card").forEach(el => {
    const p = NODE_POS.erd[el.dataset.modelId] || { x: 0, y: 0 };
    boxes[el.dataset.modelId] = { x: p.x, y: p.y, w: el.offsetWidth || 286, h: el.offsetHeight || 160 };
  });

  const defs = `
    <defs>
      <marker id="arr-fk" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#00E676" /></marker>
      <marker id="arr-rel" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#E040FB" /></marker>
    </defs>
  `;
  let html = "";
  (DATA.erd_edges || []).forEach(e => {
    const a = boxes[e.from], b = boxes[e.to];
    if (!a || !b) return;
    const d = makeCurvePath(a, b);
    const dim = SELECTED_ERD_MODEL && e.from !== SELECTED_ERD_MODEL && e.to !== SELECTED_ERD_MODEL;
    const mx = ((a.x + a.w/2) + (b.x + b.w/2)) / 2;
    const my = ((a.y + a.h/2) + (b.y + b.h/2)) / 2 - 8;
    html += `
      <path class="erd-edge ${e.kind === "rel" ? "rel" : ""} ${dim ? "dim" : ""}" d="${d}" marker-end="${e.kind === "rel" ? "url(#arr-rel)" : "url(#arr-fk)"}" />
      <g opacity="${dim ? 0.2 : 0.95}">
        <rect x="${mx - 68}" y="${my - 11}" width="136" height="18" rx="5" fill="#0a0f18" stroke="${e.kind === "rel" ? "#E040FB" : "#00E676"}" stroke-width="1" />
        <text x="${mx}" y="${my + 2}" text-anchor="middle" fill="#e2e8f0" font-size="10" font-family="ui-monospace,monospace">${esc(e.label.slice(0, 22))}</text>
      </g>
    `;
  });
  svg.innerHTML = defs + html;
}

/* ------------------ 카메라 & SVG 곡선 ------------------ */
function applyCamera(kind) {
  const world = document.getElementById(kind === "erd" ? "erdWorld" : "canvasWorld");
  const c = CAMS[kind];
  world.style.transform = `translate(${c.x}px, ${c.y}px) scale(${c.zoom})`;
}
function zoomWorld(kind, factor) { CAMS[kind].zoom = Math.min(1.8, Math.max(0.4, CAMS[kind].zoom * factor)); applyCamera(kind); }
function resetWorldView(kind) { CAMS[kind] = kind === "erd" ? { x: 28, y: 66, zoom: 0.95 } : { x: 24, y: 58, zoom: 0.9 }; applyCamera(kind); }
function resetNodePositions(kind) {
  NODE_POS[kind] = {};
  localStorage.removeItem(keyPrefix() + "::pos_" + kind);
  if (kind === "erd") { ensureErdPositions(DATA.models || []); renderErdMode(); }
  else { ensureCanvasPositions(visibleFiles()); renderCanvasMode(); }
  applyHighlightState();
  showToast("카드를 보기 좋게 자동 정렬했습니다.");
}

function makeCurvePath(a, b) {
  const aCx = a.x + a.w / 2, bCx = b.x + b.w / 2;
  const aCy = a.y + a.h / 2, bCy = b.y + b.h / 2;
  if (Math.abs(aCx - bCx) < 48) {
    const x1 = a.x + a.w, x2 = b.x + b.w;
    const bend = Math.max(46, Math.min(95, Math.abs(bCy - aCy) * 0.35));
    return `M ${x1} ${aCy} C ${x1 + bend} ${aCy}, ${x2 + bend} ${bCy}, ${x2} ${bCy}`;
  }
  const x1 = bCx >= aCx ? a.x + a.w : a.x;
  const x2 = bCx >= aCx ? b.x : b.x + b.w;
  const dx = Math.max(48, Math.abs(x2 - x1) * 0.45);
  return `M ${x1} ${aCy} C ${bCx >= aCx ? x1 + dx : x1 - dx} ${aCy}, ${bCx >= aCx ? x2 - dx : x2 + dx} ${bCy}, ${x2} ${bCy}`;
}

function renderSvgEdges(svg, boxes) {
  const defs = `
    <defs>
      <marker id="arr-dim" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#4b5d78" /></marker>
      <marker id="arr-neon" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#00E5FF" /></marker>
    </defs>
  `;
  let pathsHtml = "";
  const hasSelection = Boolean(SELECTED_FILE);
  const hasTrace = Boolean(ACTIVE_TRACE);

  DATA.edges.forEach(e => {
    const a = boxes[e.from], b = boxes[e.to];
    if (!a || !b) return;
    let cls = "edge-line", marker = "url(#arr-dim)";
    if (hasTrace) cls += " dim";
    else if (hasSelection) {
      if (e.from === SELECTED_FILE || e.to === SELECTED_FILE) { cls += " active"; marker = "url(#arr-neon)"; }
      else cls += " dim";
    }
    pathsHtml += `<path class="${cls}" d="${makeCurvePath(a, b)}" marker-end="${marker}" />`;
  });

  if (hasTrace && ACTIVE_TRACE.trace.length > 1) {
    const steps = ACTIVE_TRACE.trace;
    for (let i = 0; i < steps.length - 1; i++) {
      const a = boxes[steps[i].file], b = boxes[steps[i + 1].file];
      if (!a || !b) continue;
      const pid = `tp_${MODE}_${i}`;
      const activeHop = (TRACE_STEP_IDX === -1 || i < TRACE_STEP_IDX);
      pathsHtml += `
        <path id="${pid}" class="edge-trace" d="${makeCurvePath(a, b)}" style="opacity:${activeHop ? 1 : 0.28};" marker-end="url(#arr-neon)" />
        ${activeHop ? `<circle r="5" fill="#ffffff" style="filter:drop-shadow(0 0 8px #00E5FF);"><animateMotion dur="1.35s" repeatCount="indefinite" begin="${i * 0.25}s"><mpath href="#${pid}" /></animateMotion></circle>` : ""}
      `;
    }
  }
  svg.innerHTML = defs + pathsHtml;
}

/* ------------------ 선택 / 검색 / 변경 필터 강조 ------------------ */
function applyHighlightState() {
  if (!DATA) return;
  const q = document.getElementById("searchBox").value.trim().toLowerCase();

  if (MODE === "erd") {
    const cards = document.querySelectorAll("#erdNodes .erd-card");
    const neighbors = new Set(SELECTED_ERD_MODEL ? [SELECTED_ERD_MODEL] : []);
    if (SELECTED_ERD_MODEL) {
      (DATA.erd_edges || []).forEach(e => {
        if (e.from === SELECTED_ERD_MODEL) neighbors.add(e.to);
        if (e.to === SELECTED_ERD_MODEL) neighbors.add(e.from);
      });
    }
    cards.forEach(c => {
      c.classList.remove("selected", "dim");
      const mid = c.dataset.modelId;
      const mObj = (DATA.models || []).find(x => x.id === mid);
      const fObj = DATA.files.find(x => x.path === c.dataset.file);
      if (SELECTED_ERD_MODEL) {
        if (mid === SELECTED_ERD_MODEL) c.classList.add("selected");
        else if (!neighbors.has(mid)) c.classList.add("dim");
      } else if (ONLY_CHANGED && fObj && getFileDiff(fObj).status === "same") c.classList.add("dim");
      else if (q && mObj && !JSON.stringify(mObj).toLowerCase().includes(q)) c.classList.add("dim");
    });
    drawErdEdges();
    return;
  }

  const container = MODE === "lane" ? "#laneView" : "#canvasView";
  const cards = document.querySelectorAll(`${container} .node-card`);
  cards.forEach(c => {
    c.classList.remove("dim", "connected", "selected", "trace-focus");
    const oldBadge = c.querySelector(".trace-step-badge");
    if (oldBadge) oldBadge.remove();
  });

  if (ACTIVE_TRACE) {
    const traceFiles = ACTIVE_TRACE.trace.map(s => s.file);
    cards.forEach(c => {
      const idx = traceFiles.indexOf(c.dataset.file);
      if (idx === -1) c.classList.add("dim");
      else {
        c.classList.add(TRACE_STEP_IDX === idx ? "trace-focus" : "connected");
        const b = document.createElement("div");
        b.className = "trace-step-badge";
        b.textContent = String(idx + 1);
        c.appendChild(b);
      }
    });
  } else if (SELECTED_FILE) {
    const fObj = DATA.files.find(f => f.path === SELECTED_FILE);
    const neighbors = new Set([SELECTED_FILE]);
    if (fObj) {
      fObj.out_links.forEach(e => neighbors.add(e.to));
      fObj.in_links.forEach(e => neighbors.add(e.from));
    }
    cards.forEach(c => {
      const fp = c.dataset.file;
      if (fp === SELECTED_FILE) c.classList.add("selected");
      else if (neighbors.has(fp)) c.classList.add("connected");
      else c.classList.add("dim");
    });
  } else if (ONLY_CHANGED || q) {
    cards.forEach(c => {
      const fObj = DATA.files.find(f => f.path === c.dataset.file);
      const passChanged = !ONLY_CHANGED || (fObj && getFileDiff(fObj).status !== "same");
      const passSearch = !q || (fObj && JSON.stringify(fObj).toLowerCase().includes(q));
      c.classList.add((passChanged && passSearch) ? "connected" : "dim");
    });
  }

  if (MODE === "lane") drawLaneEdges();
  else drawCanvasEdges();
}

function applyFilters() { applyHighlightState(); }

/* ------------------ 우측 상세 패널 (3탭: 기능·연결 / 코드·주석 / 원리·의도) ------------------ */
function selectFile(filePath, focusLine = 0) {
  SELECTED_FILE = filePath;
  document.getElementById("drawer").classList.remove("closed");
  renderDrawer(focusLine);
  applyHighlightState();
  setTimeout(() => { if (MODE === "lane") drawLaneEdges(); }, 220);
}

function closeDrawer() {
  SELECTED_FILE = null;
  SELECTED_ERD_MODEL = null;
  document.getElementById("drawer").classList.add("closed");
  applyHighlightState();
  setTimeout(() => { if (MODE === "lane") drawLaneEdges(); }, 220);
}

function onBgClick(e) {
  if (e.target.closest(".node-card") || e.target.closest(".erd-card") || e.target.closest(".canvas-controls") || e.target.closest(".trace-dock")) return;
  if (SELECTED_FILE || SELECTED_ERD_MODEL) closeDrawer();
}

function setDrawerTab(tab, focusLine = 0) {
  DRAWER_TAB = tab;
  document.getElementById("dtabInfo").classList.toggle("active", tab === "info");
  document.getElementById("dtabCode").classList.toggle("active", tab === "code");
  document.getElementById("dtabPrinciple").classList.toggle("active", tab === "principle");
  renderDrawer(focusLine);
}

const SHOW_HINTS_KEY = "codemap_show_hints";
const DRAWER_WIDTH_KEY = "codemap_drawer_width";
const DRAWER_WIDTH_DEFAULT = 455;
const DRAWER_WIDTH_MIN = 360;
const DRAWER_WIDTH_MAX_PX = 900;
const DRAWER_WIDTH_MAX_VW = 0.60;
let DRAWER_WIDTH = DRAWER_WIDTH_DEFAULT;
let DRAWER_RESIZE = null;

function initShowHints() {
  try {
    const saved = localStorage.getItem(SHOW_HINTS_KEY);
    if (saved === "1") SHOW_HINTS = true;
    else if (saved === "0") SHOW_HINTS = false;
  } catch {}
}

function toggleCodeHints() {
  SHOW_HINTS = !SHOW_HINTS;
  try { localStorage.setItem(SHOW_HINTS_KEY, SHOW_HINTS ? "1" : "0"); } catch {}
  renderDrawer();
}

function drawerWidthBounds() {
  const vw = window.innerWidth || 1024;
  const maxW = Math.min(DRAWER_WIDTH_MAX_PX, Math.floor(vw * DRAWER_WIDTH_MAX_VW));
  const minW = Math.min(DRAWER_WIDTH_MIN, Math.max(240, Math.floor(vw * 0.92)));
  return { minW: Math.min(minW, maxW), maxW: Math.max(minW, maxW) };
}

function clampDrawerWidth(w) {
  const { minW, maxW } = drawerWidthBounds();
  return Math.round(Math.max(minW, Math.min(maxW, w)));
}

function applyDrawerWidth(w, persist = false) {
  DRAWER_WIDTH = clampDrawerWidth(w);
  document.documentElement.style.setProperty("--drawer-width", DRAWER_WIDTH + "px");
  if (persist) {
    try { localStorage.setItem(DRAWER_WIDTH_KEY, String(DRAWER_WIDTH)); } catch {}
  }
}

function resetDrawerWidth() {
  applyDrawerWidth(DRAWER_WIDTH_DEFAULT, true);
  setTimeout(() => { if (MODE === "lane") drawLaneEdges(); }, 220);
}

function initDrawerResize() {
  try {
    const saved = localStorage.getItem(DRAWER_WIDTH_KEY);
    if (saved) {
      const n = parseInt(saved, 10);
      if (Number.isFinite(n)) DRAWER_WIDTH = n;
    }
  } catch {}
  applyDrawerWidth(DRAWER_WIDTH, false);

  const handle = document.getElementById("drawerResizer");
  const drawer = document.getElementById("drawer");
  if (!handle || !drawer) return;

  handle.addEventListener("pointerdown", (e) => {
    if (drawer.classList.contains("closed")) return;
    e.preventDefault();
    e.stopPropagation();
    handle.setPointerCapture(e.pointerId);
    drawer.classList.add("resizing");
    document.body.classList.add("drawer-resizing");
    DRAWER_RESIZE = { startX: e.clientX, startW: drawer.getBoundingClientRect().width };
  });
  handle.addEventListener("pointermove", (e) => {
    if (!DRAWER_RESIZE) return;
    const next = DRAWER_RESIZE.startW + (DRAWER_RESIZE.startX - e.clientX);
    applyDrawerWidth(next, false);
    if (MODE === "lane") drawLaneEdges();
  });
  const endResize = (e) => {
    if (!DRAWER_RESIZE) return;
    DRAWER_RESIZE = null;
    drawer.classList.remove("resizing");
    document.body.classList.remove("drawer-resizing");
    try { handle.releasePointerCapture(e.pointerId); } catch {}
    applyDrawerWidth(DRAWER_WIDTH, true);
    if (MODE === "lane") drawLaneEdges();
  };
  handle.addEventListener("pointerup", endResize);
  handle.addEventListener("pointercancel", endResize);
  handle.addEventListener("dblclick", (e) => {
    e.preventDefault();
    e.stopPropagation();
    resetDrawerWidth();
  });
}


async function fetchFileBundle(filePath) {
  if (!CODE_CACHE[filePath]) {
    const res = await fetch("/api/file?path=" + encodeURIComponent(filePath));
    if (!res.ok) return null;
    CODE_CACHE[filePath] = await res.json();
  }
  return CODE_CACHE[filePath];
}

async function renderDrawer(focusLine = 0) {
  if (!SELECTED_FILE || !DATA) return;
  const f = DATA.files.find(x => x.path === SELECTED_FILE);
  if (!f) return;

  document.getElementById("dPath").textContent = f.path;
  const dir = f.dir === "." ? "/" : f.dir;
  const bits = [`${dir} · ${f.lines}줄`];
  if (f.role_label) bits.push(f.role_label);
  const diff = getFileDiff(f);
  if (diff.status === "new" || diff.status === "mod") bits.push(diff.label);
  const metaEl = document.getElementById("dMeta");
  if (metaEl) metaEl.textContent = bits.join(" · ");
  document.getElementById("dRoleDesc").textContent = f.role_desc;

  if (DRAWER_TAB === "code") { await renderCodeTab(f.path, focusLine); return; }
  if (DRAWER_TAB === "principle") { await renderPrincipleTab(f.path); return; }

  // 탭 1: 기존 ' 기능·연결' (100% 유지)
  const body = document.getElementById("drawerBody");
  let html = "";
  if (f.syntax_error) html += `<div class="sec-box" style="border-color:var(--red);color:#ff9b9b;"> ${esc(f.syntax_error)}</div>`;

  html += `<div class="sec-box">
    <div class="sec-title"><span> 지도 연결 관계</span><span>입 ${f.in_links.length} · 출 ${f.out_links.length}</span></div>
    <div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;">⬅ 이 파일을 불러 쓰는 곳:</div>
    <div style="margin-bottom:8px;">
      ${f.in_links.length ? f.in_links.map(e => `<span class="link-pill mono" onclick="selectFile('${esc(e.from)}')">${esc(e.from)} <small style="color:var(--cyan);">(${esc(e.label)})</small></span>`).join("") : '<span style="font-size:11.5px;color:#556680;">없음 (최상위 진입점)</span>'}
    </div>
    <div style="font-size:11.5px;color:var(--muted);margin-bottom:4px;"> 이 파일이 가져다 쓰는 곳:</div>
    <div>
      ${f.out_links.length ? f.out_links.map(e => `<span class="link-pill mono" onclick="selectFile('${esc(e.to)}')">${esc(e.to)} <small style="color:var(--green);">(${esc(e.label)})</small></span>`).join("") : '<span style="font-size:11.5px;color:#556680;">없음 (말단 모듈)</span>'}
    </div>
  </div>`;

  if (f.endpoints.length) {
    html += `<div class="sec-box">
      <div class="sec-title"><span> API 입구 (${f.endpoints.length}개)</span><span style="color:var(--cyan);">흐름 추적 가능</span></div>
      ${f.endpoints.map(ep => `
        <div style="padding:8px;border:1px solid #223045;border-radius:8px;margin-bottom:8px;background:#0d131d;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong class="mono" style="color:var(--cyan);font-size:12px;">${esc(ep.method)} ${esc(ep.full_path)}</strong>
            <div style="display:flex;gap:4px;">
              <button class="btn btn-neon" style="padding:3px 7px;font-size:11px;" onclick="startTraceById('${esc(ep.id)}')"> 추적</button>
              <button class="btn" style="padding:3px 7px;font-size:11px;" onclick="jumpCode('${esc(f.path)}', ${ep.line})">코드</button>
            </div>
          </div>
          <div style="font-size:11.5px;color:#cbd5e1;margin-top:4px;">${esc(ep.summary_ko)}</div>
          <div style="font-size:11px;color:var(--muted);margin-top:3px;">응답: <span class="mono">${esc(ep.response)}</span></div>
        </div>
      `).join("")}
    </div>`;
  }

  if (f.models.length) {
    html += `<div class="sec-box">
      <div class="sec-title"><span> DB 테이블 모델 (${f.models.length}개)</span><a style="color:var(--green);cursor:pointer;" onclick="setMode('erd')">ERD로 보기 →</a></div>
      ${f.models.map(m => `
        <div style="margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="color:var(--green);">${esc(m.name)} <span class="mono" style="color:var(--muted);font-size:11.5px;">(${esc(m.tablename)})</span></strong>
            <button class="btn" style="padding:2px 7px;font-size:11px;" onclick="jumpCode('${esc(f.path)}', ${m.line})">코드:${m.line}</button>
          </div>
          <table class="mini-table">
            <thead><tr><th>컬럼</th><th>타입</th><th>제약</th></tr></thead>
            <tbody>
              ${m.columns.map(c => `<tr><td class="mono">${esc(c.name)}</td><td class="mono" style="color:#8dffbe;">${esc(c.type)}</td><td>${esc(c.flags.join(", ") || "-")}</td></tr>`).join("")}
            </tbody>
          </table>
        </div>
      `).join("")}
    </div>`;
  }

  if (f.schemas.length) {
    html += `<div class="sec-box">
      <div class="sec-title"><span> 입출력 스키마 (${f.schemas.length}개)</span></div>
      ${f.schemas.map(sc => `
        <div style="margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="color:var(--gold);">${esc(sc.name)}</strong>
            <button class="btn" style="padding:2px 7px;font-size:11px;" onclick="jumpCode('${esc(f.path)}', ${sc.line})">코드:${sc.line}</button>
          </div>
          <table class="mini-table">
            <thead><tr><th>필드</th><th>타입</th><th>필수</th></tr></thead>
            <tbody>
              ${sc.fields.map(fl => `<tr><td class="mono">${esc(fl.name)}</td><td class="mono" style="color:#ffe97d;">${esc(fl.type)}</td><td>${esc(fl.required)}</td></tr>`).join("")}
            </tbody>
          </table>
        </div>
      `).join("")}
    </div>`;
  }

  if (f.functions.length) {
    html += `<div class="sec-box">
      <div class="sec-title"><span> 내부 함수 (${f.functions.length}개)</span></div>
      ${f.functions.map(fn => `
        <div style="display:flex;justify-content:space-between;align-items:center;padding:5px 0;border-bottom:1px solid #1c2536;">
          <span class="mono" style="font-size:11.5px;color:#ffd29d;">${fn.is_async ? "async " : ""}${esc(fn.name)}(${esc(fn.params.join(", "))})</span>
          <button class="btn" style="padding:2px 7px;font-size:11px;" onclick="jumpCode('${esc(f.path)}', ${fn.line})">L${fn.line}</button>
        </div>
      `).join("")}
    </div>`;
  }

  body.innerHTML = html;
}

function jumpCode(filePath, line) {
  SELECTED_FILE = filePath;
  document.getElementById("drawer").classList.remove("closed");
  setDrawerTab("code", line);
}

/* ------------------ 탭 2: 기존 ' 코드·주석' (100% 유지) ------------------ */
async function renderCodeTab(filePath, focusLine = 0) {
  const body = document.getElementById("drawerBody");
  if (!CODE_CACHE[filePath]) {
    body.innerHTML = `<div style="color:var(--muted);padding:20px;text-align:center;">코드와 초보자 주석을 불러오는 중...</div>`;
  }
  const bundle = await fetchFileBundle(filePath);
  if (!bundle) { body.innerHTML = `<div style="color:var(--red);">파일을 읽을 수 없습니다.</div>`; return; }

  const { content, hints } = bundle;
  const lines = content.split("\n");
  const hintCount = Object.keys(hints || {}).length;

  body.innerHTML = `
    <div class="code-toolbar">
      <button class="btn ${SHOW_HINTS ? "btn-gold" : ""}" onclick="toggleCodeHints()">
        초보자 주석 ${SHOW_HINTS ? "ON" : "OFF"} (${hintCount}줄 해설)
      </button>
      <span style="font-size:11px;color:var(--muted);"> 시크릿 자동 마스킹</span>
    </div>
    <div class="code-box mono">
      ${lines.map((ln, idx) => {
        const n = idx + 1;
        const hint = (SHOW_HINTS && hints) ? hints[String(n)] : "";
        return `<div class="cline ${n === focusLine ? "hl" : ""}" id="CL${n}"><span class="cln">${n}</span><span class="clc">${esc(ln)}</span></div>` +
               (hint ? `<div class="code-hint">${esc(hint)}</div>` : "");
      }).join("")}
    </div>
  `;
  if (focusLine) {
    const el = document.getElementById("CL" + focusLine);
    if (el) el.scrollIntoView({ block: "center" });
  }
}

/* ------------------ [NEW] 탭 3: ' 원리·의도' 가이드 ------------------ */
async function renderPrincipleTab(filePath) {
  const body = document.getElementById("drawerBody");
  if (!CODE_CACHE[filePath]) {
    body.innerHTML = `<div style="color:var(--muted);padding:20px;text-align:center;">이 파일의 설계 의도와 동작 원리를 분석하는 중...</div>`;
  }
  const bundle = await fetchFileBundle(filePath);
  if (!bundle || !bundle.principles) {
    body.innerHTML = `<div style="color:var(--red);">원리 분석 정보를 불러올 수 없습니다.</div>`;
    return;
  }

  const p = bundle.principles;
  const di = p.design_intent;
  let html = "";

  // 1) 개발자의 설계 의도 ("왜 이렇게 짰을까?")
  html += `
    <div class="intent-hero">
      <div style="font-size:11px;font-weight:800;color:#f0abfc;margin-bottom:4px;"> 개발자의 설계 의도 · 왜 이 파일이 존재할까?</div>
      <div class="intent-title">${esc(di.headline)}</div>
      <div class="intent-analogy"> <b>쉬운 비유:</b> ${esc(di.analogy)}</div>
      <div class="intent-why"> <b>분리한 이유:</b> ${esc(di.why_separate)}</div>
      ${di.collaboration ? `<div style="font-size:11.5px;color:#93c5fd;margin-top:7px;padding-top:7px;border-top:1px solid rgba(255,255,255,0.1);">${esc(di.collaboration)}</div>` : ""}
    </div>
  `;

  // 2) 실제 실행 순서 (위→아래가 아닌 진짜 점프 흐름)
  if (p.execution_flow && p.execution_flow.length) {
    html += `
      <div class="sec-box">
        <div class="sec-title"><span>▶ 이 파일이 실제로 움직이는 순서</span><span style="color:var(--cyan);">클릭 시 코드 이동</span></div>
        ${p.execution_flow.map(st => `
          <div class="exec-step" onclick="jumpCode('${esc(filePath)}', ${st.line})">
            <div class="exec-num">${st.step}</div>
            <div style="min-width:0;flex:1;">
              <div style="display:flex;justify-content:space-between;gap:6px;">
                <strong style="font-size:12px;color:#fff;">${esc(st.title)}</strong>
                <span class="mono" style="font-size:10.5px;color:var(--cyan);">L${st.line} →</span>
              </div>
              <div style="font-size:11.5px;color:#b8c7dc;margin-top:2px;line-height:1.45;">${esc(st.desc)}</div>
            </div>
          </div>
        `).join("")}
      </div>
    `;
  }

  // 3) 이 파일에 등장한 핵심 원리 카드 (자동 감지 교과서)
  html += `
    <div class="sec-box">
      <div class="sec-title"><span> 이 파일에 쓰인 파이썬·백엔드 원리 (${p.concepts.length}개 감지)</span></div>
      ${p.concepts.length ? p.concepts.map(c => `
        <div class="concept-card">
          <div class="concept-head">
            <strong style="font-size:12.5px;color:#ffffff;">${esc(c.title)}</strong>
            <span class="concept-tag">${esc(c.tag)}</span>
          </div>
          <div class="concept-sub"><b> 쉬운 비유:</b> ${esc(c.analogy)}</div>
          <div class="concept-sub"><b> 왜 이렇게 짰을까:</b> ${esc(c.why)}</div>
          <div class="concept-how">
            <div style="font-weight:800;color:var(--cyan);margin-bottom:3px;"> 내부 동작 3단계</div>
            ${c.how.map(h => `<div>${esc(h)}</div>`).join("")}
          </div>
          <div style="margin-top:5px;">
            <span style="font-size:10.5px;color:var(--muted);"> 이 파일 적용 위치:</span>
            ${c.lines.map(ln => `<span class="line-jump mono" onclick="jumpCode('${esc(filePath)}', ${ln})">${ln}번 줄</span>`).join("")}
          </div>
        </div>
      `).join("") : `<div style="font-size:12px;color:var(--muted);">감지된 특수 문법이 적은 단순한 파일입니다. 상단 ' 원리 도감'에서 기본 문법을 확인해 보세요.</div>`}
    </div>
  `;

  // 4) What-If 역발상 사고 카드
  if (p.what_ifs && p.what_ifs.length) {
    html += `
      <div class="sec-box">
        <div class="sec-title"><span> 이 코드가 없으면 어떤 사고가 날까? (What-If)</span><span style="color:#ff8a80;">${p.what_ifs.length}건</span></div>
        ${p.what_ifs.map(w => `
          <div class="whatif-card ${w.level === 'med' ? 'med' : ''}" onclick="jumpCode('${esc(filePath)}', ${w.line})">
            <div style="display:flex;justify-content:space-between;gap:6px;margin-bottom:4px;">
              <strong style="font-size:12px;color:#ffffff;"> ${esc(w.trigger)}</strong>
              <span class="mono" style="font-size:10.5px;color:#ffd180;">L${w.line} →</span>
            </div>
            <div style="font-size:11.5px;color:#f1f5f9;line-height:1.5;">${esc(w.consequence)}</div>
            <div class="mono" style="font-size:10.5px;color:#94a3b8;margin-top:5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">대상 코드: ${esc(w.snippet)}</div>
          </div>
        `).join("")}
      </div>
    `;
  }

  body.innerHTML = html;
}

/* ------------------ [NEW] ' 파이썬·백엔드 6대 원리 도감' 모달 ------------------ */
async function openGlossary() {
  document.getElementById("glossaryBg").classList.add("open");
  const body = document.getElementById("glossaryBody");
  body.innerHTML = `<div style="text-align:center;padding:30px;color:var(--muted);">내 프로젝트 코드에서 실제 예시를 수집하는 중...</div>`;

  const res = await fetch("/api/glossary");
  const list = await res.json();

  body.innerHTML = `<div class="gloss-grid">` + list.map(ch => `
    <div class="gloss-card" style="--g-color:${esc(ch.color)};">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
        <strong style="font-size:14px;color:#fff;"><span style="color:${esc(ch.color)};margin-right:6px;">${esc(ch.num)}.</span>${esc(ch.title)}</strong>
        <span class="concept-tag" style="color:${esc(ch.color)};border-color:${esc(ch.color)}66;background:${esc(ch.color)}1a;">${esc(ch.badge)}</span>
      </div>
      <div class="concept-sub"><b> 한 줄 비유:</b> ${esc(ch.analogy)}</div>
      <div class="concept-sub"><b> 왜 쓰나요?:</b> ${esc(ch.why)}</div>
      <div class="concept-how">
        ${ch.points.map(pt => `<div>• ${esc(pt)}</div>`).join("")}
      </div>
      <div style="margin-top:8px;">
        <div style="font-size:11px;font-weight:800;color:var(--cyan);margin-bottom:4px;"> 지금 내 프로젝트에서 실제로 쓰인 곳 (클릭하면 이동)</div>
        ${ch.examples.length ? ch.examples.map(ex => `
          <div class="gloss-ex mono" onclick="closeGlossary(); jumpCode('${esc(ex.file)}', ${ex.line});">
            <div style="color:#69f0ae;font-size:10.5px;">${esc(ex.file)} : ${ex.line}번 줄</div>
            <div style="color:#e2e8f0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(ex.code)}</div>
          </div>
        `).join("") : `<div style="font-size:11px;color:var(--muted);">아직 이 프로젝트에 이 문법이 등장하지 않았습니다.</div>`}
      </div>
    </div>
  `).join("") + `</div>`;
}

function closeGlossary() {
  document.getElementById("glossaryBg").classList.remove("open");
}

/* ------------------ API 1개 요청 경로 애니메이션 추적 ------------------ */
function onApiSelectChange(epId) { if (!epId) clearTrace(); else startTraceById(epId); }

function startTraceById(epId) {
  const ep = DATA.endpoints.find(e => e.id === epId);
  if (!ep) return;
  if (MODE === "erd") setMode("lane");
  ACTIVE_TRACE = ep;
  document.getElementById("apiSelect").value = ep.id;
  renderTraceDock();
  playTraceAnimation();
}

function renderTraceDock() {
  const dock = document.getElementById("traceDock");
  if (!ACTIVE_TRACE) { dock.classList.remove("open"); return; }
  dock.classList.add("open");
  document.getElementById("traceTitle").textContent = ` [${ACTIVE_TRACE.method}] ${ACTIVE_TRACE.full_path}`;
  document.getElementById("traceDesc").textContent = ACTIVE_TRACE.summary_ko;

  const nums = ["①","②","③","④","⑤","⑥","⑦","⑧"];
  document.getElementById("traceSteps").innerHTML = ACTIVE_TRACE.trace.map((st, idx) => `
    ${idx > 0 ? '<span class="trace-arrow"></span>' : ''}
    <div class="trace-pill ${TRACE_STEP_IDX === idx ? 'active' : ''}" onclick="focusTraceStep(${idx})">
      <div style="font-size:11.5px;font-weight:800;color:${esc(st.color)};">${nums[idx] || (idx+1)} ${esc(st.title)}</div>
      <div class="mono" style="font-size:11px;color:#e2e8f0;">${esc(st.file)}</div>
      <div style="font-size:10.5px;color:var(--muted);max-width:185px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(st.detail)}</div>
    </div>
  `).join("");
}

function focusTraceStep(idx) {
  if (!ACTIVE_TRACE) return;
  if (TRACE_TIMER) { clearInterval(TRACE_TIMER); TRACE_TIMER = null; }
  TRACE_STEP_IDX = idx;
  renderTraceDock();
  const st = ACTIVE_TRACE.trace[idx];
  if (st) {
    SELECTED_FILE = st.file;
    document.getElementById("drawer").classList.remove("closed");
    renderDrawer(st.line || 0);
  }
  applyHighlightState();
}

function playTraceAnimation() {
  if (!ACTIVE_TRACE || !ACTIVE_TRACE.trace.length) return;
  if (TRACE_TIMER) clearInterval(TRACE_TIMER);
  TRACE_STEP_IDX = 0;
  renderTraceDock();
  applyHighlightState();

  TRACE_TIMER = setInterval(() => {
    TRACE_STEP_IDX++;
    if (TRACE_STEP_IDX >= ACTIVE_TRACE.trace.length) {
      clearInterval(TRACE_TIMER);
      TRACE_TIMER = null;
      TRACE_STEP_IDX = -1;
      renderTraceDock();
      applyHighlightState();
      return;
    }
    renderTraceDock();
    applyHighlightState();
  }, 1050);
}

function clearTrace() {
  if (TRACE_TIMER) { clearInterval(TRACE_TIMER); TRACE_TIMER = null; }
  ACTIVE_TRACE = null;
  TRACE_STEP_IDX = -1;
  document.getElementById("apiSelect").value = "";
  document.getElementById("traceDock").classList.remove("open");
  applyHighlightState();
}

/* ------------------ 캔버스 & ERD 드래그·패닝·줌 ------------------ */
["canvas", "erd"].forEach(kind => {
  const view = document.getElementById(kind + "View");
  view.addEventListener("mousedown", (e) => {
    if (e.target.closest(".node-card") || e.target.closest(".erd-card") || e.target.closest(".canvas-controls")) return;
    PAN_STATE = { kind, view, startX: e.clientX, startY: e.clientY, origX: CAMS[kind].x, origY: CAMS[kind].y };
    view.classList.add("panning");
  });
  view.addEventListener("wheel", (e) => {
    e.preventDefault();
    zoomWorld(kind, e.deltaY < 0 ? 1.08 : 0.92);
  }, { passive: false });
});

window.addEventListener("mousemove", (e) => {
  if (DRAG_NODE) {
    const cam = CAMS[DRAG_NODE.kind];
    const dx = (e.clientX - DRAG_NODE.startX) / cam.zoom;
    const dy = (e.clientY - DRAG_NODE.startY) / cam.zoom;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) DRAG_NODE.onMove();
    const nx = Math.max(10, Math.round(DRAG_NODE.origX + dx));
    const ny = Math.max(10, Math.round(DRAG_NODE.origY + dy));
    NODE_POS[DRAG_NODE.kind][DRAG_NODE.id] = { x: nx, y: ny };
    DRAG_NODE.el.style.left = nx + "px";
    DRAG_NODE.el.style.top = ny + "px";
    if (DRAG_NODE.kind === "erd") drawErdEdges();
    else drawCanvasEdges();
  } else if (PAN_STATE) {
    CAMS[PAN_STATE.kind].x = PAN_STATE.origX + (e.clientX - PAN_STATE.startX);
    CAMS[PAN_STATE.kind].y = PAN_STATE.origY + (e.clientY - PAN_STATE.startY);
    applyCamera(PAN_STATE.kind);
  }
});

window.addEventListener("mouseup", () => {
  if (DRAG_NODE) { savePositions(DRAG_NODE.kind); DRAG_NODE = null; }
  if (PAN_STATE) { PAN_STATE.view.classList.remove("panning"); PAN_STATE = null; }
});

window.addEventListener("resize", () => {
  applyDrawerWidth(DRAWER_WIDTH, false);
  if (MODE === "lane") drawLaneEdges();
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const more = document.getElementById("moreWrap");
    if (more && more.classList.contains("open")) { closeMoreMenu(); return; }
    if (document.getElementById("glossaryBg").classList.contains("open")) closeGlossary();
    else if (ACTIVE_TRACE) clearTrace();
    else if (SELECTED_FILE || SELECTED_ERD_MODEL) closeDrawer();
  }
});
document.addEventListener("click", (e) => {
  const wrap = document.getElementById("moreWrap");
  if (wrap && wrap.classList.contains("open") && !wrap.contains(e.target)) closeMoreMenu();
});

initShowHints();
initDrawerResize();
loadMap(false);
setInterval(pollChanges, 2000);
