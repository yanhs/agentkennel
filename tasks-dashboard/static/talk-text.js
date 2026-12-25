// An agent's text for the Chat page: a small, safe subset of Markdown. Everything is escaped
// first; only what is written here becomes a tag. Code blocks are folded away: this page is
// for people who do not want to read them.
'use strict';
const talkText = (() => {
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const link = (url, text) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>`;
  function inline(s) {
    const kept = [];
    const keep = html => '\u0000' + (kept.push(html) - 1) + '\u0000';
    s = esc(s.replace(/\u0000/g, ''))
      .replace(/`([^`\n]+)`/g, (_, c) => keep('<code>' + c + '</code>'))
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => keep(link(u, t)))
      .replace(/https?:\/\/[^\s<]+/g, u => {
        const tail = (u.match(/(?:&quot;|&#39;|&gt;|[.,;:!?)\]*»”])+$/) || [''])[0];
        const url = u.slice(0, u.length - tail.length);
        return keep(link(url, url)) + tail;
      })
      .replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
    for (let i = 0; i < 2; i++) s = s.replace(/\u0000(\d+)\u0000/g, (_, n) => kept[n]);
    return s;
  }
  const cells = l => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
  const isRule = l => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l) && l.includes('-');
  const ITEM = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/;

  function html(text) {
    const lines = String(text || '').split('\n'), out = [];
    let para = [], list = null;
    const flush = () => {
      if (para.length) out.push('<p>' + para.map(inline).join('<br>') + '</p>');
      if (list) out.push(`<${list.tag}${list.tag === 'ol' && list.start !== 1 ? ` start="${list.start}"` : ''}>`
        + list.items.map(x => '<li>' + x.map(inline).join('<br>') + '</li>').join('') + `</${list.tag}>`);
      para = []; list = null;
    };
    for (let i = 0; i < lines.length; i++) {
      const l = lines[i];
      const fence = l.match(/^\s*(```+|~~~+)/);
      if (fence) {
        flush();
        const code = [];
        for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) code.push(lines[i]);
        out.push('<details><summary>Technical part</summary><pre>' + esc(code.join('\n')) + '</pre></details>');
        continue;
      }
      if (l.includes('|') && i + 1 < lines.length && lines[i + 1].includes('|') && isRule(lines[i + 1])) {
        flush();
        const head = cells(l), rows = [];
        for (i += 2; i < lines.length && lines[i].includes('|') && lines[i].trim(); i++) rows.push(cells(lines[i]));
        i--;
        out.push('<div class="scroll" tabindex="0"><table><tr>' + head.map(c => '<th>' + inline(c) + '</th>').join('') + '</tr>'
          + rows.map(r => '<tr>' + r.map(c => '<td>' + inline(c) + '</td>').join('') + '</tr>').join('') + '</table></div>');
        continue;
      }
      const h = l.match(/^\s*#{1,6}\s+(.*)$/), it = l.match(ITEM);
      if (!l.trim() || /^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) {
        // a blank line between list items does not start a new list
        if (list && ITEM.test(lines[i + 1] || '')) continue;
        flush();
      } else if (h) { flush(); out.push('<h4>' + inline(h[1]) + '</h4>'); }
      else if (it) {
        const tag = it[1] ? 'ol' : 'ul';
        if (para.length || (list && list.tag !== tag)) flush();
        list = list || { tag, start: Number(it[1] || 1), items: [] };
        list.items.push([it[2]]);
      } else if (list && /^\s+/.test(l)) list.items[list.items.length - 1].push(l.trim());
      else { if (list) flush(); para.push(l); }
    }
    flush();
    return out.join('');
  }
  return { html, inline, esc };
})();
