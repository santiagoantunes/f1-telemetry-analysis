// F1 25 live dashboard: receives samples from server.py and draws them.

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const C = {
  accent: css('--accent'), green: css('--green'), yellow: css('--yellow'), red: css('--red'),
  orange: css('--orange'), cold: css('--cold'), purple: css('--purple'), muted: css('--muted'), faint: css('--faint'),
};
const STATE_COLOR = { full: C.green, lift: C.yellow, brake: C.red };

// '#00d2be' + 0.3 -> 'rgba(0, 210, 190, 0.3)'
function rgba(hex, a) {
  const n = parseInt(hex.replace('#', ''), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

// ---------------------------------------------------------------- state
let ref = null, refVersion = -1;   // your best lap at this track, from earlier sessions
let sample = null;                 // newest sample from the game
let lapNum = null, sectorNow = 1;
let trail = [];                    // this lap on the map: {d, x, y, s}   (s = full / lift / brake)
let trace = [];                    // this lap over distance: {d, v, t, b, delta}
let splits = [];                   // lap time when S2 and S3 started, and at the line
let sectorClass = [];              // colour of each finished sector, frozen when it's done
let bestSector = [null, null, null];
let ghost = null, ghostVersion = -1;      // the lap you race against (your best, or a real driver)
let ghostOnLive = true;                   // show the ghost on the Live tab's map too
let cornersDone = new Set();              // corners already compared on this lap
let cornerRows = [];                      // this lap's corner-by-corner results
let coachFeed = [];                       // newest coach messages first
let dirty = true;

// ---------------------------------------------------------------- team colours (names only, no logos)
const TEAMS = [                    // official 2026 team colours, as FastF1 reports them
  { name: 'Default', color: '#00d2be', drivers: '' },
  { name: 'Mercedes', color: '#00D7B6', drivers: 'RUS · ANT' },
  { name: 'Ferrari', color: '#ED1131', drivers: 'LEC · HAM' },
  { name: 'McLaren', color: '#F47600', drivers: 'NOR · PIA' },
  { name: 'Red Bull', color: '#4781D7', drivers: 'VER · HAD' },
  { name: 'Aston Martin', color: '#229971', drivers: 'ALO · STR' },
  { name: 'Williams', color: '#1868DB', drivers: 'ALB · SAI' },
  { name: 'Alpine', color: '#00A1E8', drivers: 'GAS · COL' },
  { name: 'Racing Bulls', color: '#6C98FF', drivers: 'LAW · LIN' },
  { name: 'Audi', color: '#F50537', drivers: 'HUL · BOR' },
  { name: 'Haas', color: '#9C9FA2', drivers: 'OCO · BEA' },
  { name: 'Cadillac', color: '#909090', drivers: 'PER · BOT' },
];

let myTeam = 'Default';             // the team colour you picked = your team (for the team widgets)
function setTheme(team) {
  myTeam = team.name;
  document.documentElement.style.setProperty('--accent', team.color);
  C.accent = team.color;
  try { localStorage.setItem('theme', team.name); } catch (e) { /* private mode: don't remember */ }
  document.querySelectorAll('.theme-item').forEach((el) => el.classList.toggle('active', el.dataset.name === team.name));
  invalidateMaps(); dirty = true;
}

TEAMS.forEach((team) => {
  const item = document.createElement('button');
  item.className = 'theme-item';
  item.dataset.name = team.name;
  item.style.setProperty('--c', team.color);
  item.innerHTML = `<i></i><span>${team.name}</span><small>${team.drivers}</small>`;
  item.addEventListener('click', () => { setTheme(team); $('themeMenu').classList.remove('open'); });
  $('themeMenu').appendChild(item);
});
$('themeBtn').addEventListener('click', (e) => { e.stopPropagation(); $('themeMenu').classList.toggle('open'); });
document.addEventListener('click', (e) => { if (!$('themeMenu').contains(e.target)) $('themeMenu').classList.remove('open'); });

// ---------------------------------------------------------------- tabs
document.querySelectorAll('.tab').forEach((btn) => btn.addEventListener('click', () => {
  document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b === btn));
  document.querySelectorAll('.tabpanel').forEach((p) => p.classList.toggle('active', p.id === `tab-${btn.dataset.tab}`));
  invalidateMaps(); dirty = true;
}));
window.addEventListener('resize', () => { invalidateMaps(); dirty = true; });

// ---------------------------------------------------------------- server connection
// Browsers allow only 6 open connections per site, and every dashboard tab keeps one open for the stream.
// So a tab gives its connection back after 30 s in the background (or when it's closed), and takes it
// again when you look at it. Otherwise a 7th tab would wait forever, stuck on "Connecting".
let es = null, hideTimer = null;
function connect() {
  if (es) return;
  es = new EventSource('/stream');                   // Server-Sent Events: the server pushes, we listen
  es.onopen = () => { setConnection(true); checkBoot(); };
  es.onerror = () => setConnection(false);           // the browser reconnects by itself
  es.onmessage = (e) => onSample(JSON.parse(e.data));
}
// the server restarted (an update): reload so the page matches its code
let serverBoot = null;
function checkBoot() {
  fetch('/api/mode').then((r) => r.json()).then((r) => {
    if (serverBoot && r.boot && r.boot !== serverBoot) location.reload();
    serverBoot = r.boot || serverBoot;
  }).catch(() => {});
}
function disconnect() {
  if (es) { es.close(); es = null; }
}
document.addEventListener('visibilitychange', () => {
  clearTimeout(hideTimer);
  if (document.hidden) hideTimer = setTimeout(disconnect, 30000);
  else connect();
});
window.addEventListener('pagehide', disconnect);
window.addEventListener('pageshow', (e) => { if (e.persisted) connect(); });   // back to a page Safari kept in memory

function setConnection(on) {
  const state = !on ? 'off' : !sample ? 'wait' : sample.replay ? 'replay' : 'on';   // a replay isn't live
  $('conn').className = `conn ${state}`;
  $('conn').querySelector('span').textContent = {
    on: 'Receiving', replay: 'Playing', off: 'Offline',
    wait: mode === 'replay' ? 'Pick a recording in Session' : 'Waiting for the game',
  }[state];
  $('sStop').hidden = state !== 'replay';
  updateSetup();
}

// ---------------------------------------------------------------- Live / Replay mode
// Live: the dashboard shows the game and records it. Replay: it plays your recordings and ignores the game
// (nothing is recorded, so you can just play). The server remembers the choice.
let mode = 'live';
function showMode(m) {
  mode = m;
  document.querySelectorAll('#modeSeg button').forEach((b) => b.classList.toggle('active', b.dataset.mode === m));
  setConnection(!!es && es.readyState === 1);
}
async function switchMode(m) {
  let res = null;
  try { res = await getJSON(`/api/mode?set=${m}`, 10000); } catch (e) { return e.name === 'AbortError' ? null : serverOld(); }
  resetLive();
  showMode(res.mode);
  if (res.mode === 'replay') document.querySelector('.tab[data-tab="session"]').click();   // pick what to play
  else { document.querySelector('.tab[data-tab="live"]').click(); ps5Open(true); }   // Live: how to connect the PS5, and whether it is
}
document.querySelectorAll('#modeSeg button').forEach((b) => b.addEventListener('click', () => { if (b.dataset.mode !== mode) switchMode(b.dataset.mode); }));
fetch('/api/mode').then((r) => r.json()).then((r) => showMode(r.mode)).catch(serverOld);
// the page is newer than the server that's running (it reads new files, but runs old code until restarted)
function serverOld() {
  $('conn').className = 'conn off';
  $('conn').querySelector('span').textContent = 'Server needs a restart';
  $('conn').title = 'In Terminal: cd ~/Documents/F1-Telemetry/03_ps5_telemetry/dashboard && ./autostart.sh restart';
}

// PS5 panel (click the status in Live mode): the settings to type in on the PS5, and whether it's sending.
// It opens by itself when you switch to Live and closes once your data arrives.
let ps5Timer = null;
function ps5Open(on) {
  $('ps5Pop').hidden = !on;
  if (on && !ps5Timer) { checkPs5(); ps5Timer = setInterval(checkPs5, 1500); }
  if (!on && ps5Timer) { clearInterval(ps5Timer); ps5Timer = null; }
}
function updateSetup() {                                // data arrived, or Replay mode: the panel isn't needed
  if (sample || mode !== 'live') ps5Open(false);
}
async function checkPs5() {
  let r;
  try { r = await (await fetch('/api/mode')).json(); } catch (e) { return; }
  $('ps5Ip').textContent = r.ip || 'not on Wi-Fi';
  $('ps5Port').textContent = r.port;
  const g = r.game && r.game.seconds_ago < 5 ? r.game : null;      // heard from the game in the last 5 s
  let dot = '', state, hint;
  if (!g) {
    state = 'Waiting for the PS5';
    hint = 'Set these on the PS5, then start a session: the game only sends data on track. Same Wi-Fi as this Mac.';
  } else if (g.format !== 2025) {
    dot = 'bad'; state = `Connected, but UDP Format is ${g.format}`;
    hint = 'Set UDP Format to 2025. The dashboard reads the 2025 format only.';
  } else {
    dot = 'ok'; state = 'Connected to the PS5';
    hint = `Receiving from ${g.from}. Your data shows up once you're on track.`;
  }
  $('ps5Dot').className = dot; $('ps5State').textContent = state; $('ps5Hint').textContent = hint;
}
$('conn').addEventListener('click', (e) => {
  e.stopPropagation();
  if (mode === 'replay') { document.querySelector('.tab[data-tab="session"]').click(); return; }   // pick a recording
  ps5Open($('ps5Pop').hidden);
});
$('ps5Pop').addEventListener('click', (e) => e.stopPropagation());
document.addEventListener('click', () => ps5Open(false));
$('ps5Copy').addEventListener('click', async () => {
  const ip = $('ps5Ip').textContent;
  try { await navigator.clipboard.writeText(ip); }
  catch (e) {                                          // no clipboard (iPad over http): select it so you can copy
    const range = document.createRange(); range.selectNodeContents($('ps5Ip'));
    getSelection().removeAllRanges(); getSelection().addRange(range); return;
  }
  $('ps5Copy').textContent = 'Copied'; setTimeout(() => { $('ps5Copy').textContent = 'Copy'; }, 1500);
});

// race start: the game says each time a red light comes on, and when they go out
let lightsShown = null;
function showLights(n) {
  if (n === undefined) n = null;
  if (n === lightsShown) return;
  lightsShown = n;
  $('lights').hidden = n === null;
  if (n === null) return;
  $('lights').querySelectorAll('i').forEach((el, k) => el.classList.toggle('on', k < n));
  $('lightsText').textContent = n === 0 ? 'LIGHTS OUT' : '';
}

// back to an empty screen (a replay stopped, or the mode changed) without reloading the page
const liveBlank = [...document.querySelectorAll('#tab-live .live-grid .card:not([data-widget="news"], [data-widget="teamnews"], [data-widget="team"]) *, #track, #session')].map((el) =>
  [el, el.children.length ? null : el.textContent, el.className, el.getAttribute('style')]);
function resetLive() {
  liveBlank.forEach(([el, text, cls, style]) => {
    if (text !== null) el.textContent = text;
    el.className = cls;
    if (style === null) el.removeAttribute('style'); else el.setAttribute('style', style);
  });
  showLights(null);
  sample = null; lapNum = null; sectorNow = 1; trail = []; trace = []; splits = []; sectorClass = [];
  bestSector = [null, null, null]; cornersDone = new Set(); cornerRows = []; cued = new Set(); spoken = new Set();
  renderCornerTable();
  if (typeof recentLaps !== 'undefined') { recentLaps.length = 0; renderRecentLaps(); }   // widgets.js
  if (typeof drvListKey !== 'undefined') drvListKey = '';
  setConnection(!!es && es.readyState === 1);
  dirty = true;
}

async function loadReference(version) {
  refVersion = version;
  ref = await (await fetch('/api/reference')).json();
  forgetVoiceMemory();                               // corners may have moved: start fresh
  $('refNote').textContent = ref.available ? `Reference · lap ${ref.lap} · ${fmt(ref.lap_time)}` : 'No reference lap yet';
  $('refTime').textContent = ref.available ? fmt(ref.lap_time) : '–';
  invalidateMaps(); dirty = true;
  coachGhost();
}

function drivingState(s) {
  if (s.brake > 0.1) return 'brake';
  return s.throttle >= 0.95 ? 'full' : 'lift';
}

