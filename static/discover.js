// Skill Switch — 🔥 인기 탭 (app.js의 $, api, esc, toast를 같이 씀)
const disc = { data: null, kind: "all", repo: null, detail: null, sel: new Set(), busy: null, poll: null, sig: "" };
const dBoard = $("#discover-list");
const findItem = (repo) => [...(disc.data?.items || []), ...(disc.data?.search?.items || [])].find((x) => x.repo === repo);
const inSearch = () => !!disc.data?.search?.q;

// ── 탭 ──
function showTab(tab) {
  const isD = tab === "discover";
  document.body.dataset.tab = tab;
  document.querySelectorAll(".tabs [data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === tab)));
  $("#discover").hidden = !isD;
  try { localStorage.setItem("ss-tab", tab); } catch {}
  if (isD) loadDiscover();
}
$(".tabs").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tab]");
  if (b) showTab(b.dataset.tab);
});

// ── 데이터 ──
async function loadDiscover() {
  try {
    const d = await api("/api/discover");
    const sig = JSON.stringify(d);
    if (sig !== disc.sig) { disc.sig = sig; disc.data = d; renderDiscover(); }
    // 처음이거나 오래됐는데 아직 안 받고 있으면 받기 시작
    if (!d.items.length && !d.refreshing && !d.error && !disc.kicked) { disc.kicked = true; refreshDiscover(); }
  } catch (e) { toast(e.message, true); }
}

async function refreshDiscover() {
  try {
    disc.data = await api("/api/discover/refresh", {});
    renderDiscover();
  } catch (e) { toast(e.message, true); }
}

// 탭이 열려 있는 동안: 받는 중이면 3초, 아니면 30초마다
setInterval(() => {
  if (document.body.dataset.tab !== "discover") return;
  const fast = disc.data?.refreshing || disc.data?.ko_cards_pending || disc.data?.search?.searching;
  if (fast || Date.now() - (disc.lastSlow || 0) > 30000) { disc.lastSlow = Date.now(); loadDiscover(); }
}, 3000);

// ── 표시 ──
const fmtN = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(Math.round(n)));
function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}분 전`;
  if (s < 86400) return `${Math.round(s / 3600)}시간 전`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)}일 전`;
  if (s < 86400 * 365) return `${Math.round(s / 86400 / 30)}달 전`;
  return `${Math.round(s / 86400 / 365)}년 전`;
}
const kindLabel = (it) => (it.kind === "plugin"
  ? (it.items.length > 1 ? `플러그인 ${it.items.length}개` : "플러그인")
  : (it.items.length > 1 ? `스킬 ${it.items.length}개` : "스킬"));
const hotLabel = (it) => (it.hot_basis === "recent" ? `하루 +${fmtN(it.hot)}⭐` : `하루 평균 +${fmtN(it.hot)}⭐`);

function installLabel(it) {
  if (disc.busy === it.repo || disc.data?.installing === it.repo) return ["설치 중…", "busy"];
  if (it.installed === "all") return ["✓ 설치됨", "done"];
  if (it.installed === "some") return ["일부 설치됨 · 더 보기", "some"];
  return [it.items.length > 1 ? `설치 (${it.items.length}개 중 선택)` : "설치", "go"];
}

