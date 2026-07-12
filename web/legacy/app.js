/**
 * Guideline Rot dashboard — reads public Firestore collections client-side.
 *
 * SECURITY NOTE (surprises people from traditional backends):
 * The Firebase *web* config (apiKey, projectId, etc.) is designed to ship in
 * browser code. It identifies your Firebase project to Google's SDK, not who
 * may read or write data. Real access control lives in Firestore security rules
 * (read-only here; writes only via Admin SDK in GitHub Actions). This is
 * different from a service-account JSON or server API key — those must never
 * appear in the frontend.
 *
 * GEMINI Q&A KEY (also exposed client-side):
 * geminiQaConfig.apiKey is sent to generativelanguage.googleapis.com from the
 * browser. It MUST be a separate demo key with HTTP referrer restrictions in
 * Google AI Studio before deploying — see firebase-config.example.js.
 */

import { initializeApp } from "https://www.gstatic.com/firebasejs/11.0.2/firebase-app.js";
import {
  collection,
  doc,
  getDoc,
  getDocs,
  getFirestore,
} from "https://www.gstatic.com/firebasejs/11.0.2/firebase-firestore.js";

import { firebaseConfig, geminiQaConfig, useLocalDemo } from "./firebase-config.js";

const RECOMMENDATIONS_COLLECTION = "recommendations";
const CORPUS_HEALTH_COLLECTION = "corpus_health";
const CORPUS_HEALTH_DOC_ID = "latest";

const TRUST_HIGH = 80;
const TRUST_MID = 60;
const QA_COOLDOWN_MS = 8000;
const GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta";
const LOCAL_DATA_PATH = "./data/trust_scores.json";

/** @type {import('https://www.gstatic.com/firebasejs/11.0.2/firebase-firestore.js').Firestore | null} */
let db = null;

if (!useLocalDemo) {
  const app = initializeApp(firebaseConfig);
  db = getFirestore(app);
}

/** @type {{ column: string, direction: "asc" | "desc" }} */
let sortState = { column: "score", direction: "asc" };

/** @type {Array<Record<string, unknown>>} */
let rows = [];

/** Full recommendation records for Q&A matching (same objects as rows). */
let recommendations = [];

function formatScore(value) {
  const num = Number(value);
  return Number.isFinite(num) ? num.toFixed(1) : "—";
}