function onSample(s) {
  if (s.ref_version !== refVersion) loadReference(s.ref_version);
  if (s.ghost_version !== ghostVersion) loadGhost(s.ghost_version);
  const first = !sample;
  const modeChanged = !!sample && sample.replay !== s.replay;   // a replay started or stopped
  if (s.mode && s.mode !== mode) showMode(s.mode);   // switched on another screen
  showLights(s.lights);

  if (s.lap !== lapNum) {                              // a new lap started
    if (lapNum !== null && typeof onLapDone === 'function') onLapDone(sample, s);   // Recent laps widget
    if (lapNum !== null && s.last_lap_s) { splits[2] = s.last_lap_s; finishSector(2); }
    trail = []; trace = []; lapNum = s.lap; sectorNow = s.sector;
    // Session tab open on the recording you're making: add the lap you just finished (after the file saves)
    if ($('tab-session').classList.contains('active') && sessCurrent && $('sFile').value === sessCurrent) setTimeout(loadSession, 1500);
    cornersDone = new Set(); cornerRows = []; renderCornerTable(); cued = new Set(); spoken = new Set();
    if (s.lap_distance < 100) { splits = []; sectorClass = []; }
  }
  if (s.sector > sectorNow && sample) {                // crossed into S2 or S3
    splits[s.sector - 2] = sample.lap_time_s;
    finishSector(s.sector - 2);
  }
  sectorNow = s.sector;

  // flashback: the distance jumped back, so drop what was erased
  while (trace.length && trace[trace.length - 1].d > s.lap_distance + 1) trace.pop();
  while (trail.length && trail[trail.length - 1].d > s.lap_distance + 1) trail.pop();

  if (s.lap_distance >= 0) {
    const last = trace[trace.length - 1];
    if (!last || s.lap_distance - last.d >= 2) {       // one point every 2 m is smooth and light
      trace.push({ d: s.lap_distance, v: s.speed, t: s.throttle, b: s.brake, delta: s.delta, lt: s.lap_time_s, g: s.gear });
      trail.push({ d: s.lap_distance, x: s.x, y: -s.z, s: drivingState(s), g: s.gear });
    }
  }
  sample = s;
  if (first || modeChanged) setConnection(true);
  checkCorners(s);
  checkCues(s);
  checkExits(s);
  dirty = true;
}

// F1 TV colours: purple = best ever (beats your session best AND the reference),
// green = faster than the reference, yellow = slower
function finishSector(i) {
  if (splits[i] == null || (i && splits[i - 1] == null)) return;
  const mine = splits[i] - (i ? splits[i - 1] : 0);
  const cs = compSplits();
  const theirs = cs ? cs[i] - (i ? cs[i - 1] : 0) : null;
  const best = bestSector[i];
  if (theirs != null && mine <= theirs && (best == null || mine <= best)) sectorClass[i] = 's-purple';
  else if (theirs != null && mine <= theirs) sectorClass[i] = 's-green';
  else sectorClass[i] = 's-yellow';
  if (best == null || mine < best) bestSector[i] = mine;
}

// ---------------------------------------------------------------- helpers
function fmt(sec) {
  if (sec == null || isNaN(sec)) return '–';
  const m = Math.floor(sec / 60);
  return `${m}:${(sec - m * 60).toFixed(3).padStart(6, '0')}`;
}
const signed = (d) => `${d > 0 ? '+' : d < 0 ? '−' : ''}${Math.abs(d).toFixed(3)}`;

function tyreColor(t) {                              // rough windows: cold, good, hot, overheating
  if (t == null) return C.faint;
  if (t < 75) return C.cold;
  if (t < 100) return C.green;
  if (t < 110) return C.orange;
  return C.red;
}

function fit(canvas) {                               // sharp drawing on retina screens
  const r = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const W = Math.max(1, Math.round(r.width * dpr)), H = Math.max(1, Math.round(r.height * dpr));
  if (canvas.width !== W || canvas.height !== H) { canvas.width = W; canvas.height = H; }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, r.width, r.height);
  return { ctx, w: r.width, h: r.height, dpr };
}

// ---------------------------------------------------------------- numbers
const RING = 2 * Math.PI * 33;                         // circumference of the tyre rings

// ERS: the battery holds 4 MJ, and the rules let you deploy up to 4 MJ per lap
const ERS_MAX_MJ = 4;
const ERS_MODES = ['None', 'Medium', 'Hotlap', 'Overtake'];      // the game's deploy modes 0-3

function updateErs(s) {
  const mode = $('ersMode');
  if (s.ers_store_mj == null) {                                   // older recordings have no ERS columns
    $('ers').style.width = '0%';
    $('ersTxt').textContent = '–';
    mode.textContent = 'ERS';
    mode.className = 'meta pill';
    $('ersLap').textContent = 'ERS this lap: not in this recording';
    return;
  }
  const pct = Math.max(0, Math.min(100, Math.round(s.ers_store_mj / ERS_MAX_MJ * 100)));
  $('ers').style.width = `${pct}%`;
  $('ersTxt').textContent = `${pct}%`;
  mode.textContent = `ERS · ${ERS_MODES[s.ers_mode] ?? s.ers_mode}`;
  mode.className = 'meta pill' + (s.ers_mode === 3 ? ' boost' : s.ers_mode > 0 ? ' on' : '');
  $('ersLap').innerHTML = `ERS this lap: used <b>${s.ers_deployed_mj.toFixed(1)}</b> / ${ERS_MAX_MJ} MJ · recovered <b>${s.ers_harvested_mj.toFixed(1)}</b> MJ`;
}

function updateText(s) {
  $('track').textContent = s.track && s.track !== 'unknown' ? s.track : 'Waiting for data';
  $('session').textContent = `Lap ${s.lap}`;
  $('lapNo').textContent = s.lap;
  $('speed').textContent = Math.round(s.speed);
  $('gear').textContent = s.gear === 0 ? 'N' : s.gear < 0 ? 'R' : s.gear;
  $('rpm').textContent = Math.round(s.rpm).toLocaleString('en-US');
  $('drs').classList.toggle('on', s.drs === 1);

  const thr = Math.round(s.throttle * 100), brk = Math.round(s.brake * 100);
  $('thr').style.width = `${thr}%`; $('thrTxt').textContent = `${thr}%`;
  $('brk').style.width = `${brk}%`; $('brkTxt').textContent = `${brk}%`;
  $('steer').style.left = `calc(${50 + s.steer * 50}% - 5px)`;
  $('steerTxt').textContent = s.steer.toFixed(2);
  updateErs(s);

  // delta: negative = ahead. Against the ghost when you're racing one, otherwise against your best lap
  const vsGhost = deltaVsGhost();
  const who = vsGhost ? ghostName() : 'your best lap';
  $('deltaWho').textContent = `vs ${who}`;
  const d = vsGhost ? (s.lap_distance >= 0 ? s.lap_time_s - ghostTimeAt(s.lap_distance) : null) : s.delta;
  const el = $('delta');
  if (d == null) {
    el.textContent = '–'; el.className = 'delta';
    $('deltaSub').textContent = vsGhost ? 'Starts when you cross the line' : 'Starts once you have a valid lap at this track';
  } else {
    el.textContent = signed(d);
    el.className = `delta ${Math.abs(d) < 0.0005 ? '' : d < 0 ? 'ahead' : 'behind'}`;
    $('deltaSub').textContent = Math.abs(d) < 0.0005 ? `Level with ${who}` : d < 0 ? `Ahead of ${who}` : `Behind ${who}`;
  }

  $('cur').textContent = fmt(s.lap_time_s);
  if (ref && ref.available && s.lap_distance >= 0) {
    const pct = Math.min(100, Math.round((s.lap_distance / ref.length) * 100));
    $('prog').style.width = `${pct}%`; $('progTxt').textContent = `${pct}%`;
  }
  $('invalid').classList.toggle('show', s.lap_invalid === 1);
  $('last').textContent = fmt(s.last_lap_s);
  $('best').textContent = fmt(s.session_best);

  // the lap card's comparison line follows the delta: the ghost's lap time while you race it
  $('refLabel').textContent = vsGhost && ghost.type === 'real' ? `${ghost.label} · ghost` : 'Reference';
  $('traceCmp').textContent = vsGhost && ghost.type === 'real' ? ghost.label : 'Reference';
  $('refTime').textContent = vsGhost && ghost.lap_time ? fmt(ghost.lap_time) : ref && ref.available ? fmt(ref.lap_time) : '–';

  // sectors: my time and the difference to the same sector of the ghost / reference lap
  const refSplits = compSplits();
  [0, 1, 2].forEach((i) => {
    const box = $(`s${i + 1}`);
    let cls = 'sector', time = '–', diff = '';
    if (splits[i] != null && i < s.sector - 1 && (i === 0 || splits[i - 1] != null)) {
      const mine = splits[i] - (i ? splits[i - 1] : 0);
      time = mine.toFixed(3);
      if (refSplits) {
        diff = signed(mine - (refSplits[i] - (i ? refSplits[i - 1] : 0)));
        cls += ` ${sectorClass[i] || ''}`;
      }
    } else if (i === s.sector - 1) {
      cls += ' now';
      const start = i ? splits[i - 1] : 0;            // unknown if you joined in the middle of a lap
      if (start != null) time = (s.lap_time_s - start).toFixed(1);
    }
    box.className = cls;
    box.querySelector('b').textContent = time;
    box.querySelector('small').textContent = diff;
  });

  // tyre rings: how full the ring is = temperature between 40 and 130 °C. Game order: RL, RR, FL, FR
  ['RL', 'RR', 'FL', 'FR'].forEach((pos, i) => {
    const t = s[`tyre_temp_${pos.toLowerCase()}`];
    const ring = $(`r${pos}`), fg = ring.querySelector('.fg');
    const frac = t == null ? 0 : Math.min(1, Math.max(0, (t - 40) / 90));
    fg.style.strokeDasharray = `${frac * RING} ${RING}`;
    fg.style.stroke = tyreColor(t);
    ring.querySelector('b').textContent = t == null ? '–' : `${t}°`;
    ring.querySelector('.brake').textContent = s.brake_temps ? `Brake ${s.brake_temps[i]}°` : '';
  });
}

// ---------------------------------------------------------------- rev gauge
function drawGauge(s) {
  const { ctx, w, h } = fit($('gauge'));
  const cx = w / 2, cy = h * 0.47;
  const r = Math.max(40, Math.min(w * 0.42, h * 0.44));
  const start = 0.75 * Math.PI, sweep = 1.5 * Math.PI;   // 270°, open at the bottom
  const frac = s ? Math.min(1, Math.max(0, (s.rpm - 4000) / (13500 - 4000))) : 0;
  // keep the numbers centred in the arc, and the gear in the gap at the bottom, at any card size
  // (the arc ends at 0.71 r below the centre, so the gear sits in the opening under it)
  document.querySelector('.gauge-center').style.top = `${cy - r * 0.1}px`;
  document.querySelector('.gear').style.top = `${cy + r * 0.86}px`;
  $('speed').style.fontSize = `${Math.round(Math.min(64, r * 0.52))}px`;

  ctx.lineCap = 'round';
  ctx.lineWidth = 10;
  ctx.strokeStyle = '#212125';
  ctx.beginPath(); ctx.arc(cx, cy, r, start, start + sweep); ctx.stroke();

  // the filled part changes colour along the arc: green, then yellow, then red near the limiter
  const color = (f) => (f < 0.62 ? C.green : f < 0.86 ? C.yellow : C.red);
  const steps = 90;
  ctx.lineCap = 'butt';
  for (let k = 0; k < steps * frac; k++) {
    const f0 = k / steps, f1 = Math.min(frac, (k + 1) / steps);
    ctx.strokeStyle = color(f0);
    ctx.beginPath(); ctx.arc(cx, cy, r, start + f0 * sweep, start + f1 * sweep + 0.004); ctx.stroke();
  }
  // small ticks every 1,000 rpm
  ctx.strokeStyle = '#3a3a40'; ctx.lineWidth = 1.5;
  for (let rpm = 4000; rpm <= 13000; rpm += 1000) {
    const a = start + ((rpm - 4000) / 9500) * sweep;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(a) * (r - 14), cy + Math.sin(a) * (r - 14));
    ctx.lineTo(cx + Math.cos(a) * (r - 19), cy + Math.sin(a) * (r - 19));
    ctx.stroke();
  }
}