function renderDiscover() {
  const d = disc.data;
  if (!d) return;
  const status = $("#discover-status");
  const sr = d.search || {};
  $("#discover-refresh").hidden = inSearch();
  $("#disc-go").disabled = !!sr.searching;
  $("#disc-go").textContent = sr.searching ? "검색 중…" : "검색";
  if (inSearch()) {
    $(".d-title").innerHTML = `‘${esc(sr.q)}’ 검색 결과 <button type="button" class="linkish" id="disc-clear">✕ 지우고 인기 30 보기</button>`;
    status.classList.toggle("error", !!sr.error);
    status.textContent = sr.searching ? "GitHub에서 찾고, 설치할 수 있는지 확인하는 중… (10~30초)"
      : sr.error ? `⚠ ${sr.error}` : `설치할 수 있는 것 ${sr.items.length}개 · 별 많은 순이 아니라 검색어와 가까운 순`;
    const list = sr.items.filter((it) => disc.kind === "all" || it.kind === disc.kind || (disc.kind === "new" && it.installed !== "all"));
    if (sr.searching && !sr.items.length) return void (dBoard.innerHTML = `<p class="loading"><span class="spin" aria-hidden="true"></span> 검색 중…</p>`);
    dBoard.replaceChildren(...list.map(discCard));
    if (!list.length) dBoard.innerHTML = `<p class="empty">${esc(sr.error || "조건에 맞는 항목이 없어요")}</p>`;
    return;
  }
  $(".d-title").textContent = "GitHub에서 뜨는 Claude Code 플러그인·스킬";
  if (d.refreshing) status.textContent = d.items.length ? "새 순위를 받는 중… (1분 정도)" : "GitHub에서 인기 목록을 받는 중… (1분 정도)";
  else if (d.error) status.textContent = `⚠ ${d.error}`;
  else status.textContent = d.fetched_at ? `${ago(d.fetched_at)} 갱신 · 매일 자동으로 새 순위` : "";
  status.classList.toggle("error", !!d.error && !d.refreshing);
  $("#discover-refresh").disabled = !!d.refreshing;

  const list = d.items.filter((it) => disc.kind === "all" || it.kind === disc.kind
    || (disc.kind === "new" && it.installed !== "all"));
  if (!d.items.length) {
    dBoard.innerHTML = `<p class="loading">${d.refreshing ? "불러오는 중…" : esc(d.error || "목록이 비어 있어요 — 새로고침을 눌러 주세요")}</p>`;
    return;
  }
  dBoard.replaceChildren(...list.map(discCard));
  if (!list.length) dBoard.innerHTML = `<p class="empty">조건에 맞는 항목이 없어요</p>`;
}

function discCard(it) {
  const el = document.createElement("article");
  el.className = "dcard";
  el.dataset.repo = it.repo;
  el.classList.toggle("installed", it.installed === "all");
  el.classList.toggle("searched", !!it.search);
  const hasPrev = disc.data.items.some((x) => x.prev_rank != null); // 첫날은 비교 대상이 없음
  const move = it.prev_rank == null ? (hasPrev ? `<span class="d-move new" title="오늘 새로 들어옴">NEW</span>` : "")
    : it.prev_rank > it.rank ? `<span class="d-move up" title="어제보다 ${it.prev_rank - it.rank}계단 상승">▲${it.prev_rank - it.rank}</span>`
    : it.prev_rank < it.rank ? `<span class="d-move down" title="어제보다 ${it.rank - it.prev_rank}계단 하락">▼${it.rank - it.prev_rank}</span>` : "";
  const [label, cls] = installLabel(it);
  const [owner, name] = it.repo.split("/");
  const meta = it.search
    ? `<span>⭐ ${fmtN(it.stars)}</span><span>🕒 ${ago(it.pushed_at)} 업데이트</span><span class="kind">${kindLabel(it)}</span>`
    : `<span>⭐ ${fmtN(it.stars)}</span><span class="hot">🔥 ${hotLabel(it)}</span><span class="kind">${kindLabel(it)}</span>`;
  el.innerHTML = `
    ${it.search ? "" : `<div class="d-rank"><b>${it.rank}</b>${move}</div>`}
    <div class="d-main">
      <div class="d-head">
        <span class="emoji" aria-hidden="true">${esc(it.icon || (it.kind === "plugin" ? "🧩" : "📘"))}</span>
        <div class="names"><h3 class="name">${esc(name)}</h3><p class="orig">${esc(owner)}</p></div>
      </div>
      <p class="desc">${esc(it.desc_ko || it.desc || "설명 없음")}</p>
      <p class="d-meta">${meta}</p>
      <div class="d-foot">
        <button type="button" class="detail-btn" data-act="detail">상세</button>
        <button type="button" class="d-install ${cls}" data-act="install" ${cls === "busy" || cls === "done" ? "disabled" : ""}>${label}</button>
      </div>
    </div>`;
  $(".name", el).title = it.repo;
  return el;
}

dBoard.addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const it = findItem(b.closest("[data-repo]").dataset.repo);
  if (!it) return;
  if (b.dataset.act === "detail") return openDisc(it.repo);
  // 하나짜리는 바로 설치, 여러 개면 상세에서 고르기
  const left = it.items.filter((s) => !s.installed);
  if (it.items.length === 1 && left.length === 1) return install(it.repo, [left[0].name]);
  openDisc(it.repo, true);
});

