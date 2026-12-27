// Runs website/assets/player.js without a browser: a canvas of 128x64 bits and a clock that only moves when told.
//     node website_demo.js player.js font.json '[["turn", 1], ["click"], ["hold", 700], ["wait", 1300]]'
// Prints the screen after the start and after each step, one line of 1024 hex bytes each.
const fs = require('fs'), vm = require('vm');
const [, , player, fontFile, steps, chance = '.5'] = process.argv;     // chance: what Math.random() says, always
const font = JSON.parse(fs.readFileSync(fontFile, 'utf8'));     // rows of "0" and "1"
const W = 128, H = 64, bits = new Uint8Array(W * H);
let now = 1000, timers = [], ids = 0;

const ctx = {
  globalCompositeOperation: 'source-over', imageSmoothingEnabled: true, fillStyle: '',
  put(x, y) { if (x >= 0 && x < W && y >= 0 && y < H) bits[y * W + x] = this.globalCompositeOperation === 'destination-out' ? 0 : 1; },
  whole(...n) { if (n.some(v => !Number.isInteger(v))) throw new Error('not whole pixels: ' + n); },
  clearRect(x, y, w, h) { this.whole(x, y, w, h); for (let j = y; j < y + h; j++) for (let i = x; i < x + w; i++) if (i >= 0 && i < W && j >= 0 && j < H) bits[j * W + i] = 0; },
  fillRect(x, y, w, h) { this.whole(x, y, w, h); for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) this.put(x + i, y + j); },
  drawImage(img, sx, sy, sw, sh, x, y, w, h) {
    this.whole(x, y, w, h);
    if (w !== sw && this.imageSmoothingEnabled) throw new Error('large letters would be blurred');
    for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) if (font[sy + Math.floor(j * sh / h)][sx + Math.floor(i * sw / w)] === '1') this.put(x + i, y + j);
  }
};
const element = more => ({ style: {}, handlers: {}, classList: { add() {}, remove() {} }, attributes: {}, textContent: '',
  setAttribute(k, v) { this.attributes[k] = v; }, addEventListener(k, fn) { this.handlers[k] = fn; }, ...more });
const parts = { screen: element({ getContext: () => ctx }), knob: element({ querySelector: () => element() }), live: element() };
const later = (fn, ms, every) => { timers.push({ id: ++ids, at: now + ms, fn, every }); return ids; };
const world = {
  document: { currentScript: { src: 'http://x/assets/player.js' }, getElementById: id => parts[id] },
  Math: Object.assign(Object.create(Math, Object.getOwnPropertyDescriptors(Math)), { random: () => Number(chance) }),
  Image: class { set src(_) { later(() => this.onload(), 0); } },
  IntersectionObserver: class { observe() {} },
  performance: { now: () => now },
  setTimeout: (fn, ms) => later(fn, ms), setInterval: (fn, ms) => later(fn, ms, ms),
  clearTimeout: id => { timers = timers.filter(t => t.id !== id); }, clearInterval: id => { timers = timers.filter(t => t.id !== id); },
  requestAnimationFrame: fn => later(() => fn(now), 16)
};
function pass(ms) {
  const end = now + ms;
  for (;;) {
    const t = timers.filter(t => t.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0];
    if (!t) break;
    now = Math.max(now, t.at);
    if (t.every) t.at += t.every; else timers = timers.filter(o => o !== t);
    t.fn();
  }
  now = end;
}
const key = (kind, k) => parts.knob.handlers[kind]({ key: k, repeat: false, preventDefault() {} });
const does = {
  turn(n) { for (let i = 0; i < Math.abs(n); i++) key('keydown', n > 0 ? 'ArrowRight' : 'ArrowLeft'); },
  click() { key('keydown', 'Enter'); pass(20); key('keyup', 'Enter'); pass(320); },
  double() { for (let i = 0; i < 2; i++) { key('keydown', 'Enter'); pass(20); key('keyup', 'Enter'); pass(20); } pass(320); },
  hold(ms) { key('keydown', 'Enter'); pass(ms); key('keyup', 'Enter'); },
  press(ms) { key('keydown', 'Enter'); pass(ms); },
  release() { key('keyup', 'Enter'); },
  wait: pass
};
function print() {
  let out = '';
  for (let i = 0; i < bits.length; i += 8) { let b = 0; for (let j = 0; j < 8; j++) b = b << 1 | bits[i + j]; out += b.toString(16).padStart(2, '0'); }
  console.log(out);
}
vm.runInNewContext(fs.readFileSync(player, 'utf8'), world);
pass(2100); print();
for (const [what, n] of JSON.parse(steps)) { does[what](n); print(); }
