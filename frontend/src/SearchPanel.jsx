import { useEffect, useRef, useState } from 'react'
import { errorMessage } from './api.js'
import { splitHighlightedSegments } from './highlight.js'

const RECENT_KEY = 'recall.recentSearches'
const MAX_RECENT = 5

const EXAMPLE_QUESTIONS = [
  'How can an application keep working when a machine fails?',
  'How can I find neighborhoods within a ten-minute drive of a hospital?',
  'Why should ZIP codes be stored as text instead of numbers?',
  'Why was County Fairgrounds recommended as the primary emergency shelter?',
]

function loadRecentSearches() {
  try {
    const raw = window.localStorage.getItem(RECENT_KEY)
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item) => typeof item === 'string' && item.trim()).slice(0, MAX_RECENT)
  } catch {
    return []
  }
}

function saveRecentSearches(items) {
  try {
    window.localStorage.setItem(RECENT_KEY, JSON.stringify(items.slice(0, MAX_RECENT)))
  } catch {
    // Ignore storage errors (private mode, quota, disabled storage).
  }
}

async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // Fall through to legacy copy path.
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  } catch {
    return false
  }
}

function SearchPanel({
  ready,
  documents,
  documentId,
  onDocumentChange,
  activePassageId,
  onOpenResult,
}) {
  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(3)
  const [rerank, setRerank] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [response, setResponse] = useState(null)
  const [searchedQuery, setSearchedQuery] = useState('')
  const [wasReranked, setWasReranked] = useState(false)
  const [recentSearches, setRecentSearches] = useState(loadRecentSearches)
  const [copiedId, setCopiedId] = useState(null)
  const copyTimerRef = useRef(null)

  const readyDocs = documents.filter((doc) => doc.status === 'ready')

  useEffect(() => () => clearTimeout(copyTimerRef.current), [])

  function recordRecent(queryText) {
    setRecentSearches((prev) => {
      const next = [
        queryText,
        ...prev.filter((item) => item.toLowerCase() !== queryText.toLowerCase()),
      ].slice(0, MAX_RECENT)
      saveRecentSearches(next)
      return next
    })
  }

  async function runSearch(queryText) {
    const trimmed = queryText.trim()
    if (!ready || loading || !trimmed) return
    setLoading(true)
    setError('')
    recordRecent(trimmed)

    try {
      const res = await fetch('/api/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: trimmed,
          top_k: topK,
          document_id: documentId || null,
          rerank: Boolean(rerank),
        }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        throw new Error(errorMessage(data, 'Search failed. Check that Recall is running, then try again.'))
      }
      setResponse(data)
      setSearchedQuery(data.question || trimmed)
      setWasReranked(Boolean(rerank))
    } catch (err) {
      setResponse(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  function handleSubmit(event) {
    event.preventDefault()
    runSearch(question)
  }

  function handleQuickQuestion(text) {
    setQuestion(text)
    if (ready && !loading) runSearch(text)
  }

  async function handleCopyCitation(event, result) {
    event.stopPropagation()
    const citation = `${result.filename}, p. ${result.page_number}`
    const ok = await copyText(citation)
    if (!ok) return
    clearTimeout(copyTimerRef.current)
    setCopiedId(result.passage_id)
    copyTimerRef.current = setTimeout(() => setCopiedId(null), 1600)
  }

  function handleExcerptClick(result) {
    if (window.getSelection?.()?.toString()) return
    onOpenResult(result)
  }

  const scoreTitle = wasReranked
    ? 'Original cosine similarity from retrieval, not the rerank order or a percentage.'
    : 'Cosine similarity: higher means a closer match. It is not a percentage.'

  return (
    <section className="workbench" aria-label="Search course notes">
      <form className="composer" onSubmit={handleSubmit}>
        <label htmlFor="question" className="composer-label">Ask a question about your notes</label>

        <div className="search-row">
          <input
            id="question"
            type="text"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="How does failover work?"
            maxLength={2000}
          />
          <button type="submit" className="btn-primary" disabled={!ready || loading || !question.trim()}>
            {loading ? 'Searching…' : 'Search'}
          </button>
        </div>

        {recentSearches.length > 0 && (
          <div className="recent-bar" aria-label="Recent searches">
            <span className="recent-label">Recent</span>
            <div className="recent-list">
              {recentSearches.map((item) => (
                <button
                  key={item}
                  type="button"
                  className="recent-chip"
                  title={item}
                  disabled={loading}
                  onClick={() => handleQuickQuestion(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="options">
          <label className="option-field">
            <span>Search in</span>
            <select value={documentId} onChange={(event) => onDocumentChange(event.target.value)}>
              <option value="">All documents</option>
              {readyDocs.map((doc) => (
                <option key={doc.document_id} value={doc.document_id}>{doc.filename}</option>
              ))}
            </select>
          </label>

          <label className="option-field">
            <span>Results</span>
            <select value={topK} onChange={(event) => setTopK(Number(event.target.value))}>
              {[1, 3, 5, 10].map((n) => (
                <option key={n} value={n}>{n}</option>
              ))}
            </select>
          </label>

          <label className="check-option">
            <input
              type="checkbox"
              checked={rerank}
              onChange={(event) => setRerank(event.target.checked)}
              disabled={loading}
            />
            <span>Rerank results</span>
          </label>
        </div>

        <p className="composer-hint" role={loading ? 'status' : undefined}>
          {loading && rerank
            ? 'Searching and reranking with MiniLM-L2… the first run may take a moment.'
            : 'Reranking reorders results by relevance; first run may take a moment.'}
        </p>
      </form>

      {error && <p className="feedback is-error" role="alert">{error}</p>}

      {!response && !error && (
        <div className="examples-area">
          <div className="examples-head">
            <h2 className="examples-title">Try an example</h2>
            <span className="examples-hint">
              {!ready
                ? 'Search turns on when Recall is ready.'
                : readyDocs.length === 0
                  ? 'Upload a PDF to search.'
                  : 'Click to search your notes.'}
            </span>
          </div>
          <div className="examples-grid">
            {EXAMPLE_QUESTIONS.map((sample) => (
              <button
                key={sample}
                type="button"
                className="example-btn"
                disabled={!ready || loading}
                onClick={() => handleQuickQuestion(sample)}
              >
                {sample}
              </button>
            ))}
          </div>
        </div>
      )}

      {response && (response.results.length === 0 ? (
        <p className="desk-prompt">{response.message}</p>
      ) : (
        <div className="results-area">
          <div className="results-bar">
            <p className="results-count">
              {response.results.length} {response.results.length === 1 ? 'passage' : 'passages'}
            </p>
            <p className="results-note">
              {wasReranked
                ? 'Reordered with reranking; scores show initial cosine similarity.'
                : 'Click a passage to open it in the PDF.'}
            </p>
          </div>

          <ol className="results">
            {response.results.map((result, index) => {
              const isActive = activePassageId === result.passage_id
              const isCopied = copiedId === result.passage_id
              const segments = splitHighlightedSegments(result.text, searchedQuery)

              return (
                <li
                  key={result.passage_id}
                  className={`excerpt${index === 0 ? ' is-top' : ''}${isActive ? ' is-active' : ''}`}
                  onClick={() => handleExcerptClick(result)}
                >
                  <div className="folio">
                    <span className="folio-page">
                      <span className="folio-label">Page</span>
                      <span className="folio-num">{result.page_number}</span>
                    </span>
                    <span className="folio-rank">{index === 0 ? 'Top match' : `#${index + 1}`}</span>
                  </div>
                  <div className="excerpt-body">
                    <div className="excerpt-head">
                      <strong className="excerpt-file">{result.filename}</strong>
                      <div className="excerpt-actions">
                        <span className="score" title={scoreTitle}>
                          Cosine {result.score.toFixed(2)}
                        </span>
                        <button
                          type="button"
                          className={`excerpt-btn${isCopied ? ' is-copied' : ''}`}
                          onClick={(event) => handleCopyCitation(event, result)}
                        >
                          {isCopied ? 'Copied' : 'Copy citation'}
                        </button>
                        <button
                          type="button"
                          className="excerpt-btn open-btn"
                          onClick={(event) => {
                            event.stopPropagation()
                            onOpenResult(result)
                          }}
                        >
                          Open PDF
                        </button>
                      </div>
                    </div>
                    <p className="excerpt-text">
                      {segments.map((segment, segIndex) =>
                        segment.match ? (
                          <mark key={segIndex} className="term-mark">
                            {segment.text}
                          </mark>
                        ) : (
                          segment.text
                        ),
                      )}
                    </p>
                  </div>
                </li>
              )
            })}
          </ol>
        </div>
      ))}
    </section>
  )
}

export default SearchPanel
