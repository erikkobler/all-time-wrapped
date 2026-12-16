"use strict";
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x) => Number(x).toLocaleString("en-US", { maximumFractionDigits: 0 });

let S = null;            // last /api/state
let A = null;            // last analysis
let lastJob = { status: "idle", name: "" };
let discoveryKey = "";
let pendingPlaylist = false;
let songSel = null, artistSel = null;
let pollTimer = null;
let plNameSet = false;

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

// ------------------------------------------------------------------- state
async function refresh() {
  try { S = await api("/api/state"); } catch (e) { return; }
  render();
  const running = S.job.status === "running";
  if (lastJob.status === "running" && !running) onJobFinished(S.job);
  lastJob = { status: S.job.status, name: S.job.name };
  clearTimeout(pollTimer);
  pollTimer = setTimeout(refresh, running ? 1000 : 5000);
}

function onJobFinished(job) {
  if (job.status === "error") { pendingPlaylist = false; return; }
  if (job.name === "scrape") loadAnalysis("likert");
  if (job.name === "login" && pendingPlaylist) { pendingPlaylist = false; startPlaylist(false); }
  if (job.name === "playlist" && S.playlist_conflict) {
    const c = S.playlist_conflict;
    const ok = confirm(`You already have ${c.count > 1 ? c.count + " playlists" : "a playlist"} called “${c.name}” on Spotify.\n\n` +
      `Overwrite? The old playlist is deleted and a new one is created (Spotify keeps deleted playlists restorable for 90 days in your account settings).\n\n` +
      `Cancel to keep it and choose another name.`);
    if (ok) startPlaylist(true);
    else { $("#pl-name-input").focus(); $("#pl-name-input").select(); }
  }
}

function render() {
  // profile
  const sel = $("#profile-select");
  sel.innerHTML = S.profiles.map((p) => `<option ${p === S.profile ? "selected" : ""}>${esc(p)}</option>`).join("");
  $("#data-path").textContent = S.data_path;
  // spotify
  const sp = S.spotify, running = S.job.status === "running";
  $("#spotify-status").textContent = sp.logged_in ? `Signed in${sp.display_name ? " as " + sp.display_name : ""}` : sp.open ? "Browser window open — waiting for sign-in" : "Not signed in";
  $("#spotify-status").className = "status " + (sp.logged_in ? "ok" : "");
  $("#btn-login").disabled = running || sp.logged_in;
  $("#btn-discover").disabled = running || !sp.logged_in;
  $("#btn-logout").disabled = running || !sp.open;
  $("#btn-scrape").disabled = running || !sp.logged_in;
  $("#btn-playlist").disabled = running || !S.stored.length;
  // job bar
  const jb = $("#jobbar"), j = S.job;
  if (j.status === "idle") jb.classList.add("hidden");
  else {
    jb.classList.remove("hidden");
    jb.classList.toggle("error", j.status === "error");
    $("#job-msg").textContent = j.status === "error" ? `Error (${j.name}): ${j.error}` : j.message;
    const pct = j.status === "done" ? 100 : j.total ? (100 * j.done) / j.total : 5;
    $("#job-fill").style.width = pct + "%";
  }
  // stored data
  $("#stored-table tbody").innerHTML = S.stored.length
    ? S.stored.map((p) => `<tr><td>${p.year}</td><td>${esc(p.title)}</td><td class="num">${p.scraped_count}${p.expected_count && p.expected_count !== p.scraped_count ? ` <span class="status err">(Spotify: ${p.expected_count})</span>` : ""}</td><td>${esc((p.scraped_at || "").replace("T", " "))}</td></tr>`).join("")
    : `<tr><td colspan="4" class="muted">Nothing stored for this profile yet.</td></tr>`;
  renderDiscovery();
  renderShare();
  // playlist section
  if (!plNameSet) { $("#pl-name-input").value = S.playlist_name; plNameSet = true; }
  if (S.last_playlist) {
    const l = S.last_playlist;
    $("#pl-result").innerHTML = `✅ <a href="${esc(l.url)}" target="_blank">“${esc(l.name)}”</a> has ${l.added} songs` +
      (l.failed ? `, ${l.failed} could not be added` : "") +
      (l.private === null ? ` · <span class="status err">please check that it is private</span>` : " · private") +
      (l.cover ? "" : ` · <span class="status err">the picture could not be set</span>`) +
      (l.replaced ? ` · replaced the old playlist` : "") + ". Spotify is signed out.";
  }
  if (!document.querySelector("#questions .taste")) renderTaste(S.likert);
}

