// The Chat page: one conversation with the manager agent (talk.py). It asks for chat/data every
// few seconds while it is on screen; a row is rebuilt only when it changed, so a half-written
// answer, an unfolded text and the place on the page survive an update.
(() => {
'use strict';
const $ = id => document.getElementById(id);
const { html, inline, esc } = talkText;
const feed = $('feed'), pick = $('pick'), write = $('write'), box = $('text'), sendBtn = $('send');
const EVERY = 3000, DEFAULTS = { decision: ['Yes', 'No'], errand: ['Done'] };
const rows = new Map();            // id -> { el, sig }
const drafts = new Map();          // question id -> what is typed in its field
const answering = new Map();       // question id -> the answer on its way
const notes = new Map();           // question id -> why the last answer was not taken
const unfolded = new Set();
let going = [];                    // my messages the terminal has not recorded yet
let asked = null, tag = '', last = null, choosing = false, failed = 0, timer = null, busySend = false, seq = 0;

const day = new Intl.DateTimeFormat('en-US', { weekday: 'long', month: 'long', day: 'numeric' });
const clock = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit' });
const when = t => { try { return clock.format(t * 1000); } catch (_) { return ''; } };
function dayName(t) {
  const d = new Date(t * 1000), n = new Date(), y = new Date(n - 864e5);
  return d.toDateString() === n.toDateString() ? 'Today' : d.toDateString() === y.toDateString() ? 'Yesterday' : day.format(d);
}
const norm = s => String(s || '').replace(/\s+/g, ' ').trim();

async function post(url, body) {
  const r = await fetch(url, { method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  let d = {};
  try { d = await r.json(); } catch (_) {}
  if (r.redirected && !d.ok) throw new Error('you are signed out: reload the page');
  if (!r.ok) throw new Error(d.error || 'the server did not answer');
  return d;
}

// ---- the conversation ------------------------------------------------------------------
const nearEnd = () => feed.scrollHeight - feed.scrollTop - feed.clientHeight < 120;
const toEnd = () => { feed.scrollTop = feed.scrollHeight; $('down').hidden = true; };

function askHtml(x) {
  const q = x.ask, open = q.status !== 'answered', mine = answering.get(q.id);
  const who = x.own ? '' : String(q.label || '').replace(/ · [0-9a-z]+$/, '');
  let s = `<p class="label">${open ? (q.kind === 'errand' ? 'Something for you to do' : 'Waiting for your answer') : 'Question'}`
    + `${who ? ' · ' + esc(who) : ''}</p><div class="words">${inline(q.text)}</div>`;
  if (!open) return s + `<p class="done"><b>Your answer:</b> ${esc(q.answer)}</p>`;
  if (mine || q.status === 'sending') return s + `<p class="done busy">Sending “${esc(mine || q.answer)}”…</p>`;
  if (q.status === 'undelivered') s += `<p class="why">“${esc(q.answer)}” did not reach the agent: ${esc(q.error)}</p>`
    + `<div class="opts"><button type="button" class="opt" data-answer="${esc(q.answer)}">Send it again</button></div>`;
  else s += '<div class="opts">' + (q.options && q.options.length ? q.options : DEFAULTS[q.kind] || [])
    .map(o => `<button type="button" class="opt" data-answer="${esc(o)}">${esc(o)}</button>`).join('') + '</div>';
  s += `<form class="own"><input maxlength="1000" placeholder="Or in your own words" aria-label="Your answer" value="${esc(drafts.get(q.id) || '')}">`
    + '<button type="submit">Send</button></form>';
  return notes.has(q.id) ? s + `<p class="why" role="alert">${esc(notes.get(q.id))}</p>` : s;
}

function rowOf(x) {
  const el = document.createElement('div');
  el.dataset.id = x.id;
  if (x.k === 'day') { el.className = 'day'; el.textContent = x.text; return el; }
  el.className = 'msg ' + (x.k === 'me' ? 'me' : x.k === 'ask' ? 'ask' + (x.ask.status !== 'answered' ? ' open' : '') : 'them')
    + (x.going ? ' going' : '') + (x.notice ? ' notice' : '');
  const b = document.createElement('div');
  b.className = 'bubble';
  if (x.k === 'me' && x.parts) for (const p of x.parts) {       // what they pasted: a quote
    const q = document.createElement(p.quote ? 'blockquote' : 'div');
    q.textContent = p.text;
    b.append(q);
  } else if (x.k === 'me') b.textContent = x.text; else b.innerHTML = x.k === 'ask' ? askHtml(x)
    : (x.notice ? '<p class="label">Notice · no answer needed</p>' : '') + html(x.text);
  const m = document.createElement('div');
  m.className = 'meta';
  m.textContent = x.going ? 'Sending…' : when(x.t);
  el.append(b, m);
  return el;
}

function fold(el, id) {                    // a very long answer opens on a tap
  const b = el.querySelector('.bubble');
  if (!el.classList.contains('them') || unfolded.has(id) || b.scrollHeight < 520) return;
  const inner = document.createElement('div');
  inner.className = 'long';
  inner.append(...b.childNodes);
  const more = document.createElement('button');
  more.type = 'button'; more.className = 'more'; more.textContent = 'Show all';
  more.onclick = () => { unfolded.add(id); inner.classList.remove('long'); more.remove(); };
  b.append(inner, more);
}

function draw() {
  const d = last, stay = nearEnd(), before = rows.size, items = [];
  going = going.filter(g => !d.items.some(x => x.k === 'me' && norm(x.text) === norm(g.text) && x.t > g.t - 5));
  let prev = '';
  for (const x of [...d.items, ...going]) {
    const name = dayName(x.t);
    if (name !== prev) items.push({ id: 'day-' + name, k: 'day', text: name });
    prev = name;
    items.push(x);
  }
  const keep = new Set(items.map(x => x.id));
  for (const [id, r] of rows) if (!keep.has(id)) { r.el.remove(); rows.delete(id); }
  let at = null, fresh = false;
  for (const x of items) {
    const sig = JSON.stringify([x, x.k === 'ask' && [answering.get(x.id), notes.get(x.id)]]);
    let r = rows.get(x.id);
    if (!r || r.sig !== sig) {
      const el = rowOf(x), focus = r && r.el.contains(document.activeElement) && document.activeElement.tagName === 'INPUT';
      if (r) r.el.replaceWith(el); else fresh = true;
      rows.set(x.id, r = { el, sig });
      if (!el.isConnected) feed.insertBefore(el, at ? at.nextSibling : feed.firstChild);
      if (x !== items[items.length - 1]) fold(el, x.id);      // the newest one is read now
      if (focus) { const i = el.querySelector('input'); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }
    }
    const want = at ? at.nextSibling : feed.firstChild;
    if (r.el !== want) feed.insertBefore(r.el, want);
    at = r.el;
  }
  extras(d, items.length);
  if (stay || !before) toEnd(); else if (fresh) $('down').hidden = false;
}

function extras(d, n) {                    // "working…" and the empty conversation, after the rows
  let busy = $('busy'), empty = $('empty');
  if (d.working) {
    if (!busy) { busy = document.createElement('div'); busy.id = 'busy'; busy.className = 'busy'; busy.innerHTML = '<i></i><i></i><i></i>Working on it'; }
    feed.append(busy);
  } else if (busy) busy.remove();
  if (empty) empty.remove();
  if (n) return;
  empty = document.createElement('div');
  empty.id = 'empty'; empty.className = 'empty';
  empty.innerHTML = 'Write what you need in your own words. This agent does it, or gives it to the others.<br>'
    + '<button type="button" class="ghost">Explain the job to it first</button>';
  empty.querySelector('button').onclick = e => explain(e.currentTarget);
  feed.append(empty);
}

async function explain(btn) {
  btn.disabled = true; btn.textContent = 'Explaining…';
  try { await post('chat/explain', {}); } catch (e) { fail(e.message); btn.disabled = false; btn.textContent = 'Try again'; }
  load();
}

// ---- who I talk to -----------------------------------------------------------------------
async function choose() {
  choosing = true;
  let d = last;
  if (!d.terminals) {
    try { d = await (await fetch('/api/library', { credentials: 'same-origin' })).json(); } catch (_) { d = {}; }
    d = { suggested: '', terminals: (d.sessions || []).map(s => ({ id: s.id, name: s.name })) };
  }
  const now = last.manager && last.manager.id;
  const list = [...d.terminals].sort((a, b) => (b.id === d.suggested) - (a.id === d.suggested));
  pick.innerHTML = '<h1>Who do you want to talk to?</h1><p>Pick one agent. You write to it here in plain words, '
    + 'and it can run the others for you.</p>' + (list.length ? '<ul>' + list.map(t =>
      `<li class="${t.id === d.suggested || t.id === now ? 'best' : ''}"><button type="button" data-id="${esc(t.id)}">${esc(t.name)}`
      + (t.id === now ? '<span>now</span>' : t.id === d.suggested ? '<span>suggested</span>' : '') + '</button></li>').join('') + '</ul>'
      : '<p>There are no terminals yet. Make one with ＋ New in the dashboard.</p>')
    + '<p id="pickFail" class="why" role="alert"></p>';
  show();
}
pick.addEventListener('click', async e => {
  const b = e.target.closest('button[data-id]');
  if (!b) return;
  b.disabled = true;
  try {
    await post('chat/manager', { id: b.dataset.id });
    choosing = false; tag = ''; going = [];
    for (const r of rows.values()) r.el.remove();
    rows.clear();
    await load();
    show();
  } catch (err) { b.disabled = false; $('pickFail').textContent = err.message; }
});
$('change').onclick = () => { if (choosing) { choosing = false; show(); toEnd(); } else choose(); };

function show() {
  const on = !!(last && last.manager) && !choosing;
  feed.hidden = write.hidden = !on;
  pick.hidden = on || !last;
  $('change').hidden = !(last && last.manager);
  $('change').textContent = choosing ? 'Cancel' : 'Change';
  $('name').textContent = last && last.manager ? last.manager.name : 'Chat';
  if (!on) $('down').hidden = true;
  state();
}
function state() {
  const n = last && last.open;
  $('state').disabled = !(n && last.manager && !choosing && failed <= 1);
  $('state').textContent = failed > 1 ? 'No connection, trying again' : !last || choosing || !last.manager ? ''
    : n ? (n === 1 ? '1 question waits for you' : n + ' questions wait for you') : last.working ? 'Working' : '';
}

$('state').onclick = () => {                // to the oldest question that waits; again: to the next one
  const open = [...feed.querySelectorAll('.ask.open')];
  if (!open.length) return;
  const at = open.findIndex(e => e.dataset.id === asked);
  const next = open[(at + 1) % open.length];
  asked = next.dataset.id;
  next.scrollIntoView({ block: 'start' });
};

// ---- writing -----------------------------------------------------------------------------
const DRAFT = 'agentkennel-chat-draft';
function grow() { box.style.height = 'auto'; box.style.height = box.scrollHeight + 2 + 'px'; sendBtn.disabled = busySend || !box.value.trim(); }
function fail(text) { $('fail').textContent = text || ''; $('fail').hidden = !text; }
box.addEventListener('input', () => { grow(); try { localStorage.setItem(DRAFT, box.value); } catch (_) {} });
box.addEventListener('keydown', e => {      // Enter sends with a real keyboard; on a phone it is a new line
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(pointer: fine)').matches) { e.preventDefault(); write.requestSubmit(); }
});
write.addEventListener('submit', async e => {
  e.preventDefault();
  const text = box.value.trim();
  if (!text || busySend) return;
  const g = { id: 'going-' + (++seq), k: 'me', t: Date.now() / 1000, text, going: true };
  busySend = true; fail(''); going.push(g); box.value = ''; grow(); draw(); toEnd();
  try {
    await post('chat/send', { text });
    g.going = false;
    try { localStorage.removeItem(DRAFT); } catch (_) {}
  } catch (err) {
    going = going.filter(x => x !== g);
    box.value = box.value.trim() ? text + '\n' + box.value : text;
    fail('Not sent: ' + err.message);
  }
  busySend = false; grow(); draw(); load();
});

async function answer(id, text) {
  text = text.trim();
  if (!text || answering.has(id)) return;
  answering.set(id, text); notes.delete(id); draw();
  try { await post('asks/' + id + '/answer', { answer: text }); drafts.delete(id); }
  catch (e) { notes.set(id, 'Not sent: ' + e.message); drafts.set(id, text); }
  tag = '';
  await load();
  answering.delete(id);
  if (last && last.items) draw();
}
feed.addEventListener('click', e => {
  const b = e.target.closest('.opt');
  if (b) answer(b.closest('.msg').dataset.id, b.dataset.answer);
});
feed.addEventListener('submit', e => {
  e.preventDefault();
  answer(e.target.closest('.msg').dataset.id, e.target.querySelector('input').value);
});
feed.addEventListener('input', e => { drafts.set(e.target.closest('.msg').dataset.id, e.target.value); });
feed.addEventListener('scroll', () => { if (nearEnd()) $('down').hidden = true; });
$('down').onclick = toEnd;

// ---- live ----------------------------------------------------------------------------------
async function load() {
  clearTimeout(timer);
  try {
    const r = await fetch('chat/data?have=' + tag, { credentials: 'same-origin', cache: 'no-store' });
    if (r.redirected) { location.reload(); return; }          // signed out: the login page
    if (!r.ok) throw new Error();
    const d = await r.json();
    failed = 0;
    if (!d.same) {
      const first = !last, had = last && last.manager && last.manager.id;
      last = d; tag = d.tag;
      if (!d.manager) { if (first || had) await choose(); }
      else { if (first) show(); draw(); }
    }
  } catch (_) { failed++; }
  state();
  if (last && last.manager && !choosing) $('name').textContent = last.manager.name;
  clearTimeout(timer);
  if (!document.hidden) timer = setTimeout(load, failed ? 8000 : EVERY);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });

let framed; try { framed = window.top !== window.self; } catch (_) { framed = true; }
$('back').hidden = framed;
try { box.value = localStorage.getItem(DRAFT) || ''; } catch (_) {}
grow();
load().then(grow);
})();
