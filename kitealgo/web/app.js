/* kite-algo-kit dashboard: one overview load, then a live stream every 5 seconds. */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const inr = (x, d = 0) => (x < 0 ? "-" : "") + "₹" + Math.abs(x).toLocaleString("en-IN", {minimumFractionDigits: d, maximumFractionDigits: d});
const sinr = x => (x > 0 ? "+" : "") + inr(x);
const pct = (x, d = 2) => x == null ? "–" : (x > 0 ? "+" : "") + x.toFixed(d) + "%";
const cls = x => x > 0 ? "up" : x < 0 ? "down" : "flat";
const nice = d => d ? new Date(d + "T00:00:00").toLocaleDateString("en-IN", {day: "numeric", month: "short"}) : "";
const PALETTE = ["#34d399", "#60a5fa", "#f59e0b", "#c084fc", "#f472b6", "#22d3ee", "#a3e635", "#fb923c"];
const BENCH = "S6";

let OV = null, SNAP = null, raceChart = null, raceFilter = "top", boardFilter = "all";
const prevPx = {};

let MODE = "paper", GEN = 0, es = null;   // MODE, OV and SNAP change together, only after a successful load of that mode
const getJSON = async (url, m) => {
  const r = await fetch(url + "?mode=" + m);
  const d = r.ok ? await r.json() : null;
  if (!d || d.mode !== m) throw new Error("load failed: " + url);
  return d;
};
async function setMode(m) {
  const g = ++GEN;                       // a newer switch supersedes this one
  let d;
  try { d = await getJSON("/api/overview", m); }
  catch { if (g === GEN && SNAP) { segOn("#modeSwitch", document.querySelector(`#modeSwitch [data-m="${MODE}"]`)); setPill("#feed", "bad", "Could not load " + m + " view"); } return; }
  if (g !== GEN) return;
  if (es) es.close();
  es = null; MODE = m; DGEN++;           // drop any drawer reply still in flight
  $("#drawer").hidden = true;
  OV = SNAP = d;
  $("#ver").textContent = "kite-algo-kit v" + d.version;
  renderAll();
  if (m !== "paper") return;
  const src = es = new EventSource("/api/stream");
  src.onmessage = e => {
    const s = JSON.parse(e.data);
    if (es === src && MODE === "paper" && s.mode === "paper") { SNAP = s; renderLive(); }
  };
  src.onerror = () => { if (es === src) setPill("#feed", "bad", "Stream reconnecting"); };
}
async function boot() {
  $("#modeSwitch").onclick = e => { const b = e.target.closest("button"); if (b) setMode(b.dataset.m); };
  await setMode("paper");
  setInterval(async () => {
    const m = MODE;
    try { const d = await getJSON("/api/overview", m); if (m === MODE) { OV = d; renderRace(); renderEvents(); } } catch {}
  }, 60000);
  setInterval(tickClock, 1000);
}

function renderAll() { renderLive(); renderRace(); renderEvents(); }
function renderLive() { renderStatus(); renderKpis(); renderPositions(); renderBoard(); renderRisk(); }