// --------------------------------------------------------------- discovery
function renderDiscovery() {
  const key = JSON.stringify(S.discovery);
  if (key === discoveryKey) return;
  discoveryKey = key;
  $("#discovery").classList.toggle("hidden", !S.discovery.length);
  $("#disc-table tbody").innerHTML = S.discovery.map((d) => discRow(d)).join("");
}

function discRow(d) {
  const link = d.playlist_id ? `https://open.spotify.com/playlist/${d.playlist_id}` : "";
  return `<tr data-year="${d.year}">
    <td><input type="checkbox" ${d.playlist_id ? "checked" : ""}></td>
    <td>${d.year}</td>
    <td>${d.playlist_id ? esc(d.title || "?") + (d.verified ? "" : ' <span class="status err">(check!)</span>') : '<span class="status err">not found — paste a link</span>'}</td>
    <td class="num">${d.expected ?? ""}</td>
    <td>${esc(d.by)}${d.reason ? ` <span class="muted" title="${esc(d.reason)}">ⓘ</span>` : ""}</td>
    <td><input class="disc-link" value="${esc(link)}" size="48"> ${link ? `<a href="${link}" target="_blank">open</a>` : ""}</td></tr>`;
}

// ------------------------------------------------------------------ sharing
function askConsent(c) {
  // resolves true (share), false (read without sharing) or null (cancel)
  return new Promise((resolve) => {
    $("#consent-title").textContent = c.title;
    $("#consent-intro").textContent = c.intro;
    $("#consent-points").innerHTML = c.points.map((p) => `<li>${esc(p)}</li>`).join("");
    $("#consent-accept").textContent = c.accept;
    $("#consent-decline").textContent = c.decline;
    const modal = $("#consent-modal");
    modal.classList.remove("hidden");
    const done = (v) => { modal.classList.add("hidden"); ["#consent-accept", "#consent-decline", "#consent-cancel"].forEach((id) => { $(id).onclick = null; }); resolve(v); };
    $("#consent-accept").onclick = () => done(true);
    $("#consent-decline").onclick = () => done(false);
    $("#consent-cancel").onclick = () => done(null);
  });
}

function renderShare() {
  const sh = S.sharing, box = $("#share-status");
  box.classList.toggle("hidden", !sh.configured);
  if (!sh.configured) return;
  const date = (t) => (t || "").slice(0, 10);
  if (sh.active) {
    box.innerHTML = `<b>Shared with the project</b> since ${esc(date(sh.consented_at))}` +
      (sh.uploaded.length ? ` · years shared: ${sh.uploaded.join(", ")}` : "") +
      (sh.pending.length ? ` · <span class="status err">waiting to be sent: ${sh.pending.join(", ")}</span>` : "") +
      ` <button id="btn-withdraw" class="small secondary">Withdraw and delete my shared data</button>` +
      `<div class="muted">Your random ID (for questions to the project): <code>${esc(sh.participant_id)}</code></div>`;
  } else if (sh.withdrawn_at) {
    box.innerHTML = `You withdrew your consent on ${esc(date(sh.withdrawn_at))}; the data you had shared was deleted.`;
  } else {
    box.innerHTML = "You have not shared any data with the project. You are asked each time you read playlists.";
  }
}

