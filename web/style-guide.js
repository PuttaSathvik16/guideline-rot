/**
 * Style guide - renders design system components with static demo values.
 * No live Firestore or pipeline data.
 */

import { animateCount } from "./design-system/animate.js";
import { createCard } from "./design-system/card.js";
import { createRing } from "./design-system/ring.js";

const RING_DEMOS = [
  { value: 92, size: "xl", label: "Trust", note: "xl · high" },
  { value: 87, size: "lg", label: "Trust", note: "lg · high" },
  { value: 55, size: "md", label: "Aging", note: "md · mid" },
  { value: 28, size: "sm", label: "Stale", note: "sm · low" },
  { value: 74, size: "xs", label: "Score", note: "xs · high" },
];

function renderRings() {
  const container = document.getElementById("ring-showcase");
  if (!container) return;

  for (const demo of RING_DEMOS) {
    const item = document.createElement("div");
    item.className = "sg-ring-item";

    const ring = createRing({
      value: demo.value,
      size: demo.size,
      label: demo.label,
      animate: true,
      decimals: 0,
    });

    const note = document.createElement("span");
    note.className = "ds-label";
    note.textContent = demo.note;

    item.append(ring, note);
    container.appendChild(item);
  }
}

function renderHeroCard() {
  const container = document.getElementById("card-hero");
  if (!container) return;

  const ring = createRing({ value: 88, size: "xl", label: "Corpus Trust", animate: true });
  const caption = document.createElement("p");
  caption.className = "ds-label";
  caption.style.marginTop = "0.75rem";
  caption.textContent = "Optimal · 4 topics monitored";

  const card = createCard({ variant: "hero", content: [ring, caption] });
  container.appendChild(card);
}

function renderTileCards() {
  const container = document.getElementById("card-tiles");
  if (!container) return;

  const tiles = [
    { ring: 92, title: "Breast", body: "Grade B" },
    { ring: 55, title: "Colorectal", body: "Grade A" },
    { ring: 31, title: "Prostate", body: "Grade C" },
  ];

  for (const tile of tiles) {
    const ring = createRing({
      value: tile.ring,
      size: "sm",
      label: "Trust",
      animate: true,
    });
    ring.style.marginBottom = "0.65rem";

    const title = document.createElement("h3");
    title.className = "ds-card__title";
    title.textContent = tile.title;

    const body = document.createElement("p");
    body.className = "ds-card__body";
    body.textContent = tile.body;

    const card = createCard({
      variant: "tile",
      content: [ring, title, body],
    });
    container.appendChild(card);
  }
}

function renderCompactCards() {
  const container = document.getElementById("card-compact");
  if (!container) return;

  const items = [
    { title: "Topics", value: 4 },
    { title: "Stale flags", value: 2 },
  ];

  for (const item of items) {
    const card = createCard({ variant: "compact" });
    const kpi = document.createElement("div");
    kpi.className = "ds-kpi";

    const val = document.createElement("p");
    val.className = "ds-kpi__value";
    val.textContent = "0";

    const cap = document.createElement("p");
    cap.className = "ds-caption ds-kpi__caption";
    cap.textContent = item.title;

    kpi.append(val, cap);
    card.appendChild(kpi);
    container.appendChild(card);

    animateCount(val, item.value, { duration: 800, decimals: 0 });
  }
}

function renderKpis() {
  const container = document.getElementById("kpi-showcase");
  if (!container) return;

  const kpis = [
    { value: 89.4, label: "Avg trust", decimals: 1, state: "high" },
    { value: 52, label: "Mid score", decimals: 0, state: "mid" },
    { value: 23, label: "Low score", decimals: 0, state: "low" },
  ];

  for (const kpi of kpis) {
    const card = createCard({ variant: "tile" });
    const block = document.createElement("div");
    block.className = "ds-kpi";

    const val = document.createElement("p");
    val.className = `ds-kpi__value ds-trust-${kpi.state}`;
    val.textContent = "0";

    const cap = document.createElement("p");
    cap.className = "ds-caption ds-kpi__caption";
    cap.textContent = kpi.label;

    block.append(val, cap);
    card.appendChild(block);
    container.appendChild(card);

    animateCount(val, kpi.value, { duration: 800, decimals: kpi.decimals });
  }
}

renderRings();
renderHeroCard();
renderTileCards();
renderCompactCards();
renderKpis();