$("#discover-kind").addEventListener("click", (e) => {
  const b = e.target.closest("[data-kind]");
  if (!b) return;
  disc.kind = b.dataset.kind;
  document.querySelectorAll("#discover-kind button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  renderDiscover();
});
$("#discover-refresh").addEventListener("click", refreshDiscover);

// ── 설치: 그룹 고르기 → 설치 중 → 완료(🔌 켜기) ──
const inst = { repo: null, names: [], group: null, suggested: null, step: "choose", result: null, error: null };
const instDlg = $("#inst-dialog");
const groupsList = () => (typeof ui !== "undefined" && ui.state?.groups) || [];
const groupOf = (id) => groupsList().find((g) => g.id === id) || groupsList().find((g) => g.id === "etc") || { icon: "📦", name: id };

async function install(repo, names) {
  if (disc.busy) return toast("다른 설치가 끝날 때까지 기다려 주세요", true);
  if ($("#disc-dialog").open) $("#disc-dialog").close();
  Object.assign(inst, { repo, names, group: null, suggested: null, step: "choose", result: null, error: null });
  renderInst();
  instDlg.returnValue = "";
  if (!instDlg.open) instDlg.showModal();
  try {
    const r = await api("/api/discover/suggest", { repo, names });
    inst.suggested = r.group;
  } catch { inst.suggested = "etc"; }
  if (inst.repo === repo && inst.step === "choose") { inst.group ??= inst.suggested; renderInst(); }
}

async function runInstall() {
  const { repo, names, group } = inst;
  disc.busy = repo;
  inst.step = "installing";
  renderInst();
  renderDiscover();
  try {
    const r = await api("/api/discover/install", { repo, names, group });
    disc.data = r.status;
    disc.sig = "";
    inst.result = r.result;
    inst.step = r.result.done.length ? "done" : "error";
    if (!r.result.done.length) {
      const f = r.result.failed[0];
      inst.error = `${f?.error || "알 수 없는 오류"}${f?.manual ? `\n터미널에서 직접: ${f.manual}` : ""}`;
    }
  } catch (e) {
    inst.step = "error";
    inst.error = e.message;
  } finally {
    disc.busy = null;
    renderDiscover();
    if (inst.repo === repo) {
      renderInst();
      if (!instDlg.open && !document.querySelector("dialog[open]")) instDlg.showModal(); // 닫았어도 결과는 보여줌
    }
    typeof refresh === "function" && refresh();
  }
}

function renderInst() {
  const it = findItem(inst.repo);
  const [owner, name] = (inst.repo || "/").split("/");
  $("#inst-emoji").textContent = it?.icon || (it?.kind === "plugin" ? "🧩" : "📘");
  $("#inst-title").textContent = { choose: "어디에 넣을까요?", installing: "설치 중…", done: "✓ 설치 완료", error: "설치하지 못했어요" }[inst.step];
  $("#inst-orig").textContent = `${name} · ${owner}`;
  const body = $("#inst-body"), act = $("#inst-actions");
  const chips = (arr) => arr.slice(0, 8).map((n) => `<span class="chip">${esc(n)}</span>`).join("") + (arr.length > 8 ? `<span class="chip">외 ${arr.length - 8}개</span>` : "");

  if (inst.step === "choose") {
    const pick = inst.group || inst.suggested;
    body.innerHTML = `
      <p class="inst-what">설치할 것 ${chips(inst.names)}</p>
      <p class="dialog-sub">${inst.suggested ? `이름과 설명을 보고 <b>${groupOf(inst.suggested).icon} ${esc(groupOf(inst.suggested).name)}</b>을(를) 추천해요. 다른 곳에 넣으려면 골라 주세요.` : `<span class="spin" aria-hidden="true"></span> 알맞은 그룹을 찾는 중…`}</p>
      <div class="group-list" role="radiogroup" aria-label="넣을 그룹">${groupsList().map((g) => `
        <button type="button" role="radio" aria-checked="${g.id === pick}" data-group="${esc(g.id)}">
          <span aria-hidden="true">${g.icon}</span> ${esc(g.name)}${g.id === inst.suggested ? ` <span class="rec">추천</span>` : ""}</button>`).join("")}
      </div>
      <p class="dialog-sub small">설치한 뒤에는 꺼진 상태로 이 그룹에 들어가요. 끝나면 <b>🔌 켜기</b>로 바로 켤 수 있어요.</p>`;
    const g = groupOf(pick);
    act.innerHTML = `<button class="btn ghost" value="cancel">취소</button>
      <button type="button" class="btn primary" data-inst="go" ${pick ? "" : "disabled"}>${pick ? `${g.icon} ${esc(g.name)}에 설치` : "설치"}</button>`;
  } else if (inst.step === "installing") {
    const g = groupOf(inst.group);
    body.innerHTML = `
      <div class="inst-progress"><span class="spin big" aria-hidden="true"></span>
        <div><b>${esc(name)}</b> 설치 중…<br><small>${g.icon} ${esc(g.name)}에 넣을게요 · 플러그인은 1분 정도 걸릴 수 있어요</small></div></div>
      <p class="inst-what">${chips(inst.names)}</p>
      <p class="dialog-sub small">창을 닫아도 설치는 계속되고, 끝나면 결과를 다시 보여드려요.</p>`;
    act.innerHTML = `<button class="btn ghost" value="cancel">닫기</button>`;
  } else if (inst.step === "done") {
    const r = inst.result;
    const items = r.installed || [];
    const g = groupOf(inst.group);
    body.innerHTML = `
      <p class="dialog-sub"><b>${g.icon} ${esc(g.name)}</b> 그룹에 넣었어요. 켜면 Claude Code에서 쓸 수 있어요.</p>
      <ul class="inst-list">${items.map((x) => `
        <li><span class="nl-emoji" aria-hidden="true">${esc(x.icon)}</span><b>${esc(x.name)}</b>
          <button type="button" class="plug ${x.enabled ? "on" : ""}" data-plug="${esc(x.id)}" aria-pressed="${x.enabled}">${x.enabled ? "✓ 켜짐" : "🔌 켜기"}</button></li>`).join("")}
      </ul>
      ${!items.length ? `<p class="dialog-sub">설치는 됐어요. ‘내 스킬’ 탭에서 켜 주세요.</p>` : ""}
      ${r.failed?.length ? `<p class="inst-fail">⚠ ${r.failed.length}개는 설치하지 못했어요: ${r.failed.map((f) => `${esc(f.name)} — ${esc(f.error)}`).join(", ")}</p>` : ""}
      ${r.warn ? `<p class="inst-fail">⚠ ${esc(r.warn)}</p>` : ""}
      <p class="dialog-sub small">켠 뒤 <b>Claude Code를 새로 열면</b> 적용돼요.</p>`;
    const off = items.filter((x) => !x.enabled).length;
    act.innerHTML = `<button type="button" class="btn ghost" data-inst="mine">내 스킬에서 보기</button>
      <button class="btn ghost" value="cancel">닫기</button>
      ${off ? `<button type="button" class="btn primary" data-inst="plug-all">🔌 ${items.length > 1 ? `모두 켜기 (${off})` : "켜기"}</button>` : ""}`;
  } else {
    body.innerHTML = `<p class="inst-fail" style="white-space:pre-wrap">${esc(inst.error || "알 수 없는 오류")}</p>`;
    act.innerHTML = `<button class="btn ghost" value="cancel">닫기</button><button type="button" class="btn primary" data-inst="retry">다시 시도</button>`;
  }
}

async function plug(ids) {
  try {
    let s;
    for (const id of ids) s = await api("/api/toggle", { id, enabled: true });
    if (s && typeof setState === "function") setState(s);
    const on = new Set((s?.items || []).filter((i) => i.enabled).map((i) => i.id));
    for (const x of inst.result?.installed || []) if (ids.includes(x.id)) x.enabled = on.has(x.id);
    renderInst();
    toast(`🔌 ${ids.length > 1 ? `${ids.length}개를` : "1개를"} 켰어요 — Claude Code를 새로 열면 적용돼요`);
  } catch (e) { toast(e.message, true); }
}

instDlg.addEventListener("click", (e) => {
  const g = e.target.closest("[data-group]");
  if (g && inst.step === "choose") { inst.group = g.dataset.group; return renderInst(); }
  const p = e.target.closest("[data-plug]");
  if (p && !p.classList.contains("on")) return plug([p.dataset.plug]);
  const a = e.target.closest("[data-inst]")?.dataset.inst;
  if (a === "go" && (inst.group || inst.suggested)) { inst.group ||= inst.suggested; runInstall(); }
  else if (a === "retry") { inst.step = "choose"; renderInst(); }
  else if (a === "plug-all") plug(inst.result.installed.filter((x) => !x.enabled).map((x) => x.id));
  else if (a === "mine") { instDlg.close(); showTab("mine"); }
});

// ── GitHub 검색 ──
$("#disc-search").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#disc-q").value.trim();
  if (!q) return;
  try {
    disc.data = await api("/api/discover/search", { q });
    disc.sig = "";
    renderDiscover();
  } catch (err) { toast(err.message, true); }
});
$(".d-title").addEventListener("click", async (e) => {
  if (!e.target.closest("#disc-clear")) return;
  $("#disc-q").value = "";
  try { disc.data = await api("/api/discover/search/clear", {}); disc.sig = ""; renderDiscover(); } catch (err) { toast(err.message, true); }
});