// -------------------------------------------------------------------- taste
// Song score: one 2D field. x = time (older ... recent years), y = top songs (all songs ... top songs).
// Artist score: one 1D slider. Values run from -5 to +5 like the former questions.
const T = { x: 0.5556, y: 0, spread: 0 };
const DEFAULT_TASTE = { x: 0.5556, y: 0, spread: 0 }; // d = 0.9, p = 1.5, q = 0.5

// same mapping as params.py (uniform steps on each side of 0)
const between = (v, lo, mid, hi) => (v <= 0 ? mid + (mid - lo) * v / 5 : mid + (hi - mid) * v / 5);
const clamp5 = (v) => Math.max(-5, Math.min(5, Math.round(v * 10) / 10));

function renderTaste(likert) {
  T.x = likert.recency; T.y = likert.top_focus; T.spread = likert.spread;
  $("#questions").innerHTML = `
  <div class="taste">
    <div class="panel">
      <h3>Song score</h3>
      <p class="muted">Drag the point: which years and which songs define your all-time favourites?</p>
      <div class="field-wrap">
        <div class="axis-y top">top songs of each year count much more</div>
        <div class="field-row">
          <div class="axis-x left">older years count more</div>
          <div id="field" class="field" tabindex="0" aria-label="Song score: time weighting (left/right) and top-song weighting (up/down)">
            <div class="gl v"></div><div class="gl h"></div>
            <div id="dot" class="dot"></div>
          </div>
          <div class="axis-x right">recent years count more</div>
        </div>
        <div class="axis-y bottom">lower-ranked songs count as well</div>
      </div>
      <div id="song-values" class="values"></div>
    </div>
    <div class="panel">
      <h3>Artist score</h3>
      <p class="muted">Which artists define your taste?</p>
      <input id="spread" type="range" min="-5" max="5" step="0.1" value="${T.spread}">
      <div class="slider-ends"><span>one or two absolute favourite songs</span><span>consistently good songs</span></div>
      <div id="artist-values" class="values"></div>
      <p class="muted small-note">Only affects the artist ranking, not the songs.</p>
    </div>
  </div>
  <div class="row"><button id="taste-reset" class="small secondary">Reset to default</button></div>`;
  bindTaste();
  drawTaste();
}

function drawTaste() {
  const dot = $("#dot");
  if (!dot) return;
  dot.style.left = ((T.x + 5) / 10) * 100 + "%";
  dot.style.top = ((5 - T.y) / 10) * 100 + "%";
  const d = between(T.x, 1.9, 1.0, 0.1), p = between(T.y, 1.0, 1.5, 3.0), q = between(T.spread, 0.0, 0.5, 1.5);
  $("#song-values").innerHTML = `time ${T.x >= 0 ? "+" : ""}${T.x.toFixed(2).replace(/0$/, "")} → decay <b>d = ${d.toFixed(3)}</b> · top ${T.y >= 0 ? "+" : ""}${T.y.toFixed(1)} → rank exponent <b>p = ${p.toFixed(2)}</b>`;
  $("#artist-values").innerHTML = `${T.spread >= 0 ? "+" : ""}${T.spread.toFixed(1)} → artist exponent <b>q = ${q.toFixed(2)}</b> <span class="muted">(artists also use d)</span>`;
}

let tasteTimer = null;
function tasteChanged(now) {
  drawTaste();
  clearTimeout(tasteTimer);
  tasteTimer = setTimeout(() => loadAnalysis("likert", true), now ? 0 : 350);
}

