// Shuffy OS on the page, worked by the one knob. The screens are those of software/shuffy (menu, lists,
// typing) and software/apps, pixel for pixel: change them together.
// Songs, networks and headphones are made up, and so is what Drop shows. Nothing typed here is stored or sent.
(function () {
  const WIDTH = 128, HEIGHT = 64, COLUMNS = 21, DETENT = 15, PIXEL = '#d6e8f0';
  const GAP_MS = 300, BACK_MS = 600, MENU_MS = 3000, OFF_MS = 10000, ON_MS = 2000, FIND_MS = 1200;
  const base = document.currentScript.src.replace(/[^/]*$/, '');   // font.png lies beside this file
  const $ = id => document.getElementById(id);
  const screen = $('screen'), knob = $('knob'), knobImg = knob.querySelector('img'), live = $('live');
  const ctx = screen.getContext('2d'), font = new Image();

  let power = 'dark';                    // dark, splash, on, stopping, off
  let view, press = null, clicks = 0, clickTimer = 0, ticker = 0, angle = 0, described = '', seen = true;
  const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
  const wrap = (n, size) => ((n % size) + size) % size;
  const near = n => { const f = Math.floor(n), d = n - f; return d < .5 || d === .5 && f % 2 === 0 ? f : f + 1; };   // rounds as Python does

  // ---- drawing ----
  // The letters are 6 apart, but the wide ones are 7: they begin in the last column of the letter before,
  // and only what is above and below them is left of it.
  const WIDE = '&ABDEFHJKLMNPRTUVWYbhkmnpuvwy', LOW = 'mnpruvwy';
  function text(x, y, s, size = 1) {
    for (let i = 0; i < s.length; i++) {
      const c = (s.charCodeAt(i) - 32) * 7, next = s[i + 1];
      if (c <= 0 || c >= 665) continue;
      const part = (col, wide, top, high) => ctx.drawImage(font, c + col, top, wide, high, x + (i * 6 + col - 1) * size, y + top * size, wide * size, high * size);
      if (!next || !WIDE.includes(next)) { part(i ? 0 : 1, i ? 7 : 6, 0, 11); continue; }
      part(i ? 0 : 1, i ? 6 : 5, 0, 11);
      if (LOW.includes(next)) part(6, 1, 0, 4);
      if (next !== 'p' && next !== 'y') part(6, 1, 9, 2);
    }
  }
  function box(x, y, w, h) {
    x = near(x); y = near(y); w = near(w); h = near(h);
    if (w > 0 && h > 0) { ctx.fillStyle = PIXEL; ctx.fillRect(x, y, w, h); }
  }
  function frame(x, y, w, h) { box(x, y, w, 1); box(x, y + h - 1, w, 1); box(x, y, 1, h); box(x + w - 1, y, 1, h); }
  function cut(x, y, s) { ctx.globalCompositeOperation = 'destination-out'; text(x, y, s); ctx.globalCompositeOperation = 'source-over'; }
  function inverted(x, y, s) { box(x, y, s.length * 6, 11); cut(x, y, s); }
  const right = (y, s) => text(WIDTH - s.length * 6, y, s);
  const middle = (y, s, size = 1) => text(Math.floor((WIDTH - s.length * 6 * size) / 2), y, s, size);
  const clip = (s, n = COLUMNS) => s.length <= n ? s : s.slice(0, n - 1) + '~';
  const row = (left, end) => clip(left, COLUMNS - end.length - 1).padEnd(COLUMNS - end.length) + end;
  const valued = (name, value) => row(name, clip(value, 20 - name.length));
  function heading(s) { text(0, 0, s); box(0, 11, WIDTH, 1); }
  function lines(s) {
    return s.split('\n').flatMap(part => {
      const out = [''];
      for (const word of part.split(' ')) {
        const longer = (out[out.length - 1] + ' ' + word).trim();
        if (longer.length <= COLUMNS) out[out.length - 1] = longer; else out.push(word);
      }
      return out;
    });
  }

  function draw() {
    paint(); describe();
    clearTimeout(ticker);
    if (power === 'on' && seen && view.every && view.every()) ticker = setTimeout(draw, view.every());
  }
  function paint() {
    ctx.clearRect(0, 0, WIDTH, HEIGHT);
    if (power === 'splash') middle(21, 'Shuffy OS', 2);
    else if (power === 'stopping') middle(26, 'Powering off');
    else if (power === 'on') view.draw();
  }
  function describe() {
    const off = { dark: 'starting', splash: 'starting', stopping: 'powering off', off: 'switched off' }[power];
    const words = off || view.say();
    if (words === described) return;
    described = words;
    knob.setAttribute('aria-valuenow', volume[output()]);
    knob.setAttribute('aria-valuetext', words);
  }
  function tell(s) { live.textContent = s || (power === 'on' ? view.say() : ''); }

  // ---- the ready-made screens: software/shuffy/sdk/ui.py ----
  function show(v) { view = v; draw(); tell(); }
  function list(title, rows, chosen, left, at = 0) {
    let first = 0;
    const move = n => { at = clamp(at + n, 0, rows.length - 1); first = Math.max(at - 4, Math.min(first, at)); };
    move(0);
    show({
      draw() {
        heading(title);
        rows.slice(first, first + 5).forEach((r, i) => {
          const y = 13 + i * 10;
          if (first + i === at) { box(0, y, WIDTH, 11); cut(2, y, r); } else text(2, y, r);
        });
      },
      turn: move, click() { chosen(at); }, back: left,
      say: () => title + ': ' + rows[at].replace(/ +/g, ' ').trim()
    });
  }
  function message(words, done) {
    const all = lines(words);
    let top = 0;
    show({
      draw() {
        all.slice(top, top + 5).forEach((l, i) => text(0, i * 10, l));
        if (top + 5 < all.length) text(110, 53, '...'); else inverted(114, 53, 'OK');
      },
      turn(n) { top = Math.max(0, Math.min(all.length - 5, top + n)); },
      click: done, back: done, say: () => all.join(' ') + ' Click for OK.'
    });
  }
  function confirm(question, answered) {
    const all = lines(question);
    let yes = false;
    show({
      draw() {
        all.slice(0, 4).forEach((l, i) => text(0, i * 10, l));
        (yes ? text : inverted)(30, 50, 'No'); (yes ? inverted : text)(80, 50, 'Yes');
      },
      turn(n) { yes = n > 0; }, click() { answered(yes); }, back() { answered(false); },
      say: () => all.join(' ') + ' ' + (yes ? 'Yes' : 'No')
    });
  }
  function busy(words, left, then) {
    const all = lines(words), since = performance.now();
    const v = {
      draw() {
        all.slice(0, 3).forEach((l, i) => middle(12 + i * 11, l));
        const step = Math.floor((performance.now() - since) / 250) % 10;
        box(34 + 10 * Math.min(step, 10 - step), 48, 10, 2);
        middle(53, 'hold: leave');
      },
      turn() {}, click() {}, back: left, every: () => 250, say: () => all.join(' ')
    };
    show(v);
    setTimeout(() => { if (power === 'on' && view === v) then(); }, FIND_MS);   // not if the visitor has left it
  }

  // typing: turn to a group, click, turn to the letter, click. software/shuffy/sdk/keyboard.py
  const LETTERS = ['abc', 'def', 'ghi', 'jkl', 'mno', 'pqrs', 'tuv', 'wxyz', '01234', '56789', 'space', 'ABC', '#+=', 'Done'];
  const SYMBOLS = ['.,-_@', '!?:;', '\'"`', '()[]{}', '<>/\\|', '#$%&', '*+=~^', 'abc', 'Done'];
  function typing(title, entered, value = '', limit = 63) {
    let groups = LETTERS, at = 0, inside = -1, capitals = 0;     // capitals: off, the next letter only, all
    const cased = c => capitals ? c.toUpperCase() : c;
    function add(c) {
      if (value.length >= limit) return;
      value += cased(c);
      if (capitals === 1 && /[a-z]/i.test(c)) capitals = 0;
    }
    show({
      draw() {
        const how = ['', 'Abc', 'ABC'][capitals], end = value.slice(-20);
        text(0, 0, title.slice(0, 20 - how.length)); right(0, how);
        text(0, 13, end); box(end.length * 6, 23, 5, 2);
        const wide = groups[at].length * 6, x = Math.floor((WIDTH - wide) / 2);
        box(x - 2, 29, wide + 4, 13); cut(x, 30, groups[at]);
        for (let r = x + wide + 8, i = at; r < WIDTH;) { i = wrap(i + 1, groups.length); text(r, 30, groups[i]); r += groups[i].length * 6 + 8; }
        for (let l = x - 8, i = at; l > 0; l -= 8) { i = wrap(i - 1, groups.length); l -= groups[i].length * 6; text(l, 30, groups[i]); }
        if (inside < 0) return middle(50, value ? 'hold: delete' : 'hold: leave');
        const x0 = Math.floor((WIDTH - groups[at].length * 18) / 2);
        [...groups[at]].forEach((c, i) => {
          if (i === inside) { box(x0 + i * 18 + 2, 46, 14, 17); cut(x0 + i * 18 + 6, 49, cased(c)); }
          else text(x0 + i * 18 + 6, 49, cased(c));
        });
      },
      turn(n) { if (inside < 0) at = wrap(at + n, groups.length); else inside = wrap(inside + n, groups[at].length); },
      click() {
        const g = groups[at];
        if (inside >= 0) { add(g[inside]); inside = -1; }
        else if (g === 'Done') entered(value);
        else if (g === 'space') add(' ');
        else if (g === 'ABC') capitals = (capitals + 1) % 3;
        else if (g === '#+=' || groups === SYMBOLS && g === 'abc') { groups = groups === LETTERS ? SYMBOLS : LETTERS; at = 0; }
        else inside = 0;
      },
      back() { if (inside >= 0) inside = -1; else if (value) value = value.slice(0, -1); else entered(null); },
      say: () => title + ': ' + (value || 'empty') + '. ' + (inside < 0 ? groups[at] : cased(groups[at][inside]))
    });
  }

  // ---- the menu: software/shuffy/core/menu.py ----
  const tiles = [
    { name: 'Music', open: () => library(), icon: '0 18 3f8 fff8 fff8 fff8 fff8 fe18 c018 c018 c018 c018 c018 c0f8 c1f8 7c3f8 fc3f8 1fc1f0 1fc0e0 f8000 70000 0 0 0' },
    { name: 'Apps', open: () => apps(), icon: '0 0 1fc3f8 3fe7fc 3fe7fc 3fe7fc 3fe7fc 3fe7fc 3fe7fc 3fe7fc 1fc3f8 0 0 1fc060 3fe060 3fe060 3fe060 3fe7fc 3fe7fc 3fe060 3fe060 1fc060 0 0' },
    { name: 'Settings', open: () => settings(), icon: '0 7e00 7e00 67e60 f7ef0 1ffff8 1ffff8 ffff0 7c3e0 f81f0 7f00fe 7f00fe 7f00fe 7f00fe f81f0 7c3e0 ffff0 1ffff8 1ffff8 f7ef0 67e60 7e00 7e00 0' },
    { name: 'Breakout', open: () => breakout(), icon: '0 0 0 3fbfbc 3fbfbc 3fbfbc 3fbfbc 0 3bfbf8 3bfbf8 3bfbf8 3bfbf8 0 0 700 700 700 0 0 0 3ff00 3ff00 0 0' },
    { name: 'Drop', open: () => drop(), icon: '0 0 7e00 7e00 7e00 7e00 7e00 7e00 7e00 7e00 7ffe0 3ffc0 1ff80 ff00 187e18 183c18 181818 180018 180018 180018 180018 1ffff8 1ffff8 0' },
    { name: 'Nearby', open: () => around(), icon: '0 0 3ffc0 ffff0 3fc3fc 7c003e f0000f e1ff87 87ffe1 fe7f0 1e0078 1c0038 8ff10 1ff80 3e7c0 18180 0 0 3c00 3c00 3c00 3c00 0 0' },
    { name: 'Power', icon: '0 3c00 3c00 3c00 3c00 13c80 33cc0 73ce0 f3cf0 e3c70 1e3c78 1c3c38 1c0038 1c0038 1c0038 1e0078 e0070 f00f0 7c3e0 3ffc0 1ff80 7e00 0 0' }
  ];
  tiles.forEach(t => { t.icon = t.icon.split(' ').map(r => parseInt(r, 16)); });
  function icon(x, y, t) {
    t.icon.forEach((bits, r) => { for (let c = 0; c < 24; c++) if (bits >> (23 - c) & 1) box(x + c, y + r, 1, 1); });
  }
  const menu = {
    at: 0, notice: '',
    draw() {
      const held = press && !press.moved && !press.done ? performance.now() - press.start : 0;
      if (held >= MENU_MS) { middle(12, 'Keep holding:'); return middle(28, 'off in ' + Math.max(1, Math.ceil((OFF_MS - held) / 1000)), 2); }
      tiles.forEach((t, i) => {
        const x = 48 + (i - this.at) * 40;
        if (Math.abs(i - this.at) > 2) return;
        icon(x + 4, 6, t); frame(x, 2, 32, 32);
        if (i === this.at) frame(x + 1, 3, 30, 30);
      });
      middle(38, tiles[this.at].name);
      if (press && press.armed) { frame(24, 52, 80, 8); box(24, 52, 80 * Math.min(1, held / MENU_MS), 8); }
      else if (this.notice) middle(52, this.notice);
    },
    turn(n) { this.notice = ''; this.at = clamp(this.at + n, 0, tiles.length - 1); },
    click() { this.notice = ''; const t = tiles[this.at]; if (t.open) t.open(); else this.notice = 'Hold 3 s to power off'; },
    back() { this.notice = ''; },
    onPower() { return this.at === tiles.length - 1; },
    say() { return 'Menu: ' + tiles[this.at].name + (this.notice && '. ' + this.notice); }
  };
  const toMenu = () => { menu.notice = ''; show(menu); };

  // ---- Music: software/apps/music ----
  const songs = [
    ['Drift', 'Blue Lamp', 194], ['Slow Rain', 'Tin Roof', 227], ['The Long Way Home', 'Night Bus', 251], ['Green Room', 'Low Tide', 178],
    ['Harbor Lights', 'Blue Lamp', 209], ['Second Cup of Coffee on the Porch', 'Tin Roof', 186], ['Last Stop', 'Night Bus', 233], ['Paper Boats', 'Low Tide', 162]
  ].map(([title, artist, length]) => ({ title, artist, length }));
  const byTitle = [...songs].sort((a, b) => a.title < b.title ? -1 : 1);
  const playlists = { 'Morning run': [0, 6, 3, 4], 'Slow evening': [1, 2, 5, 7] };
  const volume = { wired: 30, bluetooth: 20 };
  let headphones = '';                   // the pair that is connected
  let queue = [], at = 0, playing = false, ended = false, before = 0, since = 0;
  const output = () => headphones ? 'bluetooth' : 'wired';
  const setVolume = n => { volume[output()] = clamp(volume[output()] + n * 2, 0, 100); };
  const elapsed = () => before + (playing ? (performance.now() - since) / 1000 : 0);
  const pause = () => { before = elapsed(); playing = false; };
  function goTo(n) { before = 0; since = performance.now(); ended = n >= queue.length; playing = !ended; at = Math.min(n, queue.length - 1); }
  function catchUp() { while (playing && elapsed() >= queue[at].length) { const over = elapsed() - queue[at].length; goTo(at + 1); if (playing) since -= over * 1000; } }
  const clock = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  function shuffled(some) {
    const out = [...some];
    for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [out[i], out[j]] = [out[j], out[i]]; }
    return out;
  }

  function player(left) {
    show({
      multi: true,                       // waits to see whether another click follows
      draw() {
        catchUp();
        if (playing) { [2, 6, 8, 8, 6, 2].forEach((w, i) => box(0, 2 + i, w / 2, 1)); text(8, 0, 'playing'); }
        else text(0, 0, ended ? 'stopped' : 'paused');
        right(0, (headphones ? 'BT ' : '') + volume[output()] + '%');
        const song = queue[at], title = lines(song.title);
        text(0, 13, title[0]);
        if (title[1]) text(0, 24, title[1]);
        text(0, 37, clip(song.artist));
        const played = Math.min(elapsed(), song.length), now = clock(played), end = clock(song.length);
        const x = now.length * 6 + 4, wide = WIDTH - end.length * 6 - 4 - x;
        text(0, 52, now); right(52, end);
        frame(x, 55, wide, 5); box(x, 55, wide * played / song.length, 5);
      },
      every: () => playing ? 1000 : 0,
      turn: setVolume,
      click() { if (ended) goTo(0); else if (playing) pause(); else { since = performance.now(); playing = true; } },
      double() { if (!ended) goTo(at + 1); },
      triple() { goTo(ended ? at : Math.max(0, at - 1)); },
      back: left,
      say: () => 'Music: ' + (playing ? 'playing ' : ended ? 'stopped ' : 'paused ') + queue[at].title + ' by ' + queue[at].artist + ', volume ' + volume[output()] + '%'
    });
  }
  function play(some, n, left) { queue = some; goTo(n); player(left); }
  function library(start) {
    const rows = {
      'Shuffle all': () => play(shuffled(songs), 0, to('Shuffle all')),
      'Playlists': () => names('Playlists', Object.keys(playlists), n => playlists[n].map(i => songs[i])),
      'Artists': () => names('Artists', [...new Set(songs.map(s => s.artist))].sort(), n => byTitle.filter(s => s.artist === n)),
      'All songs': () => tracks('All songs', byTitle, to('All songs'))
    };
    const all = queue.length ? ['Now playing', ...Object.keys(rows)] : Object.keys(rows);
    rows['Now playing'] = () => player(to('Now playing'));
    list('Music', all, n => rows[all[n]](), toMenu, Math.max(0, all.indexOf(start)));
  }
  const to = name => () => library(name);
  function names(title, all, of, from = 0) {
    list(title, all, n => tracks(all[n], of(all[n]), () => names(title, all, of, n)), to(title), from);
  }
  function tracks(title, some, left, from = 0) {
    list(title, ['Shuffle', ...some.map(s => s.title)], n => {
      const back = () => tracks(title, some, left, n);
      if (n) play(some, n - 1, back); else play(shuffled(some), 0, back);
    }, left, from);
  }

  // ---- Settings: software/apps/settings ----
  const ROWS = ['Bluetooth', 'Wi-Fi', 'Volume', 'Start app', 'Device name', 'About'];
  const networks = [{ name: 'Home', bars: 4, locked: true }, { name: 'Cafe', bars: 3 }, { name: 'Library', bars: 2, locked: true }];
  const pairs = [{ name: 'Big Cans' }, { name: 'Pocket Buds' }];
  let network = '', wifiOn = true, device = 'shuffy', startApp = 'Music';
  const ENDS = '\nConnections to shuffy end, SSH too.';
  function settings(row = 0) {
    const values = [headphones || 'none', network || (wifiOn ? 'not connected' : 'off'), volume[output()] + '%', startApp, device];
    const pages = [bluetooth, () => wifiOn ? search() : wifiOff(), volumePage, starts, rename, about];
    list('Settings', ROWS.map((r, i) => values[i] ? valued(r, values[i]) : r), n => pages[n](), toMenu, row);
  }
  const settingsAt = n => () => settings(n);
  function volumePage() {
    const v = () => volume[output()];
    show({
      draw() {
        heading('Volume'); middle(14, v() + '%', 2);
        frame(4, 40, 120, 7); box(4, 40, 120 * v() / 100, 7);
        middle(52, headphones ? 'Bluetooth' : 'Wired headphones');
      },
      turn: setVolume, click: settingsAt(2), back: settingsAt(2), say: () => 'Volume ' + v() + '%'
    });
  }
  function starts() {
    const all = ['Menu', ...tiles.map(t => t.name).filter(n => n !== 'Settings' && n !== 'Power').sort()];
    list('Start app', all, n => { startApp = all[n]; settings(3); }, settingsAt(3), all.indexOf(startApp));
  }
  const host = s => (s.replace(/'/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') || 'shuffy') + '.local';
  function rename(start = device) {
    typing('Device name', s => {
      if (s === null) settings(4);
      else if (!s.trim()) message('A name needs at least one letter.', () => rename(''));
      else confirm('New address:\n' + host(s) + '\nSave?', yes => { if (yes) { device = s; settings(4); } else rename(s); });
    }, start, 20);
  }
  function about(row = 0) {
    const facts = [['Name', device], ['Address', host(device)], ['IP', network ? '192.168.1.23' : 'none'], ['Version', 'demo'], ['System', 'demo'], ['Storage', '12 GB free']];
    list('About', [...facts.map(f => valued(...f)), 'Check for updates'], n => {
      const back = () => about(n);
      if (facts[n]) message(facts[n].join(':\n'), back);
      else busy('Asking...', back, () => message('This is a demo. There is nothing to update.', back));
    }, settingsAt(5), row);
  }

  const search = () => busy('Searching...', settingsAt(1), wifi);
  const wifiOff = () => list('Wi-Fi', ['Turn Wi-Fi on'], () => { wifiOn = true; search(); }, settingsAt(1));
  function wifi(at = 0) {
    const rows = networks.map(n => row((n.name === network ? '*' : ' ') + n.name + (n.locked ? '' : ' (open)'), '|'.repeat(n.bars)));
    list('Wi-Fi', [...rows, 'Other network', 'Search again', 'Turn Wi-Fi off'], n => {
      if (n < rows.length) nearby(n);
      else if (n === rows.length) otherNetwork();
      else if (n === rows.length + 1) search();
      else confirm('Turn Wi-Fi off?' + ENDS, yes => { if (yes) { wifiOn = false; network = ''; wifiOff(); } else wifi(n); });
    }, settingsAt(1), at);
  }
  // one that is not in the list. None of these exist here, so there is never an answer
  function otherNetwork(name = '', password = '') {
    const back = () => wifi(networks.length);
    typing('Network name', s => {
      const n = networks.findIndex(o => o.name === s);
      if (!s) back();
      else if (n >= 0) nearby(n);
      else leave(() => askPassword(s, password, back, p => busy('Connecting to ' + s + '...', back, () => message('No answer.\nCheck the name.', () => otherNetwork(s, p))), true), back);
    }, name, 32);
  }
  const leave = (go, back) => network ? confirm('Leave ' + network + '?' + ENDS, yes => yes ? go() : back()) : go();
  function askPassword(name, start, back, join, canBeOpen) {
    typing('Password for ' + name, s => {
      if (s === null) back();
      else if (s.length < 8 && (s || !canBeOpen)) message('A Wi-Fi password has 8 to 63 characters.', () => askPassword(name, s, back, join, canBeOpen));
      else join(s);
    }, start);
  }
  function nearby(n) {
    const one = networks[n], back = () => wifi(n);
    const join = () => busy('Connecting to ' + one.name + '...', back, () => { network = one.name; one.known = true; message('Connected to ' + one.name + '.', back); });
    const connect = () => leave(() => one.locked && !one.known ? askPassword(one.name, '', back, join) : join(), back);
    const forget = () => confirm('Forget ' + one.name + '?' + (network === one.name ? ENDS : ''), yes => { if (yes) { one.known = false; if (network === one.name) network = ''; } back(); });
    if (network === one.name) list(one.name, ['Forget'], forget, back);
    else if (one.known) list(one.name, ['Connect', 'Forget'], k => k ? forget() : connect(), back);
    else connect();
  }

  function bluetooth(row = 0) {
    const known = pairs.filter(p => p.known);
    const connect = (p, left) => busy('Connecting to ' + p.name + '...', left, () => {
      headphones = p.name; p.known = true;
      message('Sound now comes from ' + p.name + '.', () => bluetooth(pairs.filter(q => q.known).indexOf(p)));
    });
    list('Bluetooth', [...known.map(p => (p.name === headphones ? '*' : ' ') + p.name), 'Find headphones'], n => {
      const back = () => bluetooth(n), p = known[n];
      if (!p) {
        const found = (at = 0) => list('Found', pairs.map(q => q.name), k => connect(pairs[k], back), back, at);
        return busy('Searching...', back, found);
      }
      const on = p.name === headphones;
      list(p.name, [on ? 'Disconnect' : 'Connect', 'Forget'], k => {
        if (k) confirm('Forget ' + p.name + '?', yes => { if (!yes) return back(); p.known = false; if (on) headphones = ''; bluetooth(); });
        else if (on) { headphones = ''; back(); } else connect(p, back);
      }, back);
    }, settingsAt(0), row);
  }

  // ---- Apps: software/apps/apps, with the app list of catalog/index.json ----
  const offers = [
    { name: 'Moonguard', summary: 'Swing your moon round the planet to stop falling rocks.' },
    { name: 'Timer', summary: 'Kitchen timer. Rings only while it is open, not after you leave.', wants: 'It wants to:\n- play sounds' }
  ];
  function apps(row = 0) {
    list('Apps', ['Get apps', 'Updates', 'Installed apps'], n => {
      const back = () => apps(n);
      if (n === 0) busy('One moment...', back, getApps);
      else if (n === 1) busy('Looking for updates...', back, () => message('Everything is up to date.', back));
      else message('No apps installed yet.', back);
    }, toMenu, row);
  }
  function getApps(at = 0) { list('Get apps', offers.map(o => ' ' + o.name), n => busy('One moment...', () => getApps(n), () => offer(n)), () => apps(0), at); }
  function offer(n, row = 0) {
    const { name, summary, wants } = offers[n], again = k => () => offer(n, k);
    const install = () => confirm('Install ' + name + '?', yes => yes ? message('This is a demo. A real shuffy would install it now.', again(0)) : offer(n));
    list(name, ['Install 1.0.0', 'About'], k => {
      if (k) message([name + ' 1.0.0', 'by CJBrandi', summary, '0.1 MB', wants || 'It wants nothing special.'].join('\n'), again(1));
      else if (wants) message(wants, install);
      else install();
    }, () => getApps(n), row);
  }

  // ---- Drop: software/apps/drop ----
  function drop() {
    const code = String(Math.floor(Math.random() * 1e6)).padStart(6, '0');
    show({
      draw() {
        if (!network) { heading('Drop'); middle(17, 'No Wi-Fi'); middle(33, 'Join one in Settings'); return middle(53, 'hold: back'); }
        text(0, 0, 'Open in a browser:'); text(0, 11, '192.168.1.23:8080'); box(0, 23, WIDTH, 1);
        middle(27, code, 2); middle(53, 'same Wi-Fi as shuffy');
      },
      turn() {}, click() {}, back: toMenu,
      say: () => 'Drop: ' + (network ? 'on a phone, open 192.168.1.23:8080 and enter ' + code : 'no Wi-Fi. Join one in Settings')
    });
  }

  // ---- Nearby: software/apps/nearby. It searches again and again, and always finds the same here ----
  function around() {
    const from = performance.now(), found = () => performance.now() - from >= FIND_MS;
    const PAUSE = 3000 + FIND_MS;
    let at = 0, open = null, opened = 0;
    show({
      draw() {
        if (!wifiOn) return ['Wi-Fi is off', '', 'Turn it on in', 'Settings'].forEach((l, i) => middle(10 + i * 11, l));
        if (!found()) return middle(26, 'Searching...');
        if (!open) {
          heading('Nearby');
          return networks.forEach((n, i) => {
            const y = 13 + i * 10, r = row((n.name === network ? '*' : ' ') + n.name, '|'.repeat(n.bars));
            if (i === at) { box(0, y, WIDTH, 11); cut(2, y, r); } else text(2, y, r);
          });
        }
        text(0, 0, open.name); text(0, 24, 'Signal: ' + ['weak', 'fair', 'good', 'very good'][open.bars - 1]);
        text(0, 35, open.name === network ? 'Connected' : open.locked ? 'Password' : 'Open');
        const times = Math.min(32, 1 + Math.floor((performance.now() - opened) / PAUSE));
        for (let i = 1; i <= times; i++) box(WIDTH - 4 * i, 63 - 4 * open.bars, 3, 4 * open.bars + 1);
      },
      every: () => !wifiOn ? 0 : found() ? open ? 1000 : 0 : 100,
      turn(n) { if (!open && found()) at = clamp(at + n, 0, networks.length - 1); },
      click() { if (!open && wifiOn && found()) { open = networks[at]; opened = performance.now(); } },
      back() { if (open) open = null; else toMenu(); },
      say: () => 'Nearby: ' + (!wifiOn ? 'Wi-Fi is off' : !found() ? 'searching' : (open || networks[at]).name + ', signal ' + (open || networks[at]).bars + ' of 4')
    });
  }

  // ---- Breakout: software/apps/breakout ----
  let best = 0;
  function breakout() {
    const TOP = 10, BRICKS_Y = 14, PADDLE = 24, PADDLE_Y = 60, BALL = 3;
    let state, lives, score, level, paddle, x, y, vx, vy, quiet, bricks, running = false, last = 0;
    const speed = () => Math.min(110, 48 + 8 * (level - 1));
    function start() { lives = 3; score = 0; level = 1; paddle = (WIDTH - PADDLE) / 2; next(); }
    function next() { bricks = new Set(); for (let r = 0; r < 4; r++) for (let c = 0; c < 8; c++) bricks.add(r * 8 + c); ready(); }
    function ready() { state = 'ready'; vx = vy = 0; rest(); }
    function rest() { x = paddle + (PADDLE - BALL) / 2; y = PADDLE_Y - BALL; }
    function aim(side) { const a = clamp(side, -1, 1) * Math.PI / 3; vx = speed() * Math.sin(a); vy = -speed() * Math.cos(a); }
    function hit() {
      for (const cx of [x, x + BALL - 1]) for (const cy of [y, y + BALL - 1]) {
        const c = Math.floor(cx / 16), r = Math.floor((cy - BRICKS_Y) / 5);
        if (c >= 0 && c < 8 && r >= 0 && bricks.delete(r * 8 + c)) { score += 10; return true; }
      }
      return false;
    }
    function step(dt) {
      x += vx * dt;
      if (x < 0 || x > WIDTH - BALL) { x = clamp(x, 0, WIDTH - BALL); vx = -vx; } else if (hit()) { x -= vx * dt; vx = -vx; }
      y += vy * dt;
      if (y < TOP) { y = TOP; vy = Math.abs(vy); } else if (hit()) { y -= vy * dt; vy = -vy; }
      if (!bricks.size) { level++; next(); }
      else if (vy > 0 && y >= PADDLE_Y - BALL && y < PADDLE_Y && x > paddle - BALL && x < paddle + PADDLE) {
        y = PADDLE_Y - BALL; aim((x + BALL / 2 - paddle - PADDLE / 2) / (PADDLE / 2)); quiet = 0;
      } else if (y >= HEIGHT) {
        if (--lives) ready(); else { state = 'over'; best = Math.max(best, score); }
      } else if (quiet > 12 && y > BRICKS_Y + 20) { vx = Math.sign(vx || 1) * speed() / 2; vy = speed() * Math.sqrt(.75); }
    }
    const self = {
      run() {                            // frames only while the ball moves and the screen is in view
        if (running || state !== 'playing') return;
        running = true; last = performance.now();
        const next = t => {
          if (!seen || state !== 'playing' || power !== 'on' || view !== self) { running = false; if (view === self) { draw(); tell(); } return; }
          if (t - last > 30) {           // 30 pictures a second, as on the real one
            const dt = Math.min(.25, (t - last) / 1000), steps = Math.max(1, Math.ceil(speed() * dt));
            last = t; quiet += dt;
            for (let i = 0; i < steps && state === 'playing'; i++) step(dt / steps);
            paint();
          }
          requestAnimationFrame(next);
        };
        requestAnimationFrame(next);
      },
      draw() {
        text(0, -2, String(score));
        for (let i = 0; i < lives; i++) box(WIDTH - 4 - i * 6, 3, BALL, BALL);
        box(0, TOP - 1, WIDTH, 1);
        bricks.forEach(b => { const r = b >> 3; (r % 2 ? frame : box)((b & 7) * 16, BRICKS_Y + r * 5, 15, 4); });
        box(paddle, PADDLE_Y, PADDLE, 3);
        if (state === 'over') { text(37, 38, 'Game over'); return text(34, 48, 'Best ' + best); }
        box(x, y, BALL, BALL);
        if (state === 'ready') text(40, 40, 'Level ' + level);
      },
      turn(n) { paddle = clamp(paddle + n * 4, 0, WIDTH - PADDLE); if (state === 'ready') rest(); },
      click() { if (state === 'ready') { state = 'playing'; quiet = 0; aim(Math.random() < .5 ? -.35 : .35); self.run(); } else if (state === 'over') start(); },
      back: toMenu,
      say: () => 'Breakout: ' + { ready: 'level ' + level + ', click to start', playing: 'playing', over: 'game over, click for a new game' }[state]
    };
    start();
    show(self);
  }

  // ---- power ----
  function boot(first) {                 // the real one stays dark for longer while Linux starts
    power = 'dark'; draw();
    setTimeout(() => { power = 'splash'; draw(); tell('Shuffy OS'); }, 500);
    setTimeout(() => {
      power = 'on'; menu.at = 0; volume.wired = 30; volume.bluetooth = 20;
      if (first) play([...songs], 0, to('Now playing'));      // the page opens in the middle of a song
      else { const t = tiles.find(t => t.name === startApp); if (t) t.open(); else toMenu(); }
    }, 2000);
  }
  function shutDown() {
    clearTimeout(clickTimer); clicks = 0;
    power = 'stopping'; pause(); draw(); tell('Powering off');
    setTimeout(() => { power = 'off'; draw(); tell('Switched off'); }, 1500);
  }

  // ---- the knob: software/shuffy/core/controls.py ----
  function act(gesture, n) {
    if (power !== 'on') return;
    const before = view;
    view[gesture](n);
    draw();
    if (view === before) tell();
  }
  function turn(n) {
    angle += n * DETENT;
    knobImg.style.transform = 'rotate(' + angle + 'deg)';
    act('turn', n);
  }
  function click() {
    if (power !== 'on') return;
    if (!view.multi) return act('click');
    clearTimeout(clickTimer);
    if (++clicks === 3) { clicks = 0; return act('triple'); }
    clickTimer = setTimeout(() => { const n = clicks; clicks = 0; act(n === 2 ? 'double' : 'click'); }, GAP_MS);
  }
  function down() {
    if (press) return;
    clearTimeout(clickTimer);
    press = { start: performance.now(), stage: 0, done: false, moved: false, armed: false };
    press.timer = setInterval(holding, 50);
    knob.classList.add('down');
  }
  function holding() {
    if (press.done || press.moved) return;
    const held = performance.now() - press.start;
    if (power === 'off') { if (held >= ON_MS) { press.done = true; boot(); } return; }
    if (power !== 'on') { press.done = true; return; }
    if (press.stage === 0 && held >= BACK_MS) { press.stage = 1; clicks = 0; press.armed = view === menu && menu.onPower(); act('back'); }
    if (press.stage === 1 && held >= MENU_MS) {
      press.stage = 2;
      if (press.armed) { press.done = true; return shutDown(); }
      if (view !== menu) toMenu();
    }
    if (held >= OFF_MS) { press.done = true; return shutDown(); }
    if (view === menu) draw();
  }
  function up(cancelled) {
    if (!press) return;
    const p = press;
    clearInterval(p.timer); press = null; knob.classList.remove('down');
    if (!cancelled && !p.moved && !p.done && !p.stage) click();
    else { clicks = 0; draw(); }
  }

  let drag = null;
  function bearing(e) {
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
      press.moved = true; drag.last = bearing(e); return;
    }
    const a = bearing(e); let d = a - drag.last;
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

  new IntersectionObserver(e => {
    seen = e[e.length - 1].isIntersecting;
    if (seen && power === 'on') { draw(); if (view.run) view.run(); }
  }).observe(screen);

  font.onload = () => { ctx.imageSmoothingEnabled = false; boot(true); };
  font.src = base + 'font.png';
})();