function formatTimestamp(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? String(value)
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/**
 * Derive a short "why" label from trust-score history (classification effects
 * are already reflected in each record's components flags).
 */
function deriveWhy(history) {
  if (!Array.isArray(history) || history.length === 0) {
    return "No data";
  }
  if (history.length === 1) {
    return "No version history";
  }

  const current =
    history.find((entry) => entry.is_current) ?? history[history.length - 1];
  const priors = history.filter((entry) => !entry.is_current);

  const supersededPriors = priors.filter(
    (entry) => entry.components?.is_superseded,
  );
  if (supersededPriors.length > 0) {
    return "Superseded prior guidance";
  }

  if (current?.components?.has_grade_change) {
    return "Grade change across versions";
  }

  if (priors.length > 0) {
    return "Reaffirmed";
  }

  return "No version history";
}

function currentRecord(history) {
  if (!Array.isArray(history) || history.length === 0) return null;
  return history.find((entry) => entry.is_current) ?? history[history.length - 1];
}

function normalizeRecommendation(docSnap) {
  const data = docSnap.data();
  const history = data.history ?? [];
  const current = currentRecord(history);

  return {
    id: docSnap.id,
    topic: data.topic ?? docSnap.id,
    grade: current?.grade ?? "—",
    score: Number(data.current_score ?? current?.trust_score ?? 0),
    why: deriveWhy(history),
    updatedAt: data.updated_at ?? null,
    history,
    current,
  };
}

function topicSlug(topic) {
  return (
    String(topic)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "unknown-topic"
  );
}

function normalizeLocalTopic(topicEntry) {
  const history = topicEntry.history ?? [];
  const current = currentRecord(history);
  return {
    id: topicSlug(topicEntry.topic),
    topic: topicEntry.topic,
    grade: current?.grade ?? "—",
    score: Number(topicEntry.current_score ?? current?.trust_score ?? 0),
    why: deriveWhy(history),
    updatedAt: null,
    history,
    current,
  };
}

function buildLocalCorpusHealth(artifact, stalenessThreshold = TRUST_MID) {
  const topics = artifact.topics ?? [];
  const currentScores = topics.map((topic) => Number(topic.current_score) || 0);
  const average =
    currentScores.length > 0
      ? currentScores.reduce((sum, value) => sum + value, 0) / currentScores.length
      : 0;

  let supersededAboveThreshold = 0;
  let recommendationCount = 0;
  for (const topic of topics) {
    for (const entry of topic.history ?? []) {
      recommendationCount += 1;
      if (
        entry.components?.is_superseded &&
        Number(entry.trust_score) >= stalenessThreshold
      ) {
        supersededAboveThreshold += 1;
      }
    }
  }

  return {
    average_trust_score: Math.round(average * 100) / 100,
    superseded_above_threshold_count: supersededAboveThreshold,
    staleness_threshold: stalenessThreshold,
    topic_count: artifact.topic_count ?? topics.length,
    recommendation_count: recommendationCount,
    run_timestamp: artifact.generated_at,
    source_generated_at: artifact.generated_at,
    formula_version: artifact.formula_version ?? "1.0",
  };
}

async function loadLocalDemoData() {
  const response = await fetch(LOCAL_DATA_PATH);
  if (!response.ok) {
    throw new Error(`Failed to load ${LOCAL_DATA_PATH}`);
  }
  const artifact = await response.json();
  return [
    buildLocalCorpusHealth(artifact),
    artifact.topics.map(normalizeLocalTopic),
  ];
}

function renderDemoBanner() {
  if (!useLocalDemo) return;
  const banner = document.getElementById("demo-banner");
  if (!banner) return;
  banner.hidden = false;
  banner.textContent =
    "Local demo mode — data loaded from web/data/trust_scores.json. Configure Firebase in firebase-config.js for production.";
}

function tokenize(text) {
  return (String(text).toLowerCase().match(/\b[a-z]{3,}\b/g) ?? []).filter(
    (word) => !STOP_WORDS.has(word),
  );
}

const STOP_WORDS = new Set([
  "the",
  "and",
  "for",
  "are",
  "but",
  "not",
  "you",
  "all",
  "can",
  "had",
  "her",
  "was",
  "one",
  "our",
  "out",
  "day",
  "get",
  "has",
  "him",
  "his",
  "how",
  "its",
  "may",
  "new",
  "now",
  "old",
  "see",
  "two",
  "way",
  "who",
  "boy",
  "did",
  "she",
  "use",
  "why",
  "any",
  "ask",
  "should",
  "what",
  "when",
  "with",
  "have",
  "this",
  "that",
  "from",
  "they",
  "will",
  "been",
  "than",
  "them",
  "then",
  "into",
  "also",
  "about",
  "would",
  "there",
  "their",
  "people",
  "adult",
  "adults",
  "year",
  "years",
  "aged",
]);

const TOPIC_ALIASES = {
  breast: ["mammogram", "mammography", "mammo"],
  colorectal: ["colon", "colonoscopy", "crc", "bowel", "fit", "fecal"],
  cervical: ["pap", "smear", "hpv"],
  prostate: ["psa", "prostatic"],
  lung: ["smoking", "tobacco", "ct"],
  diabetes: ["glucose", "a1c", "prediabetes"],
  hypertension: ["blood", "pressure"],
};

function scoreRecommendationMatch(question, rec) {
  const q = question.toLowerCase();
  const tokens = new Set(tokenize(question));
  let score = 0;

  const topic = String(rec.topic).toLowerCase();
  if (q.includes(topic)) {
    score += 12;
  }
  for (const token of tokenize(rec.topic)) {
    if (tokens.has(token)) score += 4;
  }

  const current = rec.current ?? currentRecord(rec.history);
  if (current?.population) {
    for (const token of tokenize(current.population)) {
      if (tokens.has(token)) score += 2;
    }
  }

  for (const [stem, aliases] of Object.entries(TOPIC_ALIASES)) {
    if (!topic.includes(stem)) continue;
    for (const alias of aliases) {
      if (q.includes(alias)) score += 5;
    }
  }

  return score;
}

function findRelevantRecommendations(question, limit = 2) {
  const ranked = recommendations
    .map((rec) => ({ rec, score: scoreRecommendationMatch(question, rec) }))
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score);

  if (ranked.length === 0) {
    return [];
  }
  return ranked.slice(0, limit).map((entry) => entry.rec);
}

