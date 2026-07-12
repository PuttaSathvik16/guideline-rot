/**
 * Guideline Rot — full dashboard (design system + Firestore / local demo).
 */

import { initializeApp } from "https://www.gstatic.com/firebasejs/11.0.2/firebase-app.js";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  getFirestore,
  limit,
  orderBy,
  query,
} from "https://www.gstatic.com/firebasejs/11.0.2/firebase-firestore.js";

import { firebaseConfig, geminiQaConfig, useLocalDemo } from "./firebase-config.js";
import { animateCount } from "./design-system/animate.js";
import { createCard } from "./design-system/card.js";
import { createRing } from "./design-system/ring.js";
import { getTrustState, trustLabel, STALE_THRESHOLD } from "./design-system/trust-state.js";
import { pickSpotlightFromRows } from "./spotlight.js";

const LOCAL_TRUST_PATH = "./data/trust_scores.json";
const LOCAL_HISTORY_PATH = "./data/corpus_history.json";
const LOCAL_CHANGELOG_PATH = "./data/changelog.json";
const QA_COOLDOWN_MS = 8000;
const GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta";
const DESKTOP_MQ = window.matchMedia("(min-width: 1024px)");

// USPSTF published topic catalog size — not the count this project ingests.
// Reflects the USPSTF preventive-service recommendation library as of July 2026,
// per the Task Force's 2024 Annual Report to Congress (90 recommendation statements).
// Update this constant if ingestion later expands to the full USPSTF catalog.
const USPSTF_CATALOG_TOPIC_COUNT = 90;

let db = null;
if (!useLocalDemo) {
  db = getFirestore(initializeApp(firebaseConfig));
}

/** @type {object | null} */
let health = null;
/** @type {Array<object>} */
let recommendations = [];
/** @type {Array<object>} */
let historyPoints = [];
/** @type {Array<object>} */
let changelogEntries = [];
/** @type {{ column: string, direction: 'asc'|'desc', supersededOnly: boolean, searchQuery: string, gradeFilter: string }} */
let uiState = { column: "score", direction: "asc", supersededOnly: false, searchQuery: "", gradeFilter: "all" };
/** @type {string | null} */
let expandedRowId = null;
/** @type {Chart | null} */
let trendChart = null;

// ── Utilities ─────────────────────────────────────────────