function bindTaste() {
  const field = $("#field");
  const place = (ev) => {
    const r = field.getBoundingClientRect();
    T.x = clamp5(((ev.clientX - r.left) / r.width) * 10 - 5);
    T.y = clamp5(5 - ((ev.clientY - r.top) / r.height) * 10);
  };
  let dragging = false;
  field.addEventListener("pointerdown", (ev) => { dragging = true; field.setPointerCapture(ev.pointerId); place(ev); drawTaste(); });
  field.addEventListener("pointermove", (ev) => { if (dragging) { place(ev); drawTaste(); } });
  const end = () => { if (dragging) { dragging = false; tasteChanged(true); } };
  field.addEventListener("pointerup", end);
  field.addEventListener("pointercancel", end);
  field.addEventListener("keydown", (ev) => {
    const step = ev.shiftKey ? 1 : 0.5, k = ev.key;
    if (k === "ArrowLeft") T.x = clamp5(T.x - step); else if (k === "ArrowRight") T.x = clamp5(T.x + step);
    else if (k === "ArrowUp") T.y = clamp5(T.y + step); else if (k === "ArrowDown") T.y = clamp5(T.y - step);
    else return;
    ev.preventDefault(); tasteChanged(false);
  });
  $("#spread").addEventListener("input", (ev) => { T.spread = clamp5(Number(ev.target.value)); tasteChanged(false); });
  $("#taste-reset").addEventListener("click", () => { Object.assign(T, { x: DEFAULT_TASTE.x, y: DEFAULT_TASTE.y, spread: DEFAULT_TASTE.spread }); $("#spread").value = T.spread; tasteChanged(true); });
}

function currentLikert() {
  return $("#field") ? { recency: T.x, top_focus: T.y, spread: T.spread } : {};
}

const ADV = [
  ["song_year_formula", "Song yearly score", "song_year"], ["exponent_p", "Rank exponent p"], ["base", "Base (base − rank)"],
  ["song_agg_formula", "Song aggregation", "aggregation"], ["decay", "Song decay factor d"],
  ["artist_year_formula", "Artist yearly score", "artist_year"], ["artist_exp_q", "Artist exponent q"],
  ["artist_agg_formula", "Artist aggregation", "aggregation"], ["artist_decay", "Artist decay factor d"],
];

function renderAdvanced(params, formulas) {
  $("#advanced").innerHTML = ADV.map(([k, label, reg]) => {
    const input = reg
      ? `<select id="adv-${k}">${Object.entries(formulas[reg]).map(([n, t]) => `<option value="${n}" ${Number(n) === params[k] ? "selected" : ""}>${n}: ${esc(t)}</option>`).join("")}</select>`
      : `<input id="adv-${k}" type="number" step="0.01" value="${params[k]}" style="width:110px">`;
    return `<label for="adv-${k}">${label}</label>${input}`;
  }).join("");
}

function currentParams() {
  const p = {};
  ADV.forEach(([k]) => { const el = $("#adv-" + k); if (el) p[k] = Number(el.value); });
  return p;
}

// ----------------------------------------------------------------- analysis
// ------------------------------------------------- recalculation feedback
let prevSongRanks = null, prevArtistRanks = null, toastTimer = null;

function toast(html, busy) {
  const t = $("#toast");
  t.innerHTML = html;
  t.classList.toggle("busy", !!busy);
  t.classList.add("show");
  clearTimeout(toastTimer);
  if (!busy) toastTimer = setTimeout(() => t.classList.remove("show"), 4500);
}

function moved(before, after, n) {
  if (!before) return 0;
  const prev = new Map(before.songs.slice(0, n).map((s) => [s.id, s.rank]));
  return after.songs.slice(0, n).filter((s) => prev.get(s.id) !== s.rank).length;
}

function delta(prev, key, rank) {
  if (!prev) return "";
  const p = prev.get(key);
  if (p === undefined) return "";
  const d = p - rank;
  if (d > 0) return ` <span class="dl up" title="was #${p}">▲${d}</span>`;
  if (d < 0) return ` <span class="dl down" title="was #${p}">▼${-d}</span>`;
  return "";
}

