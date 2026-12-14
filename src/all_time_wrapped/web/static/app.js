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
  if (job.name === "login" && pendingPlaylist) { pendingPlaylist = false; startPlaylist(); }
}

function render() {
  // profile
  const sel = $("#profile-select");
  sel.innerHTML = S.profiles.map((p) => `<option ${p === S.profile ? "selected" : ""}>${esc(p)}</option>`).join("");
  $("#data-path").textContent = S.data_path;
  // claude
  const cs = $("#claude-status");
  cs.textContent = S.claude.connected ? `Connected (${S.claude.model})` : "Not connected";
  cs.className = "status " + (S.claude.connected ? "ok" : "");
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
  // playlist section
  $("#pl-name").textContent = S.playlist_name;
  const prev = S.created_playlists.length;
  $("#pl-prev-wrap").classList.toggle("hidden", !prev);
  $("#pl-prev-n").textContent = prev;
  if (S.last_playlist) {
    const l = S.last_playlist;
    $("#pl-result").innerHTML = `✅ <a href="${esc(l.url)}" target="_blank">Your playlist</a> has ${l.added} songs` +
      (l.failed ? `, ${l.failed} could not be added` : "") +
      (l.private === null ? ` · <span class="status err">please check that it is private</span>` : " · private") + ". Spotify is signed out.";
  }
  if (!document.querySelector("#questions .question")) renderQuestions(S.questions, S.likert);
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

// ---------------------------------------------------------------- questions
function renderQuestions(questions, likert) {
  $("#questions").innerHTML = questions.map((q) => `
    <div class="question" data-key="${q.key}">
      <div class="q">${esc(q.text)}</div>
      <div class="poles"><span>“${esc(q.left)}”</span><span>“${esc(q.right)}”</span></div>
      <div class="likert">${[...Array(11).keys()].map((i) => i - 5).map((v) =>
        `<label><input type="radio" name="q-${q.key}" value="${v}" ${likert[q.key] === v ? "checked" : ""}>${v > 0 ? "+" + v : v}</label>`).join("")}</div>
      <div class="anchors"><span>−5 ${esc(q.low)}</span><span>0 ${esc(q.mid)}</span><span>+5 ${esc(q.high)}</span></div>
    </div>`).join("");
  document.querySelectorAll("#questions input").forEach((el) => el.addEventListener("change", () => loadAnalysis("likert")));
}

function currentLikert() {
  const out = {};
  document.querySelectorAll("#questions .question").forEach((q) => {
    const c = q.querySelector("input:checked");
    out[q.dataset.key] = c ? Number(c.value) : 0;
  });
  return out;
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
async function loadAnalysis(source) {
  if (!S || !S.stored.length) return;
  const body = source === "params" ? { likert: currentLikert(), params: currentParams(), source } : { likert: currentLikert(), params: A ? currentParams() : null, source };
  try { A = await api("/api/analysis", body); } catch (e) { $("#no-data").textContent = e.message; return; }
  $("#no-data").classList.add("hidden");
  $("#results").classList.remove("hidden");
  $("#mapping").textContent = A.mapping.join("\n");
  $("#pl-count").textContent = A.playlist_count;
  renderAdvanced(A.params, A.formulas);
  renderTables();
  renderLines();
  renderDistribution();
}

function renderTables() {
  const f = ($("#song-filter").value || "").toLowerCase();
  const songs = A.songs.filter((s) => !f || (s.title + " " + s.artists).toLowerCase().includes(f)).slice(0, 300);
  $("#songs-table tbody").innerHTML = songs.map((s) => `<tr><td class="num">${s.rank}</td><td>${esc(s.title)}</td><td>${esc(s.artists)}</td>
    <td class="num">${fmt(s.total)}</td><td class="num">${s.n_years}</td><td>${esc(s.years)}</td><td>${esc(s.ranks)}</td></tr>`).join("");
  const g = ($("#artist-filter").value || "").toLowerCase();
  const arts = A.artists.filter((a) => !g || a.name.toLowerCase().includes(g)).slice(0, 300);
  $("#artists-table tbody").innerHTML = arts.map((a) => `<tr><td class="num">${a.rank}</td><td>${esc(a.name)}</td>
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

function startPlaylist() {
  act(() => api("/api/playlist", { delete_previous: $("#pl-prev").checked }));
}

function bind() {
  $("#profile-select").addEventListener("change", (e) => act(async () => { await api("/api/profile", { name: e.target.value }); A = null; songSel = artistSel = null; $("#questions").innerHTML = ""; await refresh(); loadAnalysis(S.params_source === "params" ? "params" : "likert"); }));
  $("#profile-add").addEventListener("click", () => act(async () => { const n = $("#profile-new").value.trim(); if (!n) return; await api("/api/profile", { name: n }); $("#profile-new").value = ""; A = null; $("#results").classList.add("hidden"); $("#no-data").classList.remove("hidden"); }));
  $("#btn-key").addEventListener("click", () => act(async () => { $("#claude-status").textContent = "Checking…"; await api("/api/llm", { api_key: $("#api-key").value }); $("#api-key").value = ""; }));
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
  $("#btn-scrape").addEventListener("click", () => {
    const selections = [...document.querySelectorAll("#disc-table tbody tr")]
      .filter((tr) => tr.querySelector("input[type=checkbox]").checked && tr.querySelector(".disc-link").value.trim())
      .map((tr) => ({ year: Number(tr.dataset.year), playlist: tr.querySelector(".disc-link").value.trim() }));
    if (!selections.length) return alert("Nothing selected.");
    act(() => api("/api/scrape", { selections }));
  });
  $("#btn-apply-adv").addEventListener("click", () => loadAnalysis("params"));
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
    if (!confirm(`Create the private playlist “${S.playlist_name}” with your top ${n} songs on your Spotify account?`)) return;
    if (S.spotify.logged_in) startPlaylist();
    else { pendingPlaylist = true; act(() => api("/api/spotify/login", {})); }
  });
}

bind();
// numbers follow the answers, unless they were last set by hand under "advanced"
refresh().then(() => loadAnalysis(S && S.params_source === "params" ? "params" : "likert"));
