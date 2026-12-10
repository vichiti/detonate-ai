// Pure helpers that turn the verdict's evidence into things to draw. No Vue, easy to test.

export const CARD = { width: 280, height: 250, gap: 70 } // redirect map card size, CSS pixels
export const MIN_BOX = 32 // smallest box a finger can tap, CSS pixels
export const TINY_POINTS = 4 // smaller than any readable text (sample 4's hidden line is 1.3 pt)

/** Hops grouped by link: { 'link 1': [hop, ...], ... } in order. */
export function hopsByLink(evidence) {
  const groups = {}
  for (const hop of evidence.filter((e) => e.type === 'hop')) {
    ;(groups[hop.item] ||= []).push(hop)
  }
  for (const hops of Object.values(groups)) hops.sort((a, b) => a.index - b.index)
  return groups
}

/** Vue Flow nodes and edges for one link's hops, top to bottom (phones are tall). */
export function mapOf(hops, moveLabel) {
  const nodes = hops.map((hop, i) => ({
    id: `hop-${hop.index}`,
    type: 'hop',
    position: { x: 0, y: i * (CARD.height + CARD.gap) },
    data: hop,
  }))
  const edges = hops.slice(1).map((hop, i) => ({
    id: `move-${hop.index}`,
    source: `hop-${hops[i].index}`,
    target: `hop-${hop.index}`,
    label: moveLabel(hop.found_by === 'browser_agent' ? 'agent' : hop.arrived_by),
    style: { strokeWidth: 3 },
  }))
  return { nodes, edges, height: hops.length * (CARD.height + CARD.gap) - CARD.gap }
}

/** Short "host/path" for a card. */
export function shortUrl(url) {
  try {
    const parts = new URL(url)
    return parts.host + parts.pathname
  } catch {
    return url
  }
}

/** Everything to box on the document: one entry per clause box and per hidden-text spot. */
export function documentBoxes(evidence) {
  const boxes = []
  for (const item of evidence) {
    if (item.type === 'clause') {
      item.boxes.forEach((box, i) => boxes.push({
        id: `${item.clause_id}-${i}`, kind: 'clause', page: box.page, bbox: box.bbox,
        red: item.severity === 'high', clause: item,
      }))
    } else if (item.type === 'hidden_text') {
      boxes.push({ id: `hidden-${item.page}-${item.bbox.join('-')}`, kind: 'hidden', page: item.page,
        bbox: item.bbox, red: true, hidden: item })
    }
  }
  return boxes
}

/**
 * Where a PDF box goes on screen. bbox is in PDF points, origin top-left (as PyMuPDF gives it);
 * scale = CSS pixels per point. Small boxes grow around their centre so they can be tapped;
 * `tiny` marks marks too small to read on paper (shown dashed, e.g. a 1-pt hidden line).
 */
export function screenRect(bbox, scale) {
  const [x0, y0, x1, y1] = bbox
  let left = x0 * scale
  let top = y0 * scale
  let width = (x1 - x0) * scale
  let height = (y1 - y0) * scale
  const tiny = x1 - x0 < TINY_POINTS || y1 - y0 < TINY_POINTS
  if (height < MIN_BOX) {
    top -= (MIN_BOX - height) / 2
    height = MIN_BOX
  }
  if (width < MIN_BOX) {
    left -= (MIN_BOX - width) / 2
    width = MIN_BOX
  }
  return { left, top, width, height, tiny }
}
