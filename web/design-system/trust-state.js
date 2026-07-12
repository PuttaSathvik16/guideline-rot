/**
 * Map a 0–100 trust value to a semantic state.
 * Thresholds: high 70–100, mid 40–69, low 0–39.
 * STALE_THRESHOLD: corpus-wide score below which spotlight alarm styling applies.
 */

/** @typedef {'high' | 'mid' | 'low'} TrustState */

export const THRESHOLD_HIGH = 70;
export const THRESHOLD_MID = 40;
export const STALE_THRESHOLD = 60;

/**
 * @param {number} value
 * @returns {TrustState}
 */
export function getTrustState(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "low";
  if (n >= THRESHOLD_HIGH) return "high";
  if (n >= THRESHOLD_MID) return "mid";
  return "low";
}

/**
 * @param {TrustState} state
 * @returns {string} CSS custom property name for the state color
 */
export function trustColorVar(state) {
  return `var(--ds-trust-${state})`;
}

/**
 * @param {number} value
 * @returns {string} Human-readable label
 */
export function trustLabel(value) {
  const state = getTrustState(value);
  if (state === "high") return "Current";
  if (state === "mid") return "Aging";
  return "Stale";
}
