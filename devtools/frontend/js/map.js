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
let GLOSSARY_DATA = [];
let GLOSSARY_ACTIVE_ID = "decorator";
let GLOSSARY_HIGHLIGHT = null; // { id, shortTitle, files: Set<string> }
let GLOSSARY_EVENTS_BOUND = false;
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

function syncMoreMenuAria(isOpen) {
  const btn = document.getElementById("btnMore");
  if (btn) btn.setAttribute("aria-expanded", isOpen ? "true" : "false");
}

function toggleMoreMenu(e) {
  if (e) e.stopPropagation();
  const wrap = document.getElementById("moreWrap");
  if (!wrap) return;
  const isOpen = wrap.classList.toggle("open");
  syncMoreMenuAria(isOpen);
}

function closeMoreMenu() {
  const wrap = document.getElementById("moreWrap");
  if (wrap) wrap.classList.remove("open");
  syncMoreMenuAria(false);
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
  if (typeof clearFileEvents === "function") clearFileEvents(false);
  else renderAll();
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

function hasFileChanged(f) {
  if (!f) return false;
  if (typeof resolveCardEvent === "function" && resolveCardEvent(f)) return true;
  return getFileDiff(f).status !== "same";
}

function toggleOnlyChanged() {
  ONLY_CHANGED = !ONLY_CHANGED;
  document.getElementById("btnChanged").classList.toggle("btn-fire", ONLY_CHANGED);
  applyHighlightState();
  if (ONLY_CHANGED) {
    const changedCnt = visibleFiles().filter(hasFileChanged).length;
    showToast(SNAPSHOT
      ? ` 기준점(${SNAPSHOT.savedAt}) 이후 변경된 파일 ${changedCnt}개만 강조합니다.`
      : ` 변경·이벤트가 감지된 파일 ${changedCnt}개만 강조합니다.`);
  }
}

/* file-events:start */
const FILE_EVENT_BLINK_MS = 18000;
const FILE_EVENT_META = {
  added: { title: "새 파일" },
  "code-added": { title: "코드 추가" },
  modified: { title: "코드 수정" },
  error: { title: "문법 오류" },
};
let SCAN_BASELINE = null;
let SCAN_BASELINE_ROOT = "";
let FILE_EVENTS = {};
let LAST_DETECTED_BATCH = [];
let FILE_EVENT_TIMER = null;

function endpointSignatureKey(ep) {
  if (!ep) return "";
  return `${ep.method || ""} ${ep.full_path || ep.raw_path || ep.func_name || ""}`.trim();
}

function buildFileSignature(f) {
  return {
    hash: String((f && f.content_hash) || ""),
    lines: Number(f && f.lines) || 0,
    endpoints: ((f && f.endpoints) || []).map(endpointSignatureKey).filter(Boolean),
    functions: ((f && f.functions) || []).map(fn => String((fn && fn.name) || "")).filter(Boolean),
    models: ((f && f.models) || []).map(m => String((m && m.name) || "")).filter(Boolean),
    schemas: ((f && f.schemas) || []).map(s => String((s && s.name) || "")).filter(Boolean),
    classes: ((f && f.classes) || []).map(c => String((c && c.name) || "")).filter(Boolean),
    syntax_error: Boolean(f && f.syntax_error),
  };
}

function classifyFileChange(prevSig, f, existingEvent = null, now = Date.now()) {
  if (!prevSig) {
    if (f && f.syntax_error) {
      return {
        kind: "error",
        label: "문법 오류",
        tooltip: String(f.syntax_error),
        blinkUntil: now + FILE_EVENT_BLINK_MS * 2,
        acknowledged: false,
        addedEpKeys: [],
      };
    }
    const lines = Number(f && f.lines) || 0;
    return {
      kind: "added",
      label: "새 파일",
      tooltip: lines > 0 ? `새 파일 추가 (+${lines}줄)` : "새 파일 추가",
      blinkUntil: now + FILE_EVENT_BLINK_MS,
      acknowledged: false,
      addedEpKeys: ((f && f.endpoints) || []).map(endpointSignatureKey).filter(Boolean),
    };
  }

  if (f && f.syntax_error) {
    return {
      kind: "error",
      label: "문법 오류",
      tooltip: String(f.syntax_error),
      blinkUntil: now + FILE_EVENT_BLINK_MS * 2,
      acknowledged: false,
      addedEpKeys: [],
    };
  }

  if (existingEvent && existingEvent.kind === "added" && !existingEvent.acknowledged) {
    const lines = Number(f && f.lines) || 0;
    return {
      kind: "added",
      label: "새 파일",
      tooltip: lines > 0 ? `새 파일 추가 (+${lines}줄)` : "새 파일 추가",
      blinkUntil: now + FILE_EVENT_BLINK_MS,
      acknowledged: false,
      addedEpKeys: ((f && f.endpoints) || []).map(endpointSignatureKey).filter(Boolean),
    };
  }

  const prevEps = new Set(prevSig.endpoints || []);
  const prevFns = new Set(prevSig.functions || []);
  const prevModels = new Set(prevSig.models || []);
  const prevSchemas = new Set(prevSig.schemas || []);

  const curEps = ((f && f.endpoints) || []).map(endpointSignatureKey).filter(Boolean);
  const addedEpKeys = curEps.filter(k => !prevEps.has(k));
  const addedFnCnt = ((f && f.functions) || []).filter(fn => fn && fn.name && !prevFns.has(fn.name)).length;
  const addedModelCnt = ((f && f.models) || []).filter(m => m && m.name && !prevModels.has(m.name)).length;
  const addedSchemaCnt = ((f && f.schemas) || []).filter(s => s && s.name && !prevSchemas.has(s.name)).length;
  const lineDelta = (Number(f && f.lines) || 0) - (Number(prevSig.lines) || 0);

  if (addedEpKeys.length > 0 || addedModelCnt > 0 || addedSchemaCnt > 0 || addedFnCnt > 0 || lineDelta > 0) {
    let label = lineDelta > 0 ? `코드 +${lineDelta}줄` : "코드 추가";
    const details = [];
    if (addedEpKeys.length) { label = `API +${addedEpKeys.length}`; details.push(`API +${addedEpKeys.length}`); }
    else if (addedModelCnt) { label = `모델 +${addedModelCnt}`; }
    else if (addedSchemaCnt) { label = `스키마 +${addedSchemaCnt}`; }
    else if (addedFnCnt) { label = `함수 +${addedFnCnt}`; }
    if (addedModelCnt) details.push(`모델 +${addedModelCnt}`);
    if (addedSchemaCnt) details.push(`스키마 +${addedSchemaCnt}`);
    if (addedFnCnt) details.push(`함수 +${addedFnCnt}`);
    if (lineDelta > 0) details.push(`+${lineDelta}줄`);
    return {
      kind: "code-added",
      label,
      tooltip: `새 코드 추가 (${details.join(" · ") || label})`,
      blinkUntil: now + FILE_EVENT_BLINK_MS,
      acknowledged: false,
      addedEpKeys,
    };
  }

  const modLabel = lineDelta < 0 ? `수정 ${lineDelta}줄` : "코드 수정";
  return {
    kind: "modified",
    label: modLabel,
    tooltip: lineDelta < 0 ? `코드 수정 (${lineDelta}줄)` : "기존 코드 수정",
    blinkUntil: now + FILE_EVENT_BLINK_MS,
    acknowledged: false,
    addedEpKeys: [],
  };
}

function fileEventStorageKey(rootPath, suffix) {
  const root = rootPath || SCAN_BASELINE_ROOT || (DATA ? DATA.root_path : "default");
  return `codemap_v3::${root}::${suffix}`;
}

function loadFileEventSession(rootPath) {
  const root = rootPath || "default";
  if (SCAN_BASELINE !== null && SCAN_BASELINE_ROOT === root) return;
  SCAN_BASELINE = null;
  FILE_EVENTS = {};
  if (typeof sessionStorage === "undefined") return;
  try {
    const rawBase = sessionStorage.getItem(fileEventStorageKey(root, "scan_baseline"));
    if (rawBase) {
      const parsed = JSON.parse(rawBase);
      if (parsed && typeof parsed === "object") SCAN_BASELINE = parsed;
    }
    const rawEv = sessionStorage.getItem(fileEventStorageKey(root, "file_events"));
    if (rawEv) {
      const parsedEv = JSON.parse(rawEv);
      if (parsedEv && typeof parsedEv === "object") FILE_EVENTS = parsedEv;
    }
  } catch {
    SCAN_BASELINE = null;
    FILE_EVENTS = {};
  }
}

function saveFileEventSession(rootPath) {
  if (typeof sessionStorage === "undefined") return;
  const root = rootPath || SCAN_BASELINE_ROOT || (DATA ? DATA.root_path : "default");
  try {
    if (SCAN_BASELINE) sessionStorage.setItem(fileEventStorageKey(root, "scan_baseline"), JSON.stringify(SCAN_BASELINE));
    sessionStorage.setItem(fileEventStorageKey(root, "file_events"), JSON.stringify(FILE_EVENTS));
  } catch {}
}

function syncFileEventsFromPayload(payload, now = Date.now()) {
  if (!payload || !Array.isArray(payload.files)) return [];
  const rootPath = payload.root_path || "default";
  const files = payload.files;
  loadFileEventSession(rootPath);

  LAST_DETECTED_BATCH = [];
  const nextBaseline = {};
  const presentPaths = new Set();

  if (SCAN_BASELINE && typeof SCAN_BASELINE === "object") {
    files.forEach(f => {
      if (!f || !f.path) return;
      presentPaths.add(f.path);
      const sig = buildFileSignature(f);
      nextBaseline[f.path] = sig;
      const prev = SCAN_BASELINE[f.path];
      if (!prev) {
        const ev = classifyFileChange(null, f, null, now);
        FILE_EVENTS[f.path] = ev;
        LAST_DETECTED_BATCH.push({ path: f.path, name: f.name || f.path, ...ev });
      } else if (prev.hash !== sig.hash || Boolean(prev.syntax_error) !== sig.syntax_error) {
        const ev = classifyFileChange(prev, f, FILE_EVENTS[f.path], now);
        FILE_EVENTS[f.path] = ev;
        LAST_DETECTED_BATCH.push({ path: f.path, name: f.name || f.path, ...ev });
      } else if (f.syntax_error && !FILE_EVENTS[f.path]) {
        FILE_EVENTS[f.path] = classifyFileChange(prev, f, null, now);
      } else if (!f.syntax_error && FILE_EVENTS[f.path] && FILE_EVENTS[f.path].kind === "error") {
        delete FILE_EVENTS[f.path];
      }
    });
    Object.keys(FILE_EVENTS).forEach(fp => {
      if (!presentPaths.has(fp)) delete FILE_EVENTS[fp];
    });
  } else {
    const mtimes = files.map(f => Number(f && f.mtime) || 0).filter(n => n > 0);
    const hasMtimeSpread = mtimes.length > 1 && (Math.max(...mtimes) - Math.min(...mtimes) > 120);
    files.forEach(f => {
      if (!f || !f.path) return;
      const sig = buildFileSignature(f);
      nextBaseline[f.path] = sig;
      if (f.syntax_error) {
        FILE_EVENTS[f.path] = classifyFileChange(sig, f, null, now);
      } else if (hasMtimeSpread && f.mtime_tier === "just" && !(SNAPSHOT && SNAPSHOT.files)) {
        FILE_EVENTS[f.path] = {
          kind: "modified",
          label: "방금 변경",
          tooltip: `최근 변경됨 (${f.mtime_label || "방금"})`,
          blinkUntil: now + FILE_EVENT_BLINK_MS,
          acknowledged: false,
          addedEpKeys: [],
        };
      }
    });
  }

  SCAN_BASELINE = nextBaseline;
  SCAN_BASELINE_ROOT = rootPath;
  saveFileEventSession(rootPath);
  scheduleEventBlinkExpiry();
  return LAST_DETECTED_BATCH;
}

function resolveCardEvent(f, now = Date.now()) {
  if (!f || !f.path) return null;
  if (f.syntax_error) {
    const liveErr = FILE_EVENTS[f.path];
    const blinking = liveErr ? !liveErr.acknowledged : true;
    return {
      kind: "error",
      label: "문법 오류",
      tooltip: String(f.syntax_error),
      blinking,
      addedEpKeys: new Set(),
    };
  }
  const ev = FILE_EVENTS[f.path];
  if (ev && FILE_EVENT_META[ev.kind]) {
    return {
      kind: ev.kind,
      label: ev.label || FILE_EVENT_META[ev.kind].title,
      tooltip: ev.tooltip || ev.label || FILE_EVENT_META[ev.kind].title,
      blinking: !ev.acknowledged && Number(ev.blinkUntil) > now,
      addedEpKeys: new Set(Array.isArray(ev.addedEpKeys) ? ev.addedEpKeys : []),
    };
  }
  if (SNAPSHOT && SNAPSHOT.files) {
    const prev = SNAPSHOT.files[f.path];
    if (!prev) {
      return {
        kind: "added",
        label: "새 파일",
        tooltip: `기준점(${SNAPSHOT.savedAt}) 이후 추가된 파일`,
        blinking: false,
        addedEpKeys: new Set(),
      };
    }
    if (prev.hash !== f.content_hash) {
      const dl = (Number(f.lines) || 0) - (Number(prev.lines) || 0);
      if (dl > 0) {
        return {
          kind: "code-added",
          label: `코드 +${dl}줄`,
          tooltip: `기준점(${SNAPSHOT.savedAt}) 이후 ${dl}줄 추가`,
          blinking: false,
          addedEpKeys: new Set(),
        };
      }
      return {
        kind: "modified",
        label: dl < 0 ? `수정 ${dl}줄` : "코드 수정",
        tooltip: `기준점(${SNAPSHOT.savedAt}) 이후 수정됨`,
        blinking: false,
        addedEpKeys: new Set(),
      };
    }
  }
  return null;
}

function applyCardEventClasses(el, f, now = Date.now()) {
  if (!el || !el.classList) return;
  el.classList.remove("has-file-event", "is-event-blink", "evt-added", "evt-code-added", "evt-modified", "evt-error");
  if (el.dataset) delete el.dataset.fileEvent;
  const ev = f ? resolveCardEvent(f, now) : null;
  if (!ev) return;
  el.classList.add("has-file-event", `evt-${ev.kind}`);
  if (el.dataset) el.dataset.fileEvent = ev.kind;
  if (ev.blinking) el.classList.add("is-event-blink");
}

function syncAllCardEventClasses(now = Date.now()) {
  if (!DATA || !Array.isArray(DATA.files) || typeof document === "undefined") return;
  const byPath = new Map(DATA.files.map(f => [f.path, f]));
  document.querySelectorAll(".node-card, .erd-card").forEach(el => {
    const fp = el.dataset ? el.dataset.file : "";
    applyCardEventClasses(el, byPath.get(fp), now);
  });
}

function scheduleEventBlinkExpiry() {
  if (FILE_EVENT_TIMER) {
    clearTimeout(FILE_EVENT_TIMER);
    FILE_EVENT_TIMER = null;
  }
  const now = Date.now();
  let minUntil = Infinity;
  Object.values(FILE_EVENTS).forEach(ev => {
    if (ev && !ev.acknowledged && Number(ev.blinkUntil) > now) {
      minUntil = Math.min(minUntil, Number(ev.blinkUntil));
    }
  });
  if (Number.isFinite(minUntil)) {
    const delay = Math.max(80, minUntil - now + 40);
    FILE_EVENT_TIMER = setTimeout(() => {
      FILE_EVENT_TIMER = null;
      syncAllCardEventClasses();
      scheduleEventBlinkExpiry();
    }, delay);
  }
}

function acknowledgeFileEvent(filePath) {
  if (!filePath || !FILE_EVENTS[filePath]) return;
  if (!FILE_EVENTS[filePath].acknowledged) {
    FILE_EVENTS[filePath].acknowledged = true;
    FILE_EVENTS[filePath].blinkUntil = 0;
    saveFileEventSession(SCAN_BASELINE_ROOT);
  }
}

function replayFileEventBlinks(now = Date.now()) {
  if (!DATA) return;
  visibleFiles().forEach(f => {
    const cur = FILE_EVENTS[f.path];
    if (cur) {
      cur.acknowledged = false;
      cur.blinkUntil = now + FILE_EVENT_BLINK_MS;
    } else {
      const snapEv = resolveCardEvent(f, now);
      if (snapEv) {
        FILE_EVENTS[f.path] = {
          kind: snapEv.kind,
          label: snapEv.label,
          tooltip: snapEv.tooltip,
          blinkUntil: now + FILE_EVENT_BLINK_MS,
          acknowledged: false,
          addedEpKeys: [],
        };
      }
    }
  });
  saveFileEventSession(SCAN_BASELINE_ROOT);
  syncAllCardEventClasses(now);
  scheduleEventBlinkExpiry();
}

function clearFileEvents(notify = false) {
  FILE_EVENTS = {};
  LAST_DETECTED_BATCH = [];
  if (FILE_EVENT_TIMER) {
    clearTimeout(FILE_EVENT_TIMER);
    FILE_EVENT_TIMER = null;
  }
  saveFileEventSession(SCAN_BASELINE_ROOT);
  renderAll();
  if (notify) showToast("파일 이벤트 강조 표시를 초기화했습니다.");
}

function formatDetectedEventsToast() {
  if (!LAST_DETECTED_BATCH.length) return "";
  const preview = LAST_DETECTED_BATCH.slice(0, 2).map(it => `${it.name} (${it.label})`).join(", ");
  const more = LAST_DETECTED_BATCH.length > 2 ? ` 외 ${LAST_DETECTED_BATCH.length - 2}개` : "";
  return `변경 감지 · ${preview}${more}`;
}

function buildEventSummaryBadgeHtml(now = Date.now()) {
  if (!DATA) return "";
  const counts = { added: 0, "code-added": 0, modified: 0, error: 0 };
  let total = 0;
  visibleFiles().forEach(f => {
    const ev = resolveCardEvent(f, now);
    if (ev && counts[ev.kind] != null) {
      counts[ev.kind]++;
      total++;
    }
  });
  if (!total) return "";
  const items = [];
  if (counts.added) items.push(`<span class="fe-item"><span class="fe-swatch fe-added" aria-hidden="true"></span>새 파일 <b>${counts.added}</b></span>`);
  if (counts["code-added"]) items.push(`<span class="fe-item"><span class="fe-swatch fe-code-added" aria-hidden="true"></span>코드 추가 <b>${counts["code-added"]}</b></span>`);
  if (counts.modified) items.push(`<span class="fe-item"><span class="fe-swatch fe-modified" aria-hidden="true"></span>코드 수정 <b>${counts.modified}</b></span>`);
  if (counts.error) items.push(`<span class="fe-item"><span class="fe-swatch fe-error" aria-hidden="true"></span>오류 <b>${counts.error}</b></span>`);
  const hasSessionEvents = Object.keys(FILE_EVENTS).length > 0;
  return `<span class="file-event-tag" data-file-event-bar="1">${items.join("")}` +
    `<button type="button" class="fe-action-btn" data-replay-file-events="1" title="이벤트가 발생한 파일 위젯 테두리를 다시 점멸합니다">점멸</button>` +
    (hasSessionEvents ? `<button type="button" class="fe-action-btn" data-clear-file-events="1" title="이벤트 테두리 강조를 지웁니다">확인</button>` : "") +
    `</span>`;
}
/* file-events:end */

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

const LIVE_STATUS_META = {
  connecting: { label: "확인 중" },
  connected: { label: "실시간 감시" },
  error: { label: "연결 오류" },
  disconnected: { label: "연결 끊김" },
};
const LIVE_DISCONNECT_THRESHOLD = 2;
const LIVE_POLL_TIMEOUT_MS = 3500;
let LIVE_STATE = "connecting";
let LIVE_FAIL_COUNT = 0;
let LIVE_POLL_IN_FLIGHT = false;

function formatLiveTime(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

function ensureLiveBadgeWidget() {
  const badge = document.getElementById("liveBadge") || document.querySelector(".live-badge");
  if (!badge) return null;
  if (!badge.id) badge.id = "liveBadge";
  if (!badge.hasAttribute("tabindex")) badge.setAttribute("tabindex", "0");
  if (!badge.hasAttribute("aria-describedby")) badge.setAttribute("aria-describedby", "liveStatusWidget");
  if (!badge.querySelector(".live-status-widget")) {
    badge.innerHTML =
      `<span class="pulse-dot" aria-hidden="true"></span>` +
      `<span class="live-badge-text">실시간</span>` +
      `<span class="live-status-widget" id="liveStatusWidget" role="tooltip">` +
        `<span class="live-widget-head">` +
          `<span class="live-widget-title">실시간 감시 상태</span>` +
          `<span class="live-widget-current" id="liveWidgetCurrent" data-state="connecting">확인 중</span>` +
        `</span>` +
        `<span class="live-widget-list">` +
          `<span class="live-widget-row" data-state="connected">` +
            `<span class="live-widget-dot dot-connected" aria-hidden="true"></span>` +
            `<span class="live-widget-body">` +
              `<span class="live-widget-name">초록색 · 실시간 감시</span>` +
              `<span class="live-widget-desc">서버와 정상 연결되어 파일 변경을 감시 중</span>` +
            `</span>` +
          `</span>` +
          `<span class="live-widget-row" data-state="error">` +
            `<span class="live-widget-dot dot-error" aria-hidden="true"></span>` +
            `<span class="live-widget-body">` +
              `<span class="live-widget-name">주황색 · 연결 오류</span>` +
              `<span class="live-widget-desc">서버 응답 오류 또는 일시적 지연으로 재시도 중</span>` +
            `</span>` +
          `</span>` +
          `<span class="live-widget-row" data-state="disconnected">` +
            `<span class="live-widget-dot dot-disconnected" aria-hidden="true"></span>` +
            `<span class="live-widget-body">` +
              `<span class="live-widget-name">빨간색 · 연결 끊김</span>` +
              `<span class="live-widget-desc">서버 응답이 없거나 네트워크 연결이 끊어짐</span>` +
            `</span>` +
          `</span>` +
        `</span>` +
        `<span class="live-widget-meta" id="liveWidgetMeta">상태 확인 중...</span>` +
      `</span>`;
  }
  return badge;
}

function setLiveStatus(state, detail = "") {
  const next = LIVE_STATUS_META[state] ? state : "error";
  LIVE_STATE = next;
  const badge = ensureLiveBadgeWidget();
  if (!badge) return;
  const meta = LIVE_STATUS_META[next];
  badge.dataset.liveState = next;
  badge.setAttribute("aria-label", `실시간 감시 상태: ${meta.label}`);

  const cur = badge.querySelector("#liveWidgetCurrent");
  if (cur) {
    cur.textContent = meta.label;
    cur.dataset.state = next;
  }
  badge.querySelectorAll(".live-widget-row").forEach((row) => {
    row.classList.toggle("is-active", row.dataset.state === next);
  });
  const metaEl = badge.querySelector("#liveWidgetMeta");
  if (metaEl) {
    const timeStr = formatLiveTime();
    metaEl.textContent = detail ? `${detail} · ${timeStr}` : `최근 확인 ${timeStr}`;
  }
}

function initLiveStatus() {
  ensureLiveBadgeWidget();
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    LIVE_FAIL_COUNT = LIVE_DISCONNECT_THRESHOLD;
    setLiveStatus("disconnected", "네트워크 오프라인 상태");
  } else {
    setLiveStatus("connecting", "서버 연결 확인 중");
  }
  window.addEventListener("offline", () => {
    LIVE_FAIL_COUNT = LIVE_DISCONNECT_THRESHOLD;
    setLiveStatus("disconnected", "네트워크 오프라인 상태");
  });
  window.addEventListener("online", () => {
    setLiveStatus("error", "네트워크 복구 · 재연결 확인 중");
    pollChanges();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) pollChanges();
  });
}

