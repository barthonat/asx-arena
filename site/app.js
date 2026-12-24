/* Show errors instead of an endless loading screen */
window.addEventListener('error', e => {const a = document.getElementById('app');if(a && a.querySelector('.skeleton')) a.innerHTML = '<div class="card empty"><b>Something went wrong loading the arena.</b>Pull down to refresh. If it keeps happening, tell Claude this message: ' + String(e.message || e.error || 'unknown').replace(/[<>&]/g, '') + '</div>'});
window.addEventListener('unhandledrejection', e => {const a = document.getElementById('app');if(a && a.querySelector('.skeleton')) a.innerHTML = '<div class="card empty"><b>Something went wrong loading the arena.</b>Pull down to refresh. Details: ' + String((e.reason && e.reason.message) || e.reason || 'unknown').replace(/[<>&]/g, '') + '</div>'});
'use strict';
/* Tideline (ASX Model Arena) dashboard. Reads data/summary.json, data/macro.json and data/models/<id>.json.
   All outside text goes through esc(); only http(s) links are allowed (CSP forbids inline scripts). */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const safeUrl = u => /^https?:\/\//i.test(u || '') ? u : '#';
const G = window.GLOSS, RISK = window.RISK, SS = window.STYLE_SHORT, S1 = window.STYLE_ONELINE, REASON = window.REASON;
let S = null, M = {}, charts = [], ALL = null, THEMES = {};
const cache = {};
const store = {get(k, d){try{const v = localStorage.getItem('arena.' + k);return v == null ? d : JSON.parse(v)}catch(e){return d}},
  set(k, v){try{localStorage.setItem('arena.' + k, JSON.stringify(v))}catch(e){}}};
const UI = {risk: store.get('risk', 'balanced'), period: store.get('period', 'Y'), custom: store.get('custom', {}), sort: 'ret', txf: 'all', txn: 60, crisk: 'balanced', sty: store.get('sty2', 'follow'), hsort: store.get('hsort', 'new'), mode: store.get('mode', 'record')};

/* ---------- formatting ---------- */
const pct = (x, d = 1) => x == null || isNaN(x) ? '–' : (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(d) + '%';
const upct = (x, d = 0) => x == null || isNaN(x) ? '–' : Math.abs(x * 100).toFixed(d) + '%';
const pts = x => x == null || isNaN(x) ? '–' : (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(1) + ' pts';
const cls = x => x == null ? '' : x >= 0 ? 'pos' : 'neg';
const money = x => x == null ? '–' : (x < 0 ? '−$' : '$') + Math.abs(Number(x)).toLocaleString('en-AU', {maximumFractionDigits: 0});
const price = x => x == null ? '–' : '$' + (x < 1 ? Number(x).toFixed(3) : Number(x).toFixed(2));
const D = s => new Date(s + 'T12:00:00Z');
const fd = (s, o = {weekday: 'short', day: 'numeric', month: 'short'}) => s ? D(s).toLocaleDateString('en-AU', {...o, timeZone: 'UTC'}).replace(',', '') : '–';
const fdy = s => fd(s, {day: 'numeric', month: 'short', year: 'numeric'});
const T = (k, txt) => `<button class="term" data-term="${k}">${esc(txt || G[k].label)}</button>`;
const bumpy = v => v == null ? '–' : v < 0.10 ? 'Calm' : v < 0.18 ? 'Moderate' : 'Bumpy';
const SICON = {
  quality: '<path d="M12 3l7 6-7 12-7-12z"/><path d="M5 9h14"/>',
  earnings: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
  trend: '<path d="M4 17l6-6 4 4 6-8"/><path d="M15 7h5v5"/>',
  positioning: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>'};
const sic = (r, extra = '') => `<svg class="sicon" viewBox="0 0 24 24" aria-hidden="true" style="color:var(--r-${r});${extra}">${SICON[r]}</svg>`;
const icon = {
  sun: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12l5 5 9-10"/></svg>',
  moon: '<svg viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9M10 20a2 2 0 0 0 4 0"/></svg>',
  pulse: '<svg viewBox="0 0 24 24"><path d="M3 12h4l3-7 4 14 3-7h4"/></svg>',
  star: '<svg viewBox="0 0 24 24"><path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/></svg>',
  chev: '<span class="chev">›</span>',
};
const chip = {
  done: d => `<span class="chip done">${icon.check}Done · ${esc(fd(d))}</span>`,
  planned: d => `<span class="chip planned">${icon.clock}Planned · ${esc(fd(d))} 10:00</span>`,
  morning: () => `<span class="chip done">${icon.check}Today’s 10:00 open</span>`,
  when: c => c.morning ? chip.morning() : chip.planned(c.orderDay),
  now: t => `<span class="chip now"><span class="dot"></span>During trading${t ? ' · ' + esc(t) : ''}</span>`,
  phase: p => p === 'live' ? '<span class="chip live">Live</span>' : '<span class="chip replay">Simulated</span>',
};

/* ---------- Sydney clock: market timing ---------- */
function sydNow(){
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-AU', {timeZone: 'Australia/Sydney', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', weekday: 'short', hour12: false}).formatToParts(new Date()).map(x => [x.type, x.value]));
  const date = `${p.year}-${p.month}-${p.day}`;
  return {date, mins: (+p.hour % 24) * 60 + +p.minute, wd: D(date).getUTCDay()};
}
const isWeekday = s => {const w = D(s).getUTCDay();return w > 0 && w < 6};
// ASX public holidays (market closed) and early closes (2:10pm). Source: ASX trade calendar.
const ASX_CLOSED = {'2026-12-25': 'Christmas Day', '2026-12-28': 'Boxing Day', '2027-01-01': 'New Year’s Day', '2027-01-26': 'Australia Day',
  '2027-03-26': 'Good Friday', '2027-03-29': 'Easter Monday', '2027-04-26': 'Anzac Day', '2027-06-14': 'King’s Birthday',
  '2027-12-27': 'Christmas Day', '2027-12-28': 'Boxing Day'};
const ASX_EARLY = {'2026-12-24': 850, '2026-12-31': 850, '2027-12-24': 850, '2027-12-31': 850};
const isTradingDay = s => isWeekday(s) && !ASX_CLOSED[s];
const addDays = (s, n) => {const d = D(s);d.setUTCDate(d.getUTCDate() + n);return d.toISOString().slice(0, 10)};
function nextTradingDay(s){let d = addDays(s, 1);while(!isTradingDay(d)) d = addDays(d, 1);return d}
function clock(){
  const n = sydNow(), wk = isTradingDay(n.date), close = ASX_EARLY[n.date] || 970;
  let state;
  if(!wk) state = ASX_CLOSED[n.date] ? 'holiday' : 'weekend';
  else if(n.mins < 600) state = 'pre';
  else if(n.mins < close) state = 'open';
  else state = S.last_date >= n.date ? 'evening' : 'post';
  const nextOpen = (wk && n.mins < 600) ? n.date : nextTradingDay(n.date);
  // Orders planned last night fill at today's 10:00 open. Until tonight's run makes new plans,
  // the "planned" list is this morning's trades, not tomorrow's.
  const morning = wk && n.mins >= 600 && !(S.last_date >= n.date);
  const orderDay = morning ? n.date : nextOpen;
  return {...n, state, nextOpen, morning, orderDay, holiday: ASX_CLOSED[n.date] || null, early: ASX_EARLY[n.date] ? '2:10pm' : null};
}

/* ---------- one track record per model ----------
   Simulated past (history.json, each model's current rules since 2018) joined to live results
   (summary.json from the live start). Every performance number on every screen comes from here. */
let H = null, REC = null;
const PERIODS_R = [['W', 'Week'], ['M', 'Month'], ['Y', '1Y'], ['2Y', '2Y'], ['3Y', '3Y'], ['4Y', '4Y'], ['5Y', '5Y'], ['C', 'Custom']];
const FRESH = () => UI.mode === 'fresh';
const PERIODS_F = [['S', 'Since start'], ['W', 'Week'], ['M', 'Month'], ['Y', '1Y'], ['C', 'Custom']];
const periods = () => FRESH() ? PERIODS_F : PERIODS_R;
const DPATH = () => FRESH() ? 'data/fresh/' : 'data/';
const PNAME = {S: 'since the fresh start', W: 'week', M: 'month', Y: '12 months', '2Y': '2 years', '3Y': '3 years', '4Y': '4 years', '5Y': '5 years'};
function buildFresh(){
  const be = S.benchmark.equity || [], dates = be.map(e => e[0]);
  REC = {dates, liveIdx: 0, index: be.map(e => e[1]), models: {}};
  for(const m of S.models){const mp = Object.fromEntries((m.equity || []).map(e => [e[0], e[1]]));let last = S.start_cash;
    REC.models[m.id] = dates.map(d => (last = mp[d] ?? last))}
  rollCache.clear();
}
function buildRecord(){
  if(FRESH()) return buildFresh();
  const cut = H.dates.findIndex(d => d >= S.live_start), n = cut < 0 ? H.dates.length : cut;
  const liveDates = S.benchmark.equity.filter(e => e[0] >= S.live_start).map(e => e[0]);
  const chain = (hist, eq) => {
    const out = hist.slice(0, n), pre = eq.filter(e => e[0] < S.live_start).at(-1), mp = Object.fromEntries(eq);
    const base = out.at(-1), b0 = pre ? pre[1] : S.start_cash;
    for(const d of liveDates){const v = mp[d];out.push(v == null ? out.at(-1) : base * v / b0)}
    return out;
  };
  REC = {dates: H.dates.slice(0, n).concat(liveDates), liveIdx: n, index: chain(H.index, S.benchmark.equity), models: {}};
  for(const m of S.models) if(H.models[m.id]) REC.models[m.id] = chain(H.models[m.id].values, m.equity);
  rollCache.clear();
}
function at(date){let lo = 0, hi = REC.dates.length - 1, r = -1;while(lo <= hi){const mid = (lo + hi) >> 1;if(REC.dates[mid] <= date){r = mid;lo = mid + 1}else hi = mid - 1}return r}
function shiftBack(s, p){const d = D(s);if(p === 'W') d.setUTCDate(d.getUTCDate() - 7);else if(p === 'M') d.setUTCMonth(d.getUTCMonth() - 1);else d.setUTCFullYear(d.getUTCFullYear() - (p === 'Y' ? 1 : +p[0]));return d.toISOString().slice(0, 10)}
function liveDays(){return REC ? REC.dates.length - REC.liveIdx - (FRESH() ? 1 : 0) : 0}
/* A window is measured from the close before it starts (b) to its last close (e). */
function win(p = UI.period){
  if(!REC) return null;
  let e = REC.dates.length - 1, b;
  if(p === 'S'){b = 0}
  else if(p === 'C'){e = at(UI.custom.to);b = at(addDays(UI.custom.from, -1))}
  else b = at(shiftBack(REC.dates[e], p));
  if(b < 0 || e <= b) return null;
  const live = Math.max(0, e - Math.max(b, REC.liveIdx - 1));
  return {p, b, e, days: e - b, live, from: REC.dates[b + 1], to: REC.dates[e]};
}
function stats(arr, w){
  if(!arr) return {ret: null, dd: null, vol: null, end: null};
  const v0 = arr[w.b];let peak = v0, dd = 0, prev = v0;const rs = [];
  for(let i = w.b + 1;i <= w.e;i++){const v = arr[i];peak = Math.max(peak, v);dd = Math.min(dd, v / peak - 1);rs.push(v / prev - 1);prev = v}
  const mean = rs.reduce((a, c) => a + c, 0) / rs.length;
  const vol = rs.length > 9 ? Math.sqrt(rs.reduce((a, c) => a + (c - mean) ** 2, 0) / (rs.length - 1) * 252) : null;
  const ret = arr[w.e] / v0 - 1;
  return {ret, dd, vol, end: S.start_cash * (1 + ret)};
}
function perf(w){
  const I = stats(REC.index, w);
  const ms = S.models.map(m => {const x = stats(REC.models[m.id], w);return {m, ...x, vs: x.ret == null ? null : x.ret - I.ret}});
  return {I, ms};
}
/* How often a model beat the index over every window of the same length in the record. */
const rollCache = new Map();
function rolling(id, w){
  const L = w.days, k = id + ':' + L;if(rollCache.has(k)) return rollCache.get(k);
  const v = REC.models[id], I = REC.index, N = REC.dates.length, step = L >= 60 ? 5 : 1;let r = null;
  if(v && N - 1 - L >= 0){
    const diffs = [];for(let s = 0;s + L < N;s += step) diffs.push((v[s + L] / v[s]) - (I[s + L] / I[s]));
    if(diffs.length >= 5){diffs.sort((a, c) => a - c);r = {wins: diffs.filter(x => x > 0).length, n: diffs.length, worst: diffs[0], best: diffs.at(-1), median: diffs[diffs.length >> 1]}}
  }
  rollCache.set(k, r);return r;
}
const spanName = w => w.p === 'C' || w.p === 'S' ? `${w.days} trading days` : PNAME[w.p];
const winName = w => w.p === 'C' || w.p === 'S' ? `${w.days}-trading-day` : {W: 'one-week', M: 'one-month', Y: '12-month', '2Y': 'two-year', '3Y': 'three-year', '4Y': 'four-year', '5Y': 'five-year'}[w.p];
const plabel = w => w.p === 'S' ? `since the fresh start on ${fd(REC.dates[0])}` : w.p === 'C' ? `from ${fd(w.from)} to ${fd(w.to)}` : `over the past ${PNAME[w.p]}`;
const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
function tag(w){
  if(w.live === 0) return `<button class="chip replay term" data-term="simulated" style="text-decoration:none">Simulated</button>`;
  if(w.live >= w.days) return `<button class="chip live term" data-term="live" style="text-decoration:none">Live</button>`;
  return `<button class="chip replay term" data-term="simulated" style="text-decoration:none">Simulated · ${w.live} of ${w.days} days live</button>`;
}
const tens = r => Math.round(r.wins / r.n * 10);
function luckLine(id, w){
  const r = rolling(id, w);if(!r) return '';
  return `beat it ${tens(r)} in 10 over any ${spanName(w)}`;
}
function picker(){
  const p = UI.period, lo = REC.dates[1], hi = REC.dates.at(-1);
  return `<div class="seg small period" role="tablist" aria-label="Period">${periods().map(([k, l]) => `<button class="${k === p ? 'on' : ''}" data-fn="setPeriod" data-arg="${k}" aria-pressed="${k === p}">${l}</button>`).join('')}</div>
   ${p === 'C' ? `<div class="custom"><label>From <input type="date" data-cust="from" value="${UI.custom.from}" min="${lo}" max="${hi}"></label><label>To <input type="date" data-cust="to" value="${UI.custom.to}" min="${lo}" max="${hi}"></label></div>` : ''}`;
}
const noWin = () => FRESH() && REC.dates.length < 2 ? `<div class="card empty"><b>${clock().morning ? 'The first trades were made this morning' : 'The fresh start hasn’t traded yet'}</b>Every model placed its first orders on ${fd(REC.dates[0])}’s close. ${clock().morning ? 'They filled at today’s 10:00 open; results appear after tonight’s check (about 7:30pm).' : 'They fill at the next 10am open, and results appear after that day’s close.'}</div>` : `<div class="card empty"><b>No record for that period</b>The ${FRESH() ? 'fresh start began' : 'track record starts'} on ${fd(REC.dates[0])}. Pick a shorter period or later dates.</div>`;
function trio(r, i){return `<div class="trio"><div><span class="k">This model</span><span class="v ${cls(r)}">${pct(r)}</span></div><div><span class="k">${T('index', 'Index fund')}</span><span class="v">${pct(i)}</span></div><div><span class="k">${T('vsIndex', 'Difference')}</span><span class="v ${cls(r - i)}">${pts(r - i)}</span></div></div>`}
function liveLine(offset){return {id: 'liveLine', afterDraw(ch){
  const i = REC.liveIdx - offset;if(i < 1 || i >= ch.data.labels.length) return;
  const x = ch.scales.x.getPixelForValue(i), {top, bottom} = ch.chartArea, c = ch.ctx, ac = cssv('--accent');
  c.save();c.strokeStyle = ac;c.setLineDash([4, 4]);c.beginPath();c.moveTo(x, top);c.lineTo(x, bottom);c.stroke();
  c.setLineDash([]);c.fillStyle = ac;c.font = '600 11px Inter, sans-serif';c.fillText('Live from here', x + 5, top + 12);c.restore()}}}
