import test from "node:test";
import assert from "node:assert/strict";

import { pickSpotlightFromRows, spotlightUsesAlarm } from "../spotlight.js";
import { STALE_THRESHOLD } from "../design-system/trust-state.js";

test("corpus with nothing below STALE_THRESHOLD does not alarm", () => {
  const rows = [
    { id: "breast-current", score: 94.7, topic: "Breast Cancer Screening" },
    { id: "crc-current", score: 87.6, topic: "Colorectal Cancer Screening" },
    { id: "prostate-current", score: 65.0, topic: "Prostate Cancer Screening" },
  ];

  const picked = pickSpotlightFromRows(rows, STALE_THRESHOLD);

  assert.equal(spotlightUsesAlarm(picked), false);
  assert.equal(picked.row.score, 65.0);
});

test("corpus with a row below STALE_THRESHOLD triggers alarm on lowest stale row", () => {
  const rows = [
    { id: "breast-current", score: 94.7, topic: "Breast Cancer Screening" },
    { id: "crc-superseded", score: 25.8, topic: "Colorectal Cancer Screening" },
    { id: "prostate-superseded", score: 0.0, topic: "Prostate Cancer Screening" },
  ];

  const picked = pickSpotlightFromRows(rows, STALE_THRESHOLD);

  assert.equal(spotlightUsesAlarm(picked), true);
  assert.equal(picked.row.id, "prostate-superseded");
  assert.equal(picked.row.score, 0.0);
});

test("score exactly at STALE_THRESHOLD does not alarm", () => {
  const rows = [{ id: "edge", score: STALE_THRESHOLD, topic: "Edge Case" }];

  const picked = pickSpotlightFromRows(rows, STALE_THRESHOLD);

  assert.equal(spotlightUsesAlarm(picked), false);
});

test("score just below STALE_THRESHOLD alarms", () => {
  const rows = [{ id: "edge", score: STALE_THRESHOLD - 0.1, topic: "Edge Case" }];

  const picked = pickSpotlightFromRows(rows, STALE_THRESHOLD);

  assert.equal(spotlightUsesAlarm(picked), true);
});

test("empty corpus returns null", () => {
  assert.equal(pickSpotlightFromRows([]), null);
});
