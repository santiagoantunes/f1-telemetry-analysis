// Live tab widgets: rearrange by dragging (like a phone home screen), add and remove cards.
// Loaded after app.js and uses its state (sample, trace, trail, ref, ghost, ...). The layout is saved per device.

// sizes: the ones a widget comes in, default first (S = 1 column, M = 2 columns, L = 2 columns x 2 rows).
// Like the iPhone's widgets, some only make sense at one size.
const WIDGETS = [
  { id: 'gauge', name: 'Telemetry', desc: 'Speed, revs, gear, pedals and ERS', sizes: ['S'] },
  { id: 'map', name: 'Track map', desc: 'Your line coloured by throttle, lift and braking, plus the ghost', sizes: ['M', 'L'] },
  { id: 'delta', name: 'Delta', desc: 'Gap to your best lap or the ghost, with the coach', sizes: ['S'] },
  { id: 'tyres', name: 'Tyres', desc: 'Surface temperature of all four tyres', sizes: ['S'] },
  { id: 'speed', name: 'Speed trace', desc: 'Speed over the lap against your reference or the ghost', sizes: ['M', 'L'] },
  { id: 'lap', name: 'Lap timing', desc: 'Lap time, sectors and progress', sizes: ['S'] },
  { id: 'inputs', name: 'Inputs', desc: 'Throttle and brake over the lap against your reference or the ghost', sizes: ['M', 'L'] },
  { id: 'gap', name: 'Time gap', desc: 'Where you gain and lose over the whole lap, turn by turn', sizes: ['M', 'L'] },
  { id: 'gears', name: 'Gear map', desc: 'The track coloured by the gear you used this lap', sizes: ['S', 'M'] },
  { id: 'minisectors', name: 'Mini-sectors', desc: 'The lap in 24 pieces: green where you were faster, red where you lost', sizes: ['S', 'M'] },
  { id: 'bigdelta', name: 'Big delta', desc: 'Just the gap, big enough to read at a glance', sizes: ['S', 'M'] },
  { id: 'nextcorner', name: 'Next corner', desc: 'The next turn, where to brake, the apex speed to aim for and last lap\'s tip', sizes: ['S'] },
  { id: 'drivers', name: 'Drivers', desc: 'Every car on the map, and who is just ahead and behind you', sizes: ['M', 'L'] },
  { id: 'news', name: 'F1 news', desc: 'The latest headlines from Formula 1, Autosport and Motorsport.com, with links', sizes: ['M', 'L'] },
  { id: 'teamnews', name: 'Team news', desc: 'Headlines about your team (pick it with the colour button at the top right)', sizes: ['S', 'M', 'L'] },
  { id: 'team', name: 'My team', desc: 'Your team\'s drivers, championship position and the next race', sizes: ['S', 'M'] },
  { id: 'laps', name: 'Recent laps', desc: 'Your last laps, with your best in purple', sizes: ['S'] },
];
const DEFAULT_LAYOUT = ['gauge', 'map', 'delta', 'tyres', 'speed', 'lap'];
const grid = document.querySelector('#tab-live .live-grid');
const wCard = (id) => grid.querySelector(`[data-widget="${id}"]`);
const wShown = () => [...grid.children].filter((c) => c.dataset.widget && !c.classList.contains('w-hidden')).map((c) => c.dataset.widget);
const wVisible = (id) => !wCard(id).classList.contains('w-hidden');
const SIZE_NAMES = { S: 'Small', M: 'Medium', L: 'Large' };
let wSizes = {};                                      // widget id -> size picked (when not the default)
try { wSizes = JSON.parse(localStorage.getItem('liveSizes')) || {}; } catch (e) { /* ignore */ }
const sizeOf = (w) => (w.sizes.includes(wSizes[w.id]) ? wSizes[w.id] : w.sizes[0]);
function applySize(w) {
  const c = wCard(w.id), size = sizeOf(w);
  c.classList.toggle('w-M', size === 'M'); c.classList.toggle('w-L', size === 'L');
  c.querySelectorAll('.w-sizes button').forEach((b) => b.classList.toggle('active', b.dataset.size === size));
}

// ---------------------------------------------------------------- layout
function applyLayout(order) {
  order = order.filter((id, i) => wCard(id) && order.indexOf(id) === i);
  if (!order.length) order = DEFAULT_LAYOUT;
  WIDGETS.forEach((w) => wCard(w.id).classList.add('w-hidden'));
  order.forEach((id) => { const c = wCard(id); c.classList.remove('w-hidden'); grid.appendChild(c); });
  WIDGETS.forEach((w) => { if (!order.includes(w.id)) grid.appendChild(wCard(w.id)); });   // hidden ones at the end
  relayout();
}
function relayout() { invalidateMaps(); dirty = true; }
function saveLayout() {
  try { localStorage.setItem('liveLayout', JSON.stringify(wShown())); localStorage.setItem('liveSizes', JSON.stringify(wSizes)); } catch (e) { /* ignore */ }
}

WIDGETS.forEach(applySize);
let savedLayout = null;
try { savedLayout = JSON.parse(localStorage.getItem('liveLayout')); } catch (e) { /* ignore */ }
applyLayout(Array.isArray(savedLayout) ? savedLayout : DEFAULT_LAYOUT);

