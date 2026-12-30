// js/studio.js — 스튜디오 기능 (xray.js 위에 덧씌움: 추적·진단·샌드박스·에러 점멸)
// 전역 함수/변수를 공유합니다. index.html에서 map.js → xray.js → studio.js 순서로 불러와야 합니다.
document.addEventListener("click", (e) => {
  const aTab = e.target.closest("#auditBg .stab[data-atab]");
  if (aTab) { loadAuditTab(aTab.dataset.atab); return; }
  const rScope = e.target.closest("[data-report-scope]");
  if (rScope) { setAuditReportScope(rScope.dataset.reportScope); return; }
  const rCopy = e.target.closest("[data-report-copy]");
  if (rCopy) { copyAuditReportMd(); return; }
  const auditBtn = e.target.closest("[data-audit-cat],[data-audit-sev],[data-audit-lesson]");
  if (auditBtn) {
    if (auditBtn.dataset.auditCat) setAuditFilter(auditBtn.dataset.auditCat);
    if (auditBtn.dataset.auditSev) setAuditSev(auditBtn.dataset.auditSev);
    if (auditBtn.dataset.auditLesson) setAuditLesson(auditBtn.dataset.auditLesson);
    return;
  }
  const authFilter = e.target.closest("[data-auth-filter]");
  if (authFilter) { setAuthFilter(authFilter.dataset.authFilter); return; }
  const ruleToggle = e.target.closest("[data-rule-toggle]");
  if (ruleToggle && !e.target.closest(".lesson-chip")) { toggleRule(ruleToggle.dataset.ruleToggle); return; }
  const ruleCat = e.target.closest("[data-rule-cat]");
  if (ruleCat) { setRulesCategory(ruleCat.dataset.ruleCat); return; }
  const clip = e.target.closest("[data-clip]");
  if (clip) { clip.classList.toggle("open"); return; }
  const detectFilter = e.target.closest("[data-detect-filter]");
  if (detectFilter) { DETECT_FILTER = detectFilter.dataset.detectFilter || "ALL"; renderDeepTab(); return; }
  const link = e.target.closest("[data-jump]");
  if (!link) return;
  if (link.closest("#auditBg")) closeStudioModal("auditBg");
  if (link.dataset.jump.endsWith(".py")) jumpCode(link.dataset.jump, Number(link.dataset.line) || 1);
  else onTreeFileClick(link.dataset.jump, false);
});

document.addEventListener("input", (e) => {
  const search = e.target.closest("#rulesSearch");
  if (search) setRulesQuery(search.value);
});

document.addEventListener("keydown", (e) => {
  const ruleHead = e.target.closest("[data-rule-toggle]");
  if (ruleHead && !e.target.closest(".lesson-chip") && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    toggleRule(ruleHead.dataset.ruleToggle);
    return;
  }
  const clip = e.target.closest("[data-clip]");
  if (clip && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); clip.classList.toggle("open"); }
});

function closeStudioModal(id) {
  const el = document.getElementById(id);
  if (el?.classList.contains("open")) {
    el.classList.remove("open");
    if (id === "comprehensiveReportBg") document.getElementById("btnMore").focus();
  }
}

const _typeIcon = typeIcon;
typeIcon = function(kind) {
  if (kind === 'test') return `<svg class="type-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7"/><path d="M7 16h10"/></svg>`;
  return _typeIcon(kind);
};

const LESSON_BASE_URL = "https://myanjini.github.io/fastapi-rest-api/";
const LESSON_URLS = {
  P22: LESSON_BASE_URL + "s7/p22/s7-p22-01.html",
  P23: LESSON_BASE_URL + "s7/p23/s7-p23-01.html",
  P24: LESSON_BASE_URL + "s7/p24/s7-p24-01.html",
  P25: LESSON_BASE_URL + "s7/p25/s7-p25-01.html",
  P26: LESSON_BASE_URL + "s8/p26/s8-p26-01.html",
  P27: LESSON_BASE_URL + "s8/p27/s8-p27-01.html",
  P28: LESSON_BASE_URL + "s8/p28/s8-p28-01.html",
  P29: LESSON_BASE_URL + "s9/p29/s9-p29-01.html",
  P30: LESSON_BASE_URL + "s9/p30/s9-p30-01.html",
  P31: LESSON_BASE_URL + "s9/p31/s9-p31-01.html",
  P32: LESSON_BASE_URL + "s9/p32/s9-p32-01.html",
  P33: LESSON_BASE_URL + "s10/p33/s10-p33-01.html",
  P34: LESSON_BASE_URL + "s10/p34/s10-p34-01.html",
  P35: LESSON_BASE_URL + "s10/p35/s10-p35-01.html",
};
function lessonChip(code) {
  const key = String(code || "").trim();
  const url = LESSON_URLS[key] || LESSON_BASE_URL;
  return `<a class="mini-chip lesson-chip" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(key || "강의")}</a>`;
}

function accessSummary(ep) {
  const text = ep && ep.access_summary;
  if (!text) return "";
  const file = ep.access_file;
  const line = Number(ep.access_line) || 1;
  const jumpAttr = file ? ` data-jump="${esc(file)}" data-line="${line}"` : "";
  const body = `<div class="access-summary"${jumpAttr}>${esc(text)}</div>`;
  if (String(text).length <= 32) return body;
  return `<div class="access-row">${body}<button type="button" class="access-toggle" data-access-toggle="1" aria-expanded="false">더 보기</button></div>`;
}

function copyStudioText(txt, msg = "클립보드에 복사했습니다.") {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => showToast(msg)).catch(() => {});
  }
}

/* ================== API 심층 분석 모달 ================== */
let DEEP_TAB = "auth";
let DEEP_CACHE = {};
let AUTH_FILTER = "ALL";
let DETECT_FILTER = "ALL";
let CONTRACT_QUERY = "";
let CONTRACT_CATEGORY = "ALL";
const DEEP_SEV_KO = { CRITICAL: "치명", HIGH: "높음", MEDIUM: "중간", LOW: "낮음" };

function deepSevLabel(sev) {
  const key = String(sev || "").toUpperCase();
  return DEEP_SEV_KO[key] || String(sev || "");
}

function renderClipText(raw, limit = 48) {
  const text = String(raw || "");
  if (text.length <= limit) return `<span class="mono text-path">${esc(text)}</span>`;
  return `<div class="env-clip-row"><span class="env-clip mono text-path">${esc(text)}</span><button type="button" class="access-toggle" data-clip-toggle="1" aria-expanded="false">더 보기</button></div>`;
}

document.addEventListener("click", (e) => {
  const accessBtn = e.target.closest("[data-access-toggle]");
  if (accessBtn) {
    const row = accessBtn.closest(".access-row");
    const target = row && row.querySelector(".access-summary");
    if (target) {
      const opened = target.classList.toggle("open");
      accessBtn.setAttribute("aria-expanded", opened ? "true" : "false");
      accessBtn.textContent = opened ? "접기" : "더 보기";
    }
    return;
  }
  const clipBtn = e.target.closest("[data-clip-toggle]");
  if (clipBtn) {
    const row = clipBtn.closest(".env-clip-row");
    const target = row && row.querySelector(".env-clip");
    if (target) {
      const opened = target.classList.toggle("open");
      clipBtn.setAttribute("aria-expanded", opened ? "true" : "false");
      clipBtn.textContent = opened ? "접기" : "더 보기";
    }
    return;
  }
  const jumpEl = e.target.closest("[data-jump]");
  if (jumpEl) {
    if (jumpEl.closest("#deepBg")) closeStudioModal("deepBg");
    if (jumpEl.closest("#liveErrBg")) closeStudioModal("liveErrBg");
  }
});

function openDeepAnalysis(tab = "auth") {
  document.getElementById("deepBg").classList.add("open");
  loadDeepTab(tab, true);
}

async function loadDeepTab(tab, force = false) {
  DEEP_TAB = tab;
  document.querySelectorAll("#deepBg .stab").forEach(b => b.classList.toggle("active", b.dataset.dtab === tab));
  const body = document.getElementById("deepBody");

  const apiMap = {
    auth: "/api/auth_matrix",
    contract: "/api/contracts",
    db: "/api/db_overview",
    outbound: "/api/outbound",
    testmap: "/api/test_map",
    envflow: "/api/env_flow",
    detect: "/api/detect_coverage",
  };
  if (force || !DEEP_CACHE[tab]) {
    body.innerHTML = `<div class="empty-state">분석 데이터를 불러오는 중...</div>`;
    const res = await fetch(apiMap[tab]);
    DEEP_CACHE[tab] = await res.json();
  }
  renderDeepTab();
}

function setAuthFilter(f) { AUTH_FILTER = f; renderDeepTab(); }
function onContractFilter(v) { CONTRACT_QUERY = v.toLowerCase(); renderDeepTab(); }
function contractCategory(c) {
  if (c.tags && c.tags.length) return c.tags[0];
  const match = String(c.full_path || "").match(/^\/([^/]+)/);
  return match ? `/${match[1]}` : "기타";
}
function setContractCategory(category) { CONTRACT_CATEGORY = category; renderDeepTab(); }

function renderDeepTab() {
  const body = document.getElementById("deepBody");
  const d = DEEP_CACHE[DEEP_TAB];
  if (!d) return;
  if (d.error) {
    body.innerHTML = `<div class="sec-box">${esc(d.error)}</div>`;
    return;
  }

  if (DEEP_TAB === "testmap") { renderTestMap(d, body); return; }
  if (DEEP_TAB === "envflow") { renderEnvFlow(d, body); return; }
  if (DEEP_TAB === "detect") { renderDetectCoverage(d, body); return; }

  /* --- 탭 1: 1. 인증·인가 매트릭스 --- */
  if (DEEP_TAB === "auth") {
    const s = d.summary;
    const st = d.security_stack;
    const rows = d.endpoints.filter(e => AUTH_FILTER === "ALL" || e.level === AUTH_FILTER);
    const stackItems = [
      ...st.schemes.map(x => x.scheme),
      ...st.token_libs,
      ...st.hashing,
    ];

    body.innerHTML = `
      <div class="sec-head" style="margin-bottom:var(--space-3);">
        <div>
          <div class="sec-head-title">API 접근 제어 현황</div>
          <div class="sec-head-desc">
            전체 ${s.total} · 공개 ${s.public} · 로그인 필요(401) <span style="color:var(--gold);font-weight:600;">${s.auth_required}</span> · 권한/소유자(403) <span style="color:var(--purple);font-weight:600;">${s.rbac_or_owner}</span>
          </div>
        </div>
        <div class="seg-toggle">
          <button class="seg-btn ${AUTH_FILTER==='ALL'?'active':''}" data-auth-filter="ALL">전체 (${s.total})</button>
          <button class="seg-btn ${AUTH_FILTER==='PUBLIC'?'active':''}" data-auth-filter="PUBLIC">공개 (${s.public})</button>
          <button class="seg-btn ${AUTH_FILTER==='AUTH_REQUIRED'?'active':''}" data-auth-filter="AUTH_REQUIRED">401 (${s.auth_required})</button>
          <button class="seg-btn ${AUTH_FILTER==='RBAC_OR_OWNER'?'active':''}" data-auth-filter="RBAC_OR_OWNER">403 (${s.rbac_or_owner})</button>
          <button class="seg-btn ${AUTH_FILTER==='UNVERIFIED'?'active':''}" data-auth-filter="UNVERIFIED">확인 필요 (${esc(s.unverified || 0)})</button>
        </div>
      </div>

      ${(stackItems.length || d.login_endpoints.length) ? `
        <details class="disclose" style="margin-bottom:var(--space-3);">
          <summary>인증 방식 · 토큰 발급 (${stackItems.length ? esc(stackItems.slice(0, 3).join(" · ")) : "구성 보기"})</summary>
          <div class="disclose-body">
            ${stackItems.length ? `<div style="margin-bottom:var(--space-2);color:var(--muted);">감지된 구성: <span style="color:var(--text);">${esc(stackItems.join(" · "))}</span></div>` : ""}
            ${d.login_endpoints.length ? `<div style="display:flex;gap:var(--space-2);flex-wrap:wrap;">${d.login_endpoints.map(le => `<button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="closeStudioModal('deepBg'); openSandbox('${esc(le.id)}');">로그인 토큰 발급 (${esc(le.full_path)})</button>`).join("")}</div>` : ""}
          </div>
        </details>` : ""}

      ${d.warnings.length ? `
        <div class="sec-box" style="border-color:var(--gold);">
          <div class="sec-title"><span style="color:var(--gold);">공개 쓰기(POST/PUT/PATCH/DELETE) API 점검 (${d.warnings.length}건)</span></div>
          ${d.warnings.map(w => `
            <div class="deep-sub-row">
              <span>• ${esc(w.message)}</span>
              <span class="line-jump mono" onclick="closeStudioModal('deepBg'); jumpCode('${esc(w.file)}', ${w.line});">${esc(w.file)}:${w.line}</span>
            </div>
          `).join("")}
        </div>` : ""}

      <div class="sec-box" style="overflow-x:auto;">
        <table class="mini-table">
          <thead><tr><th>API</th><th>접근 등급</th><th>감지된 근거 (Depends / 401·403 / 소유자 검사)</th><th>동작</th></tr></thead>
          <tbody>
            ${rows.map(ep => `
              <tr>
                <td style="max-width:340px;"><div class="mono text-path"><b style="color:var(--accent);font-weight:600;">${esc(ep.method)}</b> ${esc(ep.full_path)}</div>${accessSummary(ep)}</td>
                <td style="white-space:nowrap;"><span class="mini-chip auth-${esc(ep.level)}">${esc(ep.level_label)}</span>${ep.level_reason ? `<details class="disclose"><summary>근거 보기</summary><div class="disclose-body">${esc(ep.level_reason)}</div></details>` : ""}</td>
                <td style="font-size:var(--fs-desc);color:var(--muted);">${esc(ep.reasons.join(" · "))}</td>
                <td style="white-space:nowrap;">
                  <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="closeStudioModal('deepBg'); jumpCode('${esc(ep.file)}', ${ep.line});">코드</button>
                  <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="closeStudioModal('deepBg'); openSandbox('${esc(ep.id)}');">테스트</button>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
    return;
  }

  /* --- 탭 2: 2. 미들웨어·전역 예외 + API 계약서 --- */
  if (DEEP_TAB === "contract") {
    const p = d.pipeline;
    const categoryCounts = d.contracts.reduce((counts, c) => {
      const category = contractCategory(c);
      counts[category] = (counts[category] || 0) + 1;
      return counts;
    }, {});
    const categories = Object.entries(categoryCounts).sort((a, b) => a[0].localeCompare(b[0], "ko"));
    const contracts = d.contracts.filter(c =>
      (CONTRACT_CATEGORY === "ALL" || contractCategory(c) === CONTRACT_CATEGORY) &&
      (!CONTRACT_QUERY || `${c.method} ${c.full_path} ${c.func_name} ${c.summary}`.toLowerCase().includes(CONTRACT_QUERY))
    );

    body.innerHTML = `
      <div class="sec-head" style="margin-bottom:var(--space-2);">
        <div>
          <div class="sec-head-title">HTTP 요청·응답 파이프라인</div>
          <div class="sec-head-desc">미들웨어 ${p.middlewares.length} · 전역 예외처리기 ${p.exception_handlers.length} · 정적 마운트 ${p.static_mounts.length}</div>
        </div>
      </div>
      <div class="pipe-row">
        ${p.stages.map(st => `
          <div class="pipe-box">
            <div style="font-size:var(--fs-body);font-weight:600;color:var(--text);margin-bottom:var(--space-1);">${st.order}. ${esc(st.name)}</div>
            <div style="font-size:var(--fs-desc);color:var(--muted);line-height:1.55;">${esc(st.desc)}</div>
            ${st.items.length ? `<div style="margin-top:var(--space-2);">${st.items.map(it => `<div class="line-jump mono" style="display:block;margin-top:var(--space-1);" onclick="closeStudioModal('deepBg'); jumpCode('${esc(it.file)}', ${it.line});">${esc(it.name || it.exception)} <small style="color:var(--muted);">(${esc(it.file)}:${it.line})</small></div>`).join("")}</div>` : ""}
          </div>
        `).join("")}
      </div>

      ${(p.lifespans.length || p.static_mounts.length) ? `
        <div class="sec-box" style="display:flex;gap:var(--space-4);flex-wrap:wrap;font-size:var(--fs-desc);">
          ${p.lifespans.map(l => `<span><b style="font-weight:600;">Lifespan:</b> <span class="mono" style="color:var(--accent);">${esc(l.name)}</span> (${esc(l.file)}:${l.line})</span>`).join("")}
          ${p.static_mounts.map(m => `<span><b style="font-weight:600;">정적 마운트:</b> <span class="mono" style="color:var(--green);">${esc(m.path)}</span> → ${esc(m.target)}</span>`).join("")}
        </div>` : ""}

      <div class="sec-head" style="margin:var(--space-3) 0;">
        <div>
          <div class="sec-head-title">API 계약서 목록 (${contracts.length}/${d.contracts.length})</div>
          <div class="sec-head-desc">상태 코드를 클릭하면 해당 예외·반환 줄로 이동합니다.</div>
        </div>
        <div class="contract-toolbar">
          <select class="api-select" aria-label="API 종류 선택" id="contractCategory" onchange="setContractCategory(this.value)">
            <option value="ALL" ${CONTRACT_CATEGORY === "ALL" ? "selected" : ""}>전체 (${d.contracts.length})</option>
            ${categories.map(([category, count]) => `<option value="${esc(category)}" ${CONTRACT_CATEGORY === category ? "selected" : ""}>${esc(category)} (${count})</option>`).join("")}
          </select>
          <input class="sb-input" style="max-width:260px;" placeholder="경로·메서드·함수명 검색..." value="${esc(CONTRACT_QUERY)}" oninput="onContractFilter(this.value)" />
        </div>
      </div>

      ${contracts.length ? contracts.map(c => {
        const paramRows = [];
        ["path","query","body","header","cookie","form","file"].forEach(k => {
          c.inputs[k].forEach(it => paramRows.push(`<div class="mono" style="font-size:var(--fs-desc);color:var(--text);"><span style="color:var(--accent);font-weight:600;">${k.toUpperCase()}</span> ${esc(it.name)}: <span style="color:var(--muted);">${esc(it.type)}</span></div>`));
        });
        return `
          <div class="finding-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);flex-wrap:wrap;">
              <strong class="mono text-path" style="color:var(--accent);font-size:var(--fs-body);font-weight:600;">${esc(c.method)} ${esc(c.full_path)}</strong>
              <div style="display:flex;gap:var(--space-1);flex-shrink:0;">
                <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="closeStudioModal('deepBg'); openSandbox('${esc(c.id)}');">테스트</button>
                <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="closeStudioModal('deepBg'); jumpCode('${esc(c.file)}', ${c.line});">${esc(c.file)}:${c.line}</button>
              </div>
            </div>
            ${accessSummary(c)}
            <div style="margin-top:var(--space-2);">
              ${c.status_codes.map(sc => {
                const desc = String(sc.desc || "");
                const loc = sc.file ? ` · ${sc.file}${sc.line != null ? ":" + sc.line : ""}` : "";
                const jump = sc.file ? ` data-jump="${esc(sc.file)}" data-line="${Number(sc.line) || 1}"` : "";
                const cls = sc.kind==='success'?'cp-ok':(sc.kind==='validation'?'cp-val':'cp-err');
                return `<span class="code-pill ${cls}" title="${esc(desc + loc)}"${jump}>${sc.code ? esc(sc.code) : 'EXC'} ${esc(desc.slice(0,32))}</span>`;
              }).join("")}
            </div>
            <details class="disclose" style="margin-top:var(--space-2);">
              <summary>파라미터 · 응답 상세 (입력 ${paramRows.length}개 · ${esc(c.response_model)})</summary>
              <div class="disclose-body">
                ${c.summary ? `<div style="margin-bottom:var(--space-2);color:var(--text);">${esc(c.summary)}</div>` : ""}
                <div style="margin-bottom:var(--space-2);color:var(--muted);">형식: <span class="mono" style="color:var(--text);">${esc(c.content_type)}</span> · 응답: <span class="mono" style="color:var(--green);">${esc(c.response_model)} (${esc(c.response_kind)})</span></div>
                ${paramRows.length ? `<div style="display:flex;flex-direction:column;gap:var(--space-1);">${paramRows.join("")}</div>` : `<div style="color:var(--muted);">입력 파라미터가 없습니다.</div>`}
              </div>
            </details>
          </div>
        `;
      }).join("") : `<div class="empty-state">조건에 맞는 API 계약서가 없습니다.</div>`}
    `;
    return;
  }

  /* --- 탭 3: 3. 실시간 SQLite DB & 로그 SQL --- */
  if (DEEP_TAB === "db") {
    const dbs = d.databases || [];
    const sqls = d.log_sqls || [];
    body.innerHTML = `
      <details class="disclose" style="margin-bottom:var(--space-3);">
        <summary>실시간 행 변화 비교 안내</summary>
        <div class="disclose-body">
          상단의 <b>API 테스트</b>에서 POST/PUT/PATCH/DELETE 요청을 실행하면, 실행 전·후 SQLite 테이블에서 추가·수정·삭제된 실제 행을 자동으로 비교해 보여 줍니다. 비밀번호와 토큰 컬럼은 자동 마스킹됩니다.
        </div>
      </details>

      ${dbs.length ? dbs.map(db => `
        <div class="sec-box">
          <div class="sec-head" style="margin-bottom:var(--space-2);">
            <div class="sec-head-title mono" style="color:var(--green);">${esc(db.path)} (${db.size_kb} KB)</div>
            <span class="mono" style="font-size:var(--fs-meta);color:var(--muted);">DB 버전: ${esc(db.alembic_version || "없음")}</span>
          </div>
          ${db.error ? `<div style="color:var(--red);font-size:var(--fs-desc);margin-bottom:var(--space-2);">${esc(db.error)}</div>` : ""}
          ${db.tables.map(t => `
            <details class="disclose" style="margin-bottom:var(--space-2);" ${t.count > 0 ? "open" : ""}>
              <summary>
                <span class="mono" style="color:var(--green);font-weight:600;">${esc(t.name)}</span>
                <span style="color:var(--muted);margin-left:var(--space-2);">${t.count}행 · 컬럼: ${esc(t.columns.map(c => c.name).join(", "))}</span>
              </summary>
              <div class="disclose-body">
                ${t.rows.length ? `
                  <div style="overflow-x:auto;">
                    <table class="mini-table mono">
                      <thead><tr>${t.columns.map(c => `<th>${esc(c.name)}</th>`).join("")}</tr></thead>
                      <tbody>
                        ${t.rows.map(r => `<tr>${t.columns.map(c => `<td>${esc(r[c.name] === null ? "NULL" : r[c.name])}</td>`).join("")}</tr>`).join("")}
                      </tbody>
                    </table>
                  </div>` : `<div class="empty-state">아직 저장된 행이 없습니다.</div>`}
              </div>
            </details>
          `).join("")}
        </div>
      `).join("") : `<div class="empty-state">로컬 SQLite(.db/.sqlite3) 파일이 감지되지 않았습니다. PostgreSQL/MySQL을 사용 중이라면 SQLAlchemy <code>echo=True</code> 로그를 <code>logs/</code>에 남기면 아래에 실제 SQL이 표시됩니다.</div>`}

      <div class="sec-box">
        <div class="sec-title"><span>logs/ 폴더 최근 실행 SQL (${sqls.length}건)</span></div>
        ${sqls.length ? sqls.map(s => `
          <div class="deep-sub-row" style="justify-content:flex-start;align-items:flex-start;">
            <span class="sql-badge ${esc(s.op)}">${esc(s.op)}</span>
            <span class="mono text-path" style="color:var(--text);word-break:break-all;">${esc(s.sql)}</span>
          </div>
        `).join("") : `<div class="empty-state">logs/ 폴더에서 감지된 SQL 쿼리 로그가 아직 없습니다.</div>`}
      </div>
    `;
    return;
  }

  /* --- 탭 4: 4. 외부 통신 · 파일 업로드 · pytest 테스트 커버리지 --- */
  if (DEEP_TAB === "outbound") {
    const cov = d.coverage;
    body.innerHTML = `
      <div class="sec-head" style="margin-bottom:var(--space-2);">
        <div>
          <div class="sec-head-title">pytest API 테스트 커버리지</div>
          <div class="sec-head-desc">테스트 파일 ${cov.test_files.length}개 · 미작성 API ${cov.untested_endpoints}개</div>
        </div>
        <strong class="mono" style="font-size:var(--fs-title);font-weight:600;color:${cov.percent>=70?'var(--green)':'var(--gold)'};">${cov.covered_endpoints} / ${cov.total_endpoints} (${cov.percent}%)</strong>
      </div>
      <div class="cov-bar-bg" style="margin-bottom:var(--space-3);"><div class="cov-bar-fill" style="width:${cov.percent}%;"></div></div>
      <details class="disclose" style="margin-bottom:var(--space-3);">
        <summary>테스트 파일 목록 (${cov.test_files.length}개)</summary>
        <div class="disclose-body">
          ${cov.test_files.length
            ? cov.test_files.map(tf => `<div class="mono text-path">${esc(tf)}</div>`).join("")
            : `<div class="empty-state">테스트 파일이 없습니다. tests/test_api.py에 TestClient 테스트를 추가하면 자동으로 집계됩니다.</div>`}
        </div>
      </details>

      <div class="sb-grid">
        <div class="sec-box">
          <div class="sec-title"><span>파일 업로드 핸들러 (${d.upload_handlers.length}) · 로컬 저장소</span></div>
          ${d.upload_dirs.map(u => `
            <div class="deep-item-card">
              <b class="mono" style="color:var(--green);font-weight:600;">${esc(u.dir)}/</b> · 파일 <b style="font-weight:600;">${u.file_count}개</b> (${u.total_kb} KB)
              <div style="color:var(--muted);margin-top:var(--space-1);">하위폴더: ${esc(u.subdirs.join(", ") || "-")} · 확장자: ${esc(JSON.stringify(u.extensions))}</div>
            </div>
          `).join("")}
          ${d.upload_handlers.length ? d.upload_handlers.map(h => `
            <div class="deep-item-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);">
                <strong class="mono" style="color:var(--accent);font-weight:600;">${esc(h.func)}()</strong>
                <span class="line-jump mono" onclick="closeStudioModal('deepBg'); jumpCode('${esc(h.file)}', ${h.line});">${esc(h.file)}:${h.line}</span>
              </div>
              <div style="display:flex;flex-wrap:wrap;gap:var(--space-1);margin-top:var(--space-1);">${h.protections.slice(0, 3).map(p => `<span class="mini-chip" style="color:var(--green);">${esc(p)}</span>`).join("") || '<span class="mini-chip" style="color:var(--red);">검증 로직 미감지</span>'}${h.protections.length > 3 ? `<span class="testmap-via">외 ${h.protections.length - 3}건</span>` : ""}</div>
              ${h.missing_warning ? `<div style="color:var(--gold);margin-top:var(--space-1);">${esc(h.missing_warning)}</div>` : ""}
            </div>
          `).join("") : `<div class="empty-state">감지된 UploadFile 핸들러가 없습니다.</div>`}
        </div>

        <div class="sec-box">
          <div class="sec-title"><span>외부 HTTP 호출 (${d.outbound_calls.length}) · 백그라운드 작업 (${d.background_tasks.length})</span></div>
          ${d.background_tasks.map(b => `
            <div class="deep-item-card">
              <div style="display:flex;justify-content:space-between;gap:var(--space-2);">
                <strong style="color:var(--purple);font-weight:600;">${esc(b.kind)}: <span class="mono">${esc(b.task)}</span></strong>
                <span class="line-jump mono" onclick="closeStudioModal('deepBg'); jumpCode('${esc(b.file)}', ${b.line});">${esc(b.file)}:${b.line}</span>
              </div>
              <div class="mono text-path" style="color:var(--muted);margin-top:var(--space-1);font-size:var(--fs-meta);">${esc(b.snippet)}</div>
            </div>
          `).join("")}
          ${d.outbound_calls.map(o => `
            <div class="deep-item-card">
              <div style="display:flex;justify-content:space-between;gap:var(--space-2);">
                <strong class="mono" style="color:var(--accent);font-weight:600;">${esc(o.lib)}.${esc(o.method)}</strong>
                <span class="line-jump mono" onclick="closeStudioModal('deepBg'); jumpCode('${esc(o.file)}', ${o.line});">${esc(o.file)}:${o.line}</span>
              </div>
              <div class="mono text-path" style="color:var(--muted);margin-top:var(--space-1);font-size:var(--fs-meta);">대상: ${esc(o.target || o.snippet)}</div>
            </div>
          `).join("")}
          ${(!d.outbound_calls.length && !d.background_tasks.length) ? `<div class="empty-state">외부 HTTP 호출이나 백그라운드 작업이 아직 없습니다.</div>` : ""}
        </div>
      </div>

      <div class="sec-box">
        <div class="sec-title"><span>엔드포인트별 테스트 보호 현황</span><span>미작성 ${cov.untested_endpoints}개</span></div>
        ${cov.items.length ? cov.items.map(it => `
          <div class="testmap-row ${it.covered ? "" : "testmap-uncovered"}">
            <span class="testmap-method mono">${esc(it.method)}</span>
            <span class="mono text-path">${esc(it.full_path)}</span>
            <span class="testmap-dot" style="background:var(${it.covered ? "--green" : "--red"});"></span>
            <span class="line-jump mono" onclick="closeStudioModal('deepBg'); jumpCode('${esc(it.file)}', ${it.line});">${esc(it.file)}:${it.line}</span>
            <span class="testmap-via">${it.covered ? "테스트 있음" : "테스트 없음"}</span>
          </div>
        `).join("") : `<div class="empty-state">감지된 API가 없습니다.</div>`}
      </div>
    `;
  }
}