// ---------------------------------------------------------------- corner numbers on a map
// Each number goes beside its corner, on the side facing away from the rest of the track,
// so it can't look like it belongs to a straight that runs close by.
function drawCornerNumbers(ctx, corners, track) {    // corners: [{n, a, b}], track: [[a, b], ...] (screen pixels)
  const placed = [];
  const clearance = (x, y) => {                      // distance to the nearest piece of track or other number
    let best = Infinity;
    for (let k = 0; k < track.length; k += 2) best = Math.min(best, Math.hypot(track[k][0] - x, track[k][1] - y));
    placed.forEach(([px, py]) => { best = Math.min(best, Math.hypot(px - x, py - y) * 0.8); });
    return best;
  };
  ctx.font = '500 11px Inter, sans-serif'; ctx.fillStyle = C.muted; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  corners.forEach((c) => {
    let i = 0, d0 = Infinity;                          // the corner's point on the drawn track
    track.forEach((p, k) => { const d = Math.hypot(p[0] - c.a, p[1] - c.b); if (d < d0) { d0 = d; i = k; } });
    const p0 = track[Math.max(0, i - 3)], p1 = track[Math.min(track.length - 1, i + 3)];
    const len = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]) || 1;
    const nx = -(p1[1] - p0[1]) / len, ny = (p1[0] - p0[0]) / len;   // perpendicular to the track
    let best = null;
    for (const side of [1, -1]) for (const dist of [15, 21]) {
      const x = track[i][0] + nx * side * dist, y = track[i][1] + ny * side * dist;
      const score = clearance(x, y);
      if (!best || score > best.score) best = { x, y, score };
    }
    ctx.fillText(c.n, best.x, best.y);
    placed.push([best.x, best.y]);
  });
  ctx.textBaseline = 'alphabetic';
}

// ---------------------------------------------------------------- track maps (Live and Ghost tabs)
const maps = {
  live: { canvas: $('map'), layer: null, project: null, ghostTab: false },
  ghost: { canvas: $('ghostMap'), layer: null, project: null, ghostTab: true },
};
function invalidateMaps() { Object.values(maps).forEach((m) => { m.layer = null; }); }
const ghostReady = () => ghost && ghost.status === 'ready' && ref && ref.available;
const ghostShown = (m) => ghostReady() && (m.ghostTab || ghostOnLive);

// position on the reference lap's path at a distance into the lap (outline points are every 5 m)
function posAt(d) {
  const o = ref.outline, f = Math.min(o.length - 1.001, Math.max(0, d / 5)), i = Math.floor(f), k = f - i;
  return [o[i][0] + (o[i + 1][0] - o[i][0]) * k, o[i][1] + (o[i + 1][1] - o[i][1]) * k];
}

function buildStaticLayer(m, w, h, dpr) {
  const pts = ref && ref.available ? ref.outline.map(([x, y]) => ({ x, y })) : trail;
  if (pts.length < 10) return null;
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = 34, scale = Math.min((w - 2 * pad) / (maxX - minX || 1), (h - 2 * pad) / (maxY - minY || 1));
  const ox = (w - (maxX - minX) * scale) / 2, oy = (h - (maxY - minY) * scale) / 2;
  const project = (x, y) => [ox + (x - minX) * scale, oy + (maxY - y) * scale];   // canvas y points down
  m.project = project;

  const layer = document.createElement('canvas');
  layer.width = Math.round(w * dpr); layer.height = Math.round(h * dpr);
  const ctx = layer.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  const path = (list) => {
    ctx.beginPath();
    list.forEach((p, i) => { const [a, b] = project(p[0], p[1]); i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); });
  };
  path(pts.map((p) => [p.x, p.y]));
  if (ref && ref.available) ctx.closePath();
  ctx.strokeStyle = '#232327'; ctx.lineWidth = 12; ctx.stroke();       // the track

  // where the ghost braked: a hollow red outline around that part of the track
  if (ghostShown(m)) {
    let i = 0;
    while (i < ghost.brake.length) {
      if (ghost.brake[i] <= 0.1) { i++; continue; }
      const run = [];
      while (i < ghost.brake.length && ghost.brake[i] > 0.1) { run.push(ref.outline[Math.min(i, ref.outline.length - 1)]); i++; }
      if (run.length < 2) continue;
      path(run); ctx.strokeStyle = 'rgba(239, 75, 75, 0.9)'; ctx.lineWidth = 13; ctx.stroke();
      path(run); ctx.strokeStyle = '#18181b'; ctx.lineWidth = 9.5; ctx.stroke();
    }
  }
  path(pts.map((p) => [p.x, p.y]));
  if (ref && ref.available) ctx.closePath();
  ctx.strokeStyle = '#303036'; ctx.lineWidth = 1; ctx.stroke();        // centre line

  if (ref && ref.available) {
    const tick = (d, color, width, label) => {
      const [x, y] = posAt(d), [x2, y2] = posAt(d + 10);
      const [a, b] = project(x, y), [a2, b2] = project(x2, y2);
      const n = Math.atan2(b2 - b, a2 - a) + Math.PI / 2;               // perpendicular to the track
      ctx.strokeStyle = color; ctx.lineWidth = width;
      ctx.beginPath(); ctx.moveTo(a - Math.cos(n) * 10, b - Math.sin(n) * 10); ctx.lineTo(a + Math.cos(n) * 10, b + Math.sin(n) * 10); ctx.stroke();
      if (label) {
        ctx.fillStyle = C.muted; ctx.font = '500 10px Inter, sans-serif'; ctx.textAlign = 'center';
        ctx.fillText(label, a + Math.cos(n) * 22, b + Math.sin(n) * 22 + 3);
      }
    };
    tick(0, '#f2f2f3', 2.5, 'Start');
    tick(ref.sector_d[0], '#55555c', 1.5, 'S2');
    tick(ref.sector_d[1], '#55555c', 1.5, 'S3');
    drawCornerNumbers(ctx, ref.corners.map((c) => { const [a, b] = project(c.x, c.y); return { n: c.label, a, b }; }),
                      pts.map((p) => project(p.x, p.y)));
  }
  return layer;
}