/* ---------- status bar ---------- */
function setPill(sel, state, text) { const el = $(sel); el.className = "pill " + state; el.querySelector("b").textContent = text; }
function renderStatus() {
  const h = SNAP.health;
  const bt = MODE === "backtest";
  segOn("#modeSwitch", document.querySelector(`#modeSwitch [data-m="${MODE}"]`));
  for (const s of ["#market", "#bot", 'a[href$=".csv"]']) $(s).style.display = bt ? "none" : "";
  $("#posSub").parentElement.querySelector("h2").textContent = bt ? "Positions at end of backtest" : "Open positions";
  $("#btBanner").hidden = !bt;
  $("#killBtn").style.display = bt ? "none" : "";   // real control: unavailable in Backtest, restored in Paper
  $("#killBtn").disabled = bt;
  if (bt) {
    $("#mode").className = "mode"; $("#mode").textContent = "BACKTEST";
    setPill("#feed", "", "Recorded results");
    $("#btBanner").textContent = `Backtest: simulated results, not paper or live trading. Data source: ${SNAP.data_source || "not recorded"}.` +
      (SNAP.day_number ? "" : " No backtest results are stored yet.");
    const b = $("#banner"); b.hidden = false; b.className = "banner warn";
    b.textContent = "Backtest view is read-only and does not show the bot's current state. For current bot state and the real controls (kill switch), switch to Paper.";
    return;
  }
  setPill("#market", h.market === "open" ? "ok" : h.market === "pre" ? "mid" : "", h.market_label);
  const age = h.heartbeat_age_min;
  setPill("#bot", h.bot_alive ? "ok" : "bad", h.bot_alive ? "Bot running" : age == null ? "Bot not started" : `Bot silent ${Math.round(age)}m`);
  setPill("#feed", SNAP.quotes_live ? "ok" : SNAP.quotes_ok === false ? "bad" : "", h.demo ? "Simulated prices" : SNAP.quotes_live ? "Live prices" : SNAP.quotes_ok === false ? "Prices offline" : "End-of-day prices");
  $("#mode").textContent = h.demo ? "DEMO" : h.live_trading ? "LIVE" : "PAPER";
  $("#mode").classList.toggle("live", h.live_trading);
  $("#killBtn").classList.toggle("on", h.kill_switch);
  $("#killBtn").textContent = h.kill_switch ? "Kill switch ON · resume" : "Kill switch";
  const b = $("#banner");
  if (h.demo) { b.hidden = false; b.className = "banner warn"; b.textContent = "Demo mode: every number here is simulated. Run `kitealgo init` to connect your own Zerodha account."; }
  else if (h.kill_switch) { b.hidden = false; b.className = "banner"; b.textContent = "Kill switch is ON. No new trades are being placed."; }
  else if (!h.bot_alive && h.market === "open") { b.hidden = false; b.className = "banner warn"; b.textContent = "The bot has not checked in recently during market hours. Make sure it is running (kitealgo start)."; }
  else b.hidden = true;
  window._serverNow = h.now;
}
function tickClock() {
  const d = new Date(Date.now() + (5.5 * 60 + new Date().getTimezoneOffset()) * 60000);
  $("#clock").textContent = d.toLocaleTimeString("en-GB") + " IST";
}

/* ---------- KPIs ---------- */
function renderKpis() {
  const t = SNAP.totals, rows = SNAP.strategies;
  const bt = MODE === "backtest";
  const ranked = rows.filter(r => r.id !== BENCH && r.verdict !== "idle").sort((a, b) => b.live_return_pct - a.live_return_pct);
  const bench = rows.find(r => r.id === BENCH) || {live_return_pct: 0};
  const lead = ranked[0];
  const beat = ranked.filter(r => r.live_return_pct > bench.live_return_pct).length;
  const kpi = (k, v, s, c = "") => `<div class="kpi"><div class="k">${k}</div><div class="v ${c}">${v}</div><div class="s">${s}</div></div>`;
  $("#kpis").innerHTML =
    kpi("Total P&L", sinr(t.pnl), `${pct(t.return_pct)} on ${inr(t.capital)} across ${t.strategies}`, cls(t.pnl)) +
    kpi(bt ? "Last simulated day" : "Today", sinr(t.day_pnl), bt ? "vs the previous simulated day" : "vs yesterday's close", cls(t.day_pnl)) +
    kpi("Leader", lead ? pct(lead.live_return_pct) : "–", lead ? `${lead.id} ${lead.name}` : "No results yet", cls(lead ? lead.live_return_pct : 0)) +
    kpi("Nifty 50", pct(bench.live_return_pct), `${beat} of ${ranked.length} strategies ahead`, cls(bench.live_return_pct)) +
    kpi(bt ? "Positions at end" : "Open positions", t.open_positions, `${inr(t.deployed)} deployed`) +
    kpi(bt ? "Simulated days" : "Test day", SNAP.day_number || 0, SNAP.started ? `since ${nice(SNAP.started)} · ${t.trades_today} orders ${bt ? "on the last day" : "today"}` : bt ? "No backtest results" : "Waiting for first close");
}

