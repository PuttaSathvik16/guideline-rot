/**
 * Circular progress Ring — stroke-based SVG, WHOOP-style.
 */

import { animateCount } from "./animate.js";
import { getTrustState } from "./trust-state.js";

/** @typedef {'xs' | 'sm' | 'md' | 'lg' | 'xl'} RingSize */

let ringFilterSeq = 0;

const BLUR_STD = {
  xl: 4,
  lg: 3,
  md: 2.5,
  sm: 1.5,
  xs: 1.2,
};

/** Only larger rings get a soft bloom; sm/xs stay crisp in dense lists. */
const GLOW_SIZES = new Set(["xl", "lg", "md"]);

const SIZE_RADIUS = {
  xl: 42,
  lg: 32,
  md: 20,
  sm: 12,
  xs: 9,
};

const SIZE_STROKE = {
  xl: 10,
  lg: 9,
  md: 7,
  sm: 5,
  xs: 4,
};

/** Sizes too small to fit value + caption inside the ring hole. */
const LABEL_BELOW_SIZES = new Set(["xs", "sm"]);

const SIZE_VIEWBOX = {
  xl: 100,
  lg: 76,
  md: 48,
  sm: 32,
  xs: 24,
};

function createBloomLayer(svg, progress, size, state) {
  if (state !== "high" || !GLOW_SIZES.has(size)) return null;

  const svgNS = "http://www.w3.org/2000/svg";
  const filterId = `ds-ring-glow-${++ringFilterSeq}`;
  const defs = document.createElementNS(svgNS, "defs");
  const filter = document.createElementNS(svgNS, "filter");
  filter.setAttribute("id", filterId);
  filter.setAttribute("x", "-50%");
  filter.setAttribute("y", "-50%");
  filter.setAttribute("width", "200%");
  filter.setAttribute("height", "200%");
  filter.setAttribute("color-interpolation-filters", "sRGB");

  const blur = document.createElementNS(svgNS, "feGaussianBlur");
  blur.setAttribute("stdDeviation", String(BLUR_STD[size]));

  filter.append(blur);
  defs.append(filter);
  svg.appendChild(defs);

  const bloom = progress.cloneNode(true);
  bloom.setAttribute("class", `ds-ring__bloom ds-ring__bloom--${state}`);
  bloom.setAttribute("filter", `url(#${filterId})`);
  bloom.removeAttribute("data-target-offset");
  bloom.style.strokeDashoffset = progress.style.strokeDashoffset;
  return bloom;
}

/**
 * @param {object} options
 * @param {number} options.value 0–100
 * @param {RingSize} [options.size='lg']
 * @param {string} [options.label] Caption below the number
 * @param {boolean} [options.animate=true]
 * @param {number} [options.decimals=0]
 * @returns {HTMLElement}
 */
export function createRing({
  value,
  size = "lg",
  label = "",
  animate = true,
  decimals = 0,
}) {
  const clamped = Math.max(0, Math.min(100, Number(value) || 0));
  const state = getTrustState(clamped);
  const r = SIZE_RADIUS[size];
  const strokeW = SIZE_STROKE[size];
  const vb = SIZE_VIEWBOX[size];
  const cx = vb / 2;
  const circumference = 2 * Math.PI * r;
  // Round caps extend past the arc endpoints; reserve a seam gap so high
  // scores don't double-thicken where start and end meet at 12 o'clock.
  const maxArc = Math.max(0, circumference - strokeW);
  const arcLen = (clamped / 100) * maxArc;
  const targetOffset = circumference - arcLen;

  const wrap = document.createElement("div");
  wrap.className = `ds-ring ds-ring--${size}`;
  wrap.setAttribute("role", "img");
  wrap.setAttribute(
    "aria-label",
    label ? `${label} ${clamped}` : `Score ${clamped}`,
  );

  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", `0 0 ${vb} ${vb}`);
  svg.setAttribute("overflow", "visible");

  const track = document.createElementNS(svgNS, "circle");
  track.setAttribute("class", "ds-ring__track");
  track.setAttribute("cx", String(cx));
  track.setAttribute("cy", String(cx));
  track.setAttribute("r", String(r));

  const progress = document.createElementNS(svgNS, "circle");
  progress.setAttribute("class", `ds-ring__progress ds-ring__progress--${state}`);
  progress.setAttribute("cx", String(cx));
  progress.setAttribute("cy", String(cx));
  progress.setAttribute("r", String(r));
  progress.setAttribute("stroke-dasharray", String(circumference));
  progress.style.strokeDashoffset = String(animate ? circumference : targetOffset);
  progress.dataset.targetOffset = String(targetOffset);

  const bloom = createBloomLayer(svg, progress, size, state);
  if (bloom) {
    svg.append(track, bloom, progress);
  } else {
    svg.append(track, progress);
  }

  const center = document.createElement("div");
  center.className = "ds-ring__center";

  const valueEl = document.createElement("span");
  valueEl.className = `ds-ring__value ds-trust-${state}`;
  valueEl.textContent = animate ? "0" : clamped.toFixed(decimals);

  center.appendChild(valueEl);

  const labelBelow = label && LABEL_BELOW_SIZES.has(size);
  if (label && !labelBelow) {
    const caption = document.createElement("span");
    caption.className = "ds-ring__caption";
    caption.textContent = label;
    center.appendChild(caption);
  }

  if (labelBelow) {
    wrap.classList.add("ds-ring--stacked");
    const body = document.createElement("div");
    body.className = "ds-ring__body";
    body.append(svg, center);
    wrap.appendChild(body);
    const caption = document.createElement("span");
    caption.className = "ds-ring__caption ds-ring__caption--below";
    caption.textContent = label;
    wrap.appendChild(caption);
  } else {
    wrap.append(svg, center);
  }

  if (animate) {
    requestAnimationFrame(() => {
      progress.style.strokeDashoffset = String(targetOffset);
      if (bloom) bloom.style.strokeDashoffset = String(targetOffset);
      animateCount(valueEl, clamped, { decimals });
    });
  }

  return wrap;
}

/**
 * Mount a ring into a container element.
 * @param {HTMLElement} container
 * @param {Parameters<typeof createRing>[0]} options
 */
export function mountRing(container, options) {
  container.replaceChildren(createRing(options));
}