function drawMap(m) {
  const { ctx, w, h, dpr } = fit(m.canvas);
  if (w < 2 || h < 2) return;                        // not on screen (e.g. the Track map widget was removed)
  // without a reference lap the track comes from this lap's path, so keep rebuilding it
  if (!m.layer || !(ref && ref.available)) m.layer = buildStaticLayer(m, w, h, dpr);
  if (!m.layer) {
    ctx.fillStyle = C.muted; ctx.font = '400 14px Inter, sans-serif'; ctx.textAlign = 'center';
    ctx.fillText('The track appears when data arrives', w / 2, h / 2);
    return;
  }
  ctx.drawImage(m.layer, 0, 0, w, h);
  const P = m.project;

  // this lap, one path per colour so it stays light
  ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = 3.5;
  let i = 1;
  while (i < trail.length) {
    const st = trail[i].s;
    ctx.strokeStyle = STATE_COLOR[st];
    ctx.beginPath(); ctx.moveTo(...P(trail[i - 1].x, trail[i - 1].y));
    while (i < trail.length && trail[i].s === st) { ctx.lineTo(...P(trail[i].x, trail[i].y)); i++; }
    ctx.stroke();
  }

  // the ghost: an outlined ring with its name, where it was at this same lap time
  if (ghostShown(m) && sample && sample.lap_distance >= 0) {
    const [a, b] = P(...posAt(ghostDistAt(sample.lap_time_s)));
    ctx.fillStyle = 'rgba(10, 10, 11, 0.75)'; ctx.beginPath(); ctx.arc(a, b, 8, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#e9e9ec'; ctx.lineWidth = 2.5; ctx.beginPath(); ctx.arc(a, b, 8, 0, Math.PI * 2); ctx.stroke();
    ctx.font = '600 11px Inter, sans-serif'; ctx.textAlign = 'center'; ctx.fillStyle = '#e9e9ec';
    ctx.fillText(ghost.label, a, b - 15);
  }
  // you
  if (sample) {
    const [a, b] = P(sample.x, -sample.z);
    ctx.fillStyle = rgba(C.accent, 0.18); ctx.beginPath(); ctx.arc(a, b, 13, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = C.accent; ctx.beginPath(); ctx.arc(a, b, 6, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#f2f2f3'; ctx.lineWidth = 2; ctx.stroke();
  }
}

// ---------------------------------------------------------------- ghost
const interp = (x, xs, ys) => {                      // like np.interp, for sorted xs
  if (x <= xs[0]) return ys[0];
  if (x >= xs[xs.length - 1]) return ys[ys.length - 1];
  let lo = 0, hi = xs.length - 1;
  while (hi - lo > 1) { const mid = (lo + hi) >> 1; xs[mid] <= x ? (lo = mid) : (hi = mid); }
  return ys[lo] + ((ys[hi] - ys[lo]) * (x - xs[lo])) / (xs[hi] - xs[lo]);
};
const ghostTimeAt = (d) => interp(d, ghost.dist, ghost.lap_time_s);   // ghost's lap time at a distance
const ghostName = () => (ghost && ghost.type === 'best' ? 'your best lap' : ghost ? ghost.label : 'ghost');

// the Live delta follows the ghost while you race one (you can switch back to your reference lap)
let deltaPref = 'ghost';
const deltaVsGhost = () => ghostReady() && ghostOnLive && deltaPref === 'ghost';
function updateDeltaToggle() {
  $('deltaMode').hidden = !(ghostReady() && ghostOnLive && ghost.type === 'real');   // "best" ghost = the reference anyway
  document.querySelectorAll('#deltaMode button').forEach((b) => b.classList.toggle('active', b.dataset.mode === deltaPref));
}
document.querySelectorAll('#deltaMode button').forEach((b) => b.addEventListener('click', () => {
  deltaPref = b.dataset.mode; updateDeltaToggle(); dirty = true;
}));
const ghostDistAt = (t) => interp(t, ghost.lap_time_s, ghost.dist);   // ghost's distance at a lap time

// the sector times we compare with: the ghost's while you race it, otherwise your reference lap's
function compSplits() {
  if (!(ref && ref.available)) return null;
  if (deltaVsGhost()) return [ghostTimeAt(ref.sector_d[0]), ghostTimeAt(ref.sector_d[1]), ghostTimeAt(ref.length)];
  return ref.sectors;
}

async function loadGhost(version) {
  ghostVersion = version;
  ghost = await (await fetch('/api/ghost')).json();
  forgetVoiceMemory();                               // a different ghost brakes in different places
  const st = $('gStatus');
  st.className = `meta ${ghost.status}`;
  st.textContent = { idle: 'Off', loading: 'Loading…', ready: 'Ready', error: 'Error' }[ghost.status] || ghost.status;
  document.querySelectorAll('#gType button').forEach((b) => b.classList.toggle('active', b.dataset.type === ghost.type));
  $('realFields').hidden = ghost.type !== 'real';
  $('gLoad').disabled = ghost.status === 'loading';
  $('gName').textContent = ghost.status !== 'ready' ? 'ghost' : ghost.type === 'best' ? 'your best lap' : ghost.label;
  $('gTitle').textContent = ghost.status === 'ready' ? ghost.title : ghost.message || 'Choose a ghost to race';
  $('ghostToggle').hidden = ghost.status !== 'ready';
  $('ghostToggle').textContent = `Ghost · ${ghost.label || ''}`;
  $('ghostToggle').classList.toggle('on', ghostOnLive);
  document.querySelector('.ghost-key').hidden = !(ghost.status === 'ready' && ghostOnLive);
  $('coachLive').hidden = true;
  deltaPref = 'ghost';                              // a new ghost: race it
  updateDeltaToggle();
  invalidateMaps(); dirty = true;
  coachGhost();
}

function requestGhost(type) {
  const q = new URLSearchParams({ type, driver: $('gDriver').value || 'ANT', year: $('gYear').value, session: $('gSession').value });
  fetch(`/api/ghost/set?${q}`);                      // the stream tells us when it's ready
}
document.querySelectorAll('#gType button').forEach((btn) => btn.addEventListener('click', () => {
  document.querySelectorAll('#gType button').forEach((b) => b.classList.toggle('active', b === btn));
  $('realFields').hidden = btn.dataset.type !== 'real';
  if (btn.dataset.type === 'real') loadDrivers();
  else requestGhost(btn.dataset.type);              // real waits for the Load button
}));
$('gLoad').addEventListener('click', () => requestGhost('real'));
$('ghostToggle').addEventListener('click', () => {
  ghostOnLive = !ghostOnLive;
  $('ghostToggle').classList.toggle('on', ghostOnLive);
  document.querySelector('.ghost-key').hidden = !ghostOnLive;
  updateDeltaToggle();
  invalidateMaps(); dirty = true;
});
const FALLBACK_DRIVERS = TEAMS.slice(1).flatMap((t) => t.drivers.split(' · ').map((code) => ({ code, name: code, team: t.name })));
let driversKey = null;

function fillDrivers(list) {
  const sel = $('gDriver'), keep = sel.value || 'ANT';
  sel.innerHTML = '';
  const teams = [...new Set(list.map((d) => d.team))];
  teams.forEach((team) => {
    const group = document.createElement('optgroup');
    group.label = team;
    list.filter((d) => d.team === team).forEach((d) => {
      const o = document.createElement('option');
      o.value = d.code; o.textContent = d.name === d.code ? d.code : `${d.code} · ${d.name}`;
      group.appendChild(o);
    });
    sel.appendChild(group);
  });
  sel.value = list.some((d) => d.code === keep) ? keep : list[0].code;
}

async function loadDrivers() {
  const key = `${$('gYear').value}|${$('gSession').value}|${ref && ref.track}`;
  if (key === driversKey) return;
  driversKey = key;
  $('driverHint').textContent = 'Loading drivers…';
  try {
    const q = new URLSearchParams({ year: $('gYear').value, session: $('gSession').value });
    const res = await (await fetch(`/api/drivers?${q}`)).json();
    if (!res.ok) throw new Error(res.message);
    fillDrivers(res.drivers);
    $('driverHint').textContent = `${res.drivers.length} drivers in that session`;
  } catch (e) {
    fillDrivers(FALLBACK_DRIVERS);
    $('driverHint').textContent = 'Showing the 2026 grid (couldn\'t load that session\'s drivers)';
    driversKey = null;                                // try again next time
  }
}
fillDrivers(FALLBACK_DRIVERS);
$('gYear').addEventListener('change', loadDrivers);
$('gSession').addEventListener('change', loadDrivers);

// after each corner: compare your braking point, minimum speed, gear and time with the ghost's
function checkCorners(s) {
  if (!ghostReady() || !ref.corners.length || s.lap_distance < 0) return;
  const cs = ref.corners;
  // flashback: forget corners you haven't really finished any more
  cornersDone.forEach((k) => { if (zoneEnd(k) > s.lap_distance) { cornersDone.delete(k); cornerRows = cornerRows.filter((r) => r.k !== k); } });
  for (let k = 0; k < cs.length - 1; k++) {        // the last corner's zone ends at the line
    if (cornersDone.has(k) || s.lap_distance < zoneEnd(k)) continue;
    cornersDone.add(k);
    const row = compareCorner(k);
    if (row) { cornerRows.push(row); coach(row); }
  }
  renderCornerTable();
}
const zoneStart = (k) => (k === 0 ? 0 : (ref.corners[k - 1].d + ref.corners[k].d) / 2);
const zoneEnd = (k) => (k === ref.corners.length - 1 ? ref.length : (ref.corners[k].d + ref.corners[k + 1].d) / 2);

function compareCorner(k, until) {                  // until: stop early (the voice judges at the corner exit)
  const zs = zoneStart(k), ze = until ?? zoneEnd(k), apex = ref.corners[k].d;
  const mine = trace.filter((p) => p.d >= zs && p.d <= ze);
  if (mine.length < 5 || mine[0].d > zs + 30) return null;       // joined in the middle of this corner
  const myBrakeP = mine.find((p) => p.d <= apex + 20 && p.b > 0.1);
  const myMin = mine.reduce((a, p) => (p.v < a.v ? p : a));
  
  const idx = ghost.dist.map((d, i) => i).filter((i) => ghost.dist[i] >= zs && ghost.dist[i] <= ze);
  const gBrakeI = idx.find((i) => ghost.dist[i] <= apex + 20 && ghost.brake[i] > 0.1);
  const gMinI = idx.reduce((a, i) => (ghost.speed[i] < ghost.speed[a] ? i : a), idx[0]);
  // where each of you comes OFF the brake (trail braking = carrying a little brake toward the apex)
  const myRelP = mine.filter((p) => p.d <= apex + 20 && p.b > 0.1).pop();
  const gRelI = idx.filter((i) => ghost.dist[i] <= apex + 20 && ghost.brake[i] > 0.1).pop();

  // time you lost (+) or gained (−) here, split in two: metres where you're BOTH flat out are the car
  // (power and drag), everything else (braking, turning, part throttle) is your driving
  let dt = 0, dtCar = 0;
  for (let i = 1; i < mine.length; i++) {
    const a = mine[i - 1], b = mine[i];
    const step = (b.lt - a.lt) - (ghostTimeAt(b.d) - ghostTimeAt(a.d));
    dt += step;
    if (b.t >= 0.95 && interp(b.d, ghost.dist, ghost.throttle) >= 0.95) dtCar += step;
  }
  return {
    k, n: ref.corners[k].n, label: ref.corners[k].label, dt, dtCar, dtDrive: dt - dtCar, real: ghost.type === 'real',
    myBrake: myBrakeP ? Math.round(myBrakeP.d) : null, gBrake: gBrakeI != null ? Math.round(ghost.dist[gBrakeI]) : null,
    myMin: Math.round(myMin.v), gMin: Math.round(ghost.speed[gMinI]),
    myGear: myMin.g, gGear: Math.round(ghost.gear[gMinI]),
    myRel: myRelP ? Math.round(myRelP.d) : null, gRel: gRelI != null ? Math.round(ghost.dist[gRelI]) : null,
  };
}

let coachMode = 'detailed';
try { coachMode = localStorage.getItem('coachMode') || 'detailed'; } catch (e) { /* ignore */ }

function setCoachMode(mode) {
  coachMode = mode;
  try { localStorage.setItem('coachMode', mode); } catch (e) { /* ignore */ }
  document.querySelectorAll('#coachMode button').forEach((b) => b.classList.toggle('active', b.dataset.mode === mode));
  renderCoach();
}
document.querySelectorAll('#coachMode button').forEach((b) => b.addEventListener('click', () => setCoachMode(b.dataset.mode)));

// against a real driver only the driving part is judged (the car part isn't you); against yourself it's all driving
const judged = (r) => (r.real ? r.dtDrive : r.dt);
const carNote = (r) => (r.real && Math.abs(r.dtCar) >= 0.05 ? r.dtCar : null);

const ORD = { 1: '1st', 2: '2nd', 3: '3rd' };
const ord = (n) => ORD[n] || `${n}th`;
const cap = (t) => t[0].toUpperCase() + t.slice(1);

// "Detailed": the numbers
function detailedText(r, who) {
  const parts = [];
  if (r.myBrake != null && r.gBrake != null) {
    const diff = r.myBrake - r.gBrake;               // + = you braked later
    if (diff > 8) parts.push(`braked ${diff} m later than ${who}`);
    else if (diff < -8) parts.push(`braked ${-diff} m earlier than ${who}`);
  } else if (r.gBrake != null) parts.push(`${who} braked here and you didn't`);
  else if (r.myBrake != null) parts.push(`${who} didn't brake here`);
  const dv = r.myMin - r.gMin;
  if (Math.abs(dv) >= 3) parts.push(`${Math.abs(dv)} km/h ${dv > 0 ? 'faster' : 'slower'} at the apex`);
  if (r.myRel != null && r.gRel != null && Math.abs(r.myRel - r.gRel) > 20)
    parts.push(`off the brake ${Math.abs(r.myRel - r.gRel)} m ${r.myRel < r.gRel ? 'earlier' : 'later'} than ${who}`);
  if (r.myGear !== r.gGear) parts.push(`gear ${r.myGear} vs ${r.gGear}`);
  let text = cap(parts.length ? parts.join(', ') : `matched ${who}`);
  if (carNote(r) != null) text += ` · car on the straight ${signed(r.dtCar)}`;
  return text;
}

// "Simple": what happened and what to do, in plain words
function simpleText(r, who) {
  const later = r.myBrake != null && r.gBrake != null ? r.myBrake - r.gBrake : null;   // + = you braked later
  const dv = r.myMin - r.gMin;                                                       // + = you were faster
  let t;
  if (later == null) {
    if (r.gBrake != null) {
      t = `${cap(who)} braked here and you didn't.`;
      t += dv < -3 ? ' You still came out slower, so a short tap of the brake could give you a cleaner corner.'
        : dv > 3 ? ' You kept more speed: fast, as long as you stay on the track.' : '';
    } else if (r.myBrake != null) {
      t = `You braked here but ${who} didn't. Try just lifting off the throttle instead.`;
    } else {
      t = dv < -3 ? `You were ${Math.abs(dv)} km/h slower than ${who} here. Try to keep more speed and get back on the throttle earlier.`
        : dv > 3 ? `You carried more speed through here than ${who}. Nice.` : `Same speed as ${who} here.`;
    }
  } else if (later > 8 && dv < -3 && judged(r) < -0.02) {
    t = `You braked later than ${who} and slowed down more, but you won the time back on the exit.`;
  } else if (later > 8 && dv < -3) {
    t = 'You braked too late, so you had to slow down a lot more. Brake a little earlier and you\'ll get through the corner faster.';
  } else if (later > 8) {
    t = `You braked later than ${who} and still kept your speed. Great corner.`;
  } else if (later < -8 && dv > 3) {
    t = 'Braking earlier paid off: you carried more speed through the corner.';
  } else if (later < -8 && judged(r) < -0.02) {
    t = `You braked earlier than ${who} and still came out ahead: a clean, safe corner.`;
  } else if (later < -8) {
    t = `You braked earlier than ${who} and didn't get any speed back for it. Try braking a little later.`;
  } else if (dv < -3 && judged(r) >= -0.02) {
    t = 'You braked in the right place but slowed down too much. Let go of the brake a bit sooner.';
  } else if (dv < -3) {
    t = `Lower apex speed than ${who}, but a better exit: it paid off.`;
  } else if (dv > 3) {
    t = `Same braking point as ${who}, and more speed through the corner. Good.`;
  } else {
    t = offEarly(r) ? `Same braking point as ${who}.` : `You matched ${who} here.`;
  }
  if (offEarly(r) && judged(r) > 0.02) t += ` You came off the brake ${r.gRel - r.myRel} m before ${who}: keep a little brake on as you turn in, closer to the apex.`;
  if (r.myGear < r.gGear) t += ` You dropped to ${ord(r.myGear)} gear where ${who} used ${ord(r.gGear)}: that usually means you slowed down too much.`;
  const j = judged(r);
  if (j > 0.02) t += ` That cost you ${j.toFixed(2)} s.`;
  else if (j < -0.02) t += ` That won you ${Math.abs(j).toFixed(2)} s.`;
  const car = carNote(r);
  if (car != null) t += car > 0 ? ` Another ${car.toFixed(2)} s was their car on the straight, not you.`
                                : ` Your car gained ${Math.abs(car).toFixed(2)} s on the straight.`;
  return t;
}

function coach(r) {
  coachFeed.unshift({ ...r, who: ghost.type === 'best' ? 'your best lap' : ghost.label });
  coachFeed = coachFeed.slice(0, 40);
  renderCoach();
  lastThrough[r.label] = coachFeed[0];               // remembered for the warning before this corner next lap
  prefetch(cueLine(coachFeed[0]));                   // make next lap's warning now, so it plays on time
}

// ---------------------------------------------------------------- voice (Delta speaks)
// Two moments per corner, in the voice of the Detailed / Simple switch:
//  - BEFORE it (about 3 s before the ghost's braking point): one thing to change from your last lap there.
//    Quiet if last time was fine.
//  - AFTER it: how it went. A warning for the next corner always wins over a review of the last one.
// Uses the browser's built-in speech (Web Speech API) and the most natural English voice on the Mac.
let voiceOn = false;           // off on every page load: browsers only let a page talk after a click anyway
// Piper (the neural voice) answers from the server? Declared up here: pickVoice below reads it straight away,
// and Safari has its voices ready at once (this was "Cannot access 'neural' before initialization" in Safari)
let neural = false, sayId = 0;
const canSpeak = 'speechSynthesis' in window;
let voice = null, cueTalking = false;
const lastThrough = {};        // corner label -> your last result there against this ghost
let cued = new Set();          // corners already warned about on this lap
let brakeCache = null;         // where the ghost starts braking for each corner (metres)

function pickVoice() {         // a British voice, and its Premium / Enhanced version if the Mac has it
  const score = (v) => (/premium/i.test(v.name) ? 4 : 0) + (/enhanced/i.test(v.name) ? 3 : 0) +
    (v.lang === 'en-GB' ? 2 : 0) +
    (/^(Daniel|Arthur|Serena|Kate|Oliver|Stephanie|Martha|Google UK English)/.test(v.name) ? 1 : 0);
  const list = canSpeak ? speechSynthesis.getVoices().filter((v) => v.lang.startsWith('en')) : [];
  voice = list.sort((a, b) => score(b) - score(a))[0] || null;
  if (voice && !neural) $('coachVoice').title = `Voice: ${voice.name}`;
}
if (canSpeak) { pickVoice(); speechSynthesis.addEventListener('voiceschanged', pickVoice); }

// how a voice should say the ghost: "Antonelli", not "ant"
const SURNAMES = { ANT: 'Antonelli', RUS: 'Russell', VER: 'Verstappen', HAD: 'Hadjar', LEC: 'Leclerc', HAM: 'Hamilton',
  NOR: 'Norris', PIA: 'Piastri', ALO: 'Alonso', STR: 'Stroll', GAS: 'Gasly', COL: 'Colapinto', SAI: 'Sainz', ALB: 'Albon',
  OCO: 'Ocon', BEA: 'Bearman', LAW: 'Lawson', LIN: 'Lindblad', HUL: 'Hulkenberg', BOR: 'Bortoleto', PER: 'Perez', BOT: 'Bottas' };
function spokenWho(who) {
  if (ghost.type === 'best') return 'your best lap';
  const opt = document.querySelector(`#gDriver option[value="${who}"], #bDriver option[value="${who}"]`);
  const full = opt && opt.textContent.includes(' · ') ? opt.textContent.split(' · ')[1] : null;
  return full ? full.split(' ').slice(-1)[0] : SURNAMES[who] || who.split('').join(' ');
}
const turnName = (label) => (label.startsWith('T') ? `Turn ${label.slice(1)}` : `Corner ${label.slice(1)}`);
const amountSaid = (sec) => {
  const t = Math.round(Math.abs(sec) * 10);
  return Math.abs(sec) >= 1 ? `${Math.abs(sec).toFixed(1)} seconds` : t <= 1 ? 'a tenth' : `${t} tenths`;
};

// the one thing to change, from a corner result (same rules as the Simple text)
// came off the brake 20 m+ before the ghost: not trail braking into the corner
const offEarly = (r) => r.myRel != null && r.gRel != null && r.myRel - r.gRel < -20;

function fixFor(r) {
  const later = r.myBrake != null && r.gBrake != null ? r.myBrake - r.gBrake : null;   // + = you braked later
  const dv = r.myMin - r.gMin;
  const m = (x) => Math.max(10, Math.round(Math.abs(x) / 10) * 10);                   // nearest 10 m
  if (later == null) {
    if (r.gBrake != null && dv < -3) return { kind: 'tap' };
    if (r.myBrake != null && r.gBrake == null) return { kind: 'lift' };
    if (dv < -3) return { kind: 'speed', kph: Math.abs(dv) };
  } else if (later > 8 && dv < -3) return { kind: 'earlier', metres: m(later) };
  else if (later < -8) return { kind: 'later', metres: m(later) };
  else if (offEarly(r)) return { kind: 'trail', metres: m(r.myRel - r.gRel) };
  else if (dv < -3) return { kind: 'release' };
  if (r.myGear < r.gGear) return { kind: 'gear', gear: r.gGear };
  return null;
}

// BEFORE the corner: one thing to change, against whoever you're racing. Quiet if last time was fine.
function cueLine(r) {
  const f = judged(r) > 0.05 ? fixFor(r) : null;
  if (!f) return null;
  const who = spokenWho(r.who), detailed = coachMode !== 'simple';
  const fix = {
    earlier: detailed ? `Brake about ${f.metres} metres earlier, like ${who}.` : `Brake earlier, like ${who}.`,
    later: detailed ? `Brake about ${f.metres} metres later, like ${who}.` : `You can brake later, like ${who}.`,
    trail: detailed ? `Carry the brake about ${f.metres} metres closer to the apex, like ${who}.` : `Carry the brake closer to the apex, like ${who}.`,
    tap: `${cap(who)} brakes here. Give it a tap.`,
    lift: `Just lift here, like ${who}.`,
    speed: `Carry more speed through the apex, like ${who}.`,
    release: `Release the brake sooner, like ${who}.`,
    gear: `Use ${ord(f.gear)} gear, like ${who}.`,
  }[f.kind];
  return `${turnName(r.label)}. ${fix}`;
}

// AFTER the corner (at its exit): how it went against whoever you're racing. Short, so it's done before the next one.
function voiceLine(r) {
  const name = turnName(r.label), who = spokenWho(r.who), j = judged(r), amount = amountSaid(j);
  if (Math.abs(j) < 0.05) return `${name}. Level with ${who}.`;
  if (j < 0) return `${name}. ${cap(amount)} up on ${who}. Nice.`;
  const f = fixFor(r);
  if (coachMode === 'simple') {
    const tip = f && { earlier: 'Brake earlier.', later: 'Brake later.', trail: 'Carry the brake closer to the apex.', tap: 'Tap the brake.', lift: 'Just lift.',
      speed: 'Carry more speed.', release: 'Release the brake sooner.', gear: `Use ${ord(f.gear)} gear.` }[f.kind];
    return `${name}. ${cap(amount)} down on ${who}.${tip ? ' ' + tip : ''}`;
  }
  // detailed: the one fact that explains it
  const later = r.myBrake != null && r.gBrake != null ? r.myBrake - r.gBrake : null, dv = r.myMin - r.gMin;
  let fact = '';
  if (later != null && Math.abs(later) > 8) fact = `You braked ${Math.abs(later)} metres ${later > 0 ? 'later' : 'earlier'} than ${who}.`;
  else if (r.gBrake != null && r.myBrake == null) fact = `${cap(who)} braked, you didn't.`;
  else if (r.myRel != null && r.gRel != null && Math.abs(r.myRel - r.gRel) > 20)
    fact = r.myRel < r.gRel ? `You came off the brake ${r.gRel - r.myRel} metres before ${who}.` : `You held the brake ${r.myRel - r.gRel} metres longer than ${who}.`;
  else if (Math.abs(dv) >= 3) fact = `${Math.abs(dv)} kilometres an hour ${dv > 0 ? 'faster' : 'slower'} at the apex.`;
  else if (r.myGear !== r.gGear) fact = `${ord(r.myGear)} gear, ${who} used ${ord(r.gGear)}.`;
  return `${name}. ${cap(amount)} down on ${who}. ${fact}`.trim();
}

// the review is spoken at the corner exit (150 m after the apex), not halfway to the next corner
let spoken = new Set();
function checkExits(s) {
  if (!voiceOn || !ghostReady() || !ref || !ref.corners || s.lap_distance < 0) return;
  ref.corners.forEach((c, k) => {
    const at = Math.min(zoneEnd(k), c.d + 150);
    if (s.lap_distance < at - 60) spoken.delete(k);          // flashback to before the exit: allowed again
    if (spoken.has(k) || s.lap_distance < at || s.lap_distance > at + 150) return;   // never long after the corner
    spoken.add(k);
    // the next corner has a warning to give and its time has come: skip this review (it would land in that braking zone)
    const next = ref.corners[k + 1], nextLast = next && lastThrough[next.label];
    if (nextLast && cueLine(nextLast) && brakeCache && s.lap_distance >= brakeCache[k + 1] - leadFor(s)) return;
    const r = compareCorner(k, at);
    if (r) say(voiceLine({ ...r, who: ghost.type === 'best' ? 'your best lap' : ghost.label }));
  });
}

// ask the server to make a line now, so it's ready (cached) when it's needed
function prefetch(text) {
  if (!voiceOn || !neural || !text) return;
  fetch('/api/say', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) }).catch(() => {});
}

// Piper (neural voice, on this Mac) when the server has it, otherwise the Mac's built-in voice
const voiceAudio = new Audio();                      // one player, reused: Safari only unlocks sound per player
const SILENT_WAV = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=';
async function checkNeural() {
  try { const v = await (await fetch('/api/voice')).json(); neural = v.neural; if (neural) $('coachVoice').title = `Voice: ${v.name} (Piper)`; }
  catch (e) { neural = false; }
}

// team-radio feel: a short chirp before each line, and the voice filtered like a radio (thin, band-limited)
let radio = null;
const CHIRP_MS = 150;
function radioInit() {                               // during the Voice click: browsers only start audio after a click
  if (radio) { if (radio.ctx.state !== 'running') radio.ctx.resume(); return; }
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const ctx = new AC();
    const hp = ctx.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 300;    // no bass
    const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 3400;    // no sparkle
    const comp = ctx.createDynamicsCompressor();                                            // even, punchy level
    const gain = ctx.createGain(); gain.gain.value = 1.5;
    const src = ctx.createMediaElementSource(voiceAudio);
    src.connect(hp); hp.connect(lp); lp.connect(comp); comp.connect(gain); gain.connect(ctx.destination);
    radio = { ctx };
  } catch (e) { radio = null; }                      // no radio effect, plain voice
}
function chirp() {                                   // two short rising tones: "radio on" (our own sound)
  if (!radio) return;
  const { ctx } = radio, t = ctx.currentTime;
  [[1200, 0], [1600, 0.07]].forEach(([f, at]) => {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = 'sine'; o.frequency.value = f;
    g.gain.setValueAtTime(0, t + at);
    g.gain.linearRampToValueAtTime(0.12, t + at + 0.01);
    g.gain.linearRampToValueAtTime(0, t + at + 0.06);
    o.connect(g); g.connect(ctx.destination);
    o.start(t + at); o.stop(t + at + 0.07);
  });
}

