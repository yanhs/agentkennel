// The Chat button: the conversation with the manager agent (/tasks/chat), in the viewer.
// Classic script: shares one global scope with the other web/js files, loaded in
// the order web/index.html lists them; top-level code may use only this file and earlier ones.
(() => {
  const TALK = 'chat', btn = document.getElementById('chatBtn');
  btn.addEventListener('click', e => {
    // a phone: the whole screen is the conversation (its page has a way back here)
    if (matchMedia('(max-width: 700px)').matches) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;   // new tab/window: browser default
    e.preventDefault();
    sel = TALK;
    document.getElementById('topbar').classList.remove('no-term');
    setLabel('chat');
    syncSel();
    openFrame(btn.getAttribute('href'), true);
  });
})();