/* ---------- positions ---------- */
function renderPositions() {
  const ps = SNAP.positions;
  $("#posSub").textContent = MODE === "backtest" ? "Backtest: positions still open at the end of the simulated run, marked at entry (no live prices)" : SNAP.health.demo ? "Simulated prices, updating every 5 seconds" : SNAP.quotes_live ? "Live prices from Kite via OpenAlgo, every 5 seconds" : "Marked at entry until live prices are available";
  if (!ps.length) { $("#positions").innerHTML = `<tbody><tr><td class="empty" colspan="7">${MODE === "backtest" ? "No positions left at the end of the backtest" : "No open positions"}</td></tr></tbody>`; return; }
  $("#positions").innerHTML = `<thead><tr><th>Stock</th><th class="l">Strategy</th><th>Qty</th><th>Avg</th><th>LTP</th><th>P&amp;L</th><th>Stop</th></tr></thead><tbody>` +
    ps.map(p => {
      const key = p.strategy + p.symbol, last = prevPx[key];
      const flash = p.ltp != null && last != null && p.ltp !== last ? (p.ltp > last ? "flash-up" : "flash-down") : "";
      if (p.ltp != null) prevPx[key] = p.ltp;
      return `<tr><td><b>${esc(p.symbol)}</b>${p.intraday ? '<span class="tag intraday">MIS</span>' : ""}</td>
        <td class="l"><span class="sid">${p.strategy}</span></td>
        <td class="num">${p.qty}</td><td class="num">${(+p.entry).toFixed(2)}</td>
        <td class="num ${flash}">${p.ltp != null ? p.ltp.toFixed(2) : "–"}</td>
        <td class="num ${cls(p.pnl)}">${sinr(p.pnl)} <small>${pct(p.pnl_pct, 1)}</small></td>
        <td class="num flat">${p.stop ? (+p.stop).toFixed(2) : "–"}</td></tr>`;
    }).join("") + "</tbody>";
}

/* ---------- leaderboard ---------- */
function renderBoard() {
  let rows = SNAP.strategies.filter(r => boardFilter === "all" || (boardFilter === "intraday") === r.intraday);
  rows = [...rows].sort((a, b) => (a.id === BENCH) - (b.id === BENCH) || b.live_return_pct - a.live_return_pct);
  let rank = 0;
  $("#board").innerHTML = `<thead><tr><th>#</th><th class="l">Strategy</th><th>Return</th><th>P&amp;L</th><th>Today</th><th>Win rate</th><th>Max DD</th><th>Sharpe</th><th>vs Nifty</th><th class="l">Progress</th></tr></thead><tbody>` +
    rows.map(r => {
      const b = r.id === BENCH; if (!b) rank++;
      const tag = b ? '<span class="tag bench">benchmark</span>' : r.intraday ? '<span class="tag intraday">intraday</span>' : "";
      return `<tr data-id="${r.id}">
        <td class="num flat">${b ? "–" : rank}</td>
        <td class="l"><span class="sid">${r.id}</span><span class="sname">${esc(r.name)}</span>${tag}</td>
        <td class="num ${cls(r.live_return_pct)}">${pct(r.live_return_pct)}</td>
        <td class="num ${cls(r.live_pnl)}">${sinr(r.live_pnl)}</td>
        <td class="num ${cls(r.day_pnl)}">${r.day_pnl ? sinr(r.day_pnl) : "–"}</td>
        <td class="num">${r.win_rate != null ? r.win_rate + "%" : "–"}</td>
        <td class="num ${r.max_dd < -10 ? "down" : ""}">${r.max_dd != null ? r.max_dd.toFixed(1) + "%" : "–"}</td>
        <td class="num">${r.sharpe ?? "–"}</td>
        <td class="num ${cls(r.vs_nifty ?? 0)}">${b ? "–" : pct(r.vs_nifty)}</td>
        <td class="l"><span class="prog">${b ? "" : `<span class="bar"><i style="width:${Math.round(r.progress * 100)}%"></i></span>`}<span class="verdict ${r.verdict}">${esc(r.verdict_label)}</span></span></td>
      </tr>`;
    }).join("") + "</tbody>";
  document.querySelectorAll("#board tbody tr").forEach(tr => tr.onclick = () => openDetail(tr.dataset.id));
  if (MODE === "backtest") for (const th of document.querySelectorAll("#board th")) if (th.textContent === "Today") th.textContent = "Last day";
}