async function sayNeural(text, isCue) {
  const id = ++sayId, t0 = performance.now();        // a newer line wins if this one is still loading
  voiceAudio.pause();
  if (isCue) cueTalking = true;
  try {
    const r = await fetch('/api/say', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
    if (!(r.headers.get('Content-Type') || '').startsWith('audio/')) throw new Error('no audio');
    const blob = await r.blob();
    if (id !== sayId) return;                         // a newer line took over
    const driving = sample && sample.speed > 30;      // late only matters while you're driving (not for the greeting)
    if (driving && performance.now() - t0 > 1500) { if (isCue) cueTalking = false; return; }   // too late now: skip it
    const url = URL.createObjectURL(blob);
    if (voiceAudio.src.startsWith('blob:')) URL.revokeObjectURL(voiceAudio.src);
    voiceAudio.src = url;
    voiceAudio.onended = voiceAudio.onerror = () => { if (isCue) cueTalking = false; };
    chirp();
    await new Promise((res) => setTimeout(res, CHIRP_MS));
    if (id !== sayId) return;                         // a newer line took over during the chirp
    await voiceAudio.play();
  } catch (e) {                                       // Piper stopped or isn't there: use the Mac voice from now on
    if (isCue) cueTalking = false;
    neural = false;
    say(text, isCue);
  }
}

function say(text, isCue = false) {
  if (!voiceOn || !text) return;
  if (!isCue && cueTalking) return;                  // never talk over a warning for the next corner
  if (neural) return sayNeural(text, isCue);
  if (!canSpeak) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  if (voice) u.voice = voice;
  u.lang = voice ? voice.lang : 'en-US';
  u.rate = 1.05;
  if (isCue) { cueTalking = true; u.onend = u.onerror = () => { cueTalking = false; }; }
  const id = ++sayId;
  chirp();
  setTimeout(() => { if (id === sayId) speechSynthesis.speak(u); }, CHIRP_MS);
}

const leadFor = (s) => Math.max(120, (s.speed / 3.6) * 3);   // 3 seconds at your current speed, at least 120 m

// called for every sample: warn about the next corner when you're ~3 s from where the ghost brakes
function checkCues(s) {
  if (!voiceOn || !ghostReady() || !ref || !ref.corners || s.lap_distance < 0) return;
  if (!brakeCache) {
    brakeCache = ref.corners.map((c, k) => {
      const i = ghost.dist.findIndex((d, n) => d >= zoneStart(k) && d <= c.d + 20 && ghost.brake[n] > 0.1);
      return i >= 0 ? ghost.dist[i] : c.d - 120;      // no braking: warn a bit before the apex instead
    });
  }
  const lead = leadFor(s);
  ref.corners.forEach((c, k) => {
    const at = brakeCache[k] - lead;
    if (s.lap_distance < at - 50) cued.delete(k);      // flashback to before the warning: allow it again
    if (cued.has(k) || s.lap_distance < at || s.lap_distance > c.d) return;
    cued.add(k);
    const r = lastThrough[c.label];
    if (r) say(cueLine(r), true);
  });
}

function forgetVoiceMemory() {
  brakeCache = null;
  cued = new Set();
  spoken = new Set();
  Object.keys(lastThrough).forEach((k) => delete lastThrough[k]);
}

function setVoice(on) {
  voiceOn = on;
  const b = $('coachVoice');
  b.textContent = voiceOn ? 'Voice on' : 'Voice off';
  b.classList.toggle('on', voiceOn);
  b.setAttribute('aria-pressed', voiceOn);
  $('coachTop').textContent = voiceOn ? 'Coach on' : 'Coach off';     // the same switch at the top of the Live tab
  $('coachTop').classList.toggle('on', voiceOn);
  $('coachTop').setAttribute('aria-pressed', voiceOn);
  if (!voiceOn) { if (canSpeak) speechSynthesis.cancel(); voiceAudio.pause(); sayId++; cueTalking = false; }
}
setVoice(false);
checkNeural();
// the click also unlocks sound: browsers only let a page talk after you've clicked on it
// Delta compares you with a ghost. With none picked it races your best lap here (once there is one)
let autoGhostRef = -1;
function coachGhost() {
  if (!voiceOn || !ghost || ghost.type !== 'none' || !(ref && ref.available) || autoGhostRef === refVersion) return;
  autoGhostRef = refVersion;
  requestGhost('best');
}
async function toggleVoice() {
  setVoice(!voiceOn);
  if (!voiceOn) return;
  coachGhost();
  radioInit();                                                       // radio sound, started during the click
  voiceAudio.src = SILENT_WAV; voiceAudio.play().catch(() => {});   // unlock the player during the click
  await checkNeural();                                               // Piper may have finished starting since the page loaded
  say(coachMode === 'simple' ? "Hey, I'm Delta. I'll talk you through each corner." : 'Delta here. Detailed calls are on.');
}
$('coachVoice').addEventListener('click', toggleVoice);
$('coachTop').addEventListener('click', toggleVoice);

function renderCoach() {
  if (!coachFeed.length) return;
  const text = (c) => (coachMode === 'simple' ? simpleText(c, c.who) : detailedText(c, c.who));
  $('coach').innerHTML = coachFeed.map((c) =>
    `<li><span class="c">${c.label}</span><span>${text(c)}</span><span class="t ${judged(c) <= 0 ? 'gain' : 'loss'}">${signed(judged(c))}</span></li>`).join('');
  const r = coachFeed[0];
  $('coachLive').hidden = !ghostOnLive;
  $('coachLive').innerHTML = `<b>${r.label}</b>${text(r)} · <span class="t ${judged(r) <= 0 ? 'gain' : 'loss'}">${signed(judged(r))}</span>`;
}

function renderCornerTable() {
  if (!cornerRows.length) {
    $('cornerRows').innerHTML = `<tr class="empty"><td colspan="5">${ghostReady() ? 'Drive a corner to compare.' : 'Drive a corner with a ghost loaded.'}</td></tr>`;
    return;
  }
  const v = (a, b, unit = '') => `${a ?? '–'}${a != null ? unit : ''} <em>/ ${b ?? '–'}${b != null ? unit : ''}</em>`;
  $('cornerRows').innerHTML = cornerRows.map((r) => `<tr><td>${r.label}</td><td>${v(r.myBrake, r.gBrake, ' m')}</td>
    <td>${v(r.myMin, r.gMin, ' km/h')}</td><td>${v(r.myGear, r.gGear)}</td>
    <td class="t ${judged(r) <= 0 ? 'gain' : 'loss'}">${signed(judged(r))}${carNote(r) != null ? ` <em>· car ${signed(r.dtCar)}</em>` : ''}</td></tr>`).join('');
}

function updateGhostGap(s) {
  const el = $('gGap');
  if (!ghostReady() || s.lap_distance < 0) { el.textContent = '–'; el.className = 'delta'; return; }
  const gap = s.lap_time_s - ghostTimeAt(s.lap_distance);
  el.textContent = signed(gap);
  el.className = `delta ${Math.abs(gap) < 0.0005 ? '' : gap < 0 ? 'ahead' : 'behind'}`;
  const who = ghost.type === 'best' ? 'your best lap' : ghost.label;
  $('gGapSub').textContent = gap < 0 ? `Ahead of ${who}` : `Behind ${who}`;
}

// ---------------------------------------------------------------- speed trace
function drawTrace() {
  const { ctx, w, h } = fit($('trace'));
  const L = 32, R = 6, T = 6, strip = 5, gap = 8, B = 22 + 2 * (strip + gap);
  const length = ref && ref.available ? ref.length : Math.max(1000, trace.length ? trace[trace.length - 1].d : 0);
  const X = (d) => L + (d / length) * (w - L - R);
  const bottom = h - B, Y = (v) => T + (1 - v / 360) * (bottom - T);

  ctx.font = '400 10px Inter, sans-serif'; ctx.fillStyle = C.faint; ctx.lineWidth = 1;
  [100, 200, 300].forEach((v) => {
    ctx.strokeStyle = '#1d1d21'; ctx.beginPath(); ctx.moveTo(L, Y(v)); ctx.lineTo(w - R, Y(v)); ctx.stroke();
    ctx.textAlign = 'right'; ctx.fillText(v, L - 8, Y(v) + 3);
  });
  if (ref && ref.available) {
    ctx.textAlign = 'center'; ctx.fillStyle = C.muted;
    ref.corners.forEach((c) => ctx.fillText(c.label, X(c.d), h - 6));
    ctx.strokeStyle = '#7d7d85'; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
    const cmp = deltaVsGhost() ? { dist: ghost.dist, speed: ghost.speed } : ref;   // the ghost's lap while you race it
    ctx.beginPath(); cmp.dist.forEach((d, i) => (i ? ctx.lineTo(X(d), Y(cmp.speed[i])) : ctx.moveTo(X(d), Y(cmp.speed[i]))));
    ctx.stroke(); ctx.setLineDash([]);
  }
  if (trace.length > 1) {
    const grad = ctx.createLinearGradient(0, T, 0, bottom);
    grad.addColorStop(0, rgba(C.accent, 0.12)); grad.addColorStop(1, rgba(C.accent, 0));
    ctx.beginPath(); ctx.moveTo(X(trace[0].d), bottom);
    trace.forEach((p) => ctx.lineTo(X(p.d), Y(p.v)));
    ctx.lineTo(X(trace[trace.length - 1].d), bottom); ctx.closePath(); ctx.fillStyle = grad; ctx.fill();
    ctx.strokeStyle = C.accent; ctx.lineWidth = 1.6;
    ctx.beginPath(); trace.forEach((p, i) => (i ? ctx.lineTo(X(p.d), Y(p.v)) : ctx.moveTo(X(p.d), Y(p.v)))); ctx.stroke();
  }
  // throttle and brake strips
  const s1 = bottom + gap, s2 = s1 + strip + gap;
  ctx.fillStyle = '#1d1d21'; ctx.fillRect(L, s1, w - L - R, strip); ctx.fillRect(L, s2, w - L - R, strip);
  ctx.textAlign = 'right'; ctx.fillStyle = C.faint; ctx.font = '500 9px Inter, sans-serif';
  ctx.fillText('THR', L - 8, s1 + 5); ctx.fillText('BRK', L - 8, s2 + 5);
  for (let i = 1; i < trace.length; i++) {
    const x0 = X(trace[i - 1].d), x1 = X(trace[i].d) + 0.5;
    ctx.globalAlpha = trace[i].t; ctx.fillStyle = C.green; ctx.fillRect(x0, s1, x1 - x0, strip);
    ctx.globalAlpha = trace[i].b; ctx.fillStyle = C.red; ctx.fillRect(x0, s2, x1 - x0, strip);
  }
  ctx.globalAlpha = 1;
  if (sample && sample.lap_distance >= 0) {
    const x = X(sample.lap_distance);
    ctx.strokeStyle = 'rgba(255,255,255,0.25)'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, T); ctx.lineTo(x, s2 + strip); ctx.stroke();
    ctx.fillStyle = '#f2f2f3'; ctx.beginPath(); ctx.arc(x, Y(sample.speed), 3.5, 0, Math.PI * 2); ctx.fill();
  }
}