function showMapLoadError(detail = "") {
  const sub = document.getElementById("subStats");
  if (sub && (!DATA || sub.textContent.includes("스캔 중"))) {
    sub.textContent = "지도를 불러오지 못했습니다";
  }
  if (DATA) return;
  const host = document.getElementById("mapViewport") || document.getElementById("laneStage");
  if (!host) return;
  let box = document.getElementById("mapLoadError");
  if (!box) {
    box = document.createElement("div");
    box.id = "mapLoadError";
    box.className = "empty-state map-empty-state";
    host.appendChild(box);
  }
  box.innerHTML =
    `<p class="empty-state-msg">지도를 불러오지 못했습니다</p>` +
    (detail ? `<p class="empty-state-msg">${esc(detail)}</p>` : "") +
    `<button type="button" class="btn btn-ghost" data-map-retry="1">다시 시도</button>`;
}

function clearMapLoadError() {
  const box = document.getElementById("mapLoadError");
  if (box) box.remove();
}

let MAP_REQ_SEQ = 0;
async function loadMap(manual = false) {
  const reqSeq = ++MAP_REQ_SEQ;
  try {
    const res = await fetch("/api/map", { cache: "no-store" });
    if (reqSeq !== MAP_REQ_SEQ) return;
    if (!res.ok) {
      setLiveStatus("error", `지도 응답 오류 (HTTP ${res.status})`);
      showMapLoadError(`서버 응답 오류 (HTTP ${res.status})`);
      if (manual) showToast(`새로고침 실패: HTTP ${res.status}`);
      return;
    }
    const payload = await res.json();
    if (reqSeq !== MAP_REQ_SEQ) return;
    if (!payload || payload.error || !Array.isArray(payload.files)) {
      const errMsg = payload && payload.error ? String(payload.error) : "지도 응답 형식 오류";
      setLiveStatus("error", errMsg);
      showMapLoadError(errMsg);
      if (manual) showToast("지도 데이터를 불러오지 못했습니다.");
      return;
    }
    DATA = payload;
    clearMapLoadError();
    LIVE_FAIL_COUNT = 0;
    setLiveStatus("connected", "정상 연결 · 2초마다 파일 변경 감시");
    CODE_CACHE = {};
    loadLocalState();
    if (typeof syncFileEventsFromPayload === "function") syncFileEventsFromPayload(payload);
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
    if (typeof loadMapDiag === "function") loadMapDiag(manual);
  } catch (err) {
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      LIVE_FAIL_COUNT = LIVE_DISCONNECT_THRESHOLD;
      setLiveStatus("disconnected", "네트워크 오프라인 상태");
      showMapLoadError("네트워크 연결을 확인해 주세요.");
    } else if (err instanceof SyntaxError) {
      setLiveStatus("error", "지도 응답 데이터 파싱 오류");
      showMapLoadError("지도 응답 형식을 읽지 못했습니다.");
    } else {
      LIVE_FAIL_COUNT++;
      if (LIVE_FAIL_COUNT >= LIVE_DISCONNECT_THRESHOLD) {
        setLiveStatus("disconnected", "서버와 연결이 끊어졌습니다");
      } else {
        setLiveStatus("error", `서버 연결 오류 · 재시도 중 (${LIVE_FAIL_COUNT}/${LIVE_DISCONNECT_THRESHOLD})`);
      }
      showMapLoadError("서버 연결을 확인한 뒤 다시 시도해 주세요.");
    }
    if (manual) showToast("서버에 연결할 수 없습니다.");
  }
}