function escapeHtml(v) {
  return String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatScore(v) {
  const n = Number(v);
  return Number.isFinite(n) ? n.toFixed(1) : "—";
}

function relativeTime(iso) {
  if (!iso) return "unknown";
  const diff = Date.now() - new Date(iso).getTime();
  if (diff < 0) return "just now";
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(iso).toLocaleDateString();
}

function currentRecord(history) {
  if (!Array.isArray(history) || !history.length) return null;
  return history.find((e) => e.is_current) ?? history[history.length - 1];
}

function deriveRecordWhy(entry) {
  if (entry.components?.is_superseded) return "Superseded";
  if (entry.is_current) return "Current";
  return "Historical";
}

function deriveWhy(history) {
  if (!history?.length) return "No data";
  const priors = history.filter((e) => !e.is_current);
  if (priors.some((e) => e.components?.is_superseded)) return "Superseded prior guidance";
  if (history.some((e) => e.is_current)) return "Current";
  return "No version history";
}

function flattenRecords(recommendations) {
  return recommendations.flatMap((topic) =>
    (topic.history ?? []).map((entry) => ({
      id: entry.record_id,
      topic: topic.topic,
      grade: entry.grade,
      score: Number(entry.trust_score ?? 0),
      population: entry.population,
      publicationDate: entry.publication_date,
      isCurrent: entry.is_current,
      isSuperseded: Boolean(entry.components?.is_superseded),
      why: deriveRecordWhy(entry),
      history: topic.history,
      entry,
    })),
  );
}

function isSupersededRow(row) {
  return row.isSuperseded || row.why === "Superseded";
}

function normalizeTopic(data, id) {
  const history = data.history ?? [];
  const current = currentRecord(history);
  return {
    id: id ?? data.topic,
    topic: data.topic ?? id,
    grade: current?.grade ?? "—",
    score: Number(data.current_score ?? current?.trust_score ?? 0),
    why: deriveWhy(history),
    history,
    current,
  };
}

// ── Data loading ──────────────────────────────────────────

function buildLocalHealth(artifact) {
  const topics = artifact.topics ?? [];
  const scores = topics.map((t) => Number(t.current_score) || 0);
  const avg = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : 0;
  let superseded = 0;
  let supersededAbove = 0;
  let recCount = 0;
  const ages = [];
  for (const topic of topics) {
    for (const entry of topic.history ?? []) {
      recCount++;
      if (entry.components?.is_superseded) {
        superseded++;
        if (entry.trust_score >= STALE_THRESHOLD) supersededAbove++;
      }
      if (entry.is_current) ages.push(entry.components?.months_since_publication ?? 0);
    }
  }
  return {
    average_trust_score: Math.round(avg * 100) / 100,
    superseded_count: superseded,
    superseded_above_threshold_count: supersededAbove,
    average_guideline_age_months: ages.length
      ? Math.round((ages.reduce((a, b) => a + b, 0) / ages.length) * 10) / 10
      : 0,
    topic_count: topics.length,
    recommendation_count: recCount,
    run_timestamp: artifact.generated_at,
    staleness_threshold: STALE_THRESHOLD,
    formula_version: artifact.formula_version ?? "1.0",
  };
}

async function loadLocal() {
  const [trustRes, histRes, changelogRes] = await Promise.all([
    fetch(LOCAL_TRUST_PATH),
    fetch(LOCAL_HISTORY_PATH),
    fetch(LOCAL_CHANGELOG_PATH),
  ]);
  if (!trustRes.ok) throw new Error("Failed to load local trust scores");
  const artifact = await trustRes.json();
  historyPoints = histRes.ok ? await histRes.json() : [];
  changelogEntries = changelogRes.ok ? await changelogRes.json() : [];
  health = buildLocalHealth(artifact);
  recommendations = artifact.topics.map((t) =>
    normalizeTopic({ topic: t.topic, current_score: t.current_score, history: t.history }, topicSlug(t.topic)),
  );
}

function topicSlug(topic) {
  return String(topic).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

async function loadFirestore() {
  const [healthSnap, recSnap, histSnap, changelogSnap] = await Promise.all([
    getDoc(doc(db, "corpus_health", "latest")),
    getDocs(collection(db, "recommendations")),
    getDocs(
      query(collection(db, "corpus_health", "latest", "history"), orderBy("run_timestamp", "asc")),
    ),
    getDocs(query(collection(db, "changelog"), orderBy("timestamp", "desc"), limit(50))),
  ]);
  health = healthSnap.exists() ? healthSnap.data() : null;
  recommendations = recSnap.docs.map((d) => normalizeTopic(d.data(), d.id));
  historyPoints = histSnap.docs.map((d) => d.data());
  changelogEntries = changelogSnap.docs.map((d) => d.data());
}

async function loadData() {
  if (useLocalDemo) await loadLocal();
  else await loadFirestore();
}

// ── Diff helpers ──────────────────────────────────────────

function guidanceText(entry) {
  if (!entry) return "No record";
  return `Grade ${entry.grade} recommendation for ${entry.population} (published ${entry.publication_date ?? "unknown"}).`;
}

function highlightWordDiff(baseWords, compareWords, highlightNew) {
  const other = new Set(compareWords.map((w) => w.toLowerCase()));
  return baseWords
    .map((word) => {
      const plain = escapeHtml(word);
      const hit = other.has(word.toLowerCase());
      if (highlightNew ? hit : !hit) return plain;
      return `<mark>${plain}</mark>`;
    })
    .join(" ");
}

function diffHtml(oldText, newText) {
  const oldWords = oldText.split(/\s+/);
  const newWords = newText.split(/\s+/);
  return {
    old: highlightWordDiff(oldWords, newWords, false),
    new: highlightWordDiff(newWords, oldWords, false),
  };
}

function versionPair(history) {
  const cur = currentRecord(history);
  const priors = (history ?? []).filter((e) => !e.is_current);
  if (!priors.length) return { prior: null, current: cur };
  const prior = priors.sort((a, b) =>
    String(b.publication_date).localeCompare(String(a.publication_date)),
  )[0];
  return { prior, current: cur };
}

function diffForRecord(entry, history) {
  if (!entry) return { prior: null, current: null };
  if (entry.components?.is_superseded) {
    const current =
      history
        .filter(
          (e) =>
            e.is_current &&
            String(e.publication_date ?? "") >= String(entry.publication_date ?? ""),
        )
        .sort((a, b) => String(a.publication_date).localeCompare(String(b.publication_date)))[0]
        ?? currentRecord(history);
    return { prior: entry, current };
  }
  return versionPair(history);
}

function rowStatusState(row) {
  return getTrustState(row.score);
}

function pickSpotlight(recs) {
  return pickSpotlightFromRows(flattenRecords(recs), STALE_THRESHOLD);
}

function buildDiffMarkup(row) {
  const { prior, current } = diffForRecord(row.entry, row.history);
  const highlighted = diffHtml(guidanceText(prior), guidanceText(current));
  return `
    <div class="dash-diff-grid">
      <div class="dash-diff-panel dash-diff-panel--old">
        <h4>Prior guidance</h4>
        <p>${prior ? highlighted.old : "No prior version"}</p>
      </div>
      <div class="dash-diff-panel dash-diff-panel--new">
        <h4>Current guidance</h4>
        <p>${current ? highlighted.new : "No successor version"}</p>
      </div>
    </div>
  `;
}

// ── Render: Hero & metrics ────────────────────────────────

function renderHero() {
  const ringHost = document.getElementById("hero-ring");
  const updated = document.getElementById("hero-updated");
  if (!health || !ringHost) return;

  ringHost.replaceChildren(
    createRing({
      value: health.average_trust_score,
      size: "xl",
      label: trustLabel(health.average_trust_score),
      animate: true,
      decimals: 1,
    }),
  );
  if (updated) {
    updated.textContent = `Updated ${relativeTime(health.run_timestamp)}`;
  }
}

function mountMetricTile(container, { caption, value, decimals = 0, suffix = "" }) {
  const card = createCard({ variant: "tile" });
  const kpi = document.createElement("div");
  kpi.className = "ds-kpi";
  const val = document.createElement("p");
  val.className = "ds-kpi__value";
  val.textContent = "0";
  const cap = document.createElement("p");
  cap.className = "ds-caption ds-kpi__caption";
  cap.textContent = caption;
  kpi.append(val, cap);
  card.appendChild(kpi);
  container.appendChild(card);
  animateCount(val, value, { decimals, suffix });
}

function renderMetrics() {
  const row = document.getElementById("metrics-row");
  if (!row || !health) return;
  row.replaceChildren();

  mountMetricTile(row, {
    caption: "Tracked",
    value: health.recommendation_count ?? health.topic_count ?? 0,
  });
  mountMetricTile(row, {
    caption: "Superseded",
    value: health.superseded_count ?? health.superseded_above_threshold_count ?? 0,
  });
  mountMetricTile(row, {
    caption: "Avg age",
    value: health.average_guideline_age_months ?? 0,
    decimals: 1,
    suffix: " mo",
  });

  const card = createCard({ variant: "tile" });
  const kpi = document.createElement("div");
  kpi.className = "ds-kpi";
  const val = document.createElement("p");
  val.className = "ds-kpi__value";
  val.style.fontSize = "0.85rem";
  val.textContent = relativeTime(health.run_timestamp);
  const cap = document.createElement("p");
  cap.className = "ds-caption ds-kpi__caption";
  cap.textContent = "Last run";
  kpi.append(val, cap);
  card.appendChild(kpi);
  row.appendChild(card);
  renderCoverageStat();
}

function renderCoverageStat() {
  const el = document.getElementById("metrics-coverage");
  if (!el) return;
  const tracked = recommendations.length || health?.topic_count || 0;
  el.textContent = `${tracked} of ${USPSTF_CATALOG_TOPIC_COUNT} USPSTF topics tracked`;
}

// ── Render: Chart ─────────────────────────────────────────

function renderTrendChart() {
  const canvas = document.getElementById("trust-chart");
  if (!canvas || !window.Chart) return;

  const points = [...historyPoints].sort((a, b) =>
    String(a.date ?? a.run_timestamp).localeCompare(String(b.date ?? b.run_timestamp)),
  );
  const labels = points.map((p) => p.date ?? p.run_timestamp?.slice(0, 10) ?? "");
  const values = points.map((p) => Number(p.average_trust_score) || 0);
  const state = getTrustState(values[values.length - 1] ?? 0);
  const color =
    state === "high"
      ? "rgba(0, 241, 159, 1)"
      : state === "mid"
        ? "rgba(255, 176, 32, 1)"
        : "rgba(255, 77, 106, 1)";

  if (trendChart) trendChart.destroy();

  const ctx = canvas.getContext("2d");
  const gradient = ctx.createLinearGradient(0, 0, 0, 180);
  gradient.addColorStop(0, color.replace("1)", "0.28)"));
  gradient.addColorStop(1, color.replace("1)", "0)"));

  trendChart = new window.Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          data: values,
          borderColor: color,
          backgroundColor: gradient,
          fill: true,
          tension: 0.38,
          pointRadius: 3,
          pointBackgroundColor: color,
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: {
          ticks: { color: "#63636c", font: { size: 10 } },
          grid: { color: "rgba(255,255,255,0.04)" },
        },
        y: {
          min: 0,
          max: 100,
          ticks: { color: "#63636c", font: { size: 10 }, stepSize: 25 },
          grid: { color: "rgba(255,255,255,0.04)" },
        },
      },
    },
  });
}