function renderTestMap(d, body) {
  const s = d.summary || {};
  const viaLabel = v => !v || v === "direct" ? "직접" : v.startsWith("fixture:") ? `픽스처: ${v.slice(8)}` : v.startsWith("helper:") ? `헬퍼: ${v.slice(7)}` : v;
  body.innerHTML = `
    <div class="sec-head" style="margin-bottom:var(--space-3);">
      <div>
        <div class="sec-head-title">테스트 지도</div>
        <div class="sec-head-desc">테스트 ${s.tests || 0} · API 커버 ${s.covered || 0}/${s.endpoints || 0} · 픽스처 ${s.fixtures || 0} · 오버라이드 ${s.overrides || 0}</div>
      </div>
    </div>
    ${s.tests ? "" : `<div class="empty-state">테스트 파일이 없습니다. <code>tests/</code> 폴더에 <code>test_*.py</code>를 만들어 보세요 (P22).</div>`}
    <div class="sec-box"><div class="sec-title">엔드포인트별 테스트 보호 현황</div>
      ${(d.endpoints || []).length ? (d.endpoints || []).map(ep => {
        const tests = ep.tests || [];
        const testIcon = typeIcon('test');
        const testItems = (ep.tests || []).map(t => `<div class="testmap-test-row"><button type="button" class="line-jump testmap-test mono" data-jump="${esc(t.file)}" data-line="${Number(t.line) || 1}">${esc(t.func)}</button> <span class="testmap-via">(${esc(viaLabel(t.via))})</span></div>`);
        return `<div class="testmap-row ${ep.covered ? "" : "testmap-uncovered"}">
          <div class="testmap-head">
            <span class="testmap-method mono">${esc(ep.method)}</span>
            <span class="mono text-path">${esc(ep.path)}</span>
            <span class="testmap-dot" style="background:var(${ep.covered ? "--green" : "--red"});"></span>
            <span class="testmap-via">${ep.covered ? `${testIcon} 테스트 ${tests.length}개` : "테스트 없음"}</span>
            ${(ep.status_asserts || []).length ? `<span class="testmap-via mono testmap-head-status">확인 상태: ${esc(ep.status_asserts.join(", "))}</span>` : ""}
          </div>
          ${ep.covered && testItems.length ? `<div class="testmap-tests">${testItems.slice(0, 3).join("")}${testItems.length > 3 ? `<details class="disclose"><summary>테스트 ${testItems.length - 3}개 더 보기</summary><div class="disclose-body">${testItems.slice(3).join("")}</div></details>` : ""}</div>` : ""}
        </div>`;
      }).join("") : `<div class="empty-state">감지된 엔드포인트가 없습니다.</div>`}
    </div>
    <div class="sec-box"><div class="sec-title">픽스처 체인</div><div class="flow-wrap">
      ${(d.fixtures || []).map(f => `<div class="flow-node"><span class="flow-dot"></span><div><strong style="font-weight:600;">${esc(f.name)}</strong> <span class="testmap-via">${esc(f.scope)}${f.yields ? " · 정리 있음" : ""}</span>
        <span class="line-jump mono" data-jump="${esc(f.file)}" data-line="${Number(f.line) || 1}">${esc(f.file)}:${f.line}</span><div class="mono" style="color:var(--muted);font-size:var(--fs-meta);">${esc((f.depends_on || []).join(" → ") || "시작 픽스처")}</div></div></div>`).join("") || `<div class="empty-state">픽스처가 없습니다.</div>`}
    </div></div>
    ${(d.overrides || []).map(o => `<div class="deep-item-card">${esc(o.target)} → ${esc(o.replacement)} <span class="line-jump mono" data-jump="${esc(o.file)}" data-line="${Number(o.line) || 1}">${esc(o.file)}:${o.line}</span> <span class="testmap-via">${o.cleared ? "정리됨" : "정리 안 됨(의심)"}</span></div>`).join("")}
    ${(d.notes || []).map(n => `<div class="finding-card"><div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;"><strong style="font-weight:600;">${esc(n.title)}${String(n.title || "").includes("의심") ? "" : " 의심"}</strong> ${lessonChip(n.lesson || "P23")}</div><div class="finding-desc"><b>무엇인가요?</b> ${esc(n.what || "")}</div><details class="disclose" style="margin-top:var(--space-2);"><summary>왜 중요한가요 · 어떻게 고치나요</summary><div class="disclose-body"><div><b>왜 중요한가요?</b> ${esc(n.why || "")}</div><div style="margin-top:var(--space-1);"><b>어떻게 고치나요?</b> ${esc(n.fix || "")}</div></div></details></div>`).join("")}
    ${SHOW_HINTS ? `<div class="code-hint">오버라이드는 운영 DB 대신 테스트 DB를 꽂는 장치입니다(P23). 픽스처 scope가 function이면 테스트마다 새로 만들어집니다.</div>` : ""}
    ${(d.warnings || []).map(w => `<div class="sec-box">${esc(w)}</div>`).join("")}
  `;
}

function renderEnvFlow(d, body) {
  if (d.error) { body.innerHTML = `<div class="empty-state">${esc(d.error)}</div>`; return; }
  const s = d.summary || {};
  body.innerHTML = `<div class="sec-head" style="margin-bottom:var(--space-3);">
      <div>
        <div class="sec-head-title">환경변수 흐름</div>
        <div class="sec-head-desc">변수 ${s.variables || 0} · 서비스 ${s.services || 0} · 워크플로 ${s.workflows || 0} · 진단 ${s.findings || 0}</div>
      </div>
    </div>
    <div class="sec-box"><div class="sec-title">환경변수 목록</div>${(d.variables || []).map(v => `<div class="deep-item-card"><div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;"><strong class="mono" style="font-weight:600;">${esc(v.name)}</strong> <span class="mini-chip">${esc(v.scope || "runtime")}</span> <span class="mini-chip">${esc(v.status || "ok")}</span>${v.consumer ? `<span class="testmap-via">${esc(v.consumer)}</span>` : ""}</div>
      <div class="flow-wrap" style="margin-top:var(--space-2);">${(v.flow || []).map(step => `<div class="flow-node"><span class="flow-dot"></span>${renderClipText(step)}</div>`).join("") || (v.defined_in || []).map(def => `<div class="flow-node"><span class="flow-dot"></span><div><span class="line-jump mono" data-jump="${esc(def.file)}" data-line="${Number(def.line) || 1}">${esc(def.file)}:${def.line}</span> <span class="testmap-via">${esc(def.kind)} · ${esc(def.value_kind)}</span>${def.value_preview ? renderClipText(def.value_preview) : ""}</div></div>`).join("")}
      ${(v.read_in_code || []).map(read => `<div class="flow-node"><span class="flow-dot"></span><div><span class="line-jump mono" data-jump="${esc(read.file)}" data-line="${Number(read.line) || 1}">${esc(read.file)}:${read.line}</span> <span class="testmap-via">${esc(read.how)} (${esc(read.default_kind)})</span></div></div>`).join("")}</div>
      </div>`).join("") || `<div class="empty-state">감지된 환경변수가 없습니다.</div>`}</div>
    ${(d.hostname_notes || []).length ? `<details class="disclose" style="margin-bottom:var(--space-3);"><summary>컨테이너 호스트명 연결 안내 (${d.hostname_notes.length}개 서비스)</summary><div class="disclose-body">${d.hostname_notes.map(h => `<div class="deep-item-card"><strong style="font-weight:600;">${esc(h.service)}</strong><div>호스트: ${esc(h.from_host || "")}</div><div>컨테이너 간: ${esc(h.from_other_container || "")}</div></div>`).join("")}</div></details>` : ""}
    ${(d.services || []).map(x => `<div class="sec-box"><strong style="font-weight:600;">${esc(x.name)}</strong> <span class="testmap-via">${esc(x.image || x.build || "")}</span> ${(x.ports || []).length ? `<span class="mini-chip">포트 ${(x.ports || []).map(p => `${esc(p.host)}:${esc(p.container)}`).join(", ")}</span>` : ""}</div>`).join("")}
    ${(d.workflows || []).map(w => `<div class="sec-box"><strong style="font-weight:600;">${esc(w.name || w.file)}</strong> ${(w.jobs || []).map(j => `<span class="testmap-via" style="margin-left:var(--space-2);">${esc(j.id)} · secrets ${(j.secrets_used || []).map(esc).join(", ") || "없음"}</span>`).join("")}</div>`).join("")}
    ${(d.findings || []).map(f => `<div class="finding-card"><div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;"><strong style="font-weight:600;">${esc(f.title)}</strong> ${lessonChip(f.lesson || "P27")}</div><div class="finding-desc"><b>무엇인가요?</b> ${esc(f.what)}</div><details class="disclose" style="margin-top:var(--space-2);"><summary>왜 중요한가요 · 어떻게 고치나요</summary><div class="disclose-body"><div><b>왜 중요한가요?</b> ${esc(f.why)}</div><div style="margin-top:var(--space-1);"><b>어떻게 고치나요?</b> ${esc(f.fix)}</div></div></details></div>`).join("")}
    ${SHOW_HINTS ? `<div class="code-hint">컨테이너 안의 localhost는 자기 자신입니다. 같은 compose 네트워크에서는 서비스 이름으로 연결합니다.</div>` : ""}
    ${(d.warnings || []).map(w => `<div class="sec-box">${esc(w)}</div>`).join("")}`;
}

function detectStateClass(status) {
  const key = String(status || "").toUpperCase();
  if (key === "COVERED") return "is-covered";
  if (key === "PARTIAL") return "is-partial";
  if (key === "MISSING") return "is-missing";
  return "is-na";
}

function filterDetectRows(rows, filter) {
  const list = Array.isArray(rows) ? rows : [];
  if (!filter || filter === "ALL") return list;
  return list.filter(ep => ep && ep.overall === filter);
}

function renderDetectCoverage(d, body) {
  if (!d || d.error) {
    body.innerHTML = `<div class="sec-box">${esc((d && d.error) || "분석 데이터를 불러오지 못했습니다.")}</div>`;
    return;
  }
  const activeFilter = (typeof DETECT_FILTER !== "undefined" && DETECT_FILTER) ? DETECT_FILTER : "ALL";
  const endpoints = Array.isArray(d.endpoints) ? d.endpoints : [];
  const summary = d.summary || {};
  const ov = summary.overall || {};
  const total = summary.total != null ? Number(summary.total) : endpoints.length;
  const goodCnt = ov.GOOD != null ? Number(ov.GOOD) : endpoints.filter(e => e.overall === "GOOD").length;
  const reviewCnt = ov.REVIEW != null ? Number(ov.REVIEW) : endpoints.filter(e => e.overall === "REVIEW").length;
  const blindCnt = ov.BLIND != null ? Number(ov.BLIND) : endpoints.filter(e => e.overall === "BLIND").length;

  const sigOrder = [
    { id: "log", title: "로그 남기기" },
    { id: "auth", title: "인증 실패 처리" },
    { id: "exception", title: "예외 처리" },
    { id: "rate", title: "요청 제한" },
  ];
  const signals = Array.isArray(d.signals) ? d.signals : [];
  const sigMap = {};
  signals.forEach(s => { if (s && s.id) sigMap[s.id] = s; });
  const terms = Array.isArray(d.terms) ? d.terms : [];
  const limits = Array.isArray(d.limits) ? d.limits : [];
  const statusFallback = { COVERED: "있음", PARTIAL: "일부", MISSING: "없음", NA: "해당 없음" };
  const overallFallback = { GOOD: "양호", REVIEW: "보강 필요", BLIND: "사각지대" };

  const jumpBtn = (file, line, label) => {
    if (!file) return `<span class="detect-muted">${esc(label || "")}</span>`;
    const ln = Number(line) || 1;
    const text = label || `${file}:${ln}`;
    return `<button type="button" class="line-jump mono" data-jump="${esc(file)}" data-line="${ln}">${esc(text)}</button>`;
  };
  const renderGlobalList = (items) => {
    if (!items.length) return `<span class="detect-muted">없음</span>`;
    return items.map(it => `<span class="detect-global-item"><span class="mono">${esc(it.name || "")}</span>${it.file ? ` ${jumpBtn(it.file, it.line)}` : ""}</span>`).join("");
  };

  const g = d.global || {};
  const gLogging = Array.isArray(g.logging) ? g.logging : [];
  const gExc = g.exception || {};
  const gCatchAll = Array.isArray(gExc.catch_all) ? gExc.catch_all : [];
  const gSpecific = Array.isArray(gExc.specific) ? gExc.specific : [];
  const gRate = Array.isArray(g.rate_limit) ? g.rate_limit : [];
  const rows = filterDetectRows(endpoints, activeFilter);

  const filterChips = [
    { key: "ALL", label: "전체", count: total },
    { key: "BLIND", label: "사각지대", count: blindCnt },
    { key: "REVIEW", label: "보강 필요", count: reviewCnt },
    { key: "GOOD", label: "양호", count: goodCnt },
  ];

  const tableRowsHtml = rows.map(ep => {
    const attention = new Set(Array.isArray(ep.attention) ? ep.attention : []);
    const sigCells = sigOrder.map(({ id }) => {
      const sig = ep[id] || {};
      const status = sig.status || "NA";
      const isRate = id === "rate";
      const rateRequired = isRate && Boolean(sig.required);
      const showDot = status === "MISSING" && attention.has(id) && (!isRate || rateRequired);
      const stateCls = detectStateClass(status);
      const optCls = isRate && !rateRequired ? " is-optional" : "";
      const statusLabel = sig.status_label || statusFallback[status] || status;
      return `<td class="detect-sig-col"><span class="detect-cell">${showDot ? `<span class="detect-dot" aria-hidden="true"></span>` : ""}<span class="detect-state ${stateCls}${optCls}">${esc(statusLabel)}</span>${rateRequired ? `<span class="detect-scope">필수</span>` : ""}${sig.scope_label && sig.scope !== "none" ? `<span class="detect-scope">${esc(sig.scope_label)}</span>` : ""}</span></td>`;
    }).join("");

    const overall = ep.overall || "";
    const overallLabel = ep.overall_label || overallFallback[overall] || overall;
    const isBlind = overall === "BLIND";
    const overallCls = overall === "GOOD" ? "is-good" : isBlind ? "is-blind" : "is-review";
    const methodPath = `${ep.method || ""} ${ep.full_path || ""}`.trim();
    const epLine = Number(ep.line) || 1;

    const evidenceItems = sigOrder.map(({ id, title }) => {
      const sig = ep[id] || {};
      const sigTitle = (sigMap[id] && sigMap[id].title) || title;
      const evs = Array.isArray(sig.evidence) ? sig.evidence : [];
      const evTotal = sig.evidence_total != null ? Number(sig.evidence_total) : evs.length;
      const evHtml = evs.length
        ? `${evs.map(ev => `<span class="detect-ev-item">${jumpBtn(ev.file, ev.line)}${ev.kind ? `<span class="detect-ev-kind mono">${esc(ev.kind)}</span>` : ""}</span>`).join("")}${evTotal > evs.length ? `<span class="detect-muted">외 ${evTotal - evs.length}건</span>` : ""}`
        : `<span class="detect-muted">코드에서 찾지 못했습니다</span>`;
      return `<div class="detect-ev-row"><span class="detect-ev-sig">${esc(sigTitle)}</span><div class="detect-ev-list">${evHtml}</div></div>`;
    }).join("");

    // 서버의 gaps 는 신호 id(log/auth/exception/rate)이므로 signals 의 제목으로 바꿔 보여 준다.
    const sigTitles = Object.fromEntries((Array.isArray(d.signals) ? d.signals : []).map(s => [s.id, s.title]));
    const gaps = (Array.isArray(ep.gaps) ? ep.gaps : []).map(g => sigTitles[g] || g);
    const notes = Array.isArray(ep.notes) ? ep.notes : [];

    return `
      <tr class="detect-main-row">
        <td class="detect-api-col">
          <div class="detect-api-main mono" title="${esc(methodPath)}">
            <b class="detect-method">${esc(ep.method || "")}</b>
            <span class="detect-path">${esc(ep.full_path || "")}</span>
          </div>
          <div class="detect-api-meta">
            ${ep.file ? jumpBtn(ep.file, epLine) : ""}
            ${ep.level_label ? `<span class="detect-scope">${esc(ep.level_label)}</span>` : ""}
          </div>
        </td>
        ${sigCells}
        <td class="detect-sig-col">
          <span class="detect-cell">
            ${isBlind ? `<span class="detect-dot" aria-hidden="true"></span>` : ""}
            <span class="detect-overall ${overallCls}">${esc(overallLabel)}</span>
          </span>
        </td>
      </tr>
      <tr class="detect-detail-row">
        <td colspan="6" class="detect-detail-cell">
          <details class="disclose detect-evidence">
            <summary>근거 보기</summary>
            <div class="disclose-body">
              ${evidenceItems}
              ${gaps.length ? `<div class="detect-detail-sec"><div class="detect-detail-lbl">부족한 신호</div><ul class="detect-detail-list">${gaps.map(item => `<li>${esc(item)}</li>`).join("")}</ul></div>` : ""}
              ${notes.length ? `<div class="detect-detail-sec"><div class="detect-detail-lbl">점검 참고</div><ul class="detect-detail-list">${notes.map(item => `<li>${esc(item)}</li>`).join("")}</ul></div>` : ""}
            </div>
          </details>
        </td>
      </tr>`;
  }).join("");

  body.innerHTML = `
    <div class="sec-head">
      <div>
        <div class="sec-head-title">탐지 사각지대 점검</div>
        <div class="sec-head-desc">사고가 나면 흔적이 남는지 API마다 확인합니다. 코드만 읽어서 본 결과라 실제 운영 설정은 반영되지 않습니다.</div>
      </div>
    </div>

    <div class="detect-bar">
      <div class="detect-summary">${total}개 API 중 양호 ${goodCnt} · 보강 필요 ${reviewCnt} · 사각지대 ${blindCnt}</div>
      <div class="seg-toggle" role="group" aria-label="탐지 상태 필터">
        ${filterChips.map(c => `<button type="button" class="seg-btn ${activeFilter === c.key ? "active" : ""}" data-detect-filter="${c.key}" aria-pressed="${activeFilter === c.key ? "true" : "false"}">${c.label} ${c.count}</button>`).join("")}
      </div>
    </div>

    <div class="sec-box detect-global">
      <div class="sec-title"><span>전역 장치</span></div>
      <div class="detect-global-row"><span class="detect-global-lbl">요청 로그 미들웨어</span><div class="detect-global-val">${renderGlobalList(gLogging)}</div></div>
      <div class="detect-global-row"><span class="detect-global-lbl">전체 예외 장치</span><div class="detect-global-val">${renderGlobalList(gCatchAll)}</div></div>
      <div class="detect-global-row"><span class="detect-global-lbl">특정 예외 처리기</span><div class="detect-global-val">${gSpecific.length ? `<span class="detect-global-cnt">${gSpecific.length}개</span>${renderGlobalList(gSpecific)}` : `<span class="detect-muted">없음</span>`}</div></div>
      <div class="detect-global-row"><span class="detect-global-lbl">요청 제한 장치</span><div class="detect-global-val">${gRate.length ? renderGlobalList(gRate) : `<span class="detect-muted">${g.limiter_library ? "없음 (제한 라이브러리 감지됨)" : "없음"}</span>`}</div></div>
      <div class="detect-global-note">전역은 모든 API에 적용되지만 이 API만의 처리는 아닙니다.</div>
    </div>

    <div class="sec-box detect-table-wrap">
      ${rows.length ? `
        <table class="mini-table detect-table">
          <thead>
            <tr>
              <th scope="col">API</th>
              ${sigOrder.map(({ id, title }) => {
                const s = sigMap[id] || {};
                const hTitle = s.title || title;
                const hQ = s.question || "";
                return `<th scope="col" class="detect-sig-th"><div class="detect-th-title">${esc(hTitle)}</div>${hQ ? `<div class="detect-th-q">${esc(hQ)}</div>` : ""}</th>`;
              }).join("")}
              <th scope="col">종합</th>
            </tr>
          </thead>
          <tbody>${tableRowsHtml}</tbody>
        </table>
      ` : `<div class="empty-state">${endpoints.length ? "선택한 조건에 맞는 API가 없습니다." : "감지된 API가 없습니다."}</div>`}
    </div>

    <div class="detect-limit-banner">코드만 읽어 본 결과입니다. 서버 설정, 로그 수집 설정, 프록시·게이트웨이의 제한은 보이지 않습니다.</div>
    <details class="disclose detect-guide">
      <summary>이 점검을 읽는 법</summary>
      <div class="disclose-body">
        ${signals.length ? `
          <div class="detect-guide-heading">네 가지 탐지 신호</div>
          <dl class="detect-dl">
            ${signals.map(s => `
              <div class="detect-signal-item">
                <dt class="detect-dt">${esc(s.title || "")}</dt>
                <dd class="detect-dd">
                  <div class="detect-dd-row"><span class="detect-dd-lbl">질문</span><span>${esc(s.question || "")}</span></div>
                  <div class="detect-dd-row"><span class="detect-dd-lbl">왜 필요한가</span><span>${esc(s.why || "")}</span></div>
                  <div class="detect-dd-row"><span class="detect-dd-lbl">어떻게 찾나</span><span>${esc(s.how || "")}</span></div>
                </dd>
              </div>
            `).join("")}
          </dl>
        ` : ""}
        ${terms.length ? `
          <div class="detect-guide-heading">용어</div>
          <dl class="detect-dl detect-terms">
            ${terms.map(t => `<div class="detect-term-row"><dt class="detect-dt">${esc(t.term || "")}</dt><dd class="detect-dd">${esc(t.meaning || "")}</dd></div>`).join("")}
          </dl>
        ` : ""}
        ${limits.length ? `
          <div class="detect-guide-heading">한계</div>
          <ol class="detect-limits-list">
            ${limits.map(lim => `<li>${esc(lim)}</li>`).join("")}
          </ol>
        ` : ""}
      </div>
    </details>

    ${(d.warnings || []).map(w => `<div class="sec-box detect-warning">${esc(typeof w === "string" ? w : (w.message || JSON.stringify(w)))}</div>`).join("")}
  `;
}

/* ================== API 추적 집중 모드 (Trace-Scoped View) ================== */
let STUDIO_TRACE_DETAIL = null;
let TRACE_FOCUS_STEP_IDX = null;
let KEEP_TRACE_SCOPE = false;

const _stOrigStartTrace = startTraceById;
startTraceById = async function(epId) {
  const ep = DATA && DATA.endpoints ? DATA.endpoints.find(e => e.id === epId) : null;
  if (!ep) return;
  if (MODE === "erd") setMode("lane");

  ACTIVE_TRACE = ep;
  document.getElementById("apiSelect").value = ep.id;

  try {
    const res = await fetch("/api/trace_detail?id=" + encodeURIComponent(epId));
    const detail = await res.json();
    if (!detail.error && detail.steps && detail.steps.length) {
      STUDIO_TRACE_DETAIL = detail;
      ACTIVE_TRACE = {
        ...ep,
        summary_ko: detail.endpoint.action_label,
        trace: detail.steps.map(st => ({
          stage: st.stage, title: st.title, file: st.file,
          detail: st.focused_items.map(it => it.name).join(", ") || st.baton.do,
          color: st.color, line: (st.focused_items[0] && st.focused_items[0].line) || 1,
        })),
      };
    } else STUDIO_TRACE_DETAIL = null;
  } catch { STUDIO_TRACE_DETAIL = null; }

  TRACE_FOCUS_STEP_IDX = null;
  renderTraceDock();
  playTraceAnimation();
};

const _stOrigRenderTraceDock = renderTraceDock;
renderTraceDock = function() {
  const dock = document.getElementById("traceDock");
  if (!ACTIVE_TRACE) { dock.classList.remove("open"); return; }
  if (!STUDIO_TRACE_DETAIL) { _stOrigRenderTraceDock(); return; }

  dock.classList.add("open");
  const epInfo = STUDIO_TRACE_DETAIL.endpoint;
  document.getElementById("traceTitle").textContent = `[${epInfo.method}] ${epInfo.full_path}`;
  document.getElementById("traceDesc").innerHTML = `${esc(epInfo.action_label)} <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);margin-left:var(--space-2);" onclick="openSandbox('${esc(epInfo.id)}')">이 API 실행</button>`;

  document.getElementById("traceSteps").innerHTML = STUDIO_TRACE_DETAIL.steps.map((st, idx) => {
    const syms = st.focused_items.map(it => it.name).slice(0, 3).join(", ");
    const isAct = (TRACE_STEP_IDX === idx) || (TRACE_FOCUS_STEP_IDX === idx);
    return `
      ${idx > 0 ? '<span class="trace-arrow"></span>' : ''}
      <div class="trace-pill ${isAct ? 'active' : ''}" onclick="focusTraceStep(${idx})">
        <div style="font-size:var(--fs-desc);font-weight:600;color:${esc(st.color)};">${idx + 1}. ${esc(st.title)}</div>
        <div class="mono" style="font-size:var(--fs-meta);color:var(--text);">${esc(st.file)}</div>
        <div class="mono" style="font-size:var(--fs-meta);color:var(--muted);max-width:195px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(syms || st.baton.do)}</div>
      </div>
    `;
  }).join("");
};