async function pollChanges() {
  if (LIVE_POLL_IN_FLIGHT) return;
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    LIVE_FAIL_COUNT = LIVE_DISCONNECT_THRESHOLD;
    setLiveStatus("disconnected", "네트워크 오프라인 상태");
    return;
  }
  LIVE_POLL_IN_FLIGHT = true;
  const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), LIVE_POLL_TIMEOUT_MS) : null;
  try {
    const res = await fetch("/api/status", ctrl ? { cache: "no-store", signal: ctrl.signal } : { cache: "no-store" });
    if (!res.ok) {
      LIVE_FAIL_COUNT = 0;
      setLiveStatus("error", `서버 응답 오류 (HTTP ${res.status})`);
      return;
    }
    const st = await res.json();
    if (!st || typeof st.fingerprint !== "string") {
      LIVE_FAIL_COUNT = 0;
      setLiveStatus("error", st && st.error ? String(st.error) : "상태 응답 형식 오류");
      return;
    }
    const wasDown = LIVE_STATE === "disconnected" || LIVE_STATE === "error";
    LIVE_FAIL_COUNT = 0;
    setLiveStatus("connected", "정상 연결 · 2초마다 파일 변경 감시");
    if (LAST_FP && st.fingerprint !== LAST_FP) {
      LAST_FP = st.fingerprint;
      await loadMap(false);
      const evToast = typeof formatDetectedEventsToast === "function" ? formatDetectedEventsToast() : "";
      showToast(evToast || " 파일 변경 감지! 지도가 자동 업데이트되었습니다.");
    } else if (!LAST_FP) {
      LAST_FP = st.fingerprint;
      if (wasDown && !DATA) await loadMap(false);
    }
  } catch (err) {
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      LIVE_FAIL_COUNT = LIVE_DISCONNECT_THRESHOLD;
      setLiveStatus("disconnected", "네트워크 오프라인 상태");
    } else if (err && err.name === "AbortError") {
      LIVE_FAIL_COUNT++;
      if (LIVE_FAIL_COUNT >= LIVE_DISCONNECT_THRESHOLD) {
        setLiveStatus("disconnected", "서버 응답 시간 초과 · 연결 끊김");
      } else {
        setLiveStatus("error", `응답 시간 초과 · 재시도 중 (${LIVE_FAIL_COUNT}/${LIVE_DISCONNECT_THRESHOLD})`);
      }
    } else if (err instanceof SyntaxError) {
      LIVE_FAIL_COUNT = 0;
      setLiveStatus("error", "상태 응답 데이터 파싱 오류");
    } else {
      LIVE_FAIL_COUNT++;
      if (LIVE_FAIL_COUNT >= LIVE_DISCONNECT_THRESHOLD) {
        setLiveStatus("disconnected", "서버와 연결이 끊어졌습니다");
      } else {
        setLiveStatus("error", `서버 연결 오류 · 재시도 중 (${LIVE_FAIL_COUNT}/${LIVE_DISCONNECT_THRESHOLD})`);
      }
    }
  } finally {
    if (timer) clearTimeout(timer);
    LIVE_POLL_IN_FLIGHT = false;
  }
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
  if (typeof closeDiagPopover === "function") closeDiagPopover(false);
  MODE = mode;
  document.getElementById("btnLane").classList.toggle("active", mode === "lane");
  document.getElementById("btnCanvas").classList.toggle("active", mode === "canvas");
  document.getElementById("btnErd").classList.toggle("active", mode === "erd");
  document.getElementById("laneView").style.display = mode === "lane" ? "block" : "none";
  document.getElementById("canvasView").style.display = mode === "canvas" ? "block" : "none";
  document.getElementById("erdView").style.display = mode === "erd" ? "block" : "none";
  renderAll();
}

/* map-diag:start */
const MAP_DIAG_SEV_KO = { CRITICAL: "치명", HIGH: "높음", MEDIUM: "중간", LOW: "낮음" };
let MAP_DIAG = {
  findings: [],
  authEndpoints: [],
  available: false,
  enabled: false,
  ruleIds: null,
  reqSeq: 0,
};
let DIAG_POPOVER = null;

function findingsForFile(findings, filePath) {
  if (!Array.isArray(findings) || !filePath) return [];
  return findings.filter(f => f && f.file === filePath);
}

// shortcut: 서비스 함수 진단은 파일 카드에만 표시. 라우터 함수로 자동 전파가 필요해지면 그때 올린다.
function findingsForEndpoint(findings, ep) {
  if (!Array.isArray(findings) || !ep || !ep.file) return [];
  const epLine = ep.line != null ? Number(ep.line) : NaN;
  const hasLine = Number.isFinite(epLine) && epLine > 0;
  return findings.filter(f => {
    if (!f || f.file !== ep.file) return false;
    if (ep.func_name && f.func === ep.func_name) return true;
    if (hasLine && f.line != null && Number(f.line) === epLine) return true;
    return false;
  });
}

function isPublicEndpoint(authEndpoints, ep) {
  if (!Array.isArray(authEndpoints) || !ep) return false;
  const hit = authEndpoints.find(a => {
    if (!a) return false;
    if (ep.id && a.id) return a.id === ep.id;
    if (ep.file && a.file && a.file !== ep.file) return false;
    if (ep.method && a.method && ep.full_path && a.full_path) {
      return a.method === ep.method && a.full_path === ep.full_path;
    }
    return Boolean(ep.func_name) && a.func_name === ep.func_name;
  });
  return Boolean(hit && (hit.level === "PUBLIC" || hit.level_label === "공개 API"));
}

function hasHighSeverity(findings) {
  return Array.isArray(findings) && findings.some(f => f && (f.severity === "HIGH" || f.severity === "CRITICAL"));
}

function renderDiagCountBtn(count, isHigh, targetAttr, label) {
  if (!count) return "";
  const dot = isHigh ? `<span class="diag-dot" aria-hidden="true"></span>` : "";
  const aria = `${label} 진단 ${count}건${isHigh ? ", 위험도 높음 이상 포함" : ""}`;
  return `<button type="button" class="diag-count-btn mono" data-diag-count="${count}" ${targetAttr} aria-label="${esc(aria)}">${dot}<span>${count}</span></button>`;
}

