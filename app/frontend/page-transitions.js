/* Shared visual transition only. Navigation, data loading and drafts belong to the host. */
(() => {
  'use strict';
  if (window.PageTransitions && typeof window.PageTransitions.destroy === 'function') window.PageTransitions.destroy();

  const DEFAULTS = Object.freeze({durationMs: 500, colorMode: 'random', paletteId: 'lavender'});
  const PALETTES = {
    lavender: {stairs: ['#d9cbe5', '#d4c5e1', '#dfd2e9'], stars: [['#927036', '#c7b17d'], ['#80618f', '#c7b17d'], ['#667e6b', '#b4c2a2']]},
    sage: {stairs: ['#d6dfcf', '#d0dac9', '#dde5d7'], stars: [['#907044', '#c2b18b'], ['#846694', '#c0accb'], ['#5e7b65', '#a5b99b']]},
    oat: {stairs: ['#e8dbbd', '#e2d3b3', '#eee2c9'], stars: [['#80618f', '#c6ae7b'], ['#99733d', '#c6ae7b'], ['#647b6e', '#b2bfa0']]},
    mist: {stairs: ['#d5cfdf', '#cec7da', '#ddd7e5'], stars: [['#8c7950', '#c3b68b'], ['#987071', '#c9a5a0'], ['#7f6294', '#c3b68b']]}
  };
  const svgNS = 'http://www.w3.org/2000/svg';
  const STAR_PATH = 'M14 0C16 9 19 12 28 14C19 16 16 19 14 28C12 19 9 16 0 14C9 12 12 9 14 0Z';
  const clamp = value => Math.min(1, Math.max(0, value));
  const isElement = element => element && element.nodeType === 1 && typeof element.getBoundingClientRect === 'function';
  let settings = {...DEFAULTS}, active = null, previousPalette = null;

  function configure(options) {
    if (options === undefined) return {...settings};
    if (!options || typeof options !== 'object' || Array.isArray(options)) {
      settings = {...DEFAULTS};
      return {...settings};
    }
    if ('durationMs' in options) settings.durationMs = typeof options.durationMs === 'number' && Number.isFinite(options.durationMs) && options.durationMs >= 100 && options.durationMs <= 3000 ? options.durationMs : DEFAULTS.durationMs;
    if ('colorMode' in options) settings.colorMode = ['fixed', 'random'].includes(options.colorMode) ? options.colorMode : DEFAULTS.colorMode;
    if ('paletteId' in options) settings.paletteId = Object.prototype.hasOwnProperty.call(PALETTES, options.paletteId) ? options.paletteId : DEFAULTS.paletteId;
    return {...settings};
  }

  function makeStar() {
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', '0 0 32 32');
    svg.setAttribute('aria-hidden', 'true');
    svg.classList.add('zhixu-transition-star');
    for (const shadow of [true, false]) {
      const path = document.createElementNS(svgNS, 'path');
      path.setAttribute('d', STAR_PATH);
      path.classList.add(shadow ? 'zhixu-transition-star-shadow' : 'zhixu-transition-star-face');
      if (shadow) path.setAttribute('transform', 'translate(3 3)');
      svg.append(path);
    }
    return svg;
  }

  function makeOverlay(config) {
    const overlay = document.createElement('div');
    overlay.className = 'zhixu-transition-overlay';
    overlay.setAttribute('aria-hidden', 'true');
    overlay.inert = true;
    const paletteIds = Object.keys(PALETTES);
    const choices = paletteIds.filter(id => id !== previousPalette);
    const paletteId = config.colorMode === 'fixed' ? config.paletteId : choices[Math.floor(Math.random() * choices.length)];
    previousPalette = paletteId;
    overlay.dataset.palette = paletteId;
    const palette = PALETTES[paletteId];
    const rows = Array.from({length: 12}, (_, index) => {
      const row = document.createElement('div');
      row.className = 'zhixu-transition-row';
      row.style.top = `${index * 100 / 12}%`;
      const shade = config.colorMode === 'fixed' ? index % 3 : Math.floor(Math.random() * 3);
      const star = palette.stars[config.colorMode === 'fixed' ? index % 3 : Math.floor(Math.random() * 3)];
      row.style.setProperty('--zhixu-transition-color', palette.stairs[shade]);
      row.style.setProperty('--zhixu-transition-star-ink', star[0]);
      row.style.setProperty('--zhixu-transition-star-shadow', star[1]);
      row.append(makeStar());
      overlay.append(row);
      return row;
    });
    return {overlay, rows, paletteId};
  }

  function rememberStyle(state, element) {
    if (state.styles.has(element)) return state.styles.get(element);
    const computed = getComputedStyle(element);
    const saved = {
      opacity: element.style.getPropertyValue('opacity'), opacityPriority: element.style.getPropertyPriority('opacity'),
      transform: element.style.getPropertyValue('transform'), transformPriority: element.style.getPropertyPriority('transform'),
      baseOpacity: Number.isFinite(Number(computed.opacity)) ? Number(computed.opacity) : 1, baseTransform: computed.transform === 'none' ? '' : computed.transform,
      hadClass: element.classList.contains('zhixu-transition-panel')
    };
    state.styles.set(element, saved);
    element.classList.add('zhixu-transition-panel');
    return saved;
  }

  function restoreStyle(state, element) {
    const saved = state.styles.get(element);
    if (!saved) return;
    if (saved.opacity) element.style.setProperty('opacity', saved.opacity, saved.opacityPriority);
    else element.style.removeProperty('opacity');
    if (saved.transform) element.style.setProperty('transform', saved.transform, saved.transformPriority);
    else element.style.removeProperty('transform');
    if (!saved.hadClass) element.classList.remove('zhixu-transition-panel');
  }

  function placeOverlay(state) {
    const rect = state.container.getBoundingClientRect();
    const left = Math.max(0, rect.left), top = Math.max(0, rect.top);
    const right = Math.min(document.documentElement.clientWidth, rect.right);
    const bottom = Math.min(window.innerHeight, rect.bottom);
    state.overlay.style.left = `${left}px`;
    state.overlay.style.top = `${top}px`;
    state.overlay.style.width = `${Math.max(0, right - left)}px`;
    state.overlay.style.height = `${Math.max(0, bottom - top)}px`;
    state.geometryDirty = false;
    return right > left && bottom > top;
  }

  function result(state, status, reason) {
    return {status, activated: state.activated, durationMs: state.config.durationMs, paletteId: state.paletteId, ...(reason ? {reason} : {})};
  }

  function settle(state, status, reason, error) {
    if (state.settled) return;
    state.settled = true;
    cancelAnimationFrame(state.raf);
    clearTimeout(state.deadline);
    for (const element of state.styles.keys()) restoreStyle(state, element);
    state.overlay.remove();
    window.removeEventListener('resize', state.onGeometry);
    window.removeEventListener('scroll', state.onGeometry, true);
    state.resizeObserver?.disconnect();
    document.removeEventListener('visibilitychange', state.onVisibility);
    state.motion.removeEventListener('change', state.onMotion);
    if (active === state) active = null;
    const value = result(state, status, reason);
    if (error) value.error = error;
    state.resolve(value);
  }

  function activate(state) {
    if (active !== state || state.settled || state.activated) return;
    restoreStyle(state, state.from);
    state.activated = true;
    try {
      const pending = state.activate();
      // Do not wait for data requests to finish the visual animation. The host owns them.
      if (pending && typeof pending.then === 'function') Promise.resolve(pending).catch(error => {
        state.container.dispatchEvent(new CustomEvent('zhixu-transition-activation-error', {detail: {error}, bubbles: true}));
      });
      if (active === state && !state.settled) {
        rememberStyle(state, state.to);
        placeOverlay(state);
      }
    } catch (error) {
      settle(state, 'error', 'activation-threw', error);
    }
  }

  function finish(state, reason) {
    if (active !== state || state.settled) return;
    activate(state);
    if (!state.settled) settle(state, 'completed', reason);
  }

  function paint(state, elapsed) {
    if (elapsed >= 250 && !state.activated) activate(state);
    if (active !== state || state.settled) return;
    if (state.geometryDirty) placeOverlay(state);
    const incoming = state.activated;
    const element = incoming ? state.to : state.from;
    const saved = rememberStyle(state, element);
    const reveal = clamp((elapsed - 350) / 150), leave = clamp(elapsed / 100);
    element.style.opacity = String(saved.baseOpacity * (incoming ? .7 + .3 * reveal : 1 - .4 * leave));
    element.style.transform = `translateY(${incoming ? 6 * (1 - reveal) : 4 * leave}px) ${saved.baseTransform}`;
    state.overlay.classList.toggle('zhixu-transition-revealing', incoming);
    state.rows.forEach((row, index) => {
      const offset = index * 4;
      const phase = incoming ? clamp((elapsed - 250 - offset) / 106) : clamp((elapsed - 100 - offset) / 100);
      row.style.transform = `translateX(${incoming ? 100 * phase : -100 + 100 * phase}%)`;
      row.firstElementChild.style.opacity = String(Math.min(1, phase * 8, (1 - phase) * 8));
    });
  }

  function cancel(reason = 'cancelled') {
    if (!active) return {status: 'idle', activated: false};
    const state = active, value = result(state, 'cancelled', reason);
    settle(state, 'cancelled', reason);
    return value;
  }

  function run(options) {
    const {container, from, to, activate: callback} = options || {};
    if (![container, from, to].every(isElement) || typeof callback !== 'function' || !container.contains(from) || !container.contains(to)) return Promise.reject(new TypeError('PageTransitions.run requires container, its from/to elements and an activate callback'));
    cancel('superseded');
    if (from === to) return Promise.resolve({status: 'unchanged', activated: false});
    return new Promise(resolve => {
      const config = {...settings};
      const visual = makeOverlay(config);
      const state = {...visual, config, container, from, to, activate: callback, resolve, styles: new Map(), activated: false, settled: false, raf: 0, deadline: 0, geometryDirty: false, motion: matchMedia('(prefers-reduced-motion: reduce)')};
      active = state;
      state.onGeometry = () => {state.geometryDirty = true;};
      state.onVisibility = () => {if (document.hidden) finish(state, 'document-hidden');};
      state.onMotion = () => {if (state.motion.matches) finish(state, 'reduced-motion');};
      if (state.motion.matches || document.hidden || !container.isConnected || !placeOverlay(state)) {
        finish(state, state.motion.matches ? 'reduced-motion' : 'not-visible');
        return;
      }
      rememberStyle(state, from);
      document.body.append(state.overlay);
      window.addEventListener('resize', state.onGeometry, {passive: true});
      window.addEventListener('scroll', state.onGeometry, {capture: true, passive: true});
      document.addEventListener('visibilitychange', state.onVisibility);
      state.motion.addEventListener('change', state.onMotion);
      if (typeof window.ResizeObserver === 'function') {
        state.resizeObserver = new ResizeObserver(() => {
          if (active === state && !state.settled) state.geometryDirty = true;
        });
        state.resizeObserver.observe(container);
      }
      const startedAt = performance.now();
      const tick = time => {
        if (active !== state || state.settled) return;
        const elapsed = Math.min(500, Math.max(0, (time - startedAt) * 500 / config.durationMs));
        if (elapsed >= 500) {finish(state); return;}
        paint(state, elapsed);
        if (active === state && !state.settled) state.raf = requestAnimationFrame(tick);
      };
      paint(state, 0);
      state.raf = requestAnimationFrame(tick);
      state.deadline = setTimeout(() => finish(state, 'frame-deadline'), config.durationMs + 200);
    });
  }

  function destroy() {
    cancel('destroyed');
    settings = {...DEFAULTS};
    previousPalette = null;
  }

  window.PageTransitions = Object.freeze({configure, run, cancel, destroy});
})();
