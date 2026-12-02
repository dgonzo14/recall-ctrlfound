const STOPWORDS = new Set([
  'the', 'and', 'for', 'are', 'but', 'not', 'you', 'all', 'can', 'was', 'were',
  'has', 'have', 'had', 'been', 'being', 'does', 'did', 'will', 'would', 'could',
  'should', 'may', 'might', 'must', 'what', 'when', 'where', 'which', 'who', 'whom',
  'why', 'how', 'that', 'this', 'these', 'those', 'they', 'them', 'their', 'there',
  'then', 'than', 'with', 'from', 'into', 'onto', 'upon', 'about', 'over', 'under',
  'within', 'without', 'between', 'through', 'during', 'before', 'after', 'above',
  'below', 'its', 'our', 'your', 'his', 'her', 'she', 'him', 'nor', 'too', 'very',
  'just', 'also', 'only', 'such', 'more', 'most', 'some', 'any', 'each', 'few',
  'own', 'same', 'other', 'instead', 'because', 'per', 'via',
])

function escapeRegExp(value) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

export function extractQueryTerms(query) {
  const words = (query ?? '').toLowerCase().match(/[a-z0-9]+/g) ?? []
  const terms = new Set()
  for (const word of words) {
    if (word.length < 3 || STOPWORDS.has(word)) continue
    terms.add(word)
    if (word.length >= 5 && word.endsWith('s') && !word.endsWith('ss')) {
      terms.add(word.slice(0, -1))
    }
  }
  return [...terms].sort((a, b) => b.length - a.length)
}

export function splitHighlightedSegments(text, query) {
  if (!text) return []
  const terms = extractQueryTerms(query)
  if (terms.length === 0) return [{ text, match: false }]

  const regex = new RegExp(`\\b(${terms.map(escapeRegExp).join('|')})\\b`, 'gi')
  return text
    .split(regex)
    .map((part, index) => ({ text: part, match: index % 2 === 1 }))
    .filter((segment) => segment.text)
}

function normalizeForPdf(value) {
  return (value ?? '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/[\u201c\u201d]/g, '"')
    .replace(/[\u2013\u2014]/g, '-')
    .replace(/\s+/g, '')
}

// Match a pypdf passage string against pdf.js textContentItemsStr.
// Returns inclusive { start, end } item indices, or null when no clean match exists.
export function findPassageSpan(itemsStr, passageText) {
  if (!Array.isArray(itemsStr) || itemsStr.length === 0) return null
  const target = normalizeForPdf(passageText)
  if (target.length < 8) return null

  let pageNorm = ''
  const charToItem = []
  for (let i = 0; i < itemsStr.length; i++) {
    const chunk = normalizeForPdf(itemsStr[i])
    if (!chunk) continue
    pageNorm += chunk
    for (let c = 0; c < chunk.length; c++) charToItem.push(i)
  }
  if (!pageNorm) return null

  // 1. Exact whitespace- and case-normalized match.
  const exact = pageNorm.indexOf(target)
  if (exact !== -1) {
    return {
      start: charToItem[exact],
      end: charToItem[exact + target.length - 1],
    }
  }

  // 2. Bounded head/tail anchor match for minor pypdf vs pdf.js diffs (e.g. hyphenation or bullets).
  const anchorLen = Math.min(36, Math.floor(target.length / 2))
  if (anchorLen < 12) return null

  let headMatch = -1
  let headOffset = 0
  const maxHead = Math.min(120, target.length - anchorLen)
  for (let offset = 0; offset <= maxHead; offset += 8) {
    const idx = pageNorm.indexOf(target.slice(offset, offset + anchorLen))
    if (idx !== -1) {
      headMatch = idx
      headOffset = offset
      break
    }
  }
  if (headMatch === -1) return null

  const maxSpan = Math.max(Math.ceil(target.length * 1.45), target.length + 120)
  const minTailOffset = Math.max(headOffset + anchorLen, target.length - anchorLen - 120)
  for (let offset = target.length - anchorLen; offset >= minTailOffset; offset -= 8) {
    const probe = target.slice(offset, offset + anchorLen)
    const idx = pageNorm.indexOf(probe, headMatch)
    if (idx !== -1 && idx + anchorLen - headMatch <= maxSpan) {
      return {
        start: charToItem[headMatch],
        end: charToItem[idx + anchorLen - 1],
      }
    }
  }

  return null
}
