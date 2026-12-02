function formatDate(iso) {
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function DocumentsPanel({ library, ready, selectedDocumentId, onSelectDocument }) {
  const documents = library?.documents ?? []
  const passageCount = library?.passage_count ?? 0

  return (
    <section className="shelf-section shelf-docs">
      <div className="shelf-head">
        <h2>Your documents</h2>
        {library && documents.length > 0 && (
          <span className="doc-summary">
            {documents.length} {documents.length === 1 ? 'PDF' : 'PDFs'}, {passageCount}{' '}
            {passageCount === 1 ? 'passage' : 'passages'}
          </span>
        )}
      </div>

      {!library ? (
        <p className="shelf-hint">
          {ready ? 'Loading indexed documents…' : 'Indexed PDFs appear here once Recall connects.'}
        </p>
      ) : documents.length === 0 ? (
        <p className="shelf-hint">No PDFs indexed yet. Upload one above.</p>
      ) : (
        <ul className="doc-list">
          {documents.map((doc) => {
            const isSelected = selectedDocumentId === doc.document_id
            const stats = `${doc.page_count} ${doc.page_count === 1 ? 'page' : 'pages'}, ${doc.passage_count} ${doc.passage_count === 1 ? 'passage' : 'passages'}`

            return (
              <li key={doc.document_id}>
                {doc.status === 'ready' ? (
                  <button
                    type="button"
                    className={`doc-item${isSelected ? ' is-selected' : ''}`}
                    aria-pressed={isSelected}
                    title={isSelected ? 'Click to search all documents' : 'Click to search only this PDF'}
                    onClick={() => onSelectDocument(doc.document_id)}
                  >
                    <strong className="doc-name">{doc.filename}</strong>
                    <span className="doc-meta-row">
                      <span className="doc-meta">{stats}</span>
                      {isSelected && <span className="doc-scope">Scoped</span>}
                    </span>
                    <span className="doc-date">Added {formatDate(doc.indexed_at)}</span>
                  </button>
                ) : (
                  <div className="doc-item is-incomplete">
                    <strong className="doc-name">{doc.filename}</strong>
                    <span className="doc-meta">{stats}</span>
                    <p className="doc-warning">Indexing didn’t finish. Upload this PDF again to repair it.</p>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

export default DocumentsPanel