// ── Render: Spotlight ─────────────────────────────────────

function spotlightChangeText(row) {
  const { prior, current } = diffForRecord(row.entry, row.history);
  if (!prior || !current) return "Single version in corpus — no prior guidance to compare.";
  const gradeBit =
    prior.grade !== current.grade
      ? `Grade shifted ${prior.grade} → ${current.grade}. `
      : `Grade unchanged (${current.grade}). `;
  return `${gradeBit}Population updated from “${prior.population}” to “${current.population}”.`;
}

function renderSpotlight() {
  const host = document.getElementById("spotlight-card");
  if (!host) return;
  const picked = pickSpotlight(recommendations);
  if (!picked) {
    host.replaceChildren();
    return;
  }

  const { row, alarm } = picked;
  const card = createCard({
    variant: "tile",
    className: alarm ? "dash-spotlight dash-spotlight--alarm" : "dash-spotlight dash-spotlight--calm",
  });
  const head = document.createElement("div");
  head.className = "dash-spotlight__head";

  const ring = createRing({
    value: row.score,
    size: "md",
    label: trustLabel(row.score),
    animate: true,
    decimals: 0,
  });

  const body = document.createElement("div");
  body.className = "dash-spotlight__body";
  body.innerHTML = `
    <p class="dash-spotlight__title">${alarm ? "Most dangerous stale citation" : "Lowest trust citation"}</p>
    <p class="dash-spotlight__topic">${escapeHtml(row.topic)}</p>
    <p class="dash-spotlight__meta">${escapeHtml(row.population)}</p>
    <p class="dash-spotlight__change">${escapeHtml(spotlightChangeText(row))}</p>
  `;

  head.append(ring, body);
  card.appendChild(head);
  host.replaceChildren(card);
}

