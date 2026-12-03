'use strict';
(() => {
  const root = document.documentElement;
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  const motion = document.querySelector('#motion');
  const journey = document.querySelector('.journey');
  const player = document.querySelector('.route-player');
  const line = document.querySelector('.route-line');
  const dashes = document.querySelector('.route-dashes');
  let paused = reduce.matches, queued = false, positioned = false;
  function labelMotion() {
    const freeze = paused || reduce.matches;
    document.querySelectorAll('.sprite').forEach(sprite => {
      if (freeze) sprite.style.backgroundPosition = getComputedStyle(sprite).backgroundPosition;
      else sprite.style.removeProperty('background-position');
    });
    root.classList.toggle('paused', paused || reduce.matches);
    if (!motion) return;
    motion.setAttribute('aria-pressed', String(paused || reduce.matches));
    motion.textContent = reduce.matches ? 'Motion off · system setting' : paused ? '▶ Resume motion' : 'Ⅱ Pause motion';
    motion.disabled = reduce.matches;
  }
  function position() {
    queued = false;
    if (!journey || ((paused || reduce.matches) && positioned)) return;
    const box = journey.getBoundingClientRect();
    const progress = Math.max(0, Math.min(1, (innerHeight * .53 - box.top) / box.height));
    const point = line.getPointAtLength(line.getTotalLength() * progress);
    const small = innerWidth <= 800;
    player.style.transform = `translate(${Math.round(point.x - (small ? 24 : 48))}px,${Math.round(point.y - (small ? 48 : 96))}px)`;
    positioned = true;
  }
  function resize() {
    if (!journey) return;
    const width = journey.clientWidth, height = journey.clientHeight;
    const small = innerWidth <= 800;
    const mid = small ? 34 : Math.round(width / 2);
    const start = small ? 64 : 112;
    let path = `M ${mid} ${start}`;
    for (let y = start + 24; y < height - 48; y += 24) {
      const x = small ? mid : mid + Math.round(Math.sin(y / 140) * 20 / 4) * 4;
      path += ` V ${y} H ${x}`;
    }
    path += ` V ${height - 48}`;
    line.setAttribute('d', path); dashes.setAttribute('d', path);
    positioned = false; position();
  }
  motion?.addEventListener('click', () => { paused = !paused; labelMotion(); if (!paused) position(); });
  reduce.addEventListener('change', () => { paused = reduce.matches; labelMotion(); position(); });
  addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(position); } }, {passive:true});
  addEventListener('resize', resize);
  document.querySelector('#lights')?.addEventListener('click', event => {
    const off = document.querySelector('.hero').classList.toggle('lights-off');
    event.currentTarget.setAttribute('aria-pressed', String(!off));
    event.currentTarget.textContent = off ? 'Court lights: off' : 'Court lights: on';
  });
  document.querySelectorAll('[data-reveal]').forEach(button => {
    button.addEventListener('click', () => {
      const panel = document.getElementById(button.getAttribute('aria-controls'));
      const open = button.getAttribute('aria-expanded') !== 'true';
      button.setAttribute('aria-expanded', String(open));
      panel.hidden = !open;
      resize();
    });
  });
  document.querySelector('#profiles')?.addEventListener('click', event => {
    const open = event.currentTarget.getAttribute('aria-expanded') !== 'true';
    event.currentTarget.setAttribute('aria-expanded', String(open));
    event.currentTarget.textContent = open ? 'Close the profile cards −' : 'Open the profile cards +';
    document.querySelector('.profile-stack').classList.toggle('profiles-open', open);
    document.querySelector('#profile-note').hidden = !open;
    resize();
  });
  labelMotion();
  document.fonts.ready.then(resize);
  new ResizeObserver(resize).observe(document.querySelector('main'));
})();