const _stOrigFocusTraceStep = focusTraceStep;
focusTraceStep = function(idx) {
  if (!STUDIO_TRACE_DETAIL || !STUDIO_TRACE_DETAIL.steps[idx]) { _stOrigFocusTraceStep(idx); return; }
  if (TRACE_TIMER) { clearInterval(TRACE_TIMER); TRACE_TIMER = null; }
  TRACE_STEP_IDX = idx;
  TRACE_FOCUS_STEP_IDX = idx;
  DRAWER_TAB = "info";
  document.getElementById("dtabInfo").classList.add("active");
  document.getElementById("dtabCode").classList.remove("active");
  document.getElementById("dtabPrinciple").classList.remove("active");
  const st = STUDIO_TRACE_DETAIL.steps[idx];
  renderTraceDock();
  KEEP_TRACE_SCOPE = true;
  selectFile(st.file, (st.focused_items[0] && st.focused_items[0].line) || 0);
  KEEP_TRACE_SCOPE = false;
  applyHighlightState();
};

const _stOrigClearTrace = clearTrace;
clearTrace = function() { STUDIO_TRACE_DETAIL = null; TRACE_FOCUS_STEP_IDX = null; _stOrigClearTrace(); if (SELECTED_FILE) renderDrawer(); };

const _stOrigSelectFile = selectFile;
selectFile = function(filePath, focusLine = 0) { if (!KEEP_TRACE_SCOPE) TRACE_FOCUS_STEP_IDX = null; _stOrigSelectFile(filePath, focusLine); };

const _stOrigRenderDrawer = renderDrawer;
renderDrawer = async function(focusLine = 0) {
  if (STUDIO_TRACE_DETAIL && TRACE_FOCUS_STEP_IDX !== null && DRAWER_TAB === "info") { renderTraceScopedDrawer(); return; }
  await _stOrigRenderDrawer(focusLine);
  if (STUDIO_TRACE_DETAIL && DRAWER_TAB === "info" && SELECTED_FILE) {
    const matchIdx = STUDIO_TRACE_DETAIL.steps.findIndex(s => s.file === SELECTED_FILE);
    if (matchIdx !== -1) {
      const body = document.getElementById("drawerBody");
      const btnBar = document.createElement("div");
      btnBar.className = "trace-return-bar";
      btnBar.innerHTML = `<span>전체 파일 보기 중</span><button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="focusTraceStep(${matchIdx})">추적 집중 모드로 복귀</button>`;
      body.insertBefore(btnBar, body.firstChild);
    }
  }
};

function exitTraceScopeToFullFile() { TRACE_FOCUS_STEP_IDX = null; renderDrawer(); }
function jumpToTraceFile(targetFile, fallbackLine = 0) {
  if (STUDIO_TRACE_DETAIL) {
    const idx = STUDIO_TRACE_DETAIL.steps.findIndex(s => s.file === targetFile);
    if (idx !== -1) { focusTraceStep(idx); return; }
  }
  jumpCode(targetFile, fallbackLine);
}

function renderTraceScopedDrawer() {
  const st = STUDIO_TRACE_DETAIL.steps[TRACE_FOCUS_STEP_IDX];
  const ep = STUDIO_TRACE_DETAIL.endpoint;
  if (!st) return;

  const f = DATA.files.find(x => x.path === st.file);
  document.getElementById("dPath").textContent = st.file;
  const metaEl = document.getElementById("dMeta");
  const bits = [f ? `${f.dir === "." ? "/" : f.dir} · ${f.lines}줄` : "추적 집중", `단계 ${st.step_no} · ${stripEmoji(st.title)}`];
  if (metaEl) metaEl.textContent = bits.join(" · ");
  document.getElementById("dRoleDesc").textContent = `[${ep.method}] ${ep.full_path} 실행 중 이 파일에서 실제로 관여하는 코드만 발췌했습니다.`;

  const prevBtn = TRACE_FOCUS_STEP_IDX > 0 ? `<button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="focusTraceStep(${TRACE_FOCUS_STEP_IDX - 1})">이전 단계</button>` : "";
  const nextBtn = TRACE_FOCUS_STEP_IDX < STUDIO_TRACE_DETAIL.steps.length - 1 ? `<button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="focusTraceStep(${TRACE_FOCUS_STEP_IDX + 1})">다음 단계</button>` : "";

  let html = `
    <div class="xray-quick-bar" style="display:none;"></div>
    <div class="trace-scope-banner">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);flex-wrap:wrap;">
        <strong style="font-size:var(--fs-body);font-weight:600;color:var(--text);">[${esc(ep.method)}] ${esc(ep.full_path)} — 단계 ${st.step_no}/${STUDIO_TRACE_DETAIL.steps.length}</strong>
        <button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="exitTraceScopeToFullFile()">이 파일 전체 보기</button>
      </div>
      <div class="baton-grid">
        <div class="baton-row b-in"><span class="baton-lbl">입력</span><span>${esc(st.baton.in)}</span></div>
        <div class="baton-row b-do"><span class="baton-lbl">처리</span><span>${esc(st.baton.do)}</span></div>
        <div class="baton-row b-out"><span class="baton-lbl">전달</span><span>${esc(st.baton.out)}</span></div>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:var(--space-2);gap:var(--space-2);">
        <div style="display:flex;gap:var(--space-1);">${prevBtn}${nextBtn}</div>
        <button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="openSandbox('${esc(ep.id)}')">이 API 테스트</button>
      </div>
    </div>
    <div class="sec-box">
      <div class="sec-title"><span>이 API가 실제로 사용하는 코드 (${st.focused_items.length}개)</span><span style="color:var(--muted);">무관 코드 숨김</span></div>
      ${st.focused_items.map(it => {
        const canXray = (it.kind === "endpoint" || it.kind === "helper" || it.kind === "function");
        return `
          <div class="focus-sym-card">
            <div class="focus-sym-head">
              <div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;">
                <strong class="mono" style="color:${esc(st.color)};font-size:var(--fs-body);font-weight:600;">${esc(it.name)}</strong>
                <span class="mini-chip">${esc(it.role_tag)}</span>
              </div>
              <div style="display:flex;gap:var(--space-1);">
                ${canXray ? `<button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="openXray('${esc(st.file)}', '${esc(it.name)}', ${it.line})">해부</button>` : ""}
                <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="jumpCode('${esc(st.file)}', ${it.line})">L${it.line}</button>
              </div>
            </div>
            <div style="font-size:var(--fs-desc);color:var(--muted);">${esc(it.summary)}</div>
            <pre class="focus-code mono">${esc(it.code)}</pre>
          </div>`;
      }).join("")}
    </div>
  `;
  if (st.external_calls && st.external_calls.length) {
    html += `<div class="sec-box"><div class="sec-title"><span>참고하는 다른 파일 부품</span></div><div style="display:flex;flex-direction:column;gap:var(--space-1);">
      ${st.external_calls.map(ex => `<span class="line-jump mono" onclick="jumpToTraceFile('${esc(ex.file)}', ${ex.line})"><b style="font-weight:600;">${esc(ex.symbol)}</b> <small style="color:var(--muted);">(${esc(ex.file)} · ${esc(ex.role_tag)})</small></span>`).join("")}
    </div></div>`;
  }
  if ((st.returns && st.returns.length) || (st.raises && st.raises.length)) {
    html += `<div class="sec-box"><div class="sec-title"><span>반환값 · 예외 중단</span></div>
      ${st.returns.length ? `<div style="font-size:var(--fs-desc);color:var(--green);margin-bottom:var(--space-1);"><b style="font-weight:600;">정상 반환:</b> <span class="mono">${esc(st.returns.join(" / "))}</span></div>` : ""}
      ${st.raises.length ? `<div style="font-size:var(--fs-desc);color:var(--red);"><b style="font-weight:600;">실패 중단:</b> <span class="mono">${esc(st.raises.join(" / "))}</span></div>` : ""}
    </div>`;
  }
  document.getElementById("drawerBody").innerHTML = html;
}

/* ================== 보안·설계·N+1 진단 모달 ================== */
let AUDIT_DATA = null;
let AUDIT_FILTER = "ALL";
let AUDIT_SEV = "ALL";
let AUDIT_LESSON = "ALL";
let AUDIT_TAB = "findings";
let AUDIT_REPORT_SCOPE = "security";
let AUDIT_REPORT_CACHE = {};
let RULES_DATA = null;
let RULES_QUERY = "";
let RULES_CAT = "ALL";
const RULES_EXPANDED = new Set();

function openAudit(tab = "findings") { document.getElementById("auditBg").classList.add("open"); return loadAudit(tab); }
function loadAuditTab(tab) {
  AUDIT_TAB = tab;
  document.querySelectorAll("#auditBg .stab[data-atab]").forEach(b => b.classList.toggle("active", b.dataset.atab === tab));
  if (tab === "report") { loadAuditReport(); return; }
  if (tab === "rules") { loadRules(); return; }
  if (!AUDIT_DATA) { loadAudit("findings"); return; }
  renderAudit();
}
async function loadAudit(tab = AUDIT_TAB) {
  AUDIT_TAB = tab;
  document.querySelectorAll("#auditBg .stab[data-atab]").forEach(b => b.classList.toggle("active", b.dataset.atab === tab));
  if (tab === "rules") { await loadRules(true); return; }
  const body = document.getElementById("auditBody");
  body.innerHTML = `<div style="text-align:center;padding:36px;color:var(--muted);">정밀 진단 중...</div>`;
  try {
    const res = await fetch("/api/audit");
    AUDIT_DATA = await res.json();
  } catch (e) {
    AUDIT_DATA = { error: "진단 결과를 불러오지 못했습니다." };
  }
  if (AUDIT_TAB === "report") { loadAuditReport(); return; }
  renderAudit();
}
function setAuditFilter(cat) { AUDIT_FILTER = cat; renderAudit(); }
function setAuditSev(sev) { AUDIT_SEV = sev; renderAudit(); }
function setAuditLesson(lesson) { AUDIT_LESSON = lesson; renderAudit(); }
function renderAudit() {
  if (!AUDIT_DATA) return;
  const d = AUDIT_DATA;
  const sev = d.by_severity || {};
  const byCat = d.by_category || {};
  const byLesson = d.by_lesson || {};
  const findings = Array.isArray(d.findings) ? d.findings : [];
  const lessons = Object.keys(byLesson).sort();
  const score = Number(d.score || 0);
  const scoreGrade = d.grade || "?";
  const scoreClass = score >= 85 ? "score-good" : (score >= 60 ? "score-warn" : "score-bad");
  const catLabel = { ALL: "전체", SECURITY: "보안", DESIGN: "설계", PERF_DB: "DB·N+1" };
  const sevLabel = { ALL: "전체", CRITICAL: "치명", HIGH: "높음", MEDIUM: "중간", LOW: "낮음" };
  const catBtn = (key) => {
    const count = key === "ALL" ? (d.total || findings.length) : (byCat[key] || 0);
    const n = key === "ALL" ? "" : (count ? ` (${count})` : "");
    return `<button class="seg-btn ${AUDIT_FILTER===key?'active':''}" data-audit-cat="${esc(key)}">${esc(catLabel[key])}${n}</button>`;
  };
  const sevBtn = (key) => {
    const count = key === "ALL" ? (d.total || findings.length) : (sev[key] || 0);
    const n = count ? ` (${count})` : "";
    return `<button class="seg-btn ${AUDIT_SEV===key?'active':''}" data-audit-sev="${esc(key)}">${esc(sevLabel[key])}${n}</button>`;
  };
  const lessonBtn = (key) => {
    const count = key === "ALL" ? (d.total || findings.length) : (byLesson[key] || 0);
    if (key !== "ALL" && !count) return "";
    const n = count ? ` (${count})` : "";
    return `<button class="seg-btn ${AUDIT_LESSON===key?'active':''}" data-audit-lesson="${esc(key)}">${esc(key === "ALL" ? "전체 레슨" : key)}${n}</button>`;
  };
  const filtered = findings.filter(f => (AUDIT_FILTER === "ALL" || f.category === AUDIT_FILTER) && (AUDIT_SEV === "ALL" || f.severity === AUDIT_SEV) && (AUDIT_LESSON === "ALL" || String(f.lesson || "") === AUDIT_LESSON));
  const suspectedCount = typeof d.suspected === "number" ? d.suspected : findings.filter(f => f.verdict === "suspected").length;
  const scoreDetail = d.score_detail;
  const scoreRows = scoreDetail && Array.isArray(scoreDetail.rows) ? scoreDetail.rows : [];
  const gradeBands = scoreDetail && Array.isArray(scoreDetail.grade_bands) ? scoreDetail.grade_bands.map(b => `${esc(b.grade)} ${esc(b.min)}~${esc(b.max)}`).join(" · ") : "";
  const ruleErrors = Array.isArray(d.rule_errors) ? d.rule_errors : [];
  document.getElementById("auditBody").innerHTML = `
    <div class="score-hero">
      <div class="score-hero-main">
        <div class="score-circle ${scoreClass}">
          <span class="score-num">${esc(score)}</span><span class="score-grade">${esc(scoreGrade)}등급</span>
        </div>
        <div class="score-summary">
          <strong class="score-title">백엔드 보안 · 설계 · DB 건강 점수</strong>
          ${scoreDetail ? `<div>${esc(score)} / ${esc(scoreDetail.max_score)}점 · ${esc(scoreGrade)}등급</div><div>진단 ${esc(d.total || findings.length)}건 · 감점 ${esc(scoreDetail.penalty)}점</div>${scoreDetail.floored ? `<div>점수는 0점으로 내려가 멈췄습니다(감점 ${esc(scoreDetail.penalty)}점 → 바닥 0점). 점수 대신 진단 건수 ${esc(d.total || findings.length)}건과 위험도별 건수로 비교하세요.</div>` : ""}` : ""}
          <div class="score-meta">
            치명 <b class="sev-text sev-CRITICAL">${esc(sev.CRITICAL || 0)}</b> · 높음 <b class="sev-text sev-HIGH">${esc(sev.HIGH || 0)}</b> · 중간 <b class="sev-text sev-MEDIUM">${esc(sev.MEDIUM || 0)}</b> · 낮음 <b class="sev-text sev-LOW">${esc(sev.LOW || 0)}</b>
            <span class="mini-chip">의심 ${esc(suspectedCount)}건</span>
          </div>
        </div>
      </div>
    </div>
    ${ruleErrors.length ? `<div class="sec-box" style="margin-top:var(--space-3);"><div class="sec-title">일부 규칙 실행 실패 (${esc(ruleErrors.length)}개 규칙)</div><div>아래 규칙이 끝까지 실행되지 못해 해당 진단이 빠졌을 수 있습니다. 점수는 실행된 규칙의 결과만 반영합니다.</div><details class="disclose"><summary>실패 규칙 보기</summary><div class="disclose-body"><div style="overflow-x:auto;"><table class="mini-table"><thead><tr><th>규칙</th><th>단계</th><th>횟수</th><th>처음 실패한 파일</th><th>오류</th></tr></thead><tbody>${ruleErrors.map(r => `<tr><td>${esc(r.rule)}</td><td>${esc(r.stage)}</td><td>${esc(r.count)}</td><td>${esc(r.first_file || "")}</td><td>${esc(r.error)}</td></tr>`).join("")}</tbody></table></div></div></details></div>` : ""}
    ${scoreDetail ? `<details class="disclose"><summary>점수 계산 방법</summary><div class="disclose-body"><div>가중치 × 확인 건수 + 가중치 절반 × 의심 건수 = 감점</div><div class="sec-box" style="overflow-x:auto;"><table class="mini-table"><thead><tr><th>위험도</th><th>가중치</th><th>확인</th><th>의심</th><th>감점</th></tr></thead><tbody>${scoreRows.map(r => `<tr><td>${esc(r.severity)}</td><td>${esc(r.weight)}</td><td>${esc(r.confirmed)}</td><td>${esc(r.suspected)}</td><td>${esc(r.points)}</td></tr>`).join("")}</tbody></table></div><div>100점에서 감점 합계를 빼고, 0점 아래로는 내려가지 않습니다</div><div>${esc(scoreDetail.suspected_rule || "의심은 가중치의 절반(소수점 버림)")}</div><div>${gradeBands}</div></div></details>` : ""}
    <div class="audit-filters">
      <div class="seg-toggle">${["ALL","SECURITY","DESIGN","PERF_DB"].map(catBtn).join("")}</div>
      <details class="disclose"${AUDIT_SEV !== "ALL" || AUDIT_LESSON !== "ALL" ? " open" : ""}>
        <summary>위험도·레슨 필터</summary>
        <div class="disclose-body">
          <div class="seg-toggle">${["ALL","CRITICAL","HIGH","MEDIUM","LOW"].map(sevBtn).join("")}</div>
          <div class="seg-toggle">${["ALL", ...lessons].map(lessonBtn).join("")}</div>
        </div>
      </details>
    </div>
    ${d.error ? `<div class="sec-box">${esc(d.error)}</div>` : ""}
    ${filtered.length ? filtered.map(it => {
      const func = it.func ? ` · ${esc(it.func)}` : "";
      const line = Number(it.line) || 1;
      const verdict = it.verdict === "suspected" ? `<span class="mini-chip">의심</span>` : "";
      const [fixText, ...fixCodeParts] = String(it.fix || "").split("\n");
      const fixCode = fixCodeParts.join("\n");
      const sevText = SEV_KO[it.severity] || it.severity || "";
      return `
      <div class="finding-card">
        <div class="finding-head">
          <div class="finding-head-left">
            <span class="sev-pill sev-${esc(it.severity)}">${esc(sevText)}</span>
            <span class="mono finding-id">${esc(it.id)}</span>
            <strong class="finding-title">${esc(it.title)}</strong>
            ${verdict}
            ${it.lesson ? lessonChip(it.lesson) : ""}
          </div>
          <span class="line-jump mono" data-jump="${esc(it.file)}" data-line="${line}">${esc(it.file)}:${line}${func} →</span>
        </div>
        <pre class="mini-pre mono finding-snippet">${esc(it.snippet || "")}</pre>
        ${it.what ? `<div class="finding-desc"><b>무엇인가요?</b> ${esc(it.what)}</div>` : ""}
        <details class="disclose">
          <summary>이유와 고치는 법 보기</summary>
          <div class="disclose-body">
            <div class="finding-desc"><b>왜 위험한가요?</b> ${esc(it.risk || "")}</div>
            <div class="finding-desc"><b>어떻게 고치나요?</b> ${esc(fixText)}${fixCode ? `<pre class="mini-pre mono">${esc(fixCode)}</pre>` : ""}</div>
          </div>
        </details>
        ${it.verdict === "suspected" && it.caveat ? `<div class="caveat">이 경우엔 괜찮을 수도 있어요: ${esc(it.caveat)}</div>` : ""}
      </div>`;
    }).join("") : `<div class="empty-state">선택한 조건에 해당하는 진단이 없습니다.</div>`}
  `;
}

const RULE_CAT_GROUPS = { ALL: null, SEC: ["SEC"], TOC: ["TOC"], ENV: ["ENV"], LOG: ["LOG"], DTT: ["DES", "DB", "TST"] };
const RULE_CAT_LABEL = { ALL: "전체", SEC: "SEC", TOC: "TOC", ENV: "ENV", LOG: "LOG", DTT: "설계·성능·테스트" };
const SEV_KO = { CRITICAL: "치명", HIGH: "높음", MEDIUM: "중간", LOW: "낮음" };

async function loadRules(force = false) {
  if (!force && RULES_DATA) { renderRules(); return; }
  const body = document.getElementById("auditBody");
  body.innerHTML = `<div style="text-align:center;padding:36px;color:var(--muted);">규칙 도감을 불러오는 중...</div>`;
  try {
    const res = await fetch("/api/rules");
    RULES_DATA = await res.json();
  } catch (e) {
    RULES_DATA = { error: "규칙 도감을 불러오지 못했습니다." };
  }
  renderRules();
}

async function loadRuleIds() {
  if (RULES_DATA && Array.isArray(RULES_DATA.rules)) {
    return new Set(RULES_DATA.rules.map((r) => String((r && r.id) || "")));
  }
  try {
    const res = await fetch("/api/rules");
    const data = await res.json();
    const rules = data && Array.isArray(data.rules) ? data.rules : [];
    return new Set(rules.map((r) => String(r.id || "")));
  } catch (e) {
    return new Set();
  }
}

async function openRuleInCatalog(ruleId) {
  const id = String(ruleId || "");
  if (!id) return;
  await openAudit("rules");
  if (AUDIT_TAB !== "rules" || !document.getElementById("auditBg").classList.contains("open")) return;
  if (!RULES_DATA || !Array.isArray(RULES_DATA.rules)) return;
  if (!RULES_DATA.rules.some((r) => String(r.id || "") === id)) return;
  // 대상이 현재 검색·분류에 가려질 때만 필터를 푼다(보이면 사용자가 건 필터를 그대로 둔다).
  if (!filteredRules().some((r) => String(r.id || "") === id)) {
    RULES_QUERY = "";
    RULES_CAT = "ALL";
    showToast("검색·분류를 풀어서 규칙을 보여 줍니다.");
  }
  RULES_EXPANDED.add(id);
  renderRules();
  const heads = typeof document.querySelectorAll === "function"
    ? document.querySelectorAll("#rulesList [data-rule-toggle]")
    : [];
  for (const head of heads) {
    if (head.dataset.ruleToggle === id) {
      if (typeof head.scrollIntoView === "function") head.scrollIntoView({ block: "center" });
      if (typeof head.focus === "function") head.focus();
      return;
    }
  }
}

