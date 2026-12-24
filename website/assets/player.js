// The player screen from software/shuffy/ui.py, with the same layout, font, timing and volume steps.
(function () {
  const WIDTH = 128, HEIGHT = 64, CHARS = 21, STEP = 2, DETENT = 15, LONG_MS = 2000, GAP_MS = 350;
  const songs = ['Blue Lamp - Drift', 'Tin Roof - Slow Rain', 'Night Bus - The Long Way Home', 'Low Tide - Green Room'];
  const base = document.currentScript.src.replace(/[^/]*$/, '');   // font.png lies beside this file
  const $ = id => document.getElementById(id);
  const screen = $('screen'), knob = $('knob'), knobImg = knob.querySelector('img'), live = $('live'), holdSay = $('holdsay');
  const ctx = screen.getContext('2d'), font = new Image();
  let on = true, playing = true, volume = 30, song = 0, angle = 0, timer = 0, busy = false;

  function text(x, y, s) {
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i) - 32;
      if (c >= 0 && c < 95) ctx.drawImage(font, c * 6, 0, 6, 11, x + i * 6, y, 6, 11);
    }
  }
  const clip = s => s.length <= CHARS ? s : s.slice(0, CHARS - 1) + '~';
  function clear() { ctx.clearRect(0, 0, WIDTH, HEIGHT); }
  function draw() {
    clear();
    knob.setAttribute('aria-valuenow', volume);
    knob.setAttribute('aria-valuetext', on ? volume + '%, ' + (playing ? 'playing ' : 'paused ') + songs[song] : 'switched off');
    knobImg.style.transform = 'rotate(' + angle + 'deg)';
    holdSay.textContent = on ? 'Power off' : 'Power on';
    if (!on || busy) return;
    const t = songs[song];
    text(0, 0, 'shuffy');
    text(0, 16, t.slice(0, CHARS));
    text(0, 28, clip(t.slice(CHARS).trimStart()));
    text(0, 44, playing ? 'playing' : 'paused');
    text(WIDTH - 25, 44, String(volume).padStart(3) + '%');
    ctx.fillStyle = '#d6e8f0';
    ctx.fillRect(0, 58, Math.floor((WIDTH - 2) * volume / 100) + 1, 4);
  }
  const say = s => { live.textContent = s; };

  function turn(n) {
    angle += n * DETENT;
    if (on && !busy) volume = Math.max(0, Math.min(100, volume + n * STEP));
    draw();
  }
  function click() { if (on && !busy) { playing = !playing; draw(); say(playing ? 'Playing' : 'Paused'); } }
  function next() { if (on && !busy) { song = (song + 1) % songs.length; playing = true; draw(); say('Playing ' + songs[song]); } }
  function power() {
    if (busy) return;
    busy = true;
    if (on) {
      draw(); text(0, 20, 'Powering off'); say('Powering off');
      setTimeout(() => { on = false; busy = false; draw(); say('Switched off'); }, 1500);
    } else {
      on = true; draw();                     // the real one stays dark for longer while the Pi starts
      setTimeout(() => { busy = false; volume = 30; playing = true; draw(); say('Switched on'); }, 900);
    }
  }
  // one click is only certain once the double-click gap has passed, as on the real knob
  function press() {
    if (timer) { clearTimeout(timer); timer = 0; next(); }
    else timer = setTimeout(() => { timer = 0; click(); }, GAP_MS);
  }

  let drag = null;
  function at(e) {
    const r = knob.getBoundingClientRect();
    return Math.atan2(e.clientY - r.top - r.height / 2, e.clientX - r.left - r.width / 2) * 180 / Math.PI;
  }
  knob.addEventListener('pointerdown', e => {
    if (e.button) return;
    knob.setPointerCapture(e.pointerId); knob.classList.add('down');
    drag = { last: at(e), sum: 0, moved: false, long: false, x: e.clientX, y: e.clientY };
    drag.hold = setTimeout(() => { if (drag && !drag.moved) { drag.long = true; power(); } }, LONG_MS);
  });
  knob.addEventListener('pointermove', e => {
    if (!drag || drag.long) return;
    if (!drag.moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
    if (!drag.moved) { drag.moved = true; clearTimeout(drag.hold); drag.last = at(e); return; }
    const a = at(e); let d = a - drag.last;
    if (d > 180) d -= 360; if (d < -180) d += 360;
    drag.last = a; drag.sum += d;
    const n = Math.trunc(drag.sum / DETENT);
    if (n) { drag.sum -= n * DETENT; turn(n); }
  });
  function end(e) {
    if (!drag) return;
    clearTimeout(drag.hold); knob.classList.remove('down');
    if (e.type === 'pointerup' && !drag.moved && !drag.long) press();
    drag = null;
  }
  knob.addEventListener('pointerup', end);
  knob.addEventListener('pointercancel', end);
  knob.addEventListener('contextmenu', e => e.preventDefault());
  knob.addEventListener('keydown', e => {
    const n = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 5, PageDown: -5 }[e.key];
    if (n) { e.preventDefault(); turn(n); }
    else if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); press(); }
  });

  const acts = {
    click, double: next, hold: power,
    turn() { let i = 0; const dir = volume >= 90 ? -1 : 1; const t = setInterval(() => { turn(dir); if (++i === 6) clearInterval(t); }, 60); }
  };
  document.querySelectorAll('[data-do]').forEach(b => b.addEventListener('click', () => acts[b.dataset.do]()));

  font.onload = draw;
  font.src = base + 'font.png';
})();