function syncDiagToggleUi() {
  const btn = document.getElementById("diagOverlayToggle");
  if (!btn) return;
  const active = Boolean(MAP_DIAG.enabled && MAP_DIAG.available);
  btn.disabled = !MAP_DIAG.available;
  btn.setAttribute("aria-pressed", active ? "true" : "false");
}

function toggleDiagOverlay() {
  if (!MAP_DIAG.available) return;
  MAP_DIAG.enabled = !MAP_DIAG.enabled;
  syncDiagToggleUi();
  applyHighlightState();
}

async function ensureDiagRuleIds() {
  if (MAP_DIAG.ruleIds && typeof MAP_DIAG.ruleIds.has === "function") return MAP_DIAG.ruleIds;
  if (typeof loadRuleIds !== "function") return new Set();
  try {
    const ids = await loadRuleIds();
    if (ids && typeof ids.has === "function") { if (ids.size) MAP_DIAG.ruleIds = ids; return ids; }
  } catch {}
  return new Set();
}

function refreshDiagCards() {
  if (!DATA || MODE === "erd") return;
  closeDiagPopover(false);
  const container = MODE === "lane" ? "#laneStage" : "#canvasNodes";
  document.querySelectorAll(`${container} .node-card`).forEach(card => {
    const f = DATA.files.find(x => x.path === card.dataset.file);
    if (!f) return;
    const traceBadge = card.querySelector(".trace-step-badge");
    card.innerHTML = buildCardInner(f);
    if (traceBadge) card.appendChild(traceBadge);
  });
  applyHighlightState();
  if (typeof applyLiveErrorFlashing === "function") applyLiveErrorFlashing();
  if (MODE === "lane") requestAnimationFrame(drawLaneEdges);
  else requestAnimationFrame(drawCanvasEdges);
}

async function loadMapDiag(manual = false) {
  const toggleEl = document.getElementById("diagOverlayToggle");
  if (!toggleEl) return;
  const seq = ++MAP_DIAG.reqSeq;

  const fetchAudit = async () => {
    if (seq === 1 && !manual && typeof AUDIT_DATA !== "undefined" && AUDIT_DATA && !AUDIT_DATA.error && Array.isArray(AUDIT_DATA.findings)) {
      return AUDIT_DATA.findings;
    }
    const res = await fetch("/api/audit", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const d = await res.json();
    if (!d || d.error || !Array.isArray(d.findings)) throw new Error("invalid audit");
    return d.findings;
  };

  const fetchAuth = async () => {
    const res = await fetch("/api/auth_matrix", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const d = await res.json();
    if (!d || d.error || !Array.isArray(d.endpoints)) throw new Error("invalid auth");
    return d.endpoints;
  };

  const [auditRes, authRes] = await Promise.allSettled([fetchAudit(), fetchAuth()]);
  if (seq !== MAP_DIAG.reqSeq) return;

  if (auditRes.status === "fulfilled") {
    MAP_DIAG.findings = auditRes.value;
    MAP_DIAG.available = true;
  } else {
    MAP_DIAG.findings = [];
    MAP_DIAG.available = false;
    MAP_DIAG.enabled = false;
    closeDiagPopover(false);
  }
  MAP_DIAG.authEndpoints = authRes.status === "fulfilled" ? authRes.value : [];

  syncDiagToggleUi();
  refreshDiagCards();

  if (MAP_DIAG.available && MAP_DIAG.findings.length && MAP_DIAG.ruleIds === null) {
    ensureDiagRuleIds();
  }
}

function findEndpointById(epId) {
  if (!DATA || !epId) return null;
  if (Array.isArray(DATA.endpoints)) {
    const hit = DATA.endpoints.find(e => e && e.id === epId);
    if (hit) return hit;
  }
  for (const f of (DATA.files || [])) {
    const hit = (f.endpoints || []).find(e => e && e.id === epId);
    if (hit) return hit;
  }
  return null;
}

function buildDiagPopoverHtml(targetLabel, findings, ruleIds, canOpenRule) {
  const knownIds = (ruleIds && typeof ruleIds.has === "function") ? ruleIds : null;
  const rows = findings.map(it => {
    const sevKey = String(it.severity || "").toUpperCase();
    const sevKo = MAP_DIAG_SEV_KO[sevKey] || String(it.severity || "");
    const isHigh = sevKey === "HIGH" || sevKey === "CRITICAL";
    const line = Number(it.line) || 1;
    const ruleId = String(it.id || "");
    const ruleBtn = (canOpenRule && ruleId && knownIds && knownIds.has(ruleId))
      ? `<button type="button" class="btn btn-ghost diag-rule-btn" data-rule-open="${esc(ruleId)}">규칙 보기</button>`
      : "";
    return `
      <div class="diag-pop-item">
        <div class="diag-pop-row">
          <span class="diag-pop-id mono">${esc(ruleId)}</span>
          <span class="diag-pop-sev ${isHigh ? "is-high" : ""}">${esc(sevKo)}</span>
        </div>
        ${it.title ? `<div class="diag-pop-title">${esc(it.title)}</div>` : ""}
        <div class="diag-pop-actions">
          <button type="button" class="line-jump mono" data-jump="${esc(it.file)}" data-line="${line}">${esc(it.file)}:${line}</button>
          ${ruleBtn}
        </div>
      </div>`;
  }).join("");
  return `
    <div class="diag-pop-head">
      <div class="diag-pop-head-main">
        <span class="diag-pop-target mono">${esc(targetLabel)}</span>
        <span class="diag-pop-count">진단 ${findings.length}건</span>
      </div>
      <button type="button" class="btn btn-ghost diag-pop-close" data-diag-close="1" aria-label="진단 목록 닫기">닫기</button>
    </div>
    <div class="diag-pop-list">${rows}</div>`;
}

function isDiagPopoverOpen() {
  return Boolean(DIAG_POPOVER && document.getElementById("diagPopover"));
}

function closeDiagPopover(restoreFocus = false) {
  const prevAnchor = DIAG_POPOVER ? DIAG_POPOVER.anchor : null;
  DIAG_POPOVER = null;
  const pop = document.getElementById("diagPopover");
  if (pop) pop.remove();
  if (restoreFocus && prevAnchor && prevAnchor.isConnected && typeof prevAnchor.focus === "function") {
    prevAnchor.focus();
  }
}

function positionDiagPopover(pop, anchor) {
  if (!pop || !anchor || typeof anchor.getBoundingClientRect !== "function") return;
  const r = anchor.getBoundingClientRect();
  const vw = window.innerWidth || 1024;
  const vh = window.innerHeight || 768;
  const pw = pop.offsetWidth || 340;
  const ph = pop.offsetHeight || 220;
  let left = r.right + 8;
  if (left + pw > vw - 12) left = Math.max(12, r.left - pw - 8);
  if (left + pw > vw - 12) left = Math.max(12, vw - pw - 12);
  let top = r.top;
  if (top + ph > vh - 12) top = Math.max(12, vh - ph - 12);
  pop.style.left = Math.round(left) + "px";
  pop.style.top = Math.round(top) + "px";
}

function renderDiagPopoverBody() {
  if (!DIAG_POPOVER) return;
  const pop = document.getElementById("diagPopover");
  if (!pop) return;
  const canOpen = typeof openRuleInCatalog === "function";
  pop.innerHTML = buildDiagPopoverHtml(DIAG_POPOVER.targetLabel, DIAG_POPOVER.findings, MAP_DIAG.ruleIds, canOpen);
  positionDiagPopover(pop, DIAG_POPOVER.anchor);
}

async function openDiagPopover(anchorBtn) {
  if (!anchorBtn || !MAP_DIAG.available) return;
  const epId = anchorBtn.dataset.epId || "";
  const filePath = anchorBtn.dataset.file || "";
  const kind = epId ? "endpoint" : "file";
  const key = epId || filePath;
  if (!key) return;

  if (DIAG_POPOVER && DIAG_POPOVER.kind === kind && DIAG_POPOVER.key === key) {
    closeDiagPopover(true);
    return;
  }

  let findings = [];
  let targetLabel = filePath;
  if (kind === "endpoint") {
    const ep = findEndpointById(epId);
    if (!ep) return;
    findings = findingsForEndpoint(MAP_DIAG.findings, ep);
    targetLabel = `${ep.method || ""} ${ep.full_path || ep.raw_path || ep.func_name || ""}`.trim();
  } else {
    findings = findingsForFile(MAP_DIAG.findings, filePath);
  }
  if (!findings.length) {
    closeDiagPopover(false);
    return;
  }

  let pop = document.getElementById("diagPopover");
  if (!pop) {
    pop = document.createElement("div");
    pop.id = "diagPopover";
    pop.className = "diag-popover";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "진단 항목 목록");
    document.body.appendChild(pop);
  }

  DIAG_POPOVER = { anchor: anchorBtn, kind, key, targetLabel, findings };
  renderDiagPopoverBody();
  const focusTarget = pop.querySelector("[data-jump], [data-diag-close]");
  if (focusTarget && typeof focusTarget.focus === "function") focusTarget.focus();

  if (MAP_DIAG.ruleIds === null && typeof loadRuleIds === "function") {
    const token = DIAG_POPOVER;
    await ensureDiagRuleIds();
    if (DIAG_POPOVER === token) renderDiagPopoverBody();
  }
}
/* map-diag:end */

function buildCardInner(f) {
  const dir = f.dir === "." ? "/" : f.dir;
  const ev = typeof resolveCardEvent === "function" ? resolveCardEvent(f) : null;
  const diffStatus = getFileDiff(f).status;
  const metaExtra = ev ? "" : (diffStatus === "new" ? " · 새 파일" : (diffStatus === "mod" ? " · 수정됨" : ""));
  const evBadge = ev ? `<span class="node-event-badge evt-badge-${esc(ev.kind)}" title="${esc(ev.tooltip || ev.label)}">${esc(ev.label)}</span>` : "";
  const fileFindings = MAP_DIAG.available ? findingsForFile(MAP_DIAG.findings, f.path) : [];
  const fileBtn = renderDiagCountBtn(fileFindings.length, hasHighSeverity(fileFindings), `data-file="${esc(f.path)}"`, f.name);
  const endpoints = Array.isArray(f.endpoints) ? f.endpoints : [];
  const endpointsHtml = endpoints.length ? `<div class="node-endpoints">${endpoints.map(ep => {
    const epFindings = MAP_DIAG.available ? findingsForEndpoint(MAP_DIAG.findings, ep) : [];
    const epCount = epFindings.length;
    const isPub = MAP_DIAG.authEndpoints.length ? isPublicEndpoint(MAP_DIAG.authEndpoints, ep) : false;
    const pubHtml = isPub ? `<span class="node-ep-public">공개</span>` : "";
    const epSig = `${ep.method || ""} ${ep.full_path || ep.raw_path || ep.func_name || ""}`.trim();
    const isNewEp = Boolean(ev && ev.kind === "code-added" && ev.addedEpKeys && ev.addedEpKeys.has(epSig));
    const newEpHtml = isNewEp ? `<span class="node-ep-added">추가</span>` : "";
    const epLabel = `${ep.method || ""} ${ep.full_path || ep.raw_path || ep.func_name || ""}`.trim();
    const epBtn = renderDiagCountBtn(epCount, hasHighSeverity(epFindings), `data-ep-id="${esc(ep.id)}"`, epLabel);
    return `<div class="node-ep-row${isNewEp ? " is-ep-new" : ""}" data-ep-id="${esc(ep.id)}" data-ep-count="${epCount}">` +
      `<span class="node-method node-ep-method mono">${esc(ep.method || "")}</span>` +
      `<span class="node-ep-path mono">${esc(ep.full_path || ep.raw_path || "/")}</span>` +
      newEpHtml + pubHtml + epBtn +
      `</div>`;
  }).join("")}</div>` : "";
  const dirRowHtml = evBadge
    ? `<div class="node-dir has-event-badge"><span>${esc(dir)} · ${f.lines}줄</span>${evBadge}</div>`
    : `<div class="node-dir">${esc(dir)} · ${f.lines}줄${metaExtra}</div>`;
  return `
    <div class="node-title-row">
      ${iconForFile(f)}
      <span class="node-name">${esc(f.name)}</span>
      ${fileBtn}
    </div>
    ${dirRowHtml}
    ${endpointsHtml}
  `;
}

function renderSubbarBadges() {
  const snapWrap = document.getElementById("snapBadgeWrap");
  if (!snapWrap) return;
  const parts = [];
  if (typeof buildEventSummaryBadgeHtml === "function") {
    const evBar = buildEventSummaryBadgeHtml();
    if (evBar) parts.push(evBar);
  }
  if (SNAPSHOT) {
    parts.push(`<span class="snap-tag">${esc(SNAPSHOT.savedAt)} 기준 <a style="color:var(--muted);cursor:pointer;margin-left:4px;text-decoration:none;" onclick="clearSnapshot()" title="기준점 지우기">지우기</a></span>`);
  }
  if (GLOSSARY_HIGHLIGHT) {
    parts.push(`<span class="gloss-filter-tag">원리 강조: <b>${esc(GLOSSARY_HIGHLIGHT.shortTitle)}</b> (${GLOSSARY_HIGHLIGHT.files.size}개 파일) <a style="color:var(--muted);cursor:pointer;margin-left:2px;text-decoration:none;" onclick="clearGlossaryHighlight()" title="원리 강조 해제">해제</a></span>`);
  }
  snapWrap.innerHTML = parts.join(" ");
}

function renderAll() {
  if (!DATA) return;
  const s = DATA.stats;
  document.getElementById("projTitle").textContent = DATA.project_name;

  const changedCount = visibleFiles().filter(f => (typeof hasFileChanged === "function" ? hasFileChanged(f) : getFileDiff(f).status !== "same")).length;
  const bits = [`파일 ${s.files}`, `API ${s.endpoints}`, `모델 ${s.models}`, `스키마 ${s.schemas}`, `연결 ${s.edges}`];
  if (changedCount) bits.push(`변경 ${changedCount}`);
  document.getElementById("subStats").innerHTML = `<span>${bits.join(" · ")}</span>`;

  renderSubbarBadges();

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
        card.setAttribute("tabindex", "0");
        card.dataset.file = f.path;
        card.style.setProperty("--node-color", calmColor(f.color));
        card.innerHTML = buildCardInner(f);
        card.onclick = (e) => {
          if (e.target.closest("[data-diag-count]")) return;
          e.stopPropagation();
          selectFile(f.path);
        };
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
    <div class="canvas-zone-box" style="left:${20 + lane.id * 305}px;top:18px;width:280px;height:1400px;">
      <div class="canvas-zone-label" style="color:${calmColor(lane.color)};">${esc(lane.title)}</div>
    </div>
  `).join("");

  const nodesEl = document.getElementById("canvasNodes");
  nodesEl.innerHTML = "";
  files.forEach(f => {
    const pos = NODE_POS.canvas[f.path] || { x: 40, y: 64 };
    const card = document.createElement("div");
    card.className = "node-card canvas-node";
    card.setAttribute("tabindex", "0");
    card.dataset.file = f.path;
    card.style.setProperty("--node-color", calmColor(f.color));
    card.style.left = pos.x + "px";
    card.style.top = pos.y + "px";
    card.innerHTML = buildCardInner(f);

    let moved = false;
    card.onmousedown = (e) => {
      if (e.target.closest(".api-chip, [data-diag-count]")) return;
      e.stopPropagation();
      moved = false;
      DRAG_NODE = { kind: "canvas", id: f.path, el: card, startX: e.clientX, startY: e.clientY, origX: pos.x, origY: pos.y, onMove: () => { moved = true; } };
    };
    card.onclick = (e) => {
      if (e.target.closest("[data-diag-count]")) return;
      e.stopPropagation();
      if (!moved) selectFile(f.path);
    };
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
    nodesEl.innerHTML = `<div class="empty-state erd-empty-state">이 프로젝트에서 테이블 설계를 찾지 못했습니다</div>`;
    document.getElementById("erdEdges").innerHTML = "";
    return;
  }

  models.forEach(m => {
    const pos = NODE_POS.erd[m.id] || { x: 40, y: 60 };
    const card = document.createElement("div");
    card.className = "erd-card";
    card.setAttribute("tabindex", "0");
    card.dataset.modelId = m.id;
    card.dataset.file = m.file;
    card.style.left = pos.x + "px";
    card.style.top = pos.y + "px";

    const rowsHtml = m.columns.map(c => {
      const isPk = c.flags.includes("PK");
      const isFk = Boolean(c.fk);
      const badge = isPk ? `<span class="erd-key k-pk">기본키(PK)</span>` : (isFk ? `<span class="erd-key k-fk">외래키(FK)</span>` : "");
      return `<div class="erd-row"><span class="mono" style="color:var(--text);">${badge}${esc(c.name)}</span><span class="mono" style="color:var(--green);font-size:var(--fs-meta);">${esc(c.type)}</span></div>`;
    }).join("") || `<div class="erd-row" style="color:var(--muted);">컬럼 없음</div>`;

    const relHtml = m.relationships.length
      ? `<div style="padding:5px 12px;border-top:1px dashed var(--line);font-size:var(--fs-meta);color:var(--purple);">${m.relationships.map(r => `${esc(r.name)}→${esc(r.target)}`).join(", ")}</div>`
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
      <marker id="arr-fk" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" class="svg-marker-fk" style="fill: var(--accent);" /></marker>
      <marker id="arr-rel" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" class="svg-marker-rel" style="fill: var(--purple);" /></marker>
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
        <rect x="${mx - 68}" y="${my - 11}" width="136" height="18" rx="6" class="svg-erd-label-bg ${e.kind === "rel" ? "is-rel" : "is-fk"}" />
        <text x="${mx}" y="${my + 2}" text-anchor="middle" class="svg-erd-label-text" font-family="ui-monospace,monospace">${esc(e.label.slice(0, 22))}</text>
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
      <marker id="arr-dim" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" class="svg-marker-dim" style="fill: var(--muted);" /></marker>
      <marker id="arr-neon" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" class="svg-marker-accent" style="fill: var(--accent);" /></marker>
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
    } else if (GLOSSARY_HIGHLIGHT) {
      if (GLOSSARY_HIGHLIGHT.files.has(e.from) || GLOSSARY_HIGHLIGHT.files.has(e.to)) { cls += " active"; marker = "url(#arr-neon)"; }
      else cls += " dim";
    }
    pathsHtml += `<path class="${cls}" data-edge-type="${esc(e.type)}" d="${makeCurvePath(a, b)}" marker-end="${marker}" />`;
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
        ${activeHop ? `<circle r="5" class="trace-dot" style="fill: var(--text); filter: drop-shadow(0 0 8px var(--accent));"><animateMotion dur="1.35s" repeatCount="indefinite" begin="${i * 0.25}s"><mpath href="#${pid}" /></animateMotion></circle>` : ""}
      `;
    }
  }
  svg.innerHTML = defs + pathsHtml;
}

