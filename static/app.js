// Skill Switch — 화면
const $ = (s, el = document) => el.querySelector(s);
const board = $("#board");
const ui = { q: "", filter: "all", state: null, lastJson: "", pending: new Set(), groupTarget: null };

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Skill-Switch": "1" },
    body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `오류 (${res.status})`);
  return data;
}

let toastTimer;
function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("error", isError);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.textContent = ""), isError ? 7000 : 3500);
}

function setState(s) {
  ui.state = s;
  ui.lastJson = JSON.stringify(s);
  render();
  if ($("#detail-dialog").open) renderDetail();
}

// ── 상세 보기 ──
function openDetail(id) {
  ui.detailId = id;
  renderDetail();
  const d = $("#detail-dialog");
  d.returnValue = "";
  if (!d.open) d.showModal();
}

function renderDetail() {
  const s = ui.state;
  const it = s.items.find((i) => i.id === ui.detailId);
  if (!it) return;
  const g = s.groups.find((x) => x.id === it.group) || s.groups.find((x) => x.id === "etc");
  const modes = s.presets.filter((p) => p.on.includes(it.id));
  $("#detail-emoji").textContent = it.icon;
  $("#detail-title").textContent = it.name;
  $("#detail-orig").textContent = it.original;
  const state = it.readonly ? `<span class="chip">🔒 보기 전용</span>`
    : `<span class="chip ${it.enabled ? "on" : ""}">${it.enabled ? "● 켜짐" : "○ 꺼짐"}</span>`;
  $("#detail-chips").innerHTML = state +
    `<span class="chip">${esc(s.kind_labels[it.kind] || it.kind)}</span>` +
    (g ? `<span class="chip">${g.icon} ${esc(g.name)}</span>` : "") +
    modes.map((p) => `<span class="chip">${p.icon} ${esc(p.name)}</span>`).join("");

  const d = it.detail;
  const list = (arr) => `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  let html = `<h3>한 줄 요약</h3><p>${esc(it.desc || "설명 없음")}</p>`;
  if (d) {
    html += `<h3>어떤 건가요?</h3><p>${esc(d.summary)}</p>`;
    if (d.uses?.length) html += `<h3>이럴 때 켜두면 좋아요</h3>${list(d.uses)}`;
    if (d.notes?.length) html += `<h3>알아두면 좋아요</h3>${list(d.notes)}`;
  } else if (it.detail_pending) {
    html += `<h3>어떤 건가요?</h3><p class="dt-wait">자세한 한국어 설명을 만드는 중이에요… 잠시 후 이 창에 자동으로 나타나요.</p>`;
  } else {
    html += `<h3>어떤 건가요?</h3><p class="dt-wait">${s.auto_ko
      ? "자세한 설명을 아직 만들지 못했어요. 잠시 뒤 다시 시도해요."
      : "자세한 설명을 만들려면 Claude Code(claude 명령)가 설치되어 있어야 해요."}</p>`;
  }
  if (it.raw_desc) html += `<details><summary>원문 설명 보기</summary><p class="dt-raw">${esc(it.raw_desc)}</p></details>`;
  $("#detail-body").innerHTML = html;
}

// ── 렌더 ──
function matches(it) {
  if (ui.filter === "on" && !it.enabled) return false;
  if (ui.filter === "off" && it.enabled) return false;
  if (!ui.q) return true;
  const hay = `${it.name} ${it.original} ${it.desc} ${it.raw_desc || ""}`.toLowerCase();
  return ui.q.toLowerCase().split(/\s+/).every((w) => hay.includes(w));
}

function render() {
  const s = ui.state;
  if (!s) return;
  $("#count-on").textContent = s.counts.on;
  $("#count-total").textContent = s.counts.total;
  const undo = $("#undo");
  undo.hidden = !s.undo;
  undo.textContent = s.undo ? `되돌리기 · ${s.undo}` : "되돌리기";

  renderPresets(s.presets);
  const nb = $("#new-btn");
  nb.hidden = !s.new_count;
  nb.textContent = `🆕 새 항목 ${s.new_count}개 정리하기`;
  autoOpenNew(s);

  const focusedId = document.activeElement?.closest?.("[data-id]")?.dataset.id;
  const focusedCls = document.activeElement?.classList?.contains("more") ? ".more" : ".switch";

  const frag = document.createDocumentFragment();
  let shown = 0;
  const known = new Set(s.groups.map((g) => g.id));
  for (const g of s.groups) {
    const items = s.items.filter((it) => (known.has(it.group) ? it.group : "etc") === g.id);
    // 켜고 끌 수 있는 것 먼저, 보기 전용은 뒤로
    const visible = items.filter(matches).sort((a, b) => a.readonly - b.readonly);
    if (!visible.length) continue;
    shown += visible.length;
    const sec = document.createElement("section");
    sec.className = "group";
    sec.setAttribute("aria-labelledby", `g-${g.id}`);
    const on = items.filter((i) => i.enabled && !i.readonly).length;
    const tog = items.filter((i) => !i.readonly).length;
    sec.innerHTML = `<h2 class="group-head" id="g-${g.id}"><span class="tag"><span aria-hidden="true">${g.icon}</span>${esc(g.name)}</span><span class="rule"></span>${tog ? `<span class="n">${on}/${tog} 켜짐</span>` : ""}</h2>`;
    const grid = document.createElement("div");
    grid.className = "grid";
    for (const it of visible) grid.append(card(it, g));
    sec.append(grid);
    frag.append(sec);
  }
  board.replaceChildren(frag);
  board.setAttribute("aria-busy", "false");
  if (!shown) board.innerHTML = `<p class="empty">조건에 맞는 항목이 없어요</p>`;

  if (focusedId) board.querySelector(`[data-id="${CSS.escape(focusedId)}"] ${focusedCls}`)?.focus();
}

function esc(str) {
  return String(str ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function card(it, g) {
  const el = $("#card-tpl").content.firstElementChild.cloneNode(true);
  el.dataset.id = it.id;
  el.style.setProperty("--h", g.hue);
  if (g.id === "etc") el.dataset.neutral = "";
  el.classList.toggle("off", !it.enabled);
  el.classList.toggle("ro", it.readonly);
  el.classList.toggle("pending", ui.pending.has(it.id));
  $(".emoji", el).textContent = it.icon;
  $(".name", el).textContent = it.name;
  $(".orig", el).textContent = it.original;
  $(".orig", el).title = it.original;
  $(".desc", el).textContent = it.desc || "설명 없음";
  if (!it.desc && it.raw_desc) $(".desc", el).title = it.raw_desc;
  $(".kind", el).textContent = ui.state.kind_labels[it.kind] || it.kind;
  $(".more", el).setAttribute("aria-label", `${it.name} 그룹 바꾸기`);
  $(".detail-btn", el).setAttribute("aria-label", `${it.name} 자세히 보기`);

  const ctrl = $(".ctrl", el);
  if (it.readonly) {
    ctrl.innerHTML = `<span class="locked" title="claude.ai에 연결됨 — 켜고 끄기는 claude.ai 설정에서 해요"><span aria-hidden="true">🔒</span><span class="visually-hidden">연결됨</span><a href="${esc(ui.state.cloud_settings_url)}" target="_blank" rel="noopener" aria-label="${esc(it.name)} claude.ai 설정 열기">설정 ↗</a></span>`;
  } else {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "switch";
    b.setAttribute("role", "switch");
    b.setAttribute("aria-checked", String(it.enabled));
    b.setAttribute("aria-label", `${it.name} ${it.enabled ? "켜짐" : "꺼짐"}`);
    b.disabled = ui.pending.has(it.id);
    b.innerHTML = `<span class="state" aria-hidden="true">${it.enabled ? "켜짐" : "꺼짐"}</span><span class="track" aria-hidden="true"><span class="thumb"></span></span>`;
    ctrl.append(b);
  }
  if (it.new) {
    const n = document.createElement("span");
    n.className = "badge-new";
    n.textContent = "NEW";
    $(".kind", el).after(n);
  }
  if (it.broken) {
    const w = document.createElement("span");
    w.className = "broken";
    w.textContent = "⚠ 원본 폴더 없음";
    $(".kind", el).after(w);
  }
  return el;
}

function renderPresets(presets) {
  const box = $("#presets");
  const sig = JSON.stringify(presets);
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.innerHTML = `<span class="presets-label">한 번에 바꾸기</span>` +
    presets.map((p) => `<button type="button" class="preset" data-preset="${esc(p.id)}"><span aria-hidden="true">${p.icon}</span> ${esc(p.name)}</button>`).join("");
}

// ── 동작 ──
async function toggle(id) {
  const it = ui.state.items.find((i) => i.id === id);
  if (!it || it.readonly || ui.pending.has(id)) return;
  const next = !it.enabled;
  it.enabled = next; // 바로 반영
  ui.pending.add(id);
  render();
  try {
    const s = await api("/api/toggle", { id, enabled: next });
    ui.pending.delete(id);
    setState(s);
    toast(`${it.name} ${next ? "켰어요" : "껐어요"}`);
  } catch (e) {
    ui.pending.delete(id);
    it.enabled = !next;
    render();
    toast(e.message, true);
  }
}

async function openPreset(pid) {
  try {
    const { preset, plan } = await api("/api/preset/plan", { id: pid });
    const dlg = $("#preset-dialog");
    $("#preset-title").textContent = `${preset.icon} ${preset.name}`;
    const ons = plan.filter((p) => p.enabled), offs = plan.filter((p) => !p.enabled);
    $("#preset-sub").textContent = plan.length
      ? `켜기 ${ons.length}개 · 끄기 ${offs.length}개 — 나머지는 그대로`
      : "이미 이 모드 상태예요";
    const li = (arr) => arr.map((p) => `<li><span aria-hidden="true">${p.icon}</span> ${esc(p.name)}</li>`).join("");
    const members = ui.state.items.filter((i) => preset.on.includes(i.id));
    $("#preset-plan").innerHTML =
      (ons.length ? `<div class="to-on"><h3>켜질 것</h3><ul>${li(ons)}</ul></div>` : "") +
      (offs.length ? `<div class="to-off"><h3>꺼질 것</h3><ul>${li(offs)}</ul></div>` : "") +
      `<details class="members"><summary>이 모드에 들어 있는 것 ${members.length}개</summary><ul>${li(members)}</ul></details>`;
    $("#preset-apply").hidden = !plan.length;
    dlg.dataset.preset = pid;
    dlg.returnValue = "";
    dlg.showModal();
  } catch (e) { toast(e.message, true); }
}

$("#preset-dialog").addEventListener("close", async (ev) => {
  const dlg = ev.target;
  if (dlg.returnValue !== "apply") return;
  try {
    setState(await api("/api/preset/apply", { id: dlg.dataset.preset }));
    toast("모드를 적용했어요");
  } catch (e) { toast(e.message, true); }
});

function openGroup(id) {
  const it = ui.state.items.find((i) => i.id === id);
  if (!it) return;
  ui.groupTarget = id;
  $("#group-sub").textContent = `${it.icon} ${it.name}을(를) 어느 그룹에 둘까요?`;
  $("#group-list").innerHTML = ui.state.groups.map((g) =>
    `<button type="button" role="radio" aria-checked="${g.id === it.group}" data-group="${esc(g.id)}"><span aria-hidden="true">${g.icon}</span> ${esc(g.name)}</button>`).join("");
  const dlg = $("#group-dialog");
  dlg.returnValue = "";
  dlg.showModal();
}

async function setGroup(group) {
  try {
    setState(await api("/api/group", { id: ui.groupTarget, group }));
    toast("그룹을 바꿨어요");
  } catch (e) { toast(e.message, true); }
}

$("#group-list").addEventListener("click", (e) => {
  const b = e.target.closest("[data-group]");
  if (!b) return;
  $("#group-dialog").close();
  setGroup(b.dataset.group);
});
$("#group-dialog").addEventListener("close", (e) => { if (e.target.returnValue === "reset") setGroup(null); });

board.addEventListener("click", (e) => {
  const sw = e.target.closest(".switch");
  if (sw) return toggle(sw.closest("[data-id]").dataset.id);
  const det = e.target.closest(".detail-btn");
  if (det) return openDetail(det.closest("[data-id]").dataset.id);
  const more = e.target.closest(".more");
  if (more) return openGroup(more.closest("[data-id]").dataset.id);
});
// 카드 우클릭 / 길게 누르기 → 그룹 바꾸기
board.addEventListener("contextmenu", (e) => {
  const c = e.target.closest(".card");
  if (!c) return;
  e.preventDefault();
  openGroup(c.dataset.id);
});
let pressTimer;
board.addEventListener("pointerdown", (e) => {
  const c = e.target.closest(".card");
  if (!c || e.target.closest("button, a") || e.pointerType === "mouse") return;
  pressTimer = setTimeout(() => openGroup(c.dataset.id), 550);
});
["pointerup", "pointerleave", "pointercancel"].forEach((t) => board.addEventListener(t, () => clearTimeout(pressTimer)));

$("#presets").addEventListener("click", (e) => {
  const b = e.target.closest("[data-preset]");
  if (b) openPreset(b.dataset.preset);
});

$("#undo").addEventListener("click", async () => {
  try {
    setState(await api("/api/undo", {}));
    toast("되돌렸어요");
  } catch (e) { toast(e.message, true); }
});

$("#q").addEventListener("input", (e) => { ui.q = e.target.value.trim(); render(); });
document.querySelector(".seg").addEventListener("click", (e) => {
  const b = e.target.closest("[data-filter]");
  if (!b) return;
  ui.filter = b.dataset.filter;
  document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  render();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement?.tagName !== "INPUT") { e.preventDefault(); $("#q").focus(); }
  if ((e.metaKey || e.ctrlKey) && e.key === "z" && document.activeElement?.tagName !== "INPUT" && ui.state?.undo) {
    e.preventDefault(); $("#undo").click();
  }
});

// ── 새 항목 정리 (앱 밖에서 설치한 것도: 그룹 추천 → 고르고 확인) ──
const newSeen = new Set(); // 이번에 이미 물어본 항목 — '나중에'를 누르면 같은 항목으로 다시 띄우지 않음
function autoOpenNew(s) {
  const fresh = s.items.filter((i) => i.new && !newSeen.has(i.id));
  if (!fresh.length || document.querySelector("dialog[open]") || document.hidden) return;
  openNew();
}
function openNew() {
  const s = ui.state;
  const presetOf = Object.fromEntries(s.presets.map((p) => [p.id, p]));
  const items = s.items.filter((i) => i.new);
  items.forEach((i) => newSeen.add(i.id));
  $("#new-list").innerHTML = items.map((it) => {
    const modes = [...it.presets, ...(it.suggested_presets || [])].map((pid) => presetOf[pid]).filter(Boolean);
    const opts = s.groups.map((g) => `<option value="${esc(g.id)}" ${g.id === it.group ? "selected" : ""}>${g.icon} ${esc(g.name)}${g.id === it.group ? " (추천)" : ""}</option>`).join("");
    return `<li><span class="nl-emoji" aria-hidden="true">${it.icon}</span>
      <div class="nl-body"><b>${esc(it.name)}</b> <span class="nl-kind">${esc(s.kind_labels[it.kind] || it.kind)}</span>
      ${it.desc ? `<div class="nl-desc">${esc(it.desc)}</div>` : ""}
      <div class="nl-place"><label>그룹 <select class="nl-group" data-id="${esc(it.id)}" aria-label="${esc(it.name)} 넣을 그룹">${opts}</select></label>
      ${modes.length ? `모드 ${modes.map((p) => `<span class="chip">${p.icon} ${esc(p.name)}</span>`).join("")}` : ""}</div></div></li>`;
  }).join("");
  const d = $("#new-dialog");
  d.returnValue = "";
  if (!d.open) d.showModal();
}
$("#new-btn").addEventListener("click", openNew);
$("#new-dialog").addEventListener("close", async (e) => {
  if (e.target.returnValue !== "adopt") return;
  const groups = Object.fromEntries([...document.querySelectorAll("#new-list .nl-group")].map((x) => [x.dataset.id, x.value]));
  try {
    setState(await api("/api/new/adopt", { ids: Object.keys(groups), groups }));
    toast("고른 그룹에 넣었어요");
  } catch (err) { toast(err.message, true); }
});

// ── 업데이트 ──
let loadedVersion = null;
let updateInfo = null;
async function checkUpdate(force = false) {
  try {
    updateInfo = await api(`/api/update${force ? "?force=1" : ""}`);
  } catch { return; }
  const b = $("#update-btn");
  b.hidden = !updateInfo.available;
  if (updateInfo.available) b.textContent = `⬆ 업데이트 v${updateInfo.latest}`;
  if (force && !updateInfo.available) toast(updateInfo.error || `최신 버전이에요 (v${updateInfo.current})`, !!updateInfo.error);
}
$("#update-btn").addEventListener("click", () => {
  if (!updateInfo?.available) return;
  $("#update-sub").textContent = `v${updateInfo.current} → v${updateInfo.latest}`;
  $("#update-notes").textContent = updateInfo.notes || "";
  const d = $("#update-dialog");
  d.returnValue = "";
  d.showModal();
});
$("#update-dialog").addEventListener("close", async (e) => {
  if (e.target.returnValue !== "apply") return;
  const b = $("#update-btn");
  b.disabled = true;
  b.textContent = "업데이트 중…";
  try {
    const r = await api("/api/update/apply", {});
    toast(`v${r.version} 설치 완료 — 다시 시작하는 중…`);
    restarting = true;
  } catch (err) {
    b.disabled = false;
    b.textContent = `⬆ 업데이트 v${updateInfo.latest}`;
    toast(err.message, true);
  }
});
// 버전 글자를 누르면 바로 확인
$("#version").addEventListener("click", () => checkUpdate(true));
$("#version").title = "눌러서 업데이트 확인";

// ── 새로고침(새 스킬 자동 감지) ──
let offline = false;
let restarting = false;
async function refresh() {
  if (ui.pending.size || document.querySelector("dialog[open]:not(#detail-dialog)")) return;
  try {
    const s = await api("/api/state");
    if (loadedVersion && s.version !== loadedVersion) return location.reload(); // 업데이트 후 새 화면으로
    loadedVersion ??= s.version;
    $("#version").textContent = `v${s.version}`;
    if (offline) { offline = false; if (!restarting) toast("다시 연결됐어요"); }
    const j = JSON.stringify(s);
    if (j !== ui.lastJson) setState(s);
  } catch {
    if (!offline && !restarting) { offline = true; toast("앱 서버가 꺼졌어요 — Skill Switch를 다시 실행해 주세요", true); }
    offline = true;
  }
}
refresh();
setInterval(() => refresh(), restarting ? 1000 : 4000);
checkUpdate();
setInterval(() => checkUpdate(), 60 * 60 * 1000); // 1시간마다