function buildRecommendationContext(rec) {
  const current = rec.current ?? currentRecord(rec.history);
  const lines = [
    `Topic: ${rec.topic}`,
    `USPSTF grade: ${current?.grade ?? "unknown"}`,
    `Population: ${current?.population ?? "unspecified"}`,
    `Publication date: ${current?.publication_date ?? "unknown"}`,
    `Trust score: ${formatScore(rec.score)} / 100 (100 = fully current; below ${TRUST_MID} = likely stale)`,
    `Lineage note: ${rec.why}`,
  ];
  if (current?.components?.is_superseded) {
    lines.push("Warning: this record is flagged as superseded.");
  }
  return lines.join("\n");
}

function trustBadgeMeta(score) {
  if (score >= TRUST_HIGH) {
    return {
      className: "trust-badge-high",
      label: "Optimal",
      detail: `Trust score ${formatScore(score)}.`,
    };
  }
  if (score >= TRUST_MID) {
    return {
      className: "trust-badge-mid",
      label: "Moderate",
      detail: `Trust score ${formatScore(score)}.`,
    };
  }
  return {
    className: "trust-badge-low",
    label: "Low",
    detail: `Trust score ${formatScore(score)}.`,
  };
}

function worstMatchedScore(matches) {
  return Math.min(...matches.map((rec) => Number(rec.score) || 0));
}

function buildDemoAnswer(question, matches) {
  const rec = matches[0];
  const current = rec.current ?? currentRecord(rec.history);
  const staleNote =
    rec.score >= TRUST_HIGH
      ? `Guidance confidence is high (score ${formatScore(rec.score)}/100).`
      : rec.score >= TRUST_MID
        ? `Moderate confidence (score ${formatScore(rec.score)}/100). Confirm against current USPSTF sources.`
        : `Low confidence (score ${formatScore(rec.score)}/100). Guidance may be outdated or superseded.`;

  return [
    `Based on ${rec.topic}, the current USPSTF grade is ${current?.grade ?? "unknown"} for ${current?.population ?? "the listed population"}.`,
    `Publication date: ${current?.publication_date ?? "unknown"}. Trust score: ${formatScore(rec.score)}/100.`,
    staleNote,
    "Demo response (offline). Configure geminiQaConfig.apiKey for live answers. Not clinical advice.",
  ].join("\n\n");
}

