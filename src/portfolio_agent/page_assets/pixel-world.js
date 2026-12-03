/* Repository-owned runtime: no network, eval, storage, or generated code. */
(() => {
  'use strict';
  const world = document.querySelector('.pixel-world');
  if (!world) return;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const coarse = matchMedia('(pointer: coarse)');
  const layers = [...world.querySelectorAll('.world-layer')];
  const canvas = world.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  let seed = Number(world.dataset.seed) >>> 0;
  const random = () => { seed = (1664525 * seed + 1013904223) >>> 0; return seed / 4294967296; };
  const dust = Array.from({length:Number(world.dataset.particles)}, () => [random()*320,random()*200,random()]);
  let paused = false, frame = 0, raf = 0;
  const moving = () => !paused && !reduced.matches && !document.hidden;
  function draw() {
    ctx.clearRect(0,0,320,200);
    ctx.fillStyle = '#edbb6e';
    dust.forEach(([x,y,speed]) => { ctx.globalAlpha = .2 + speed*.3; ctx.fillRect(Math.floor((x+frame*.04*(1+speed))%320),Math.floor(y),1,1); });
    canvas.dataset.frame = String(frame);
  }
  function tick() {
    raf = 0;
    if (!moving()) return;
    frame += 1; draw(); raf = requestAnimationFrame(tick);
  }
  function sync() {
    cancelAnimationFrame(raf); raf = 0;
    world.classList.toggle('world-paused', !moving());
    if (!moving()) layers.forEach(layer => { layer.style.removeProperty('--drift-x'); layer.style.removeProperty('--drift-y'); });
    draw(); if (moving()) raf = requestAnimationFrame(tick);
  }
  world.addEventListener('pointermove', event => {
    if (!moving() || coarse.matches || event.pointerType === 'touch') return;
    const bounds = world.getBoundingClientRect();
    layers.forEach(layer => {
      const depth = Number(layer.dataset.parallax);
      layer.style.setProperty('--drift-x', `${Math.round((event.clientX-bounds.left-bounds.width/2)/bounds.width*depth*2)}px`);
      layer.style.setProperty('--drift-y', `${Math.round((event.clientY-bounds.top-bounds.height/2)/bounds.height*depth*2)}px`);
    });
  });
  world.addEventListener('pointerleave', () => layers.forEach(layer => {
    layer.style.removeProperty('--drift-x'); layer.style.removeProperty('--drift-y');
  }));
  document.querySelector('.world-toggle').addEventListener('click', event => {
    const lit = world.classList.toggle('is-lit'); event.currentTarget.setAttribute('aria-pressed',String(lit));
  });
  document.querySelector('.world-motion').addEventListener('click', event => {
    paused = !paused; event.currentTarget.setAttribute('aria-pressed',String(paused)); sync();
  });
  reduced.addEventListener('change',sync); coarse.addEventListener('change',sync);
  document.addEventListener('visibilitychange',sync); sync();
})();
