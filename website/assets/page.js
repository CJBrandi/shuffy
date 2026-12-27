// The page's own knob, and the device coming apart. Both only follow the scroll position.
(function () {
  const root = document.documentElement, apart = document.getElementById('apart'), dock = document.getElementById('dock'), pile = document.querySelector('.pile');
  const face = dock.querySelector('img'), hero = document.querySelector('.hero');
  const stops = [...document.querySelectorAll('main > section')];
  const still = matchMedia('(prefers-reduced-motion: reduce)'), narrow = matchMedia('(max-width: 1000px)');
  const DEG = .16;                       // degrees the knob turns per pixel scrolled
  let box = {}, queued = false, shown = null, wasNear = null, docked = null;
  root.classList.add('js');

  function measure() {
    const r = apart.getBoundingClientRect();
    const q = pile.getBoundingClientRect();
    box = { pile: q.top + scrollY, tall: q.height, top: r.top + scrollY, height: r.height, view: innerHeight, hero: hero.offsetHeight };
    queue();
  }
  function update() {
    queued = false;
    const y = scrollY;
    let p = 1, pan = 0;
    if (!still.matches) {
      // wide: along the pinned stretch. narrow: while the parts pass by
      const t = narrow.matches ? (y + box.view - box.pile - box.tall * .4) / (box.view * .5) : (y - box.top) / ((box.height - box.view) * .45);
      const c = Math.max(0, Math.min(1, t));
      p = c * c * (3 - 2 * c);
      // once open, travel from the knob down to the battery
      if (!narrow.matches) pan = 1 - 2 * Math.max(0, Math.min(1, ((y - box.top) / (box.height - box.view) - .5) / .4));
    }
    const near = y + box.view * 1.2 > box.top && y < box.top + box.height;
    if (near !== wasNear) { wasNear = near; apart.classList.toggle('near', near); }
    if (near && p + pan * 9 !== shown) { shown = p + pan * 9; apart.style.setProperty('--p', p.toFixed(4)); apart.style.setProperty('--pan', pan.toFixed(4)); }
    const on = y > box.hero * .7;
    if (on !== docked) { docked = on; dock.classList.toggle('on', on); }
    if (on && !narrow.matches) face.style.transform = 'rotate(' + (y * DEG).toFixed(1) + 'deg)';
  }
  function queue() { if (!queued) { queued = true; requestAnimationFrame(update); } }
  addEventListener('scroll', queue, { passive: true });
  addEventListener('resize', measure);
  addEventListener('load', measure);
  still.addEventListener('change', measure);
  measure();

  // turning the docked knob scrolls; a click goes to the next section
  let drag = null;
  const at = e => { const r = dock.getBoundingClientRect(); return Math.atan2(e.clientY - r.top - r.height / 2, e.clientX - r.left - r.width / 2) * 180 / Math.PI; };
  dock.addEventListener('pointerdown', e => {
    if (e.button) return;
    e.preventDefault(); dock.setPointerCapture(e.pointerId); dock.classList.add('down');
    drag = { last: at(e), x: e.clientX, y: e.clientY, moved: false };
  });
  dock.addEventListener('pointermove', e => {
    if (!drag || !drag.moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
    const a = at(e); let d = a - drag.last;
    if (d > 180) d -= 360; if (d < -180) d += 360;
    if (drag.moved) scrollBy({ top: d / DEG, behavior: 'instant' });
    drag.last = a; drag.moved = true;
  });
  function end(e) {
    if (!drag) return;
    if (e.type === 'pointerup' && !drag.moved) {
      const next = stops.find(s => s.getBoundingClientRect().top > 20);
      if (next) next.scrollIntoView(); else scrollTo({ top: 0 });
    }
    drag = null; dock.classList.remove('down');
  }
  dock.addEventListener('pointerup', end);
  dock.addEventListener('pointercancel', end);
})();

// the line for the terminal
(function () {
  const button = document.getElementById('copy'), line = document.getElementById('line');
  button.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(line.textContent); button.textContent = 'Copied'; }
    catch { getSelection().selectAllChildren(line); button.textContent = 'Selected'; }      // not allowed here: the visitor copies it
    setTimeout(() => { button.textContent = 'Copy'; }, 2000);
  });
})();