// ── 상세 ──
async function openDisc(repo, focusItems = false) {
  disc.repo = repo;
  disc.detail = null;
  disc.sel.clear();
  const it = findItem(repo);
  // 기본 선택: 하나뿐이거나 5개 이하면 안 깔린 것 전부
  if (it && it.items.length <= 5) it.items.filter((s) => !s.installed).forEach((s) => disc.sel.add(s.name));
  renderDisc();
  const dlg = $("#disc-dialog");
  dlg.returnValue = "";
  if (!dlg.open) dlg.showModal();
  if (focusItems) $("#disc-items")?.scrollIntoView({ block: "start" });
  await loadDetail();
}

async function loadDetail() {
  const repo = disc.repo;
  clearTimeout(disc.poll);
  try {
    const d = await api(`/api/discover/detail?repo=${encodeURIComponent(repo)}`);
    if (disc.repo !== repo) return;
    disc.detail = d;
    renderDisc();
    if (d.ko_pending && $("#disc-dialog").open) disc.poll = setTimeout(loadDetail, 4000);
  } catch (e) {
    if (disc.repo === repo) { disc.detail = { error: e.message }; renderDisc(); }
  }
}
$("#disc-dialog").addEventListener("close", () => { clearTimeout(disc.poll); disc.repo = null; });

