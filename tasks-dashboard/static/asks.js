// The board's "For you" section: agents' questions to the owner, answered right here
// (owner 21.12.2026). Data: state.json's "asks" (server.py folds asks.json in; the live
// channel's stamp moves with it). The page's script calls boardAsks.update(list) on every
// new state. An answer is POSTed to asks/<id>/answer and typed into the asking terminal.
// Cards are keyed: a card is rebuilt only when its own question changes, and what the owner
// is typing is kept in `drafts`, so a live update never eats his half-written answer.
(() => {
'use strict';
const KIND = { decision: 'Decision', errand: 'Errand' };
const DEFAULTS = { decision: ['Yes', 'No'], errand: ['Done'] };
const WAITING = new Set(['open', 'sending', 'undelivered']);
const RECENT_MS = 3600 * 1000;      // a just-answered question keeps the section on screen
const cards = new Map();            // id -> { el, sig }
const drafts = new Map();           // id -> text in its field
const sending = new Map();          // id -> answer on its way (before the server says so)
const notes = new Map();            // id -> why the last answer was not taken
let last = [], sec, pill, list, hist, histList, histSig = '';

const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ms = iso => { const t = iso ? Date.parse(iso) : NaN; return isNaN(t) ? null : t; };
const EXACT = new Intl.DateTimeFormat('en-US', { weekday: 'short', month: 'short', day: 'numeric',
  hour: '2-digit', minute: '2-digit', hour12: false, timeZoneName: 'short' });
function rel(t) {
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 45) return 'just now';
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + 'm ago';
  if (s < 86400) return Math.floor(s / 3600) + 'h ago';
  return Math.floor(s / 86400) + 'd ago';
}
function tm(iso, prefix) {
  const t = ms(iso);
  if (t == null) return '';
  return `<time data-ts="${t}" datetime="${esc(iso)}" title="${esc(prefix + ' ' + EXACT.format(t))}">${rel(t)}</time>`;
}
const SESS_RE = /^[0-9a-f]{8}$/;
function who(q) {
  const label = esc(q.label || q.aid);
  return SESS_RE.test(q.aid || '')
    ? `<a class="ask-who sess-link" href="/?open=${q.aid}" data-sess="${q.aid}" title="Open this terminal">${label}</a>`
    : `<span class="ask-who">${label}</span>`;
}
const ICON = '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="6.3" fill="currentColor"/><path d="M7 3.6v4.2" stroke="var(--surface)" stroke-width="1.7" stroke-linecap="round"/><circle cx="7" cy="10.2" r="1" fill="var(--surface)"/></svg>';

function shell() {
  if (sec) return true;
  sec = document.getElementById('asks');
  pill = document.getElementById('asks-pill');
  if (!sec) return false;
  sec.innerHTML = `<div class="asks-head"><span class="asks-ic">${ICON}</span>
      <h2 class="group-title" id="asks-title">For you</h2><span class="group-count">0</span>
      <span class="group-hint">questions from agents; your answer goes to the terminal that asked</span></div>
    <ol class="ask-list"></ol>
    <details class="ask-history"><summary>Answered <span class="n">0</span></summary><ol class="ask-done"></ol></details>`;
  list = sec.querySelector('.ask-list');
  hist = sec.querySelector('.ask-history');
  histList = sec.querySelector('.ask-done');
  sec.addEventListener('click', onClick);
  sec.addEventListener('submit', onSubmit);
  sec.addEventListener('input', e => {
    const f = e.target.closest('.ask-input');
    if (f) drafts.set(f.closest('.ask').dataset.id, f.value);
  });
  if (pill) pill.addEventListener('click', e => {
    e.preventDefault();
    sec.scrollIntoView({ block: 'start', behavior: 'smooth' });
  });
  return true;
}

function statusOf(q) { return sending.has(q.id) && q.status !== 'answered' ? 'sending' : q.status; }

function body(q) {
  const st = statusOf(q);
  const note = notes.get(q.id) ? `<p class="ask-note">${esc(notes.get(q.id))}</p>` : '';
  if (st === 'sending') {
    return `<p class="ask-state">Sending to the terminal: <q>${esc(sending.get(q.id) || q.answer)}</q></p>`;
  }
  if (st === 'undelivered') {
    return `<div class="ask-fail"><p class="ask-why"><b>Not delivered.</b> ${esc(q.error)}</p>
      <p class="ask-kept">Your answer: <q>${esc(q.answer)}</q></p>
      <button type="button" class="ask-retry">Retry</button></div>${note}`;
  }
  const opts = (q.options && q.options.length ? q.options : DEFAULTS[q.kind] || DEFAULTS.decision)
    .map(o => `<button type="button" class="ask-opt" data-v="${esc(o)}">${esc(o)}</button>`).join('');
  return `<form class="ask-form"><div class="ask-opts">${opts}</div>
    <div class="ask-reply"><input class="ask-input" type="text" maxlength="1000" autocomplete="off"
      placeholder="Or answer in your own words" aria-label="Your answer to ${esc(q.id)}">
    <button type="submit" class="ask-send">Send</button></div></form>${note}`;
}

function cardHTML(q) {
  const task = q.task ? `<span class="ask-task mono" title="Task">${esc(q.task)}</span>` : '';
  return `<div class="ask-meta"><span class="ask-kind">${KIND[q.kind] || 'Question'}</span>${who(q)}
      ${tm(q.created, 'Asked')}${task}<span class="ask-id mono">${esc(q.id)}</span></div>
    <p class="ask-text">${esc(q.text)}</p>${body(q)}`;
}

function sigOf(q) {
  return [statusOf(q), q.answer, q.error, q.text, q.label, q.task, (q.options || []).join('|'),
    sending.get(q.id) || '', notes.get(q.id) || ''].join('\u0001');
}

function cardEl(q) {
  const sig = sigOf(q);
  let c = cards.get(q.id);
  if (c && c.sig === sig) return c.el;
  const el = c ? c.el : document.createElement('li');
  const had = document.activeElement && el.contains(document.activeElement)
    && document.activeElement.classList.contains('ask-input');
  el.className = 'ask';
  el.dataset.id = q.id;
  el.dataset.kind = q.kind;
  el.dataset.status = statusOf(q);
  el.innerHTML = cardHTML(q);
  const f = el.querySelector('.ask-input');
  if (f) { f.value = drafts.get(q.id) || ''; if (had) f.focus(); }
  cards.set(q.id, { el, sig });
  return el;
}

function pastHTML(q) {
  return `<li class="ask ask-past" data-id="${esc(q.id)}"><div class="ask-meta">${who(q)}
      ${tm(q.answered_at, 'Answered')}<span class="ask-via">${q.via === 'telegram' ? 'in Telegram' : 'on the board'}</span>
      <span class="ask-id mono">${esc(q.id)}</span></div>
    <p class="ask-text">${esc(q.text)}</p><p class="ask-answer"><b>Answer</b> ${esc(q.answer)}</p></li>`;
}

function update(asks) {
  if (!Array.isArray(asks)) asks = [];
  last = asks;
  if (!shell()) return;
  const waiting = asks.filter(q => WAITING.has(q.status));
  const done = asks.filter(q => q.status === 'answered');
  const recent = done.some(q => Date.now() - (ms(q.answered_at) || 0) < RECENT_MS);
  sec.hidden = !(waiting.length || recent);
  sec.querySelector('.group-count').textContent = waiting.length;
  if (pill) {
    pill.hidden = !waiting.length;
    pill.querySelector('b').textContent = waiting.length;
    pill.title = waiting.length + (waiting.length === 1 ? ' question waits' : ' questions wait') + ' for your answer';
  }
  const keep = new Set();
  waiting.forEach((q, i) => {
    const el = cardEl(q);
    keep.add(q.id);
    if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null);
  });
  for (const [id, c] of cards) if (!keep.has(id)) { c.el.remove(); cards.delete(id); }
  const hs = done.map(q => q.id + q.answered_at + q.answer).join('|');
  if (hs !== histSig) { histSig = hs; histList.innerHTML = done.map(pastHTML).join(''); }
  hist.hidden = !done.length;
  hist.querySelector('.n').textContent = done.length;
}