// ---------------------------------------------------------------- delta over the lap
function drawDeltaChart() {
  const { ctx, w, h } = fit($('deltaChart'));
  // smoothing (average of 15 points, about 30 m): in slow corners a few metres of difference in where
  // each lap measures its distance shows up as a fake spike of several tenths
  const vsGhost = deltaVsGhost();
  const raw = vsGhost ? trace.map((p) => ({ d: p.d, delta: p.lt - ghostTimeAt(p.d) }))   // gap to the ghost
                      : trace.filter((p) => p.delta != null);
  const pts = raw.map((p, i) => {
    const win = raw.slice(Math.max(0, i - 7), i + 8);
    return { d: p.d, delta: win.reduce((a, q) => a + q.delta, 0) / win.length };
  });
  const length = ref && ref.available ? ref.length : 5000;
  const maxAbs = Math.max(0.5, ...pts.map((p) => Math.abs(p.delta)));
  const X = (d) => (d / length) * w;
  const mid = h / 2, Y = (v) => mid - (v / maxAbs) * (h / 2 - 14);   // ahead (negative) is drawn up

  ctx.font = '400 10px Inter, sans-serif'; ctx.fillStyle = C.faint; ctx.textAlign = 'left';
  ctx.fillText(`${maxAbs.toFixed(1)} s ahead`, 0, 10);
  ctx.fillText(`${maxAbs.toFixed(1)} s behind`, 0, h - 2);
  ctx.strokeStyle = '#26262b'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(0, mid); ctx.lineTo(w, mid); ctx.stroke();
  if (pts.length < 2) return;

  ['ahead', 'behind'].forEach((side) => {            // green above the line, red below
    const col = side === 'ahead' ? C.green : C.red;
    ctx.save();
    ctx.beginPath(); side === 'ahead' ? ctx.rect(0, 0, w, mid) : ctx.rect(0, mid, w, h); ctx.clip();
    ctx.beginPath(); ctx.moveTo(X(pts[0].d), mid);
    pts.forEach((p) => ctx.lineTo(X(p.d), Y(-p.delta)));
    ctx.lineTo(X(pts[pts.length - 1].d), mid); ctx.closePath();
    ctx.fillStyle = rgba(col, 0.1); ctx.fill();
    ctx.strokeStyle = col; ctx.lineWidth = 1.5;
    ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(X(p.d), Y(-p.delta)) : ctx.moveTo(X(p.d), Y(-p.delta)))); ctx.stroke();
    ctx.restore();
  });
}

// ---------------------------------------------------------------- briefing (before you drive)
let brief = null, briefReady = false, bLen = '25';
const TYRE = { Soft: ['S', '#ef4b4b'], Medium: ['M', '#e8c547'], Hard: ['H', '#f2f2f3'] };
const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function fillDriverSelect(sel, list) {
  const keep = sel.value || 'ANT';
  sel.innerHTML = [...new Set(list.map((d) => d.team))].map((team) => `<optgroup label="${esc(team)}">${
    list.filter((d) => d.team === team).map((d) => `<option value="${d.code}">${d.name === d.code ? d.code : `${d.code} · ${esc(d.name)}`}</option>`).join('')
  }</optgroup>`).join('');
  sel.value = list.some((d) => d.code === keep) ? keep : list[0].code;
}

async function openBriefing() {
  if (briefReady) { drawBriefMap(); return; }
  briefReady = true;
  const res = await (await fetch('/api/tracks')).json();
  const sel = $('bTrack');
  sel.innerHTML = res.tracks.map((t) => `<option value="${esc(t.track)}">${esc(t.track)}${t.sessions ? ` · ${t.sessions} session${t.sessions > 1 ? 's' : ''}` : ''}</option>`).join('');
  const driven = res.tracks.find((t) => t.sessions);
  sel.value = res.current || (driven ? driven.track : 'Miami');
  await loadBriefDrivers();
  loadBriefing();
}

async function loadBriefDrivers() {
  try {
    const q = new URLSearchParams({ year: $('bYear').value, session: 'Q', track: $('bTrack').value });
    const res = await (await fetch(`/api/drivers?${q}`)).json();
    if (!res.ok) throw new Error(res.message);
    fillDriverSelect($('bDriver'), res.drivers);
  } catch (e) {
    fillDriverSelect($('bDriver'), FALLBACK_DRIVERS);
  }
}

async function loadBriefing() {
  const st = $('bStatus');
  st.className = 'brief-status';
  st.textContent = 'Loading your briefing… the first time with a real driver can take up to a minute.';
  const q = new URLSearchParams({ track: $('bTrack').value, length: bLen, driver: $('bDriver').value, year: $('bYear').value, session: 'Q' });
  try {
    brief = await (await fetch(`/api/briefing?${q}`)).json();
  } catch (e) {
    brief = { error: 'Could not reach the server.' };
  }
  if (brief.error) {
    st.className = 'brief-status error'; st.textContent = brief.error; $('bGrid').hidden = true; return;
  }
  st.textContent = '';
  $('bGrid').hidden = false;
  renderBriefing();
}

