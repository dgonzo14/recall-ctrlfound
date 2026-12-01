import { useState } from 'react'
import { errorMessage } from './api.js'


function SearchPanel({ ready, documents }) {
    const [question, setQuestion] = useState('')
    const [topK, setTopK] = useState(3)
    const [documentId, setDocumentId] = useState('') // '' means "all documents"
    const [loading, setLoading] = useState(false)
    const [error, setError] = useState('')
    const [response, setResponse] = useState(null)

    async function handleSubmit(event) {
        event.preventDefault() // stop the browser from reloading the page
        setLoading(true)
        setError('')

        try {
            const res = await fetch('/api/search', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ question, top_k: topK, document_id: documentId || null }),
            })
            // If the reply isn't JSON (e.g. the API is down), use an empty object instead of crashing.
            const data = await res.json().catch(() => ({}))
            if (!res.ok) throw new Error(errorMessage(data, 'Search failed. Check that Recall is running, then try again.'))
            setResponse(data)
        } catch (err) {
            setResponse(null)
            setError(err.message)
        } finally {
            setLoading(false) // runs whether it worked or not
        }
    }

    return (
        <section className="panel">
            <form onSubmit={handleSubmit}>
                <label htmlFor="question">Ask a question about your notes</label>
                <div className="search-row">
                    <input
                        id="question"
                        type="text"
                        value={question}
                        onChange={(event) => setQuestion(event.target.value)}
                        placeholder="How does failover work?"
                        maxLength={2000}
                    />
                    <button type="submit" disabled={!ready || loading || !question.trim()}>
                        {loading ? 'Searching…' : 'Search'}
                    </button>
                </div>

                <div className="options">
                    <label className="inline">
                        Search in
                        <select value={documentId} onChange={(event) => setDocumentId(event.target.value)}>
                            <option value="">All documents</option>
                            {documents
                                .filter((doc) => doc.status === 'ready')
                                .map((doc) => (
                                    <option key={doc.document_id} value={doc.document_id}>
                                        {doc.filename}
                                    </option>
                                ))}
                        </select>
                    </label>

                    <label className="inline">
                        Results
                        <select value={topK} onChange={(event) => setTopK(Number(event.target.value))}>
                            {[1, 3, 5, 10].map((n) => (
                                <option key={n} value={n}>
                                    {n}
                                </option>
                            ))}
                        </select>
                    </label>
                </div>
            </form>

            {!ready && <p className="hint">Search turns on when Recall is ready.</p>}
            {error && <p className="error" role="alert">{error}</p>}

            {response &&
                (response.results.length === 0 ? (
                    <p className="hint">{response.message}</p>
                ) : (
                    <ol className="results">
                        {response.results.map((result) => (
                            <li key={result.passage_id} className="result">
                                <div className="result-meta">
                                    <strong>{result.filename}</strong>
                                    <span>Page {result.page_number}</span>
                                    <span
                                        className="score"
                                        title="Cosine similarity: higher means a closer match. It is not a percentage."
                                    >
                                        Similarity {result.score.toFixed(2)}
                                    </span>
                                </div>
                                <p className="result-text">{result.text}</p>
                            </li>
                        ))}
                    </ol>
                ))}
        </section>
    )
}

export default SearchPanel