function send(id, answer) {
  answer = String(answer || '').trim();
  if (!answer || sending.has(id)) return;
  notes.delete(id);
  sending.set(id, answer);
  update(last);
  fetch('asks/' + encodeURIComponent(id) + '/answer', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ answer }),
  }).then(r => r.json().catch(() => ({})).then(j => {
    if (r.ok || r.status === 502) { drafts.delete(id); return; }       // 502: undelivered, shown with Retry
    notes.set(id, r.status === 409 ? 'This question was already ' + String(j.error || 'answered').replace(/^already /, '') + '.'
      : r.status === 403 ? 'The board refused the answer (open the board from its own address).'
      : (j.error || 'The board did not take the answer') + '.');
  })).catch(() => notes.set(id, 'The board did not answer; try again.'))
    .finally(() => {
      sending.delete(id);
      update(last);
      const b = window.__board;
      if (b && b.load) b.load();
    });
}

function onClick(e) {
  const card = e.target.closest('.ask');
  if (!card) return;
  const id = card.dataset.id;
  const opt = e.target.closest('.ask-opt');
  if (opt) {
    const extra = (drafts.get(id) || '').trim();
    send(id, opt.dataset.v + (extra ? ' - ' + extra : ''));
    return;
  }
  if (e.target.closest('.ask-retry')) {
    const q = last.find(x => x.id === id);
    if (q) send(id, q.answer);
  }
}

function onSubmit(e) {
  const form = e.target.closest('.ask-form');
  if (!form) return;
  e.preventDefault();
  const id = form.closest('.ask').dataset.id;
  send(id, form.querySelector('.ask-input').value);
}

window.boardAsks = { update };
})();