async function callGemini(question, matches) {
  const apiKey = geminiQaConfig.apiKey?.trim();
  const hasLiveKey = apiKey && !apiKey.includes("YOUR_REFERRER");
  if (!hasLiveKey) {
    if (useLocalDemo) {
      return buildDemoAnswer(question, matches);
    }
    throw new Error(
      "Gemini Q&A API key is not configured. Add geminiQaConfig.apiKey to web/firebase-config.js.",
    );
  }

  const model = geminiQaConfig.model || "gemini-2.5-flash";
  const contextBlocks = matches
    .map(
      (rec, index) =>
        `--- Recommendation ${index + 1} ---\n${buildRecommendationContext(rec)}`,
    )
    .join("\n\n");

  const prompt = `You are assisting with a preventive-care research demo grounded in USPSTF-style recommendations. This is NOT clinical advice.

User question:
${question}

Matched recommendation context from our trust-decay corpus:
${contextBlocks}

Instructions:
1. Answer the user's preventive-care question using the matched recommendation context above.
2. In your answer, explicitly state whether you are relying on guidance that may be stale or superseded, and cite the trust score(s) you used.
3. Mention the USPSTF grade and population when relevant.
4. If the context is insufficient, say so briefly instead of inventing guidance.
5. Keep the response concise (under 200 words).`;

  const url = `${GEMINI_API_BASE}/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`;
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contents: [{ parts: [{ text: prompt }] }],
    }),
  });

  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Gemini API error (${response.status}): ${detail.slice(0, 200)}`);
  }

  const payload = await response.json();
  const text = payload?.candidates?.[0]?.content?.parts?.[0]?.text;
  if (!text) {
    throw new Error("Gemini returned an empty response.");
  }
  return text.trim();
}

function setQaLoading(isLoading) {
  const submit = document.getElementById("qa-submit");
  const input = document.getElementById("qa-input");
  submit.disabled = isLoading || submit.dataset.cooldown === "true";
  input.disabled = isLoading || input.dataset.cooldown === "true";
  submit.textContent = isLoading ? "Loading…" : "Ask Coach";
}

function startQaCooldown() {
  const submit = document.getElementById("qa-submit");
  const input = document.getElementById("qa-input");
  const note = document.getElementById("qa-cooldown");
  const endsAt = Date.now() + QA_COOLDOWN_MS;

  submit.dataset.cooldown = "true";
  input.dataset.cooldown = "true";
  submit.disabled = true;
  input.disabled = true;
  note.hidden = false;

  const tick = () => {
    const remaining = Math.max(0, endsAt - Date.now());
    if (remaining === 0) {
      delete submit.dataset.cooldown;
      delete input.dataset.cooldown;
      submit.disabled = false;
      input.disabled = false;
      note.hidden = true;
      note.textContent = "";
      return;
    }
    const seconds = Math.ceil(remaining / 1000);
    note.textContent = `Free-tier cooldown — next question in ${seconds}s`;
    window.setTimeout(tick, 250);
  };
  tick();
}

function renderQaResult({ answer, matches }) {
  const result = document.getElementById("qa-result");
  const badge = document.getElementById("qa-trust-badge");
  const matched = document.getElementById("qa-matched");
  const answerEl = document.getElementById("qa-answer");
  const errorEl = document.getElementById("qa-error");

  errorEl.hidden = true;
  result.hidden = false;

  const score = worstMatchedScore(matches);
  const meta = trustBadgeMeta(score);
  badge.className = `trust-badge ${meta.className}`;
  badge.textContent = meta.label;
  badge.title = meta.detail;

  matched.textContent = `Matched: ${matches.map((rec) => rec.topic).join("; ")}`;

  answerEl.innerHTML = formatAnswerParagraphs(answer);
}

function formatAnswerParagraphs(text) {
  return escapeHtml(text)
    .split(/\n{2,}/)
    .map((block) => `<p>${block.replaceAll("\n", "<br>")}</p>`)
    .join("");
}

function showQaError(message) {
  const errorEl = document.getElementById("qa-error");
  const result = document.getElementById("qa-result");
  result.hidden = true;
  errorEl.hidden = false;
  errorEl.textContent = message;
}

async function handleQaSubmit(event) {
  event.preventDefault();
  const input = document.getElementById("qa-input");
  const question = input.value.trim();
  if (!question) return;

  if (recommendations.length === 0) {
    showQaError("Recommendation data is still loading. Try again in a moment.");
    return;
  }

  const matches = findRelevantRecommendations(question);
  if (matches.length === 0) {
    showQaError(
      "No matching topic found. Try naming a screening area (e.g. breast, colorectal, cervical, prostate).",
    );
    return;
  }

  setQaLoading(true);
  document.getElementById("qa-error").hidden = true;

  try {
    const answer = await callGemini(question, matches);
    renderQaResult({ answer, matches });
    startQaCooldown();
  } catch (error) {
    console.error(error);
    showQaError(
      error instanceof Error ? error.message : "Failed to get an answer from Gemini.",
    );
  } finally {
    setQaLoading(false);
  }
}

function bindQaForm() {
  document.getElementById("qa-form").addEventListener("submit", handleQaSubmit);
}

function compareRows(a, b) {
  const dir = sortState.direction === "asc" ? 1 : -1;
  const col = sortState.column;

  if (col === "score") {
    return (a.score - b.score) * dir;
  }
  if (col === "grade") {
    return String(a.grade).localeCompare(String(b.grade)) * dir;
  }
  if (col === "why") {
    return String(a.why).localeCompare(String(b.why)) * dir;
  }
  return String(a.topic).localeCompare(String(b.topic)) * dir;
}

function scoreClass(score) {
  if (score < 60) return "score-low";
  if (score < 80) return "score-mid";
  return "score-high";
}

function whoopStatusLabel(score) {
  if (score >= TRUST_HIGH) return "Optimal";
  if (score >= TRUST_MID) return "Moderate";
  return "Low";
}

function formatHeaderDate(value) {
  if (!value) return "Today";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Today";
  const now = new Date();
  const sameDay =
    date.getDate() === now.getDate() &&
    date.getMonth() === now.getMonth() &&
    date.getFullYear() === now.getFullYear();
  if (sameDay) return "Today";
  return date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function ringSvg(score, size = "large", animateFromZero = false) {
  const pct = Math.max(0, Math.min(100, Number(score) || 0));
  const cls = scoreClass(pct);
  const r = size === "large" ? 42 : 20;
  const circumference = 2 * Math.PI * r;
  const offset = circumference - (pct / 100) * circumference;
  const startOffset = animateFromZero ? circumference : offset;
  const viewBox = size === "large" ? "0 0 100 100" : "0 0 44 44";
  const cx = size === "large" ? 50 : 22;
  const trackClass = size === "large" ? "ring-track" : "mini-ring-track";
  const progClass = size === "large" ? "ring-progress" : "mini-ring-progress";

  return `
    <svg viewBox="${viewBox}" aria-hidden="true">
      <circle class="${trackClass}" cx="${cx}" cy="${cx}" r="${r}" />
      <circle
        class="${progClass} ${cls}"
        cx="${cx}"
        cy="${cx}"
        r="${r}"
        stroke-dasharray="${circumference}"
        stroke-dashoffset="${startOffset}"
        data-target-offset="${offset}"
      />
    </svg>
  `;
}

function animateRings(root) {
  if (!root) return;
  requestAnimationFrame(() => {
    root.querySelectorAll("[data-target-offset]").forEach((circle) => {
      circle.style.strokeDashoffset = circle.dataset.targetOffset;
    });
    root.classList.add("is-ready");
  });
}

function renderRecoveryHero(health) {
  const container = document.getElementById("recovery-hero");
  if (!container || !health) return;

  const score = Number(health.average_trust_score) || 0;
  const cls = scoreClass(score);
  const status = whoopStatusLabel(score);

  container.innerHTML = `
    <div class="recovery-ring-wrap" role="img" aria-label="Corpus trust score ${formatScore(score)}">
      ${ringSvg(score, "large", true)}
      <div class="ring-center">
        <span class="ring-score ${cls}">${formatScore(score)}</span>
        <span class="ring-label">Trust</span>
        <span class="ring-status">${status} · ${health.topic_count ?? 0} topics</span>
      </div>
    </div>
  `;
  animateRings(container.querySelector(".recovery-ring-wrap"));
}

function updateHeaderMeta(health) {
  const el = document.getElementById("header-meta");
  if (!el || !health) return;
  const label = formatHeaderDate(health.run_timestamp);
  el.textContent = label;
  if (health.run_timestamp) {
    el.dateTime = new Date(health.run_timestamp).toISOString();
  }
}

function renderHealth(health) {
  const container = document.getElementById("health-stats");
  if (!health) {
    document.getElementById("recovery-hero").innerHTML =
      `<p class="error">Data unavailable</p>`;
    return;
  }

  renderRecoveryHero(health);
  updateHeaderMeta(health);

  if (!container) return;

  container.innerHTML = `
    <article class="stat-pill">
      <p class="stat-pill-value">${health.topic_count ?? "—"}</p>
      <p class="stat-pill-label">Topics</p>
    </article>
    <article class="stat-pill warn">
      <p class="stat-pill-value">${health.superseded_above_threshold_count ?? 0}</p>
      <p class="stat-pill-label">Stale flags</p>
    </article>
    <article class="stat-pill">
      <p class="stat-pill-value">${health.recommendation_count ?? "—"}</p>
      <p class="stat-pill-label">Records</p>
    </article>
  `;
}

function renderMiniRing(score) {
  const pct = Number(score) || 0;
  const cls = scoreClass(pct);
  return `
    <div class="mini-ring">
      ${ringSvg(pct, "small")}
      <span class="mini-ring-num ${cls}">${formatScore(pct)}</span>
    </div>
  `;
}

function sortChipLabel(column) {
  const labels = { score: "Score", topic: "Topic", grade: "Grade" };
  const base = labels[column] ?? column;
  if (sortState.column !== column) return base;
  const arrow = sortState.direction === "asc" ? " ↑" : " ↓";
  return base + arrow;
}

function renderTable() {
  const container = document.getElementById("topic-cards");
  const status = document.getElementById("table-status");

  if (!container) return;

  if (rows.length === 0) {
    container.innerHTML = `<p class="empty">No recommendations available.</p>`;
    if (status) status.textContent = "";
    return;
  }

  const sorted = [...rows].sort(compareRows);
  if (status) {
    status.textContent = `${sorted.length} guidelines tracked`;
  }

  container.innerHTML = sorted
    .map((row, index) => {
      const lowClass = row.score < TRUST_MID ? " score-low-card" : "";
      const population = row.current?.population ?? "";
      return `
      <article class="whoop-card${lowClass}" style="--i: ${index}">
        ${renderMiniRing(row.score)}
        <div>
          <h3 class="card-title">${escapeHtml(row.topic)}</h3>
          <p class="card-meta">${escapeHtml(row.why)}</p>
          ${population ? `<p class="card-population">${escapeHtml(population)}</p>` : ""}
        </div>
        <span class="grade-badge">${escapeHtml(row.grade)}</span>
      </article>
    `;
    })
    .join("");
}

function updateSortHeaders() {
  document.querySelectorAll(".sort-chip").forEach((chip) => {
    const column = chip.dataset.sort;
    chip.classList.toggle("active", column === sortState.column);
    chip.textContent = sortChipLabel(column);
  });
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function loadCorpusHealth() {
  const ref = doc(db, CORPUS_HEALTH_COLLECTION, CORPUS_HEALTH_DOC_ID);
  const snap = await getDoc(ref);
  return snap.exists() ? snap.data() : null;
}

async function loadRecommendations() {
  const snap = await getDocs(collection(db, RECOMMENDATIONS_COLLECTION));
  return snap.docs.map(normalizeRecommendation);
}

async function loadDashboardData() {
  if (useLocalDemo) {
    return loadLocalDemoData();
  }
  return Promise.all([loadCorpusHealth(), loadRecommendations()]);
}

function showError(message) {
  const hero = document.getElementById("recovery-hero");
  if (hero) hero.innerHTML = `<p class="error">${escapeHtml(message)}</p>`;
  const cards = document.getElementById("topic-cards");
  if (cards) cards.innerHTML = `<p class="error">${escapeHtml(message)}</p>`;
  const stats = document.getElementById("health-stats");
  if (stats) stats.innerHTML = "";
}

function bindSortHandlers() {
  document.querySelectorAll(".sort-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const column = chip.dataset.sort;
      if (sortState.column === column) {
        sortState.direction = sortState.direction === "asc" ? "desc" : "asc";
      } else {
        sortState.column = column;
        sortState.direction = column === "score" ? "asc" : "asc";
      }
      updateSortHeaders();
      renderTable();
    });
  });
}

function bindNav() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = document.getElementById(btn.dataset.target);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      document.querySelectorAll(".nav-item").forEach((item) => {
        item.classList.toggle("active", item === btn);
      });
    });
  });
}

function bindSuggestions() {
  document.querySelectorAll(".suggestion-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const input = document.getElementById("qa-input");
      input.value = chip.dataset.question ?? "";
      input.focus();
      document.getElementById("coach")?.scrollIntoView({ behavior: "smooth" });
      document.querySelectorAll(".nav-item").forEach((item) => {
        item.classList.toggle("active", item.dataset.target === "coach");
      });
    });
  });
}

async function init() {
  bindQaForm();
  bindSortHandlers();
  bindNav();
  bindSuggestions();
  updateSortHeaders();
  renderDemoBanner();

  try {
    const [health, loadedRecommendations] = await loadDashboardData();
    renderHealth(health);
    recommendations = loadedRecommendations;
    rows = recommendations;
    renderTable();
  } catch (error) {
    console.error(error);
    showError(
      error instanceof Error
        ? error.message
        : useLocalDemo
          ? "Failed to load local demo data."
          : "Failed to load data from Firestore.",
    );
  }
}

init();
