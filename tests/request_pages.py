"""The two staged pages of make_request.py: the agent's terminal and the web page it makes.
Everything on them is invented; 203.0.113.0/24 is an address range kept for documentation."""
from __future__ import annotations

REQUEST = "Make a web page for my bakery, with our menu and opening hours"
# The form an ordinary install really gives: the agent runs the site's server as a service (hooks/claude_md.py,
# SERVICES_MD), Caddy serves only the panel, so the page is the server's address and a port. Not the
# <ip>.sslip.io name: the panel's Strict-Transport-Security makes a browser refuse plain http on it.
# https://<site>-<guest>.<domain> exists for guests only (guests/sitegate).
LINK = "http://203.0.113.7:8080"

# The terminal takes what the panel really sends: keys typed into it, or the phone text field's
# term.input(text). It echoes them in Claude Code's input box; Enter moves them into the conversation.
TERMINAL = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Bakery website</title>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
<style>
html,body{margin:0;height:100%;background:#1b1d23;color:#e2e5ea;overflow:hidden}
body{font:17.5px/1.5 'JetBrains Mono',monospace;padding:12px 18px 10px;box-sizing:border-box;
  display:flex;flex-direction:column}
#hello{margin-bottom:auto}
.l{white-space:pre-wrap;padding-left:2ch;text-indent:-2ch;min-height:1.5em}
.dim{color:#8b919d}.b{font-weight:600;color:#fff}.u{color:#a9bbff}.or{color:#e08663}.ok{color:#4ade80}
.i{padding-left:4ch}.was{color:#8b919d}.link{color:#7cc4ff;text-decoration:underline;text-underline-offset:3px}
.box{border:1px solid #5a5f6b;border-radius:6px;padding:7px 11px;margin-top:10px;white-space:pre-wrap;
  padding-left:calc(11px + 2ch);text-indent:-2ch}
.cur{background:#e2e5ea;color:#1b1d23}
@media (max-width:600px){body{font-size:14px;padding:8px 10px}.box{padding-top:4px;padding-bottom:4px}}
</style></head><body><div id="hello" class="l"><span class="or">&#x273B;</span> <span class="b">Claude Code</span> <span class="dim">&middot; /srv/work/bakery</span></div><div id="log"></div><div id="live"></div>
<div class="box"><span class="dim">&gt; </span><span id="typed"></span><span class="cur">&nbsp;</span></div>
<script>
const $ = id => document.getElementById(id);
window.add = h => { const d = document.createElement('div'); d.className = 'l'; d.innerHTML = h || ''; $('log').append(d); };
window.live = h => { $('live').innerHTML = h; };
window.term = {rows: 24, input(t) {
  for (const c of t) {
    if (c !== '\\r') { $('typed').textContent += c; continue; }
    add('<span class="dim">&gt; </span><span class="u"></span>');
    $('log').lastChild.lastChild.textContent = window.sent = $('typed').textContent;
    add(); $('typed').textContent = '';
  } }};
addEventListener('keydown', e => { if (e.key === 'Enter') term.input('\\r'); else if (e.key.length === 1) term.input(e.key); });
</script></body></html>"""

LOAF = ('<svg viewBox="0 0 120 84"><path d="M10 62C2 34 24 12 60 12s58 22 50 50c-2 8-8 12-16 12H26c-8 0-14-4-16-12z" fill="#b5651d"/>'
        '<path d="M16 58C12 34 32 18 60 18s48 16 44 40" fill="none" stroke="#d98a3d" stroke-width="7" stroke-linecap="round"/>'
        '<path d="M38 50l10-22M58 50l10-24M78 50l8-18" stroke="#ffe7bd" stroke-width="6" stroke-linecap="round"/></svg>')
BUN = ('<svg viewBox="0 0 120 84"><circle cx="60" cy="43" r="35" fill="#c97a33"/><path d="M60 43c0-7 11-6 11 2 0 11-19 12-22-1-2-15 19-23 '
       '31-11 13 15 0 37-21 36-22-2-34-26-23-44" fill="none" stroke="#7a3b10" stroke-width="5" stroke-linecap="round"/>'
       '<path d="M42 24c8-7 22-9 32-4M88 56c-3 6-8 11-14 13" fill="none" stroke="#fff6e3" stroke-width="6" stroke-linecap="round"/></svg>')
BAGUETTE = ('<svg viewBox="0 0 120 84"><g transform="rotate(-24 60 42)"><rect x="4" y="27" width="112" height="31" rx="15.5" fill="#c06f22"/>'
            '<path d="M14 36c20-6 72-6 92 0" stroke="#e29a4c" stroke-width="5" fill="none" stroke-linecap="round"/>'
            '<path d="M26 49l10-13M46 49l10-13M66 49l10-13M86 49l10-13" stroke="#ffe7bd" stroke-width="5.5" stroke-linecap="round"/></g></svg>')

BAKERY = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>The Tansy Loaf</title>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@500;800&display=swap" rel="stylesheet"><style>
*{box-sizing:border-box;margin:0}html,body{height:100%%;overflow:hidden}
body{background:#ffc83d;color:#2b1608;font:500 17px/1.35 'Bricolage Grotesque',sans-serif;padding:20px 28px;
  display:grid;grid-template-columns:1fr 1.55fr;gap:24px;align-items:center}
h1{font-size:47px;line-height:.95;letter-spacing:-.025em;font-weight:800;margin-bottom:14px}
.h{border-collapse:collapse;font-size:17px}.h td{padding:2px 16px 2px 0}.h td+td{font-weight:800}
.m{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.m div{background:#fff6e3;border-radius:14px;padding:16px 8px 14px;text-align:center;line-height:1.25}
.m svg{display:block;width:88%%;margin:0 auto 10px}.m b{display:block;font-weight:800;font-size:23px}
@media (max-width:600px){body{grid-template-columns:1fr;align-content:start;gap:18px;padding:24px 20px;font-size:19px}
  h1{font-size:54px;margin-bottom:16px}.h{font-size:19px}.m{gap:10px;grid-template-columns:1fr}
  .m div{display:grid;grid-template-columns:84px 1fr auto;align-items:center;gap:14px;padding:9px 18px 9px 12px;text-align:left}
  .m svg{width:100%%;margin:0}}
</style></head><body><header><h1>The Tansy Loaf</h1><table class="h"><tr><td>Tue to Fri</td><td>7:00 to 18:00</td></tr>
<tr><td>Sat, Sun</td><td>8:00 to 15:00</td></tr><tr><td>Monday</td><td>closed</td></tr></table></header>
<section class="m"><div>%s<span>Country loaf</span><b>$7</b></div><div>%s<span>Cinnamon bun</span><b>$4</b></div>
<div>%s<span>Baguette</span><b>$3</b></div></section></body></html>""" % (LOAF, BUN, BAGUETTE)

# The mark on the text field while the request is typed: a ring and a label. field = its box in the page;
# over = the top of what lies above the field and must stay readable: the label goes above that, on a stem,
# and holds the whole request as it grows (callText): a phone's field shows only its end.
CALLOUT_JS = """([field, over]) => { document.getElementById('call')?.remove(); if (!field) return;
  const c = document.createElement('div'); c.id = 'call';
  c.innerHTML = '<style>#call i{position:fixed;box-sizing:border-box;border:3px solid #818cf8;border-radius:9px;box-shadow:0 0 0 5px rgba(129,140,248,.28)}'
    + '#call b{position:fixed;padding:6px 15px 7px;border-radius:9px;background:#818cf8;color:#14142a;font:600 19px/1.25 Inter,sans-serif}'
    + '#call b::after{content:"";position:absolute;left:22px;top:100%;border:9px solid transparent;border-top-color:#818cf8;border-bottom:0}#call b.up::after{display:none}'
    + '#call b.up{left:12px;width:216px;box-sizing:border-box;padding:9px 13px 11px;font-size:17px}'
    + '#call small{font-size:1em}#call b.up small{display:block;font-size:13.5px;margin-bottom:2px}</style><i></i><b><small>Your request</small></b>';
  document.body.append(c);
  for (const e of c.children) e.style.zIndex = 2147483000;
  const [x, y, w, h] = field, pad = 3, ring = c.querySelector('i').style, tag = c.querySelector('b').style;
  Object.assign(ring, {left: x - pad + 'px', top: y - pad + 'px', width: w + 2 * pad + 'px', height: Math.min(h + 2 * pad, innerHeight - y + pad) + 'px'});
  Object.assign(tag, {left: x + 'px', bottom: innerHeight - y + pad + 12 + 'px'});
  if (over === null) return;
  const b = c.querySelector('b'), stem = document.createElement('u'), end = x + w - 3;
  b.style.left = ''; b.style.bottom = innerHeight - over + 8 + 'px'; b.className = 'up';
  const said = document.createElement('span'); b.append(said); window.callText = t => { said.textContent = t; };
  stem.style.cssText = `position:fixed;z-index:2147483000;left:${end - 4}px;width:4px;top:${over - 9}px;height:${y - pad - over + 9}px;background:#818cf8`;
  c.append(stem); }"""

# The browser window the link opens: over the terminal on a computer, the whole screen on a phone.
WINDOW_JS = """([page, url, phone]) => {
  const st = document.createElement('style');
  st.textContent = `#web{position:fixed;z-index:2147483000;display:flex;flex-direction:column;overflow:hidden;background:#ffc83d;
      left:196px;right:16px;top:12px;height:322px;border-radius:11px;opacity:0;
      box-shadow:0 0 0 1px rgba(255,255,255,.28),0 8px 26px rgba(0,0,0,.6)}
    #web.phone{left:0;right:0;top:0;height:100%;border-radius:0}
    #web .bar{flex:none;display:flex;align-items:center;gap:7px;height:36px;padding:0 13px;background:#e9e7e3}
    #web .bar i{width:11px;height:11px;border-radius:50%;background:#b9b5ae}
    #web .bar span{flex:1;margin-left:8px;background:#fff;border-radius:7px;padding:4px 12px;color:#33302b;font:500 15px/1.2 Inter,sans-serif}
    #web.phone .bar{height:46px}#web.phone .bar i{display:none}#web.phone .bar span{margin:0;padding:8px 14px;border-radius:16px;text-align:center}
    #web iframe{flex:1;width:100%;border:0;display:block}`;
  document.head.append(st);
  const w = document.createElement('div'); w.id = 'web'; w.className = phone ? 'phone' : '';
  w.innerHTML = '<div class="bar"><i></i><i></i><i></i><span></span></div>';
  w.querySelector('span').textContent = url.replace('http://', '');
  const f = document.createElement('iframe'); f.srcdoc = page; w.append(f); document.body.append(w); }"""