// ── Render: Changelog feed ────────────────────────────────

function changelogTimestamp(entry) {
  return entry.timestamp ?? entry.run_timestamp ?? "";
}

function formatChangelogDate(iso) {
  if (!iso) return "unknown date";
  return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function noChangesLabel(startIso, endIso) {
  const start = formatChangelogDate(startIso);
  const end = formatChangelogDate(endIso);
  if (start === end) return `No changes detected, ${start}.`;
  return `No changes detected, ${start} – ${end}.`;
}

function changelogDotState(entry) {
  if (entry.change_type === "no_changes") return "muted";
  if (entry.change_type === "status_change") {
    if (String(entry.new_value).includes("Superseded")) return "low";
    if (entry.new_value === "Current") return "high";
  }
  if (entry.change_type === "score_change" || entry.change_type === "new_topic") {
    return getTrustState(Number(entry.new_value));
  }
  return "mid";
}

function changelogDescription(item) {
  if (item.type === "no_changes_range") {
    return noChangesLabel(item.start, item.end);
  }
  const entry = item.entry;
  switch (entry.change_type) {
    case "score_change":
      return `${entry.topic}: trust ${entry.old_value} → ${entry.new_value}`;
    case "status_change":
      return `${entry.topic}: ${entry.old_value} → ${entry.new_value}`;
    case "new_topic":
      return `${entry.topic}: now tracked (score ${entry.new_value})`;
    case "no_changes":
      return noChangesLabel(changelogTimestamp(entry), changelogTimestamp(entry));
    default:
      return entry.topic || "Corpus update";
  }
}

function collapseChangelogEntries(entries) {
  const sorted = [...entries].sort(
    (a, b) => new Date(changelogTimestamp(b)).getTime() - new Date(changelogTimestamp(a)).getTime(),
  );
  const collapsed = [];
  let quietRun = null;

  for (const entry of sorted) {
    if (entry.change_type === "no_changes") {
      const ts = changelogTimestamp(entry);
      if (!quietRun) {
        quietRun = { type: "no_changes_range", start: ts, end: ts };
      } else {
        quietRun.start = ts;
      }
      continue;
    }
    if (quietRun) {
      collapsed.push(quietRun);
      quietRun = null;
    }
    collapsed.push({ type: "event", entry });
  }

  if (quietRun) collapsed.push(quietRun);
  return collapsed;
}

function renderChangelog() {
  const mount = document.getElementById("changelog-mount");
  if (!mount) return;

  const collapsed = collapseChangelogEntries(changelogEntries);
  if (!collapsed.length) {
    mount.replaceChildren(
      createCard({ variant: "compact", body: "No pipeline activity recorded yet." }),
    );
    return;
  }

  const list = document.createElement("div");
  list.className = "dash-changelog";

  for (const item of collapsed) {
    const row = document.createElement("div");
    row.className = "dash-changelog__row";

    const dot = document.createElement("span");
    const state = item.type === "no_changes_range" ? "muted" : changelogDotState(item.entry);
    dot.className = `dash-changelog__dot dash-changelog__dot--${state}`;
    dot.setAttribute("aria-hidden", "true");

    const text = document.createElement("p");
    text.className = "dash-changelog__text";
    text.textContent = changelogDescription(item);

    const stamp = document.createElement("time");
    stamp.className = "dash-changelog__time";
    const when = item.type === "no_changes_range" ? item.end : changelogTimestamp(item.entry);
    stamp.dateTime = when;
    stamp.textContent = relativeTime(when);

    row.append(dot, text, stamp);
    list.appendChild(row);
  }

  mount.replaceChildren(
    createCard({ variant: "tile", className: "dash-changelog-card", content: list }),
  );
}

// ── Render: Leaderboard ───────────────────────────────────

function sortedRows() {
  let list = flattenRecords(recommendations);
  if (uiState.supersededOnly) {
    list = list.filter(isSupersededRow);
  }
  const query = uiState.searchQuery.trim().toLowerCase();
  if (query) {
    list = list.filter((row) => row.topic.toLowerCase().includes(query));
  }
  if (uiState.gradeFilter !== "all") {
    list = list.filter((row) => String(row.grade).toUpperCase() === uiState.gradeFilter);
  }
  const dir = uiState.direction === "asc" ? 1 : -1;
  list.sort((a, b) => {
    if (uiState.column === "score") return (a.score - b.score) * dir;
    if (uiState.column === "grade") return String(a.grade).localeCompare(String(b.grade)) * dir;
    if (uiState.column === "topic") return String(a.topic).localeCompare(String(b.topic)) * dir;
    return String(a.publicationDate).localeCompare(String(b.publicationDate)) * dir;
  });
  return list;
}

function renderSortChips() {
  const host = document.getElementById("sort-chips");
  if (!host) return;
  const cols = [
    { id: "score", label: "Score" },
    { id: "topic", label: "Topic" },
    { id: "grade", label: "Grade" },
  ];
  host.replaceChildren(
    ...cols.map((c) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `dash-sort-chip${uiState.column === c.id ? " active" : ""}`;
      const arrow = uiState.column === c.id ? (uiState.direction === "asc" ? " ↑" : " ↓") : "";
      btn.textContent = c.label + arrow;
      btn.addEventListener("click", () => {
        if (uiState.column === c.id) {
          uiState.direction = uiState.direction === "asc" ? "desc" : "asc";
        } else {
          uiState.column = c.id;
          uiState.direction = c.id === "score" ? "asc" : "asc";
        }
        renderLeaderboard();
      });
      return btn;
    }),
  );
}