const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
function valueChart(el, w, series){
  const labels = REC.dates.slice(w.b, w.e + 1), ink = cssv('--muted'), line = cssv('--line');
  const ds = series.map(s => ({label: s.label, data: s.arr.slice(w.b, w.e + 1).map(v => v / s.arr[w.b] * S.start_cash), borderColor: s.color, borderDash: s.dash ? [5, 4] : undefined, borderWidth: 2, pointRadius: 0, tension: 0.1}));
  charts.push(new Chart(el, {type: 'line', data: {labels: labels.map(d => w.days > 200 ? fd(d, {month: 'short', year: '2-digit'}) : fd(d, {day: 'numeric', month: 'short'})), datasets: ds},
    options: {maintainAspectRatio: false, animation: false, interaction: {mode: 'index', intersect: false},
      plugins: {legend: {position: 'bottom', labels: {boxWidth: 12, font: {size: 11}, color: ink}}, tooltip: {callbacks: {label: c => `${c.dataset.label}: ${money(c.parsed.y)}`}}},
      scales: {x: {ticks: {maxTicksLimit: 4, autoSkipPadding: 16, color: ink, maxRotation: 0}, grid: {display: false}}, y: {ticks: {color: ink, callback: v => '$' + (v / 1000).toFixed(v >= 100000 ? 0 : 1) + 'k'}, grid: {color: line}}}},
    plugins: [liveLine(w.b)]}));
}
const isTwin = m => {
  if(m.profile !== 'reactive') return false;
  const b = S.models.find(x => x.role === m.role && x.profile === 'balanced');
  return b && b.metrics.equity === m.metrics.equity && b.metrics.trades === m.metrics.trades;
};
const mname = m => `${SS[m.role]} · ${RISK[m.profile]}`;
const color = r => getComputedStyle(document.documentElement).getPropertyValue('--r-' + r).trim();

/* ---------- loading ---------- */
async function getJSON(u){const r = await fetch(u, {cache: 'no-store'});if(!r.ok) throw new Error(u + ' ' + r.status);return r.json()}
async function model(id){const k = UI.mode + ':' + id;if(!cache[k]) cache[k] = getJSON(`${DPATH()}models/${encodeURIComponent(id)}.json`);return cache[k]}
async function all(){if(!ALL) ALL = Promise.all(S.models.map(m => model(m.id)));return ALL}
function fixPeriod(){
  if(!periods().some(([k]) => k === UI.period)) UI.period = FRESH() ? 'S' : 'Y';
  if(!UI.custom.to || UI.custom.to > REC.dates.at(-1) || UI.custom.from < REC.dates[0]) UI.custom = {from: FRESH() ? REC.dates[0] : shiftBack(REC.dates.at(-1), 'Y'), to: REC.dates.at(-1)};
  modeBtn();
}
function modeBtn(){const b = $('#modebtn');if(!b) return;b.textContent = FRESH() ? 'Fresh start' : 'Track record';b.dataset.fn = 'toggleMode';
  b.title = FRESH() ? 'Showing portfolios that started with $10,000 when you started following. Tap for the long track record.' : 'Showing portfolios built up since 2018. Tap for portfolios that started fresh with $10,000.';
  b.classList.toggle('on', FRESH())}
async function switchMode(){
  UI.mode = FRESH() ? 'record' : 'fresh';store.set('mode', UI.mode);ALL = null;
  try{S = await getJSON(DPATH() + 'summary.json')}catch(e){UI.mode = 'record';store.set('mode', 'record');S = await getJSON('data/summary.json')}
  buildRecord();UI.period = FRESH() ? 'S' : 'Y';store.set('period', UI.period);fixPeriod();route(true);
}
async function load(){
  if(FRESH()){try{S = await getJSON('data/fresh/summary.json')}catch(e){UI.mode = 'record';store.set('mode', 'record')}}
  if(!FRESH()) try{S = await getJSON('data/summary.json')}catch(e){
    $('#app').innerHTML = `<div class="card empty"><b>Couldn’t load Tideline’s data.</b>Check your connection and pull down to refresh. If it keeps happening, the evening job may have failed; see the Actions tab on GitHub.</div>`;return}
  try{M = await getJSON('data/macro.json')}catch(e){M = {}}
  try{THEMES = await getJSON('data/themes.json')}catch(e){THEMES = {}}
  try{H = await getJSON('data/history.json');buildRecord()}catch(e){H = null;REC = null}
  if(!REC){$('#app').innerHTML = `<div class="card empty"><b>Couldn’t load the track record.</b>The file data/history.json is missing or unreadable. It’s rebuilt every Saturday; if it keeps happening, check the Actions tab on GitHub.</div>`;return}
  fixPeriod();
  window.addEventListener('hashchange', route);route();
}

/* ---------- top bar freshness ---------- */
function fresh(){
  const c = clock(), N = M.news_watch;
  let h;
  if(c.state === 'open' && N && N.date === c.date && N.prices_as_of) h = `<button class="chip now term" data-term="delayed"><span class="dot"></span>Prices ~20 min old · ${esc(N.prices_as_of)}</button>`;
  else h = `<button class="chip term" data-term="closing" style="text-decoration:none">Closing prices · ${esc(fd(S.last_date))}</button>`;
  return h + (S.data_source !== 'live' ? ' <span class="chip sell">Test data</span>' : '');
}
function bellBtn(){const b = $('#bell');if(b) b.innerHTML = icon.bell}

/* ---------- model health ---------- */
async function health(){
  let H;
  try{H = await getJSON(DPATH() + 'health.json')}catch(e){$('#app').innerHTML = `<div class="card empty"><b>Model health isn’t ready yet.</b>It’s written after each evening check (about 7:30pm).</div>${foot()}`;return}
  const pc = (v, d = 0) => v == null ? '–' : upct(v, d), sgn = v => v == null ? '–' : `<span class="${cls(v)}">${v >= 0 ? '+' : '−'}${upct(v, 1)}</span>`;
  const line = (st, label) => !st || !st.n ? `<span class="muted">${label}: no sales yet</span>`
    : `${label}: <b>${st.n}</b> sales, <b>${pc(st.win_rate)}</b> at a profit, average ${sgn(st.avg_pct)}${st.quick_n ? ` · ${st.quick_n} sold within a week (${pc(st.quick_win_rate)} profitable)` : ''}`;
  const badge = m => m.status === 'watch' ? '<span class="chip sell">Watch</span>' : m.status === 'ok' ? '<span class="chip done">On track</span>' : '<span class="chip">Too early</span>';
  const ms = [...H.models].filter(m => !m.id.endsWith('reactive')).sort((a, b) => (b.flags.length - a.flags.length) || store.get('follows', []).includes(b.id) - store.get('follows', []).includes(a.id));
  const mm = id => S.models.find(m => m.id === id) || {id, role: id.split('-')[0]};
  const modelRow = m => `<details class="x"><summary><span class="main grow"><span class="t">${sic(m.role, 'width:14px;height:14px;vertical-align:-2px')} ${esc(mname(mm(m.id)))} ${badge(m)}</span>
      <span class="d" style="display:block">${m.flags.length ? esc(m.flags[0]) : m.live.n ? line(m.live, 'Live') : `Live since ${fd(H.live_start)} · ${m.live.n} closed sales so far (needs ${H.min_n} to compare with history)`}</span></span>${icon.chev}</summary>
    <div style="padding:4px 16px 14px">
      ${m.flags.length > 1 ? `<ul class="small" style="margin:6px 0">${m.flags.map(f => `<li>${esc(f)}</li>`).join('')}</ul>` : ''}
      <p class="small" style="margin:6px 0">${line(m.live, 'Live')}</p>
      <p class="small muted" style="margin:6px 0">${line(m.history, 'History test (past year)')}</p>
      <p class="small muted" style="margin:6px 0">Worst fall: live ${pc(m.dd_live)} · history ${pc(m.dd_history)}${m.pred_history.n ? ` · ‘Beats the index in 3 months’ came true ${pc(m.pred_history.hit_rate)} of the time in history${m.pred_live.n ? `, ${pc(m.pred_live.hit_rate)} live` : ''}` : ''} · rules version ${esc(m.rules_version)}</p>
      ${m.recent.length ? `<div class="tiny muted" style="margin-top:8px">Latest closed trades</div>${m.recent.map(t => `<div class="row between small" style="padding:3px 0"><span>${esc(t.code)} · ${esc(fd(t.bought))} → ${esc(fd(t.sold))} · ${esc(t.exit === 'stop' ? 'safety sell' : t.exit === 'thesis' ? 'reason broke' : t.exit === 'review' ? 'review' : t.exit)}</span><span class="${cls(t.pnl)}">${money(t.pnl)} (${upct(t.pct, 1)})</span></div>`).join('')}` : ''}
      ${m.skipped.length ? `<div class="tiny muted" style="margin-top:8px">Skipped or cancelled</div>${m.skipped.map(x => `<div class="small" style="padding:2px 0">${esc(x.ticker.replace('.AX', ''))}: ${esc(x.why)}</div>`).join('')}` : ''}
      <p style="margin:8px 0 0"><a href="#/model/${m.id}" class="small">Open the model ›</a></p>
    </div></details>`;
  const ruleRow = r => `<div class="item" style="display:block"><div class="row between"><b class="small">${esc(r.style)} · ${esc(r.exit_name)}</b>${r.history.n && r.history.quick_n >= 5 && (r.history.quick_win_rate || 0) < 0.15 ? '<span class="chip sell">Quick exits rarely win</span>' : ''}</div>
      <div class="small" style="margin-top:4px">${line(r.live, 'Live')}</div><div class="small muted">${line(r.history, 'History')}${r.history.n ? ` · total ${money(r.history.total)}` : ''}</div></div>`;
  let R = null;try{R = (await getJSON('data/reviews.json')).reviews || []}catch(e){R = []}
  const rv = (r, open) => `<details class="x"${open ? ' open' : ''}><summary><span class="main grow"><span class="t">Week to ${esc(fd(r.date))}</span><span class="d" style="display:block">${esc(r.headline || '')}</span></span>${icon.chev}</summary>
     <div style="padding:4px 16px 14px">${r.summary ? `<p class="small">${esc(r.summary)}</p>` : ''}
     ${(r.findings || []).length ? `<div class="tiny muted">What it noticed</div><ul class="small" style="margin:4px 0 8px">${r.findings.map(f => `<li>${esc(f)}</li>`).join('')}</ul>` : ''}
     ${(r.suggestions || []).map(x => `<div class="item" style="display:block;padding:8px 0"><div class="row between"><b class="small">${esc(x.idea)}</b><span class="chip ${x.verdict === 'passed' ? 'done' : x.verdict === 'failed' ? 'sell' : ''}">${esc({passed: 'Passed the test', failed: 'Failed the test', untested: 'Not tested yet', mixed: 'Mixed result'}[x.verdict] || x.verdict || '')}</span></div>
        ${x.why ? `<div class="small muted">${esc(x.why)}</div>` : ''}${x.result ? `<div class="small" style="margin-top:4px">${esc(x.result)}</div>` : ''}</div>`).join('')}
     <p class="tiny muted" style="margin:8px 0 0">Written by an AI reviewer that doesn’t run the models. It can only suggest and test; nothing changes unless you approve it.</p></div></details>`;
  const reviewCard = `<div class="card tight"><h3>Weekly review</h3>${R.length ? R.slice().reverse().slice(0, 6).map((r, i) => rv(r, i === 0)).join('') : '<p class="small muted" style="padding:0 16px 12px">The first review runs on Saturday morning, after the weekly retrain.</p>'}</div>`;
  $('#app').innerHTML = `<a class="back" href="#/compare">‹ Compare</a>
   <div class="pagehead"><h2>Model health</h2><p class="small muted">A daily check of what the models actually did, written after each evening check (last: ${esc(fd(H.as_of))}). It only reports; it never changes a rule. Live results are compared with each model’s history test of the same rules, so a rule that has stopped working shows up early.${H.watch ? ` <b>${H.watch} model${H.watch > 1 ? 's' : ''} to watch.</b>` : ''}</p></div>
   ${reviewCard}<div class="cols"><div><div class="card tight"><h3>Each model</h3>${ms.map(modelRow).join('')}</div></div>
   <div><div class="card tight"><h3>Each sell rule</h3><p class="tiny muted" style="padding:0 16px">Grouped across Careful, Middle and Bold. Sells that rarely win, especially within a week of buying, are where to look for better rules.</p>${H.rules.filter(r => r.history.n || r.live.n).map(ruleRow).join('')}</div>
   <div class="card"><h3>How to read this</h3><p class="small">One week of live trades is mostly luck, so a model is only compared with its history after ${H.min_n} live sales. “Watch” means live results have fallen clearly behind what the history test promised. That’s a prompt to test a change on history, not a reason to change anything straight away.</p></div></div></div>${foot()}`;
}