function setRulesQuery(v) { RULES_QUERY = String(v || ""); renderRulesList(); }
function setRulesCategory(cat) { RULES_CAT = cat; renderRules(); }
function toggleRule(id) {
  if (RULES_EXPANDED.has(id)) RULES_EXPANDED.delete(id); else RULES_EXPANDED.add(id);
  renderRulesList();
  if (typeof document.querySelectorAll === "function") {
    document.querySelectorAll("#rulesList [data-rule-toggle]").forEach(h => {
      if (h.dataset.ruleToggle === id) h.focus();
    });
  }
}

function filteredRules() {
  const rules = Array.isArray(RULES_DATA && RULES_DATA.rules) ? RULES_DATA.rules : [];
  const active = RULE_CAT_GROUPS[RULES_CAT];
  const q = RULES_QUERY.toLowerCase();
  return rules.filter(r => {
    if (active && !active.includes(r.category)) return false;
    if (!q) return true;
    return [r.id, r.catches, r.limits, r.fix, r.lesson].join(" ").toLowerCase().includes(q);
  });
}

function renderRules() {
  const body = document.getElementById("auditBody");
  if (!RULES_DATA) return;
  const d = RULES_DATA;
  if (d.error) { body.innerHTML = `<div class="sec-box">${esc(d.error)}</div>`; return; }
  const rules = Array.isArray(d.rules) ? d.rules : [];
  const total = typeof d.total === "number" ? d.total : rules.length;
  const catBtn = (key) => {
    const group = RULE_CAT_GROUPS[key];
    const count = key === "ALL" ? rules.length : rules.filter(r => group && group.includes(r.category)).length;
    return `<button class="seg-btn ${RULES_CAT===key?'active':''}" data-rule-cat="${esc(key)}">${esc(RULE_CAT_LABEL[key])} (${count})</button>`;
  };
  body.innerHTML = `
    <div class="sec-head">
      <div>
        <div class="sec-head-title">규칙 도감</div>
        <div class="sec-head-desc">분석기가 잡는 규칙 ${esc(total)}개를 검색하고 이 프로젝트에서 걸린 위치를 확인합니다.</div>
      </div>
      <div class="sec-head-tools">
        <input class="field-input" id="rulesSearch" placeholder="ID·잡는 것·한계·고치는 법·강의 검색..." value="${esc(RULES_QUERY)}" />
        <div class="seg-toggle">${["ALL","SEC","TOC","ENV","LOG","DTT"].map(catBtn).join("")}</div>
      </div>
    </div>
    <div id="rulesList"></div>
  `;
  renderRulesList();
}

function renderRulesList() {
  const list = document.getElementById("rulesList");
  if (!list || !RULES_DATA) return;
  const rules = filteredRules();
  if (!rules.length) {
    list.innerHTML = `<div class="empty-state">검색 결과가 없습니다.</div>`;
    return;
  }
  list.innerHTML = rules.map(renderRuleRow).join("");
}

function renderRuleRow(r) {
  const id = String(r.id || "");
  const open = RULES_EXPANDED.has(id);
  const count = Number(r.finding_count) || 0;
  const countHtml = count
    ? `<span class="mini-chip rule-count">${esc(count)}건</span>`
    : `<span class="rule-count is-empty">없음</span>`;
  const lesson = r.lesson
    ? lessonChip(r.lesson)
    : `<span class="mini-chip" style="color:var(--muted);">강의 없음</span>`;
  const findings = Array.isArray(r.findings) ? r.findings : [];
  const detail = open ? `
    <div class="rule-detail">
      <div class="rule-block"><b>한계</b><div class="rule-block-body">${esc(r.limits || "")}</div></div>
      <div class="rule-block"><b>고치는 법</b><div class="rule-block-body">${esc(r.fix || "")}</div></div>
      ${findings.length ? `<div class="rule-block"><b>걸린 항목</b>${findings.map(f => `<div class="rule-finding"><span class="line-jump mono" data-jump="${esc(f.file)}" data-line="${Number(f.line) || 1}">${esc(f.file)}:${f.line != null ? esc(f.line) : "?"}${f.severity ? " · " + esc(SEV_KO[f.severity] || f.severity) : ""} ${esc(f.title || "")}</span></div>`).join("")}</div>` : ""}
    </div>` : "";
  return `
    <div class="finding-card">
      <div class="rule-head" data-rule-toggle="${esc(id)}" tabindex="0" role="button" aria-expanded="${open}">
        <span class="mini-chip">${esc(r.category || "")}</span>
        <span class="mono" style="font-weight:600;">${esc(id)}</span>
        ${lesson}
        <span class="rule-catches" style="font-size:12px;">${esc(r.catches || "")}</span>
        ${countHtml}
      </div>
      ${detail}
    </div>`;
}

function setAuditReportScope(scope) { AUDIT_REPORT_SCOPE = scope; loadAuditReport(true); }
async function loadAuditReport(force = false) {
  const body = document.getElementById("auditBody");
  const scope = AUDIT_REPORT_SCOPE;
  body.innerHTML = `<div style="text-align:center;padding:36px;color:var(--muted);">진단·조치 결과표를 불러오는 중...</div>`;
  if (force) delete AUDIT_REPORT_CACHE[scope];
  if (!AUDIT_REPORT_CACHE[scope]) {
    try {
      const res = await fetch(`/api/diagnosis_report?format=json&scope=${encodeURIComponent(scope)}`);
      const data = await res.json();
      if (!res.ok || data.error) {
        body.innerHTML = `<div class="sec-box">${esc((data && data.error) || "진단·조치 결과표를 불러오지 못했습니다.")}</div>`;
        return;
      }
      AUDIT_REPORT_CACHE[scope] = data;
    } catch (e) {
      body.innerHTML = `<div class="sec-box">진단·조치 결과표를 불러오지 못했습니다.</div>`;
      return;
    }
  }
  renderAuditReport(AUDIT_REPORT_CACHE[scope]);
}

