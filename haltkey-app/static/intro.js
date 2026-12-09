// Independent of the simulation: this introduction never changes guest or vehicle state.
(() => {
  const overlay = document.getElementById('guestIntro');
  const video = document.getElementById('guestIntroVideo');
  const phone = document.getElementById('phone');
  const play = document.getElementById('introPlay');
  const key = 'haltkey-intro-seen-v1';
  function dismiss() {
    const restoreFocus = overlay.contains(document.activeElement);
    video.pause();
    overlay.hidden = true;
    phone.inert = false;
    try { sessionStorage.setItem(key, 'yes'); } catch {}
    if (restoreFocus && document.body.dataset.audience === 'guest') phone.focus({preventScroll: true});
  }
  function start() {
    if (document.body.dataset.audience !== 'guest') return;
    overlay.hidden = false;
    phone.inert = true;
    play.hidden = true;
    video.currentTime = 0;
    video.muted = true;
    video.play().catch(() => { if (!overlay.hidden) play.hidden = false; });
  }
  document.getElementById('introSkip').addEventListener('click', dismiss);
  document.getElementById('introReplay').addEventListener('click', () => {
    start();
    document.getElementById('introSkip').focus({preventScroll: true});
  });
  play.addEventListener('click', () => video.play().then(() => { play.hidden = true; }).catch(() => {}));
  video.addEventListener('ended', dismiss);
  video.addEventListener('error', dismiss);
  video.querySelector('source').addEventListener('error', dismiss);
  document.getElementById('demoStart').addEventListener('click', dismiss);
  new MutationObserver(() => {
    if (document.body.dataset.audience !== 'guest' && !overlay.hidden) dismiss();
  }).observe(document.body, {attributes: true, attributeFilter: ['data-audience']});
  let seen = false;
  try { seen = sessionStorage.getItem(key) === 'yes'; } catch {}
  if (!seen && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) start();
})();