function renderBriefing() {
  const b = brief;
  $('bTrackName').textContent = b.track;
  $('bSource').textContent = b.has_mine ? `From your best lap · ${fmt(b.best.time)}` : `From ${b.real && b.real.title ? `${b.real.title} · ${fmt(b.real.lap_time)}` : 'the real lap'}`;

  // track character
  const ch = Object.fromEntries(b.character || []);
  const stat = (label, value, wide = false) => `<div class="${wide ? 'wide' : ''}"><label>${label}</label><b>${esc(value)}</b></div>`;
  $('bStats').innerHTML = [
    stat('Full throttle', `${ch['Full throttle (% of lap)']}%`), stat('Top speed', `${ch['Top speed (km/h)']} km/h`),
    stat('Braking zones', `${ch['Braking zones']} · ${ch['Heavy braking zones (≥150 km/h lost)']} heavy`),
    stat('Slow corners', ch['Slow corners (<120 km/h)']), stat('Medium', ch['Medium corners (120–200 km/h)']),
    stat('Fast', ch['Fast corners (≥200 km/h)']), stat('Character', ch['Suggested setup'], true),
  ].join('');
  $('bHistory').innerHTML = b.history && b.history.length
    ? b.history.map((h) => `${h.date}: <b>${h.laps} laps</b>, ${h.valid} valid · best valid <b>${fmt(h.best)}</b> · fastest ${fmt(h.fastest)}`).join('<br>')
    : 'You haven\'t driven here yet. Everything below comes from the real lap.';

  // setup
  $('bLevel').textContent = `${b.setup.level} downforce · starting point`;
  $('bSetup').innerHTML = b.setup.groups.map((g) => `<div class="group"><h4>${g.name}</h4>${
    g.items.map((i) => `<div class="row"><span>${i.item}<small>${i.range}</small></span><b>${i.value}</b><p>${i.why}</p></div>`).join('')
  }</div>`).join('');
  $('bSources').innerHTML = `Based on: ${b.sources.map((x) => `<a href="${x.url}" target="_blank" rel="noopener">${x.name}</a>`).join(' · ')}`;

  // strategy
  const s = b.strategy;
  $('bLaps').textContent = s.laps ? `${s.laps} laps` : '';
  $('bPlans').innerHTML = s.plans.map((p) => `<div class="plan"><div class="plan-head"><b>${p.name}</b><div class="tyres-row">${
    p.stints.map((t) => `<span class="tyre-chip" style="--c:${TYRE[t][1]}">${TYRE[t][0]}</span>`).join('')
  }</div></div><div class="when">${p.when}</div><p>${p.why}</p></div>`).join('');
  $('bTips').innerHTML = s.tips.map((t) => `<li>${t}</li>`).join('');

  // practise: slides first, then the corners with the most time to find
  const items = [
    ...(b.slides || []).map((n) => `<li><span class="c warn">${n.corner}</span><span>${esc(n.text)}</span></li>`),
    ...(b.practice || []).map((p) => `<li><span class="c">${p.corner}</span><span>${p.time.toFixed(2)} s to find<em>${p.tips.map(esc).join(' ')}</em></span></li>`),
  ];
  $('bPractise').innerHTML = items.length ? items.join('') : '<li>Drive a few laps here and this fills in with your own weak spots.</li>';
  $('bErs').innerHTML = b.ers.map((t) => `<li>${t}</li>`).join('');

  // overview: a short plan (the first strategy, the key setup values, top 3 things to focus on)
  const lenLabel = bLen === '5' ? '5-lap race' : `${bLen}% race`;
  $('bPlanMeta').textContent = s.laps ? `${lenLabel} · ${s.laps} laps` : lenLabel;
  const p0 = s.plans[0];
  $('bPlanStrategy').innerHTML = `<div class="plan"><div class="plan-head"><b>${p0.name}</b><div class="tyres-row">${
    p0.stints.map((t) => `<span class="tyre-chip" style="--c:${TYRE[t][1]}">${TYRE[t][0]}</span>`).join('')
  }</div></div><div class="when">${p0.when}</div><p>${p0.why}</p></div>`;
  const items2 = Object.fromEntries(b.setup.groups.flatMap((g) => g.items.map((i) => [i.item, i.value])));
  const key = [['Front wing', 'Front wing'], ['Rear wing', 'Rear wing'], ['Brake bias', 'Front brake bias'],
               ['Diff on throttle', 'Differential on throttle'], ['Diff off throttle', 'Differential off throttle'],
               ['Brake pressure', 'Brake pressure']];
  $('bKeySetup').innerHTML = key.map(([label, k]) => `<div><label>${label}</label><b>${items2[k] ?? '–'}</b></div>`).join('');
  const focus = [];
  if (b.slides && b.slides.length) {
    focus.push(`<li><span class="c warn">${b.slides.map((n) => n.corner).join(' ')}</span><span>Rear stability<em>${
      b.slides.length === 1 ? esc(b.slides[0].text) : `You had big slides or spins at ${b.slides.map((n) => n.corner).join(' and ')}. The setup adds rear stability; be patient with the throttle on the exits.`
    }</em></span></li>`);
  }
  (b.practice || []).forEach((p) => {
    if (focus.length < 3) focus.push(`<li><span class="c">${p.corner}</span><span>${p.time.toFixed(2)} s to find<em>${esc(p.tips[0])}</em></span></li>`);
  });
  $('bFocus').innerHTML = focus.length ? focus.join('') : '<li>Drive a few laps here and your own weak spots show up here.</li>';

  // corners: you vs the real driver when you have laps here, otherwise the real lap's corner guide
  const rows = b.real && b.real.rows && b.real.rows.length ? b.real.rows : null;
  const who = b.real && b.real.driver ? b.real.driver : 'real';
  const v = (a, c, unit = '') => `${a ?? '–'}${a != null && a !== '-' ? unit : ''} <em>/ ${c ?? '–'}${c != null && c !== '-' ? unit : ''}</em>`;
  if (rows) {
    $('bCornerTitle').textContent = `you / ${b.real.title}`;
    // driving time is what you can fix; the car part (both flat out) is shown separately
    $('bCorners').innerHTML = `<thead><tr><th>Corner</th><th>Brake point</th><th>Min speed</th><th>Gear</th><th>Time lost · driving</th><th>Car</th></tr></thead><tbody>${
      rows.map((r) => `<tr><td>${r.corner}</td><td>${v(r.brake_me, r.brake_real, ' m')}</td><td>${v(r.min_me, r.min_real, ' km/h')}</td>
        <td>${v(r.gear_me, r.gear_real)}</td><td class="t ${r.drive <= 0 ? 'gain' : 'loss'}">${signed(r.drive)}</td>
        <td><em>${signed(r.car)}</em></td></tr>`).join('')}</tbody>`;
    $('bSplit').innerHTML = (b.real.split || []).map(([k, val]) => `<span>${esc(k)}<b>${val} s</b></span>`).join('');
  } else {
    $('bCornerTitle').textContent = b.has_mine ? 'your best lap' : (b.real && b.real.title) || '';
    $('bCorners').innerHTML = `<thead><tr><th>Corner</th><th>Action</th><th>Brake at</th><th>Min speed</th><th>Gear</th></tr></thead><tbody>${
      (b.corners || []).map((r) => `<tr><td>${r.Corner}</td><td>${r.Action}</td><td>${r['Brake at (m)']}${r['Brake at (m)'] !== '-' ? ' m' : ''}</td>
        <td>${r['Min speed']} km/h</td><td>${r.Gear}</td></tr>`).join('')}</tbody>`;
    $('bSplit').innerHTML = b.real && b.real.error ? `<span>Couldn't compare with ${who}: ${esc(b.real.error)}</span>` : '';
  }
  drawBriefMap();
}

function drawBriefMap() {
  if (!brief || !brief.outline || $('bGrid').hidden) return;
  const { ctx, w, h } = fit($('bMap'));
  const pts = brief.outline;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = 26, scale = Math.min((w - 2 * pad) / (maxX - minX || 1), (h - 2 * pad) / (maxY - minY || 1));
  const ox = (w - (maxX - minX) * scale) / 2, oy = (h - (maxY - minY) * scale) / 2;
  const P = (x, y) => [ox + (x - minX) * scale, oy + (maxY - y) * scale];
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.strokeStyle = '#232327'; ctx.lineWidth = 11;
  ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(...P(p[0], p[1])) : ctx.moveTo(...P(p[0], p[1])))); ctx.closePath(); ctx.stroke();
  // the driving guide on top: green / yellow / red, one path per colour
  ctx.lineWidth = 3.5;
  let i = 1;
  while (i < pts.length) {
    const st = brief.states[i];
    ctx.strokeStyle = STATE_COLOR[st];
    ctx.beginPath(); ctx.moveTo(...P(pts[i - 1][0], pts[i - 1][1]));
    while (i < pts.length && brief.states[i] === st) { ctx.lineTo(...P(pts[i][0], pts[i][1])); i++; }
    ctx.stroke();
  }
  drawCornerNumbers(ctx, (brief.corner_pts || []).map((c) => { const [a, b] = P(c.x, c.y); return { n: c.n, a, b }; }),
                    pts.map((p) => P(p[0], p[1])));
}

document.querySelector('.tab[data-tab="briefing"]').addEventListener('click', openBriefing);

// Overview / Setup / Strategy / Corners: one view at a time
function showBriefView(view) {
  document.querySelectorAll('#bViews button').forEach((b) => b.classList.toggle('active', b.dataset.view === view));
  document.querySelectorAll('.bview').forEach((v) => v.classList.toggle('active', v.dataset.view === view));
  if (view === 'overview') drawBriefMap();
  window.scrollTo({ top: 0 });
}
document.querySelectorAll('#bViews button').forEach((b) => b.addEventListener('click', () => showBriefView(b.dataset.view)));
document.querySelectorAll('.link[data-go]').forEach((b) => b.addEventListener('click', () => showBriefView(b.dataset.go)));
$('bTrack').addEventListener('change', async () => { await loadBriefDrivers(); loadBriefing(); });
$('bYear').addEventListener('change', async () => { await loadBriefDrivers(); loadBriefing(); });
$('bDriver').addEventListener('change', loadBriefing);
document.querySelectorAll('#bLength button').forEach((btn) => btn.addEventListener('click', () => {
  document.querySelectorAll('#bLength button').forEach((x) => x.classList.toggle('active', x === btn));
  bLen = btn.dataset.len;
  loadBriefing();
}));
$('bGhost').addEventListener('click', () => {
  const q = new URLSearchParams({ type: 'real', driver: $('bDriver').value, year: $('bYear').value, session: 'Q' });
  fetch(`/api/ghost/set?${q}`);
  $('bStatus').className = 'brief-status';
  $('bStatus').textContent = `Loading ${$('bDriver').value} as your ghost. It appears on the Live and Ghost maps when it's ready.`;
});
window.addEventListener('resize', () => { if ($('tab-briefing').classList.contains('active')) drawBriefMap(); });

// ---------------------------------------------------------------- draw loop
// an error in one drawing mustn't stop the others (or the loop): it goes to the log once
const reported = new Set();
function safely(fn) {
  try { fn(); } catch (e) {
    const msg = `${e.message} in ${fn.name || 'a drawing'}`;
    if (!reported.has(msg)) { reported.add(msg); try { navigator.sendBeacon('/api/log', msg + ' | ' + (e.stack || '').split('\n')[1]); } catch (x) { /* ignore */ } }
  }
}
function frame() {
  if (dirty) {
    dirty = false;
    if (sample) safely(() => updateText(sample));
    if ($('tab-live').classList.contains('active')) {
      safely(function gauge() { drawGauge(sample); });
      safely(function map() { drawMap(maps.live); });
      safely(drawTrace); safely(drawDeltaChart);
      if (typeof drawWidgets === 'function') safely(drawWidgets);                // widgets.js
    }
    if ($('tab-ghost').classList.contains('active')) { if (sample) safely(() => updateGhostGap(sample)); safely(function ghostMap() { drawMap(maps.ghost); }); }
  }
  requestAnimationFrame(frame);                      // redraws only when something changed
}

