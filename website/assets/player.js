// Shuffy OS on the page: splash, menu, Music, Apps, Settings and typing, all worked by the one knob.
// Networks, headphones and storage are made-up samples. Nothing typed here is stored or sent.
(function () {
  const WIDTH = 128, HEIGHT = 64, CHARS = 21, STEP = 2, DETENT = 15, PIXEL = '#d6e8f0';
  const GAP_MS = 350, BACK_MS = 600, MENU_MS = 3000, OFF_MS = 10000, WARN_MS = 5000, ON_MS = 2000;
  const songs = ['Blue Lamp - Drift', 'Tin Roof - Slow Rain', 'Night Bus - The Long Way Home', 'Low Tide - Green Room'];
  const base = document.currentScript.src.replace(/[^/]*$/, '');   // font.png lies beside this file
  const $ = id => document.getElementById(id);
  const screen = $('screen'), knob = $('knob'), knobImg = knob.querySelector('img'), live = $('live');
  const ctx = screen.getContext('2d'), font = new Image();
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  const buttons = [...document.querySelectorAll('[data-do]')];

  let power = 'dark';                    // dark, splash, on, stopping, off
  let playing = true, volume = 30, song = 0, angle = 0, name = 'shuffy', network = '', headphones = '';
  let stack = [], press = null, clicks = 0, clickTimer = 0;
  const top = () => stack[stack.length - 1];
  const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
  const wrap = (n, size) => ((n % size) + size) % size;

  // ---- drawing ----
  function text(x, y, s) {
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i) - 32;
      if (c >= 0 && c < 95) ctx.drawImage(font, c * 6, 0, 6, 11, x + i * 6, y, 6, 11);
    }
  }
  function box(x, y, w, h) { ctx.fillStyle = PIXEL; ctx.fillRect(x, y, w, h); }
  function cut(fn) { ctx.globalCompositeOperation = 'destination-out'; fn(); ctx.globalCompositeOperation = 'source-over'; }
  const clip = (s, n = CHARS) => s.length <= n ? s : s.slice(0, n - 1) + '~';
  const middle = (y, s) => text(Math.floor((WIDTH - s.length * 6) / 2), y, s);
  function icon(x, y, rows) {
    ctx.fillStyle = PIXEL;
    rows.forEach((bits, r) => { for (let c = 0; c < 16; c++) if (bits >> (15 - c) & 1) ctx.fillRect(x + c, y + r, 1, 1); });
  }

  function draw() {
    ctx.clearRect(0, 0, WIDTH, HEIGHT);
    knobImg.style.transform = 'rotate(' + angle + 'deg)';
    if (power === 'splash') middle(26, 'Shuffy OS');
    else if (power === 'stopping') middle(26, 'Powering off');
    else if (power === 'on') {
      const held = press && !press.done && !press.moved ? performance.now() - press.start : 0;
      if (held >= WARN_MS) {
        middle(18, 'Keep holding');
        middle(34, 'Power off in ' + Math.ceil((OFF_MS - held) / 1000));
      } else top().draw(held);
    }
    describe();
  }

  function describe() {
    const off = { dark: 'starting', splash: 'starting', stopping: 'powering off', off: 'switched off' }[power];
    knob.setAttribute('aria-valuenow', volume);
    knob.setAttribute('aria-valuetext', off || top().say());
    const words = power === 'on' ? top().words() : { hold: power === 'off' ? 'Power on' : '' };
    buttons.forEach(b => {
      const word = words[b.dataset.do];
      const none = { on: 'Only in Music', dark: 'Starting', splash: 'Starting' }[power] || 'Switched off';
      b.querySelector('span').textContent = word || none;
      b.setAttribute('aria-disabled', String(!word));
    });
  }
  function tell(s) { live.textContent = s || (power === 'on' ? top().say() : ''); }

  // ---- moving between screens ----
  function open(s) { stack.push(s); draw(); tell(); if (s.start) s.start(); }
  function replace(s) { stack.pop(); open(s); }
  function back() {
    const s = top();
    if (s.back && s.back()) { draw(); tell(); return; }
    if (stack.length > 1) { stack.pop(); draw(); tell(); }
  }
  function toMenu() { stack.length = 1; draw(); tell(); }
  function later(ms, fn) {               // dropped if the visitor has left the screen by then
    const s = top();
    setTimeout(() => { if (power === 'on' && top() === s) { fn(); draw(); } }, ms);
  }

  function list(title, rows, holdWord) {
    let at = 0;
    return {
      draw() {
        const all = rows(), first = clamp(at - 3, 0, Math.max(0, all.length - 4));
        text(0, 0, title);
        all.slice(first, first + 4).forEach((r, i) => {
          const y = 14 + i * 12, right = r.right || '';
          const row = () => { text(2, y + 1, clip(r.text, 20 - right.length)); text(WIDTH - 2 - right.length * 6, y + 1, right); };
          if (first + i === at) { box(0, y, WIDTH, 12); cut(row); } else row();
        });
      },
      turn(n) { at = clamp(at + n, 0, rows().length - 1); tell(); },
      click() { const r = rows()[at]; if (r.go) r.go(); },
      say() { const r = rows()[at]; return title + ': ' + r.text + (r.right ? ', ' + r.right : ''); },
      words: () => ({ left: 'Up', right: 'Down', click: rows()[at].go ? 'Select' : 'Nothing here', hold: holdWord || 'Back' })
    };
  }
  function message(title, lines) {
    return {
      draw() { text(0, 0, title); lines().forEach((l, i) => text(0, 18 + i * 14, clip(l))); },
      turn() {}, click() { back(); },
      say: () => title + ': ' + lines().join(' '),
      words: () => ({ left: 'Nothing here', right: 'Nothing here', click: 'Back', hold: 'Back' })
    };
  }

  // ---- menu ----
  const tiles = [
    { name: 'Music', open: () => music, icon: [0x03FE, 0x03FE, 0x0202, 0x0202, 0x0202, 0x0202, 0x0202, 0x0202, 0x0202, 0x1E1E, 0x3E3E, 0x3E3E, 0x3E3E, 0x1C1C] },
    { name: 'Apps', open: apps, icon: [0x7E7E, 0x7E7E, 0x7E7E, 0x7E7E, 0x7E7E, 0x7E7E, 0, 0, 0x7E7E, 0x7E7E, 0x7E7E, 0x7E7E, 0x7E7E, 0x7E7E] },
    { name: 'Settings', open: settings, icon: [0x0C00, 0x0C00, 0x7FFE, 0x0C00, 0x0C00, 0x0030, 0x0030, 0x7FFE, 0x0030, 0x0030, 0x0300, 0x0300, 0x7FFE, 0x0300, 0x0300] },
    { name: 'Power', icon: [0x0180, 0x0180, 0x0DB0, 0x1998, 0x318C, 0x6186, 0x6186, 0x6006, 0x6006, 0x6006, 0x300C, 0x1818, 0x0E70, 0x03C0] }
  ];
  const menu = {
    at: 0, shown: 0, sliding: false,
    draw(held) {
      tiles.forEach((t, i) => {
        const x = Math.round(47 + (i - this.shown) * 42), y = 6;
        if (x < -34 || x > WIDTH) return;
        box(x, y, 34, 34);
        if (i === this.at) cut(() => icon(x + 9, y + 10, t.icon));
        else { ctx.clearRect(x + 1, y + 1, 32, 32); icon(x + 9, y + 10, t.icon); }
      });
      if (!this.onPower()) return middle(47, tiles[this.at].name);
      middle(45, held > 200 ? 'Keep holding' : 'Hold 3 s: power off');
      if (held > 200) box(0, 60, Math.floor(WIDTH * Math.min(1, held / MENU_MS)), 4);
    },
    slide() {
      if (still.matches) { this.shown = this.at; return; }
      if (this.sliding) return;
      this.sliding = true;
      const go = () => {
        this.shown += (this.at - this.shown) * .3;
        if (Math.abs(this.at - this.shown) < .02) { this.shown = this.at; this.sliding = false; }
        else requestAnimationFrame(go);
        if (power === 'on' && top() === menu) draw();
      };
      requestAnimationFrame(go);
    },
    onPower() { return tiles[this.at].name === 'Power'; },
    turn(n) { this.at = clamp(this.at + n, 0, tiles.length - 1); this.slide(); tell(); },
    click() { const t = tiles[this.at]; if (t.open) open(t.open()); else tell('Hold the knob for 3 seconds to power off'); },
    say() { return 'Menu: ' + tiles[this.at].name; },
    words() {
      return { left: 'Move left', right: 'Move right', click: this.onPower() ? 'Hold instead' : 'Open', hold: this.onPower() ? 'Power off' : 'Already at the menu' };
    }
  };

  // ---- Music: the layout of software/shuffy/ui.py ----
  function skip(n) { song = wrap(song + n, songs.length); playing = true; }
  const music = {
    multi: true,                         // waits to see whether another click follows
    draw() {
      const t = songs[song];
      text(0, 0, 'shuffy');
      text(0, 16, t.slice(0, CHARS));
      text(0, 28, clip(t.slice(CHARS).trimStart()));
      text(0, 44, playing ? 'playing' : 'paused');
      text(WIDTH - 25, 44, String(volume).padStart(3) + '%');
      volumeBar();
    },
    turn: setVolume,
    click() { playing = !playing; tell(); },
    double() { skip(1); tell(); },
    triple() { skip(-1); tell(); },
    say: () => 'Music: ' + (playing ? 'playing ' : 'paused ') + songs[song] + ', volume ' + volume + '%',
    words: () => ({ left: 'Quieter', right: 'Louder', click: playing ? 'Pause' : 'Play', double: 'Next song', triple: 'Previous song', hold: 'Back to the menu' })
  };
  function setVolume(n) { volume = clamp(volume + n * STEP, 0, 100); }
  function volumeBar() { box(0, 58, Math.floor((WIDTH - 2) * volume / 100) + 1, 4); }

  // ---- Settings ----
  function settings() {
    return list('Settings', () => [
      { text: 'Bluetooth', right: headphones ? 'on' : '', go: () => open(bluetooth()) },
      { text: 'Wi-Fi', right: clip(network, 9), go: () => open(wifi()) },
      { text: 'Volume', right: volume + '%', go: () => open(volumePage) },
      { text: 'Name', right: clip(name, 12), go: () => open(typing('Name:', name, s => { name = s; back(); })) },
      { text: 'About', go: () => open(about()) }
    ], 'Back to the menu');
  }
  const volumePage = {
    draw() { text(0, 0, 'Volume'); middle(26, volume + '%'); volumeBar(); },
    turn: setVolume, click() { back(); },
    say: () => 'Volume ' + volume + '%',
    words: () => ({ left: 'Quieter', right: 'Louder', click: 'Done', hold: 'Back' })
  };
  function bluetooth() {
    let found = false, joining = '';
    const row = n => ({
      text: n, right: joining === n ? '...' : headphones === n ? 'on' : '',
      go() {
        if (joining) return;
        if (headphones === n) { headphones = ''; tell('Disconnected. Sound is back on the headphone jack'); return; }
        joining = n;
        later(900, () => { joining = ''; headphones = n; tell('Sound now plays on ' + n); });
      }
    });
    const s = list('Bluetooth', () => found ? ['Headphones', 'Kitchen speaker'].map(row) : [{ text: 'Searching...' }]);
    s.start = () => later(900, () => { found = true; tell(); });
    return s;
  }
  function wifi() {
    return list('Wi-Fi', () => ['Home', 'Library', 'Upstairs'].map(n => ({
      text: n, right: network === n ? 'on' : '',
      go() {
        if (network === n) return tell('Already connected to ' + n);
        open(typing('Password:', '', () => {
          const wait = message('Wi-Fi', () => ['Joining ' + n + '...']);
          wait.click = () => {};
          wait.words = () => ({ left: 'Joining', right: 'Joining', click: 'Joining', hold: 'Cancel' });
          replace(wait);
          later(1000, () => { network = n; back(); });
        }));
      }
    })));
  }
  const address = () => (name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'shuffy') + '.local';
  function about() {
    let update = '';
    return list('About', () => [
      { text: 'Shuffy OS', right: 'demo' },
      { text: address() },
      { text: 'Storage', right: '12/32 GB' },
      { text: update || 'Check for updates', go() { update = 'Checking...'; later(900, () => { update = 'Up to date'; tell(); }); } }
    ]);
  }

  // ---- typing: turn to a group, click, turn to the letter, click ----
  function typing(label, value, done) {
    const groups = ['abc', 'def', 'ghi', 'jkl', 'mno', 'pqrs', 'tuv', 'wxyz', '0123456789', '.,-_@!?#&', 'Aa', 'space', 'Done'];
    const shown = g => g === '0123456789' ? '0-9' : g === '.,-_@!?#&' ? '.@!' : caps && g.length < 5 && g !== 'Aa' ? g.toUpperCase() : g;
    let group = 0, letter = -1, caps = false;
    const letters = () => caps ? groups[group].toUpperCase() : groups[group];
    return {
      draw() {
        text(0, 0, label);
        text(0, 14, value.slice(-(CHARS - 1)) + '_');
        const w = g => shown(groups[g]).length * 6 + 8;
        const put = (g, x) => {
          if (g !== group) return text(x + 4, 33, shown(groups[g]));
          if (letter < 0) { box(x, 32, w(g), 13); cut(() => text(x + 4, 33, shown(groups[g]))); }
          else { text(x + 4, 33, shown(groups[g])); box(x + 2, 45, w(g) - 4, 1); }
        };
        const x = Math.floor((WIDTH - w(group)) / 2);
        put(group, x);
        for (let i = 1, l = x, r = x + w(group); i <= 5; i++) {
          const a = wrap(group - i, groups.length), b = wrap(group + i, groups.length);
          l -= w(a); put(a, l); put(b, r); r += w(b);
        }
        if (letter >= 0) {
          const s = letters(), x0 = Math.floor((WIDTH - s.length * 12) / 2);
          [...s].forEach((c, i) => {
            if (i === letter) { box(x0 + i * 12, 50, 12, 13); cut(() => text(x0 + i * 12 + 3, 51, c)); }
            else text(x0 + i * 12 + 3, 51, c);
          });
        }
      },
      turn(n) {
        if (letter < 0) group = wrap(group + n, groups.length);
        else letter = clamp(letter + n, 0, letters().length - 1);
        tell();
      },
      click() {
        const g = groups[group];
        if (letter >= 0) { value += letters()[letter]; letter = -1; }
        else if (g === 'Aa') caps = !caps;
        else if (g === 'space') value += ' ';
        else if (g === 'Done') { if (value.trim()) return done(value.trim()); return tell('Type something first'); }
        else letter = 0;
        tell();
      },
      back() {                           // letters, then delete, then leave
        if (letter >= 0) { letter = -1; return true; }
        if (value) { value = value.slice(0, -1); return true; }
        return false;
      },
      say: () => label + ' ' + (value || 'empty') + '. ' + (letter < 0 ? shown(groups[group]) : letters()[letter]),
      words: () => ({ left: 'Move left', right: 'Move right', click: letter < 0 && groups[group] === 'Done' ? 'Finish' : 'Choose', hold: letter >= 0 ? 'Back to groups' : value ? 'Delete a letter' : 'Back' })
    };
  }

  // ---- Apps ----
  function apps() {
    return list('Apps', () => [
      { text: 'Breakout', go: () => open(breakout()) },
      { text: 'Nearby', go: () => open(list('Nearby', () => [
        { text: 'Home', right: 'Wi-Fi' }, { text: 'Library', right: 'Wi-Fi' }, { text: 'Upstairs', right: 'Wi-Fi' }, { text: 'Headphones', right: 'BT' }, { text: 'Kitchen speaker', right: 'BT' }])) },
      { text: 'Drop', go: () => open(message('Drop', () => ['On your phone, open', address(), 'Code: 4821'])) }
    ], 'Back to the menu');
  }
  function breakout() {
    let paddle, ball, bricks, state, last = 0;
    function reset() {
      paddle = 52; ball = { x: 64, y: 57, vx: 34, vy: -42 }; state = 'ready';
      bricks = [];
      for (let r = 0; r < 3; r++) for (let c = 0; c < 8; c++) bricks.push({ x: c * 16 + 1, y: 2 + r * 6 });
    }
    function move(dt) {
      ball.x += ball.vx * dt; ball.y += ball.vy * dt;
      if (ball.x < 0 || ball.x > WIDTH - 3) { ball.x = clamp(ball.x, 0, WIDTH - 3); ball.vx *= -1; }
      if (ball.y < 0) { ball.y = 0; ball.vy *= -1; }
      const hit = bricks.findIndex(b => ball.x + 3 > b.x && ball.x < b.x + 14 && ball.y + 3 > b.y && ball.y < b.y + 4);
      if (hit >= 0) { bricks.splice(hit, 1); ball.vy *= -1; }
      if (ball.vy > 0 && ball.y + 3 >= 60 && ball.y < 62 && ball.x + 3 > paddle && ball.x < paddle + 24) {
        ball.y = 57; ball.vy *= -1; ball.vx = (ball.x + 1.5 - paddle - 12) * 5;
      }
      if (!bricks.length) { state = 'won'; tell(); } else if (ball.y > HEIGHT) { state = 'lost'; tell(); }
    }
    reset();
    const self = {
      start() {
        const frame = t => {
          if (power !== 'on' || top() !== self) return;
          const dt = Math.min(.04, (t - last) / 1000); last = t;
          if (state === 'play') { move(dt); draw(); }
          requestAnimationFrame(frame);
        };
        requestAnimationFrame(frame);
      },
      draw() {
        bricks.forEach(b => box(b.x, b.y, 14, 4));
        box(Math.round(paddle), 60, 24, 3);
        if (state === 'ready' || state === 'play') box(Math.round(ball.x), Math.round(ball.y), 3, 3);
        if (state !== 'play') middle(32, { ready: 'Click to start', won: 'You won!', lost: 'Click to try again' }[state]);
      },
      turn(n) { paddle = clamp(paddle + n * 8, 0, WIDTH - 24); if (state === 'ready') ball.x = paddle + 10; },
      click() { if (state === 'play') return; if (state !== 'ready') reset(); else state = 'play'; tell(); },
      say: () => 'Breakout: ' + { ready: 'click to start', play: 'playing', won: 'you won', lost: 'missed, click to try again' }[state],
      words: () => ({ left: 'Paddle left', right: 'Paddle right', click: state === 'play' ? 'Nothing here' : 'Start', hold: 'Back' })
    };
    return self;
  }

  // ---- power ----
  function boot() {                      // the real one stays dark for longer while Linux starts
    power = 'dark'; draw();
    setTimeout(() => { power = 'splash'; draw(); tell('Shuffy OS'); }, 500);
    setTimeout(() => {
      power = 'on'; volume = 30; playing = true;
      menu.at = menu.shown = 0; stack = [menu, music];
      draw(); tell();
    }, 2100);
  }
  function shutDown() {
    clearTimeout(clickTimer); clicks = 0;
    power = 'stopping'; draw(); tell('Powering off');
    setTimeout(() => { power = 'off'; draw(); tell('Switched off'); }, 1500);
  }

  // ---- the knob ----
  function turn(n) {
    angle += n * DETENT;
    if (power === 'on') top().turn(n);
    draw();
  }
  function act(gesture) {
    if (power !== 'on') return;
    const s = top();
    if (s[gesture]) { s[gesture](); draw(); }
  }
  function click() {
    if (power !== 'on') return;
    if (!top().multi) return act('click');
    clearTimeout(clickTimer);
    if (++clicks === 3) { clicks = 0; return act('triple'); }
    clickTimer = setTimeout(() => { const n = clicks; clicks = 0; act(n === 2 ? 'double' : 'click'); }, GAP_MS);
  }
  function down() {
    if (press) return;
    clearTimeout(clickTimer);
    press = { start: performance.now(), stage: 0, done: false, moved: false, tile: power === 'on' && top() === menu && menu.onPower() };
    press.timer = setInterval(holding, 50);
    knob.classList.add('down');
  }
  function holding() {
    if (press.done || press.moved) return;
    const held = performance.now() - press.start;
    if (power === 'off') { if (held >= ON_MS) { press.done = true; boot(); } return; }
    if (power !== 'on') { press.done = true; return; }
    if (press.stage === 0 && held >= BACK_MS) { press.stage = 1; clicks = 0; if (!press.tile) back(); }
    if (press.stage === 1 && held >= MENU_MS) {
      press.stage = 2;
      if (press.tile) { press.done = true; return shutDown(); }
      toMenu();
    }
    if (held >= OFF_MS) { press.done = true; return shutDown(); }
    if (press.tile || held >= WARN_MS) draw();
  }
  function up(cancelled) {
    if (!press) return;
    const p = press;
    clearInterval(p.timer); press = null; knob.classList.remove('down');
    if (!cancelled && !p.moved && !p.done && !p.stage) click();
    else { clicks = 0; draw(); }
  }

  let drag = null;
  function at(e) {
    const r = knob.getBoundingClientRect();
    return Math.atan2(e.clientY - r.top - r.height / 2, e.clientX - r.left - r.width / 2) * 180 / Math.PI;
  }
  knob.addEventListener('pointerdown', e => {
    if (e.button || press) return;
    knob.setPointerCapture(e.pointerId);
    drag = { last: 0, sum: 0, x: e.clientX, y: e.clientY };
    down();
  });
  knob.addEventListener('pointermove', e => {
    if (!drag || !press || press.done || press.stage) return;
    if (!press.moved) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
      press.moved = true; drag.last = at(e); return;
    }
    const a = at(e); let d = a - drag.last;
    if (d > 180) d -= 360; if (d < -180) d += 360;
    drag.last = a; drag.sum += d;
    const n = Math.trunc(drag.sum / DETENT);
    if (n) { drag.sum -= n * DETENT; turn(n); }
  });
  knob.addEventListener('pointerup', () => { if (drag) { drag = null; up(false); } });
  knob.addEventListener('pointercancel', () => { if (drag) { drag = null; up(true); } });
  knob.addEventListener('contextmenu', e => e.preventDefault());
  knob.addEventListener('keydown', e => {
    const n = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 5, PageDown: -5 }[e.key];
    if (n) { e.preventDefault(); turn(n); }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (!e.repeat) down(); }
  });
  knob.addEventListener('keyup', e => { if ((e.key === 'Enter' || e.key === ' ') && !drag) { e.preventDefault(); up(false); } });
  knob.addEventListener('blur', () => { if (!drag) up(true); });

  // ---- the buttons below ----
  const acts = {
    left: () => turn(-1), right: () => turn(1),
    click: () => act('click'), double: () => act('double'), triple: () => act('triple'),
    hold() {
      if (power === 'off') boot();
      else if (power === 'on') { if (top() === menu && menu.onPower()) shutDown(); else back(); }
    }
  };
  buttons.forEach(b => b.addEventListener('click', () => { if (b.getAttribute('aria-disabled') !== 'true') acts[b.dataset.do](); }));

  font.onload = boot;
  font.src = base + 'font.png';
})();