/* ---------- router ---------- */
function route(keep){
  const h = location.hash.replace(/^#\/?/, ''), [k, a, b] = h.split('/');
  const tab = {'': 'today', compare: 'compare', training: 'compare', health: 'compare', mine: 'mine', model: 'mine', trade: 'mine', plan: 'today', market: 'market'}[k] || '';
  document.querySelectorAll('#nav a').forEach(x => x.classList.toggle('on', x.dataset.k === tab));
  charts.forEach(c => c.destroy());charts = [];
  closeSheet();bellBtn();
  const v = {'': today, compare, training, health, mine, market, about, model: () => modelView(a, b), trade: () => tradeView(a, b), plan: () => planView(a, b, h.split('/')[3])}[k] || today;
  Promise.resolve().then(v).catch(err => {$('#app').innerHTML = `<div class="card empty"><b>Something went wrong showing this page.</b>${esc(err.message)}</div>`});
  if(keep !== true) window.scrollTo(0, 0);
}
const foot = () => `<div class="foot"><div style="margin-bottom:8px">${S ? fresh() : ''}</div>A learning tool, not financial advice. No real money moves.<br><a href="#/about">How it works</a> · <a href="#/about/terms">What the words mean</a></div>`;

/* ================= TODAY ================= */
function statusCard(){
  const c = clock(), lv = liveDays(), no = fd(c.nextOpen);
  const msgs = {
    holiday: [`Market closed for ${c.holiday || 'a public holiday'}`, `The ASX is shut today. Plans from the last trading day fill at <b>${no}, 10:00</b>. Nothing changes until then.`, icon.moon],
    weekend: ['Market closed for the weekend', `Plans made on Friday evening fill at <b>${no}, 10:00</b>. Nothing changes until then.`, icon.moon],
    pre: ['Market opens at 10:00', `Last night’s plans fill at the open. There’s still time to read them first.`, icon.clock],
    open: ['Market open', `The “+ news” models are watching announcements and headlines. Everyone else decides tonight.`, icon.pulse],
    post: ['Market closed', `Tonight’s review runs after about 7:30pm. New plans will fill at <b>${no}, 10:00</b>.`, icon.moon],
    evening: ['Tonight’s plans are set', `Anything planned fills at <b>${no}, 10:00</b>. You have until then to read the reasons.`, icon.check],
  }[c.state];
  const step = {pre: -1, open: 1, post: 2, evening: 3, weekend: 4, holiday: 4}[c.state];
  const tl = [['10:00', 'Open: plans fill'], ['During', 'News models act'], ['4:10pm', 'Close'], ['~7:30pm', 'Review: new plans']]
    .map(([t, l], i) => `<div class="${i < step ? 'past' : ''} ${i === step || (step === 4 && i === 0) || (step === -1 && i === 0) ? 'cur' : ''}">${t}<br>${l}</div>`).join('');
  const live = FRESH() ? (lv <= 0 ? `<hr><p class="small" style="margin:0"><span class="chip live">Fresh start</span> ${c.morning ? 'each model started with $10,000 and made its first trades at <b>today’s</b> 10:00 open. Its portfolio updates after tonight’s check.' : `every model holds $10,000 in cash. Its first orders fill at the open on <b>${fd(c.orderDay)}</b>; results appear after that day’s close.`}</p>` : `<hr><p class="small" style="margin:0"><span class="chip live">Fresh start</span> day ${lv}. Everything in this mode is live.</p>`)
   : lv === 0
    ? `<hr><p class="small" style="margin:0"><span class="chip live">Live</span> results start with the open on <b>${fd(isWeekday(S.live_start) ? S.live_start : nextTradingDay(S.live_start))}</b>. Until then every number here is ${T('simulated', 'simulated')}: today’s rules run on past prices.</p>`
    : lv < 20 ? `<hr><p class="small" style="margin:0"><span class="chip live">Live</span> day ${lv}. Each number says how much of its period is live; the rest is ${T('simulated', 'simulated')}.</p>` : '';
  return `<div class="card"><div class="status ${c.state === 'open' ? 'open' : ''}"><div class="icon">${msgs[2]}</div><div><b class="ttl">${msgs[0]}</b><span class="small muted">${msgs[1]}</span></div></div><div class="timeline">${tl}</div>${live}</div>`;
}
function headline(w){
  const {I, ms} = perf(w), tot = ms.length;
  const beat = ms.filter(x => x.vs > 0).sort((a, b) => b.vs - a.vs);
  let s = `${cap(plabel(w))}, the ${T('index', 'index fund')} (the tideline) turned $10,000 into <b>${money(I.end)}</b> (${pct(I.ret)}). `;
  if(beat.length === 0) s += `<b>None of the ${tot} models finished above it.</b> `;
  else if(beat.length <= 2) s += `<b>Only ${beat.length === 1 ? 'one' : 'two'} of ${tot} models finished above it:</b> ${beat.map(x => `<a href="#/model/${x.m.id}">${esc(mname(x.m))}</a> (${pct(x.ret)})`).join(' and ')}. `;
  else s += `<b>${beat.length} of ${tot} models finished above it</b>, led by <a href="#/model/${beat[0].m.id}">${esc(mname(beat[0].m))}</a> (${pct(beat[0].ret)}). `;
  const cons = ms.filter(x => x.m.profile === 'conservative'), bold = ms.filter(x => x.m.profile === 'aggressive');
  s += `Careful models had the gentlest ride (${T('drop', 'worst drops')} up to ${upct(Math.min(...cons.map(x => x.dd)))}); Bold ones fell as much as ${upct(Math.min(...bold.map(x => x.dd)))}.`;
  const lucky = beat[0] ? rolling(beat[0].m.id, w) : null;
  const note = lucky ? `<p class="small muted" style="margin:10px 0 0">One period can flatter a lucky start. Over every ${winName(w)} window since ${REC.dates[0].slice(0, 4)}, ${esc(mname(beat[0].m))} beat the index fund ${tens(lucky)} times in 10. ${T('startDate', 'Why the start date matters')}</p>` : '';
  return `<p class="lead">${s}</p>${beat.some(x => x.m.role === 'quality') ? `<p class="small muted" style="margin:10px 0 0">Quality &amp; Value is flattered most: its past uses today’s company figures.</p>` : ''}${note}`;
}
function riskSeg(cur, fn){return `<div class="seg" role="tablist">${['conservative', 'balanced', 'aggressive', 'reactive'].map(p => `<button class="${p === cur ? 'on' : ''}" data-fn="${fn}" data-arg="${p}">${RISK[p]}</button>`).join('')}</div>`}
function stylesCard(w){
  const r = UI.risk, {I, ms} = perf(w);
  const rows = ms.filter(x => x.m.profile === r).sort((a, b) => (b.vs ?? -9) - (a.vs ?? -9));
  const scale = Math.max(0.02, ...rows.map(x => Math.abs(x.vs || 0)));
  const twin = r === 'reactive' && rows.every(x => isTwin(x.m));
  const body = rows.map(x => {
      const wd = Math.abs(x.vs || 0) / scale * 50, luck = luckLine(x.m.id, w);
      return `<div class="style-row" data-href="#/model/${x.m.id}"><div class="name">${sic(x.m.role)}${esc(SS[x.m.role])}</div>
        <div class="val ${cls(x.ret)}">${pct(x.ret)}</div>
        <div class="bar" title="vs index fund"><span class="zero" style="left:50%"></span><i style="${x.vs >= 0 ? 'left:50%' : 'right:50%'};width:${wd}%;background:${x.vs >= 0 ? 'var(--good)' : 'var(--bad)'}"></i></div>
        <div class="sub">Index ${pct(I.ret)} · <b class="${cls(x.vs)}">${pts(x.vs)}</b> · ${T('drop', 'worst drop')} ${upct(x.dd)}${luck ? ` · ${luck}` : ''}</div></div>`}).join('');
  return `<div class="card tight"><div style="padding:10px 16px 12px" class="stack">
      <div class="row between"><h3 style="margin:0">Which style is working?</h3><span class="small muted">${T('risk', 'Risk')}</span></div>
      ${riskSeg(r, 'setRisk')}
      <div class="tiny muted">${cap(plabel(w))} · each model, then the ${T('index', 'index fund')}, then the difference. Green bars finished above the line.</div>
      ${twin ? `<div class="tiny muted">The “+ news” models match their Middle twins until they make a ${T('newsTrade', 'news trade')}: news reactions can’t be simulated on the past.</div>` : ''}
    </div>${body}</div>`;
}
function mineCard(){
  const id = store.get('mine', null);
  if(follows().length) return '';   // followed models already lead every card on Today
  if(!id) return `<div class="card"><h3>${icon.star.replace('<svg', '<svg width="16" height="16" style="stroke:var(--accent);fill:none;stroke-width:2"')} Follow some models</h3><p class="small muted">Star the models you want to keep an eye on. Their plans, moves and results will lead every card on this page. It’s a bookmark, not a recommendation.</p><a class="btn" href="#/mine">Choose models</a></div>`;
  const m = S.models.find(x => x.id === id);if(!m) return '';
  return `<div class="card" id="minecard"><div class="row between"><h3 style="margin:0">My pick</h3><a href="#/model/${m.id}" class="small">Open ›</a></div>
    <div class="row" style="margin-top:8px">${sic(m.role)}<b>${esc(mname(m))}</b><span class="grow"></span>${(() => {const w = win();if(!w) return '';const x = perf(w).ms.find(z => z.m.id === m.id);return `<b class="num ${cls(x.vs)}" title="vs index fund, ${esc(plabel(w))}">${pts(x.vs)}</b>`})()}</div>
    <div id="mineplan" class="small muted" style="margin-top:8px">Loading its plan…</div></div>`;
}
async function fillMine(){
  const id = store.get('mine', null), el = $('#mineplan');if(!id || !el) return;
  const d = await model(id), T_ = d.tracking || {}, po = T_.pending_orders || [], last = d.txns.at(-1), c = clock();
  const plan = po.length ? po.map(o => `<div class="row" style="margin:6px 0"><span class="chip ${o.side}">${o.side === 'buy' ? 'Buy' : 'Sell'}</span><b>${esc(o.code)}</b><span class="grow small muted">${esc(o.name)}${sizeText(o) ? ' · ' + esc(sizeText(o)) : ''}</span>${chip.when(c)}</div>`).join('')
    : `<p style="margin:0">Nothing planned for ${fd(c.orderDay)}. Next ${T('review', 'full review')} in ${T_.next_review_in_days ?? '–'} trading day${T_.next_review_in_days === 1 ? '' : 's'}.</p>`;
  el.innerHTML = plan + (last ? `<hr><a class="item" style="padding:0;border:0" href="#/trade/${d.id}/${encodeURIComponent(last.id)}"><span class="code">${esc(last.code)}</span><span class="main"><span class="t">Latest: ${last.side === 'buy' ? 'bought' : 'sold'} ${esc(last.name)}</span><span class="d" style="display:block">${esc(firstSentence(last.summary))}</span></span>${icon.chev}</a>` : '');
}
function sizeText(o){
  if(o.side === 'sell'){
    if(o.shares == null) return '';
    return `Sell all ${o.shares} shares${o.amount ? ` · about ${money(o.amount)}` : ''}${o.last_close ? ` at last close ${price(o.last_close)}` : ''}`;
  }
  if(o.amount == null) return '';
  return `Parcel about ${money(o.amount)}${o.est_shares ? ` · ~${o.est_shares} shares at last close ${price(o.last_close)}` : ''}`;
}
function fillFor(mid, code, side){
  const N = M.news_watch;if(!N || N.date !== clock().date) return null;
  return (N.open_fills || []).find(f => f.mode === UI.mode && f.model === mid && f.code === code && f.side === side) || null;
}
function fillsOf(mid){
  const N = M.news_watch, c = clock();if(!N || N.date !== c.date || !c.morning) return [];
  return (N.open_fills || []).filter(f => f.mode === UI.mode && (!mid || f.model === mid));
}
const fillLine = f => f && f.skipped ? `<span class="size skip">Skipped: opened at ${price(f.open)}, ${upct(f.gap, 0)} above the ${price(f.prev_close)} close. The price-jumped rule doesn’t chase; it re-checks tonight.</span>` : f ? `<span class="size fill">${f.side === 'buy' ? 'Bought' : 'Sold'} at the open: ${f.shares} × ${price(f.fill_price)} = ${money(f.value)} ${f.side === 'buy' ? '+' : '−'} $2 brokerage <span class="muted">(delayed price; final price checked after the close)</span></span>` : '';
const sizeLine = o => {const t = sizeText(o);return t ? `<span class="size">${esc(t)}</span>` : ''};
function firstSentence(s){s = String(s || '');const i = s.search(/[.!?](\s|$)/);return i > 0 ? s.slice(0, i + 1) : s}
function nextCard(){return `<div class="card tight" id="nextcard"><h3>Next at the open</h3><div class="empty" style="padding:14px">Loading all 16 plans…</div></div>`}
function movesCard(){return `<div class="card tight" id="movescard"><h3>Latest moves</h3><div class="empty" style="padding:14px">Loading…</div></div>`}
async function fillAll(){
  const ds = await all(), c = clock();if(!$('#nextcard')) return;
  const plans = [];
  const real = ds.filter(d => !isTwin(S.models.find(m => m.id === d.id)));
  const real_ = real;
  real_.filter(d => styOk(d.id)).forEach(d => (d.tracking?.pending_orders || []).forEach(o => plans.push({d, o})));
  real_.filter(d => styOk(d.id)).forEach(d => (d.tracking?.holdings || []).filter(h => h.pending_sell && !(d.tracking.pending_orders || []).some(o => o.code === h.code)).forEach(h => plans.push({d, o: {side: 'sell', code: h.code, name: h.name, shares: h.shares, amount: h.value, last_close: h.last, summary: 'Selling at the next open.'}})));
  const reviews = ds.map(d => ({d, n: d.tracking?.next_review_in_days})).filter(x => x.n != null).sort((a, b) => a.n - b.n);
  const soonest = reviews.length ? reviews.filter(x => x.n === reviews[0].n) : [];
  $('#nextcard').innerHTML = `<h3>${c.morning ? 'This morning’s trades' : 'Next at the open'} <span class="grow"></span>${chip.when(c)}</h3>${c.morning ? `<div class="tiny muted" style="padding:0 16px 6px">These were planned last night and bought at today’s open. New plans for ${esc(fd(c.nextOpen))} appear after tonight’s check (about 7:30pm).</div>` : ''}${styFilter()}` + (noFollow() ? noFollow() : plans.length
    ? (() => {
        const groups = [];plans.forEach(p => {let g = groups.find(x => x.d.id === p.d.id);if(!g) groups.push(g = {d: p.d, items: []});g.items.push(p.o)});
        const open = store.get('nextOpenGroups', []);
        return groups.map(({d, items}) => {
          const mm = S.models.find(m => m.id === d.id);
          const nb = items.filter(o => o.side === 'buy').length, ns = items.length - nb;
          const fills = items.map(o => fillFor(d.id, o.code, o.side)).filter(f => f && !f.skipped);
          const spent = fills.filter(f => f.side === 'buy').reduce((a, f) => a + f.total, 0), back = fills.filter(f => f.side === 'sell').reduce((a, f) => a + f.total, 0);
          const amt = c.morning && fills.length ? `${spent ? money(spent) + ' spent' : ''}${spent && back ? ' · ' : ''}${back ? money(back) + ' back' : ''}`
            : (() => {const a = items.filter(o => o.side === 'buy').reduce((t, o) => t + (o.amount || 0), 0);return a ? 'about ' + money(a) + ' to invest' : ''})();
          return `<details class="x grp-trades" data-grp="${d.id}"${open.includes(d.id) ? ' open' : ''}><summary><span class="main grow"><span class="t">${sic(mm.role, 'width:14px;height:14px;vertical-align:-2px')} ${esc(mname(mm))}</span>
            <span class="d" style="display:block">${[nb ? `${nb} buy${nb > 1 ? 's' : ''}` : '', ns ? `${ns} sell${ns > 1 ? 's' : ''}` : '', amt].filter(Boolean).join(' · ')}</span></span>${icon.chev}</summary>
            ${items.map(o => `<a class="item" href="#/plan/${d.id}/${encodeURIComponent(o.code)}/${o.side}"><span class="code">${esc(o.code)}</span><span class="main"><span class="t">${o.side === 'buy' ? 'Buy' : 'Sell'} ${esc(o.name)}</span>${fillFor(d.id, o.code, o.side) ? fillLine(fillFor(d.id, o.code, o.side)) : sizeLine(o)}<span class="d" style="display:block">${esc(firstSentence(o.summary))}</span></span><span class="chip ${o.side}">${o.side === 'buy' ? 'Buy' : 'Sell'}</span></a>`).join('')}</details>`;
        }).join('');
      })()
    : `<div style="padding:4px 16px 14px" class="small"><p>${c.morning ? 'No trades at today’s open.' : `No trades are planned for the ${fd(c.orderDay)} open.`} Models only sell between reviews, and none of their holdings broke a rule.</p>${soonest.length ? `<p class="muted" style="margin:0">Next ${T('review', 'full review')}: ${soonest.slice(0, 4).map(x => esc(mname(S.models.find(m => m.id === x.d.id)))).join(', ')}${soonest.length > 4 ? ` and ${soonest.length - 4} more` : ''}, in ${soonest[0].n} trading day${soonest[0].n === 1 ? '' : 's'}.</p>` : ''}</div>`);
  // latest moves across models, with a "since you last looked" marker
  const seen = store.get('seen', null);
  const tx = [];real.filter(d => styOk(d.id)).forEach(d => d.txns.slice(-12).forEach(t => tx.push({d, t})));
  tx.sort((a, b) => b.t.date.localeCompare(a.t.date) || b.t.id.localeCompare(a.t.id));
  const fresh_ = seen ? tx.filter(x => x.t.date > seen).length : 0;
  const top = tx.slice(0, 6);
  const fl = [];real.filter(d => styOk(d.id)).forEach(d => fillsOf(d.id).filter(f => !f.skipped).forEach(f => fl.push({d, f})));
  const flHtml = fl.slice(0, 8).map(({d, f}) => {const mm = S.models.find(m => m.id === d.id);return `<a class="item" href="#/plan/${d.id}/${encodeURIComponent(f.code)}/${f.side}"><span class="code">${esc(f.code)}</span><span class="main"><span class="t">${f.side === 'buy' ? 'Bought' : 'Sold'} ${f.shares} × ${price(f.fill_price)}</span><span class="d" style="display:block">${esc(mname(mm))}</span><span class="chips">${chip.morning()}</span></span><span class="r">${money(f.total)}</span></a>`}).join('');
  $('#movescard').innerHTML = `<h3>Latest moves${seen && fresh_ ? ` <span class="chip live">${fresh_} new since ${esc(fd(seen))}</span>` : ''}</h3>${styFilter()}` + (noFollow() || (flHtml + top.map(({d, t}) => txItem(d, t, true)).join('')) || '<div class="empty" style="padding:14px">No trades for this style yet.</div>');
  store.set('seen', S.last_date);
}
function txItem(d, t, withModel){
  const m = S.models.find(x => x.id === d.id);
  const verb = t.side === 'buy' ? 'Bought' : 'Sold';
  return `<a class="item" href="#/trade/${d.id}/${encodeURIComponent(t.id)}"><span class="code">${esc(t.code)}</span><span class="main"><span class="t">${verb} ${esc(t.name)}</span>
    <span class="d" style="display:block">${withModel ? esc(mname(m)) + ' · ' : ''}${esc(REASON[t.reason_type] || firstSentence(t.summary))}</span>
    <span class="chips">${t.intraday ? chip.now(t.time) : chip.done(t.date)}${chip.phase(t.phase)}</span></span>
    ${t.pnl != null ? `<span class="r ${cls(t.pnl)}">${pct(t.pnl_pct)}<br><span class="tiny muted">${money(t.pnl)}</span></span>` : icon.chev}</a>`;
}
function newsMini(){
  const N = M.news_watch;if(!N) return '';
  const c = clock(), acts = N.actions || [], today_ = N.date === c.date;
  return `<div class="card"><div class="row between"><h3 style="margin:0">News watch</h3><a class="small" href="#/market">All news ›</a></div>
    <p class="small" style="margin:8px 0 0">${acts.length ? `${acts.length} news reaction${acts.length > 1 ? 's' : ''} ${today_ ? 'today' : 'on ' + fd(N.date)}: ${acts.slice(-2).map(a => `${esc(a.action)} <b>${esc(a.code)}</b>`).join(', ')}.` : `No news reactions ${today_ ? 'today' : 'on ' + fd(N.date)}.`} ${N.shock ? '<span class="chip sell">Market shock rule triggered</span>' : ''}
    <span class="muted">${(N.headlines || []).length} headlines and ${(N.announcements || []).length} announcements checked, last at ${esc(N.checked_at)}.</span></p></div>`;
}

/* ---------- market tiles (Today and News) ---------- */
let MKT_LOADED = '';
async function refreshMarkets(manual){
  const b = document.querySelector('[data-fn="refreshMkts"]');if(b){b.disabled = true;b.textContent = 'Refreshing…'}
  try{const m = await getJSON('data/macro.json');M = m;const n = sydNow();MKT_LOADED = String(Math.floor(n.mins / 60)).padStart(2, '0') + ':' + String(n.mins % 60).padStart(2, '0')}catch(e){MKT_LOADED = 'Refresh failed, try again'}
  const k = (location.hash || '#/').split('/')[1] || '';
  if(['', 'market'].includes(k)) route(true);
}
setInterval(() => {if(document.visibilityState === 'visible' && S && clock().state === 'open') refreshMarkets(false)}, 5 * 60 * 1000);
function spark(v, up){
  if(!v || v.length < 2) return '';
  const lo = Math.min(...v), hi = Math.max(...v), rg = hi - lo || 1, W = 120, H = 30;
  const pts_ = v.map((x, i) => `${(i / (v.length - 1) * W).toFixed(1)},${(H - 2 - (x - lo) / rg * (H - 4)).toFixed(1)}`).join(' ');
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts_}" fill="none" stroke="${up ? 'var(--good)' : 'var(--bad)'}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`;
}
function mktValue(x){
  const n = Number(x.last), nm = x.name || '';
  if(/yield/i.test(nm)) return n.toFixed(2) + '%';
  if(/AUD/i.test(nm)) return n.toFixed(4);
  return n.toLocaleString('en-AU', {maximumFractionDigits: n < 100 ? 2 : 1});
}
function mktShort(nm){return String(nm || '').replace(' (overnight)', '').replace(' (US$/oz)', '').replace(' (US$/bbl)', '').replace(' (US$/lb)', '').replace(' (US$/t)', '')}
function tilesCard(){
  const c = clock(), ms = (M.markets || []).slice(), r = M.rba_cash_rate;
  if(!ms.length) return '';
  const sub = c.state === 'pre' ? 'Overnight moves and last closes' : c.state === 'open' ? 'ASX prices about 20 minutes delayed; refreshed every 10–15 minutes' : 'Where markets last closed';
  const upd = MKT_LOADED ? `Checked ${MKT_LOADED}` : '';
  const first = c.state === 'pre' ? ['^GSPC', 'AUDUSD=X'] : ['^AXJO'];
  ms.sort((a, b) => (first.includes(b.ticker) ? 1 : 0) - (first.includes(a.ticker) ? 1 : 0));
  const tile = x => {
    const live = x.status === 'delayed', t = live && x.as_of ? String(x.as_of).slice(11, 16) : '';
    const day = live ? 'Today' : fd(x.date).split(' ')[0];
    const fresh_ = live ? `<span class="fresh live"><span class="dot"></span>Delayed · ${esc(t)}</span>` : `<span class="fresh">Close · ${esc(fd(x.date))}</span>`;
    return `<div class="tile"><div class="tname">${esc(mktShort(x.name))}</div><div class="tval">${esc(mktValue(x))}</div>
      <div class="tchg ${cls(x.chg_1d)}">${esc(day)} ${pct(x.chg_1d)}</div>${spark(x.spark, (x.spark || []).at(-1) >= (x.spark || [])[0])}
      <div class="tfoot">${fresh_}<span class="tiny muted">3 mo</span></div></div>`;
  };
  const rba = r ? `<div class="tile"><div class="tname">RBA cash rate</div><div class="tval">${esc(r.value)}%</div><div class="tchg">${esc(r.direction || '')}</div>
      <div class="tiny muted" style="margin-top:6px">Was ${esc(r.previous)}% before ${esc(fd(r.date))}</div></div>` : '';
  return `<div class="card" id="tilescard"><div class="row between" style="gap:8px"><div><h3 style="margin:0">Market backdrop</h3><div class="tiny muted">${esc(sub)}</div></div><button class="btn" data-fn="refreshMkts" title="Load the latest prices">↻ Refresh</button></div>
    ${upd ? `<div class="tiny muted" style="margin-top:4px">${esc(upd)}</div>` : ''}
    <div class="tiles">${ms.map(tile).join('')}${rba}</div>
    ${c.state === 'pre' ? '<div class="tiny muted" style="margin-top:8px">Overnight moves in US shares, oil and metals are what the ASX reacts to at 10am.</div>' : ''}</div>`;
}

/* ---------- models I follow (several allowed; "My pick" is the latest one) ---------- */
function follows(){const f = store.get('follows', null);if(Array.isArray(f)) return f.filter(id => S.models.some(m => m.id === id));const m = store.get('mine', null);return m ? [m] : []}
/* ---------- style filter (shared by Today's trade cards and portfolios) ---------- */
function styFilter(){
  const opts = [['follow', 'Following']].concat(['quality', 'earnings', 'trend', 'positioning'].map(r => [r, SS[r]]), [['all', 'All']]);
  return `<div class="chips styf">${opts.map(([k, l]) => `<button class="chip${UI.sty === k ? ' live' : ''}" data-fn="setSty" data-arg="${k}">${k === 'follow' ? icon.star.replace('<svg', '<svg width="12" height="12" style="stroke:currentColor;fill:none;stroke-width:2"') : ''}${esc(l)}</button>`).join('')}</div>`;
}
const styOk = id => {const m = S.models.find(x => x.id === id);if(UI.sty === 'follow') return follows().includes(id);return UI.sty === 'all' || (m && m.role === UI.sty)};
const noFollow = () => UI.sty === 'follow' && !follows().length ? `<div class="empty" style="padding:14px">You’re not following any model yet. Open one and tap “Follow”. <a href="#/mine">Choose models ›</a></div>` : '';

/* ---------- today's headlines ---------- */
function themeBlock(th, open){
  if(!th) return '';
  return `<details class="bigpic"${open ? ' open' : ''}><summary>The bigger picture: ${esc(th.title)}</summary>
    <p>${esc(th.world)}</p>
    <div class="chain">${(th.chain || []).map(x => `<span>${esc(x)}</span>`).join('<i>→</i>')}</div>
    <p><b class="pos">Often gain on the ASX:</b> ${esc(th.winners)}</p>
    <p><b class="neg">Often lose:</b> ${esc(th.losers)}</p>
    <p class="muted"><b>Watch next:</b> ${esc(th.watch)}</p></details>`;
}
function headRow(h, imp){
  const r = h.read || {}, why = r.why || r.reason || '';
  const sc = r.impact || 0, word = sc > 0 ? 'Likely positive' : sc < 0 ? 'Likely negative' : 'Little effect';
  const ths = (r.themes || []).map(k => THEMES[k]).filter(Boolean);
  const deep = (r.explain ? `<p class="explain"><b>What it could mean:</b> ${esc(r.explain)}</p>` : '') + ths.map((t, i) => themeBlock(t, i === 0)).join('');
  return `<div class="item hrow" style="cursor:default">${h.image && /^https:\/\//.test(h.image) ? `<img src="${esc(h.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" style="width:64px;height:48px;object-fit:cover;border-radius:8px;flex:none">` : ''}<span class="main"><a href="${esc(safeUrl(h.url))}" target="_blank" rel="noopener noreferrer" class="t" style="font-weight:500">${esc(h.title)}</a><span class="d" style="display:block">${h.date ? esc(fd(h.date)) + ', ' : ''}${esc(h.time)}${h.source ? ' · ' + esc(h.source) : ''} · ${esc(h.topic)}${ths.length ? ` · <span class="tlink">${ths.map(t => esc(t.title)).join(', ')}</span>` : ''}</span>${why ? `<span class="why" data-fn="why" role="button" tabindex="0"><b>How the model reads it: ${word} (${sc > 0 ? '+' : ''}${sc}).</b> ${esc(why)}${deep ? '<span class="more"> Click here for the bigger picture ›</span>' : ''}</span>` : ''}${deep ? `<span class="deep">${deep}</span>` : ''}</span><button class="whybtn" data-fn="why" title="${esc(word)}: tap for why" aria-label="Why: ${esc(word)}">${imp(sc)}</button></div>`;
}
const impChip = x => x > 0 ? `<span class="chip buy">+${x}</span>` : x < 0 ? `<span class="chip sell">${x}</span>` : '<span class="chip">0</span>';
function headSort(){return `<div class="seg small" style="margin:0 16px 8px">${[['new', 'Newest'], ['impact', 'Biggest effect']].map(([k, l]) => `<button class="${UI.hsort === k ? 'on' : ''}" data-fn="setHSort" data-arg="${k}">${l}</button>`).join('')}</div>`}
function sortHeads(hs){
  const t = h => String(h.published || ((h.date || '') + 'T' + (h.time || '')));
  const e = h => Math.abs((h.read || {}).impact || 0);
  return hs.slice().sort((a, b) => UI.hsort === 'impact' ? (e(b) - e(a) || t(b).localeCompare(t(a))) : (t(b).localeCompare(t(a)) || e(b) - e(a)));
}
let TODAY_HEADS = null;
function todayNewsCard(){return `<div class="card tight" id="todaynews"><h3>Today’s headlines</h3><div class="empty" style="padding:14px">Loading…</div></div>`}
async function fillTodayNews(){
  const c = clock();
  if(!TODAY_HEADS || TODAY_HEADS.date !== c.date){let hs = [];try{hs = (await getJSON('data/news/' + c.date + '.json')).headlines || []}catch(e){hs = []}TODAY_HEADS = {date: c.date, hs}}
  const el = $('#todaynews');if(!el) return;
  const hs = TODAY_HEADS.hs, top = sortHeads(hs).slice(0, 10);
  el.innerHTML = `<h3>Today’s headlines <span class="grow"></span><a class="small" href="#/market" style="font-weight:400">${hs.length > 10 ? `All ${hs.length} ›` : 'Earlier days ›'}</a></h3>` +
    (top.length ? headSort() + '<div class="tiny muted" style="padding:0 16px 8px"><span class="hov">Hover over a score for the quick read; click for the bigger picture.</span><span class="tap">Tap a score to learn why.</span></div>' + top.map(h => headRow(h, impChip)).join('') : `<div class="empty" style="padding:14px">No headlines saved yet today.</div>`);
}

/* ---------- each portfolio today ---------- */
function portfoliosCard(){
  const c = clock(), N0 = M.news_watch, N = N0 && FRESH() ? {...N0, model_today: N0.model_today_fresh || {}} : N0, intraday = N && N.date === c.date && N.model_today && Object.keys(N.model_today).length;
  const rows = S.models.filter(m => styOk(m.id)).map(m => {
    let v, chg, prev;
    if(intraday && N.model_today[m.id]){v = N.model_today[m.id].equity;chg = N.model_today[m.id].chg;prev = v / (1 + chg)}
    else{const e = m.equity || [];v = e.length ? e.at(-1)[1] : null;prev = e.length > 1 ? e.at(-2)[1] : null;chg = v != null && prev ? v / prev - 1 : null}
    return {m, v, chg, d: v != null && prev != null ? v - prev : null};
  });
  const last = (S.benchmark.equity || []).at(-1), lastDay = last ? last[0] : S.last_date;
  const when = intraday ? `Today, about 20 minutes delayed (${esc(N.checked_at)})` : `Last trading day: ${esc(fd(lastDay))}`;
  const be = S.benchmark.equity || [], bchg = be.length > 1 ? be.at(-1)[1] / be.at(-2)[1] - 1 : null;
  const groups = ['quality', 'earnings', 'trend', 'positioning'].filter(r => UI.sty === 'all' || UI.sty === r || UI.sty === 'follow');
  const body = noFollow() || groups.filter(r => rows.some(x => x.m.role === r)).map(r => `<div class="grp">${sic(r)}<b>${esc(SS[r])}</b></div>` + rows.filter(x => x.m.role === r).map(x =>
    `<a class="item" href="#/model/${x.m.id}"><span class="main"><span class="t">${esc(RISK[x.m.profile])}</span></span><span class="r"><b>${money(x.v)}</b><br><span class="tiny ${cls(x.d)}">${x.d == null ? (FRESH() ? 'All cash · first buys at the open' : '–') : (x.d >= 0 ? '+' : '−') + money(Math.abs(x.d)) + ' (' + pct(x.chg) + ')'}</span></span></a>`).join('')).join('');
  return `<div class="card tight"><h3>How each portfolio is doing</h3><div class="tiny muted" style="padding:0 16px 8px">${when}. Each started with ${money(S.start_cash)}.${bchg != null && !intraday ? ` Index fund that day: <b class="${cls(bchg)}">${pct(bchg)}</b>.` : ''}</div>${styFilter()}${body}</div>`;
}

function modeNote(){return FRESH() ? `<div class="banner"><div><b>Fresh start mode</b>Each model began with $10,000 in cash and placed its first orders on ${esc(fd(REC.dates[0]))}’s close, using the same rules and the same history as the track record. This is what you’d have if you’d started copying it then. <button class="term" data-fn="toggleMode" style="text-decoration:underline">Switch to the track record</button></div></div>` : ''}
/* ---------- Today layout: widgets the user can move (saved on this device) ---------- */
const WIDGETS = {status: ['Status', statusCard], tiles: ['Market backdrop', tilesCard], news: ['Today’s headlines', todayNewsCard],
  next: ['Next at the open', nextCard], moves: ['Latest moves', movesCard], portfolios: ['How each portfolio is doing', portfoliosCard], mine: ['My pick', mineCard]};
const ZONES = ['top', 'c1', 'c2', 'c3'];
const LAYOUT0 = {top: ['status', 'tiles'], c1: ['news'], c2: ['next', 'moves'], c3: ['portfolios', 'mine']};
function layout(){
  const L = store.get('layout', null), out = {top: [], c1: [], c2: [], c3: []}, seen = new Set();
  if(L) ZONES.forEach(z => (L[z] || []).forEach(w => {if(WIDGETS[w] && !seen.has(w)){out[z].push(w);seen.add(w)}}));
  ZONES.forEach(z => LAYOUT0[z].forEach(w => {if(!seen.has(w)){out[z].push(w);seen.add(w)}}));   // new widgets land in their default spot
  return out;
}
function widget(w){
  const [name, fn] = WIDGETS[w], html = fn();
  if(!html) return '';
  return `<div class="w" data-w="${w}"><button class="grip" data-grip="${w}" title="Drag to move · arrow keys also work" aria-label="Move ${esc(name)}">⠿</button>${html}</div>`;
}
function today(){
  const L = layout(), zone = z => `<div class="zone" data-zone="${z}">${L[z].map(w => widget(w)).join('')}</div>`;
  $('#app').innerHTML = `${modeNote()}${zone('top')}
   <div class="cols three">${zone('c1')}${zone('c2')}${zone('c3')}</div>
   ${store.get('layout', null) ? '<p class="tiny muted" style="text-align:center;margin:4px 0 0">Your own layout · <button class="linkbtn" data-fn="resetLayout">Reset to the original</button></p>' : ''}${foot()}`;
  fillMine().catch(() => {});fillAll().catch(() => {});fillTodayNews().catch(() => {});
}
function saveLayout(L){store.set('layout', L);route(true)}
function moveWidget(w, dir){
  const L = layout(), z = ZONES.find(k => L[k].includes(w)), a = L[z], i = a.indexOf(w);
  if(dir === 'up' && i > 0) [a[i - 1], a[i]] = [a[i], a[i - 1]];
  else if(dir === 'down' && i < a.length - 1) [a[i + 1], a[i]] = [a[i], a[i + 1]];
  else if(dir === 'left' || dir === 'right'){
    const nz = ZONES[ZONES.indexOf(z) + (dir === 'left' ? -1 : 1)];if(!nz) return;
    a.splice(i, 1);L[nz].splice(Math.min(i, L[nz].length), 0, w);
  }else return;
  saveLayout(L);
  setTimeout(() => document.querySelector(`[data-grip="${w}"]`)?.focus(), 50);
}
/* drag by the ⠿ handle: pointer events, so it works with a mouse, a trackpad and touch */
let DRAG = null;
document.addEventListener('pointerdown', e => {
  const g = e.target.closest && e.target.closest('[data-grip]');if(!g || e.button > 0) return;
  e.preventDefault();
  const el = g.closest('.w'), r = el.getBoundingClientRect();
  const ph = document.createElement('div');ph.className = 'ph';ph.style.height = Math.min(r.height, 160) + 'px';
  const ghost = el.cloneNode(true);ghost.classList.add('ghost');ghost.style.width = r.width + 'px';ghost.style.height = Math.min(r.height, 220) + 'px';
  document.body.appendChild(ghost);
  DRAG = {w: g.dataset.grip, el, ph, ghost, dx: e.clientX - r.left, dy: e.clientY - r.top, x0: e.clientX, y0: e.clientY, moved: false};
  try{g.setPointerCapture(e.pointerId)}catch(_){}
  ghost.style.transform = `translate(${r.left}px,${r.top}px)`;
});
function dragTarget(x, y){
  const D = DRAG;D.ghost.style.display = 'none';
  const under = document.elementFromPoint(x, y);D.ghost.style.display = '';
  if(!under) return;
  const w = under.closest('.w'), z = under.closest('.zone');
  if(w && w !== D.el){const r = w.getBoundingClientRect();w.parentNode.insertBefore(D.ph, y < r.top + r.height / 2 ? w : w.nextSibling)}
  else if(z && !w){
    const kids = [...z.querySelectorAll(':scope > .w')].filter(k => k !== D.el);
    const after = kids.find(k => y < k.getBoundingClientRect().top + k.getBoundingClientRect().height / 2);
    z.insertBefore(D.ph, after || null);
  }
}
document.addEventListener('pointermove', e => {
  const D = DRAG;if(!D) return;
  if(!D.moved){if(Math.hypot(e.clientX - D.x0, e.clientY - D.y0) < 4) return;
    D.moved = true;document.body.classList.add('dnd');D.el.classList.add('dragging');D.el.parentNode.insertBefore(D.ph, D.el)}
  D.ghost.style.transform = `translate(${e.clientX - D.dx}px,${e.clientY - D.dy}px)`;
  dragTarget(e.clientX, e.clientY);
  if(e.clientY < 60) window.scrollBy(0, -14);else if(e.clientY > innerHeight - 60) window.scrollBy(0, 14);
});
function endDrag(drop){
  const D = DRAG;if(!D) return;DRAG = null;
  D.ghost.remove();document.body.classList.remove('dnd');D.el.classList.remove('dragging');
  if(!drop || !D.moved || !D.ph.parentNode){D.ph.remove();return}
  const z = D.ph.closest('.zone').dataset.zone;
  const idx = [...D.ph.parentNode.children].filter(k => k.classList.contains('w') && k !== D.el || k === D.ph).indexOf(D.ph);
  D.ph.remove();
  const L = layout();ZONES.forEach(k => {L[k] = L[k].filter(x => x !== D.w)});
  // index among visible widgets -> index in the saved list (hidden widgets keep their places)
  const vis = L[z].filter(x => document.querySelector(`.w[data-w="${x}"]`));
  const before = vis[idx];L[z].splice(before ? L[z].indexOf(before) : L[z].length, 0, D.w);
  saveLayout(L);
}
document.addEventListener('pointerup', () => endDrag(true));
document.addEventListener('pointercancel', () => endDrag(false));
document.addEventListener('keydown', e => {
  const g = e.target.closest && e.target.closest('[data-grip]');if(!g) return;
  const d = {ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right'}[e.key];if(!d) return;
  e.preventDefault();moveWidget(g.dataset.grip, d);
});

/* ================= COMPARE ================= */
function compare(){
  const w = win();
  const head = `<div class="pagehead"><h2>Compare gain and risk</h2><p class="small muted">The best model isn’t just the one that made the most. Look at how far each fell on the way, and how often it beat the index fund, not just once.</p></div>
   <div class="card">${picker()}<div class="row between" style="margin-top:10px"><span class="small">${w ? cap(plabel(w)) : ''}</span>${w ? tag(w) : ''}</div></div>`;
  if(!w){$('#app').innerHTML = head + noWin() + foot();return}
  const story = `<div class="card"><h3 style="margin:0 0 10px">How did they do?</h3>${headline(w)}</div>${stylesCard(w)}
    <a class="card item" href="#/health" style="display:flex"><span class="main"><span class="t">Model health</span><span class="d" style="display:block">A daily check of every rule: which sells win and lose, and whether each model is doing what its history test said it would.</span></span>${icon.chev}</a>`;
  const {I, ms} = perf(w);
  const rows = ms.filter(x => !isTwin(x.m) && x.ret != null), twins = ms.filter(x => isTwin(x.m)).length;
  const key = {ret: x => -x.ret, dd: x => -x.dd, ratio: x => -(x.ret / Math.max(x.vol || 1, 0.01)), luck: x => {const r = rolling(x.m.id, w);return r ? -r.wins / r.n : 9}}[UI.sort];
  rows.sort((a, b) => key(a) - key(b));
  $('#app').innerHTML = `${head}${modeNote()}<div class="cols"><div>${story}
   <div class="card"><div class="row between"><h3 style="margin:0">Value of $10,000</h3></div><div style="margin:10px 0">${riskSeg(UI.crisk, 'setCRisk')}</div><div class="chartbox"><canvas id="lc"></canvas></div><div class="tiny muted" style="margin-top:6px">Four styles at one risk setting, plus the index fund (dashed), ${esc(plabel(w))}.</div></div>
   <a class="card item" href="#/training" style="display:flex"><span class="main"><span class="t">Was it skill or hindsight?</span><span class="d" style="display:block">A stricter test: rules picked without seeing the years they’re scored on ›</span></span></a>
   </div><div>
   ${w.live < w.days ? `<div class="banner"><div><b>Simulated: the best case, not a forecast</b>Each model’s current rules run on past prices. Those rules were chosen knowing how the past turned out, companies that collapsed are missing, and Quality &amp; Value uses today’s figures. ${T('simulated', 'More')}</div></div>` : ''}
   <div class="card"><h3>Gain vs worst drop</h3><div class="tiny muted" style="margin-bottom:8px">Up is more gain. Right is a gentler ride. Top right is the sweet spot. Tap a dot.</div><div class="chartbox"><canvas id="sc"></canvas></div>
     <div class="legend" style="margin-top:10px">${Object.keys(SS).map(r => `<span><i style="background:var(--r-${r})"></i>${esc(SS[r])}</span>`).join('')}<span><i style="background:var(--bench);border-radius:2px"></i>Index fund</span></div>
     <div class="tiny muted" style="margin-top:6px">Shape: ● Careful ■ Middle ▲ Bold</div></div>
   <div class="row between" style="margin-top:18px"><h3 style="margin:0">All models</h3></div>
   <div class="seg small" style="margin-top:8px">${[['ret', 'Most gained'], ['dd', 'Smallest drop'], ['ratio', 'Gain per bump'], ['luck', 'Most often ahead']].map(([k, l]) => `<button class="${k === UI.sort ? 'on' : ''}" data-fn="setSort" data-arg="${k}">${l}</button>`).join('')}</div>
   <div class="card tight">
     <div class="item" style="cursor:default"><span class="swatch" style="background:var(--bench);margin-top:6px"></span><span class="main"><span class="t">${T('index', 'Index fund')}</span><span class="d" style="display:block">Bought once, never traded · ${T('drop', 'worst drop')} ${upct(I.dd)} · ${bumpy(I.vol)}</span></span><span class="r">${pct(I.ret)}<br><span class="tiny muted">${money(I.end)}</span></span></div>
     ${rows.map(x => {const r = rolling(x.m.id, w);return `<a class="item" href="#/model/${x.m.id}">${sic(x.m.role, 'margin-top:4px')}<span class="main"><span class="t">${esc(mname(x.m))}</span><span class="d" style="display:block">Index ${pct(I.ret)} · difference <b class="${cls(x.vs)}">${pts(x.vs)}</b></span><span class="d" style="display:block">Worst drop ${upct(x.dd)} · ${bumpy(x.vol)}${r ? ` · ahead ${tens(r)} in 10 over any ${spanName(w)}` : ''}</span></span><span class="r ${cls(x.ret)}">${pct(x.ret)}<br><span class="tiny muted">${money(x.end)}</span></span></a>`}).join('')}
   </div>
   ${twins ? `<p class="tiny muted">${twins} “+ news” models are hidden because they match their Middle twins. News reactions can’t be simulated on the past, so they split off only after their first live ${T('newsTrade', 'news trade')}.</p>` : ''}
   </div></div>   ${foot()}`;
  scatter(rows, I);
  valueChart($('#lc'), w, [...S.models.filter(m => m.profile === UI.crisk && REC.models[m.id]).map(m => ({label: SS[m.role], arr: REC.models[m.id], color: color(m.role)})), {label: 'Index fund', arr: REC.index, color: cssv('--bench'), dash: true}]);
}
function scatter(rows, B){
  const shape = {conservative: 'circle', balanced: 'rect', aggressive: 'triangle', reactive: 'rectRot'};
  const ink = cssv('--muted'), line = cssv('--line');
  const ds = rows.map(x => ({label: mname(x.m), id: x.m.id, data: [{x: Math.abs(x.dd) * 100, y: x.ret * 100}], backgroundColor: color(x.m.role), pointStyle: shape[x.m.profile], pointRadius: 7, pointHoverRadius: 9}));
  ds.push({label: 'Index fund', data: [{x: Math.abs(B.dd) * 100, y: B.ret * 100}], backgroundColor: cssv('--bench'), pointStyle: 'crossRot', borderColor: cssv('--bench'), borderWidth: 3, pointRadius: 9});
  charts.push(new Chart($('#sc'), {type: 'scatter', data: {datasets: ds}, options: {maintainAspectRatio: false, animation: false,
    onClick: (e, els) => {const d = els[0] && ds[els[0].datasetIndex];if(d && d.id) location.hash = '#/model/' + d.id},
    plugins: {legend: {display: false}, tooltip: {callbacks: {label: c => `${c.dataset.label}: ${c.parsed.y >= 0 ? '+' : ''}${c.parsed.y.toFixed(1)}%, worst drop ${c.parsed.x.toFixed(0)}%`}}},
    scales: {x: {reverse: true, title: {display: true, text: '← bigger drop   ·   gentler ride →', color: ink, font: {size: 11}}, ticks: {color: ink, callback: v => v + '%'}, grid: {color: line}},
      y: {title: {display: true, text: 'Gain', color: ink, font: {size: 11}}, ticks: {color: ink, callback: v => (v > 0 ? '+' : '') + v + '%'}, grid: {color: c => c.tick.value === 0 ? ink : line}}}}}));
}

/* ================= MY MODEL ================= */
function mine(){chooser()}
function chooser(){
  const w = win(), yr = w ? perf(w).ms : [];
  const fl = follows().map(id => S.models.find(m => m.id === id)).filter(Boolean);
  $('#app').innerHTML = `<div class="pagehead"><h2>My picks</h2><p class="small muted">Tap the star to follow a model; follow as many as you like. Their plans, moves and daily results show first on Today. Choose by how much drop you could stomach, not just by gains. This is a bookmark, not advice.</p>
   <p class="small" style="margin:6px 0 0">${fl.length ? `Following ${fl.length}: ${fl.map(m => `<a href="#/model/${m.id}">${esc(mname(m))}</a>`).join(', ')}` : 'You’re not following any models yet.'}</p>${w ? `<p class="tiny muted">Figures ${esc(plabel(w))}. ${tag(w)}</p>` : ''}</div>
   <div class="grid4">${Object.keys(SS).map(r => `<div class="card tight"><h3>${sic(r)}${esc(SS[r])}</h3><div class="tiny muted" style="padding:0 16px 6px">${esc(S1[r])}</div>
     ${['conservative', 'balanced', 'aggressive', 'reactive'].map(p => {const x = yr.find(z => z.m.role === r && z.m.profile === p) || {m: S.models.find(z => z.role === r && z.profile === p)};if(!x.m) return '';const on = follows().includes(x.m.id);return `<a class="item" href="#/model/${x.m.id}"><button class="starbtn${on ? ' on' : ''}" data-fn="pin" data-arg="${x.m.id}" aria-pressed="${on}" title="${on ? 'Stop following' : 'Follow'}" aria-label="${on ? 'Stop following' : 'Follow'} ${esc(mname(x.m))}">${icon.star}</button><span class="main"><span class="t">${RISK[p]}</span><span class="d" style="display:block">${w && x.ret != null ? `${pct(x.ret)} vs index ${pct(x.ret - x.vs)} · worst drop ${upct(x.dd)}` : (FRESH() ? 'Starts with $10,000 at the next open' : '')}${isTwin(x.m) ? ' · same as Middle so far' : ''}</span></span>${icon.chev}</a>`}).join('')}</div>`).join('')}</div>${foot()}`;
}
function rulesText(p){
  return [`Picks from ${p.universe_top >= 200 ? 'the whole ASX 200' : `the ${p.universe_top} most-traded ASX stocks`}.`,
    `Holds up to ${p.max_positions} stocks, no more than ${upct(p.max_weight)} in any one.`,
    `No more than ${upct(p.sector_cap)} in one industry.`,
    `${T('safetySell', 'Sells')} a stock that falls ${upct(p.trailing_stop)} below its high since purchase.`,
    p.max_invested_downtrend >= 1 ? 'Stays fully invested even when the market is falling.' : `When the market is falling, keeps at least ${upct(1 - p.max_invested_downtrend)} in cash.`,
    `Looks for new stocks every ${p.rebalance_every} trading days (a ${T('review', 'full review')}).`];
}
async function modelView(id, tab = 'now'){
  const m = S.models.find(x => x.id === id);if(!m){location.replace('#/mine');return}
  $('#app').innerHTML = `<div class="skeleton"></div>`;
  const d = await model(id), T_ = d.tracking || {}, mine_ = follows().includes(id), c = clock();
  const L = d.learning || {}, twin = isTwin(m), w = win();
  const x = w ? perf(w).ms.find(z => z.m.id === id) : null, I = w ? stats(REC.index, w) : null, luck = w ? rolling(id, w) : null;
  const take = x && x.ret != null ? `${cap(plabel(w))}, $10,000 here became <b>${money(x.end)}</b> (${pct(x.ret)}). The ${T('index', 'index fund')} made ${pct(I.ret)}, so it finished <b class="${cls(x.vs)}">${Math.abs(x.vs * 100).toFixed(1)} points ${x.vs >= 0 ? 'above' : 'below'} the line</b>. At its worst it was down ${upct(x.dd)} from a high.` : 'No record for that period.';
  const tabs = [['now', 'Now & next'], ['trades', 'Trades'], ['record', 'Track record'], ['rules', 'Rules']];
  $('#app').innerHTML = `<a class="back" href="#/mine">‹ All models</a>
   <div class="pagehead"><div class="kicker" style="color:var(--r-${m.role})">${esc(SS[m.role])}</div><div class="row between"><h2>${esc(mname(m))}</h2>
     <button class="btn ${mine_ ? 'primary' : ''}" data-fn="pin" data-arg="${m.id}" aria-pressed="${mine_}">${icon.star}${mine_ ? 'Following' : 'Follow'}</button></div>
     <p class="small muted">${esc(S1[m.role])}. Copies ${esc(d.role_info.copies.toLowerCase())}. ${esc(RISK[m.profile])} risk: ${esc(d.profile_info.description)}</p></div>
   <div class="cols model"><div class="side">
   <div class="card">${picker()}</div>
   ${w ? `<div class="card"><div class="row between" style="margin-bottom:8px"><span class="tiny muted">${esc(cap(plabel(w)))}</span>${tag(w)}</div>
     ${x && x.ret != null ? trio(x.ret, I.ret) : ''}
     <p class="lead" style="font-size:16px;margin-top:12px">${take}</p>
     ${twin ? `<p class="small muted" style="margin:8px 0 0">This is the news-reacting twin of ${esc(SS[m.role])} · Middle. News reactions can’t be simulated on the past, so its record matches Middle until its first live ${T('newsTrade', 'news trade')}.</p>` : ''}
     <div class="chartbox" style="height:200px;margin-top:12px"><canvas id="mc"></canvas></div></div>
   ${luck ? `<div class="card"><h3>Lucky start?</h3><div class="big">${tens(luck)} in 10</div>
     <p class="small" style="margin:4px 0 0">Over every ${esc(winName(w))} window since ${REC.dates[0].slice(0, 4)} (${luck.n} start dates), this model finished above the index fund ${tens(luck)} times in 10.</p>
     <div class="luckbar" aria-hidden="true"><i style="width:${luck.wins / luck.n * 100}%"></i></div>
     <p class="small muted" style="margin:8px 0 0">Its best window was ${pts(luck.best)} ahead, its worst ${pts(luck.worst)}, and the middle one ${pts(luck.median)}. ${T('startDate', 'Why the start date matters')}</p></div>` : ''}` : noWin()}
   </div><div>
   <div class="seg" style="margin-top:12px">${tabs.map(([k, l]) => `<button class="${k === tab ? 'on' : ''}" data-href="#/model/${id}/${k}">${l}</button>`).join('')}</div>
   <div id="tab">${{now: nowTab, trades: tradesTab, record: recordTab, rules: rulesTab}[tab](d, m, c)}</div></div></div>${foot()}`;
  if(w && x && x.ret != null) valueChart($('#mc'), w, [{label: mname(m), arr: REC.models[id], color: color(m.role)}, {label: 'Index fund', arr: REC.index, color: cssv('--bench'), dash: true}]);
}
function checksList(cs){return `<ul class="checks">${(cs || []).map(c => `<li><span class="mark ${c.pass === true ? 'ok' : c.pass === false ? 'no' : 'na'}">${c.pass === true ? '✓' : c.pass === false ? '✗' : '•'}</span><span><b>${esc(c.name)}</b>: ${esc(c.value)}<span class="why">${esc(c.why)}</span></span></li>`).join('')}</ul>`}
function linksList(ls){if(!ls || !ls.length) return '';return `<ul class="links">${ls.map(l => `<li><span class="chip" style="margin-right:6px">${esc(l.kind)}</span>${l.price_sensitive ? '<span class="chip warn" style="margin-right:6px">Price sensitive</span>' : ''}<a href="${esc(safeUrl(l.url))}" target="_blank" rel="noopener noreferrer">${esc(l.title)}</a> <span class="tiny muted">${esc(l.date ? fd(l.date) : '')}${l.source ? ' · ' + esc(l.source) : ''}</span></li>`).join('')}</ul>`}
function nowTab(d, m, c){
  const T_ = d.tracking || {}, po = T_.pending_orders || [], hs = T_.holdings || [], wl = T_.watchlist || [], nm = T_.near_misses || [];
  const sells = hs.filter(h => h.pending_sell && !po.some(o => o.code === h.code));
  const cash = m.metrics.cash_pct;
  const planned = po.length + sells.length ? [...po.map(o => ({...o, why: o.summary})), ...sells.map(h => ({side: 'sell', code: h.code, name: h.name, shares: h.shares, amount: h.value, last_close: h.last, why: 'Broke a rule at tonight’s check.'}))]
    .map(o => `<a class="item" href="#/plan/${esc(m.id)}/${encodeURIComponent(o.code)}/${o.side}"><span class="code">${esc(o.code)}</span><span class="main"><span class="t">${o.side === 'buy' ? 'Buy' : 'Sell'} ${esc(o.name)}</span>${fillFor(m.id, o.code, o.side) ? fillLine(fillFor(m.id, o.code, o.side)) : sizeLine(o)}<span class="d" style="display:block">${esc(o.why)}</span><span class="chips">${chip.when(c)}</span></span>${icon.chev}</a>`).join('')
    : `<div style="padding:2px 16px 14px" class="small"><p style="margin:0">${c.morning ? 'No trades at today’s open.' : `Nothing planned for the ${fd(c.orderDay)} open.`} All ${hs.length} holdings still pass their sell rules. Next ${T('review', 'full review')} in <b>${T_.next_review_in_days ?? '–'} trading day${T_.next_review_in_days === 1 ? '' : 's'}</b>.</p></div>`;
  return `<div class="card tight" style="margin-top:14px"><h3>${c.morning ? 'Traded at today’s open' : 'Planned for the next open'} <span class="grow"></span><span class="tiny muted">${T('nextOpen', 'How timing works')}</span></h3>${planned}</div>
   <div class="card tight"><h3>Holding ${hs.length + fillsOf(m.id).filter(f => f.side === 'buy' && !f.skipped).length} stocks <span class="grow"></span><span class="tiny muted">${fillsOf(m.id).length ? 'today’s prices, about 20 min delayed' : `${upct(cash)} ${T('cash', 'in cash')}`}</span></h3>
   ${fillsOf(m.id).filter(f => f.side === 'buy' && !f.skipped).map(f => `<a class="item" href="#/plan/${esc(m.id)}/${encodeURIComponent(f.code)}/buy"><span class="code">${esc(f.code)}</span><span class="main"><span class="t">${esc((po.find(o => o.code === f.code) || {}).name || f.code)}</span><span class="d" style="display:block">${f.now_value != null ? money(f.now_value) : money(f.total)} · ${f.shares} × ${price(f.fill_price)} bought${f.last != null ? `, now ${price(f.last)} (${esc(f.last_at)})` : ''}</span><span class="chips"><span class="chip done">Bought this morning</span></span></span>${f.gain != null ? `<span class="r ${cls(f.gain)}">${pct(f.gain / f.total)}<br><span class="tiny muted">${money(f.gain)}</span></span>` : icon.chev}</a>`).join('')}
   <div class="tiny muted" style="padding:0 16px 8px">${T('mood', 'Market mood')} at last check (${fd(T_.date)}): ${esc(T_.regime || '–')}. Gains are what you’d keep if sold at that price: after the $2 brokerage to buy, the $2 to sell and the 0.2% paid above the opening price.</div>
   ${hs.sort((a, b) => b.value - a.value).map(h => {const room = h.stop && h.last ? h.last / h.stop - 1 : null;
     return `<details class="x"><summary><span class="code">${esc(h.code)}</span><span class="main grow"><span class="t">${esc(h.name)}</span><span class="d" style="display:block">${money(h.value)} · held since ${esc(fd(h.entry_date, {day: 'numeric', month: 'short'}))}</span>
       <span class="chips">${fillsOf(m.id).some(f => f.side === 'sell' && f.code === h.code) ? '<span class="chip sell">Sold this morning</span>' : h.pending_sell ? '<span class="chip sell">Selling at next open</span>' : h.still_qualifies === false ? '<span class="chip warn">No longer passes all checks</span>' : ''}${room != null && room < 0.03 ? '<span class="chip warn">Near its safety sell price</span>' : ''}</span></span>
       <span class="r ${cls(h.pnl_pct)}">${pct(h.pnl_pct)}${h.pnl != null ? `<br><span class="tiny muted">${money(h.pnl)}</span>` : ''}</span>${icon.chev}</summary>
       <div class="body"><p><b>${T('reason')}:</b> ${esc(h.thesis)}</p>
       <p class="small muted">Bought at ${price(h.avg_price)}${h.cost != null ? ` (${money(h.cost)} paid, including $2 brokerage)` : ''} · last close ${price(h.last)}${h.pnl != null ? ` · gain if sold there: ${money(h.pnl)} after the $2 selling fee` : ''} · ${T('safetySell')} ${price(h.stop)}${room != null ? ` (${upct(room, 1)} below today’s close)` : ''}.</p>
       <b class="small">Checks at last close</b>${checksList(h.checks)}${linksList(h.links)}</div></details>`}).join('') || (fillsOf(m.id).some(f => f.side === 'buy' && !f.skipped) ? '' : '<div class="empty">All in cash.</div>')}</div>
   <div class="card tight"><h3>${T('watching', 'Ready to buy')} <span class="grow"></span><span class="tiny muted">first in line at the next review</span></h3>
     ${wl.slice(0, 5).map(w => `<details class="x"><summary><span class="code">${esc(w.code)}</span><span class="main grow"><span class="t">${esc(w.name)}</span><span class="d" style="display:block">Ranked #${w.rank}${/waiting for a slot/i.test(w.status || '') ? '' : ' · ' + esc(w.status)}</span></span>${icon.chev}</summary><div class="body">${checksList(w.checks)}${linksList(w.links)}</div></details>`).join('') || '<div class="empty">Nothing passes every check right now.</div>'}
     ${wl.length > 5 ? `<div class="tiny muted" style="padding:8px 16px 12px">${wl.length - 5} more also pass every check.</div>` : ''}</div>
   <div class="card tight"><h3>${T('almost', 'Almost qualifies')}</h3>${nm.slice(0, 6).map(n => `<div class="item" style="cursor:default"><span class="code">${esc(n.code)}</span><span class="main"><span class="t">${esc(n.name)}</span><span class="d" style="display:block">Fails: ${esc(n.missing)} (${esc(n.value)})</span></span></div>`).join('') || '<div class="empty">None.</div>'}</div>`;
}
function tradesTab(d){
  const f = UI.txf, tx = [...d.txns].reverse().filter(t => f === 'all' || t.side === f || t.phase === f);
  const shown = tx.slice(0, UI.txn);let lastMonth = '', h = '';
  for(const t of shown){const mo = fd(t.date, {month: 'long', year: 'numeric'});if(mo !== lastMonth){h += `<div class="monthhead">${esc(mo)}</div>`;lastMonth = mo}h += txItem(d, t, false)}
  const closed = d.txns.filter(t => t.pnl != null), wins = closed.filter(t => t.pnl > 0).length;
  return `<p class="small muted" style="margin:14px 0 8px">${d.txns.length} trades. Of ${closed.length} finished, ${wins} made money (${closed.length ? upct(wins / closed.length) : '–'}). Costs paid: ${money(d.metrics.fees)}.</p>
   <div class="seg small">${[['all', 'All'], ['buy', 'Buys'], ['sell', 'Sells'], ['live', 'Live only']].map(([k, l]) => `<button class="${k === f ? 'on' : ''}" data-fn="setTx" data-arg="${k}">${l}</button>`).join('')}</div>
   <div class="card tight">${h || `<div class="empty">${f === 'live' ? '<b>No live trades yet</b>They’ll appear here from the first open of the live test.' : 'No trades.'}</div>`}
   ${tx.length > shown.length ? `<div style="padding:12px 16px"><button class="btn full" data-fn="more">Show ${Math.min(60, tx.length - shown.length)} more</button></div>` : ''}</div>`;
}
function recordTab(d){
  const L = d.learning || {}, preds = d.predictions || [];
  const open = preds.filter(p => p.status === 'open'), res = preds.filter(p => p.status !== 'open');
  if((L.resolved || 0) < 10){
    const due = open.map(p => addDays(p.made_on, 91)).sort()[0];
    return `<div class="card empty" style="margin-top:14px"><b>Not enough evidence yet</b>${L.resolved || 0} predictions have reached their 3 months; ${open.length} are still running.${due ? ` The next one is due around ${fd(due)}.` : ''} A track record needs at least 10 to mean anything.</div>`;
  }
  const right = Math.round(L.hit_rate * L.resolved);
  const dots = [...res.slice(-80).map(p => `<i class="${p.correct ? 'r' : 'w'}"></i>`), ...open.slice(0, 40).map(() => '<i class="o"></i>')].join('');
  const cal = (L.calibration || []).filter(b => b.n >= 5);
  const calTxt = cal.map(b => {const gap = b.actual - b.expected;return `<li>When it said <b>${esc(b.range.replace('%-', '–'))} sure</b>, it was right <b>${upct(b.actual)}</b> of the time (${b.n} calls). ${gap < -0.08 ? '<span class="chip warn">Overconfident</span>' : gap > 0.08 ? '<span class="chip live">Too modest</span>' : '<span class="chip buy">About right</span>'}</li>`}).join('');
  const causes = L.mistake_causes || [], cmax = Math.max(1, ...causes.map(c => c.n));
  const moods = (L.by_regime || []).filter(r => r.n >= 5).sort((a, b) => b.avg_excess - a.avg_excess);
  return `<div class="card" style="margin-top:14px"><h3>Scorecard</h3>
     <div class="big">Right ${right} of ${L.resolved}</div><p class="small muted">Each buy predicted “beats the index fund over 3 months”. ${T('rightCalls', 'What counts as right')}</p>
     <div class="dots">${dots}</div><div class="legend"><span><i style="background:var(--good)"></i>Right</span><span><i style="background:var(--bad);opacity:.55"></i>Wrong</span><span><i style="box-shadow:inset 0 0 0 1.5px var(--faint)"></i>Still running (${open.length})</span></div>
     <hr><p class="small" style="margin:0">On average, the stocks it bought did <b class="${cls(L.avg_excess)}">${pts(L.avg_excess)}</b> against the index fund over their 3 months.</p></div>
   ${calTxt ? `<div class="card"><h3>${T('honest')}</h3><ul class="small" style="padding-left:18px;margin:0">${calTxt}</ul></div>` : ''}
   ${causes.length ? `<div class="card"><h3>Why it was wrong</h3>${causes.map(c => `<div style="margin:8px 0"><div class="row between small"><span>${esc(c.cause)}</span><b>${c.n}</b></div><div class="bar" style="margin-top:4px"><i style="left:0;width:${c.n / cmax * 100}%;background:var(--bad);opacity:.6"></i></div></div>`).join('')}</div>` : ''}
   ${moods.length > 1 ? `<div class="card"><h3>When it works</h3><p class="small" style="margin:0">Best when the ${T('mood', 'market mood')} was <b>${esc(moods[0].regime.toLowerCase())}</b> (${pts(moods[0].avg_excess)} on average, ${moods[0].n} calls). Worst when it was <b>${esc(moods.at(-1).regime.toLowerCase())}</b> (${pts(moods.at(-1).avg_excess)}, ${moods.at(-1).n} calls).</p></div>` : ''}
   ${(L.suggestions || []).length ? `<div class="card"><h3>What it would change</h3><ul class="small" style="padding-left:18px;margin:0">${L.suggestions.map(s => `<li>${esc(s)}</li>`).join('')}</ul><p class="tiny muted" style="margin:8px 0 0">Rules only change once there’s enough evidence. Until then the arena just keeps score.</p></div>` : ''}`;
}
function rulesTab(d, m){
  return `<div class="card" style="margin-top:14px"><h3>Buys</h3><p class="small">${esc(d.role_info.description)}</p><p class="tiny muted" style="margin:0">Copies ${esc(d.role_info.copies)}.</p></div>
   <div class="card"><h3>${RISK[m.profile]} risk setting</h3><ul class="small" style="padding-left:18px;margin:0">${rulesText(d.profile_info).map(x => `<li>${x}</li>`).join('')}</ul>
   ${m.profile === 'reactive' ? `<p class="small" style="margin:10px 0 0">Also reacts during trading hours: sells on bad company news, raises cash on a market shock, and can buy a “ready to buy” stock on good news. ${T('newsTrade', 'How news trades work')}</p>` : ''}</div>
   <div class="card"><h3>Current settings <span class="chip">${esc(d.params_version === 'default' ? 'Default rules' : 'Trained ' + fd(d.params_version))}</span></h3>
     <ul class="small" style="padding-left:18px;margin:0">${(d.rules || []).map(r => `<li>${esc(r.label)}: <b>${esc(fmtRule(r.key, r.value))}</b>${r.value !== r.default ? ` <span class="chip live">changed from ${esc(fmtRule(r.key, r.default))}</span>` : ''}</li>`).join('')}</ul>
     ${(d.rules_log || []).length ? `<p class="tiny muted" style="margin:10px 0 0">Rule changes: ${d.rules_log.map(x => `${esc(fd(x.date))} (${esc(x.from)} → ${esc(x.to)})`).join('; ')}. <a href="#/training">Why</a></p>` : `<p class="tiny muted" style="margin:10px 0 0">Rules can change once a quarter, only if training shows a clear improvement on years the model never saw. <a href="#/training">See training results</a></p>`}</div>
   <div class="card"><h3>Costs and interest so far</h3><p class="small" style="margin:0">Brokerage <b>${money(d.fees_paid)}</b> ($${S.brokerage} a trade) · price slippage <b>${money(d.slippage_paid || 0)}</b> (${(S.slippage * 100).toFixed(1)}% a fill; 0.5% for news trades) · total <b>${upct(((d.fees_paid || 0) + (d.slippage_paid || 0)) / S.start_cash, 1)}</b> of the starting $10,000.</p>
     <p class="small" style="margin:8px 0 0">Interest earned on cash: <b class="pos">${money(d.interest_earned || 0)}</b>, at the RBA cash rate.</p></div>`;
}
function fmtRule(k, v){
  if(typeof v === 'boolean') return v ? 'Yes' : 'No';
  if(['mom_top', 'near_high', 'roe_min', 'jump', 'pe_rel_max', 'conv_min'].includes(k)) return Math.round(v * 100) + '%';
  if(['stop_mult', 'review_mult', 'vol_mult', 'de_max', 'pe_exit'].includes(k)) return v + '×';
  return String(v);
}

/* ================= TRAINING ================= */
async function training(){
  let R;
  try{R = await getJSON('data/training.json')}catch(e){
    $('#app').innerHTML = `<a class="back" href="#/compare">‹ Compare</a><div class="card empty"><b>No training results yet</b>Training runs every Saturday morning. Check back after the first run.</div>${foot()}`;return}
  const tested = R.models.filter(x => x.years.length);
  const yrs = R.test_years.length ? `${R.test_years[0]}–${R.test_years.at(-1)}` : '';
  const beatIdx = tested.filter(x => x.totals.trained > x.totals.index).length;
  const beatDef = tested.filter(x => x.totals.trained > x.totals.default).length;
  const yr = (y, part) => esc(y + (part ? ' to date' : ''));
  const card = x => {
    const mm = S.models.find(q => q.id === x.id) || {role: x.role, profile: x.profile};
    const t = x.totals;
    const won = t.trained > t.index;
    return `<details class="card"><summary class="row between" style="cursor:pointer;list-style:none"><span><b>${esc(mname(mm))}</b><br><span class="tiny muted">Beat the index in ${x.trained_beat_index_years} of ${x.test_years} years${x.recommend ? ' · rule change recommended' : ''}</span></span><span style="text-align:right"><b class="${won ? 'pos' : 'neg'}">${pct(t.trained)}</b><br><span class="tiny muted">index ${pct(t.index)}</span></span></summary>
      <div class="scroll"><table class="tbl"><tr><th>Year</th><th>Index fund</th><th>Default rules</th><th>Trained</th></tr>
      ${x.years.map(r => `<tr><td>${yr(r.year, r.partial)}<div class="tiny muted">${esc(r.chosen)}</div></td><td class="${cls(r.index)}">${pct(r.index)}</td><td class="${cls(r.default)}">${pct(r.default)}</td><td class="${cls(r.trained)}"><b>${pct(r.trained)}</b></td></tr>`).join('')}
      <tr><td><b>All test years</b></td><td class="${cls(t.index)}"><b>${pct(t.index)}</b></td><td class="${cls(t.default)}"><b>${pct(t.default)}</b></td><td class="${cls(t.trained)}"><b>${pct(t.trained)}</b></td></tr></table></div>
      <p class="small" style="margin:10px 0 0">Trained rules beat the index fund in <b>${x.trained_beat_index_years} of ${x.test_years}</b> test years. ${esc(x.verdict)}</p>
      <p class="tiny muted" style="margin:6px 0 0">Now using: ${esc(x.current.label)}. Best over the last 3 years: ${esc(x.best.label)}.</p></details>`;
  };
  $('#app').innerHTML = `<a class="back" href="#/compare">‹ Compare</a>
   <div class="pagehead"><div class="kicker accent">A stricter test</div><h2>Was it skill or hindsight?</h2>
   <p class="small muted">The track record on every other screen runs each model’s <i>current</i> rules on past prices. Those rules were chosen knowing how the past turned out, so the record flatters them. This test asks a harder question: if the rules had been re-picked each year using only the ${R.train_years} years before it, would the model still have beaten the index fund in the year it hadn’t seen?</p></div>
   <div class="banner"><div><b>These numbers won’t match the track record, on purpose</b>It’s a different test: ${esc(yrs)} only, rules re-picked each year, each year scored on its own and then chained. Use the track record to see what happened; use this page to judge how much of it was skill.</div></div>
   ${R.data_source !== 'live' ? '<div class="banner"><div><b>Test data</b>These results come from a fake market.</div></div>' : ''}
   <div class="card"><button class="chip replay term" data-term="simulated" style="margin-bottom:8px">Simulated · stricter test</button><p class="small" style="margin:0">With rules picked without hindsight, <b>${beatIdx} of ${tested.length}</b> models beat the index fund over ${yr(yrs)} after costs. Re-picking rules each year beat simply keeping the default rules for ${beatDef} of ${tested.length}.</p>
   <p class="tiny muted" style="margin:8px 0 0">Data ${esc(fd(R.data_from))} to ${esc(fd(R.data_to))} · updated ${esc(fd(R.generated_at.slice(0, 10)))} · rules only change in Jan, Apr, Jul and Oct, and only with clear evidence.</p></div>
   <div class="banner"><div><b>Why these results are still flattered</b>${R.caveats.map(c => esc(c)).join(' ')}</div></div>
   ${(R.changelog || []).length ? `<div class="card"><h3>Rule changes so far</h3><ul class="small" style="padding-left:18px;margin:0">${R.changelog.slice(-12).reverse().map(c => `<li><b>${esc(fd(c.date))}</b> · ${esc(mname(S.models.find(q => q.id === c.model) || {role: c.model.split('-')[0], profile: c.model.split('-')[1]}))}: ${esc(c.reason)}</li>`).join('')}</ul></div>` : ''}
   <h3 style="margin:18px 0 6px">Each model, all test years after costs <span class="tiny muted">(tap for year by year)</span></h3>
   ${tested.sort((a, b) => (b.totals.trained - b.totals.index) - (a.totals.trained - a.totals.index)).map(card).join('')}
   ${foot()}`;
}

/* ================= TRADE DETAIL ================= */

/* ================= A PLANNED TRADE ================= */
async function planView(mid, code, side){
  const m = S.models.find(x => x.id === mid);if(!m){location.replace('#/');return}
  const d = await model(mid), T_ = d.tracking || {}, c = clock();
  code = decodeURIComponent(code || '');
  let o = (T_.pending_orders || []).find(x => x.code === code && (!side || x.side === side));
  const h = (T_.holdings || []).find(x => x.code === code);
  if(!o && h && h.pending_sell) o = {side: 'sell', code, name: h.name, shares: h.shares, amount: h.value, last_close: h.last, summary: 'Broke a sell rule at the last check.', checks: h.checks, links: h.links, avg_price: h.avg_price, thesis: h.thesis};
  if(!o){$('#app').innerHTML = `<a class="back" href="#/">‹ Today</a><div class="card empty"><b>That plan has already happened</b>It may have filled at the open. See the model’s trades.<br><a href="#/model/${esc(mid)}/trades">Open ${esc(mname(m))} ›</a></div>${foot()}`;return}
  const buy = o.side === 'buy', prof = d.profile_info || {}, rule = k => ((d.rules || []).find(r => r.key === k) || {}).value;
  const stopPct = Math.min(0.5, (prof.trailing_stop || 0.15) * (rule('stop_mult') || 1));
  const px = o.last_close, sh = buy ? o.est_shares : o.shares;
  const gross = sh && px ? sh * px : o.amount;
  const slip = gross ? gross * (S.slippage || 0.002) : null, fee = S.brokerage || 2;
  const total = gross != null ? (buy ? gross + slip + fee : gross - slip - fee) : null;
  const eq = (m.equity || []).at(-1), pv = eq ? eq[1] : S.start_cash, share = gross && pv ? gross / pv : null;
  const others = [];
  for(const mm of S.models){if(mm.id === mid) continue;try{const dd = await model(mm.id);if((dd.tracking?.pending_orders || []).some(x => x.code === code && x.side === o.side)) others.push(mm)}catch(e){}}
  const row = (k, v, note) => `<div class="kv"><span>${k}</span><b>${v}</b>${note ? `<span class="tiny muted">${note}</span>` : ''}</div>`;
  const pnl = !buy && o.avg_price && px ? px / o.avg_price - 1 : null;
  const cost = !buy ? (o.cost != null ? o.cost : h && h.cost != null ? h.cost : (o.avg_price && sh ? o.avg_price * sh + fee : null)) : null;
  const sf = !buy ? fillFor(mid, code, 'sell') : null, sold = sf && !sf.skipped;
  const back = sold ? sf.total : total, net = cost != null && back != null ? back - cost : null;
  const plCard = !buy && net != null ? `<div class="card"><h3>${sold ? 'Result of the sale' : 'Expected result of the sale'}</h3>
     <div style="font-size:28px;font-weight:700;margin:2px 0 4px" class="${cls(net)}">${net >= 0 ? 'Gain' : 'Loss'} ${money(Math.abs(net))} <span style="font-size:18px">(${pct(net / cost)})</span></div>
     ${row('Paid to buy', money(cost), `${sh} × ${price(o.avg_price || (h && h.avg_price))}${o.entry_date || (h && h.entry_date) ? ' on ' + fd(o.entry_date || h.entry_date) : ''}, including $2 brokerage`)}
     ${row(sold ? 'Cash back' : 'Estimated cash back', money(back), sold ? `${sf.shares} × ${price(sf.fill_price)} at today’s open, after $2 brokerage` : `${sh} × ${price(px)} last close, less 0.2% slippage and $2 brokerage`)}
     ${row('Net', `<span class="${cls(net)}">${net >= 0 ? '+' : '−'}${money(Math.abs(net))}</span>`, 'after brokerage both ways')}
     <p class="tiny muted" style="margin:8px 0 0">${sold ? 'From delayed prices; tonight’s check confirms it with the official opening price.' : 'An estimate: the real figure depends on the opening price. If it opens higher, the loss shrinks (or the gain grows), and the reverse.'}</p></div>` : '';
  $('#app').innerHTML = `<a class="back" href="#/">‹ Today</a>
   <div class="pagehead"><div class="row" style="gap:6px;flex-wrap:wrap"><span class="chip ${o.side}">${buy ? 'Buy' : 'Sell'}</span>${chip.when(c)}${FRESH() ? '<span class="chip live">Fresh start</span>' : ''}</div>
     <h2 style="margin-top:8px">${buy ? 'Buy' : 'Sell'} ${esc(o.name)} <span class="muted">(${esc(o.code)})</span></h2>
     <p class="small" style="margin:0">Planned by <a href="#/model/${m.id}">${sic(m.role, 'width:14px;height:14px;vertical-align:-2px')} ${esc(mname(m))}</a> on ${esc(fd(o.decided_on || T_.date))}’s close, ${c.morning ? 'and filled at today’s 10:00 open' : `to fill at the ${esc(fd(c.orderDay))} 10:00 open`}.</p></div>
   <div class="cols model"><div class="side">
   ${(() => {const f = fillFor(mid, code, o.side);return f && f.skipped ? `<div class="card" style="border-color:var(--warn,#e0a040)"><h3>Not bought: the price jumped</h3><p class="small" style="margin:0">It opened at <b>${price(f.open)}</b>, ${upct(f.gap, 1)} above the ${price(f.prev_close)} close the plan was based on. Paying that much more means buying after most of the move has happened (called “chasing”), so the model skipped it. Tonight it re-checks the stock at the new price: if it still passes every check, the buy is planned again for tomorrow.</p></div>` : f ? `<div class="card" style="border-color:var(--accent)"><h3>${buy ? 'Bought' : 'Sold'} at today’s open</h3>
     ${row('Price', price(f.fill_price), `opening price ${price(f.open)} plus 0.2% slippage`)}
     ${row('Shares', String(f.shares), '')}
     ${row(buy ? 'Total paid' : 'Cash back', money(f.total), 'including $2 brokerage')}
     ${buy && f.gain != null ? row('Worth now', money(f.now_value), `${price(f.last)} at ${esc(f.last_at)}. If sold at that price: ${pct(f.gain / f.total)} (${money(f.gain)}) after $2 to buy and $2 to sell`) : ''}
     <p class="tiny muted" style="margin:8px 0 0">Read from 20-minute-delayed prices at ${esc(f.seen_at)}. After the close, the evening check looks up the official opening price and adds the trade to the portfolio. That price is usually the same, or a cent or two off.</p></div>` : ''})()}
   ${plCard}<div class="card"><h3>The order</h3>
     ${buy ? row('Parcel size', o.amount != null ? 'about ' + money(o.amount) : '–', `${share != null ? upct(share, 1) + ' of the portfolio' : ''}`) : row('Parcel size', sh != null ? `all ${sh} shares` : '–', 'sells the whole holding')}
     ${row(buy ? 'Shares (estimate)' : 'Shares', sh != null ? (buy ? '~' : '') + sh : '–', buy ? 'parcel ÷ last close; the real number depends on the opening price' : '')}
     ${row('Last close', px ? price(px) : '–', o.decided_on ? fd(o.decided_on) : '')}
     ${row('Fills at', 'the 10:00 open', 'opening price, about 0.2% worse for slippage')}
     ${row('Brokerage', money(fee), 'per trade, like Superhero')}
     ${total != null ? row(buy ? 'Estimated total cost' : 'Estimated cash back', money(total), 'including brokerage and slippage') : ''}
     ${!buy && o.avg_price ? row('Bought at', price(o.avg_price), pnl != null ? `about ${pct(pnl)} at the last close` : '') : ''}
   </div>
   ${buy ? `<div class="card"><h3>Its plan after buying</h3>
     <p class="small" style="margin:0">${row('Safety sell', px ? `below ~${price(px * (1 - stopPct))}` : `${upct(stopPct)} below its high`, `sells if it falls ${upct(stopPct)} from its highest close after buying`)}
     ${row('Next full review', T_.next_review_in_days != null ? `in ${T_.next_review_in_days} trading day${T_.next_review_in_days === 1 ? '' : 's'}` : '–', 'it sells if the stock stops passing its checks')}
     ${row('Prediction', 'beats the index fund over 3 months', 'every buy is scored on this')}</p></div>` : ''}
   <div class="card"><h3>If you copy it</h3><p class="small" style="margin:0">Before 10:00 on ${esc(fd(c.orderDay))}, ${buy ? `a market buy of about ${sh ? sh + ' ' : ''}${esc(o.code)} shares` : `a market sell of your ${esc(o.code)} shares`} fills at the opening price, as the model’s does. ${buy && o.last_close ? `To match the model’s price-jumped rule, use a <b>limit buy at ${price(o.last_close * 1.05)}</b> (last close ${price(o.last_close)} + 5%): your broker only buys if the opening price is at or below that, so if the stock jumps you skip it just as the model does.` : 'For sells the model accepts any opening price, because a sell is protection.'} The ASX needs at least $500 for a first parcel in a stock. This shows what the model does; it isn’t advice for your situation.</p></div>
   ${others.length ? `<div class="card"><h3>Other models ${buy ? 'buying' : 'selling'} it too</h3><p class="small" style="margin:0">${others.map(x => `<a href="#/plan/${x.id}/${encodeURIComponent(code)}/${o.side}">${esc(mname(x))}</a>`).join(', ')}</p></div>` : ''}
   </div><div>
   <div class="card"><h3>Why</h3><p style="margin:0">${esc(o.summary)}</p>${o.thesis && !buy ? `<p class="small muted" style="margin:8px 0 0">Original reason for buying: ${esc(o.thesis)}</p>` : ''}${o.regime ? `<p class="small muted" style="margin:8px 0 0">${T('mood', 'Market mood')}: ${esc(o.regime)}</p>` : ''}</div>
   ${o.checks && o.checks.length ? `<div class="card"><h3>Checks at the last close</h3>${checksList(o.checks)}</div>` : ''}
   ${o.links && o.links.length ? `<div class="card"><h3>Sources</h3>${linksList(o.links)}</div>` : ''}
   </div></div>${foot()}`;
}

async function tradeView(mid, tid){
  const m = S.models.find(x => x.id === mid);if(!m){location.replace('#/');return}
  const d = await model(mid), t = d.txns.find(x => x.id === decodeURIComponent(tid || ''));if(!t){location.replace('#/model/' + mid + '/trades');return}
  const verb = t.side === 'buy' ? 'Bought' : 'Sold';
  const pred = t.side === 'buy' ? (d.predictions || []).find(p => p.id === 'P-' + t.id) : (d.predictions || []).find(p => t.buy_id && p.id === 'P-' + t.buy_id);
  const tl = t.intraday
    ? `<div class="cur">${esc(fd(t.date))}<br>Decided and filled during trading${t.time ? ' at ' + esc(t.time) : ''}</div>`
    : `<div class="past">${esc(fd(t.decided_on))}<br>Decided after the close</div><div class="cur">${esc(fd(t.date))}<br>Filled at the 10:00 open</div>`;
  $('#app').innerHTML = `<a class="back" href="#/model/${mid}/trades">‹ ${esc(mname(m))}</a>
   <div class="pagehead"><div class="row" style="gap:6px;flex-wrap:wrap"><span class="chip ${t.side}">${verb}</span>${t.intraday ? chip.now(t.time) : chip.done(t.date)}${chip.phase(t.phase)}</div>
     <h2 style="margin-top:8px">${verb} ${esc(t.name)} <span class="muted">(${esc(t.code)})</span></h2></div>
   ${t.phase !== 'live' ? `<div class="banner"><div><b>Simulated trade</b>Made in the run that set up today’s holdings, which started with cash on ${esc(fd(S.first_date))}. It wasn’t made in real time. ${T('simulated', 'What that means')}</div></div>` : ''}
   <div class="card"><div class="small muted" style="margin-bottom:4px">Why, in one line</div><p class="lead">${esc(t.summary)}</p>
     <div class="timeline" style="margin-top:16px">${tl}</div></div>
   <div class="stats">
     <div class="stat"><span class="k">Shares × price</span><span class="v" style="font-size:16px">${t.shares} × ${price(t.price)}</span></div>
     <div class="stat"><span class="k">Value</span><span class="v">${money(t.value)}</span><span class="h">costs ${money(t.fees)}</span></div>
     ${t.pnl != null ? `<div class="stat"><span class="k">Result</span><span class="v ${cls(t.pnl)}">${pct(t.pnl_pct)}</span><span class="h">${money(t.pnl)} after ${t.days_held} days</span></div><div class="stat"><span class="k">Bought</span><span class="v" style="font-size:16px">${esc(fd(t.entry_date))}</span><span class="h">at ${price(t.entry_price)}</span></div>`
       : `<div class="stat"><span class="k">${T('mood', 'Market mood')}</span><span class="v" style="font-size:15px">${esc(t.regime || '–')}</span></div>`}
   </div>
   ${pred ? `<div class="card"><h3>The prediction behind it</h3><p class="small">“${esc(pred.claim)}”, made ${esc(fd(pred.made_on))}, ${T('confidence', Math.round(pred.confidence * 100) + '% sure')}.</p>
     <p style="margin:0">${pred.status === 'open' ? `<span class="chip planned">${icon.clock}Still running · due around ${esc(fd(addDays(pred.made_on, 91)))}</span>` : `<span class="chip ${pred.correct ? 'buy' : 'sell'}">${pred.correct ? 'Came true' : 'Didn’t come true'}</span> <span class="small ${cls(pred.excess)}">${pts(pred.excess)} vs index fund</span>${pred.cause ? `<br><span class="small muted">${esc(pred.cause)}</span>` : ''}`}</p></div>` : ''}
   ${t.checks && t.checks.length ? `<div class="card"><h3>Checks at the time</h3>${checksList(t.checks)}</div>` : ''}
   ${(t.links || []).length ? `<div class="card"><h3>Sources at the time</h3>${linksList(t.links)}${t.phase !== 'live' ? '<p class="tiny muted" style="margin:8px 0 0">Simulated trades link to a dated news search and the company page, since past announcements weren’t recorded.</p>' : ''}</div>` : ''}
   ${foot()}`;
}

/* ================= NEWS & MARKET ================= */
function hl(hs, imp){
  const row = h => `<div class="item" style="cursor:default">${h.image && /^https:\/\//.test(h.image) ? `<img src="${esc(h.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" style="width:64px;height:48px;object-fit:cover;border-radius:8px;flex:none">` : ''}<span class="main"><a href="${esc(safeUrl(h.url))}" target="_blank" rel="noopener noreferrer" class="t" style="font-weight:500">${esc(h.title)}</a><span class="d" style="display:block">${h.date ? esc(fd(h.date)) + ', ' : ''}${esc(h.time)}${h.source ? ' · ' + esc(h.source) : ''} · ${esc(h.topic)}${h.read && h.read.reason ? ' · ' + esc(h.read.reason) : ''}</span></span>${imp(h.read ? h.read.impact : 0)}</div>`;
  const sig = hs.filter(h => h.read && h.read.impact), quiet = hs.filter(h => !(h.read && h.read.impact));
  if(!hs.length) return '<div class="empty" style="padding:12px">No headlines.</div>';
  if(!sig.length) return quiet.map(row).join('');
  return (sig.sort((a, b) => Math.abs(b.read.impact) - Math.abs(a.read.impact)).map(row).join('') || '<div class="small muted" style="padding:4px 16px 10px">None looked likely to move the market.</div>')
    + (quiet.length ? `<details class="x"><summary><span class="main grow small muted">${quiet.length} headline${quiet.length > 1 ? 's' : ''} with no likely effect</span>${icon.chev}</summary>${quiet.map(row).join('')}</details>` : '');
}
const NEWS = {days: null, cache: {}, day: null, page: 0};
function loadNews(day){
  const go = d => {if(!d || NEWS.cache[d]) return Promise.resolve();
    if(!/^\d{4}-\d{2}-\d{2}$/.test(d)) return Promise.resolve();
    return getJSON('data/news/' + d + '.json').then(j => {NEWS.cache[d] = j}).catch(() => {NEWS.cache[d] = {headlines: []}})};
  const p = NEWS.days ? Promise.resolve() : getJSON('data/news/index.json').then(j => {NEWS.days = (j.days || []).filter(d => /^\d{4}-\d{2}-\d{2}$/.test(d))}).catch(() => {NEWS.days = []});
  return p.then(() => {NEWS.day = day || NEWS.day || NEWS.days[0] || null;return go(NEWS.day)}).then(() => {if((location.hash || '').startsWith('#/market')) route(true)});
}
function newsDayHeads(N){
  const d = NEWS.day, j = d && NEWS.cache[d];
  if(j) return j.headlines || [];
  return N ? (N.headlines || []) : [];
}
function market(){
  const N = M.news_watch, c = clock(), r = M.rba_cash_rate;
  if(NEWS.days === null || (NEWS.day && !NEWS.cache[NEWS.day])) loadNews();
  const ds = NEWS.days || [], di = ds.indexOf(NEWS.day);
  const dayPick = ds.length ? `<div class="row" style="gap:8px;padding:0 16px 10px;flex-wrap:wrap">
    <button class="btn" data-fn="newsDay" data-arg="${esc(ds[di + 1] || '')}" ${di < 0 || di >= ds.length - 1 ? 'disabled' : ''} aria-label="Previous day">‹</button>
    <label class="datewrap"><span class="datein">${NEWS.day === c.date ? 'Today' : NEWS.day === addDays(c.date, -1) ? 'Yesterday' : esc(fd(NEWS.day))} ▾</span><input type="date" data-newsdate="1" value="${esc(NEWS.day || '')}" min="${esc(ds.at(-1))}" max="${esc(ds[0])}" aria-label="Pick a day"></label>
    <button class="btn" data-fn="newsDay" data-arg="${esc(ds[di - 1] || '')}" ${di <= 0 ? 'disabled' : ''} aria-label="Next day">›</button>
    ${di > 0 ? `<button class="chip" data-fn="newsDay" data-arg="${esc(ds[0])}">Back to today</button>` : ''}
    <span class="tiny muted">${ds.length} days saved</span></div>` : '';
  const imp = x => x > 0 ? `<span class="chip buy">+${x}</span>` : x < 0 ? `<span class="chip sell">${x}</span>` : '<span class="chip">0</span>';
  const lab = {halt: ['warn', 'Trading halt'], bad: ['sell', 'Bad news'], good: ['buy', 'Good news'], neutral: ['', 'Neutral']};
  const nw = !N ? `<div class="card empty"><b>No news checks recorded yet</b>The news watch runs during ASX trading hours.</div>` : `
   <div class="card"><div class="row between"><h3 style="margin:0">News watch</h3>${N.date === c.date && c.state === 'open' ? chip.now(N.checked_at) : `<span class="chip">Last checked ${esc(fd(N.date))}, ${esc(N.checked_at)}</span>`}</div>
     <p class="small" style="margin:8px 0 0">ASX 200 ${N.date === c.date ? 'today' : 'on ' + fd(N.date)}: <b class="${cls(N.index_change)}">${N.index_change == null ? 'not trading' : pct(N.index_change)}</b>${N.prices_as_of ? ` <span class="muted">(${T('delayed', 'about 20 minutes old')}, as at ${esc(N.prices_as_of)})</span>` : ''} ${N.shock ? '<span class="chip sell">Market shock rule triggered</span>' : ''}</p>
     <p class="tiny muted" style="margin:6px 0 0">Only the four “+ news” models act during the day. The rest read the same news at the evening review. Headlines are read by ${esc(N.reader)}.</p></div>
   <div class="card tight"><h3>What the news models did</h3>${(N.actions || []).map(a => `<a class="item" href="#/model/${esc(a.model)}"><span class="code">${esc(a.code)}</span><span class="main"><span class="t">${esc(a.action)} ${esc(a.code)}</span><span class="d" style="display:block">${esc(a.why)}</span><span class="chips">${chip.now(a.time)}<span class="chip">${esc((S.models.find(x => x.id === a.model) && mname(S.models.find(x => x.id === a.model))) || a.model)}</span></span></span></a>`).join('') || '<div class="empty" style="padding:12px">No reactions.</div>'}</div>
   <div class="card tight"><h3>Announcements from companies the models own or watch</h3>${(N.announcements || []).map(a => {const l = lab[a.label] || ['', a.label];return `<div class="item" style="cursor:default"><span class="code">${esc(a.code)}</span><span class="main"><a href="${esc(safeUrl(a.url))}" target="_blank" rel="noopener noreferrer" class="t">${esc(a.headline)}</a>${a.reason ? `<span class="d" style="display:block">${esc(a.reason)}</span>` : ''}</span><span class="chip ${l[0]}">${esc(l[1])}</span></div>`}).join('') || '<div class="empty" style="padding:12px">None so far.</div>'}</div>
`;
  const hcard = `<div class="card tight" id="hcard"><h3>Market headlines <span class="grow"></span><span class="tiny muted">${T('impact')}</span></h3>${dayPick}${headSort()}<div class="tiny muted" style="padding:0 16px 8px"><span class="hov">Hover over a score for the quick read; click it for the bigger picture: what the news could do to the world and to Australian shares.</span><span class="tap">Tap a score to see how the model reads it and the bigger picture: what the news could do to the world and to Australian shares.</span></div>${(() => {
    const hs = sortHeads(newsDayHeads(N)), per = 20, pages = Math.max(1, Math.ceil(hs.length / per)), pg = Math.min(NEWS.page || 0, pages - 1);
    if(!hs.length) return '<div class="empty" style="padding:12px">No headlines.</div>';
    const nav = pages > 1 ? `<div class="row between" style="padding:10px 16px"><button class="btn" data-fn="hpage" data-arg="${pg - 1}" ${pg === 0 ? 'disabled' : ''}>‹ Newer</button><span class="small muted">Page ${pg + 1} of ${pages} · ${hs.length} headlines</span><button class="btn" data-fn="hpage" data-arg="${pg + 1}" ${pg >= pages - 1 ? 'disabled' : ''}>Older ›</button></div>` : '';
    return hs.slice(pg * per, pg * per + per).map(h => headRow(h, imp)).join('') + nav})()}</div>`;
  $('#app').innerHTML = `<div class="pagehead"><h2>News</h2></div>
   <div class="cols news"><div>${hcard}</div><div>${nw}
   ${(M.links || []).length ? `<div class="card"><h3>Official sources</h3>${linksList(M.links.map(l => ({kind: 'Source', ...l})))}</div>` : ''}</div></div>${foot()}`;
}

/* ================= ABOUT ================= */
function about(){
  const sub = location.hash.split('/')[2];
  $('#app').innerHTML = `<div class="pagehead"><h2>How Tideline works</h2><p class="tagline">Above the line, or below it.</p></div>
   <div class="card"><p>${S.models.length} practice portfolios each started with ${money(S.start_cash)}. Each copies one investing <b>${T('style', 'style')}</b> at one <b>${T('risk', 'risk setting')}</b>, and every one is measured against an ${T('index', 'index fund')}.</p>
   <p>Every evening after the market closes, each model checks its holdings and, on review days, looks for new stocks. Its trades happen at <b>10:00 the next trading day</b>, so you always see the plan before it happens. Only the “+ news” models trade during the day.</p>
   <p style="margin:0">Each model has one track record. Before ${esc(fdy(S.live_start))} it’s ${T('simulated', 'simulated')}: today’s rules run on prices back to ${esc(fdy(REC.dates[0]))}, which flatters the models. From then on it’s ${T('live', 'live')}. Every number says which, and a period that crosses the line says how many of its days are live.</p></div>
   <h2>The four styles</h2>${Object.entries(S.roles).map(([k, r]) => `<div class="card"><div class="row">${sic(k)}<b>${esc(r.name)}</b></div><p class="small" style="margin:6px 0 4px">${esc(r.description)}</p><div class="tiny muted">Copies ${esc(r.copies)}</div></div>`).join('')}
   <h2>The four risk settings</h2>${S.profiles.map(p => `<div class="card"><b>${RISK[p.id]}</b> <span class="tiny muted">(${esc(p.name)} in the code)</span><ul class="small" style="padding-left:18px;margin:6px 0 0">${rulesText(p).map(x => `<li>${x}</li>`).join('')}</ul></div>`).join('')}
   <h2 id="terms">What the words mean</h2><div class="card tight">${Object.entries(G).map(([k, g]) => `<details class="x"><summary><span class="main grow"><span class="t">${esc(g.label)}</span><span class="d" style="display:block">${esc(g.was)}</span></span>${icon.chev}</summary><div class="body" style="padding-left:16px"><p class="small" style="margin:0">${esc(g.text)}</p></div></details>`).join('')}</div>
   <h2>Honest limits</h2><div class="card small">${(S.notes || []).map(n => `<p>${esc(n)}</p>`).join('')}<p style="margin:0">Prices are free data and can be wrong or late. Check the company’s own announcements before acting on anything you see here.</p></div>
   <div class="card"><div class="row"><div class="grow"><b class="small">Evening reminder</b><div class="tiny muted">A weekday 8pm calendar reminder to check the new plans.</div></div><button class="btn" data-fn="ics">${icon.bell}Add</button></div></div>
   <div class="card small"><b>This is a learning tool, not financial advice.</b> No real money moves, and nothing here recommends buying or selling anything. It shows what rule-based models did and why, so you can judge the reasoning yourself.</div>${foot()}`;
  if(sub === 'terms') setTimeout(() => $('#terms')?.scrollIntoView(), 0);
}

/* ---------- tap-to-explain sheet ---------- */
function openSheet(k){
  const g = G[k];if(!g) return;
  $('#sheet').innerHTML = `<div class="sheet-bg" data-fn="close"><div class="sheet" role="dialog" aria-modal="true" aria-labelledby="sh-t"><div class="grip"></div><h3 id="sh-t">${esc(g.label)}</h3><div class="alt">Also called: ${esc(g.was)}</div><p>${esc(g.text)}</p><button class="btn full" data-fn="close">Got it</button></div></div>`;
  $('#sheet .btn').focus();
}
function closeSheet(){const s = $('#sheet');if(s) s.innerHTML = ''}

/* ---------- calendar reminder (.ics, made in the browser) ---------- */
function ics(){
  const c = clock(), d = (isTradingDay(c.date) ? c.date : nextTradingDay(c.date)).replace(/-/g, '');
  const url = location.href.split('#')[0];
  const body = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Tideline//EN', 'BEGIN:VEVENT', 'UID:arena-evening@asx-arena', 'DTSTAMP:' + new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z',
    `DTSTART;TZID=Australia/Sydney:${d}T200000`, 'DURATION:PT10M', 'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR', 'SUMMARY:Tideline: tonight’s plans are in',
    `DESCRIPTION:See what the models plan for tomorrow's 10am open. ${url}`, 'URL:' + url, 'BEGIN:VALARM', 'TRIGGER:PT0M', 'ACTION:DISPLAY', 'DESCRIPTION:Tideline plans', 'END:VALARM', 'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
  const a = document.createElement('a');a.href = URL.createObjectURL(new Blob([body], {type: 'text/calendar'}));a.download = 'tideline-evening-reminder.ics';document.body.appendChild(a);a.click();
  setTimeout(() => {URL.revokeObjectURL(a.href);a.remove()}, 1000);
}

/* ---------- events (no inline handlers: CSP) ---------- */
const FN = {
  resetLayout: () => {store.set('layout', null);route(true)},
  setRisk: a => {UI.risk = a;store.set('risk', a);route(true)},
  toggleMode: () => {switchMode().catch(() => {})},
  setPeriod: a => {UI.period = a;store.set('period', a);route(true)},
  setSort: a => {UI.sort = a;route(true)},
  setCRisk: a => {UI.crisk = a;route(true)},
  setTx: a => {UI.txf = a;UI.txn = 60;route(true)},
  more: () => {UI.txn += 60;route(true)},
  newsDay: a => {if(!a) return;NEWS.day = a;NEWS.page = 0;loadNews(a)},
  setSty: a => {UI.sty = a;store.set('sty2', a);route(true)},
  pin: a => {const f = follows(), on = f.includes(a), nf = on ? f.filter(x => x !== a) : f.concat([a]);store.set('follows', nf);
    if(!on) store.set('mine', a);else if(store.get('mine', null) === a) store.set('mine', nf.at(-1) || null);route(true)},
  setHSort: a => {UI.hsort = a;store.set('hsort', a);NEWS.page = 0;if($('#todaynews')) fillTodayNews();else route(true)},
  refreshMkts: () => refreshMarkets(true),
  why: (a, e) => {const r = e.target.closest('.hrow');if(r) r.classList.toggle('open')},
  hpage: a => {NEWS.page = Math.max(0, +a || 0);route(true);const h = $('#hcard');if(h) h.scrollIntoView({block: 'start'})},
  close: (a, e) => {if(e.target.dataset.fn === 'close') closeSheet()},
  ics,
  theme: () => {const l = document.documentElement.getAttribute('data-theme') === 'light';if(l) document.documentElement.removeAttribute('data-theme');else document.documentElement.setAttribute('data-theme', 'light');store.set('theme', l ? 'dark' : 'light');themeBtn();route(true)},
};
function themeBtn(){const b = $('#theme');if(!b) return;const l = document.documentElement.getAttribute('data-theme') === 'light';b.innerHTML = l ? icon.moon : icon.sun;b.setAttribute('aria-label', l ? 'Switch to dark mode' : 'Switch to light mode');b.dataset.fn = 'theme';
  const m = document.querySelector('meta[name=theme-color]');if(m) m.setAttribute('content', l ? '#f3f6fa' : '#0a0f1c')}
themeBtn();
document.addEventListener('click', e => {
  const t = e.target.closest('.term');if(t){e.preventDefault();e.stopPropagation();openSheet(t.dataset.term);return}
  const b = e.target.closest('[data-fn]');if(b){if(b.closest('a')) e.preventDefault();FN[b.dataset.fn]?.(b.dataset.arg, e);return}
  const r = e.target.closest('[data-href]');if(r && !e.target.closest('a')) location.hash = r.dataset.href;
});
document.addEventListener('keydown', e => {if(e.key === 'Escape') closeSheet()});
document.addEventListener('toggle', e => {const g = e.target.dataset && e.target.dataset.grp;if(!g) return;
  const o = new Set(store.get('nextOpenGroups', []));e.target.open ? o.add(g) : o.delete(g);store.set('nextOpenGroups', [...o])}, true);
document.addEventListener('change', e => {
  if(e.target.dataset && e.target.dataset.newsdate){
    const v = e.target.value, ds = NEWS.days || [];if(!v || !ds.length) return;
    const pick = ds.includes(v) ? v : (ds.find(d => d <= v) || ds.at(-1));   // nearest saved day on or before
    NEWS.day = pick;NEWS.page = 0;loadNews(pick);return;
  }
  const k = e.target.dataset && e.target.dataset.cust;if(!k || !e.target.value) return;
  const c = {...UI.custom, [k]: e.target.value};
  if(c.from > c.to){if(k === 'from') c.to = c.from;else c.from = c.to}
  UI.custom = c;store.set('custom', c);route(true);
});
load();