function renderAuditReport(d) {
  const body = document.getElementById("auditBody");
  const scope = (d.meta && d.meta.scope) || AUDIT_REPORT_SCOPE;
  const cols = Array.isArray(d.columns) ? d.columns : [];
  const rows = Array.isArray(d.rows) ? d.rows : [];
  const csvHref = `/api/diagnosis_report?format=csv&scope=${encodeURIComponent(scope)}&download=1`;
  const mdHref = `/api/diagnosis_report?format=md&scope=${encodeURIComponent(scope)}&download=1`;
  const nowrapCols = { "번호": 1, "보안약점 유형": 1, "위험도": 1 };
  const clipCols = { "진단 근거": 1, "조치 내용": 1, "확인 방법(테스트)": 1 };
  body.innerHTML = `
    <div class="sec-head">
      <div>
        <div class="sec-head-title">진단·조치 결과표</div>
        <div class="sec-head-desc">KISA 보안약점 7개 유형 기준으로 진단 결과를 표로 정리합니다. <span class="mini-chip">행 ${esc(rows.length)}</span></div>
      </div>
      <div class="sec-head-tools">
        <div class="seg-toggle">
          <button class="seg-btn ${scope === "security" ? "active" : ""}" data-report-scope="security">보안 약점만</button>
          <button class="seg-btn ${scope === "all" ? "active" : ""}" data-report-scope="all">설계·성능 포함</button>
        </div>
        <a class="btn btn-ghost" href="${esc(csvHref)}" download>CSV 내려받기</a>
        <a class="btn btn-ghost" href="${esc(mdHref)}" download>Markdown 내려받기</a>
        <button class="btn btn-ghost" data-report-copy="1">Markdown 복사</button>
      </div>
    </div>
    ${rows.length ? `
      <div class="sec-box report-table-wrap">
        <table class="mini-table report-table">
          <thead><tr>${cols.map(c => `<th>${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>${rows.map(row => `<tr>${cols.map(c => {
            const value = row[c] == null ? "" : row[c];
            const riskClass = c === "위험도" ? ({ "높음": "risk-high", "중간": "risk-mid", "낮음": "risk-low" }[value] || "") : "";
            if (clipCols[c]) {
              const inner = c === "확인 방법(테스트)"
                ? String(value).split(", ").filter(Boolean).map(t => `<div>${esc(t)}</div>`).join("")
                : esc(value);
              return `<td><div class="cell-clip" tabindex="0" data-clip>${inner}</div></td>`;
            }
            return `<td class="${nowrapCols[c] ? "nowrap-col " : ""}${riskClass}">${esc(value)}</td>`;
          }).join("")}</tr>`).join("")}</tbody>
        </table>
      </div>
    ` : `<div class="empty-state">표에 넣을 진단이 없습니다.</div>`}
  `;
}

async function copyAuditReportMd() {
  const scope = AUDIT_REPORT_SCOPE;
  try {
    const res = await fetch(`/api/diagnosis_report?format=md&scope=${encodeURIComponent(scope)}`);
    const txt = await res.text();
    if (!res.ok) { showToast("Markdown을 복사하지 못했습니다."); return; }
    copyStudioText(txt, "Markdown 표를 복사했습니다.");
  } catch (e) {
    showToast("Markdown을 복사하지 못했습니다.");
  }
}

/* ================== 내장 API 샌드박스 (JWT 자동 주입 + SQLite DB Diff) ================== */
let SB_SPEC = null;

function getSavedJwt() { try { return sessionStorage.getItem("codemap_jwt_token") || ""; } catch { return ""; } }
function saveJwt(tok) { try { if (tok) sessionStorage.setItem("codemap_jwt_token", tok); else sessionStorage.removeItem("codemap_jwt_token"); } catch {} }

function openSandbox(epId = "") {
  document.getElementById("sandboxBg").classList.add("open");
  const sel = document.getElementById("sbEpSelect");
  if (DATA && DATA.endpoints) {
    sel.innerHTML = DATA.endpoints.map(e => `<option value="${esc(e.id)}">[${esc(e.method)}] ${esc(e.full_path)} (${esc(e.func_name)})</option>`).join("");
    const targetId = epId || (ACTIVE_TRACE ? ACTIVE_TRACE.id : (DATA.endpoints[0] && DATA.endpoints[0].id));
    if (targetId) { sel.value = targetId; loadSandboxSpec(targetId); }
  }
}

async function loadSandboxSpec(epId) {
  const body = document.getElementById("sandboxBody");
  body.innerHTML = `<div class="empty-state">스펙과 샘플 데이터를 생성하는 중...</div>`;
  const savedBase = localStorage.getItem("codemap_sb_base") || "http://127.0.0.1:8000";
  const res = await fetch(`/api/sandbox/spec?id=${encodeURIComponent(epId)}&base_url=${encodeURIComponent(savedBase)}`);
  SB_SPEC = await res.json();
  if (SB_SPEC.error) { body.innerHTML = `<div class="empty-state" style="color:var(--red);">${esc(SB_SPEC.error)}</div>`; return; }

  const ep = SB_SPEC.endpoint;
  const hasBody = ["POST", "PUT", "PATCH"].includes(ep.method);
  const bodyJson = SB_SPEC.body_sample ? JSON.stringify(SB_SPEC.body_sample, null, 2) : "{}";
  const savedTok = getSavedJwt();

  body.innerHTML = `
    ${savedTok ? `
      <div class="jwt-bar">
        <span><b style="font-weight:600;">로그인 JWT 토큰 자동 저장됨</b> (Authorization: Bearer 자동 주입 중)</span>
        <button class="btn btn-ghost" style="padding:2px var(--space-2);font-size:var(--fs-meta);" onclick="saveJwt(''); loadSandboxSpec('${esc(ep.id)}');">토큰 비우기</button>
      </div>` : ""}
    <div class="sb-grid">
      <div class="sec-box">
        <div class="sec-title"><span>요청 설정</span><span class="mono" style="color:var(--accent);">${esc(ep.method)} ${esc(ep.full_path)}</span></div>
        <label class="sb-label">로컬 FastAPI 서버 주소 (127.0.0.1 / localhost 전용)</label>
        <input id="sbBaseUrl" class="sb-input mono" value="${esc(SB_SPEC.base_url)}" onchange="localStorage.setItem('codemap_sb_base', this.value)" />

        ${SB_SPEC.path_params.length ? `
          <label class="sb-label">경로 변수 (Path Params)</label>
          ${SB_SPEC.path_params.map(pp => `<div style="display:flex;gap:var(--space-2);align-items:center;margin-bottom:var(--space-1);"><span class="mono" style="min-width:90px;font-size:var(--fs-desc);color:var(--accent);">{${esc(pp.name)}}</span><input class="sb-input mono sb-path-param" data-name="${esc(pp.name)}" value="${esc(pp.sample)}" /></div>`).join("")}` : ""}

        ${SB_SPEC.query_params.length ? `
          <label class="sb-label">쿼리 파라미터 (Query Params)</label>
          ${SB_SPEC.query_params.map(qp => `<div style="display:flex;gap:var(--space-2);align-items:center;margin-bottom:var(--space-1);"><span class="mono" style="min-width:90px;font-size:var(--fs-desc);color:var(--gold);">${esc(qp.name)}</span><input class="sb-input mono sb-query-param" data-name="${esc(qp.name)}" placeholder="${esc(qp.type)}${qp.optional ? ' (선택)' : ''}" value="${esc(qp.sample)}" /></div>`).join("")}` : ""}

        <label class="sb-label">Authorization JWT 토큰 ${SB_SPEC.requires_auth_hint ? '<span style="color:var(--gold);">(인증 필요 API)</span>' : '(선택)'}</label>
        <input id="sbToken" class="sb-input mono" placeholder="/auth/token 로그인 실행 시 자동 채워집니다" value="${esc(savedTok)}" />

        ${hasBody ? `
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:var(--space-2);">
            <label class="sb-label" style="margin:0;">요청 본문 ${SB_SPEC.body_schema ? `(${esc(SB_SPEC.body_schema)})` : ""}</label>
            <select id="sbBodyMode" class="api-select" style="min-width:130px;padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);">
              <option value="json" ${SB_SPEC.body_mode==='json'?'selected':''}>application/json</option>
              <option value="form" ${SB_SPEC.body_mode==='form'?'selected':''}>x-www-form-urlencoded (OAuth2)</option>
            </select>
          </div>
          <textarea id="sbBodyJson" class="sb-textarea mono" style="margin-top:var(--space-1);">${esc(bodyJson)}</textarea>
        ` : ""}

        <div style="display:flex;gap:var(--space-2);margin-top:var(--space-3);">
          <button class="btn btn-ghost" style="flex:1;padding:var(--space-2);" onclick="runSandboxRequest()">요청 전송 (+ DB 변화 감지)</button>
          <button class="btn btn-ghost" onclick="copyStudioText(document.getElementById('sbCurl').textContent, 'curl 명령어를 복사했습니다.')">curl 복사</button>
        </div>
        <label class="sb-label" style="margin-top:var(--space-3);">터미널용 curl 명령어</label>
        <pre id="sbCurl" class="mini-pre mono">${esc(SB_SPEC.curl)}</pre>
      </div>

      <div class="sec-box" id="sbResultBox">
        <div class="sec-title"><span>서버 응답 · 실제 DB 변화</span><span style="color:var(--muted);">대기 중</span></div>
        <div class="empty-state">
          요청을 전송하면 HTTP 상태코드와 응답 본문, 로그인 JWT 자동 저장, SQLite 테이블 행 변화를 함께 보여 줍니다.
        </div>
      </div>
    </div>
  `;
}

function renderDbDiffHtml(diff) {
  if (!diff || !diff.has_sqlite) return "";
  if (!diff.has_changes) {
    return `<div class="db-diff-box"><div style="font-size:var(--fs-desc);color:var(--muted);">실제 SQLite DB 변화 없음 (조회 전용 또는 변경 미발생)</div></div>`;
  }
  const s = diff.summary;
  return `
    <div class="db-diff-box">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:var(--space-2);flex-wrap:wrap;gap:var(--space-2);">
        <strong style="font-size:var(--fs-body);font-weight:600;color:var(--text);">방금 요청으로 변한 실제 SQLite DB 행</strong>
        <span class="mono" style="font-size:var(--fs-meta);">
          <span style="color:var(--green);">+추가 ${s.inserted}</span> ·
          <span style="color:var(--gold);">~수정 ${s.updated}</span> ·
          <span style="color:var(--red);">-삭제 ${s.deleted}</span>
        </span>
      </div>
      ${diff.changes.map(ch => `
        <div style="margin-top:var(--space-2);">
          <div class="mono" style="font-size:var(--fs-desc);color:var(--accent);font-weight:600;">TABLE ${esc(ch.table)} (${ch.before_count}행 → ${ch.after_count}행)</div>
          ${ch.inserted.map(r => `<div class="diff-row-add mono"><b style="font-weight:600;">+ INSERT:</b> ${esc(JSON.stringify(r))}</div>`).join("")}
          ${ch.updated.map(u => `<div class="diff-row-upd mono"><b style="font-weight:600;">~ UPDATE (${esc(ch.pk)}=${esc(u.pk)}):</b> ${Object.entries(u.fields).map(([k,v]) => `${esc(k)}: ${esc(v.before)} → ${esc(v.after)}`).join(", ")}</div>`).join("")}
          ${ch.deleted.map(r => `<div class="diff-row-del mono"><b style="font-weight:600;">- DELETE:</b> ${esc(JSON.stringify(r))}</div>`).join("")}
        </div>
      `).join("")}
    </div>
  `;
}

async function runSandboxRequest() {
  if (!SB_SPEC) return;
  const ep = SB_SPEC.endpoint;
  const baseUrl = document.getElementById("sbBaseUrl").value.trim();
  let resolvedPath = ep.full_path;
  document.querySelectorAll(".sb-path-param").forEach(inp => {
    resolvedPath = resolvedPath.replace(new RegExp(`\\{${inp.dataset.name}(?::[^}]+)?\\}`, "g"), encodeURIComponent(inp.value.trim()));
  });
  const query = {};
  document.querySelectorAll(".sb-query-param").forEach(inp => { if (inp.value.trim() !== "") query[inp.dataset.name] = inp.value.trim(); });
  const headers = {};
  const tok = document.getElementById("sbToken").value.trim();
  if (tok) headers["Authorization"] = tok.startsWith("Bearer ") ? tok : ("Bearer " + tok);

  const bodyEl = document.getElementById("sbBodyJson");
  const modeEl = document.getElementById("sbBodyMode");
  const payload = {
    method: ep.method, base_url: baseUrl, path: resolvedPath, query, headers,
    body_mode: modeEl ? modeEl.value : "json",
    body: bodyEl ? bodyEl.value : null,
  };

  const box = document.getElementById("sbResultBox");
  box.innerHTML = `<div class="empty-state">${esc(ep.method)} ${esc(resolvedPath)} 요청 전송 중...</div>`;

  const res = await fetch("/api/sandbox/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const r = await res.json();
  if (r.curl && document.getElementById("sbCurl")) document.getElementById("sbCurl").textContent = r.curl;

  if (r.error) {
    box.innerHTML = `<div class="sec-title"><span>요청 실패</span><span class="status-badge st-5xx">연결 오류</span></div>
      <div style="color:var(--red);font-size:var(--fs-body);margin-bottom:var(--space-2);">${esc(r.error)}</div>
      ${r.diagnosis ? `<div class="sb-diag-box">${esc(r.diagnosis)}</div>` : ""}`;
    return;
  }

  let tokenNotice = "";
  if (r.extracted_token) {
    saveJwt(r.extracted_token);
    document.getElementById("sbToken").value = r.extracted_token;
    tokenNotice = `<div class="sb-token-notice"><b style="font-weight:600;">access_token을 자동으로 저장했습니다.</b> 이제 다른 보호 API를 열면 Bearer 토큰이 자동으로 채워집니다.</div>`;
    showToast("JWT 로그인 토큰을 자동 저장했습니다.");
  }

  const stCls = r.status_code < 300 ? "st-2xx" : (r.status_code < 500 ? "st-4xx" : "st-5xx");
  box.innerHTML = `
    <div class="sec-title"><span>서버 응답 결과</span><span class="mono" style="color:var(--muted);">${r.elapsed_ms} ms</span></div>
    ${tokenNotice}
    <div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;margin-bottom:var(--space-3);">
      <span class="status-badge ${stCls}">${r.status_code} ${esc(r.status_text || "")}</span>
      <span class="mono text-path" style="font-size:var(--fs-desc);color:var(--muted);word-break:break-all;">${esc(r.url)}</span>
    </div>
    <div class="sb-diag-box">${esc(r.diagnosis)}</div>
    <label class="sb-label">응답 본문 (${r.is_json ? "JSON" : "TEXT"})</label>
    <pre class="mini-pre mono" style="max-height:260px;color:var(--text);">${esc(r.response_body || "(빈 응답)")}</pre>
    ${renderDbDiffHtml(r.db_diff)}
  `;
}

/* ================== DB 변경 이력 모달 ================== */
function openAlembic() { document.getElementById("alembicBg").classList.add("open"); loadAlembic(); }
async function loadAlembic() {
  const body = document.getElementById("alembicBody");
  body.innerHTML = `<div class="empty-state">DB 변경 이력을 분석하는 중...</div>`;
  const res = await fetch("/api/alembic");
  const d = await res.json();
  if (!d.initialized) {
    body.innerHTML = `<div class="empty-state"><div>DB 변경 이력이 아직 초기화되지 않았습니다.</div><div style="margin-top:var(--space-2);color:var(--muted);">${esc(d.guide)}</div></div>`;
    return;
  }
  const drift = d.drift;
  let html = `
    <div class="sec-head" style="margin-bottom:var(--space-3);"><div>
      <div class="sec-head-title" style="color:${drift.is_synced ? 'var(--green)' : 'var(--gold)'};">${drift.is_synced ? "모델과 변경 이력이 동기화되어 있습니다" : "아직 반영되지 않은 모델 변경이 감지되었습니다"}</div>
      <div class="sec-head-desc">리비전 총 ${d.revisions.length}개 · Head: <span class="mono" style="color:var(--accent);">${esc(d.heads.join(", ") || "없음")}</span></div>
    </div></div>`;
  if (!drift.is_synced) {
    html += `<div class="sec-box" style="border-color:var(--gold);"><div class="sec-title"><span style="color:var(--gold);">미반영 모델 변경</span></div>
      ${drift.unmigrated_tables.map(t => `<div style="font-size:var(--fs-desc);">• 새 테이블: <b class="mono" style="font-weight:600;">${esc(t.table)}</b> (${esc(t.file)}:${t.line})</div>`).join("")}
      ${drift.unmigrated_columns.map(c => `<div style="font-size:var(--fs-desc);">• 새 컬럼: <b class="mono" style="font-weight:600;">${esc(c.table)}.${esc(c.column)}</b> (${esc(c.file)}:${c.line})</div>`).join("")}
    </div>`;
  }
  html += `<div class="mig-timeline">` + d.revisions.map(r => `
    <div class="mig-item ${r.is_head ? 'head' : ''}">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);flex-wrap:wrap;margin-bottom:var(--space-1);">
        <div><span class="mini-chip">#${r.order}</span> <strong class="mono" style="color:var(--text);font-weight:600;">${esc(r.revision || r.name)}</strong> ${r.is_head ? '<span class="mini-chip" style="color:var(--green);">HEAD</span>' : ''} <span style="font-size:var(--fs-desc);color:var(--muted);margin-left:var(--space-1);">${esc(r.message)}</span></div>
        <span class="line-jump mono" onclick="closeStudioModal('alembicBg'); jumpCode('${esc(r.file)}', 1);">${esc(r.name)} →</span>
      </div>
      <div style="font-size:var(--fs-meta);color:var(--muted);margin-bottom:var(--space-1);">부모: <span class="mono">${esc(r.down_revision || "ROOT")}</span> · ${esc(r.mtime)}</div>
      ${r.operations.map(op => `<div style="font-size:var(--fs-desc);color:var(--text);">• ${esc(op.summary)}</div>`).join("")}
    </div>`).join("") + `</div>`;
  body.innerHTML = html;
}

/* ================== 실시간 에러 점멸 ================== */
let LIVE_ERR_STATE = { seq: 0, active_count: 0, active_files: {}, events: [] };
let LAST_ERR_SEQ = 0;
let LIVE_TAB = "errors", LIVE_LOGS = [], LIVE_LOG_SEQ = 0, LIVE_LOG_COUNTS = {}, LIVE_LOG_LEVELS = ["INFO", "WARNING", "ERROR", "CRITICAL"], LIVE_LOG_PAUSED = false, LIVE_LOG_QUERY = "", LIVE_LOG_CONFIG = null, LIVE_LOG_SCROLL = true;
const LIVE_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];
const LIVE_LEVEL_COLORS = { DEBUG: "--muted", INFO: "--text", WARNING: "--gold", ERROR: "--red", CRITICAL: "--red" };
function openLiveErrors() { document.getElementById("liveErrBg").classList.add("open"); renderLiveErrorsModal(); }
function loadLiveTab(tab) {
  LIVE_TAB = tab;
  document.querySelectorAll("#liveErrBg .stab").forEach(b => b.classList.toggle("active", b.dataset.ltab === tab));
  if (tab === "logs") { LIVE_LOG_SEQ = 0; LIVE_LOGS = []; pollLiveLogs(true); }
  if (tab === "config") loadLiveLogConfig();
  renderLiveErrorsModal();
}

function toggleLiveLevel(level) {
  LIVE_LOG_LEVELS = LIVE_LOG_LEVELS.includes(level) ? LIVE_LOG_LEVELS.filter(x => x !== level) : [...LIVE_LOG_LEVELS, level];
  LIVE_LOG_SEQ = 0; LIVE_LOGS = []; pollLiveLogs(true);
}
function setLiveLevels(levels) { LIVE_LOG_LEVELS = levels; LIVE_LOG_SEQ = 0; LIVE_LOGS = []; pollLiveLogs(true); }
function setLiveLogQuery(query) { LIVE_LOG_QUERY = query; LIVE_LOG_SEQ = 0; LIVE_LOGS = []; pollLiveLogs(true); }

async function pollLiveLogs(reset = false) {
  if (LIVE_TAB !== "logs" || LIVE_LOG_PAUSED || !document.getElementById("liveErrBg").classList.contains("open")) return;
  try {
    const params = new URLSearchParams({ after: reset ? "0" : String(LIVE_LOG_SEQ), limit: "200", levels: LIVE_LOG_LEVELS.join(","), q: LIVE_LOG_QUERY });
    const res = await fetch(`/api/live_errors/logs?${params}`);
    const data = await res.json();
    if (data.error) { document.getElementById("liveErrBody").innerHTML = `<div class="sec-box">${esc(data.error)}</div>`; return; }
    LIVE_LOG_SEQ = data.seq || LIVE_LOG_SEQ;
    LIVE_LOG_COUNTS = data.counts || {};
    LIVE_LOGS = reset ? (data.logs || []) : LIVE_LOGS.concat(data.logs || []);
    if (LIVE_LOGS.length > 1000) LIVE_LOGS.splice(0, LIVE_LOGS.length - 1000);
    renderLiveErrorsModal();
  } catch {}
}

async function loadLiveLogConfig() {
  try {
    const res = await fetch("/api/log_config");
    const data = await res.json();
    LIVE_LOG_CONFIG = data.error ? { error: data.error } : data;
    renderLiveErrorsModal();
  } catch { LIVE_LOG_CONFIG = { error: "로깅 설정을 불러오지 못했습니다." }; renderLiveErrorsModal(); }
}

async function pollLiveErrors() {
  try {
    const res = await fetch("/api/live_errors");
    const st = await res.json();
    const isNew = st.seq > LAST_ERR_SEQ && LAST_ERR_SEQ > 0;
    LIVE_ERR_STATE = st; LAST_ERR_SEQ = st.seq;
    const btn = document.getElementById("btnLiveErr");
    if (btn) {
      btn.textContent = st.active_count > 0 ? `에러 ${st.active_count}` : "에러 0";
      btn.classList.toggle("btn-err-alert", st.active_count > 0);
      btn.classList.toggle("btn-err-idle", !(st.active_count > 0));
    }
    applyLiveErrorFlashing();
    if (document.getElementById("liveErrBg").classList.contains("open")) {
      if (LIVE_TAB === "logs") await pollLiveLogs();
      else if (LIVE_TAB === "errors") renderLiveErrorsModal();
    }
    if (isNew && st.events.length) showToast(` 런타임 에러 감지: ${st.events[0].file || st.events[0].title}`);
  } catch {}
}

function applyLiveErrorFlashing() {
  const activeMap = LIVE_ERR_STATE.active_files || {};
  document.querySelectorAll(".node-card").forEach(card => {
    const fp = card.dataset.file;
    const oldBadge = card.querySelector(".err-flash-badge");
    if (oldBadge) oldBadge.remove();
    const info = activeMap[fp];
    if (info) {
      card.classList.add("live-err-flash");
      const b = document.createElement("div");
      b.className = "err-flash-badge";
      b.textContent = ` ${info.count}`;
      card.appendChild(b);
    } else card.classList.remove("live-err-flash");
  });
}

async function clearLiveErrors() {
  await fetch("/api/live_errors/clear", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: null }) });
  await pollLiveErrors();
  showToast("실시간 에러 점멸 상태를 해소했습니다.");
}

async function fireTestFlash() {
  const targetFile = (DATA && DATA.endpoints && DATA.endpoints[0]) ? DATA.endpoints[0].file : "app/main.py";
  await fetch("/api/live_errors", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ severity: "ERROR", category: "PYTHON", title: "[점멸 테스트] 시뮬레이션 오류", file: targetFile, line: 1, diagnosis: "지도 점멸 테스트입니다." }),
  });
  await pollLiveErrors();
}

function renderLiveErrorsModal() {
  if (LIVE_TAB === "logs") { renderLiveLogs(); return; }
  if (LIVE_TAB === "config") { renderLiveLogConfig(); return; }
  const st = LIVE_ERR_STATE;
  const pipeCmd = "python devtools/live_errors.py --run \"uvicorn app.main:app --port 8000 --reload\" --root .";
  document.getElementById("liveErrBody").innerHTML = `
    <details class="disclose" style="margin-bottom:var(--space-3);">
      <summary>서버 실시간 에러 연결 명령어 보기</summary>
      <div class="disclose-body">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:var(--space-2);">
          <span style="color:var(--muted);">아래 명령으로 서버 출력을 연결합니다.</span>
          <button class="btn btn-ghost" style="padding:var(--space-1) var(--space-2);font-size:var(--fs-meta);" onclick="copyStudioText('${esc(pipeCmd)}')">복사</button>
        </div>
        <pre class="mini-pre mono">${esc(pipeCmd)}</pre>
      </div>
    </details>
    ${st.events.length ? st.events.map(ev => `
      <div class="finding-card" style="opacity:${ev.resolved ? 0.55 : 1};">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-2);flex-wrap:wrap;margin-bottom:var(--space-1);">
          <div><span class="sev-pill ${ev.resolved ? 'sev-LOW' : 'sev-CRITICAL'}">${ev.resolved ? '해소됨' : esc(deepSevLabel(ev.severity))}</span> <span class="mono" style="font-size:var(--fs-meta);color:var(--muted);">${esc(ev.time_label)}</span> <strong style="color:var(--text);font-weight:600;">${esc(ev.title)}</strong></div>
          ${ev.file ? `<span class="line-jump mono" onclick="closeStudioModal('liveErrBg'); jumpCode('${esc(ev.file)}', ${ev.line || 1});">${esc(ev.file)}:${ev.line || 1} →</span>` : ""}
        </div>
        ${ev.diagnosis ? `<div style="font-size:var(--fs-desc);color:var(--gold);">${esc(ev.diagnosis)}</div>` : ""}
      </div>`).join("") : `<div class="empty-state">수신된 런타임 에러가 없습니다.</div>`}
  `;
}

function renderLiveLogs() {
  const body = document.getElementById("liveErrBody");
  body.innerHTML = `<div style="display:flex;gap:var(--space-2);align-items:center;flex-wrap:wrap;margin-bottom:var(--space-3);">
    <div class="seg-toggle">${LIVE_LEVELS.map(level => `<button class="seg-btn ${LIVE_LOG_LEVELS.includes(level) ? "active" : ""}" style="font-size:var(--fs-body);" onclick="toggleLiveLevel('${level}')">${level}${LIVE_LOG_COUNTS[level] ? ` ${LIVE_LOG_COUNTS[level]}` : ""}</button>`).join("")}</div>
    <button class="btn btn-ghost" onclick="setLiveLevels(['WARNING','ERROR','CRITICAL'])">WARNING 이상</button><button class="btn btn-ghost" onclick="setLiveLevels([...LIVE_LEVELS])">전체</button>
    <input class="search-box" placeholder="로그 검색..." value="${esc(LIVE_LOG_QUERY)}" onchange="setLiveLogQuery(this.value)" />
    <button class="btn btn-ghost" onclick="LIVE_LOG_PAUSED = !LIVE_LOG_PAUSED; renderLiveErrorsModal()">${LIVE_LOG_PAUSED ? "다시 시작" : "일시정지"}</button>
    <button class="btn btn-ghost" onclick="LIVE_LOGS = []; renderLiveErrorsModal()">지우기</button>
  </div>
  ${LIVE_LOGS.length ? `<div id="liveLogList" class="sec-box" style="max-height:58vh;overflow:auto;" onscroll="LIVE_LOG_SCROLL = this.scrollHeight - this.scrollTop - this.clientHeight < 30">
    ${LIVE_LOGS.map(log => { const tm = log.time_label || log.time || ""; const time = tm.includes("T") ? tm.slice(11, 19) : (tm.match(/\d{2}:\d{2}:\d{2}/) || [tm])[0]; const color = LIVE_LEVEL_COLORS[log.level] || "--text"; return `<div class="mini-pre mono" style="display:flex;gap:var(--space-2);align-items:flex-start;white-space:pre-wrap;border:0;border-bottom:1px solid var(--line);border-radius:0;padding:var(--space-1) 2px;">
      <span style="color:var(${color});${log.level === "CRITICAL" ? "font-weight:600;" : ""}">${esc(time)} ${esc(log.level)}</span>
      ${log.file ? `<span class="line-jump mono" data-jump="${esc(log.file)}" data-line="1">${esc(log.logger)}</span>` : `<span>${esc(log.logger)}</span>`}
      <span style="flex:1;overflow-wrap:anywhere;">${esc(log.message)}</span>${log.request_id ? `<button class="mini-chip" data-req="${esc(log.request_id)}">req ${esc(log.request_id.slice(0, 8))}</button>` : ""}
    </div>`; }).join("")}
  </div>` : `<div class="empty-state"><div>아직 수집된 로그가 없습니다. 아래 명령으로 서버 출력을 연결해 보세요 (P28).</div><pre class="mini-pre mono" style="margin-top:var(--space-2);text-align:left;">python devtools/live_errors.py --run &quot;uvicorn app.main:app --port 8000 --reload&quot; --root .</pre></div>`}
  ${SHOW_HINTS ? `<div class="code-hint">DEBUG는 개발 중 자세히, INFO는 평소 흐름, WARNING은 이상한 징후, ERROR는 실패, CRITICAL은 서비스 중단급입니다. 운영에서는 보통 INFO 이상을 봅니다.</div>` : ""}`;
  const list = document.getElementById("liveLogList");
  if (list) list.addEventListener("click", (e) => {
    const b = e.target.closest("[data-req]");
    if (b) setLiveLogQuery(b.dataset.req);
  });
  if (LIVE_LOG_SCROLL) { const list = document.getElementById("liveLogList"); if (list) list.scrollTop = list.scrollHeight; }
}

function renderLiveLogConfig() {
  const d = LIVE_LOG_CONFIG;
  const body = document.getElementById("liveErrBody");
  if (!d) { body.innerHTML = `<div class="empty-state">로깅 설정을 불러오는 중...</div>`; return; }
  if (d.error) { body.innerHTML = `<div class="empty-state">${esc(d.error)}</div>`; return; }
  const s = d.summary || {};
  body.innerHTML = `<div class="sec-head" style="margin-bottom:var(--space-3);"><div><div class="sec-head-title">로깅 설정 요약</div><div class="sec-head-desc">${[["스타일", s.style], ["수준", s.root_level], ["환경변수로 변경 가능", s.level_from_env], ["JSON 형식", s.structured_json], ["요청 ID", s.request_id]].map(([k,v]) => `${esc(k)}: ${esc(v == null ? "없음" : v)}`).join(" · ")}</div></div></div>
    ${(d.levels_used ? Object.entries(d.levels_used) : []).map(([level, info]) => `<div class="sec-box"><strong style="font-weight:600;">${esc(level)}</strong> <span class="testmap-via">(${esc(info.count || 0)}건)</span> ${(info.locations || []).map(loc => `<span class="line-jump mono" style="margin-left:var(--space-2);" data-jump="${esc(loc.file)}" data-line="${Number(loc.line) || 1}">${esc(loc.file)}:${loc.line}</span>`).join("")}</div>`).join("")}
    ${(d.config_points || []).map(p => `<div class="sec-box"><strong style="font-weight:600;">${esc(p.kind)}</strong> <span style="color:var(--muted);">${esc(p.detail || "")}</span> <span class="line-jump mono" data-jump="${esc(p.file)}" data-line="${Number(p.line) || 1}">${esc(p.file)}:${p.line}</span></div>`).join("")}
    ${(d.findings || []).map(f => `<div class="finding-card"><div style="display:flex;align-items:center;gap:var(--space-2);flex-wrap:wrap;"><strong style="font-weight:600;">${esc(f.title)}</strong> ${lessonChip(f.lesson || "P28")}</div><div class="finding-desc"><b>무엇인가요?</b> ${esc(f.what)}</div><details class="disclose" style="margin-top:var(--space-2);"><summary>왜 중요한가요 · 어떻게 고치나요</summary><div class="disclose-body"><div><b>왜 중요한가요?</b> ${esc(f.why)}</div><div style="margin-top:var(--space-1);"><b>어떻게 고치나요?</b> ${esc(f.fix)}</div></div></details></div>`).join("")}
    ${(d.warnings || []).map(w => `<div class="sec-box">${esc(w)}</div>`).join("")}`;
}

const _stOrigRenderAll = renderAll;
renderAll = function() { _stOrigRenderAll(); applyLiveErrorFlashing(); };

/* health-strip:start */
const HEALTH_RING_CIRC = 87.96;
let HEALTH_STATE = { loading: true, audit: null, auth: null, testmap: null, alembic: null };
let HEALTH_REQ_SEQ = 0;

function buildHealthSevBarSvg(sev, total) {
  const c = Number(sev && sev.CRITICAL) || 0;
  const h = Number(sev && sev.HIGH) || 0;
  const m = Number(sev && sev.MEDIUM) || 0;
  const l = Number(sev && sev.LOW) || 0;
  const sum = c + h + m + l;
  if (!total && !sum) {
    return `<svg class="health-bar-svg" viewBox="0 0 100 6" preserveAspectRatio="none" height="6" aria-hidden="true"><rect class="health-seg-safe" x="0" y="0" width="100" height="6"/></svg>`;
  }
  const denom = sum || total || 1;
  const items = [
    ["health-seg-critical", c],
    ["health-seg-high", h],
    ["health-seg-medium", m],
    ["health-seg-low", l],
  ].filter(([, n]) => n > 0);
  let x = 0;
  const rects = items.map(([cls, n], idx) => {
    const w = idx === items.length - 1 ? Math.max(0, 100 - x) : +((n / denom) * 100).toFixed(2);
    const out = `<rect class="${cls}" x="${x.toFixed(2)}" y="0" width="${w.toFixed(2)}" height="6"/>`;
    x += w;
    return out;
  }).join("");
  return `<svg class="health-bar-svg" viewBox="0 0 100 6" preserveAspectRatio="none" height="6" aria-hidden="true"><rect class="health-bar-track" x="0" y="0" width="100" height="6"/>${rects}</svg>`;
}

function buildHealthStripHtml(state) {
  const st = state || {};
  const loading = Boolean(st.loading);

  // 1. 안전 점수 미니 도넛 + 등급 배지
  const audit = st.audit;
  let scoreTone = "is-muted";
  let scoreNumText = "--";
  let gradeText = "-";
  let ringOffset = HEALTH_RING_CIRC;
  let scoreTitle = "코드 진단 모달 열기";
  if (audit && !audit._error && !audit.error) {
    const rawScore = Number(audit.score);
    const score = Number.isFinite(rawScore) ? Math.max(0, Math.min(100, rawScore)) : 0;
    const grade = String(audit.grade || "-");
    scoreTone = score >= 85 ? "is-good" : (score >= 60 ? "is-warn" : "is-bad");
    scoreNumText = String(Math.round(score));
    gradeText = `${grade}등급`;
    ringOffset = +(HEALTH_RING_CIRC * (1 - score / 100)).toFixed(2);
    scoreTitle = `코드 진단 열기 — 안전 점수 ${score}점 (${grade}등급)`;
  } else if (!loading && audit && (audit._error || audit.error)) {
    gradeText = "조회 불가";
    scoreTitle = "코드 진단 열기 — 점수를 불러오지 못했습니다";
  }

  // 2. 심각도 미니 스택 바 & 진단 건수 칩
  let sevTone = "is-muted";
  let sevValHtml = `<span class="health-val">${loading ? "스캔 중" : "조회 불가"}</span>`;
  let sevBarHtml = `<svg class="health-bar-svg" viewBox="0 0 100 6" preserveAspectRatio="none" height="6" aria-hidden="true"><rect class="health-bar-track" x="0" y="0" width="100" height="6"/></svg>`;
  let sevTitle = "코드 진단 모달 열기";
  if (audit && !audit._error && !audit.error) {
    const sev = audit.by_severity || {};
    const c = Number(sev.CRITICAL) || 0;
    const h = Number(sev.HIGH) || 0;
    const m = Number(sev.MEDIUM) || 0;
    const l = Number(sev.LOW) || 0;
    const total = typeof audit.total === "number" ? audit.total : (c + h + m + l);
    const suspected = typeof audit.suspected === "number"
      ? audit.suspected
      : (Array.isArray(audit.findings) ? audit.findings.filter(f => f && f.verdict === "suspected").length : 0);
    const confirmed = Math.max(0, total - suspected);
    sevTone = total === 0 ? "is-good" : (c > 0 ? "is-bad" : (h > 0 || m > 0 ? "is-warn" : "is-muted"));
    sevBarHtml = buildHealthSevBarSvg(sev, total);
    sevValHtml = total === 0
      ? `<span class="health-val">안전 · 0건</span>`
      : `<span class="health-val">${esc(total)}건</span><span class="health-sub">${suspected > 0 ? `의심 ${esc(suspected)}` : `확인 ${esc(confirmed)}`}</span>`;
    sevTitle = total === 0
      ? "코드 진단 열기 — 탐지된 위험 없음 (0건)"
      : `코드 진단 열기 — 총 ${total}건 (치명 ${c} · 높음 ${h} · 중간 ${m} · 낮음 ${l}, 확인 ${confirmed} · 의심 ${suspected})`;
  }

  // 3. 인증·권한 상태 칩
  const auth = st.auth;
  let authTone = "is-muted";
  let authValHtml = `<span class="health-val">${loading ? "스캔 중" : "조회 불가"}</span>`;
  let authTitle = "API 심층(인증·인가 매트릭스) 열기";
  if (auth && !auth._error && !auth.error) {
    const s = auth.summary || {};
    const total = Number(s.total) || 0;
    const pub = Number(s.public) || 0;
    const authReq = Number(s.auth_required) || 0;
    const rbac = Number(s.rbac_or_owner) || 0;
    const unverified = Number(s.unverified) || 0;
    const warnings = Array.isArray(auth.warnings) ? auth.warnings.length : (Number(s.warnings) || 0);
    authTone = warnings >= 3 ? "is-bad" : (warnings > 0 || unverified > 0 ? "is-warn" : (total > 0 ? "is-good" : "is-muted"));
    if (warnings > 0) {
      authValHtml = `<span class="health-val">경고 ${esc(warnings)}건</span><span class="health-sub">공개 ${esc(pub)}/${esc(total)}</span>`;
    } else if (unverified > 0) {
      authValHtml = `<span class="health-val">확인 ${esc(unverified)}건</span><span class="health-sub">공개 ${esc(pub)}/${esc(total)}</span>`;
    } else {
      authValHtml = `<span class="health-val">공개 ${esc(pub)}/${esc(total)}</span><span class="health-sub">경고 0</span>`;
    }
    authTitle = `API 심층(인증·인가 매트릭스) 열기 — 전체 ${total} · 공개 ${pub} · 로그인 필수 ${authReq} · 권한/소유자 ${rbac} · 확인 필요 ${unverified} · 경고 ${warnings}건`;
  }

  // 4. 테스트 커버리지 칩
  const testmap = st.testmap;
  let testTone = "is-muted";
  let testValHtml = `<span class="health-val">${loading ? "스캔 중" : "조회 불가"}</span>`;
  let testPct = 0;
  let testTitle = "API 심층(테스트 지도) 열기";
  if (testmap && !testmap._error && !testmap.error) {
    const s = testmap.summary || {};
    const covered = Number(s.covered) || 0;
    const endpoints = Number(s.endpoints) || 0;
    const tests = Number(s.tests) || 0;
    const rawPct = s.percent != null ? Number(s.percent) : (endpoints > 0 ? (covered / endpoints) * 100 : 0);
    testPct = Number.isFinite(rawPct) ? Math.max(0, Math.min(100, rawPct)) : 0;
    testTone = endpoints === 0 ? "is-muted" : (testPct >= 70 ? "is-good" : (testPct >= 30 ? "is-warn" : "is-bad"));
    testValHtml = `<span class="health-val">${esc(covered)}/${esc(endpoints)}</span><span class="health-sub">${esc(Math.round(testPct))}%</span>`;
    testTitle = `API 심층(테스트 지도) 열기 — API ${covered}/${endpoints}개 커버 (${testPct.toFixed(1)}%), 테스트 ${tests}개`;
  }

  // 5. DB 이력(Drift) 칩
  const alembic = st.alembic;
  let dbTone = "is-muted";
  let dbValHtml = `<span class="health-val">${loading ? "스캔 중" : "조회 불가"}</span>`;
  let dbTitle = "DB 이력 모달 열기";
  if (alembic && !alembic._error && !alembic.error) {
    const initialized = Boolean(alembic.initialized);
    const revs = Array.isArray(alembic.revisions) ? alembic.revisions.length : 0;
    const drift = alembic.drift || {};
    const driftCount = (Array.isArray(drift.unmigrated_tables) ? drift.unmigrated_tables.length : 0)
      + (Array.isArray(drift.unmigrated_columns) ? drift.unmigrated_columns.length : 0)
      + (Array.isArray(drift.orphan_tables) ? drift.orphan_tables.length : 0)
      + (Array.isArray(drift.orphan_columns) ? drift.orphan_columns.length : 0);
    const isSynced = drift.is_synced !== false && driftCount === 0;
    if (!initialized) {
      dbTone = "is-muted";
      dbValHtml = `<span class="health-val">미초기화</span>`;
      dbTitle = "DB 이력 모달 열기 — Alembic 이력이 초기화되지 않았습니다";
    } else if (isSynced) {
      dbTone = "is-good";
      dbValHtml = `<span class="health-val">일치</span><span class="health-sub">${esc(revs)}개</span>`;
      dbTitle = `DB 이력 모달 열기 — 모델과 변경 이력 동기화됨 (리비전 ${revs}개)`;
    } else {
      const cnt = driftCount || 1;
      dbTone = "is-warn";
      dbValHtml = `<span class="health-val">차이 ${esc(cnt)}건</span><span class="health-sub">${esc(revs)}개</span>`;
      dbTitle = `DB 이력 모달 열기 — 미반영 스키마 차이 ${cnt}건 감지 (리비전 ${revs}개)`;
    }
  }

  return `
    <span class="health-strip-label">건강·보안</span>
    <button type="button" class="health-chip health-score ${scoreTone}" data-health-action="audit" title="${esc(scoreTitle)}" aria-label="${esc(scoreTitle)}">
      <svg class="health-ring" viewBox="0 0 36 36" aria-hidden="true">
        <circle class="health-ring-bg" cx="18" cy="18" r="14"/>
        <circle class="health-ring-fg" cx="18" cy="18" r="14" transform="rotate(-90 18 18)" stroke-dasharray="${HEALTH_RING_CIRC}" stroke-dashoffset="${ringOffset}"/>
        <text class="health-ring-num" x="18" y="18.5" text-anchor="middle" dominant-baseline="central">${esc(scoreNumText)}</text>
      </svg>
      <span class="health-chip-body">
        <span class="health-key">안전 점수</span>
        <span class="health-grade">${esc(gradeText)}</span>
      </span>
    </button>
    <button type="button" class="health-chip health-sev ${sevTone}" data-health-action="audit" title="${esc(sevTitle)}" aria-label="${esc(sevTitle)}">
      <span class="health-key">진단</span>
      ${sevBarHtml}
      <span class="health-chip-body">${sevValHtml}</span>
    </button>
    <button type="button" class="health-chip health-auth ${authTone}" data-health-action="auth" title="${esc(authTitle)}" aria-label="${esc(authTitle)}">
      <span class="health-dot" aria-hidden="true"></span>
      <span class="health-key">인증</span>
      <span class="health-chip-body">${authValHtml}</span>
    </button>
    <button type="button" class="health-chip health-test ${testTone}" data-health-action="testmap" title="${esc(testTitle)}" aria-label="${esc(testTitle)}">
      <span class="health-key">테스트</span>
      <svg class="health-bar-svg" viewBox="0 0 100 6" preserveAspectRatio="none" height="6" aria-hidden="true">
        <rect class="health-bar-track" x="0" y="0" width="100" height="6"/>
        <rect class="health-cov-fill" x="0" y="0" width="${testPct.toFixed(1)}" height="6"/>
      </svg>
      <span class="health-chip-body">${testValHtml}</span>
    </button>
    <button type="button" class="health-chip health-db ${dbTone}" data-health-action="alembic" title="${esc(dbTitle)}" aria-label="${esc(dbTitle)}">
      <span class="health-dot" aria-hidden="true"></span>
      <span class="health-key">DB 이력</span>
      <span class="health-chip-body">${dbValHtml}</span>
    </button>
  `;
}

function renderHealthStrip() {
  const el = document.getElementById("healthStrip");
  if (!el) return;
  el.innerHTML = buildHealthStripHtml(HEALTH_STATE);
}

async function fetchHealthEndpoint(url) {
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) return { _error: true };
    const data = await res.json();
    if (!data || typeof data !== "object") return { _error: true };
    return data;
  } catch {
    return { _error: true };
  }
}

async function loadHealthStrip(isRefresh = false) {
  const el = document.getElementById("healthStrip");
  if (!el) return;
  const seq = ++HEALTH_REQ_SEQ;
  if (!isRefresh && HEALTH_STATE.loading) renderHealthStrip();
  const [audit, auth, testmap, alembic] = await Promise.all([
    fetchHealthEndpoint("/api/audit"),
    fetchHealthEndpoint("/api/auth_matrix"),
    fetchHealthEndpoint("/api/test_map"),
    fetchHealthEndpoint("/api/alembic"),
  ]);
  if (seq !== HEALTH_REQ_SEQ) return;
  HEALTH_STATE = { loading: false, audit, auth, testmap, alembic };
  renderHealthStrip();
}

document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-health-action]");
  if (!btn) return;
  const action = btn.dataset.healthAction;
  if (action === "audit") openAudit("findings");
  else if (action === "auth") openDeepAnalysis("auth");
  else if (action === "testmap") openDeepAnalysis("testmap");
  else if (action === "alembic") openAlembic();
});

const _stOrigLoadMap = typeof loadMap === "function" ? loadMap : null;
if (_stOrigLoadMap) {
  loadMap = async function(manual = false) {
    const out = await _stOrigLoadMap(manual);
    loadHealthStrip(true);
    return out;
  };
}
/* health-strip:end */

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") ["deepBg", "auditBg", "sandboxBg", "alembicBg", "liveErrBg", "comprehensiveReportBg"].forEach(closeStudioModal);
});

loadHealthStrip(false);
pollLiveErrors();
setInterval(pollLiveErrors, 2000);

/* live-alert-feed:start */
const ALERT_FEED_MAX_ITEMS = 12;
const ALERT_FEED_MAX_LOGS = 300;
const ALERT_SPARK_BUCKETS = 12;
const ALERT_SPARK_WINDOW_SEC = 120;
let ALERT_FEED_COLLAPSED = false;
let ALERT_FEED_LOGS = [];
let ALERT_FEED_LOG_SEQ = 0;
let ALERT_FEED_LAST_LOG_POLL = 0;
let ALERT_FEED_LOG_INFLIGHT = false;
let ALERT_FEED_LAST_HTML = "";

function normalizeAlertLevel(raw) {
  const lv = String(raw || "").trim().toUpperCase();
  if (lv === "CRITICAL" || lv === "FATAL") return "CRITICAL";
  if (lv === "ERROR" || lv === "ERR" || lv === "HIGH") return "ERROR";
  if (lv === "WARNING" || lv === "WARN" || lv === "MEDIUM") return "WARNING";
  if (lv === "INFO") return "INFO";
  if (lv === "DEBUG") return "DEBUG";
  return "ERROR";
}

function formatAlertTime(item) {
  const tm = String((item && (item.time_label || item.time)) || "").trim();
  if (!tm) return "--:--:--";
  if (tm.includes("T") && tm.length >= 19) return tm.slice(11, 19);
  const m = tm.match(/\d{2}:\d{2}:\d{2}/);
  return m ? m[0] : tm;
}

function collectLiveAlerts(errState, logs, maxItems = ALERT_FEED_MAX_ITEMS) {
  const items = [];
  const events = errState && Array.isArray(errState.events) ? errState.events : [];
  for (const ev of events) {
    if (!ev || ev.resolved) continue;
    const level = normalizeAlertLevel(ev.severity);
    if (level !== "CRITICAL" && level !== "ERROR" && level !== "WARNING") continue;
    items.push({
      key: `ev:${ev.id || 0}`,
      order: Number(ev.id) || 0,
      ts: Number(ev.ts) || 0,
      time: formatAlertTime(ev),
      level,
      file: String(ev.file || ""),
      line: Number(ev.line) || 0,
      summary: String(ev.title || ev.diagnosis || "런타임 오류"),
      source: "event",
    });
  }
  const logList = Array.isArray(logs) ? logs : [];
  for (const log of logList) {
    if (!log) continue;
    const level = normalizeAlertLevel(log.level);
    if (level !== "CRITICAL" && level !== "ERROR" && level !== "WARNING") continue;
    items.push({
      key: `log:${log.id || 0}`,
      order: Number(log.id) || 0,
      ts: Number(log.ts) || 0,
      time: formatAlertTime(log),
      level,
      file: String(log.file || ""),
      line: 1,
      summary: String(log.message || log.logger || "로그 경보"),
      source: "log",
    });
  }
  items.sort((a, b) => (b.ts - a.ts) || (b.order - a.order));
  return items.slice(0, maxItems);
}

function buildLogSparklineBuckets(errState, logs, nowSec = Date.now() / 1000, bucketCount = ALERT_SPARK_BUCKETS) {
  const count = Math.max(2, Number(bucketCount) || ALERT_SPARK_BUCKETS);
  const buckets = Array.from({ length: count }, () => ({ err: 0, warn: 0, info: 0 }));
  const points = [];
  const logList = Array.isArray(logs) ? logs : [];
  for (const log of logList) {
    if (!log) continue;
    const lv = normalizeAlertLevel(log.level);
    const kind = (lv === "CRITICAL" || lv === "ERROR") ? "err" : (lv === "WARNING" ? "warn" : (lv === "INFO" ? "info" : ""));
    if (!kind) continue;
    points.push({ ts: Number(log.ts) || 0, kind });
  }
  const events = errState && Array.isArray(errState.events) ? errState.events : [];
  for (const ev of events) {
    if (!ev || ev.resolved) continue;
    const lv = normalizeAlertLevel(ev.severity);
    const kind = (lv === "CRITICAL" || lv === "ERROR") ? "err" : (lv === "WARNING" ? "warn" : "");
    if (!kind) continue;
    points.push({ ts: Number(ev.ts) || 0, kind });
  }
  const end = Number(nowSec) || (Date.now() / 1000);
  const validTs = points.map(p => p.ts).filter(t => t > 0);
  const oldest = validTs.length ? Math.min(...validTs) : end;
  const span = Math.min(3600, Math.max(ALERT_SPARK_WINDOW_SEC, end - oldest));
  const start = end - span;
  const totals = { err: 0, warn: 0, info: 0 };
  for (const p of points) {
    let idx = count - 1;
    if (p.ts > 0) {
      idx = Math.floor(((p.ts - start) / span) * count);
      if (idx < 0) idx = 0;
      if (idx >= count) idx = count - 1;
    }
    buckets[idx][p.kind] += 1;
    totals[p.kind] += 1;
  }
  return { buckets, totals };
}

function buildLogSparklineSvg(sparkData) {
  const buckets = (sparkData && Array.isArray(sparkData.buckets) && sparkData.buckets.length >= 2)
    ? sparkData.buckets
    : [{ err: 0, warn: 0, info: 0 }, { err: 0, warn: 0, info: 0 }];
  const totals = (sparkData && sparkData.totals) || { err: 0, warn: 0, info: 0 };
  const w = 240, h = 40, padX = 6, padTop = 5, padBottom = 5;
  const plotW = w - padX * 2;
  const plotH = h - padTop - padBottom;
  const n = buckets.length;
  let maxVal = 1;
  for (const b of buckets) {
    if (b.err > maxVal) maxVal = b.err;
    if (b.warn > maxVal) maxVal = b.warn;
    if (b.info > maxVal) maxVal = b.info;
  }
  const series = ["info", "warn", "err"].map(kind => {
    const coords = buckets.map((b, i) => {
      const x = (padX + (i / (n - 1)) * plotW).toFixed(1);
      const y = (padTop + plotH - ((b[kind] || 0) / maxVal) * plotH).toFixed(1);
      return [x, y, b[kind] || 0];
    });
    const pts = coords.map(c => `${c[0]},${c[1]}`).join(" ");
    let dot = "";
    if (totals[kind] > 0) {
      let last = coords[coords.length - 1];
      for (let i = coords.length - 1; i >= 0; i--) {
        if (coords[i][2] > 0) { last = coords[i]; break; }
      }
      dot = `<circle class="af-spark-dot af-spark-${kind}" cx="${last[0]}" cy="${last[1]}" r="2.2" />`;
    }
    return `<polyline class="af-spark-line af-spark-${kind}" points="${pts}" />${dot}`;
  }).join("");
  const label = `최근 로그 수준 추이: ERROR ${totals.err}건, WARNING ${totals.warn}건, INFO ${totals.info}건`;
  return `<svg class="af-spark-svg" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}">` +
    `<line class="af-spark-grid" x1="${padX}" y1="${(padTop + plotH / 2).toFixed(1)}" x2="${w - padX}" y2="${(padTop + plotH / 2).toFixed(1)}" />` +
    `<line class="af-spark-base" x1="${padX}" y1="${padTop + plotH}" x2="${w - padX}" y2="${padTop + plotH}" />` +
    series +
    `</svg>`;
}

