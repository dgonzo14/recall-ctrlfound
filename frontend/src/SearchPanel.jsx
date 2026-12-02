import { useState } from 'react'
import { errorMessage } from './api.js'

function SearchPanel({ ready, documents, documentId, onDocumentChange }) {
  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(3)
  const [rerank, setRerank] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [response, setResponse] = useState(null)
  const [wasReranked, setWasReranked] = useState(false)

  const readyDocs = documents.filter((doc) => doc.status === 'ready')

  async function handleSubmit(event) {
    event.preventDefault()
    if (!ready || !question.trim()) return
    setLoading(true)
    setError('')

    try {
      const res = await fetch('/api/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question,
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
      setWasReranked(Boolean(rerank))
    } catch (err) {
      setResponse(null)
      setError(err.message)
    } finally {
      setLoading(false)
    }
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
            ? 'Searching and reranking with MiniLM-L2… the first reranked search may take a moment.'
            : 'Reranking reorders results by relevance; first run may take a moment.'}
        </p>
      </form>

      {error && <p className="feedback is-error" role="alert">{error}</p>}

      {!response && !error && (
        <p className="desk-prompt">
          {!ready
            ? 'Search turns on when Recall is ready.'
            : readyDocs.length === 0
              ? 'Upload a text-based PDF to start searching your notes.'
              : 'Ask in your own words. Recall returns original passages and page numbers from your PDFs.'}
        </p>
      )}

      {response && (response.results.length === 0 ? (
        <p className="desk-prompt">{response.message}</p>
      ) : (
        <div className="results-area">
          <div className="results-bar">
            <p className="results-count">
              {response.results.length} {response.results.length === 1 ? 'passage' : 'passages'}
            </p>
            {wasReranked && (
              <p className="results-note">
                Reordered with reranking; scores still show initial cosine similarity.
              </p>
            )}
          </div>

          <ol className="results">
            {response.results.map((result, index) => (
              <li key={result.passage_id} className={index === 0 ? 'excerpt is-top' : 'excerpt'}>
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
                    <span className="score" title={scoreTitle}>Cosine {result.score.toFixed(2)}</span>
                  </div>
                  <p className="excerpt-text">{result.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </section>
  )
}

export default SearchPanel