async function loadAnalysis(source, fromUser) {
  if (!S || !S.stored.length) return;
  const body = source === "params" ? { likert: currentLikert(), params: currentParams(), source } : { likert: currentLikert(), params: A ? currentParams() : null, source };
  const before = A;
  if (fromUser) { toast("Recalculating your ranking…", true); $("#sec-results").classList.add("busy"); }
  try { A = await api("/api/analysis", body); } catch (e) { $("#no-data").textContent = e.message; $("#toast").classList.remove("show"); return; }
  finally { $("#sec-results").classList.remove("busy"); }
  prevSongRanks = fromUser && before ? new Map(before.songs.map((s) => [s.id, s.rank])) : null;
  prevArtistRanks = fromUser && before ? new Map(before.artists.map((a) => [a.name, a.rank])) : null;
  $("#no-data").classList.add("hidden");
  $("#results").classList.remove("hidden");
  $("#mapping").textContent = A.mapping.join("\n");
  $("#pl-count").textContent = A.playlist_count;
  renderAdvanced(A.params, A.formulas);
  renderTables();
  renderLines();
  renderDistribution();
  if (fromUser) {
    const n = Math.min(100, A.songs.length), m = moved(before, A, n);
    toast(`✓ Ranking updated — ${m ? `${m} of your top ${n} songs changed place` : "your top songs stayed the same"} <a href="#sec-results">see results</a>`);
    const card = $("#sec-results");
    card.classList.remove("flash"); void card.offsetWidth; card.classList.add("flash");
    $("#results-updated").textContent = `Updated ${new Date().toLocaleTimeString()} · ▲▼ show how songs moved`;
  }
}

function renderTables() {
  const f = ($("#song-filter").value || "").toLowerCase();
  const songs = A.songs.filter((s) => !f || (s.title + " " + s.artists).toLowerCase().includes(f)).slice(0, 300);
  $("#songs-table tbody").innerHTML = songs.map((s) => `<tr><td class="num">${s.rank}${delta(prevSongRanks, s.id, s.rank)}</td><td>${esc(s.title)}</td><td>${esc(s.artists)}</td>
    <td class="num">${fmt(s.total)}</td><td class="num">${s.n_years}</td><td>${esc(s.years)}</td><td>${esc(s.ranks)}</td></tr>`).join("");
  const g = ($("#artist-filter").value || "").toLowerCase();
  const arts = A.artists.filter((a) => !g || a.name.toLowerCase().includes(g)).slice(0, 300);
  $("#artists-table tbody").innerHTML = arts.map((a) => `<tr><td class="num">${a.rank}${delta(prevArtistRanks, a.name, a.rank)}</td><td>${esc(a.name)}</td>
    <td class="num">${fmt(a.total)}</td><td class="num">${a.n_songs}</td><td class="num">${a.n_entries}</td></tr>`).join("");
  $("#song-list").innerHTML = A.songs.map((s) => `<option value="${esc(s.label)}">`).join("");
  $("#artist-list").innerHTML = A.artists.map((a) => `<option value="${esc(a.name)}">`).join("");
}

const LAYOUT = (title) => ({ title: { text: title, font: { size: 15 } }, height: 440, margin: { l: 55, r: 10, t: 45, b: 30 },
  legend: { orientation: "h", y: -0.12, font: { size: 10 } }, xaxis: { type: "category", tickangle: 0 }, template: "plotly_white" });

function linePlot(el, title, keys, labels, data) {
  const years = A.years.map(String);
  const traces = keys.map((k, i) => ({ x: years, y: data[k], name: labels[i], mode: "lines+markers", type: "scatter" }));
  Plotly.react(el, traces, LAYOUT(title), { responsive: true, displaylogo: false });
}