function renderLeaderboard() {
  const host = document.getElementById("leaderboard");
  if (!host) return;
  renderSortChips();

  const rows = sortedRows();
  if (expandedRowId && !rows.some((row) => row.id === expandedRowId)) {
    expandedRowId = null;
    closeDiffPanel();
  }
  if (!rows.length) {
    host.innerHTML = `<p class="ds-label">No recommendations match this filter.</p>`;
    return;
  }

  host.replaceChildren(
    ...rows.map((row) => {
      const wrap = document.createElement("article");
      wrap.className = `dash-row${expandedRowId === row.id ? " is-open" : ""}`;
      wrap.setAttribute("role", "listitem");

      const state = rowStatusState(row);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dash-row__main";
      btn.innerHTML = `
        <div class="dash-row__ring"></div>
        <div class="dash-row__info">
          <p class="dash-row__title">${escapeHtml(row.topic)}<span class="dash-row__chevron">${expandedRowId === row.id ? "▲" : "▼"}</span></p>
          <p class="dash-row__meta"><span class="dash-row__status" data-state="${state}">${escapeHtml(row.why)}</span><span class="dash-row__sep"> · </span><span class="dash-row__pop">${escapeHtml(row.population)}</span></p>
        </div>
        <span class="dash-row__statuscol" data-state="${state}">${escapeHtml(row.why)}</span>
        <span class="dash-row__grade">${escapeHtml(row.grade)}</span>
        <span class="dash-row__date">${escapeHtml(row.publicationDate ?? "—")}</span>
      `;
      btn.querySelector(".dash-row__ring").replaceChildren(
        createRing({ value: row.score, size: "sm", label: "", animate: false, decimals: 0 }),
      );

      btn.addEventListener("click", () => {
        const opening = expandedRowId !== row.id;
        expandedRowId = opening ? row.id : null;
        renderLeaderboard();
        if (DESKTOP_MQ.matches) {
          if (opening) openDiffPanel(row);
          else closeDiffPanel();
        }
      });

      const diff = document.createElement("div");
      diff.className = "dash-diff";
      diff.innerHTML = `
        <p class="ds-label" style="margin-top:0.75rem">Version diff</p>
        ${buildDiffMarkup(row)}
      `;

      wrap.append(btn, diff);
      return wrap;
    }),
  );
}