/* ------------------ 선택 / 검색 / 변경 필터 강조 ------------------ */
function applyHighlightState() {
  if (!DATA) return;
  if (typeof syncAllCardEventClasses === "function") syncAllCardEventClasses();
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
      const isChanged = fObj ? (typeof hasFileChanged === "function" ? hasFileChanged(fObj) : getFileDiff(fObj).status !== "same") : false;
      if (SELECTED_ERD_MODEL) {
        if (mid === SELECTED_ERD_MODEL) c.classList.add("selected");
        else if (!neighbors.has(mid)) c.classList.add("dim");
      } else if (ONLY_CHANGED && fObj && !isChanged) c.classList.add("dim");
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
    c.querySelectorAll(".node-ep-row.dim").forEach(r => r.classList.remove("dim"));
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
  } else if (GLOSSARY_HIGHLIGHT) {
    cards.forEach(c => {
      const fp = c.dataset.file;
      c.classList.add(GLOSSARY_HIGHLIGHT.files.has(fp) ? "connected" : "dim");
    });
  } else if (ONLY_CHANGED || q) {
    cards.forEach(c => {
      const fObj = DATA.files.find(f => f.path === c.dataset.file);
      const isChanged = fObj ? (typeof hasFileChanged === "function" ? hasFileChanged(fObj) : getFileDiff(fObj).status !== "same") : false;
      const passChanged = !ONLY_CHANGED || isChanged;
      const passSearch = !q || (fObj && JSON.stringify(fObj).toLowerCase().includes(q));
      c.classList.add((passChanged && passSearch) ? "connected" : "dim");
    });
  } else if (MAP_DIAG.enabled && MAP_DIAG.available) {
    cards.forEach(c => {
      const fFindings = findingsForFile(MAP_DIAG.findings, c.dataset.file);
      if (!fFindings.length) {
        c.classList.add("dim");
      } else {
        c.querySelectorAll(".node-ep-row").forEach(r => {
          if (!Number(r.dataset.epCount)) r.classList.add("dim");
        });
      }
    });
  }

  if (MODE === "lane") drawLaneEdges();
  else drawCanvasEdges();
}

function applyFilters() { applyHighlightState(); }

