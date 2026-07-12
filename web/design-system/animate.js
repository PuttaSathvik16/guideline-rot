/**
 * Count-up animation for numeric displays.
 */

/**
 * @param {HTMLElement} element
 * @param {number} target
 * @param {object} [options]
 * @param {number} [options.duration=800]
 * @param {number} [options.decimals=0]
 * @param {string} [options.suffix='']
 * @param {(value: number) => string} [options.format]
 */
export function animateCount(element, target, options = {}) {
  const {
    duration = 800,
    decimals = 0,
    suffix = "",
    format = (v) => v.toFixed(decimals),
  } = options;

  const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (prefersReduced) {
    element.textContent = `${format(target)}${suffix}`;
    return Promise.resolve();
  }

  const start = performance.now();
  const from = 0;

  return new Promise((resolve) => {
    function tick(now) {
      const elapsed = now - start;
      const t = Math.min(1, elapsed / duration);
      const eased = 1 - (1 - t) ** 3;
      const current = from + (target - from) * eased;
      element.textContent = `${format(current)}${suffix}`;

      if (t < 1) {
        requestAnimationFrame(tick);
      } else {
        element.textContent = `${format(target)}${suffix}`;
        resolve();
      }
    }
    requestAnimationFrame(tick);
  });
}