function buildAlertFeedHtml(errState, logs, collapsed = false, nowSec = Date.now() / 1000) {
  const alerts = collectLiveAlerts(errState, logs);
  const spark = buildLogSparklineBuckets(errState, logs, nowSec);
  const alertCount = alerts.length;
  const hasErr = alerts.some(a => a.level === "CRITICAL" || a.level === "ERROR");
  const hasWarn = alerts.some(a => a.level === "WARNING");
  const statusCls = hasErr ? "af-status-err" : (hasWarn ? "af-status-warn" : "af-status-ok");
  const lvClassMap = { CRITICAL: "critical", ERROR: "error", WARNING: "warning" };
  const listHtml = alertCount
    ? `<ul class="af-list">${alerts.map(item => {
        const lvCls = lvClassMap[item.level] || "error";
        const targetAttr = item.file
          ? `data-af-file="${esc(item.file)}" data-af-line="${Number(item.line) || 0}"`
          : `data-af-open-modal="1"`;
        return `<li class="af-row"><button type="button" class="af-item af-lv-${lvCls}" ${targetAttr}>` +
          `<span class="af-meta"><span class="af-lv-tag af-lv-${lvCls}">${esc(item.level)}</span>` +
          `<span class="af-time mono">${esc(item.time)}</span>` +
          `${item.file ? `<span class="af-file mono text-path">${esc(item.file)}</span>` : ""}</span>` +
          `<span class="af-msg">${esc(item.summary)}</span>` +
          `</button></li>`;
      }).join("")}</ul>`
    : `<div class="af-empty">경보 없음</div>`;
  return `
    <div class="af-head">
      <div class="af-head-left">
        <span class="af-dot ${statusCls}" aria-hidden="true"></span>
        <span class="af-title">실시간 경보</span>
        <span class="af-count ${statusCls}">${alertCount}</span>
      </div>
      <div class="af-head-actions">
        <button type="button" class="af-head-btn" data-af-open-modal="1">상세</button>
        <button type="button" class="af-head-btn" data-af-toggle="1" aria-expanded="${collapsed ? "false" : "true"}" aria-controls="liveAlertFeedBody">${collapsed ? "펼치기" : "접기"}</button>
      </div>
    </div>
    <div class="af-body" id="liveAlertFeedBody"${collapsed ? " hidden" : ""}>
      <div class="af-spark-wrap">
        <div class="af-spark-head">
          <span>로그 추이</span>
          <span class="af-spark-legend">
            <span class="af-leg af-leg-err">ERROR ${spark.totals.err}</span>
            <span class="af-leg af-leg-warn">WARN ${spark.totals.warn}</span>
            <span class="af-leg af-leg-info">INFO ${spark.totals.info}</span>
          </span>
        </div>
        ${buildLogSparklineSvg(spark)}
      </div>
      <div aria-live="polite">${listHtml}</div>
    </div>
  `;
}

function renderAlertFeed() {
  const root = document.getElementById("liveAlertFeed");
  if (!root) return;
  root.classList.toggle("is-collapsed", ALERT_FEED_COLLAPSED);
  // 10초 단위로 버킷 끝을 맞춰 평상시 2초 폴링마다 불필요한 DOM 교체를 막습니다.
  const quantizedNow = Math.ceil(Date.now() / 10000) * 10;
  const html = buildAlertFeedHtml(LIVE_ERR_STATE, ALERT_FEED_LOGS, ALERT_FEED_COLLAPSED, quantizedNow);
  if (html === ALERT_FEED_LAST_HTML) return;
  ALERT_FEED_LAST_HTML = html;
  root.innerHTML = html;
}

async function pollAlertFeedLogs(force = false) {
  const now = Date.now();
  if (ALERT_FEED_LOG_INFLIGHT) return;
  if (!force && ALERT_FEED_LAST_LOG_POLL && (now - ALERT_FEED_LAST_LOG_POLL) < 1500) return;
  ALERT_FEED_LOG_INFLIGHT = true;
  ALERT_FEED_LAST_LOG_POLL = now;
  try {
    const res = await fetch(`/api/live_errors/logs?after=${ALERT_FEED_LOG_SEQ}&limit=200`);
    if (!res.ok) return;
    const data = await res.json();
    if (!data || data.error) return;
    const nextSeq = Number(data.seq) || 0;
    if (nextSeq < ALERT_FEED_LOG_SEQ) {
      ALERT_FEED_LOGS = [];
      ALERT_FEED_LOG_SEQ = 0;
      ALERT_FEED_LOG_INFLIGHT = false;
      return pollAlertFeedLogs(true);
    }
    ALERT_FEED_LOG_SEQ = nextSeq || ALERT_FEED_LOG_SEQ;
    if (Array.isArray(data.logs) && data.logs.length) {
      ALERT_FEED_LOGS = ALERT_FEED_LOGS.concat(data.logs);
      if (ALERT_FEED_LOGS.length > ALERT_FEED_MAX_LOGS) {
        ALERT_FEED_LOGS.splice(0, ALERT_FEED_LOGS.length - ALERT_FEED_MAX_LOGS);
      }
    }
    renderAlertFeed();
  } catch {} finally {
    ALERT_FEED_LOG_INFLIGHT = false;
  }
}

function focusAlertFile(filePath, line = 0) {
  if (!filePath) return;
  const card = Array.from(document.querySelectorAll(".node-card"))
    .find(el => el.dataset && el.dataset.file === filePath);
  if (card && typeof card.scrollIntoView === "function") {
    const reduced = typeof window !== "undefined" && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    card.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center", inline: "center" });
  }
  if (typeof selectFile === "function") selectFile(filePath, Number(line) || 0);
  if (typeof _afOrigApplyFlash === "function") _afOrigApplyFlash();
  if (card) {
    card.classList.remove("alert-feed-ping");
    void card.offsetWidth;
    card.classList.add("alert-feed-ping");
    setTimeout(() => card.classList.remove("alert-feed-ping"), 1200);
  }
}

function onAlertFeedSync() {
  renderAlertFeed();
  pollAlertFeedLogs(false);
}

document.addEventListener("click", (e) => {
  const toggleBtn = e.target.closest("[data-af-toggle]");
  if (toggleBtn) {
    ALERT_FEED_COLLAPSED = !ALERT_FEED_COLLAPSED;
    ALERT_FEED_LAST_HTML = "";
    renderAlertFeed();
    const nextBtn = document.querySelector("#liveAlertFeed [data-af-toggle]");
    if (nextBtn) nextBtn.focus();
    return;
  }
  const fileBtn = e.target.closest("[data-af-file]");
  if (fileBtn) {
    focusAlertFile(fileBtn.dataset.afFile, Number(fileBtn.dataset.afLine) || 0);
    return;
  }
  const modalBtn = e.target.closest("[data-af-open-modal]");
  if (modalBtn && typeof openLiveErrors === "function") {
    openLiveErrors();
  }
});

const _afOrigApplyFlash = typeof applyLiveErrorFlashing === "function" ? applyLiveErrorFlashing : null;
if (_afOrigApplyFlash) {
  applyLiveErrorFlashing = function() {
    _afOrigApplyFlash();
    onAlertFeedSync();
  };
}
renderAlertFeed();
pollAlertFeedLogs(true);
/* live-alert-feed:end */

/* glossary-tooltip:start */

const GLOSSARY_TIP_KEY = "codemap_glossary_tooltip";
let GLOSSARY_TIP_ON = false;
let GLOSSARY_TIP_EL = null;
let GLOSSARY_TIP_TARGET = null;
let GLOSSARY_TIP_OBSERVER = null;
let GLOSSARY_TIP_DECORATING = false;
let GLOSSARY_TIP_PENDING = false;

function glossaryTipReadSaved() {
  try {
    return localStorage.getItem(GLOSSARY_TIP_KEY) === "1";
  } catch {
    return false;
  }
}

function glossaryTipWriteSaved(on) {
  try { localStorage.setItem(GLOSSARY_TIP_KEY, on ? "1" : "0"); } catch {}
}

function glossaryTipEsc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
  }[c]));
}

function glossaryTipLookup(kind, key) {
  if (kind === "term") return GLOSSARY_TERMS[key] || null;
  if (kind === "tok") return GLOSSARY_TOKEN_DICT[key] || null;
  return null;
}

function glossaryTipEnsureEl() {
  if (GLOSSARY_TIP_EL && GLOSSARY_TIP_EL.isConnected) return GLOSSARY_TIP_EL;
  if (typeof document === "undefined" || typeof document.createElement !== "function") return null;
  if (!document.body || typeof document.body.appendChild !== "function") return null;
  let el;
  try { el = document.createElement("div"); } catch { return null; }
  if (!el || typeof el.setAttribute !== "function") return null;
  el.id = "glossaryTip";
  el.setAttribute("role", "tooltip");
  el.hidden = true;
  document.body.appendChild(el);
  GLOSSARY_TIP_EL = el;
  return el;
}

function glossaryTipHide() {
  const el = glossaryTipEnsureEl();
  if (GLOSSARY_TIP_TARGET && GLOSSARY_TIP_TARGET.removeAttribute) {
    GLOSSARY_TIP_TARGET.removeAttribute("aria-describedby");
    GLOSSARY_TIP_TARGET = null;
  }
  if (!el) return;
  el.hidden = true;
  el.textContent = "";
}

function glossaryTipPosition(target) {
  const el = glossaryTipEnsureEl();
  if (!el || !target || !target.getBoundingClientRect) return;
  const r = target.getBoundingClientRect();
  const vw = window.innerWidth || 1024;
  const vh = window.innerHeight || 768;
  const pw = el.offsetWidth || 320;
  const ph = el.offsetHeight || 120;
  let left = r.left;
  if (left + pw > vw - 12) left = Math.max(12, r.left - pw - 8);
  if (left + pw > vw - 12) left = Math.max(12, vw - pw - 12);
  if (left < 12) left = 12;
  let top = r.bottom + 8;
  if (top + ph > vh - 12) top = r.top - ph - 8;
  if (top + ph > vh - 12) top = Math.max(12, vh - ph - 12);
  if (top < 12) top = 12;
  el.style.left = Math.round(left) + "px";
  el.style.top = Math.round(top) + "px";
}

function glossaryTipShow(target) {
  if (!GLOSSARY_TIP_ON || !target) return;
  const kind = target.classList && target.classList.contains("glossary-tok") ? "tok" : "term";
  const key = (target.getAttribute && target.getAttribute("data-glossary-key")) || "";
  const item = glossaryTipLookup(kind, key);
  if (!item) return;
  const el = glossaryTipEnsureEl();
  if (!el) return;
  el.replaceChildren();
  const label = document.createElement("span");
  label.className = "gt-label";
  label.textContent = item.label || key;
  const meaning = document.createElement("span");
  meaning.className = "gt-meaning";
  meaning.textContent = item.meaning || "";
  const point = document.createElement("span");
  point.className = "gt-point";
  const pointLabel = document.createElement("span");
  pointLabel.className = "gt-point-label";
  pointLabel.textContent = "포인트: ";
  point.appendChild(pointLabel);
  point.appendChild(document.createTextNode(item.point || ""));
  el.appendChild(label);
  el.appendChild(meaning);
  el.appendChild(point);
  el.hidden = false;
  if (GLOSSARY_TIP_TARGET && GLOSSARY_TIP_TARGET !== target) {
    GLOSSARY_TIP_TARGET.removeAttribute("aria-describedby");
  }
  GLOSSARY_TIP_TARGET = target;
  target.setAttribute("aria-describedby", "glossaryTip");
  glossaryTipPosition(target);
}