/* ------------------ 우측 상세 패널 (3탭: 기능·연결 / 코드·주석 / 원리·의도) ------------------ */
function selectFile(filePath, focusLine = 0) {
  if (typeof closeDiagPopover === "function") closeDiagPopover(false);
  if (typeof acknowledgeFileEvent === "function") acknowledgeFileEvent(filePath);
  SELECTED_FILE = filePath;
  document.getElementById("drawer").classList.remove("closed");
  renderDrawer(focusLine);
  renderSubbarBadges();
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
  if (e.target.closest(".node-card") || e.target.closest(".erd-card") || e.target.closest(".canvas-controls") || e.target.closest(".trace-dock") || e.target.closest(".diag-popover")) return;
  if (typeof isDiagPopoverOpen === "function" && isDiagPopoverOpen()) {
    closeDiagPopover(false);
    return;
  }
  if (SELECTED_FILE || SELECTED_ERD_MODEL) closeDrawer();
  else if (GLOSSARY_HIGHLIGHT) clearGlossaryHighlight();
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
  if (f.syntax_error) html += `<div class="sec-box" style="border-color:var(--red);color:var(--red);">${esc(f.syntax_error)}</div>`;

  html += `<div class="sec-box">
    <div class="sec-title"><span>지도 연결 관계</span><span>입 ${f.in_links.length} · 출 ${f.out_links.length}</span></div>
    <div class="drawer-link-heading">이 파일을 불러 쓰는 곳</div>
    <div class="drawer-link-list">
      ${f.in_links.length ? f.in_links.map(e => `<button type="button" class="drawer-link-item mono" data-drawer-file="${esc(e.from)}"><span class="drawer-link-path">${esc(e.from)}</span><span class="drawer-link-rel">${esc(e.label)}</span></button>`).join("") : '<span class="drawer-link-none">없음 (최상위 진입점)</span>'}
    </div>
    <div class="drawer-link-heading">이 파일이 가져다 쓰는 곳</div>
    <div class="drawer-link-list">
      ${f.out_links.length ? f.out_links.map(e => `<button type="button" class="drawer-link-item mono" data-drawer-file="${esc(e.to)}"><span class="drawer-link-path">${esc(e.to)}</span><span class="drawer-link-rel">${esc(e.label)}</span></button>`).join("") : '<span class="drawer-link-none">없음 (말단 모듈)</span>'}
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
              ${m.columns.map(c => `<tr><td class="mono">${esc(c.name)}</td><td class="mono" style="color:var(--green);">${esc(c.type)}</td><td>${esc(c.flags.join(", ") || "-")}</td></tr>`).join("")}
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
              ${sc.fields.map(fl => `<tr><td class="mono">${esc(fl.name)}</td><td class="mono" style="color:var(--gold);">${esc(fl.type)}</td><td>${esc(fl.required)}</td></tr>`).join("")}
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
          <span class="mono" style="font-size:var(--fs-desc);color:var(--orange);">${fn.is_async ? "async " : ""}${esc(fn.name)}(${esc(fn.params.join(", "))})</span>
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
      <div style="font-size:var(--fs-meta);font-weight:600;color:var(--purple);margin-bottom:4px;">개발자의 설계 의도 · 왜 이 파일이 존재할까?</div>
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
        <div class="sec-title"><span>이 파일이 실제로 움직이는 순서</span><span style="color:var(--accent);">클릭 시 코드 이동</span></div>
        ${p.execution_flow.map(st => `
          <div class="exec-step" onclick="jumpCode('${esc(filePath)}', ${st.line})">
            <div class="exec-num">${st.step}</div>
            <div style="min-width:0;flex:1;">
              <div style="display:flex;justify-content:space-between;gap:6px;">
                <strong style="font-size:var(--fs-desc);color:var(--text);">${esc(st.title)}</strong>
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
            <strong style="font-size:var(--fs-body);color:var(--text);">${esc(c.title)}</strong>
            <span class="concept-tag">${esc(c.tag)}</span>
          </div>
          <div class="concept-sub"><b> 쉬운 비유:</b> ${esc(c.analogy)}</div>
          <div class="concept-sub"><b> 왜 이렇게 짰을까:</b> ${esc(c.why)}</div>
          <div class="concept-how">
            <div style="font-weight:600;color:var(--accent);margin-bottom:3px;">내부 동작 3단계</div>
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
              <strong style="font-size:var(--fs-desc);color:var(--text);">${esc(w.trigger)}</strong>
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

/* ------------------ [NEW] ' 파이썬·백엔드 6대 원리 도감' 모달 (안 A: 요청 흐름 마스터-디테일) ------------------ */
const GLOSSARY_PIPELINE = [
  { id: "decorator", stage: "요청 도착", shortTitle: "데코레이터 (@router)", accent: "var(--accent)" },
  { id: "type_hint", stage: "입구 검사", shortTitle: "타입 힌트 (: int)", accent: "var(--gold)" },
  { id: "depends_yield", stage: "준비 · 정리", shortTitle: "Depends & yield", accent: "var(--green)" },
  { id: "def_async", stage: "로직 실행", shortTitle: "def / async def", accent: "var(--orange)" },
  { id: "class_inherit", stage: "설계도", shortTitle: "클래스 · 상속", accent: "var(--purple)" },
  { id: "import_pkg", stage: "파일 연결", shortTitle: "파일 분리 · import", accent: "var(--accent)" },
];

function formatGlossaryText(raw) {
  let out = esc(raw ?? "");
  out = out.replace(/`([^`]+)`/g, '<code class="gloss-inline-code">$1</code>');
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return out;
}

function getGlossaryMatchedFiles(ch) {
  if (!ch) return [];
  const src = Array.isArray(ch.matched_files) && ch.matched_files.length
    ? ch.matched_files
    : (ch.examples || []).map(e => e.file);
  return Array.from(new Set(src.filter(Boolean)));
}

function orderedGlossaryChapters(list) {
  const byId = new Map((list || []).map(ch => [ch.id, ch]));
  const ordered = [];
  GLOSSARY_PIPELINE.forEach((meta, idx) => {
    const ch = byId.get(meta.id);
    if (ch) ordered.push({ ...ch, _step: idx + 1, _stage: meta.stage, _shortTitle: meta.shortTitle, _accent: meta.accent });
  });
  (list || []).forEach(ch => {
    if (!ordered.some(x => x.id === ch.id)) {
      ordered.push({ ...ch, _step: ordered.length + 1, _stage: "핵심 원리", _shortTitle: ch.title, _accent: calmColor(ch.color) });
    }
  });
  return ordered;
}

function buildGlossaryVisual(ch) {
  const ex0 = (ch.examples && ch.examples[0]) || null;

  if (ch.id === "decorator") {
    const decCode = ex0 ? ex0.code : '@router.get("/books")';
    const fileLbl = ex0 ? ex0.file : "app/routers/books.py";
    const dm = decCode.match(/\.(get|post|put|patch|delete)\(\s*["']([^"']*)["']/i);
    const reqPreview = dm ? `${dm[1].toUpperCase()} ${dm[2] || "/"}` : "GET /books";
    return `
      <div class="gloss-visual-box">
        <div class="gloss-sec-label"><span>동작 흐름 · URL 주소와 파이썬 함수 연결</span><span>1단계: 요청 도착</span></div>
        <div class="gv-flow">
          <div class="gv-node">
            <div class="gv-node-kicker">1. 브라우저 / 앱 요청</div>
            <div class="gv-node-code mono">${esc(reqPreview)}</div>
            <div class="gv-node-sub">HTTP 메서드와 URL 경로로 서버에 도착</div>
          </div>
          <div class="gv-arrow" aria-hidden="true">→</div>
          <div class="gv-node accent">
            <div class="gv-node-kicker">2. 데코레이터 문패 (${esc(fileLbl)})</div>
            <div class="gv-node-code mono" title="${esc(decCode)}">${esc(decCode)}</div>
            <div class="gv-node-sub">주소를 보고 바로 아래 함수와 자동 연결</div>
          </div>
          <div class="gv-arrow" aria-hidden="true">→</div>
          <div class="gv-node">
            <div class="gv-node-kicker">3. 연결된 함수 실행</div>
            <div class="gv-node-code mono">def handler(...):</div>
            <div class="gv-node-sub">실제 로직을 실행하고 JSON 응답 반환</div>
          </div>
        </div>
        <div class="gv-pill-row">
          <span class="gv-mini-pill"><b>GET</b> 조회</span>
          <span class="gv-mini-pill"><b>POST</b> 생성</span>
          <span class="gv-mini-pill"><b>PUT / PATCH</b> 수정</span>
          <span class="gv-mini-pill"><b>DELETE</b> 삭제</span>
          <span class="gv-mini-pill"><b>response_model</b> 민감 필드 자동 제외</span>
        </div>
      </div>
    `;
  }

  if (ch.id === "type_hint") {
    return `
      <div class="gloss-visual-box">
        <div class="gloss-sec-label"><span>코드 한 줄 해부 · 각 구간에 마우스를 올려 보세요</span><span>2단계: 입구 검사</span></div>
        <div class="gv-sig-bar mono">def get_book(<span class="gv-tok" data-gloss-tok="t1">book_id: int</span>, <span class="gv-tok tok-b" data-gloss-tok="t2">q: str | None = None</span>) <span class="gv-tok tok-c" data-gloss-tok="t3">-&gt; BookOut</span>:</div>
        <div class="gv-anno-grid">
          <div class="gv-anno-card" data-gloss-tok="t1">
            <div class="gv-anno-title mono">book_id: int</div>
            <div class="gv-anno-desc">URL의 문자열 <code class="gloss-inline-code">'5'</code>를 숫자 <code class="gloss-inline-code">5</code>로 자동 변환하고, 숫자가 아니면 422 오류로 입구 차단</div>
          </div>
          <div class="gv-anno-card tok-b" data-gloss-tok="t2">
            <div class="gv-anno-title mono">str | None = None</div>
            <div class="gv-anno-desc">값이 안 들어와도 에러 없이 통과하는 선택 항목 (기본값 <code class="gloss-inline-code">None</code>)</div>
          </div>
          <div class="gv-anno-card tok-c" data-gloss-tok="t3">
            <div class="gv-anno-title mono">-&gt; BookOut</div>
            <div class="gv-anno-desc">함수가 돌려줄 응답 모양 약속 · <code class="gloss-inline-code">/docs</code> Swagger 문서 자동 생성</div>
          </div>
        </div>
      </div>
    `;
  }

  if (ch.id === "depends_yield") {
    return `
      <div class="gloss-visual-box">
        <div class="gloss-sec-label"><span>실행 수명주기 · 준비부터 정리까지 자동화</span><span>3단계: 준비 · 정리</span></div>
        <div class="gv-lifecycle">
          <div class="gv-phase">
            <div class="gv-phase-num">1. 요청 전 준비</div>
            <div class="gv-phase-title mono">Depends(get_db)</div>
            <div class="gv-phase-desc">본 함수보다 먼저 실행되어 DB 세션·로그인 검사 수행</div>
          </div>
          <div class="gv-phase is-key">
            <div class="gv-phase-num">2. 잠깐 대여</div>
            <div class="gv-phase-title mono">yield db</div>
            <div class="gv-phase-desc">열린 세션을 API 함수에 빌려주고 여기서 일시 정지</div>
          </div>
          <div class="gv-phase">
            <div class="gv-phase-num">3. API 본문 실행</div>
            <div class="gv-phase-title mono">db.query(...)</div>
            <div class="gv-phase-desc">빌려온 세션으로 데이터 조회·저장 후 응답 생성</div>
          </div>
          <div class="gv-phase is-key">
            <div class="gv-phase-num">4. 자동 반납</div>
            <div class="gv-phase-title mono">finally: db.close()</div>
            <div class="gv-phase-desc">응답이 끝나면 남은 뒷정리 코드를 자동으로 실행</div>
          </div>
        </div>
        <div class="gv-safety-bar"><b>왜 안전한가요?</b> API 처리 도중 예외(에러)가 발생해도 4번 <code class="gloss-inline-code">finally</code> 정리가 반드시 실행되어 DB 연결 누수를 막습니다.</div>
      </div>
    `;
  }

  if (ch.id === "def_async") {
    return `
      <div class="gloss-visual-box">
        <div class="gloss-sec-label"><span>처리 방식 비교 · 대기 시간이 생길 때의 차이</span><span>4단계: 로직 실행</span></div>
        <div class="gv-compare">
          <div class="gv-track-card">
            <div class="gv-track-head"><strong>일반 <code class="gloss-inline-code">def</code> (동기)</strong><span>한 번에 한 손님씩</span></div>
            <div class="gv-lane-row">
              <span class="gv-lane-lbl">요청 A</span>
              <div class="gv-bar-wrap">
                <div class="gv-bar work" style="flex:2;">접수</div>
                <div class="gv-bar wait" style="flex:4;">DB 대기 (멈춤)</div>
                <div class="gv-bar work" style="flex:2;">응답</div>
              </div>
            </div>
            <div class="gv-lane-row">
              <span class="gv-lane-lbl">요청 B</span>
              <div class="gv-bar-wrap">
                <div class="gv-bar idle" style="flex:6;"></div>
                <div class="gv-bar work-b" style="flex:2;">시작</div>
              </div>
            </div>
          </div>
          <div class="gv-track-card is-async">
            <div class="gv-track-head"><strong><code class="gloss-inline-code">async def</code> + <code class="gloss-inline-code">await</code></strong><span>진동벨 동시 처리</span></div>
            <div class="gv-lane-row">
              <span class="gv-lane-lbl">요청 A</span>
              <div class="gv-bar-wrap">
                <div class="gv-bar work" style="flex:2;">접수</div>
                <div class="gv-bar wait" style="flex:4;">await 대기</div>
                <div class="gv-bar work" style="flex:2;">응답</div>
              </div>
            </div>
            <div class="gv-lane-row">
              <span class="gv-lane-lbl">요청 B</span>
              <div class="gv-bar-wrap">
                <div class="gv-bar idle" style="flex:2;"></div>
                <div class="gv-bar work-b" style="flex:4;">대기 틈에 처리·응답</div>
                <div class="gv-bar idle" style="flex:2;"></div>
              </div>
            </div>
          </div>
        </div>
        <div class="gv-safety-bar"><b>핵심 규칙:</b> <code class="gloss-inline-code">def</code> 아래 들여쓰기 4칸이 본문이며, <code class="gloss-inline-code">async def</code> 안에서는 오래 기다리는 작업 앞에 <code class="gloss-inline-code">await</code>를 붙입니다.</div>
      </div>
    `;
  }

  if (ch.id === "class_inherit") {
    return `
      <div class="gloss-visual-box">
        <div class="gloss-sec-label"><span>상속 구조 · 백엔드에서 클래스가 쓰이는 2가지 역할</span><span>5단계: 설계도</span></div>
        <div class="gv-tree-grid">
          <div class="gv-tree-col">
            <div class="gv-node-kicker">1. DB 테이블 설계도 (ORM)</div>
            <div class="gv-tree-box mono" style="font-size:var(--fs-desc);color:var(--muted);">부모: SQLAlchemy <strong style="color:var(--text);">Base</strong></div>
            <div class="gv-tree-down">↓ 기능 물려받기 (상속)</div>
            <div class="gv-tree-box child mono" style="font-size:var(--fs-desc);">class Book(Base):</div>
            <div class="gv-node-sub"><code class="gloss-inline-code">__tablename__</code>, <code class="gloss-inline-code">Column</code>으로 실제 DB 표와 파이썬 객체를 1:1 매핑합니다.</div>
          </div>
          <div class="gv-tree-col">
            <div class="gv-node-kicker">2. JSON 입출력 검사표 (Schema)</div>
            <div class="gv-tree-box mono" style="font-size:var(--fs-desc);color:var(--muted);">부모: Pydantic <strong style="color:var(--text);">BaseModel</strong></div>
            <div class="gv-tree-down">↓ 기능 물려받기 (상속)</div>
            <div class="gv-tree-box child mono" style="font-size:var(--fs-desc);">class BookCreate(BaseModel):</div>
            <div class="gv-node-sub">들어오는 요청 JSON의 필수값·타입을 자동 검사하고 응답 JSON으로 직렬화합니다.</div>
          </div>
        </div>
      </div>
    `;
  }

  // import_pkg (default)
  const impMatch = ex0 && ex0.code.match(/^from\s+([\w.]+)\s+import\s+(.+)$/);
  const fromMod = impMatch ? impMatch[1] : "app.models";
  const symName = impMatch ? impMatch[2].split(",")[0].trim() : "Book";
  const targetFile = ex0 ? ex0.file : "app/routers/books.py";
  return `
    <div class="gloss-visual-box">
      <div class="gloss-sec-label"><span>모듈 연결 · 메인 지도의 화살표가 바로 이 import입니다</span><span>6단계: 파일 연결</span></div>
      <div class="gv-import-pair">
        <div class="gv-file-card">
          <div class="gv-node-kicker">정의된 모듈 (제공)</div>
          <div class="gv-node-code mono">${esc(fromMod)}</div>
          <div class="gv-node-sub">역할별로 나뉜 파일 중 필요한 부품 보관</div>
        </div>
        <div class="gv-import-link">
          <span class="gv-import-badge mono">import ${esc(symName)}</span>
          <span class="gv-arrow" aria-hidden="true">───▶</span>
        </div>
        <div class="gv-file-card target">
          <div class="gv-node-kicker">가져다 쓰는 파일 (사용)</div>
          <div class="gv-node-code mono">${esc(targetFile)}</div>
          <div class="gv-node-sub">필요한 클래스·함수만 꺼내 조립해 사용</div>
        </div>
      </div>
      <ul class="gloss-check-list">
        <li><strong>1. 이름 점검:</strong> 모듈이나 함수 이름을 잘못 적지 않았는지 확인합니다.</li>
        <li><strong>2. 위치 점검:</strong> 불러오는 파일의 폴더 경로가 실제 위치와 맞는지 확인합니다.</li>
        <li><strong>3. 순환 참조 점검:</strong> 두 파일이 서로를 동시에 import 하고 있지 않은지 확인합니다.</li>
        <li><strong>패키지 표시:</strong> <code class="gloss-inline-code">__init__.py</code> 파일은 폴더를 파이썬 패키지로 인식하게 합니다.</li>
      </ul>
    </div>
  `;
}

function bindGlossaryEvents(body) {
  if (GLOSSARY_EVENTS_BOUND || !body) return;
  GLOSSARY_EVENTS_BOUND = true;

  body.addEventListener("click", (e) => {
    const stepBtn = e.target.closest("[data-gloss-step]");
    if (stepBtn) {
      selectGlossaryChapter(stepBtn.dataset.glossStep);
      return;
    }
    const mapBtn = e.target.closest("[data-gloss-map]");
    if (mapBtn) {
      highlightGlossaryOnMap(mapBtn.dataset.glossMap);
      return;
    }
    const jumpBtn = e.target.closest("[data-gloss-jump]");
    if (jumpBtn) {
      const fp = jumpBtn.dataset.glossJump;
      const ln = Number(jumpBtn.dataset.glossLine) || 1;
      closeGlossary();
      jumpCode(fp, ln);
    }
  });

  const setTokHighlight = (tokId) => {
    body.querySelectorAll("[data-gloss-tok]").forEach(el => {
      el.classList.toggle("is-hl", Boolean(tokId) && el.dataset.glossTok === tokId);
    });
  };
  body.addEventListener("mouseover", (e) => {
    const tok = e.target.closest("[data-gloss-tok]");
    if (tok) setTokHighlight(tok.dataset.glossTok);
  });
  body.addEventListener("mouseout", (e) => {
    const tok = e.target.closest("[data-gloss-tok]");
    if (tok && !tok.contains(e.relatedTarget)) setTokHighlight("");
  });
}

function selectGlossaryChapter(id) {
  if (!GLOSSARY_DATA.some(ch => ch.id === id)) return;
  GLOSSARY_ACTIVE_ID = id;
  renderGlossaryModal();
}

function stepGlossaryChapter(delta) {
  if (!GLOSSARY_DATA.length) return;
  const idx = GLOSSARY_DATA.findIndex(ch => ch.id === GLOSSARY_ACTIVE_ID);
  const nextIdx = Math.max(0, Math.min(GLOSSARY_DATA.length - 1, (idx === -1 ? 0 : idx) + delta));
  GLOSSARY_ACTIVE_ID = GLOSSARY_DATA[nextIdx].id;
  renderGlossaryModal();
}

function highlightGlossaryOnMap(chId) {
  const ch = GLOSSARY_DATA.find(x => x.id === chId);
  if (!ch) return;
  const files = getGlossaryMatchedFiles(ch);
  if (!files.length) {
    showToast("이 프로젝트에서 해당 원리가 감지된 파일이 없습니다.");
    return;
  }
  closeGlossary();
  if (MODE === "erd") setMode("lane");
  if (ACTIVE_TRACE) clearTrace();
  if (SELECTED_FILE || SELECTED_ERD_MODEL) closeDrawer();
  GLOSSARY_HIGHLIGHT = { id: ch.id, shortTitle: ch._shortTitle || ch.title, files: new Set(files) };
  renderSubbarBadges();
  applyHighlightState();
  showToast(`지도에서 '${GLOSSARY_HIGHLIGHT.shortTitle}' 사용 파일 ${files.length}개를 강조했습니다. (ESC로 해제)`);
}

function clearGlossaryHighlight() {
  if (!GLOSSARY_HIGHLIGHT) return;
  GLOSSARY_HIGHLIGHT = null;
  renderSubbarBadges();
  applyHighlightState();
}

function renderGlossaryModal() {
  const body = document.getElementById("glossaryBody");
  if (!body || !GLOSSARY_DATA.length) return;
  const activeIdx = Math.max(0, GLOSSARY_DATA.findIndex(ch => ch.id === GLOSSARY_ACTIVE_ID));
  const ch = GLOSSARY_DATA[activeIdx];
  GLOSSARY_ACTIVE_ID = ch.id;
  const matchedFiles = getGlossaryMatchedFiles(ch);
  const examples = ch.examples || [];
  const prevCh = activeIdx > 0 ? GLOSSARY_DATA[activeIdx - 1] : null;
  const nextCh = activeIdx < GLOSSARY_DATA.length - 1 ? GLOSSARY_DATA[activeIdx + 1] : null;

  body.innerHTML = `
    <div class="gloss-shell">
      <nav class="gloss-nav" aria-label="API 요청 흐름 6단계">
        <div class="gloss-nav-label">
          <span>API 요청 흐름 6단계</span>
          <span>${activeIdx + 1} / ${GLOSSARY_DATA.length}</span>
        </div>
        ${GLOSSARY_DATA.map((item) => {
          const cnt = getGlossaryMatchedFiles(item).length;
          const isActive = item.id === ch.id;
          return `
            <button type="button" class="gloss-step-btn ${isActive ? "active" : ""}" data-gloss-step="${esc(item.id)}" style="--g-accent:${item._accent};" aria-current="${isActive ? "step" : "false"}">
              <span class="gloss-step-num">${item._step}</span>
              <span class="gloss-step-info">
                <span class="gloss-step-stage">
                  <span class="gloss-step-stage-txt">${esc(item._stage)}</span>
                  <span class="gloss-step-count ${cnt ? "has-match" : ""}">${cnt ? `${cnt}개 파일` : "미사용"}</span>
                </span>
                <span class="gloss-step-name">${esc(item._shortTitle)}</span>
              </span>
            </button>
          `;
        }).join("")}
      </nav>

      <section class="gloss-detail" style="--g-accent:${ch._accent};">
        <div class="gloss-detail-scroll">
          <div class="gloss-hero">
            <div class="gloss-hero-top">
              <div class="gloss-hero-chips">
                <span class="gloss-stage-label">${ch._step}단계 · ${esc(ch._stage)}</span>
                <span class="mini-chip">${esc(ch.badge)}</span>
                <span class="mini-chip">내 프로젝트 ${matchedFiles.length}개 파일</span>
              </div>
              <button type="button" class="btn btn-ghost" data-gloss-map="${esc(ch.id)}" ${matchedFiles.length ? "" : "disabled"}>
                지도에서 ${matchedFiles.length}개 파일 강조
              </button>
            </div>
            <h3 class="gloss-title">${esc(ch.title)}</h3>
            <div class="gloss-analogy">${formatGlossaryText(ch.analogy)}</div>
          </div>

          ${buildGlossaryVisual(ch)}

          <details class="disclose">
            <summary>왜 쓰나요? · 핵심 정리</summary>
            <div class="disclose-body">
              <div>${formatGlossaryText(ch.why)}</div>
              <ul class="gloss-more-list">
                ${(ch.points || []).map(pt => `<li>${formatGlossaryText(pt)}</li>`).join("")}
              </ul>
            </div>
          </details>

          <details class="disclose gloss-ex-section">
            <summary>내 프로젝트에서 실제로 쓰인 코드 (${examples.length ? `${examples.length}건` : "감지 없음"})</summary>
            <div class="disclose-body">
              ${examples.length ? `
                <div class="gloss-ex-list">
                  ${examples.map(ex => `
                    <button type="button" class="gloss-ex-row" data-gloss-jump="${esc(ex.file)}" data-gloss-line="${Number(ex.line) || 1}">
                      <span class="gloss-ex-main">
                        <span class="gloss-ex-loc mono">
                          <span class="text-path">${esc(ex.file)}</span>
                          <span class="gloss-ex-line-pill">L${Number(ex.line) || 1}</span>
                        </span>
                        <span class="gloss-ex-code mono">${esc(ex.code)}</span>
                      </span>
                      <span class="gloss-ex-go">코드 보기 →</span>
                    </button>
                  `).join("")}
                </div>
              ` : `<div class="empty-state">아직 이 프로젝트에서 이 문법이 감지되지 않았습니다.</div>`}
            </div>
          </details>
        </div>

        <div class="gloss-detail-foot">
          <div class="gloss-foot-nav">
            <button type="button" class="btn btn-ghost" ${prevCh ? `data-gloss-step="${esc(prevCh.id)}"` : "disabled"} style="font-size:12px;">
              ← ${prevCh ? esc(prevCh._stage) : "이전"}
            </button>
            <button type="button" class="btn btn-ghost" ${nextCh ? `data-gloss-step="${esc(nextCh.id)}"` : "disabled"} style="font-size:12px;">
              ${nextCh ? esc(nextCh._stage) : "다음"} →
            </button>
          </div>
          <span style="font-size:11px;color:var(--muted);">방향키(↑↓)로 단계 이동 · ESC 닫기</span>
        </div>
      </section>
    </div>
  `;
}

async function openGlossary(initialId = "") {
  const bg = document.getElementById("glossaryBg");
  bg.classList.add("open");
  const modalEl = bg.querySelector(".modal");
  if (modalEl) modalEl.classList.add("gloss-modal");
  const body = document.getElementById("glossaryBody");
  body.classList.add("gloss-modal-body");
  bindGlossaryEvents(body);
  body.innerHTML = `<div style="text-align:center;padding:48px 20px;color:var(--muted);">내 프로젝트 코드에서 실제 예시를 수집하는 중...</div>`;

  try {
    const res = await fetch("/api/glossary");
    const list = await res.json();
    GLOSSARY_DATA = orderedGlossaryChapters(list);
    if (initialId && GLOSSARY_DATA.some(c => c.id === initialId)) {
      GLOSSARY_ACTIVE_ID = initialId;
    } else if (!GLOSSARY_DATA.some(c => c.id === GLOSSARY_ACTIVE_ID) && GLOSSARY_DATA.length) {
      GLOSSARY_ACTIVE_ID = GLOSSARY_DATA[0].id;
    }
    renderGlossaryModal();
  } catch {
    body.innerHTML = `<div style="text-align:center;padding:48px 20px;color:var(--red);">원리 도감 데이터를 불러오지 못했습니다.</div>`;
  }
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

  document.getElementById("traceSteps").innerHTML = ACTIVE_TRACE.trace.map((st, idx) => `
    ${idx > 0 ? '<span class="trace-arrow"></span>' : ''}
    <div class="trace-pill ${TRACE_STEP_IDX === idx ? 'active' : ''}" onclick="focusTraceStep(${idx})">
      <div style="font-size:var(--fs-desc);font-weight:600;color:var(--accent);">${idx + 1}. ${esc(st.title)}</div>
      <div class="mono" style="font-size:var(--fs-meta);color:var(--text);">${esc(st.file)}</div>
      <div style="font-size:var(--fs-meta);color:var(--muted);max-width:185px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(st.detail)}</div>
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
  if (typeof closeDiagPopover === "function") closeDiagPopover(false);
  if (MODE === "lane") drawLaneEdges();
});

