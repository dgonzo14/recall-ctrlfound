import { useCallback, useEffect, useState } from 'react'
import DocumentsPanel from './DocumentsPanel.jsx'
import PdfViewer from './PdfViewer.jsx'
import SearchPanel from './SearchPanel.jsx'
import StatusBadge from './StatusBadge.jsx'
import UploadPanel from './UploadPanel.jsx'

const STARTING_PHASES = ['starting', 'waiting_for_qdrant', 'loading_model']

function App() {
  const [health, setHealth] = useState(null)
  const [library, setLibrary] = useState(null)
  const [libraryVersion, setLibraryVersion] = useState(0)
  const [documentId, setDocumentId] = useState('')
  const [viewerTarget, setViewerTarget] = useState(null)

  const ready = Boolean(health?.ready)
  const ingestionReady = Boolean(health?.ingestion_ready)
  const closeViewer = useCallback(() => setViewerTarget(null), [])

  useEffect(() => {
    function checkHealth() {
      fetch('/api/health')
        .then((response) => response.json())
        .then((data) => setHealth(data))
        .catch(() =>
          setHealth({ ready: false, phase: 'unreachable', detail: 'Could not reach the API.' }),
        )
    }

    checkHealth()
    const timer = setInterval(checkHealth, 5000)
    return () => clearInterval(timer)
  }, [])

  useEffect(() => {
    if (!ready) return
    fetch('/api/documents')
      .then((response) => (response.ok ? response.json() : Promise.reject()))
      .then((data) => setLibrary(data))
      .catch(() => {})
  }, [ready, libraryVersion])

  const documents = library?.documents ?? []
  const showNotice = Boolean(health && (!ready || !ingestionReady))
  const noticeTone = health && STARTING_PHASES.includes(health.phase) ? 'is-starting' : 'is-down'

  return (
    <main className="desk">
      <header className="masthead">
        <div className="brand">
          <svg className="brand-mark" viewBox="0 0 28 28" aria-hidden="true">
            <rect width="28" height="28" rx="6" fill="currentColor" />
            <path d="M8 6h12v16l-6-3.8L8 22V6z" className="brand-mark-page" />
            <rect x="10" y="9" width="8" height="2.6" rx="1" className="brand-mark-tab" />
          </svg>
          <div>
            <h1>Recall</h1>
            <p className="tagline">Search your course notes by meaning.</p>
          </div>
        </div>
        <StatusBadge health={health} />
      </header>

      {showNotice && (
        <div className={`notice ${noticeTone}`} role="status">
          <p className="notice-main">{health.detail}</p>
          {health.phase === 'unreachable' && (
            <p className="notice-sub">Start the Recall API and this page will connect automatically.</p>
          )}
        </div>
      )}

      <div className="workspace">
        <SearchPanel
          ready={ready}
          documents={documents}
          documentId={documentId}
          onDocumentChange={setDocumentId}
          activePassageId={viewerTarget?.passage_id ?? null}
          onOpenResult={setViewerTarget}
        />

        <aside className="shelf" aria-label="Course notes library">
          <UploadPanel
            ready={ingestionReady}
            onUploaded={() => setLibraryVersion((version) => version + 1)}
          />
          <DocumentsPanel
            library={library}
            ready={ready}
            selectedDocumentId={documentId}
            onSelectDocument={(id) => setDocumentId((current) => (current === id ? '' : id))}
          />
        </aside>
      </div>

      {viewerTarget && <PdfViewer target={viewerTarget} onClose={closeViewer} />}
    </main>
  )
}

export default App