// ---------------------------------------------------------------- edit mode
let editing = false;
function setEditing(on) {
  editing = on;
  grid.classList.toggle('editing', on);
  $('wEdit').hidden = on || !$('tab-live').classList.contains('active'); $('wAdd').hidden = !on; $('wDone').hidden = !on; $('wReset').hidden = !on;
  setGallery(false);
  grid.querySelectorAll('.w-remove, .w-sizes').forEach((b) => b.remove());
  if (on) {
    WIDGETS.forEach((w) => {
      const b = document.createElement('button');
      b.className = 'w-remove'; b.setAttribute('aria-label', `Remove ${w.name}`); b.textContent = '×';
      b.addEventListener('click', (e) => { e.stopPropagation(); removeWidget(w.id); });
      wCard(w.id).appendChild(b);
      if (w.sizes.length < 2) return;                 // one size only: no picker
      const pick = document.createElement('div');
      pick.className = 'w-sizes';
      pick.innerHTML = w.sizes.map((z) => `<button data-size="${z}" title="${SIZE_NAMES[z]}">${z}</button>`).join('');
      pick.addEventListener('click', (e) => {
        const z = e.target.dataset.size;
        if (!z) return;
        e.stopPropagation();
        flip(() => { wSizes[w.id] = z; applySize(w); });   // the others slide to make room
        saveLayout(); relayout();
      });
      wCard(w.id).appendChild(pick);
      applySize(w);
    });
  } else saveLayout();
}
function removeWidget(id) {
  flip(() => { wCard(id).classList.add('w-hidden'); grid.appendChild(wCard(id)); });
  saveLayout(); relayout(); fillGallery();
}