function renderDisc() {
  const it = findItem(disc.repo);
  if (!it) return;
  const d = disc.detail;
  const [owner, name] = it.repo.split("/");
  $("#disc-emoji").textContent = it.icon || (it.kind === "plugin" ? "🧩" : "📘");
  $("#disc-title").textContent = name;
  $("#disc-orig").innerHTML = `${esc(owner)} · <a href="${esc(it.url)}" target="_blank" rel="noopener">GitHub에서 보기 ↗</a>`;
  const chip = (t, title = "") => `<span class="chip"${title ? ` title="${esc(title)}"` : ""}>${t}</span>`;
  $("#disc-chips").innerHTML = [
    it.search ? "" : chip(`#${it.rank}`),
    chip(`⭐ ${fmtN(it.stars)}`, `별 ${it.stars.toLocaleString()}개`),
    it.search ? "" : chip(`🔥 ${hotLabel(it)}`, it.hot_basis === "recent" ? "최근 며칠 동안 하루에 늘어난 별" : "만든 날부터 하루 평균 늘어난 별 (기록이 쌓이면 최근 기준으로 바뀜)"),
    chip(kindLabel(it)),
    it.language ? chip(esc(it.language)) : "",
    it.license && it.license !== "NOASSERTION" ? chip(`📄 ${esc(it.license)}`) : "",
    chip(`🕒 ${ago(it.pushed_at)} 업데이트`),
    chip(`🎂 ${esc(it.created_at.slice(0, 10))} 생성`),
  ].join("");

  const list = (arr) => `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  let html = "";
  const ko = d?.ko;
  if (ko) {
    html += `<h3>어떤 건가요?</h3><p>${esc(ko.summary)}</p>`;
    if (ko.features?.length) html += `<h3>주요 기능</h3>${list(ko.features)}`;
    if (ko.uses?.length) html += `<h3>이럴 때 쓰면 좋아요</h3>${list(ko.uses)}`;
    if (ko.how?.length) html += `<h3>설치 후 사용법</h3>${list(ko.how)}`;
    if (ko.notes?.length) html += `<h3>알아두면 좋아요</h3>${list(ko.notes)}`;
  } else {
    html += `<h3>어떤 건가요?</h3><p>${esc(it.desc_ko || it.desc || "설명 없음")}</p>`;
    if (!d) html += `<p class="dt-wait">자세한 설명을 불러오는 중…</p>`;
    else if (d.ko_pending) html += `<p class="dt-wait">README를 읽고 자세한 한국어 설명을 만드는 중이에요… (20초 정도, 이 창에 자동으로 나타나요)</p>`;
    else if (!disc.data.auto_ko) html += `<p class="dt-wait">자세한 한국어 설명은 Claude Code(claude 명령)가 있어야 만들 수 있어요. 아래 README 원문을 확인해 주세요.</p>`;
  }
  if (it.desc) html += `<h3>원문 소개</h3><p class="dt-raw">${esc(it.desc)}</p>`;
  if (it.topics?.length) html += `<p class="d-topics">${it.topics.slice(0, 12).map((t) => `<span>#${esc(t)}</span>`).join("")}</p>`;

  // 들어 있는 것 + 고르기
  const left = it.items.filter((s) => !s.installed);
  html += `<h3 id="disc-items">들어 있는 ${it.kind === "plugin" ? "플러그인" : "스킬"} ${it.items.length}개${left.length > 1 ? ` <button type="button" class="linkish" data-act="all">${left.every((s) => disc.sel.has(s.name)) ? "모두 해제" : "모두 선택"}</button>` : ""}</h3>`;
  html += `<ul class="d-items">${it.items.map((s) => {
    const desc = ko?.items?.[s.name] || s.desc;
    return `<li class="${s.installed ? "is-on" : ""}"><label>
      <input type="checkbox" data-name="${esc(s.name)}" ${s.installed ? "checked disabled" : disc.sel.has(s.name) ? "checked" : ""}>
      <span><b>${esc(s.name)}</b>${s.installed ? ` <span class="d-badge">설치됨</span>` : ""}${desc ? `<br><small>${esc(desc)}</small>` : ""}</span>
    </label></li>`;
  }).join("")}</ul>`;
  html += `<p class="d-how">${it.kind === "plugin"
    ? `설치하면 <code>claude plugin install 이름 --marketplace ${esc(it.repo)}</code>를 실행해요.`
    : `설치하면 저장소를 <code>~/Desktop/Skill/오픈소스/${esc(it.repo.split("/")[1])}</code>에 받고 <code>~/.claude/skills/</code>에 연결해요.`}
    설치한 항목은 ‘내 스킬’ 탭에서 켜고 끌 수 있어요. 저장소 코드가 내 컴퓨터에서 실행될 수 있으니 믿을 만한지 확인하고 설치하세요.</p>`;

  if (d?.readme) html += `<details class="d-readme"><summary>README 전체 보기 (원문)</summary><div class="md">${md(d.readme, d.branch_url)}</div></details>`;
  else if (d?.readme_error || d?.error) html += `<p class="dt-wait">README를 불러오지 못했어요: ${esc(d.readme_error || d.error)}</p>`;

  const body = $("#disc-body");
  const scroll = body.scrollTop;
  const openReadme = body.querySelector(".d-readme")?.open;
  body.innerHTML = html;
  body.scrollTop = scroll;
  if (openReadme) body.querySelector(".d-readme").open = true;

  const btn = $("#disc-install");
  const n = [...disc.sel].filter((x) => left.some((s) => s.name === x)).length;
  const busy = disc.busy === it.repo;
  btn.disabled = busy || !n;
  btn.textContent = busy ? "설치 중…" : !left.length ? "✓ 모두 설치됨" : n ? `${n}개 설치` : "설치할 항목을 고르세요";
}

$("#disc-body").addEventListener("change", (e) => {
  const c = e.target.closest("input[data-name]");
  if (!c) return;
  c.checked ? disc.sel.add(c.dataset.name) : disc.sel.delete(c.dataset.name);
  renderDisc();
});
$("#disc-body").addEventListener("click", (e) => {
  if (!e.target.closest("[data-act=all]")) return;
  const it = findItem(disc.repo);
  const left = it.items.filter((s) => !s.installed);
  const all = left.every((s) => disc.sel.has(s.name));
  left.forEach((s) => (all ? disc.sel.delete(s.name) : disc.sel.add(s.name)));
  renderDisc();
});
$("#disc-install").addEventListener("click", () => {
  const it = findItem(disc.repo);
  const names = [...disc.sel].filter((x) => it.items.some((s) => s.name === x && !s.installed));
  if (names.length) install(it.repo, names);
});

// ── 아주 작은 마크다운 → HTML (모든 글자는 먼저 escape, 링크는 http(s)만) ──
function md(src, base) {
  const out = [];
  const lines = src.replace(/\r/g, "").replace(/<!--[\s\S]*?-->/g, "").split("\n");
  const url = (u) => {
    u = u.trim().split(/\s+/)[0].replace(/^<|>$/g, "");
    if (/^https?:\/\//i.test(u)) return u;
    if (/^[a-z]+:/i.test(u) || u.startsWith("//")) return null;
    if (u.startsWith("#")) return null;
    return base + u.replace(/^\.?\//, "");
  };
  const inline = (t) => {
    const codes = [];
    t = t.replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
    t = t.replace(/<[^>]+>/g, ""); // README 속 HTML 태그는 버림
    t = esc(t);
    t = t.replace(/!\[([^\]]*)\]\(([^)]*)\)/g, "");                     // 이미지 제외
    t = t.replace(/\[([^\]]+)\]\(([^)]*)\)/g, (m, txt, u) => {
      const h = url(u.replace(/&amp;/g, "&"));
      return h ? `<a href="${esc(h)}" target="_blank" rel="noopener">${txt}</a>` : txt;
    });
    t = t.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|\W)\*([^*\s][^*]*)\*(?=\W|$)/g, "$1<i>$2</i>");
    return t.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${esc(codes[i])}</code>`);
  };
  let i = 0, para = [], listT = null;
  const flush = () => { if (para.length) { const t = inline(para.join(" ")).trim(); if (t) out.push(`<p>${t}</p>`); para = []; } };
  const closeList = () => { if (listT) { out.push(`</${listT}>`); listT = null; } };
  while (i < lines.length) {
    const ln = lines[i];
    let m;
    if ((m = ln.match(/^\s*(```|~~~)/))) {
      flush(); closeList();
      const code = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(m[1])) code.push(lines[i++]);
      out.push(`<pre><code>${esc(code.join("\n"))}</code></pre>`);
      i++; continue;
    }
    if ((m = ln.match(/^(#{1,6})\s+(.*?)#*\s*$/))) {
      flush(); closeList();
      const lv = Math.min(6, m[1].length + 2);
      const t = inline(m[2]).trim();
      if (t) out.push(`<h${lv}>${t}</h${lv}>`);
    } else if (/^\s*\|.*\|\s*$/.test(ln)) {
      flush(); closeList();
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
      const body = rows.filter((r) => !/^\s*\|[\s:|-]+\|\s*$/.test(r));
      out.push(`<div class="md-table"><table>${body.map((r, k) => `<tr>${cells(r).map((c) => (k ? `<td>${c}</td>` : `<th>${c}</th>`)).join("")}</tr>`).join("")}</table></div>`);
      continue;
    } else if ((m = ln.match(/^\s*([-*+]|\d+[.)])\s+(.*)/))) {
      flush();
      const t = /\d/.test(m[1]) ? "ol" : "ul";
      if (listT !== t) { closeList(); out.push(`<${t}>`); listT = t; }
      out.push(`<li>${inline(m[2].replace(/^\[[ xX]\]\s*/, ""))}</li>`);
    } else if ((m = ln.match(/^\s*>\s?(.*)/))) {
      flush(); closeList();
      out.push(`<blockquote>${inline(m[1])}</blockquote>`);
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(ln)) {
      flush(); closeList(); out.push("<hr>");
    } else if (!ln.trim()) {
      flush(); closeList();
    } else {
      if (listT && /^\s{2,}/.test(ln)) { out[out.length - 1] = out[out.length - 1].replace(/<\/li>$/, ` ${inline(ln.trim())}</li>`); }
      else { closeList(); para.push(ln.trim()); }
    }
    i++;
  }
  flush(); closeList();
  return out.join("\n");
}

// 시작: 마지막에 보던 탭
try { if (localStorage.getItem("ss-tab") === "discover") showTab("discover"); } catch {}
