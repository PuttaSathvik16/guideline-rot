/**
 * Card component — hero, tile, and compact variants.
 */

/** @typedef {'hero' | 'tile' | 'compact'} CardVariant */

/**
 * @param {object} options
 * @param {CardVariant} [options.variant='tile']
 * @param {string} [options.title]
 * @param {string} [options.body]
 * @param {HTMLElement | HTMLElement[]} [options.content] Custom inner content
 * @param {string} [options.className] Extra classes
 * @returns {HTMLElement}
 */
export function createCard({
  variant = "tile",
  title = "",
  body = "",
  content = null,
  className = "",
}) {
  const card = document.createElement("article");
  card.className = ["ds-card", `ds-card--${variant}`, className]
    .filter(Boolean)
    .join(" ");

  if (content) {
    const nodes = Array.isArray(content) ? content : [content];
    card.append(...nodes);
    return card;
  }

  if (title) {
    const h = document.createElement("h3");
    h.className = "ds-card__title";
    h.textContent = title;
    card.appendChild(h);
  }

  if (body) {
    const p = document.createElement("p");
    p.className = "ds-card__body";
    p.textContent = body;
    card.appendChild(p);
  }

  return card;
}

/**
 * @param {HTMLElement} container
 * @param {Parameters<typeof createCard>[0]} options
 */
export function mountCard(container, options) {
  container.replaceChildren(createCard(options));
}