function renderLines() {
  const valid = new Set(A.songs.map((s) => s.id));
  songSel = (songSel || []).filter((id) => valid.has(id));
  if (!songSel.length) songSel = A.songs.slice(0, 10).map((s) => s.id);
  const anames = new Set(A.artists.map((a) => a.name));
  artistSel = (artistSel || []).filter((n) => anames.has(n));
  if (!artistSel.length) artistSel = A.artists.slice(0, 10).map((a) => a.name);
  const byId = Object.fromEntries(A.songs.map((s) => [s.id, s]));
  $("#song-chips").innerHTML = songSel.map((id) => `<span class="chip">${esc(byId[id].label)}<b data-song="${id}">×</b></span>`).join("");
  $("#artist-chips").innerHTML = artistSel.map((n) => `<span class="chip">${esc(n)}<b data-artist="${esc(n)}">×</b></span>`).join("");
  const labels = songSel.map((id) => byId[id].label);
  linePlot("plot-song-year", "Songs: yearly score", songSel, labels, A.song_year);
  linePlot("plot-song-cum", "Songs: cumulative score", songSel, labels, A.song_cum);
  linePlot("plot-artist-year", "Artists: yearly score", artistSel, artistSel, A.artist_year);
  linePlot("plot-artist-cum", "Artists: cumulative score", artistSel, artistSel, A.artist_cum);
}

function renderDistribution() {
  const f = A.frequency, i = A.frequency_info;
  $("#dist-info").textContent = `Mean ${i.mean.toFixed(3)}, variance ${i.variance.toFixed(3)}. ` + (i.dispersion_ratio === null
    ? "Too few songs appear in more than one year to compare with a Poisson distribution."
    : `A zero-truncated Poisson with the same mean has variance ${i.zt_poisson_variance.toFixed(3)} (ratio ${i.dispersion_ratio.toFixed(2)}; > 1 means over-dispersed, i.e. not Poisson).`);
  Plotly.react("plot-dist", [
    { x: f.k, y: f.observed, type: "bar", name: "observed", marker: { color: "#1DB954" } },
    { x: f.k, y: f.poisson, type: "scatter", mode: "lines+markers", name: `Poisson (λ = ${i.lambda_poisson.toFixed(2)}), k ≥ 1`, line: { dash: "dash", color: "#999" } },
    { x: f.k, y: f.zt_poisson, type: "scatter", mode: "lines+markers", name: `zero-truncated Poisson (λ = ${i.lambda_zt_poisson.toFixed(2)})`, line: { color: "#C00000" } },
  ], { ...LAYOUT("How often does each frequency occur?"), height: 460, legend: { orientation: "h", y: -0.2 }, xaxis: { title: { text: "Number of years in Wrapped (k)" }, dtick: 1 }, yaxis: { title: { text: "Number of songs" } } }, { responsive: true, displaylogo: false });
}

// ------------------------------------------------------------------ actions
async function act(fn) {
  try { await fn(); } catch (e) { alert(e.message); }
  refresh();
}

function startPlaylist(overwrite) {
  act(() => api("/api/playlist", { name: $("#pl-name-input").value, overwrite: !!overwrite }));
}