/* ---------- race chart ---------- */
function renderRace() {
  const rows = OV.strategies, curves = OV.curves;
  const ranked = rows.filter(r => r.id !== BENCH).sort((a, b) => b.return_pct - a.return_pct);
  let pick;
  if (raceFilter === "top") pick = ranked.slice(0, 5).map(r => r.id);
  else if (raceFilter === "swing") pick = ranked.filter(r => !r.intraday).map(r => r.id);
  else if (raceFilter === "intraday") pick = ranked.filter(r => r.intraday).map(r => r.id);
  else pick = ranked.map(r => r.id);
  pick.push(BENCH);
  const labels = [...new Set(Object.values(curves).flat().map(p => p.date))].sort();
  const name = Object.fromEntries(rows.map(r => [r.id, r.name]));
  const ds = pick.filter(id => (curves[id] || []).length).map((id, i) => {
    const isB = id === BENCH, col = isB ? "#94a3b8" : PALETTE[i % PALETTE.length];
    const map = Object.fromEntries(curves[id].map(p => [p.date, p.pct]));
    return {label: `${id} ${name[id]}`, data: labels.map(d => map[d] ?? null), spanGaps: true, borderColor: col, backgroundColor: col,
            borderWidth: isB ? 1.5 : 2, borderDash: isB ? [5, 4] : [], pointRadius: labels.length < 20 ? 2.5 : 0, tension: .2};
  });
  if (raceChart) raceChart.destroy();
  raceChart = new Chart($("#race"), {
    type: "line", data: {labels, datasets: ds},
    options: {
      responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: "index", intersect: false},
      plugins: {legend: {position: "bottom", labels: {color: "#8a96a6", boxWidth: 10, boxHeight: 10, font: {size: 11}}},
                tooltip: {itemSort: (a, b) => b.parsed.y - a.parsed.y, callbacks: {title: i => nice(labels[i[0].dataIndex]), label: c => ` ${c.dataset.label}: ${pct(c.parsed.y)}`}}},
      scales: {x: {ticks: {color: "#55606e", callback: (v, i) => nice(labels[i]), maxTicksLimit: 8}, grid: {color: "#161c24"}},
               y: {ticks: {color: "#55606e", callback: v => v + "%"}, grid: {color: "#161c24"}}}
    }
  });
}

/* ---------- activity ---------- */
function renderEvents() {
  const ev = OV.events || [];
  if (!ev.length) { $("#events").innerHTML = '<div class="empty">No trades yet</div>'; return; }
  $("#events").innerHTML = ev.map(e => {
    const m = /^(BUY|SELL) (\d+) (\S+) @ ([\d.]+) \((.*)\)$/.exec(e.message);
    const body = m ? `<b>${esc(m[3])}</b> ${m[2]} @ ${(+m[4]).toFixed(2)} <span>· ${esc(e.strategy)} · ${esc(m[5])}</span>` : esc(e.message);
    return `<div class="ev"><span class="d">${nice(e.ts)}</span><span class="side ${e.kind}">${e.kind.toUpperCase()}</span><span class="m">${body}</span></div>`;
  }).join("");
}

/* ---------- risk ---------- */
function renderRisk() {
  const rows = SNAP.strategies.filter(r => r.id !== BENCH && r.max_dd != null).sort((a, b) => a.max_dd - b.max_dd);
  if (!rows.length) { $("#risk").innerHTML = '<div class="empty">Appears after the first full day</div>'; return; }
  $("#risk").innerHTML = rows.map(r => {
    const w = Math.min(Math.abs(r.max_dd) / 15 * 100, 100);
    const col = w > 80 ? "var(--down)" : w > 50 ? "var(--warn)" : "var(--up)";
    return `<div class="risk-row"><span class="nm">${r.id} ${esc(r.name)}</span><span class="risk-track"><i style="width:${w}%;background:${col}"></i><span class="lim"></span></span><span class="num">${r.max_dd.toFixed(1)}%</span></div>`;
  }).join("");
}