function glossaryTipIsSkippableTextNode(node) {
  if (!node || node.nodeType !== Node.TEXT_NODE) return true;
  if (!node.nodeValue || !node.nodeValue.trim()) return true;
  const p = node.parentElement;
  if (!p) return true;
  if (p.closest(".glossary-term, .glossary-tok, #glossaryTip")) return true;
  const tag = p.tagName;
  if (["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "SELECT", "OPTION", "NOSCRIPT"].includes(tag)) return true;
  if (p.closest("script, style, textarea, input, select, option, svg, noscript")) return true;
  if (p.isContentEditable) return true;
  return false;
}

function glossaryTipMatchTokens(text) {
  const out = [];
  GLOSSARY_TOKEN_RE.lastIndex = 0;
  let m;
  while ((m = GLOSSARY_TOKEN_RE.exec(text)) !== null) {
    const key = m[1] || m[2];
    if (!key) continue;
    const start = m.index + (m[1] ? 0 : 0);
    const end = start + key.length;
    // status는 status. 만 허용 (정규식 lookahead로 보장)
    if (key === "status" && text[end] !== ".") continue;
    out.push({ start, end, key, kind: "tok" });
  }
  return out;
}

function glossaryTipAsciiWord(ch) {
  return /[A-Za-z0-9_]/.test(ch || "");
}

function glossaryTipMatchTerms(text) {
  const out = [];
  const lower = text.toLowerCase();
  for (const key of GLOSSARY_TERM_KEYS) {
    let from = 0;
    const needle = key.toLowerCase();
    while (from <= text.length) {
      const idx = lower.indexOf(needle, from);
      if (idx === -1) break;
      const end = idx + key.length;
      from = idx + 1;
      const before = idx > 0 ? text[idx - 1] : "";
      const after = end < text.length ? text[end] : "";
      const ascii = /^[A-Za-z0-9-]+$/.test(key);
      if (ascii) {
        if (glossaryTipAsciiWord(before) || glossaryTipAsciiWord(after)) continue;
      } else {
        if (/[A-Za-z0-9_가-힣]/.test(before) || /[A-Za-z0-9_가-힣]/.test(after)) continue;
      }
      if (out.some(r => !(end <= r.start || idx >= r.end))) continue;
      out.push({ start: idx, end, key, kind: "term" });
    }
  }
  out.sort((a, b) => a.start - b.start || b.end - a.end);
  return out;
}

function glossaryTipBuildMatches(text, mode) {
  let ranges = mode === "code" ? glossaryTipMatchTokens(text) : glossaryTipMatchTerms(text);
  ranges = ranges.filter(r => r.start >= 0 && r.end > r.start && r.end <= text.length);
  ranges.sort((a, b) => a.start - b.start || b.end - a.end);
  const merged = [];
  for (const r of ranges) {
    const last = merged[merged.length - 1];
    if (last && r.start < last.end) continue;
    merged.push(r);
  }
  return merged;
}

function glossaryTipDecorateTextNode(node, mode) {
  if (glossaryTipIsSkippableTextNode(node)) return 0;
  const text = node.nodeValue || "";
  const matches = glossaryTipBuildMatches(text, mode);
  if (!matches.length) return 0;
  const frag = document.createDocumentFragment();
  let pos = 0;
  for (const m of matches) {
    if (m.start > pos) frag.appendChild(document.createTextNode(text.slice(pos, m.start)));
    const span = document.createElement("span");
    span.className = m.kind === "tok" ? "glossary-tok" : "glossary-term";
    span.setAttribute("data-glossary-key", m.key);
    span.setAttribute("tabindex", "0");
    span.textContent = text.slice(m.start, m.end);
    frag.appendChild(span);
    pos = m.end;
  }
  if (pos < text.length) frag.appendChild(document.createTextNode(text.slice(pos)));
  node.parentNode.replaceChild(frag, node);
  return matches.length;
}
function glossaryTipShouldSkipElement(el) {
  if (!el || el.nodeType !== Node.ELEMENT_NODE) return true;
  if (el.closest(".glossary-term, .glossary-tok, #glossaryTip")) return true;
  const tag = el.tagName;
  if (["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "SELECT", "OPTION", "NOSCRIPT", "SVG"].includes(tag)) return true;
  if (el.closest("script, style, textarea, input, select, option, svg, noscript")) return true;
  if (el.isContentEditable) return true;
  return false;
}

function glossaryTipWalk(root) {
  if (!root || !GLOSSARY_TIP_ON) return 0;
  let count = 0;
  const elements = [];
  if (root.nodeType === Node.ELEMENT_NODE) elements.push(root);
  if (root.querySelectorAll) {
    root.querySelectorAll(".clc, .xl-clc, pre.mini-pre, pre.focus-code").forEach(el => elements.push(el));
  }
  const seenBlocks = new Set();
  for (const el of elements) {
    if (!el || !el.isConnected || seenBlocks.has(el)) continue;
    seenBlocks.add(el);
    if (glossaryTipShouldSkipElement(el)) continue;
    const isCode = el.matches && el.matches(".clc, .xl-clc, pre.mini-pre, pre.focus-code");
    const mode = isCode ? "code" : "term";
    if (!isCode) continue;
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (glossaryTipIsSkippableTextNode(node)) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) count += glossaryTipDecorateTextNode(node, mode);
  }

  const termRoot = root.nodeType === Node.ELEMENT_NODE ? root : document.body;
  const walker = document.createTreeWalker(termRoot, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (glossaryTipIsSkippableTextNode(node)) return NodeFilter.FILTER_REJECT;
      const p = node.parentElement;
      if (!p) return NodeFilter.FILTER_REJECT;
      if (p.closest(".clc, .xl-clc, pre, code, .code-box, .mini-pre, .flow-code")) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }
  });
  const termNodes = [];
  while (walker.nextNode()) termNodes.push(walker.currentNode);
  for (const node of termNodes) count += glossaryTipDecorateTextNode(node, "term");
  return count;
}

function glossaryTipUnwrap(root) {
  const scope = root && root.querySelectorAll ? root : document;
  const nodes = Array.from(scope.querySelectorAll(".glossary-term, .glossary-tok"));
  for (const el of nodes) {
    const text = document.createTextNode(el.textContent || "");
    el.replaceWith(text);
  }
  // merge adjacent text nodes for stability
  const parents = new Set();
  for (const n of nodes) {
    if (n.parentNode) parents.add(n.parentNode);
  }
  for (const p of parents) {
    if (p && p.isConnected && p.normalize) p.normalize();
  }
  glossaryTipHide();
}

function glossaryTipDecorateAll() {
  if (!GLOSSARY_TIP_ON || GLOSSARY_TIP_DECORATING) return;
  if (typeof document === "undefined" || !document.body) return;
  GLOSSARY_TIP_DECORATING = true;
  if (GLOSSARY_TIP_OBSERVER) GLOSSARY_TIP_OBSERVER.disconnect();
  try {
    glossaryTipWalk(document.body);
  } finally {
    GLOSSARY_TIP_DECORATING = false;
    if (GLOSSARY_TIP_OBSERVER && GLOSSARY_TIP_ON && document.body) {
      GLOSSARY_TIP_OBSERVER.observe(document.body, { childList: true, subtree: true });
    }
  }
}

function glossaryTipSchedule() {
  if (!GLOSSARY_TIP_ON || GLOSSARY_TIP_PENDING) return;
  GLOSSARY_TIP_PENDING = true;
  const run = () => {
    GLOSSARY_TIP_PENDING = false;
    glossaryTipDecorateAll();
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
  else setTimeout(run, 0);
}

function glossaryTipSetEnabled(on) {
  GLOSSARY_TIP_ON = Boolean(on);
  const btn = (typeof document !== "undefined" && document.getElementById) ? document.getElementById("glossaryTipToggle") : null;
  if (btn && typeof btn.setAttribute === "function") btn.setAttribute("aria-pressed", GLOSSARY_TIP_ON ? "true" : "false");
  if (typeof document !== "undefined" && document.body && document.body.classList) {
    document.body.classList.toggle("glossary-tips-on", GLOSSARY_TIP_ON);
  }
  glossaryTipWriteSaved(GLOSSARY_TIP_ON);
  if (GLOSSARY_TIP_ON) {
    glossaryTipEnsureEl();
    glossaryTipDecorateAll();
    if (!GLOSSARY_TIP_OBSERVER) {
      GLOSSARY_TIP_OBSERVER = new MutationObserver((mutations) => {
        if (!GLOSSARY_TIP_ON || GLOSSARY_TIP_DECORATING) return;
        for (const m of mutations) {
          if (m.type !== "childList") continue;
          for (const node of m.addedNodes) {
            if (node.nodeType === Node.ELEMENT_NODE) {
              if (node.classList && (node.classList.contains("glossary-term") || node.classList.contains("glossary-tok") || node.id === "glossaryTip")) continue;
            }
            if (node.nodeType === Node.TEXT_NODE) {
              const p = node.parentElement;
              if (p && p.closest && p.closest(".glossary-term, .glossary-tok, #glossaryTip")) continue;
            }
            glossaryTipSchedule();
            return;
          }
        }
      });
    }
    GLOSSARY_TIP_OBSERVER.observe(document.body, { childList: true, subtree: true });
  } else {
    if (GLOSSARY_TIP_OBSERVER) GLOSSARY_TIP_OBSERVER.disconnect();
    if (typeof document !== "undefined") glossaryTipUnwrap(document);
  }
}

function glossaryTipInit() {
  if (typeof document === "undefined" || !document.getElementById || !document.body) return;
  if (typeof document.createElement !== "function") return;
  const btn = document.getElementById("glossaryTipToggle");
  if (btn && typeof btn.setAttribute === "function") btn.setAttribute("aria-pressed", "false");
  glossaryTipEnsureEl();
  glossaryTipSetEnabled(glossaryTipReadSaved());
}
const GLOSSARY_TERMS = {
  "서버 진입": { label: "서버 진입", meaning: "요청이 가장 먼저 들어오는 앱 시작 지점입니다.", point: "여기서 라우터와 미들웨어가 연결되는지 확인합니다." },
  "설정·인증": { label: "설정·인증", meaning: "환경값과 로그인 확인처럼 공통 규칙을 모아 둔 영역입니다.", point: "비밀값과 인증 방식이 여기서 관리되는지 봅니다." },
  "API 입구": { label: "API 입구", meaning: "클라이언트 요청이 들어오는 API 함수가 모인 영역입니다.", point: "주소·메서드·입력값이 맞는지 먼저 확인합니다." },
  "라우터": { label: "라우터", meaning: "요청 주소를 알맞은 처리 함수로 연결해 주는 장치입니다.", point: "URL이 어느 함수로 가는지 따라갈 때 봅니다." },
  "검사표": { label: "검사표", meaning: "요청이나 응답 데이터 모양을 검사하는 규칙입니다.", point: "필수 값과 타입이 맞는지 여기서 걸러집니다." },
  "스키마": { label: "스키마", meaning: "데이터가 어떤 필드와 형식을 가져야 하는지 정한 구조입니다.", point: "API 입력·출력 오류를 줄이는 기준입니다." },
  "핵심 로직": { label: "핵심 로직", meaning: "실제 업무 규칙을 처리하는 중심 코드 영역입니다.", point: "버그가 있을 때 계산과 판단 순서를 확인합니다." },
  "DB 테이블": { label: "DB 테이블", meaning: "데이터베이스에 같은 종류의 데이터를 행과 열로 저장하는 표입니다.", point: "어떤 정보가 저장되는지 구조를 볼 때 봅니다." },
  "DB 연결": { label: "DB 연결", meaning: "프로그램이 데이터베이스와 통신할 수 있게 이어 주는 설정입니다.", point: "연결 주소와 세션 생성 위치를 확인합니다." },
  "마이그레이션": { label: "마이그레이션", meaning: "테이블 구조 변경 이력을 순서대로 기록하고 적용하는 작업입니다.", point: "코드와 DB 구조가 같은 버전인지 확인합니다." },
  "리비전": { label: "리비전", meaning: "마이그레이션 변경 이력의 한 단계 번호입니다.", point: "어느 변경까지 적용됐는지 추적할 때 봅니다." },
  "기본키": { label: "기본키", meaning: "테이블에서 각 행을 유일하게 구분하는 값입니다.", point: "같은 행이 중복되지 않게 식별합니다." },
  "외래키": { label: "외래키", meaning: "다른 테이블의 기본키를 가리켜 관계를 연결하는 값입니다.", point: "어떤 데이터가 서로 연결되는지 확인합니다." },
  "ERD": { label: "ERD", meaning: "테이블과 관계를 그림으로 보여 주는 데이터 구조도입니다.", point: "테이블 연결과 저장 구조를 한눈에 봅니다." },
  "의존성": { label: "의존성", meaning: "어떤 코드가 동작하기 위해 함께 필요한 다른 코드나 값입니다.", point: "준비 순서와 공통 기능 재사용을 확인합니다." },
  "미들웨어": { label: "미들웨어", meaning: "요청이 처리되기 전후에 공통으로 거치는 중간 처리 단계입니다.", point: "인증·로깅·보안 검사 같은 공통 일을 맡습니다." },
  "공개 API": { label: "공개 API", meaning: "로그인 없이도 호출할 수 있도록 열린 API입니다.", point: "민감한 동작이 공개인지 꼭 확인합니다." },
  "로그인 필수": { label: "로그인 필수", meaning: "요청 전에 로그인 확인이 필요하다는 뜻입니다.", point: "인증이 없으면 401 응답이 나오는지 봅니다." },
  "권한·소유자 제한": { label: "권한·소유자 제한", meaning: "로그인뿐 아니라 역할이나 소유자 여부까지 확인하는 상태입니다.", point: "다른 사람 데이터 접근이 막히는지 확인합니다." },
  "확인 필요": { label: "확인 필요", meaning: "인증처럼 보이지만 실제 로그인 요구 근거는 찾지 못한 상태입니다.", point: "코드를 직접 열어 로그인 검사가 있는지 봅니다." },
  "공개 쓰기": { label: "공개 쓰기", meaning: "로그인 없이 데이터를 바꾸는 쓰기 요청이 가능한 상태입니다.", point: "악용 위험이 커서 인증 필요 여부를 점검합니다." },
  "RBAC": { label: "RBAC", meaning: "사용자 역할에 따라 접근 권한을 나누는 방식입니다.", point: "관리자/일반 사용자 권한이 구분되는지 봅니다." },
  "JWT": { label: "JWT", meaning: "로그인 정보가 담긴 서명된 토큰 형식입니다.", point: "토큰 검증과 만료 처리가 있는지 확인합니다." },
  "N+1": { label: "N+1", meaning: "목록 조회 뒤 항목마다 추가 조회가 반복되는 느린 패턴입니다.", point: "데이터가 많아지면 응답이 급격히 느려집니다." },
  "ORM": { label: "ORM", meaning: "파이썬 객체로 데이터베이스 작업을 다루게 해 주는 도구입니다.", point: "SQL을 직접 쓰지 않아도 조회/저장이 가능합니다." },
  "위험도": { label: "위험도", meaning: "발견된 문제의 심각한 정도를 나타내는 단계입니다.", point: "높은 단계부터 먼저 확인하고 조치합니다." },
  "CRITICAL": { label: "CRITICAL", meaning: "가장 심각한 위험도입니다. 즉시 확인이 필요한 상태입니다.", point: "비밀 노출이나 큰 보안 문제일 수 있습니다." },
  "HIGH": { label: "HIGH", meaning: "심각한 위험도입니다. 우선적으로 점검해야 합니다.", point: "악용 가능성이 있어 빠른 조치가 필요합니다." },
  "MEDIUM": { label: "MEDIUM", meaning: "중간 위험도입니다. 상황에 따라 문제가 될 수 있습니다.", point: "실제 사용 맥락을 보고 보완합니다." },
  "LOW": { label: "LOW", meaning: "낮은 위험도입니다. 개선하면 좋은 항목입니다.", point: "당장 장애는 아니어도 정리해 두면 좋습니다." },
  "의심": { label: "의심", meaning: "패턴으로 봤을 때 문제가 될 수 있다는 신호입니다.", point: "단정이 아니므로 실제 코드를 함께 확인합니다." },
  "감점": { label: "감점", meaning: "진단 항목 때문에 안전 점수에서 깎이는 점수입니다.", point: "위험도가 높을수록 감점도 커집니다." },
  "가중치": { label: "가중치", meaning: "항목의 중요도를 숫자로 반영한 값입니다.", point: "같은 건수라도 중요한 문제에 더 큰 비중을 둡니다." },
  "등급": { label: "등급", meaning: "점수를 구간으로 나눠 나타낸 전체 상태 표시입니다.", point: "전체 건강 상태를 빠르게 비교할 때 봅니다." },
  "안전 점수": { label: "안전 점수", meaning: "진단 결과를 바탕으로 계산한 현재 안전 상태 점수입니다.", point: "점수 계산 방법과 함께 해석해야 합니다." },
  "커버리지": { label: "커버리지", meaning: "테스트가 코드나 API를 얼마나 확인했는지 보여 주는 비율입니다.", point: "높아도 빠진 중요한 경우가 없는지 봅니다." },
  "픽스처": { label: "픽스처", meaning: "테스트 전에 미리 준비해 두는 공통 데이터나 상태입니다.", point: "테스트를 같은 조건에서 반복하기 쉽게 합니다." },
  "오버라이드": { label: "오버라이드", meaning: "기존 동작을 테스트나 설정용 값으로 잠시 바꿔 끼우는 것입니다.", point: "실제 DB 대신 테스트용 의존성을 넣을 때 씁니다." },
  "마스킹": { label: "마스킹", meaning: "비밀값 일부를 가려서 원문이 그대로 보이지 않게 하는 처리입니다.", point: "토큰·비밀번호 노출을 줄이는 기본 보호입니다." },
  "탐지 사각지대": { label: "탐지 사각지대", meaning: "현재 진단 규칙이 확인하지 못하는 범위입니다.", point: "사각지대가 있으면 추가 점검이 필요합니다." },
  "기준점": { label: "기준점", meaning: "나중에 비교하려고 저장해 둔 현재 상태의 기준입니다.", point: "변경 후 무엇이 달라졌는지 볼 때 사용합니다." }
};
const GLOSSARY_TOKEN_DICT = {
  "FastAPI": { label: "FastAPI", meaning: "파이썬으로 API 서버를 빠르게 만드는 웹 프레임워크입니다.", point: "요청 처리 함수와 문서화를 쉽게 연결합니다." },
  "APIRouter": { label: "APIRouter", meaning: "관련 API들을 묶어 관리하는 FastAPI 라우터 객체입니다.", point: "기능별로 엔드포인트를 나눌 때 사용합니다." },
  "Depends": { label: "Depends", meaning: "FastAPI가 함수를 실행하기 전에 필요한 값을 준비해서 넣어 주는 표시입니다.", point: "인증 확인이나 DB 세션 준비처럼 공통 일을 모읍니다." },
  "Security": { label: "Security", meaning: "보안 관련 의존성을 선언하는 FastAPI 도구입니다.", point: "인증 방식 정보를 문서와 검사에 함께 알립니다." },
  "HTTPException": { label: "HTTPException", meaning: "HTTP 상태 코드와 함께 오류를 돌려보낼 때 쓰는 예외입니다.", point: "잘못된 요청이나 권한 문제를 명확히 알립니다." },
  "Query": { label: "Query", meaning: "URL의 쿼리 문자열 값을 받는다는 표시입니다.", point: "검색어·페이지 같은 선택 입력을 검증합니다." },
  "Path": { label: "Path", meaning: "URL 경로에 들어오는 값을 받는다는 표시입니다.", point: "ID처럼 주소 일부로 전달되는 값을 검증합니다." },
  "Body": { label: "Body", meaning: "요청 본문(JSON 등)에서 값을 받는다는 표시입니다.", point: "POST/PUT 요청 데이터 구조를 확인합니다." },
  "Header": { label: "Header", meaning: "HTTP 헤더 값을 받는다는 표시입니다.", point: "토큰이나 클라이언트 정보 같은 메타값을 읽습니다." },
  "Cookie": { label: "Cookie", meaning: "요청에 담긴 쿠키 값을 받는다는 표시입니다.", point: "세션 식별자 같은 브라우저 저장 값을 읽습니다." },
  "Form": { label: "Form", meaning: "폼 형식으로 전송된 값을 받는다는 표시입니다.", point: "파일 업로드가 아닌 일반 폼 입력에 씁니다." },
  "File": { label: "File", meaning: "업로드된 파일 데이터를 받는다는 표시입니다.", point: "파일 크기·형식 검사를 함께 설계해야 합니다." },
  "UploadFile": { label: "UploadFile", meaning: "업로드 파일을 다루기 위한 FastAPI 파일 객체 타입입니다.", point: "파일 이름과 내용을 스트림으로 처리할 수 있습니다." },
  "Request": { label: "Request", meaning: "들어온 HTTP 요청 전체 정보를 담은 객체입니다.", point: "헤더·클라이언트·상태 같은 원본 요청을 봅니다." },
  "Response": { label: "Response", meaning: "서버가 돌려줄 HTTP 응답을 다루는 객체입니다.", point: "상태 코드나 헤더를 직접 조정할 때 씁니다." },
  "BackgroundTasks": { label: "BackgroundTasks", meaning: "응답 후 뒤에서 실행할 작업을 등록하는 도구입니다.", point: "메일 발송처럼 기다릴 필요 없는 일을 맡깁니다." },
  "status": { label: "status", meaning: "HTTP 상태 코드 상수를 모아 둔 FastAPI 모듈입니다.", point: "숫자 대신 읽기 쉬운 상태 코드 이름을 씁니다." },
  "OAuth2PasswordBearer": { label: "OAuth2PasswordBearer", meaning: "OAuth2 비밀번호 방식의 토큰 인증 흐름을 돕는 도구입니다.", point: "토큰을 어디서 읽을지 FastAPI에 알려 줍니다." },
  "BaseModel": { label: "BaseModel", meaning: "Pydantic 데이터 모델의 기본 클래스입니다.", point: "입력 데이터 검증과 타입 변환 기준이 됩니다." },
  "Field": { label: "Field", meaning: "Pydantic 모델 필드의 조건을 자세히 정하는 도구입니다.", point: "기본값·길이·설명 같은 규칙을 붙입니다." },
  "Session": { label: "Session", meaning: "데이터베이스와 대화하는 작업 단위 객체입니다.", point: "조회·저장·커밋 같은 DB 작업을 묶어 처리합니다." },
  "async": { label: "async", meaning: "비동기로 동작하는 함수를 선언하는 파이썬 키워드입니다.", point: "기다리는 작업 중 다른 처리를 진행할 수 있습니다." },
  "await": { label: "await", meaning: "비동기 작업이 끝날 때까지 기다리는 파이썬 키워드입니다.", point: "async 함수 안에서 비동기 결과를 받을 때 씁니다." },
  "yield": { label: "yield", meaning: "값을 내보내고 함수 실행을 잠시 멈추는 파이썬 키워드입니다.", point: "의존성에서 정리 코드를 나중에 실행할 때도 씁니다." }
};
const GLOSSARY_TERM_KEYS = Object.keys(GLOSSARY_TERMS).sort((a, b) => b.length - a.length);
const GLOSSARY_TOKEN_KEYS = Object.keys(GLOSSARY_TOKEN_DICT);
const GLOSSARY_TOKEN_RE = /\b(FastAPI|APIRouter|Depends|Security|HTTPException|Query|Path|Body|Header|Cookie|Form|File|UploadFile|Request|Response|BackgroundTasks|OAuth2PasswordBearer|BaseModel|Field|Session|async|await|yield)\b|(\bstatus)(?=\.)/g;

if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("click", (e) => {
    const t = e && e.target;
    if (!t || typeof t.closest !== "function") return;
    const toggleBtn = t.closest("[data-glossary-tip-toggle]");
    if (!toggleBtn) return;
    glossaryTipSetEnabled(!GLOSSARY_TIP_ON);
  });

  document.addEventListener("mouseover", (e) => {
    const t = e && e.target;
    if (!t || typeof t.closest !== "function") return;
    const target = t.closest(".glossary-term, .glossary-tok");
    if (!target) return;
    glossaryTipShow(target);
  });

  document.addEventListener("focusin", (e) => {
    const t = e && e.target;
    if (!t || typeof t.closest !== "function") return;
    const target = t.closest(".glossary-term, .glossary-tok");
    if (!target) return;
    glossaryTipShow(target);
  });

  document.addEventListener("mouseout", (e) => {
    const t = e && e.target;
    if (!t || typeof t.closest !== "function") return;
    const target = t.closest(".glossary-term, .glossary-tok");
    if (!target) return;
    const to = e.relatedTarget;
    if (to && target.contains && target.contains(to)) return;
    if (GLOSSARY_TIP_TARGET === target) glossaryTipHide();
  });

  document.addEventListener("focusout", (e) => {
    const t = e && e.target;
    if (!t || typeof t.closest !== "function") return;
    const target = t.closest(".glossary-term, .glossary-tok");
    if (!target) return;
    if (GLOSSARY_TIP_TARGET === target) glossaryTipHide();
  });

  document.addEventListener("keydown", (e) => {
    if (!e || e.key !== "Escape") return;
    if (!GLOSSARY_TIP_EL || GLOSSARY_TIP_EL.hidden) return;
    glossaryTipHide();
  });

  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("scroll", () => {
      if (GLOSSARY_TIP_EL && !GLOSSARY_TIP_EL.hidden) glossaryTipHide();
    }, true);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", glossaryTipInit);
  } else {
    glossaryTipInit();
  }
}
/* glossary-tooltip:end */

/* frontend-scan:start */
let frontendScanState = null;
let frontendScanObserver = null;
let frontendScanReqSeq = 0;
let frontendScanRefreshTimer = null;

function frontendScanMode() {
  return typeof MODE !== "undefined" ? MODE : "lane";
}

function frontendScanFileName(path) {
  const p = String(path || "");
  const i = p.lastIndexOf("/");
  return i === -1 ? p : p.slice(i + 1);
}

function frontendScanDir(path) {
  const p = String(path || "");
  const i = p.lastIndexOf("/");
  return i === -1 ? "" : p.slice(0, i);
}

function frontendScanUnmatchedHtml(u) {
  const method = String((u && u.method) || "").toUpperCase();
  const url = String((u && (u.url || u.normalized)) || "");
  const loc = `${String((u && u.file) || "")}:${Number(u && u.line) || 0}`;
  return `<div class="frontend-list-row mono"><span class="frontend-list-method">${esc(method)}</span> <span>${esc(url)}</span> <span class="frontend-list-loc">${esc(loc)}</span></div>`;
}

function frontendScanFindingHtml(f) {
  const sev = String((f && f.severity) || "").toUpperCase();
  const sevKey = ["CRITICAL", "HIGH", "MEDIUM", "LOW"].indexOf(sev) >= 0 ? sev : "LOW";
  const sevKo = { CRITICAL: "치명", HIGH: "높음", MEDIUM: "중간", LOW: "낮음" }[sevKey];
  const loc = `${String((f && f.file) || "")}:${Number(f && f.line) || 0}`;
  const detail = f && f.detail ? `<div class="frontend-list-loc">${esc(String(f.detail))}</div>` : "";
  return `<div class="frontend-finding">
    <div class="frontend-finding-head">
      <span class="sev-pill sev-${sevKey}">${esc(sevKo)}</span>
      <span class="mono">${esc(String((f && f.id) || ""))}</span>
      <span class="frontend-finding-title">${esc(String((f && f.title) || ""))}</span>
    </div>
    <div class="frontend-list-loc mono">${esc(loc)}</div>
    <code class="frontend-finding-snippet mono">${esc(String((f && f.snippet) || ""))}</code>
    ${detail}
  </div>`;
}

function frontendScanLaneHtml(data) {
  const d = data && typeof data === "object" ? data : {};
  const files = Array.isArray(d.files) ? d.files : [];
  const links = Array.isArray(d.links) ? d.links : [];
  const unmatched = Array.isArray(d.unmatched) ? d.unmatched : [];
  const findings = Array.isArray(d.findings) ? d.findings : [];
  const summary = d.summary && typeof d.summary === "object" ? d.summary : {};
  const count = (v, fallback) => Number.isFinite(Number(v)) ? Number(v) : fallback;
  const linkCount = count(summary.links, links.length);
  const unmatchedCount = count(summary.unmatched, unmatched.length);
  const findingCount = count(summary.findings, findings.length);

  const active = files.filter(f => (Number(f && f.calls) || 0) > 0 || (Number(f && f.findings) || 0) > 0);
  const extra = files.length - active.length;
  const cards = active.map(f => {
    const path = String((f && f.path) || "");
    const calls = Number(f && f.calls) || 0;
    const finds = Number(f && f.findings) || 0;
    const dir = frontendScanDir(path);
    return `<div class="node-card frontend-file-card" data-frontend-file="${esc(path)}" tabindex="0" title="${esc(path)}">
      <div class="node-title-row"><span class="node-name">${esc(frontendScanFileName(path))}</span></div>
      <div class="node-dir mono">${esc(dir || ".")}</div>
      <div class="frontend-file-meta mono">호출 ${calls} · 위험 ${finds}</div>
    </div>`;
  }).join("");
  const cardsHtml = active.length
    ? cards
    : (files.length ? `<div class="lane-empty">호출·위험이 있는 파일 없음</div>` : `<div class="lane-empty">프론트 파일 없음</div>`);
  const extraHtml = extra > 0
    ? `<div class="frontend-extra">${active.length ? `외 ${extra}개 파일` : `파일 ${extra}개`}</div>`
    : "";
  const unmatchedHtml = unmatched.length
    ? `<div class="frontend-check-section">
        <div class="frontend-check-subtitle">미연결 호출</div>
        ${unmatched.map(frontendScanUnmatchedHtml).join("")}
      </div>`
    : "";
  const findingsHtml = findings.length
    ? `<div class="frontend-check-section">
        <div class="frontend-check-subtitle">프론트 보안 위험</div>
        ${findings.map(frontendScanFindingHtml).join("")}
      </div>`
    : "";

  return `
    <div class="lane-head frontend-lane-head">
      <span class="lane-dot" aria-hidden="true"></span>
      <div>
        <div class="lane-title">0. 프론트엔드</div>
        <div class="lane-sub mono" title="${esc(String(d.frontend_path || ""))}">${esc(String(d.frontend_path || ""))}</div>
      </div>
    </div>
    <div class="lane-cards" id="frontendLaneCards">${cardsHtml}${extraHtml}</div>
    <div class="frontend-check">
      <div class="frontend-check-title">프론트 점검</div>
      <div class="frontend-summary">
        <span class="mini-chip">연결 ${linkCount}</span>
        <span class="mini-chip">미연결 ${unmatchedCount}</span>
        <span class="mini-chip"><span class="frontend-risk-dot" aria-hidden="true"></span>프론트 위험 ${findingCount}</span>
      </div>
      ${unmatchedHtml}
      ${findingsHtml}
      <p class="frontend-check-note">정규식으로 찾은 결과라 동적으로 조립한 주소는 놓칠 수 있습니다. 백엔드 안전 점수에는 반영하지 않습니다.</p>
    </div>
    <svg class="frontend-edges" id="frontendEdges"></svg>
  `;
}

function frontendScanRemoveLane() {
  const lane = document.getElementById("frontendLane");
  if (lane && lane.parentNode) lane.parentNode.removeChild(lane);
}

