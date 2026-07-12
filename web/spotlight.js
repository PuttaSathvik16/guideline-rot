/**
 * Spotlight selection — score-gated alarm using canonical STALE_THRESHOLD.
 */

import { STALE_THRESHOLD } from "./design-system/trust-state.js";

/**
 * @typedef {{ id?: string, score: number, topic?: string, [key: string]: unknown }} SpotlightRow
 * @typedef {{ row: SpotlightRow, alarm: boolean } | null} SpotlightPick
 */

/**
 * Pick the leaderboard row to feature and whether alarm styling applies.
 * Alarm requires at least one row with score strictly below STALE_THRESHOLD.
 *
 * @param {SpotlightRow[]} rows
 * @param {number} [staleThreshold]
 * @returns {SpotlightPick}
 */
export function pickSpotlightFromRows(rows, staleThreshold = STALE_THRESHOLD) {
  if (!rows.length) return null;

  const threshold = Number(staleThreshold);
  const belowThreshold = rows.filter((row) => Number(row.score) < threshold);

  if (belowThreshold.length) {
    const row = [...belowThreshold].sort((a, b) => a.score - b.score)[0];
    return { row, alarm: true };
  }

  const row = [...rows].sort((a, b) => a.score - b.score)[0];
  return { row, alarm: false };
}

/**
 * @param {SpotlightPick} picked
 * @returns {boolean}
 */
export function spotlightUsesAlarm(picked) {
  return Boolean(picked?.alarm);
}