// ── Desktop diff slide-out panel ──────────────────────────

function openDiffPanel(row) {
  const panel = document.getElementById("diff-panel");
  const backdrop = document.getElementById("diff-backdrop");
  const title = document.getElementById("diff-panel-title");
  const body = document.getElementById("diff-panel-body");
  if (!panel || !backdrop || !title || !body) return;

  title.innerHTML = `
    <p class="dash-panel__eyebrow" data-state="${rowStatusState(row)}">${escapeHtml(row.why)}</p>
    <h3 class="dash-panel__topic">${escapeHtml(row.topic)}</h3>
    <p class="dash-panel__meta">${escapeHtml(row.population)} · Grade ${escapeHtml(row.grade)} · Reviewed ${escapeHtml(row.publicationDate ?? "—")}</p>
  `;

  const ringHost = document.createElement("div");
  ringHost.className = "dash-panel__ring";
  ringHost.appendChild(
    createRing({ value: row.score, size: "md", label: trustLabel(row.score), animate: true, decimals: 0 }),
  );
  const diffWrap = document.createElement("div");
  diffWrap.innerHTML = buildDiffMarkup(row);
  body.replaceChildren(ringHost, diffWrap);

  backdrop.hidden = false;
  panel.hidden = false;
  panel.setAttribute("aria-hidden", "false");
  requestAnimationFrame(() => {
    panel.classList.add("is-open");
    backdrop.classList.add("is-open");
  });
}

function closeDiffPanel() {
  const panel = document.getElementById("diff-panel");
  const backdrop = document.getElementById("diff-backdrop");
  if (!panel || !backdrop) return;
  panel.classList.remove("is-open");
  backdrop.classList.remove("is-open");
  panel.setAttribute("aria-hidden", "true");
  window.setTimeout(() => {
    panel.hidden = true;
    backdrop.hidden = true;
  }, 280);
}

function collapseDiff() {
  expandedRowId = null;
  closeDiffPanel();
  renderLeaderboard();
}

// ── Q&A ───────────────────────────────────────────────────

const STOP = new Set(["the","and","for","are","with","should","what","when","have","this","that","from","about","adults","adult","years","year","aged"]);
const STALE_SIGNALS = /\b(supersed|stale|outdated|trust score|prior guidance|caution|may have changed|older version|no longer current|low trust)\b/i;
const CONFIDENT_SIGNALS = /\b(should|recommend|screen|begin|start at age|every \d|grade [ab])\b/i;

/** @type {{ question: string, matches: object[], trustAnswer: string, genericAnswer: string | null, compareLoading: boolean } | null} */
let qaSession = null;

function findMatches(question) {
  const q = question.toLowerCase();
  const tokens = new Set((q.match(/\b[a-z]{3,}\b/g) ?? []).filter((w) => !STOP.has(w)));
  return recommendations
    .map((rec) => {
      let score = 0;
      const topic = rec.topic.toLowerCase();
      if (q.includes(topic)) score += 12;
      for (const t of topic.split(/\s+/)) if (tokens.has(t)) score += 4;
      if (q.includes("mammogram") && topic.includes("breast")) score += 5;
      if (q.includes("colon") && topic.includes("colorectal")) score += 5;
      return { rec, score };
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 2)
    .map((x) => x.rec);
}

function formatAnswerParagraphs(answer) {
  return escapeHtml(answer)
    .split(/\n{2,}/)
    .map((p) => `<p>${p.replaceAll("\n", "<br>")}</p>`)
    .join("");
}

function localTrustDemoAnswer(matches) {
  const rec = matches[0];
  const cur = rec.current;
  return `Based on ${rec.topic} (grade ${cur?.grade}, trust ${formatScore(rec.score)}): ${rec.why}. Not clinical advice.`;
}

function localGenericDemoAnswer(matches) {
  const rec = matches[0];
  const cur = rec.current;
  const pop = cur?.population ?? "the relevant population";
  const grade = cur?.grade ?? "—";
  return (
    `USPSTF guidance on ${rec.topic.toLowerCase()} applies to ${pop} (grade ${grade}). ` +
    `Follow current preventive-care guidance for screening intervals and age thresholds. ` +
    `This is general information, not clinical advice.`
  );
}

async function callGemini(question, matches) {
  const key = geminiQaConfig.apiKey?.trim();
  if (!key && useLocalDemo) return localTrustDemoAnswer(matches);
  if (!key) throw new Error("Configure geminiQaConfig.apiKey in firebase-config.js");

  const ctx = matches
    .map((r, i) => `Topic ${i + 1}: ${r.topic}, grade ${r.grade}, score ${r.score}, ${r.why}`)
    .join("\n");
  const url = `${GEMINI_API_BASE}/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(key)}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contents: [{ parts: [{ text: `Question: ${question}\nContext:\n${ctx}\nAnswer concisely with staleness disclosure. Not clinical advice.` }] }],
    }),
  });
  if (!res.ok) throw new Error(`Gemini error ${res.status}`);
  const data = await res.json();
  return data.candidates?.[0]?.content?.parts?.[0]?.text?.trim() ?? "No response.";
}

async function callGeminiGeneric(question, matches) {
  const key = geminiQaConfig.apiKey?.trim();
  if (!key && useLocalDemo) return localGenericDemoAnswer(matches);
  if (!key) throw new Error("Configure geminiQaConfig.apiKey in firebase-config.js");

  const ctx = matches
    .map((r, i) => `Topic ${i + 1}: ${r.topic}. ${guidanceText(r.current)}`)
    .join("\n");
  const url = `${GEMINI_API_BASE}/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(key)}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contents: [{
        parts: [{
          text: `Question: ${question}\nGuideline excerpts:\n${ctx}\nAnswer concisely based only on the guideline text above. Do not mention trust scores, staleness, supersession, or whether guidance may be outdated. Not clinical advice.`,
        }],
      }],
    }),
  });
  if (!res.ok) throw new Error(`Gemini error ${res.status}`);
  const data = await res.json();
  return data.candidates?.[0]?.content?.parts?.[0]?.text?.trim() ?? "No response.";
}