function bind() {
  $("#profile-select").addEventListener("change", (e) => act(async () => { await api("/api/profile", { name: e.target.value }); A = null; songSel = artistSel = null; $("#questions").innerHTML = ""; await refresh(); loadAnalysis(S.params_source === "params" ? "params" : "likert"); }));
  $("#profile-add").addEventListener("click", () => act(async () => { const n = $("#profile-new").value.trim(); if (!n) return; await api("/api/profile", { name: n }); $("#profile-new").value = ""; A = null; $("#results").classList.add("hidden"); $("#no-data").classList.remove("hidden"); }));
  $("#btn-login").addEventListener("click", () => act(() => api("/api/spotify/login", {})));
  $("#btn-logout").addEventListener("click", () => act(() => api("/api/spotify/logout", {})));
  $("#btn-discover").addEventListener("click", () => act(() => api("/api/discover", {})));
  $("#btn-add-link").addEventListener("click", () => {
    const y = Number($("#add-year").value), l = $("#add-link").value.trim();
    if (!y || !l) return alert("Enter a year and a playlist link.");
    const tb = $("#disc-table tbody");
    const old = tb.querySelector(`tr[data-year="${y}"]`); if (old) old.remove();
    tb.insertAdjacentHTML("beforeend", discRow({ year: y, playlist_id: (l.match(/[A-Za-z0-9]{22}/) || [""])[0], title: "added by you", verified: true, by: "you" }));
    $("#discovery").classList.remove("hidden");
    $("#add-year").value = $("#add-link").value = "";
  });
  $("#btn-scrape").addEventListener("click", async () => {
    const selections = [...document.querySelectorAll("#disc-table tbody tr")]
      .filter((tr) => tr.querySelector("input[type=checkbox]").checked && tr.querySelector(".disc-link").value.trim())
      .map((tr) => ({ year: Number(tr.dataset.year), playlist: tr.querySelector(".disc-link").value.trim() }));
    if (!selections.length) return alert("Nothing selected.");
    let share = null;
    if (S.sharing.configured) {
      share = await askConsent(S.sharing.consent);
      if (share === null) return; // cancelled
    }
    act(() => api("/api/scrape", { selections, share }));
  });
  $("#share-status").addEventListener("click", (e) => {
    if (e.target.id !== "btn-withdraw") return;
    if (!confirm("Withdraw your consent and delete all Wrapped data you shared with the project?")) return;
    act(() => api("/api/share/withdraw", {}));
  });
  $("#btn-apply-adv").addEventListener("click", () => loadAnalysis("params", true));
  document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll(".tabpane").forEach((p) => p.classList.toggle("hidden", p.id !== b.dataset.tab));
    if (A) { renderLines(); renderDistribution(); }
    // plots drawn while their tab was hidden need to learn their real width
    document.querySelectorAll(`#${b.dataset.tab} .plot`).forEach((el) => { if (el.data) Plotly.Plots.resize(el); });
  }));
  $("#song-filter").addEventListener("input", renderTables);
  $("#artist-filter").addEventListener("input", renderTables);
  $("#song-pick").addEventListener("change", (e) => {
    const s = A.songs.find((x) => x.label === e.target.value);
    if (s && !songSel.includes(s.id)) { songSel = [...songSel, s.id].slice(-10); renderLines(); }
    e.target.value = "";
  });
  $("#artist-pick").addEventListener("change", (e) => {
    const a = A.artists.find((x) => x.name === e.target.value);
    if (a && !artistSel.includes(a.name)) { artistSel = [...artistSel, a.name].slice(-10); renderLines(); }
    e.target.value = "";
  });
  $("#song-chips").addEventListener("click", (e) => { const id = e.target.dataset.song; if (id !== undefined) { songSel = songSel.filter((x) => x !== Number(id)); if (!songSel.length) songSel = null; renderLines(); } });
  $("#artist-chips").addEventListener("click", (e) => { const n = e.target.dataset.artist; if (n !== undefined) { artistSel = artistSel.filter((x) => x !== n); if (!artistSel.length) artistSel = null; renderLines(); } });
  $("#song-reset").addEventListener("click", () => { songSel = null; renderLines(); });
  $("#artist-reset").addEventListener("click", () => { artistSel = null; renderLines(); });
  $("#btn-playlist").addEventListener("click", () => {
    const n = A ? A.playlist_count : 100;
    const name = $("#pl-name-input").value.trim() || S.playlist_name;
    if (!confirm(`Create the private playlist “${name}” with your top ${n} songs on your Spotify account?`)) return;
    if (S.spotify.logged_in) startPlaylist(false);
    else { pendingPlaylist = true; act(() => api("/api/spotify/login", {})); }
  });
}

bind();
// numbers follow the answers, unless they were last set by hand under "advanced"
refresh().then(() => loadAnalysis(S && S.params_source === "params" ? "params" : "likert"));