document.addEventListener("keydown", (e) => {
  const diagTrigger = e.target && e.target.closest && e.target.closest("[data-diag-count], [data-diag-toggle]");
  if (diagTrigger && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    diagTrigger.click();
    return;
  }
  const card = e.target && e.target.closest && e.target.closest(".node-card, .erd-card");
  if (card && e.target === card && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    card.click();
    return;
  }
  const tab = e.target && e.target.closest && e.target.closest(".stab, .xtab, .dtab");
  if (tab && (e.key === "ArrowRight" || e.key === "ArrowLeft" || e.key === "Home" || e.key === "End")) {
    const bar = tab.parentElement;
    const cls = tab.classList.contains("stab") ? ".stab" : (tab.classList.contains("xtab") ? ".xtab" : ".dtab");
    const tabs = bar ? Array.from(bar.querySelectorAll(cls)) : [];
    const idx = tabs.indexOf(tab);
    if (idx !== -1 && tabs.length > 1) {
      e.preventDefault();
      let nextIdx = idx;
      if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabs.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabs.length) % tabs.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = tabs.length - 1;
      const nextTab = tabs[nextIdx];
      nextTab.focus();
      nextTab.click();
      return;
    }
  }
  const glossOpen = document.getElementById("glossaryBg").classList.contains("open");
  if (glossOpen && (e.key === "ArrowUp" || e.key === "ArrowLeft")) {
    e.preventDefault();
    stepGlossaryChapter(-1);
    return;
  }
  if (glossOpen && (e.key === "ArrowDown" || e.key === "ArrowRight")) {
    e.preventDefault();
    stepGlossaryChapter(1);
    return;
  }
  if (e.key === "Escape") {
    if (typeof isDiagPopoverOpen === "function" && isDiagPopoverOpen()) { closeDiagPopover(true); return; }
    const more = document.getElementById("moreWrap");
    if (more && more.classList.contains("open")) { closeMoreMenu(); return; }
    if (glossOpen) closeGlossary();
    else if (ACTIVE_TRACE) clearTrace();
    else if (SELECTED_FILE || SELECTED_ERD_MODEL) closeDrawer();
    else if (GLOSSARY_HIGHLIGHT) clearGlossaryHighlight();
  }
});
document.addEventListener("click", (e) => {
  const diagToggle = e.target.closest && e.target.closest("[data-diag-toggle]");
  if (diagToggle) {
    e.stopPropagation();
    if (typeof toggleDiagOverlay === "function") toggleDiagOverlay();
    return;
  }
  const diagCount = e.target.closest && e.target.closest("[data-diag-count]");
  if (diagCount) {
    e.stopPropagation();
    if (typeof openDiagPopover === "function") openDiagPopover(diagCount);
    return;
  }
  const diagClose = e.target.closest && e.target.closest("[data-diag-close]");
  if (diagClose) {
    e.stopPropagation();
    if (typeof closeDiagPopover === "function") closeDiagPopover(true);
    return;
  }
  const ruleOpen = e.target.closest && e.target.closest("[data-rule-open]");
  if (ruleOpen) {
    e.stopPropagation();
    const ruleId = ruleOpen.dataset.ruleOpen;
    if (typeof closeDiagPopover === "function") closeDiagPopover(false);
    if (ruleId && typeof openRuleInCatalog === "function") openRuleInCatalog(ruleId);
    return;
  }
  const popJump = e.target.closest && e.target.closest("#diagPopover [data-jump]");
  if (popJump) {
    // 의도: 진단 항목의 파일은 지도에 보이는 파일로 제한하지 않는다(서비스·헬퍼 파일도 열어야 한다). 필터링 조건을 넣지 말 것.
    e.stopPropagation();
    if (typeof e.stopImmediatePropagation === "function") e.stopImmediatePropagation();
    const targetFile = popJump.dataset.jump;
    const line = Number(popJump.dataset.line) || 1;
    if (typeof closeDiagPopover === "function") closeDiagPopover(false);
    if (targetFile) {
      if (!targetFile.endsWith(".py") && typeof onTreeFileClick === "function") onTreeFileClick(targetFile, false);
      else jumpCode(targetFile, line);
    }
    return;
  }
  if (typeof isDiagPopoverOpen === "function" && isDiagPopoverOpen()) {
    const pop = document.getElementById("diagPopover");
    if (pop && !pop.contains(e.target)) closeDiagPopover(false);
  }
  const clearEvBtn = e.target.closest && e.target.closest("[data-clear-file-events]");
  if (clearEvBtn) {
    e.stopPropagation();
    if (typeof clearFileEvents === "function") clearFileEvents(true);
    return;
  }
  const replayEvBtn = e.target.closest && e.target.closest("[data-replay-file-events]");
  if (replayEvBtn) {
    e.stopPropagation();
    if (typeof replayFileEventBlinks === "function") replayFileEventBlinks();
    return;
  }
  const retryBtn = e.target.closest && e.target.closest("[data-map-retry]");
  if (retryBtn) {
    e.stopPropagation();
    loadMap(true);
    return;
  }
  const drawerLink = e.target.closest && e.target.closest("[data-drawer-file]");
  if (drawerLink) {
    selectFile(drawerLink.dataset.drawerFile);
    return;
  }
  const wrap = document.getElementById("moreWrap");
  if (wrap && wrap.classList.contains("open") && !wrap.contains(e.target)) closeMoreMenu();
});

initShowHints();
initDrawerResize();
initLiveStatus();
const _laneViewEl = document.getElementById("laneView");
if (_laneViewEl) _laneViewEl.addEventListener("scroll", () => closeDiagPopover(false), { passive: true });
loadMap(false);
setInterval(pollChanges, 2000);