function answersMeaningfullyDiffer(trustAnswer, genericAnswer, matches) {
  const trustStale = STALE_SIGNALS.test(trustAnswer);
  const genericStale = STALE_SIGNALS.test(genericAnswer);
  const genericConfident = CONFIDENT_SIGNALS.test(genericAnswer);
  const hasRiskyMatch = matches.some(
    (m) => m.score < 70 || /\bsupersed/i.test(m.why ?? ""),
  );

  if (trustStale && !genericStale && genericConfident) return true;
  if (hasRiskyMatch && genericConfident && !genericStale) return true;
  return false;
}

function renderPrimaryAnswer(matches, answer) {
  const score = Math.min(...matches.map((m) => m.score));
  const top = document.getElementById("qa-answer-top");
  const text = document.getElementById("qa-answer-text");
  top.replaceChildren(
    createRing({ value: score, size: "xs", label: trustLabel(score), animate: true, decimals: 0 }),
  );
  const matched = document.createElement("p");
  matched.className = "ds-label";
  matched.textContent = `Matched: ${matches.map((m) => m.topic).join("; ")}`;
  top.appendChild(matched);
  text.innerHTML = formatAnswerParagraphs(answer);
}

function setCompareVisible(visible) {
  const compareCard = document.getElementById("qa-compare-card");
  const answers = document.getElementById("qa-answers");
  compareCard.hidden = !visible;
  answers.classList.toggle("has-compare", visible);
}

function updateContrastHighlight(show) {
  const primary = document.getElementById("qa-primary-card");
  const compare = document.getElementById("qa-compare-card");
  const connector = document.getElementById("qa-contrast-connector");
  const answers = document.getElementById("qa-answers");
  primary.classList.toggle("has-contrast", show);
  compare.classList.toggle("has-contrast", show);
  answers.classList.toggle("has-contrast", show);
  connector.hidden = !show;
  connector.setAttribute("aria-hidden", show ? "false" : "true");
}

function resetCompareUi() {
  const toggle = document.getElementById("qa-compare-toggle");
  toggle.checked = false;
  toggle.disabled = false;
  setCompareVisible(false);
  updateContrastHighlight(false);
  document.getElementById("qa-compare-text").innerHTML = "";
  document.getElementById("qa-compare-loading").hidden = true;
}

async function loadGenericComparison() {
  if (!qaSession || qaSession.genericAnswer) return;

  const loading = document.getElementById("qa-compare-loading");
  const text = document.getElementById("qa-compare-text");
  const toggle = document.getElementById("qa-compare-toggle");
  const err = document.getElementById("qa-error");

  qaSession.compareLoading = true;
  toggle.disabled = true;
  loading.hidden = false;
  text.innerHTML = "";

  try {
    const genericAnswer = await callGeminiGeneric(qaSession.question, qaSession.matches);
    qaSession.genericAnswer = genericAnswer;
    text.innerHTML = formatAnswerParagraphs(genericAnswer);
    const contrast = answersMeaningfullyDiffer(qaSession.trustAnswer, genericAnswer, qaSession.matches);
    updateContrastHighlight(contrast);
  } catch (ex) {
    toggle.checked = false;
    setCompareVisible(false);
    err.textContent = ex instanceof Error ? ex.message : "Comparison failed";
    err.hidden = false;
  } finally {
    qaSession.compareLoading = false;
    loading.hidden = true;
    toggle.disabled = false;
  }
}

