/* Authored runtime: model output is never executable. No network or storage. */
(() => {
  'use strict';
  const root = document.documentElement;
  const motion = document.querySelector('.motion');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let paused = reduced.matches;
  function update() {
    root.classList.toggle('paused', paused || reduced.matches);
    if (!motion) return;
    motion.disabled = reduced.matches;
    motion.setAttribute('aria-pressed', String(paused || reduced.matches));
    motion.textContent = reduced.matches ? 'Motion off · system setting' : paused ? 'Resume motion' : 'Pause motion';
  }
  motion?.addEventListener('click', () => { paused = !paused; update(); });
  reduced.addEventListener('change', update);
  document.querySelectorAll('button.reveal').forEach(button => {
    button.addEventListener('click', () => {
      const note = document.getElementById(button.getAttribute('aria-controls'));
      if (!note) return;
      const open = button.getAttribute('aria-expanded') !== 'true';
      button.setAttribute('aria-expanded', String(open));
      note.hidden = !open;
    });
  });
  update();
})();