/* ---------- strategy detail drawer ---------- */
let eqChart = null, DGEN = 0;
async function openDetail(id) {
  const m = MODE, dg = ++DGEN;
  let d;
  try { d = await getJSON("/api/strategy/" + id, m); } catch { return; }
  if (dg !== DGEN || m !== MODE) return;   // a newer click or a mode switch supersedes this reply
  const r = SNAP.strategies.find(x => x.id === id) || {};
  const st = d.stats || {};
  const kpi = (k, v, c = "") => `<div class="kpi"><div class="k">${k}</div><div class="v ${c}">${v}</div></div>`;
  const months = d.monthly.map(m => `<td style="background:${heat(m.return_pct)}">${pct(m.return_pct, 1)}</td>`).join("");
  $("#detail").innerHTML = `
    <div class="d-head"><h3><span class="sid">${id}</span>${esc(d.meta.name)}</h3><p>${esc(d.meta.description || "")}</p></div>
    <div class="d-kpis">
      ${kpi("Return", pct(r.live_return_pct ?? st.net_return_pct), cls(r.live_return_pct ?? 0))}
      ${kpi("P&L", sinr(r.live_pnl ?? 0), cls(r.live_pnl ?? 0))}
      ${kpi("Completed trades", st.trades ?? 0)}
      ${kpi("Win rate", st.win_rate_pct != null ? st.win_rate_pct + "%" : "–")}
      ${kpi("Max drawdown", st.max_drawdown_pct != null ? st.max_drawdown_pct + "%" : "–")}
      ${kpi("Profit factor", st.profit_factor ?? "–")}
      ${kpi("Avg hold", st.avg_hold_days != null ? st.avg_hold_days + " days" : "–")}
      ${kpi("Charges paid", inr(st.charges_paid || 0))}
    </div>
    <div class="card"><div class="chart-box" style="height:220px"><canvas id="eqc"></canvas></div></div>
    <div class="d-sec">Holding now</div>
    ${d.holdings.length ? `<table class="tbl"><thead><tr><th>Stock</th><th>Qty</th><th>Avg</th><th>Stop</th><th>Since</th></tr></thead><tbody>${d.holdings.map(h => `<tr><td><b>${esc(h.symbol)}</b></td><td class="num">${h.qty}</td><td class="num">${(+h.entry).toFixed(2)}</td><td class="num">${h.stop ? (+h.stop).toFixed(2) : "–"}</td><td>${esc(h.since || "")}</td></tr>`).join("")}</tbody></table>` : `<p class="sub">Nothing held. ${inr(d.cash)} in cash.</p>`}
    <div class="d-sec">Rules</div><ul class="rules">${(d.meta.rules || []).map(x => `<li>${esc(x)}</li>`).join("") || "<li>Holds the Nifty 50. Never trades.</li>"}</ul>
    <div class="d-sec">Checks before real money</div>
    ${d.promotion.length ? `<ul class="checks">${d.promotion.map(c => `<li>${c.pass ? "✅" : "❌"} ${esc(c.check)} <span class="flat">(${c.value ?? "–"})</span></li>`).join("")}</ul>` : '<p class="sub">Appear after the first completed trade.</p>'}
    ${d.monthly.length ? `<div class="d-sec">Monthly returns</div><table class="heat"><tr>${d.monthly.map(m => `<th>${m.month}</th>`).join("")}</tr><tr>${months}</tr></table>` : ""}
    <div class="d-sec">Completed trades</div>
    ${d.trades.length ? `<div class="table-scroll tall"><table class="tbl"><thead><tr><th>Stock</th><th>Bought</th><th>Sold</th><th>Days</th><th>P&amp;L</th><th class="l">Exit reason</th></tr></thead><tbody>${d.trades.map(t => `<tr><td><b>${esc(t.symbol)}</b></td><td class="num">${nice(t.entry_date)} @ ${(+t.entry).toFixed(2)}</td><td class="num">${nice(t.exit_date)} @ ${(+t.exit).toFixed(2)}</td><td class="num">${t.days}</td><td class="num ${cls(t.pnl)}">${sinr(t.pnl)}</td><td class="l flat">${esc(t.exit_reason || "")}</td></tr>`).join("")}</tbody></table></div>` : '<p class="sub">None yet.</p>'}`;
  $("#drawer").hidden = false;
  if (m === "backtest") for (const x of $("#detail").querySelectorAll(".d-sec")) if (x.textContent.startsWith("Checks")) { x.nextElementSibling.remove(); x.remove(); }
  if (m === "backtest") { $("#detail").insertAdjacentHTML("afterbegin", `<div class="banner warn">Backtest result: simulated, not paper or live trading. Data source: ${esc(d.data_source || "not recorded")}.</div>`); for (const x of $("#detail").querySelectorAll(".d-sec")) if (x.textContent === "Holding now") x.textContent = "Held at end of backtest"; }
  if (eqChart) eqChart.destroy();
  const cap = OV.capital;
  eqChart = new Chart($("#eqc"), {
    type: "line",
    data: {labels: d.equity.map(e => e.date), datasets: [
      {label: "Value", data: d.equity.map(e => e.equity), borderColor: "#34d399", backgroundColor: "rgba(52,211,153,.08)", fill: true, pointRadius: 0, tension: .2, yAxisID: "y"},
      {label: "Drawdown %", data: d.drawdown.map(x => x.dd), borderColor: "#f87171", pointRadius: 0, borderWidth: 1, yAxisID: "y2"}]},
    options: {responsive: true, maintainAspectRatio: false, animation: false, interaction: {mode: "index", intersect: false},
      plugins: {legend: {labels: {color: "#8a96a6", boxWidth: 10}}},
      scales: {x: {ticks: {color: "#55606e", callback: (v, i) => nice(d.equity[i]?.date), maxTicksLimit: 6}, grid: {color: "#161c24"}},
               y: {ticks: {color: "#55606e", callback: v => "₹" + (v / 1000).toFixed(1) + "k"}, grid: {color: "#161c24"}, suggestedMin: cap * .95, suggestedMax: cap * 1.05},
               y2: {position: "right", max: 0, ticks: {color: "#55606e", callback: v => v + "%"}, grid: {display: false}}}}
  });
}
function heat(v) { const a = Math.min(Math.abs(v) / 6, 1) * .55 + .08; return v >= 0 ? `rgba(52,211,153,${a})` : `rgba(248,113,113,${a})`; }

