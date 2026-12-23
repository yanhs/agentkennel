// The Claude key was revoked or has expired: the terminals only answer "Please run /login", so
// the panel says what happened and what to do (23.12.2026). GET /api/quota says
// {refused: true} when Anthropic refuses the key of ~/.claude/oauth.env; gone once it is taken again.
// Classic script: shares one global scope with the other web/js files.

function renderKeyRefused(d) {
  document.getElementById('keyRefused').hidden = !(d && d.refused === true);
}
