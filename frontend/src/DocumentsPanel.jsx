function formatDate(iso) {
  return new Date(iso).toLocaleString()
}

function DocumentsPanel({ library }) {
  if (!library) return null // nothing loaded yet: draw nothing

  const { documents, passage_count } = library

  return (
    <section className="panel">
      <h2>Your documents</h2>

      {documents.length === 0 ? (
        <p className="hint">No PDFs yet. Upload one above.</p>
      ) : (
        <>
          <p className="hint small">
            {documents.length} {documents.length === 1 ? 'PDF' : 'PDFs'} · {passage_count} passages in
            the index
          </p>
          <ul className="doc-list">
            {documents.map((doc) => (
              <li key={doc.document_id}>
                <strong>{doc.filename}</strong>
                <p className="hint small">
                  {doc.page_count} pages · {doc.passage_count} passages · added {formatDate(doc.indexed_at)}
                </p>
                {doc.status === 'needs_reupload' && (
                  <p className="error small">Indexing didn’t finish. Upload this PDF again to repair it.</p>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

export default DocumentsPanel