function frontendScanDrawEdges() {
  const lane = document.getElementById("frontendLane");
  const stage = document.getElementById("laneStage");
  const svg = document.getElementById("frontendEdges");
  if (!lane || !stage || !svg) return;
  const data = frontendScanState;
  const links = data && Array.isArray(data.links) ? data.links : [];
  const pairs = [];
  const seen = new Set();
  links.forEach(l => {
    const file = String((l && l.file) || "");
    const backend = String((l && l.backend_file) || "");
    if (!file || !backend) return;
    const key = file + "\n" + backend;
    if (seen.has(key)) return;
    seen.add(key);
    pairs.push({ file, backend });
  });
  const stageRect = stage.getBoundingClientRect();
  const laneRect = lane.getBoundingClientRect();
  const frontBoxes = {};
  lane.querySelectorAll("[data-frontend-file]").forEach(el => {
    const r = el.getBoundingClientRect();
    frontBoxes[el.getAttribute("data-frontend-file")] = { x: r.left - stageRect.left, y: r.top - stageRect.top, w: r.width, h: r.height };
  });
  const backBoxes = {};
  stage.querySelectorAll(".node-card[data-file]").forEach(el => {
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) return;
    backBoxes[el.getAttribute("data-file")] = { x: r.left - stageRect.left, y: r.top - stageRect.top, w: r.width, h: r.height };
  });
  svg.style.left = (stageRect.left - laneRect.left) + "px";
  svg.style.top = (stageRect.top - laneRect.top) + "px";
  svg.setAttribute("width", String(Math.max(stage.scrollWidth, stageRect.width)));
  svg.setAttribute("height", String(Math.max(stage.scrollHeight, stageRect.height)));
  const paths = [];
  pairs.forEach(p => {
    const a = frontBoxes[p.file];
    const b = backBoxes[p.backend];
    if (!a || !b) return;
    const d = typeof makeCurvePath === "function"
      ? makeCurvePath(a, b)
      : `M ${a.x + a.w} ${a.y + a.h / 2} L ${b.x} ${b.y + b.h / 2}`;
    paths.push(`<path class="frontend-edge" d="${esc(d)}" />`);
  });
  svg.innerHTML = paths.join("");
}

function frontendScanEnsureLane(data) {
  const stage = document.getElementById("laneStage");
  if (!stage) return;
  let lane = document.getElementById("frontendLane");
  if (!lane || lane.parentNode !== stage || stage.firstChild !== lane) {
    if (lane && lane.parentNode) lane.parentNode.removeChild(lane);
    lane = document.createElement("div");
    lane.id = "frontendLane";
    lane.className = "lane-col frontend-lane";
    stage.insertBefore(lane, stage.firstChild);
  }
  lane.innerHTML = frontendScanLaneHtml(data);
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(frontendScanDrawEdges);
  else setTimeout(frontendScanDrawEdges, 0);
}

function frontendScanWithObserverPaused(fn) {
  if (frontendScanObserver) frontendScanObserver.disconnect();
  try {
    fn();
  } finally {
    frontendScanObserveStage();
  }
}

function frontendScanObserveStage() {
  const stage = document.getElementById("laneStage");
  if (!stage || !frontendScanObserver) return;
  frontendScanObserver.observe(stage, { childList: true });
}

function frontendScanRender() {
  if (!frontendScanState || !frontendScanState.connected || frontendScanMode() !== "lane") {
    frontendScanWithObserverPaused(frontendScanRemoveLane);
    return;
  }
  frontendScanWithObserverPaused(() => frontendScanEnsureLane(frontendScanState));
}

function frontendScanScheduleRefresh() {
  if (frontendScanRefreshTimer) return;
  frontendScanRefreshTimer = setTimeout(() => {
    frontendScanRefreshTimer = null;
    if (frontendScanState && frontendScanState.connected) frontendScanLoad();
  }, 60);
}

async function frontendScanLoad() {
  if (typeof fetch !== "function") return;
  const seq = ++frontendScanReqSeq;
  try {
    const res = await fetch("/api/frontend", { cache: "no-store" });
    if (seq !== frontendScanReqSeq || !res.ok) return;
    const payload = await res.json();
    if (seq !== frontendScanReqSeq) return;
    if (payload && payload.connected) {
      frontendScanState = payload;
      const input = document.getElementById("frontendPathInput");
      if (input && !input.value && document.activeElement !== input && payload.frontend_path) {
        input.value = String(payload.frontend_path);
      }
    } else {
      frontendScanState = null;
    }
    frontendScanRender();
  } catch {
    // 연결 전이면 무시하고 기존 화면을 유지한다.
  }
}

async function frontendScanPost(path, options) {
  const errEl = document.getElementById("frontendPathError");
  if (errEl) errEl.textContent = "";
  const seq = ++frontendScanReqSeq;
  try {
    const res = await fetch("/api/frontend", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path })
    });
    let payload = null;
    try { payload = await res.json(); } catch { payload = null; }
    if (seq !== frontendScanReqSeq) return null;
    if (!res.ok) {
      if (errEl) {
        const msg = payload && payload.error ? String(payload.error) : `연결하지 못했습니다 (HTTP ${res.status})`;
        errEl.textContent = msg;
      }
      return null;
    }
    if (payload && payload.connected) {
      frontendScanState = payload;
    } else {
      frontendScanState = null;
      const input = document.getElementById("frontendPathInput");
      if (input && options && options.clearInput) input.value = "";
    }
    frontendScanRender();
    return payload;
  } catch {
    if (errEl) errEl.textContent = "서버에 연결할 수 없습니다.";
    return null;
  }
}

function frontendScanConnect() {
  const input = document.getElementById("frontendPathInput");
  const path = input ? input.value.trim() : "";
  if (!path) {
    const errEl = document.getElementById("frontendPathError");
    if (errEl) errEl.textContent = "프론트 폴더 경로를 입력해 주세요.";
    return;
  }
  frontendScanPost(path, { clearInput: false });
}

function frontendScanClear() {
  frontendScanPost("", { clearInput: true });
}

function frontendScanInit() {
  if (typeof MutationObserver === "function" && !frontendScanObserver) {
    frontendScanObserver = new MutationObserver(() => {
      if (frontendScanState && frontendScanState.connected) {
        const stage = document.getElementById("laneStage");
        const lane = document.getElementById("frontendLane");
        const laneOk = stage && lane && lane.parentNode === stage && stage.firstChild === lane;
        if (frontendScanMode() === "lane" && !laneOk) frontendScanRender();
        frontendScanScheduleRefresh();
      }
    });
  }
  frontendScanObserveStage();
  frontendScanLoad();
}

if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("click", (e) => {
    const t = e && e.target;
    if (!t || typeof t.closest !== "function") return;
    if (t.closest("[data-frontend-connect]")) {
      e.preventDefault();
      frontendScanConnect();
      return;
    }
    if (t.closest("[data-frontend-clear]")) {
      e.preventDefault();
      frontendScanClear();
      return;
    }
    if (t.closest("#btnLane, #btnCanvas, #btnErd")) {
      if (frontendScanState && frontendScanState.connected) {
        frontendScanRender();
        if (frontendScanMode() === "lane") frontendScanScheduleRefresh();
      }
    }
  });

  document.addEventListener("keydown", (e) => {
    const t = e && e.target;
    if (!t || t.id !== "frontendPathInput") return;
    if (e.key === "Enter") {
      e.preventDefault();
      frontendScanConnect();
    }
  });

  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("resize", () => {
      if (frontendScanState && frontendScanState.connected && frontendScanMode() === "lane") {
        if (typeof requestAnimationFrame === "function") requestAnimationFrame(frontendScanDrawEdges);
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", frontendScanInit);
  } else {
    frontendScanInit();
  }
}
/* frontend-scan:end */

let excludeItemsCurrent = null;
/* file-exclude:start */
function validExcludeItems(items) {
  return Array.isArray(items) && items.length <= 500 && items.every(item =>
    (item?.kind === "file" || item?.kind === "dir") &&
    typeof item.path === "string" && item.path.trim() && item.path.length <= 1024 &&
    !/^(?:[~/]|[a-z]:)|[\0*?\[]|(?:^|\/)\.{1,2}(?:\/|$)/i.test(item.path.trim().replaceAll("\\", "/").replace(/^\.\//, "")));
}

function buildExcludeListHtml(items) {
  return items.map(({kind, path}) =>
    `<div><span>${kind === "dir" ? "폴더" : "파일"} · ${esc(path)}</span>
      <button type="button" class="btn btn-ghost" data-exclude-restore-kind="${esc(kind)}" data-exclude-restore-path="${esc(path)}">복원</button></div>`
  ).join("") + '<button type="button" class="btn btn-ghost" data-exclude-restore-all="1">전체 복원</button>';
}

if (typeof MutationObserver === "function" && document.getElementById("excludeBadgeWrap")) {
  const wrap = document.getElementById("excludeBadgeWrap");
  const badge = document.getElementById("excludeBadge");
  const tree = document.getElementById("treeBody");
  const stage = document.getElementById("laneStage");
  const originalFetch = window.fetch.bind(window);
  let items = [];
  let busy = false;

  function toggleList(open) {
    wrap.classList.toggle("open", open);
    badge.setAttribute("aria-expanded", String(open));
  }

  async function requestViews(list, views) {
    const res = await originalFetch("/api/exclusions", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: list, views })
    });
    const data = await res.json();
    if (!res.ok || data.error || views.some(view => !data[view])) throw new Error("제외 요청 실패");
    return data;
  }

  const views = new Map([["/api/map", "map"], ["/api/tree", "tree"], ["/api/audit", "audit"], ["/api/rules", "rules"]]);
  window.fetch = function(input, init) {
    if (!items.length || (init?.method || input.method || "GET").toUpperCase() !== "GET") return originalFetch(input, init);
    const url = new URL(input.url || input, document.baseURI);
    const query = url.searchParams;
    const view = url.pathname === "/api/diagnosis_report" && query.get("format") === "json"
      ? "report" : views.get(url.pathname);
    if (!view || url.origin !== location.origin) return originalFetch(input, init);
    return requestViews(items, [view]).then(data => Response.json(
      view === "report" ? data.report[query.get("scope") === "all" ? "all" : "security"] : data[view]
    ));
  };

  async function applyExclusions(next) {
    if (busy || !DATA) return;
    busy = true;
    try {
      const data = await requestViews(next, ["map", "tree"]);
      if (!validExcludeItems(data.items) || !Array.isArray(data.map.files) || !Array.isArray(data.tree.children)) {
        throw new Error("제외 응답 형식 오류");
      }
      MAP_REQ_SEQ++;
      DATA = data.map;
      TREE_DATA = data.tree;
      populateApiSelect();
      if (ACTIVE_TRACE) clearTrace();
      if (SELECTED_FILE && !DATA.files.some(f => f.path === SELECTED_FILE)) closeDrawer();
      renderAll();
      renderFileTree();
      document.getElementById("treeTotalCnt").textContent = String(TREE_DATA.count || 0);
      items = data.items;
      try { localStorage.setItem(keyPrefix() + "::excluded", JSON.stringify(items)); } catch {}
      badge.hidden = wrap.hidden = items.length === 0;
      badge.textContent = `제외됨 ${items.length}개`;
      document.getElementById("excludeList").innerHTML = buildExcludeListHtml(items);
      toggleList(false);
      AUDIT_DATA = RULES_DATA = null;
      AUDIT_REPORT_CACHE = {};
      if (document.getElementById("auditBg").classList.contains("open")) loadAudit();
      loadMapDiag();
      loadHealthStrip(true);
      excludeItemsCurrent = items.slice();
      document.dispatchEvent(new CustomEvent("studio-exclusions-changed"));
    } catch {
      showToast("제외 목록을 적용하지 못했습니다. 다시 시도해 주세요.");
    } finally {
      busy = false;
    }
  }

  function folderPath(row) {
    const file = row.parentElement.querySelector("[data-tree-path]");
    const names = [];
    for (let dir = row.parentElement; dir; dir = dir.parentElement.closest(".tree-dir")) {
      names.unshift(dir.querySelector(".tree-name").textContent);
    }
    return file ? file.dataset.treePath.split("/").slice(0, names.length).join("/") : names.join("/");
  }

  function attachButtons(root) {
    root.querySelectorAll(".tree-file-row[data-tree-path], .tree-dir-row, .node-card[data-file]").forEach(row => {
      if (row.querySelector("[data-exclude-kind]")) return;
      const dir = row.classList.contains("tree-dir-row");
      const path = dir ? folderPath(row) : row.dataset.treePath || row.dataset.file;
      if (!path) return;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-ghost";
      button.dataset.excludeKind = dir ? "dir" : "file";
      button.dataset.excludePath = path;
      button.textContent = "제외";
      button.setAttribute("aria-label", path + " 제외");
      (row.querySelector(".node-title-row") || row).append(button);
      // 진단 갱신은 카드 내용만 교체하므로 기존 행 처리는 한 번만 감쌉니다.
      if (!row.dataset.excludeReady) {
        const handleRow = row.onclick;
        row.onclick = function(event) {
          if (!event.target.closest("[data-exclude-kind]")) return handleRow?.call(this, event);
        };
        row.dataset.excludeReady = "1";
      }
    });
  }

  for (const root of [tree, stage]) {
    const observer = new MutationObserver(records => {
      if (!records.some(r => r.target === root || r.target.classList.contains("node-card"))) return;
      attachButtons(root);
      observer.takeRecords();
    });
    observer.observe(root, { childList: true, subtree: true });
    attachButtons(root);
  }

  document.addEventListener("click", event => {
    if (!wrap.contains(event.target)) toggleList(false);
    const button = event.target.closest("button");
    if (!button) return;
    const d = button.dataset;
    if (d.excludeBadge) toggleList(!wrap.classList.contains("open"));
    else if (d.excludeKind) applyExclusions([...items, { kind: d.excludeKind, path: d.excludePath }]);
    else if (d.excludeRestoreAll) applyExclusions([]);
    else if (d.excludeRestoreKind) applyExclusions(items.filter(item =>
      item.kind !== d.excludeRestoreKind || item.path !== d.excludeRestorePath));
  }, true);
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && wrap.classList.contains("open")) {
      toggleList(false);
      badge.focus();
    }
  });

  function restoreExclusions() {
    if (!DATA || !TREE_DATA) return;
    startup.disconnect();
    try {
      const saved = JSON.parse(localStorage.getItem(keyPrefix() + "::excluded"));
      if (validExcludeItems(saved) && saved.length) applyExclusions(saved);
    } catch {}
  }
  const startup = new MutationObserver(restoreExclusions);
  startup.observe(document.getElementById("subStats"), { childList: true });
  startup.observe(tree, { childList: true });
  restoreExclusions();
}
/* file-exclude:end */

/* comprehensive-report:start */
function stampComprehensiveReport(data, date) {
  if (!data || typeof data.analyzed_at !== "string" || typeof data.output_at !== "string"
      || !Array.isArray(data.document) || typeof data.markdown !== "string") {
    throw new Error("invalid report payload");
  }
  const base = date instanceof Date ? date : new Date(date);
  if (Number.isNaN(base.getTime())) throw new Error("invalid date");
  const kst = new Date(base.getTime() + 9 * 60 * 60 * 1000);
  const pad = n => String(n).padStart(2, "0");
  const stamped = `${kst.getUTCFullYear()}-${pad(kst.getUTCMonth() + 1)}-${pad(kst.getUTCDate())} ${pad(kst.getUTCHours())}:${pad(kst.getUTCMinutes())} KST`;

  let docUpdated = false;
  const nextDocument = data.document.map(section => {
    if (!section || section.id !== "summary" || !Array.isArray(section.rows)) return section;
    let rowUpdated = false;
    const nextRows = section.rows.map(row => {
      if (!rowUpdated && Array.isArray(row) && row[0] === "출력 일시") {
        rowUpdated = true;
        docUpdated = true;
        return [row[0], stamped];
      }
      return row;
    });
    return rowUpdated ? { ...section, rows: nextRows } : section;
  });
  if (!docUpdated) throw new Error("missing output time row");

  const lines = data.markdown.split("\n");
  const analyzedLine = `| 분석 일시 | ${data.analyzed_at} |`;
  const outputLine = `| 출력 일시 | ${data.output_at} |`;
  const idx = lines.indexOf(analyzedLine);
  if (idx === -1 || idx + 1 >= lines.length || lines[idx + 1] !== outputLine) {
    throw new Error("missing markdown output time line");
  }
  lines[idx + 1] = `| 출력 일시 | ${stamped} |`;
  return { ...data, output_at: stamped, document: nextDocument, markdown: lines.join("\n") };
}

function renderComprehensiveReport(sections) {
  function renderTable(columns, rows, isSummary) {
    if (!Array.isArray(rows) || !rows.length) return "";
    return `<div class="report-table-wrap">
      <table class="mini-table report-table">
        <thead><tr>${columns.map(column => `<th scope="col">${esc(column)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map(row => `<tr>${row.map((cell, idx) =>
          `<td${isSummary && idx === 1 && row[0] === "출력 일시" ? ' data-cr-output-time="1"' : ""}>${esc(cell)}</td>`
        ).join("")}</tr>`).join("")}</tbody>
      </table>
    </div>`;
  }
  return sections.map(({ id, level, title, messages, columns, rows, tables }) => `
    <section class="sec-box">
      ${level === 3 ? `<h3>${esc(title)}</h3>` : `<h2 class="sec-head-title">${esc(title)}</h2>`}
      ${renderTable(columns || [], rows || [], id === "summary")}
      ${(Array.isArray(tables) ? tables : []).map(t => renderTable(t.columns || [], t.rows || [], false)).join("")}
      ${(Array.isArray(messages) ? messages : []).map(message => `<p class="empty-state">${esc(message)}</p>`).join("")}
    </section>`).join("");
}

function comprehensiveReportItems() {
  if (Array.isArray(excludeItemsCurrent)) return excludeItemsCurrent;
  try {
    const saved = JSON.parse(localStorage.getItem(keyPrefix() + "::excluded"));
    if (validExcludeItems(saved)) return saved;
  } catch {}
  return [];
}

if (document.getElementById("comprehensiveReportBg")) {
  const bg = document.getElementById("comprehensiveReportBg");
  const body = document.getElementById("comprehensiveReportBody");
  const download = bg.querySelector('[data-cr-action="download"]');
  let request = 0;
  let currentReport = null;

  async function loadComprehensiveReport() {
    const seq = ++request;
    currentReport = null;
    download.disabled = true;
    body.replaceChildren();
    if (!bg.classList.contains("open")) return;

    const status = document.createElement("div");
    status.className = "sec-box";
    status.textContent = "종합 보고서를 불러오는 중...";
    body.append(status);
    const failure = "종합 보고서를 불러오지 못했습니다.";
    try {
      const res = await fetch("/api/comprehensive_report", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: comprehensiveReportItems(), format: "json" })
      });
      const data = await res.json();
      if (seq !== request || !bg.classList.contains("open")) return;
      if (!res.ok || data.error || !Array.isArray(data.document) || typeof data.markdown !== "string") {
        status.textContent = data.error || failure;
        return;
      }
      const stamped = stampComprehensiveReport(data, new Date());
      body.innerHTML = renderComprehensiveReport(stamped.document);
      currentReport = stamped;
      download.disabled = false;
    } catch {
      status.textContent = failure;
    }
  }

  document.addEventListener("studio-exclusions-changed", loadComprehensiveReport);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || !bg.classList.contains("open")) return;
    const first = bg.querySelector('[data-cr-action="reload"]');
    if (event.target === (event.shiftKey ? first : body)) {
      event.preventDefault();
      (event.shiftKey ? body : first).focus();
    }
  });
  document.addEventListener("click", (event) => {
    const action = event.target.closest("[data-cr-action]")?.dataset.crAction;
    if (action === "open") {
      closeMoreMenu();
      bg.classList.add("open");
      bg.querySelector('[data-cr-action="reload"]').focus();
      loadComprehensiveReport();
    } else if (action === "reload") {
      loadComprehensiveReport();
    } else if (action === "close" || event.target === bg) {
      closeStudioModal("comprehensiveReportBg");
    } else if (action === "download" && !download.disabled) {
      try {
        if (!currentReport) throw new Error("missing report");
        const stamped = stampComprehensiveReport(currentReport, new Date());
        currentReport = stamped;
        const cell = body.querySelector?.("[data-cr-output-time]");
        if (cell) cell.textContent = stamped.output_at;
        const link = document.createElement("a");
        link.href = URL.createObjectURL(new Blob([stamped.markdown], { type: "text/markdown;charset=utf-8" }));
        link.download = "comprehensive-report.md";
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 0);
      } catch {
        showToast("종합 보고서를 내려받지 못했습니다. 다시 불러와 주세요.");
      }
    }
  });
}
/* comprehensive-report:end */

/* edge-types:start */
const EDGE_TYPE_LABELS = {
  router: "라우터 연결·참조", schema: "스키마 검증", model: "DB 모델 사용",
  service: "로직 호출", db: "DB 세션 연결", fk: "외래 키(FK)", import: "일반 import"
};
const EDGE_TYPES = Object.keys(EDGE_TYPE_LABELS);

function parseEdgeTypeState(raw) {
  let saved;
  try { saved = JSON.parse(raw); } catch {}
  if (!saved || typeof saved !== "object" || Array.isArray(saved)) saved = {};
  const state = {};
  for (const type of EDGE_TYPES) {
    state[type] = Object.prototype.hasOwnProperty.call(saved, type) && typeof saved[type] === "boolean"
      ? saved[type] : type !== "import";
  }
  return state;
}

function countEdgeTypes() {
  const counts = Object.fromEntries(EDGE_TYPES.map(type => [type, 0]));
  if (!DATA) return counts;
  const lanes = MODE === "lane" ? new Set(DATA.lanes.map(lane => lane.id)) : null;
  const paths = new Set();
  for (const file of visibleFiles()) {
    if (!lanes || lanes.has(file.lane)) paths.add(file.path);
  }
  for (const {from, to, type} of DATA.edges) {
    if (Object.prototype.hasOwnProperty.call(counts, type) && paths.has(from) && paths.has(to)) counts[type]++;
  }
  return counts;
}

(function () {
  const viewport = document.getElementById("mapViewport");
  const stats = document.getElementById("subStats");
  if (!viewport || !stats || typeof MutationObserver === "undefined") return;

  let key, state;
  const legend = document.createElement("section");
  legend.id = "edgeTypeLegend";
  legend.innerHTML = `
    <div><strong>연결선 종류</strong>
      <button type="button" class="btn btn-ghost" data-edge-legend-collapse="1" aria-expanded="true" aria-controls="edgeTypeLegendList">접기</button>
    </div>
    <div id="edgeTypeLegendList">
      ${EDGE_TYPES.map(type => `
        <button type="button" class="btn btn-ghost edge-type-item" data-edge-toggle="${esc(type)}"${type === "router" ? ' title="라우터 연결과 라우터 참조를 함께 표시합니다"' : ""}>
          <svg class="edge-type-sample" width="48" height="10" viewBox="0 0 48 10" aria-hidden="true"><line data-edge-type="${esc(type)}" x1="2" y1="5" x2="46" y2="5" fill="none" stroke-width="2" /></svg>
          <span>${esc(EDGE_TYPE_LABELS[type])}</span><span class="edge-type-count"></span><span class="edge-type-state"></span>
        </button>`).join("")}
      <p>요청 흐름(trace)과 프론트엔드 연결선은 이 범례로 끄지 않습니다.</p>
    </div>`;
  viewport.insertBefore(legend, document.getElementById("traceDock"));
  const list = legend.querySelector("#edgeTypeLegendList");
  const buttons = list.querySelectorAll("[data-edge-toggle]");

  function syncEdgeTypes() {
    const hidden = !DATA || MODE === "erd";
    if (legend.hidden !== hidden) legend.hidden = hidden;
    if (!DATA) return;
    const nextKey = keyPrefix() + "::edge_types";
    if (key !== nextKey) {
      key = nextKey;
      let raw = null;
      try { raw = localStorage.getItem(key); } catch {}
      state = parseEdgeTypeState(raw);
    }
    const counts = countEdgeTypes();
    for (const button of buttons) {
      const type = button.dataset.edgeToggle;
      const enabled = state[type];
      const attr = "data-hide-edge-" + type;
      if (enabled && viewport.hasAttribute(attr)) viewport.removeAttribute(attr);
      if (!enabled && viewport.getAttribute(attr) !== "1") viewport.setAttribute(attr, "1");
      if (button.getAttribute("aria-pressed") !== String(enabled)) {
        button.setAttribute("aria-pressed", String(enabled));
        button.querySelector(".edge-type-state").textContent = enabled ? "켜짐" : "꺼짐";
      }
      const count = button.querySelector(".edge-type-count");
      if (count.textContent !== String(counts[type])) count.textContent = String(counts[type]);
    }
  }

  legend.addEventListener("click", e => {
    e.stopPropagation();
    const collapse = e.target.closest("[data-edge-legend-collapse]");
    if (collapse) {
      list.hidden = !list.hidden;
      collapse.setAttribute("aria-expanded", String(!list.hidden));
      collapse.textContent = list.hidden ? "펼치기" : "접기";
      return;
    }
    const button = e.target.closest("[data-edge-toggle]");
    if (!button || !DATA) return;
    const type = button.dataset.edgeToggle;
    if (!EDGE_TYPES.includes(type)) return;
    state[type] = !state[type];
    try { localStorage.setItem(key, JSON.stringify(state)); } catch {}
    syncEdgeTypes();
  });

  const observer = new MutationObserver(records => {
    if (records.some(record => !legend.contains(record.target))) syncEdgeTypes();
  });
  observer.observe(viewport, { childList: true, subtree: true });
  observer.observe(stats, { childList: true });
  syncEdgeTypes();
})();
/* edge-types:end */