setCoachMode(coachMode);
let saved = null;
try { saved = localStorage.getItem('theme'); } catch (e) { /* ignore */ }
setTheme(TEAMS.find((t) => t.name === saved) || TEAMS[0]);
connect();
requestAnimationFrame(frame);

// ---------------------------------------------------------------- Apex (side panel)
// Questions go to /api/apex. The server finds the facts and a local model (Ollama) words the answer.
const apexHistory = [];          // last questions and answers, so follow-ups like "and on-throttle?" work

function apexOpen(open) {
  $('apex').classList.toggle('open', open);
  $('apexBtn').classList.toggle('on', open);
  if (open) $('apexInput').focus();
}

function apexAdd(cls, html) {
  const li = document.createElement('li');
  li.className = cls;
  li.innerHTML = html;
  $('apexMsgs').appendChild(li);
  $('apexMsgs').scrollTop = $('apexMsgs').scrollHeight;
  return li;
}

async function apexAsk(question) {
  question = question.trim();
  if (!question || $('apexInput').disabled) return;
  $('apexChips').hidden = true;
  apexAdd('me', esc(question));
  const li = apexAdd('bot', '<span class="dots"><i></i><i></i><i></i></span>');
  $('apexInput').value = '';
  $('apexInput').disabled = true;
  let res;
  try {
    const r = await fetch('/api/apex', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history: apexHistory.slice(-4) }) });
    res = await r.json();
  } catch (e) {                                      // an old server has no /api/apex
    res = { answer: "The server doesn't know Apex yet. Stop it in the terminal (Ctrl+C) and start it again." };
  }
  li.innerHTML = esc(res.answer).replace(/\n/g, '<br>') +
    (res.used && res.used.length ? `<small>From: ${esc(res.used.join(', '))}</small>` : '') +
    (res.note ? `<small class="note">${esc(res.note)}</small>` : '');
  $('apexMsgs').scrollTop = $('apexMsgs').scrollHeight;
  apexHistory.push({ role: 'user', content: question }, { role: 'assistant', content: res.answer });
  $('apexInput').disabled = false;
  $('apexInput').focus();
}

$('apexBtn').addEventListener('click', () => apexOpen(!$('apex').classList.contains('open')));
$('apexClose').addEventListener('click', () => apexOpen(false));
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') apexOpen(false); });
$('apexForm').addEventListener('submit', (e) => { e.preventDefault(); apexAsk($('apexInput').value); });
document.querySelectorAll('#apexChips button').forEach((b) => b.addEventListener('click', () => apexAsk(b.textContent)));

// ---------------------------------------------------------------- Session tab
// Every lap of one recording: summary, lap-time chart, where the time is, and the lap table.
let sess = null;                 // the last result from /api/session
let sessReady = false;
let sessCurrent = null;          // the recording being made right now

const RESTART_MSG = "The server doesn't know this tab yet. Stop it in the terminal (Ctrl+C), start it again, then press Refresh.";

// fetch JSON, but give up after a while instead of waiting forever (the page then says so, and you can retry)
async function getJSON(url, ms) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), ms);
  try { return await (await fetch(url, { signal: ctl.signal })).json(); }
  catch (e) {
    try { navigator.sendBeacon('/api/log', `${url}: ${e.name === 'AbortError' ? `no answer in ${ms / 1000} s` : e}`); } catch (x) { /* ignore */ }
    throw e;
  } finally { clearTimeout(timer); }
}
let sessLoadId = 0;
const NO_ANSWER = "The dashboard didn't answer. Press Refresh to try again.";

// the list of recordings: fetched every time the tab opens, so new ones show up
async function openSession() {
  {
    const st = $('sStatus');
    let res;
    try {
      res = await getJSON('/api/sessions', 10000);
    } catch (e) {                                   // no answer, or an old server (a "not found" page, not JSON)
      st.className = 'brief-status error'; st.textContent = e.name === 'AbortError' ? NO_ANSWER : RESTART_MSG; return;
    }
    if (!res.sessions.length) { st.className = 'brief-status'; st.textContent = 'No recordings yet. Drive some laps first.'; return; }
    const picked = $('sFile').value;                // keep what you picked, if it's still there
    sessReady = true;                               // only once the list is filled, so a failed try can be retried
    // "session_2026-12-31_00-20-03.csv" -> "31 Dec 2026, 00:20"
    const label = (f) => {
      const m = f.match(/(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})/);
      if (!m) return f;
      const d = new Date(+m[1], +m[2] - 1, +m[3]);
      return `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}, ${m[4]}:${m[5]}`;
    };
    $('sFile').innerHTML = res.sessions.map((s) =>
      `<option value="${esc(s.file)}">${esc(s.track)} · ${label(s.file)}${s.current ? ' · now' : ''}</option>`).join('');
    const now = res.sessions.find((s) => s.current);
    sessCurrent = now ? now.file : null;
    $('sFile').value = res.sessions.some((s) => s.file === picked) ? picked : now ? now.file : res.sessions[0].file;
  }
  loadSession();
}

async function loadSession() {
  if (!sessReady) return openSession();            // list not loaded yet: load it first
  const st = $('sStatus');
  st.className = 'brief-status';
  st.textContent = 'Analysing your laps…';
  $('sFromLap').innerHTML = '<option value="0">Whole session</option>';   // the laps of this recording come with its analysis
  const id = ++sessLoadId;                          // a newer pick wins if you change recording while this loads
  let got;
  try {
    got = await getJSON(`/api/session?file=${encodeURIComponent($('sFile').value)}`, 90000);   // the first look at a long recording takes a while
  } catch (e) {
    got = { error: e.name === 'AbortError' ? NO_ANSWER : RESTART_MSG };
  }
  if (id !== sessLoadId) return;
  sess = got;
  if (sess.error) { st.className = 'brief-status error'; st.textContent = sess.error; $('sGrid').hidden = true; return; }
  st.textContent = '';
  $('sGrid').hidden = false;
  renderSession();
}

function renderSession() {
  const s = sess;
  // summary tiles
  const tile = (label, value, note, cls = '') => `<article class="card ${cls}"><label>${label}</label><b>${value}</b><small>${note}</small></article>`;
  $('sKpis').innerHTML = s.best ? [
    tile('Best lap', fmt(s.best.time), `Lap ${s.best.lap}`, 'best'),
    tile('Theoretical best', fmt(s.theoretical), `${signed(s.theoretical - s.best.time)} s from your best sectors`),
    tile('Average', fmt(s.average), `${signed(s.average - s.best.time)} s vs best`),
    tile('Consistency', s.spread == null ? '–' : `± ${s.spread.toFixed(3)}`, 'spread of your valid laps'),
    tile('Laps', `${s.valid} / ${s.total}`, 'valid / complete'),
  ].join('') : tile('Laps', `0 / ${s.total}`, 'no valid lap yet');

  // where the time is: corners where your average is furthest from your best
  const corners = s.corners || [];
  const top = Math.max(...corners.map((c) => c['Time to find (s)']), 0.001);
  $('sCorners').innerHTML = corners.length ? corners.map((c) => {
    const brake = c['Brake spread (± m)'] == null ? '' : `brake point ± ${c['Brake spread (± m)']} m · `;
    return `<li><b>${c.Corner}</b>
      <div class="track"><div class="fill" style="width:${c['Time to find (s)'] / top * 100}%;background:var(--accent)"></div></div>
      <span>${c['Time to find (s)'].toFixed(3)} s</span>
      <small>at ${c['At (m)'].toLocaleString('en-US')} m · ${brake}apex speed ± ${c['Min speed spread (±)']} km/h</small></li>`;
  }).join('') : '<li class="empty">Needs at least 2 valid laps.</li>';

  // lap table: best sector of each column in purple (valid laps only)
  const bs = s.best_sectors || [];
  const cell = (v, k, valid) => `<td class="${valid && bs[k] != null && Math.abs(v - bs[k]) < 0.0005 ? 'purple' : ''}">${v.toFixed(3)}</td>`;
  $('sLaps').innerHTML = '<thead><tr><th>Lap</th><th>Time</th><th>S1</th><th>S2</th><th>S3</th><th>Gap</th><th>Top speed</th><th>Status</th></tr></thead><tbody>' +
    s.laps.map((l) => {
      const isBest = s.best && l.Lap === s.best.lap;
      const at = l['Invalid at (m)'];
      // invalid from the line: the game also cancels the next lap when you cut the last corners
      const status = l.Valid ? 'Valid' : at == null ? 'Invalid' : at < 50 ? 'Invalid from the start' : `Invalid at ${Math.round(at).toLocaleString('en-US')} m`;
      return `<tr class="${isBest ? 'best-row' : ''}"><td>${l.Lap}</td><td class="${isBest ? 'purple' : ''}">${fmt(l.Time)}</td>` +
        cell(l.S1, 0, l.Valid) + cell(l.S2, 1, l.Valid) + cell(l.S3, 2, l.Valid) +
        `<td>${l['Gap to best'] == null ? '–' : signed(l['Gap to best'])}</td><td>${Math.round(l['Top speed'])} km/h</td>` +
        `<td class="${l.Valid ? '' : 'bad'}">${status}</td></tr>`;
    }).join('') + '</tbody>';

  drawSessionChart();
  // From lap: the laps of this recording
  $('sFromLap').innerHTML = '<option value="0">Whole session</option>' +
    s.laps.map((l) => `<option value="${l.Lap}">From lap ${l.Lap} · ${fmt(l.Time)}${l.Valid ? '' : ' · invalid'}</option>`).join('');
}

function drawSessionChart() {
  if (!sess || !sess.laps) return;
  const { ctx, w, h } = fit($('sChart'));
  const laps = sess.laps;
  const fastest = Math.min(...laps.map((l) => l.Time));     // can be an invalid lap, faster than your best
  // y axis from just under your fastest lap to 5 s above it: one crash lap shouldn't squash the others
  const lo = fastest - 0.5, hi = Math.min(Math.max(...laps.map((l) => l.Time)), fastest + 5) + 0.2;
  const L = 44, B = 24, T = 10;
  const Y = (t) => T + (h - T - B) * (1 - (Math.min(t, hi) - lo) / (hi - lo));
  const step = (w - L) / laps.length, bw = Math.min(28, step * 0.6);

  ctx.font = '11px Inter, sans-serif'; ctx.fillStyle = C.faint; ctx.strokeStyle = '#232327'; ctx.lineWidth = 1;
  ctx.textAlign = 'right';
  for (let k = 0; k <= 4; k++) {                      // grid lines with lap times
    const t = lo + (hi - lo) * k / 4, y = Y(t);
    ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(w, y); ctx.stroke();
    ctx.fillText(fmt(t).slice(0, -2), L - 8, y + 4);
  }
  ctx.textAlign = 'center';
  laps.forEach((l, i) => {
    const x = L + step * (i + 0.5);
    const isBest = sess.best && l.Lap === sess.best.lap;
    ctx.fillStyle = isBest ? C.purple : l.Valid ? C.accent : rgba(C.red, 0.55);
    const y = Y(l.Time);
    ctx.beginPath(); ctx.roundRect(x - bw / 2, y, bw, h - B - y, 4); ctx.fill();
    ctx.fillStyle = C.faint; ctx.fillText(l.Lap, x, h - 6);
  });
  if (sess.average) {                                 // average of valid laps, dashed
    const y = Y(sess.average);
    ctx.setLineDash([4, 4]); ctx.strokeStyle = C.muted;
    ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(w, y); ctx.stroke(); ctx.setLineDash([]);
  }
}

document.querySelector('.tab[data-tab="session"]').addEventListener('click', openSession);
$('sFile').addEventListener('change', loadSession);
// play the chosen recording on the Live tab (the server keeps listening for the game: live data ends a replay)
$('sReplay').addEventListener('click', async () => {
  const q = new URLSearchParams({ file: $('sFile').value, from_lap: $('sFromLap').value || 0 });
  let res;
  try { res = await (await fetch(`/api/replay/start?${q}`)).json(); }
  catch (e) { res = { ok: false, error: RESTART_MSG }; }   // an old server doesn't know replays yet
  if (!res.ok) { $('sStatus').className = 'brief-status error'; $('sStatus').textContent = res.error || RESTART_MSG; return; }
  resetLive(); showMode('replay');                    // a replay switches the dashboard to Replay mode
  document.querySelector('.tab[data-tab="live"]').click();
});
$('sStop').addEventListener('click', async () => {
  await fetch('/api/replay/stop').catch(() => {});
  resetLive();                                        // empty screen, still in Replay mode: pick another one
});
$('sRefresh').addEventListener('click', loadSession);
window.addEventListener('resize', () => { if ($('tab-session').classList.contains('active')) drawSessionChart(); });