/* ---------- controls ---------- */
$("#closeDrawer").onclick = () => $("#drawer").hidden = true;
$("#drawer").onclick = e => { if (e.target.id === "drawer") $("#drawer").hidden = true; };
document.addEventListener("keydown", e => { if (e.key === "Escape") $("#drawer").hidden = true; });
$("#raceFilter").onclick = e => { const b = e.target.closest("button"); if (!b) return; raceFilter = b.dataset.f; segOn("#raceFilter", b); renderRace(); };
$("#boardFilter").onclick = e => { const b = e.target.closest("button"); if (!b) return; boardFilter = b.dataset.f; segOn("#boardFilter", b); renderBoard(); };
function segOn(sel, b) { document.querySelectorAll(sel + " button").forEach(x => x.classList.toggle("on", x === b)); }
$("#killBtn").onclick = async () => {
  if (MODE !== "paper") return;   // defence in depth: no real action outside Paper
  const on = SNAP.health.kill_switch;
  const token = sessionStorageGet("kak_token") || prompt("Dashboard token (DASHBOARD_TOKEN in your .env):");
  if (!token) return;
  const r = await fetch(on ? "/api/resume" : "/api/kill", {method: "POST", headers: {"X-Token": token}});
  if (r.ok) { sessionStorageSet("kak_token", token); if (MODE === "paper") { SNAP.health.kill_switch = !on; renderStatus(); } }
  else { sessionStorageSet("kak_token", ""); alert((await r.json()).detail || "Failed"); }
};
function sessionStorageGet(k) { try { return sessionStorage.getItem(k); } catch { return null; } }
function sessionStorageSet(k, v) { try { v ? sessionStorage.setItem(k, v) : sessionStorage.removeItem(k); } catch {} }

boot();