// ---------------------------------------------------------------- the gallery (like the Mac's widget gallery)
// A picture of every widget that isn't on the screen. Click one and it flies into place; drag one onto the grid.
const galleryOpen = () => !$('wGallery').hidden;
function setGallery(on) {
  $('wGallery').hidden = !on;
  document.body.classList.toggle('w-gallery-open', on);
  $('wAdd').textContent = on ? 'Close gallery' : '+ Add widget';
  if (on) fillGallery();
}
function fillGallery() {
  const hidden = WIDGETS.filter((w) => !wVisible(w.id));
  $('wGalleryRow').innerHTML = hidden.length
    ? hidden.map((w) => `<div class="w-tile ${w.sizes[0] !== 'S' ? 'wide' : ''}" data-id="${w.id}" title="${w.desc}">
        <img src="previews/${w.id}.webp" alt="" draggable="false"><b>${w.name}</b><small>${w.sizes.map((z) => SIZE_NAMES[z]).join(' · ')}</small></div>`).join('')
    : '<p class="w-none">All widgets are on the screen.</p>';
}
// show a hidden widget at the end of the ones on screen
function placeAtEnd(c) {
  const firstHidden = [...grid.children].find((x) => x.classList.contains('w-hidden') && x !== c);
  c.classList.remove('w-hidden');
  grid.insertBefore(c, firstHidden || null);
}
// click: the widget starts where its picture is and glides into its place
function flyIn(id, img) {
  const c = wCard(id), from = img.getBoundingClientRect();
  placeAtEnd(c);
  c.scrollIntoView({ block: 'center' });              // so you can see where it lands
  const to = c.getBoundingClientRect();
  c.style.transition = 'none';
  c.style.transformOrigin = 'top left';
  c.style.transform = `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    c.style.transition = 'transform .5s cubic-bezier(.2, .8, .2, 1)';
    c.style.transform = '';
    setTimeout(() => { c.style.transformOrigin = ''; relayout(); }, 520);
  }));
  saveLayout(); relayout(); fillGallery();
}
// drag: a copy of the picture follows the finger; over the grid it becomes the real widget (then it's a normal drag)
let gDrag = null;
$('wGalleryRow').addEventListener('pointerdown', (e) => {
  const tile = e.target.closest('.w-tile');
  if (!tile || e.button > 0) return;
  e.preventDefault();
  tile.setPointerCapture(e.pointerId);
  const img = tile.querySelector('img'), r = img.getBoundingClientRect();
  gDrag = { id: tile.dataset.id, img, x0: e.clientX, y0: e.clientY, moved: false, float: null, pointer: e.pointerId, dx: e.clientX - r.left, dy: e.clientY - r.top };
});
$('wGalleryRow').addEventListener('pointermove', (e) => {
  if (!gDrag || e.pointerId !== gDrag.pointer) return;
  if (!gDrag.moved && Math.hypot(e.clientX - gDrag.x0, e.clientY - gDrag.y0) < 6) return;   // still a click
  gDrag.moved = true;
  const overGallery = e.clientY >= $('wGallery').getBoundingClientRect().top;
  if (!drag) {                                        // not on the grid yet: move the picture
    if (!gDrag.float) {
      const f = gDrag.img.cloneNode(); f.className = 'w-float';
      f.style.width = `${gDrag.img.getBoundingClientRect().width}px`;
      document.body.appendChild(f); gDrag.float = f;
    }
    gDrag.float.style.transform = `translate(${e.clientX - gDrag.dx}px, ${e.clientY - gDrag.dy}px)`;
    if (overGallery) return;
    gDrag.float.remove(); gDrag.float = null;         // over the grid: the real widget takes over
    const c = wCard(gDrag.id);
    placeAtEnd(c); relayout();
    const r = c.getBoundingClientRect();
    drag = { el: c, dx: Math.min(r.width / 2, 160), dy: 30, until: 0, id: e.pointerId, fromGallery: true };
    c.classList.add('dragging'); c.style.transition = 'none';
  }
  drag.last = { clientX: e.clientX, clientY: e.clientY };
  dragStep(drag.last);
});
function endGalleryDrag(e) {
  if (!gDrag || e.pointerId !== gDrag.pointer) return;
  const g = gDrag; gDrag = null;
  if (g.float) g.float.remove();
  if (!g.moved) return flyIn(g.id, g.img);           // a click
  if (!drag) return;                                  // let go over the gallery without reaching the grid
  const overGallery = e.clientY >= $('wGallery').getBoundingClientRect().top;
  if (overGallery) {                                  // dropped back on the gallery: cancel
    const c = drag.el; drag = null;
    c.classList.remove('dragging'); c.style.transition = ''; c.style.transform = '';
    removeWidget(c.dataset.widget);
    return;
  }
  endDrag({ pointerId: drag.id });
  fillGallery();
}
$('wGalleryRow').addEventListener('pointerup', endGalleryDrag);
$('wGalleryRow').addEventListener('pointercancel', endGalleryDrag);
$('wEdit').addEventListener('click', () => setEditing(true));
// Edit only belongs to the Live tab: leaving it finishes editing
document.querySelectorAll('.tab').forEach((b) => b.addEventListener('click', () => {
  if (b.dataset.tab !== 'live' && editing) setEditing(false);
  $('wEdit').hidden = b.dataset.tab !== 'live' || editing;
  $('coachTop').hidden = b.dataset.tab !== 'live';
}));
$('wDone').addEventListener('click', () => setEditing(false));
$('wAdd').addEventListener('click', () => setGallery(!galleryOpen()));
$('wReset').addEventListener('click', () => { wSizes = {}; WIDGETS.forEach(applySize); applyLayout(DEFAULT_LAYOUT); setEditing(true); saveLayout(); });

// ---------------------------------------------------------------- drag and drop (mouse, trackpad and touch)
// The others slide into place with a FLIP animation: note where each card was, move it in the page,
// then start it from the old spot and let it glide to the new one.
let drag = null;
function flip(mutate) {
  const cards = [...grid.children].filter((c) => !c.classList.contains('w-hidden') && (!drag || c !== drag.el));
  const before = new Map(cards.map((c) => [c, c.getBoundingClientRect()]));
  mutate();
  cards.forEach((c) => {
    if (c.classList.contains('w-hidden')) return;
    const a = before.get(c), b = c.getBoundingClientRect();
    const dx = a.left - b.left, dy = a.top - b.top;
    if (!dx && !dy) return;
    c.style.transition = 'none';
    c.style.transform = `translate(${dx}px, ${dy}px)`;
    requestAnimationFrame(() => { c.style.transition = 'transform .28s cubic-bezier(.2, .8, .2, 1)'; c.style.transform = ''; });
  });
}
function follow(e) {                                  // keep the dragged card under the finger
  const el = drag.el;
  el.style.transform = 'none';
  const base = el.getBoundingClientRect();
  el.style.transform = `translate(${e.clientX - drag.dx - base.left}px, ${e.clientY - drag.dy - base.top}px) scale(1.03)`;
}
grid.addEventListener('pointerdown', (e) => {
  if (!editing || e.button > 0 || e.target.closest('.w-remove, .w-sizes')) return;
  const el = e.target.closest('[data-widget]');
  if (!el) return;
  e.preventDefault();
  const r = el.getBoundingClientRect();
  drag = { el, dx: e.clientX - r.left, dy: e.clientY - r.top, until: 0, id: e.pointerId };
  el.classList.add('dragging'); el.style.transition = 'none';
  grid.setPointerCapture(e.pointerId);
});
grid.addEventListener('pointermove', (e) => {
  if (!drag || e.pointerId !== drag.id) return;
  drag.last = { clientX: e.clientX, clientY: e.clientY };
  dragStep(drag.last);
});
// near the top or bottom of the window while dragging: scroll the page, like a phone does
setInterval(() => {
  if (!drag || !drag.last) return;
  const y = drag.last.clientY, edge = 70;
  const top = Math.max(0, document.querySelector('.topbar').getBoundingClientRect().bottom) + edge;   // below the header if it's on screen
  const bottom = galleryOpen() ? $('wGallery').getBoundingClientRect().top : innerHeight;   // the gallery covers the bottom
  const v = y < top ? -(top - y) / 4 : y > bottom ? 0 : y > bottom - edge ? (y - (bottom - edge)) / 4 : 0;
  if (!v) return;
  scrollBy(0, v);
  dragStep(drag.last);
}, 16);
function dragStep(e) {
  follow(e);
  if (performance.now() < drag.until) return;        // let the last slide finish first (no flickering back and forth)
  if (galleryOpen() && e.clientY >= $('wGallery').getBoundingClientRect().top) return;   // over the gallery: the cards below don't count
  const over = [...grid.children].find((c) => c !== drag.el && !c.classList.contains('w-hidden') && (() => {
    const r = c.getBoundingClientRect();
    return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
  })());
  if (!over) return;
  const r = over.getBoundingClientRect();
  const after = e.clientX > r.left + r.width / 2;
  const target = after ? over.nextSibling : over;
  if (target === drag.el || target === drag.el.nextSibling) return;   // already there
  flip(() => grid.insertBefore(drag.el, target));
  drag.until = performance.now() + 300;
  follow(e);
}
function endDrag(e) {
  if (!drag || (e && e.pointerId !== drag.id)) return;
  const el = drag.el;
  el.classList.remove('dragging');
  el.style.transition = 'transform .22s cubic-bezier(.2, .8, .2, 1)';
  el.style.transform = '';
  drag = null;
  saveLayout();
  setTimeout(relayout, 250);                          // canvases may have changed size
}
grid.addEventListener('pointerup', endDrag);
grid.addEventListener('pointercancel', endDrag);

// ---------------------------------------------------------------- shared helpers
const lapLength = () => (ref && ref.available ? ref.length : Math.max(1000, trace.length ? trace[trace.length - 1].d : 0));
const whoNow = () => (deltaVsGhost() ? ghostName() : 'your best lap');
// what you're compared with: the ghost while you race it, otherwise your reference lap (best lap)
function comparison() {
  if (deltaVsGhost()) return { dist: ghost.dist, speed: ghost.speed, throttle: ghost.throttle, brake: ghost.brake, name: ghost.type === 'best' ? 'Best lap' : ghost.label };
  if (ref && ref.available && ref.throttle) return { dist: ref.dist, speed: ref.speed, throttle: ref.throttle, brake: ref.brake, name: 'Reference' };
  return null;
}
// the gap over this lap (seconds, + = behind), raw: to the ghost while you race it, otherwise to your reference
function gapRaw() {
  return deltaVsGhost() ? trace.map((p) => ({ d: p.d, g: p.lt - ghostTimeAt(p.d) }))
                        : trace.filter((p) => p.delta != null).map((p) => ({ d: p.d, g: p.delta }));
}
function turnAxis(ctx, X, y) {                        // official turn labels along the bottom of a chart
  if (!(ref && ref.available)) return;
  ctx.font = '500 10px Inter, sans-serif'; ctx.fillStyle = C.muted; ctx.textAlign = 'center';
  ref.corners.forEach((c) => ctx.fillText(c.label, X(c.d), y));
}
function cursor(ctx, X, top, bottom) {
  if (!sample || sample.lap_distance < 0) return;
  const x = X(sample.lap_distance);
  ctx.strokeStyle = 'rgba(255,255,255,0.25)'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
}
function trackFit(w, h, pad) {                        // scale the track outline to a canvas
  const pts = ref && ref.available ? ref.outline : trail.map((p) => [p.x, p.y]);
  if (pts.length < 10) return null;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const s = Math.min((w - 2 * pad) / (maxX - minX || 1), (h - 2 * pad) / (maxY - minY || 1));
  const ox = (w - (maxX - minX) * s) / 2, oy = (h - (maxY - minY) * s) / 2;
  return { pts, P: (x, y) => [ox + (x - minX) * s, oy + (maxY - y) * s] };
}
function emptyNote(ctx, w, h, text) {
  ctx.fillStyle = C.muted; ctx.font = '400 13px Inter, sans-serif'; ctx.textAlign = 'center';
  ctx.fillText(text, w / 2, h / 2);
}

// ---------------------------------------------------------------- widgets
function drawInputs() {
  const { ctx, w, h } = fit($('wInputs'));
  const cmp = comparison();
  wCard('inputs').querySelector('.w-cmp').textContent = cmp ? cmp.name : 'Reference';
  const L = 34, R = 6, T = 6, B = 20, mid = (h - B) / 2, length = lapLength();
  const X = (d) => L + (d / length) * (w - L - R);
  const band = (top, bottom) => (v) => bottom - v * (bottom - top);
  const bands = [{ key: 'throttle', mine: 't', label: 'THR', col: C.green, Y: band(T, mid - 6) },
                 { key: 'brake', mine: 'b', label: 'BRK', col: C.red, Y: band(mid + 6, h - B - 2) }];
  ctx.font = '500 9px Inter, sans-serif'; ctx.textAlign = 'right';
  bands.forEach(({ key, mine, label, col, Y }) => {
    ctx.strokeStyle = '#1d1d21'; ctx.lineWidth = 1;
    [0, 1].forEach((v) => { ctx.beginPath(); ctx.moveTo(L, Y(v)); ctx.lineTo(w - R, Y(v)); ctx.stroke(); });
    ctx.fillStyle = C.faint; ctx.fillText(label, L - 8, Y(0.5) + 3);
    if (cmp) {                                        // the comparison: dashed grey
      ctx.strokeStyle = '#7d7d85'; ctx.setLineDash([3, 3]);
      ctx.beginPath(); cmp.dist.forEach((d, i) => (i ? ctx.lineTo(X(d), Y(cmp[key][i])) : ctx.moveTo(X(d), Y(cmp[key][i])))); ctx.stroke();
      ctx.setLineDash([]);
    }
    if (trace.length > 1) {                           // this lap
      ctx.strokeStyle = col; ctx.lineWidth = 1.6;
      ctx.beginPath(); trace.forEach((p, i) => (i ? ctx.lineTo(X(p.d), Y(p[mine])) : ctx.moveTo(X(p.d), Y(p[mine])))); ctx.stroke();
    }
  });
  turnAxis(ctx, X, h - 5);
  cursor(ctx, X, T, h - B);
}

function drawGap() {
  const { ctx, w, h } = fit($('wGap'));
  wCard('gap').querySelector('.w-who').textContent = `vs ${whoNow()}`;
  const raw = gapRaw();
  const pts = raw.map((p, i) => {                     // smoothed over ~30 m, like the Delta card
    const win = raw.slice(Math.max(0, i - 7), i + 8);
    return { d: p.d, g: win.reduce((a, q) => a + q.g, 0) / win.length };
  });
  const L = 44, R = 6, T = 8, B = 20, length = lapLength();
  const maxAbs = Math.max(0.5, ...pts.map((p) => Math.abs(p.g)));
  const X = (d) => L + (d / length) * (w - L - R);
  const mid = T + (h - B - T) / 2, Y = (g) => mid + (g / maxAbs) * ((h - B - T) / 2);   // ahead (−) drawn up
  ctx.font = '400 10px Inter, sans-serif'; ctx.fillStyle = C.faint; ctx.textAlign = 'right';
  ctx.fillText(`−${maxAbs.toFixed(1)}`, L - 8, T + 8); ctx.fillText(`+${maxAbs.toFixed(1)}`, L - 8, h - B);
  ctx.fillText('0', L - 8, mid + 3);
  ctx.strokeStyle = '#26262b'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(L, mid); ctx.lineTo(w - R, mid); ctx.stroke();
  if (ref && ref.available) {                         // faint lines at each turn
    ctx.strokeStyle = '#1a1a1e';
    ref.corners.forEach((c) => { ctx.beginPath(); ctx.moveTo(X(c.d), T); ctx.lineTo(X(c.d), h - B); ctx.stroke(); });
  }
  if (pts.length > 1) {
    ['ahead', 'behind'].forEach((side) => {
      const col = side === 'ahead' ? C.green : C.red;
      ctx.save(); ctx.beginPath();
      side === 'ahead' ? ctx.rect(0, 0, w, mid) : ctx.rect(0, mid, w, h); ctx.clip();
      ctx.beginPath(); ctx.moveTo(X(pts[0].d), mid);
      pts.forEach((p) => ctx.lineTo(X(p.d), Y(p.g)));
      ctx.lineTo(X(pts[pts.length - 1].d), mid); ctx.closePath();
      ctx.fillStyle = rgba(col, 0.12); ctx.fill();
      ctx.strokeStyle = col; ctx.lineWidth = 1.6;
      ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(X(p.d), Y(p.g)) : ctx.moveTo(X(p.d), Y(p.g)))); ctx.stroke();
      ctx.restore();
    });
  }
  turnAxis(ctx, X, h - 5);
  cursor(ctx, X, T, h - B);
}

const GEAR_COLORS = ['#5aa9e6', '#38d6f5', '#3ccf7c', '#a3d35a', '#e8c547', '#f0913a', '#ef4b4b', '#a970ff'];   // gears 1-8
// the best lap's gears as a wide band, this lap's gears as a thin line inside it,
// and at each corner where they differ: your gear / the best lap's gear
const gearColor = (g) => GEAR_COLORS[Math.min(8, Math.max(1, g || 1)) - 1];
function drawGears() {
  const { ctx, w, h } = fit($('wGears'));
  const fitT = trackFit(w, h - 22, 16);
  if (!fitT) return emptyNote(ctx, w, h, 'The map appears when data arrives');
  const { pts, P } = fitT;
  const best = ref && ref.available && ref.gear ? ref.gear : null;
  $('wGearsMeta').textContent = best ? 'wide = best · thin = this lap' : 'this lap';
  $('wGearsMeta').title = best ? 'Labels like "T5 3 vs 2": your gear in that corner vs your best lap\'s' : '';
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.strokeStyle = '#232327'; ctx.lineWidth = best ? 11 : 9;
  ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(...P(p[0], p[1])) : ctx.moveTo(...P(p[0], p[1])))); ctx.stroke();
  if (best) {
    ctx.globalAlpha = 0.45; ctx.lineWidth = 11; ctx.lineCap = 'butt';   // butt ends: no darker blobs where pieces meet
    let k = 1;
    while (k < pts.length) {                          // one path per gear
      const g = best[k];
      ctx.strokeStyle = gearColor(g);
      ctx.beginPath(); ctx.moveTo(...P(pts[k - 1][0], pts[k - 1][1]));
      while (k < pts.length && best[k] === g) { ctx.lineTo(...P(pts[k][0], pts[k][1])); k++; }
      ctx.stroke();
    }
    ctx.globalAlpha = 1; ctx.lineCap = 'round';
  }
  if (best && trail.length > 1) {                   // a dark edge so this lap's line stands out on the band
    ctx.strokeStyle = '#0a0a0b'; ctx.lineWidth = 6.5;
    ctx.beginPath(); trail.forEach((p, i) => (i ? ctx.lineTo(...P(p.x, p.y)) : ctx.moveTo(...P(p.x, p.y)))); ctx.stroke();
  }
  ctx.lineWidth = best ? 3.5 : 4;
  let i = 1;
  while (i < trail.length) {                          // one path per gear
    const g = trail[i].g;
    ctx.strokeStyle = gearColor(g);
    ctx.beginPath(); ctx.moveTo(...P(trail[i - 1].x, trail[i - 1].y));
    while (i < trail.length && trail[i].g === g) { ctx.lineTo(...P(trail[i].x, trail[i].y)); i++; }
    ctx.stroke();
  }
  if (best && trace.length) {                        // corners you've passed this lap in a different gear
    const done = trace[trace.length - 1].d;
    ctx.font = '600 11px Inter, sans-serif'; ctx.textAlign = 'center';
    ref.corners.forEach((c) => {
      if (c.d > done) return;
      const mine = trace.reduce((a, p) => (Math.abs(p.d - c.d) < Math.abs(a.d - c.d) ? p : a), trace[0]);
      const theirs = best[Math.min(best.length - 1, Math.round(c.d / 5))];
      if (Math.abs(mine.d - c.d) > 20 || !mine.g || mine.g === theirs) return;
      const [a, b] = P(c.x, c.y), label = `${c.label} ${mine.g} vs ${theirs}`, tw = ctx.measureText(label).width + 10;
      ctx.fillStyle = 'rgba(10, 10, 11, 0.85)'; ctx.beginPath(); ctx.rect(a - tw / 2, b - 24, tw, 16); ctx.fill();
      ctx.fillStyle = mine.g > theirs ? '#f0913a' : '#5aa9e6';
      ctx.fillText(label, a, b - 12);
    });
  }
  const sz = 14, gapX = 6, total = 8 * sz + 7 * gapX;   // legend: 1-8
  ctx.font = '600 9px Inter, sans-serif'; ctx.textAlign = 'center';
  GEAR_COLORS.forEach((c, k) => {
    const x = (w - total) / 2 + k * (sz + gapX);
    ctx.fillStyle = c; ctx.fillRect(x, h - sz - 2, sz, sz);
    ctx.fillStyle = '#0a0a0b'; ctx.fillText(k + 1, x + sz / 2, h - 5);
  });
}

// other cars: the game sends where everyone is, their position and the gap to the car ahead
let drvListKey = '';
function drawDrivers() {
  const { ctx, w, h } = fit($('wDrvMap'));
  const cars = (sample && sample.cars) || [], me = cars.find((c) => c.me);
  const list = $('wDrvList');
  const setList = (html) => { if (html !== drvListKey) { list.innerHTML = html; drvListKey = html; } };
  if (!me || cars.length < 2) {
    $('wDrvMeta').textContent = '';
    setList('');
    return emptyNote(ctx, w, h, me ? 'No other cars in this session' : 'Other cars appear live from the game');
  }
  const order = [...cars].sort((a, b) => a.pos - b.pos), k = order.indexOf(me);
  $('wDrvMeta').textContent = `P${me.pos} of ${order.length}`;

  // the map: the track, everyone as a dot in their car colour, names for the cars around you
  const fitT = trackFit(w, h, 14);
  if (fitT) {
    const { pts, P } = fitT;
    ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = '#232327'; ctx.lineWidth = 9;
    ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(...P(p[0], p[1])) : ctx.moveTo(...P(p[0], p[1])))); ctx.stroke();
    const near = new Set(order.slice(Math.max(0, k - 2), k + 3));
    ctx.font = '600 10px Inter, sans-serif'; ctx.textAlign = 'center';
    order.filter((c) => !c.me).forEach((c) => {
      const [a, b] = P(c.x, c.y);
      ctx.beginPath(); ctx.arc(a, b, 5, 0, Math.PI * 2);
      if (c.pit) { ctx.strokeStyle = c.colour; ctx.lineWidth = 1.5; ctx.stroke(); } else { ctx.fillStyle = c.colour; ctx.fill(); }
      if (near.has(c)) { ctx.fillStyle = '#e9e9ec'; ctx.fillText(c.code, a, b - 9); }
    });
    const [a, b] = P(me.x, me.y);                     // you, on top, like the Track map
    ctx.fillStyle = rgba(C.accent, 0.18); ctx.beginPath(); ctx.arc(a, b, 11, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = C.accent; ctx.beginPath(); ctx.arc(a, b, 6, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#f2f2f3'; ctx.lineWidth = 2; ctx.stroke();
  }

  // the list: two ahead, you, two behind. In a race, with the gap to you (the game gives each car's gap to the car ahead)
  const gapTo = (j) => {
    if (!sample.race) return '';
    let g = 0;
    if (j < k) for (let i = j + 1; i <= k; i++) g += order[i].gap;
    else for (let i = k + 1; i <= j; i++) g += order[i].gap;
    return `${g.toFixed(1)} ${j < k ? 'ahead' : 'behind'}`;
  };
  const rows = [];
  for (let j = Math.max(0, k - 2); j <= Math.min(order.length - 1, k + 2); j++) {
    const c = order[j];
    const right = c.pit ? '<span class="pit">PIT</span>' : c.me ? '' : `<span class="g">${gapTo(j)}</span>`;
    rows.push(`<li class="${c.me ? 'me' : ''}"><span class="p">P${c.pos}</span><span class="dot" style="background:${c.me ? C.accent : c.colour}"></span>` +
              `<span class="c">${c.me ? 'You' : c.code.replace(/[<>&"]/g, '')}</span>${right}</li>`);
  }
  setList(rows.join(''));
}

// ---------------------------------------------------------------- fan widgets (news and your team, from the web)
const fan = { news: { t: 0 }, teamnews: { t: 0, team: null }, team: { t: 0, team: null } };
const FAN_EVERY = { news: 10 * 60000, teamnews: 10 * 60000, team: 60 * 60000 };   // the server fetches less often
const ago = (iso) => {
  if (!iso) return '';
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
  return m < 60 ? `${Math.max(1, m)} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};
function fanTick() {                                  // fetch what's on screen and old, or for a new team
  Object.keys(fan).forEach((id) => {
    const f = fan[id];
    if (!wVisible(id) || f.busy) return;
    const teamChanged = id !== 'news' && f.team !== myTeam;
    if (!teamChanged && Date.now() - f.t < FAN_EVERY[id]) return;
    f.busy = true; f.team = myTeam;
    const url = id === 'news' ? '/api/news' : id === 'teamnews' ? `/api/news?team=${encodeURIComponent(myTeam)}` : `/api/team?name=${encodeURIComponent(myTeam)}`;
    if (id !== 'news' && myTeam === 'Default') { f.busy = false; f.t = Date.now(); return renderFan(id, null); }
    fetch(url).then((r) => r.json()).then((data) => { if (f.team === myTeam) renderFan(id, data); f.t = Date.now(); })
      .catch(() => { f.t = Date.now() - FAN_EVERY[id] + 60000; renderFan(id, { error: 'Couldn\'t reach the internet. Trying again in a minute.' }); })
      .finally(() => { f.busy = false; });
  });
}
setInterval(fanTick, 60000);
const safeLink = (u) => (/^https?:\/\//.test(u) ? esc(u) : '#');
function newsList(data, empty) {
  if (!data || data.error) return `<li class="empty">${esc(data ? data.error : empty)}</li>`;
  if (!data.items.length) return `<li class="empty">${esc(empty)}</li>`;
  // the article's photo when it has one (a photo that fails to load just disappears)
  let lead = false;                                   // the first story with a photo gets a big one (Medium and Large)
  return data.items.map((it) => {
    const pic = it.image && /^https:\/\//.test(it.image)
      ? `<img src="${esc(it.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.closest('li').classList.remove('pic'); this.remove()">` : '';
    const cls = pic ? (lead ? 'pic' : (lead = true, 'pic lead')) : '';
    return `<li class="${cls}"><a href="${safeLink(it.link)}" target="_blank" rel="noopener noreferrer">${pic}` +
      `<div><b>${esc(it.title)}</b><small>${esc(it.source)}${it.time ? ' · ' + ago(it.time) : ''}</small></div></a></li>`;
  }).join('');
}
function renderFan(id, data) {
  const team = TEAMS.find((t) => t.name === myTeam);
  if (id === 'news') {
    $('wNews').innerHTML = newsList(data, 'No headlines right now.');
    $('wNewsMeta').textContent = data && data.items ? 'updates every 30 min' : '';
  } else if (id === 'teamnews') {
    $('wTnTitle').textContent = myTeam === 'Default' ? 'Team news' : `${myTeam} news`;
    $('wTeamNews').innerHTML = myTeam === 'Default' ? '<li class="empty">Pick your team with the colour button at the top right.</li>'
      : newsList(data, `No ${myTeam} headlines in the latest news.`);
    $('wTnMeta').textContent = '';
  } else {
    const box = $('wTeam');
    box.style.setProperty('--tc', team ? team.color : C.accent);
    if (myTeam === 'Default' || !data || data.error) {
      box.innerHTML = `<p class="empty">${esc(myTeam === 'Default' ? 'Pick your team with the colour button at the top right.' : data ? data.error : '')}</p>`;
      return;
    }
    const season = data.season ? `${data.season}${data.final ? ' final' : ''}` : '';
    const standing = data.position ? `P${data.position} in the ${season} constructors' championship · ${data.points} pts` : 'Championship standings unavailable';
    // headshot in a ring of the team colour; without one (or if it doesn't load) the car number shows there
    const drivers = (data.drivers || []).map((d) => {
      const photo = d.photo && /^https:\/\//.test(d.photo) ? `<img src="${esc(d.photo)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">` : '';
      return `<div class="tc-driver"><div class="tc-face"><span>${d.number ?? ''}</span>${photo}</div>` +
        `<div><span>${esc(d.name)}</span><small>P${d.position} · ${d.points} pts${d.wins ? ` · ${d.wins} win${d.wins > 1 ? 's' : ''}` : ''}</small></div>` +
        `<b>${d.number ?? ''}</b></div>`;
    }).join('');
    let next = '';
    if (data.next_race) {
      const days = Math.ceil((Date.parse(data.next_race.date) - Date.now()) / 86400000);
      next = `<p class="tc-next">Next race: <b>${esc(data.next_race.name)}</b> · ${days <= 0 ? 'this weekend' : days === 1 ? 'tomorrow' : `in ${days} days`}</p>`;
    }
    box.innerHTML = `<div class="tc-head"><h2>${esc(myTeam)}</h2><p>${esc(standing)}</p></div><div class="tc-drivers">${drivers}</div>${next}`;
  }
}

const MINI = 24;
function drawMinisectors() {
  const { ctx, w, h } = fit($('wMini'));
  if (!(ref && ref.available)) { $('wMiniNote').textContent = ''; return emptyNote(ctx, w, h, 'Needs a reference lap'); }
  const fitT = trackFit(w, h, 16);
  const { P } = fitT, length = ref.length, seg = length / MINI;
  const raw = gapRaw(), last = trace.length ? trace[trace.length - 1].d : -1;
  const gapAt = (d) => interp(d, raw.map((p) => p.d), raw.map((p) => p.g));
  let faster = 0, done = 0;
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  for (let k = 0; k < MINI; k++) {
    const a = k * seg, b = (k + 1) * seg;
    let col = '#2a2a2f';                              // not driven yet this lap
    if (raw.length > 1 && last >= b && raw[0].d <= a + 20) {
      const gain = gapAt(b) - gapAt(a);               // − = you were faster through this piece
      done++;
      if (gain < -0.005) { col = C.green; faster++; } else if (gain > 0.005) col = C.red; else col = C.muted;
    }
    ctx.strokeStyle = col; ctx.lineWidth = 7;
    ctx.beginPath();
    for (let d = a; d <= b + 0.1; d += Math.max(5, seg / 12)) { const [x, y] = P(...posAt(Math.min(d, length))); d === a ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
    ctx.stroke();
  }
  $('wMiniNote').textContent = done ? `${faster} of ${done} faster than ${whoNow()}` : `vs ${whoNow()}`;
}

function updateBigDelta() {
  const src = $('delta'), el = $('wBig');
  el.textContent = src.textContent;
  el.className = `bigdelta ${src.classList.contains('ahead') ? 'ahead' : src.classList.contains('behind') ? 'behind' : ''}`;
  $('wBigSub').textContent = `vs ${whoNow()}`;
}

// next corner: where the comparison lap brakes and its slowest speed there
function updateNextCorner() {
  const turn = $('wNcTurn');
  if (!(ref && ref.available && ref.corners.length) || !sample || sample.lap_distance < 0) {
    turn.textContent = '–'; $('wNcBrake').textContent = ''; $('wNcTarget').textContent = ''; $('wNcTip').textContent = ''; return;
  }
  const d = sample.lap_distance, cs = ref.corners;
  let k = cs.findIndex((c) => c.d > d + 10);
  const wrapped = k < 0;                              // past the last corner: the next one is T1 on the next lap
  if (wrapped) k = 0;
  const c = cs[k], cmp = comparison();
  turn.textContent = c.label;
  let brake = null, apex = null;
  if (cmp) {
    const zs = zoneStart(k);
    for (let i = 0; i < cmp.dist.length; i++) {
      const x = cmp.dist[i];
      if (x < zs || x > c.d + 20) continue;
      if (brake == null && cmp.brake[i] > 0.1) brake = x;
      if (apex == null || cmp.speed[i] < apex) apex = cmp.speed[i];
    }
  }
  const ahead = (x) => (wrapped ? x + lapLength() - d : x - d);   // distance ahead (across the line if wrapped)
  const who = cmp ? cmp.name : '';
  if (brake != null && ahead(brake) > 0) $('wNcBrake').innerHTML = `Brake in <b>${Math.round(ahead(brake))} m</b> <small>${esc(who)}</small>`;
  else if (brake != null) $('wNcBrake').innerHTML = `<b>Braking zone</b> <small>apex in ${Math.max(0, Math.round(ahead(c.d)))} m</small>`;
  else $('wNcBrake').innerHTML = cmp ? `No braking <small>${esc(who)} stays on it</small>` : '';
  $('wNcTarget').innerHTML = apex != null ? `Apex <b>${Math.round(apex)} km/h</b>` : '';
  const last = typeof lastThrough !== 'undefined' ? lastThrough[c.label] : null;
  const tip = last ? cueLine(last) : null;
  $('wNcTip').textContent = tip ? tip.replace(/^(Turn|Corner) \d+\.\s*/, 'Last lap: ') : last ? 'Last lap: on the pace here.' : '';
}

// recent laps: filled by app.js when a lap finishes
const recentLaps = [];
function onLapDone(prev, s) {
  if (!prev || s.lap <= prev.lap || !s.last_lap_s) return;
  recentLaps.unshift({ lap: prev.lap, time: s.last_lap_s, valid: prev.lap_invalid === 0 });
  recentLaps.length = Math.min(recentLaps.length, 8);
  renderRecentLaps();
}
function renderRecentLaps() {
  const valid = recentLaps.filter((l) => l.valid).map((l) => l.time);
  const best = valid.length ? Math.min(...valid) : null;
  $('wLaps').innerHTML = recentLaps.length ? recentLaps.slice(0, 6).map((l) => {
    const isBest = l.valid && l.time === best;
    const gap = l.valid && best != null && !isBest ? `+${(l.time - best).toFixed(3)}` : isBest ? 'best' : 'invalid';
    return `<li class="${isBest ? 'best' : ''} ${l.valid ? '' : 'bad'}"><span>Lap ${l.lap}</span><b>${fmt(l.time)}</b><small>${gap}</small></li>`;
  }).join('') : '<li class="empty">Laps appear here as you finish them.</li>';
}

// called by app.js's draw loop while the Live tab is open
function drawWidgets() {                             // each one on its own: an error in one doesn't stop the rest
  if (wVisible('inputs')) safely(drawInputs);
  if (wVisible('gap')) safely(drawGap);
  if (wVisible('gears')) safely(drawGears);
  if (wVisible('minisectors')) safely(drawMinisectors);
  if (wVisible('bigdelta')) safely(updateBigDelta);
  if (wVisible('nextcorner')) safely(updateNextCorner);
  if (wVisible('drivers')) safely(drawDrivers);
  safely(fanTick);
}