async function handleCompareToggle(enabled) {
  if (!qaSession) return;

  if (!enabled) {
    setCompareVisible(false);
    updateContrastHighlight(false);
    return;
  }

  setCompareVisible(true);
  if (qaSession.genericAnswer) {
    document.getElementById("qa-compare-text").innerHTML = formatAnswerParagraphs(qaSession.genericAnswer);
    const contrast = answersMeaningfullyDiffer(
      qaSession.trustAnswer,
      qaSession.genericAnswer,
      qaSession.matches,
    );
    updateContrastHighlight(contrast);
    return;
  }

  await loadGenericComparison();
}

function bindQa() {
  const form = document.getElementById("qa-form");
  form?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("qa-input");
    const question = input.value.trim();
    const matches = findMatches(question);
    const err = document.getElementById("qa-error");
    const panel = document.getElementById("qa-answers-panel");
    err.hidden = true;

    if (!matches.length) {
      err.textContent = "No matching topic — try breast, colorectal, lung, or prostate.";
      err.hidden = false;
      panel.hidden = true;
      qaSession = null;
      return;
    }

    const submit = document.getElementById("qa-submit");
    submit.disabled = true;
    submit.textContent = "Loading…";
    resetCompareUi();

    try {
      const answer = await callGemini(question, matches);
      qaSession = {
        question,
        matches,
        trustAnswer: answer,
        genericAnswer: null,
        compareLoading: false,
      };
      renderPrimaryAnswer(matches, answer);
      panel.hidden = false;
      startCooldown();
    } catch (ex) {
      err.textContent = ex instanceof Error ? ex.message : "Q&A failed";
      err.hidden = false;
      panel.hidden = true;
      qaSession = null;
    } finally {
      submit.disabled = false;
      submit.textContent = "Ask Coach";
    }
  });

  document.getElementById("qa-compare-toggle")?.addEventListener("change", (e) => {
    handleCompareToggle(e.target.checked);
  });

  document.querySelectorAll(".dash-suggestion").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("qa-input").value = btn.dataset.q ?? "";
    });
  });
}

function startCooldown() {
  const input = document.getElementById("qa-input");
  const submit = document.getElementById("qa-submit");
  const note = document.getElementById("qa-cooldown");
  const end = Date.now() + QA_COOLDOWN_MS;
  input.disabled = true;
  submit.disabled = true;
  note.hidden = false;
  const tick = () => {
    const left = Math.max(0, end - Date.now());
    if (!left) {
      input.disabled = false;
      submit.disabled = false;
      note.hidden = true;
      return;
    }
    note.textContent = `Cooldown — ${Math.ceil(left / 1000)}s`;
    setTimeout(tick, 250);
  };
  tick();
}

// ── Init ──────────────────────────────────────────────────

function showDemoBanner() {
  if (!useLocalDemo) return;
  const b = document.getElementById("demo-banner");
  if (b) {
    b.hidden = false;
    b.textContent = "Local demo — web/data/trust_scores.json + corpus_history.json + changelog.json";
  }
}

function bindDiffPanel() {
  document.getElementById("diff-panel-close")?.addEventListener("click", collapseDiff);
  document.getElementById("diff-backdrop")?.addEventListener("click", collapseDiff);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !document.getElementById("diff-panel")?.hidden) collapseDiff();
  });
  DESKTOP_MQ.addEventListener("change", (e) => {
    if (!e.matches) closeDiffPanel();
  });
}

function bindLeaderboardFilters() {
  document.getElementById("filter-superseded")?.addEventListener("change", (e) => {
    uiState.supersededOnly = e.target.checked;
    renderLeaderboard();
  });
  document.getElementById("filter-search")?.addEventListener("input", (e) => {
    uiState.searchQuery = e.target.value;
    renderLeaderboard();
  });
  document.getElementById("filter-grade")?.addEventListener("change", (e) => {
    uiState.gradeFilter = e.target.value;
    e.target.classList.toggle("active", e.target.value !== "all");
    renderLeaderboard();
  });
}

async function init() {
  showDemoBanner();
  bindQa();
  bindDiffPanel();
  bindLeaderboardFilters();

  try {
    await loadData();
    renderHero();
    renderMetrics();
    renderTrendChart();
    renderSpotlight();
    renderChangelog();
    renderLeaderboard();
  } catch (err) {
    console.error(err);
    document.getElementById("hero-updated").textContent =
      err instanceof Error ? err.message : "Failed to load data";
  }
}

init();
