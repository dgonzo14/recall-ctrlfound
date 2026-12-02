import { useCallback, useEffect, useRef, useState } from 'react'
import DocumentsPanel from './DocumentsPanel.jsx'
import PdfViewer from './PdfViewer.jsx'
import SearchPanel from './SearchPanel.jsx'
import StatusBadge from './StatusBadge.jsx'
import UploadPanel from './UploadPanel.jsx'

function readTheme() {
  try {
    return localStorage.getItem('recall.theme') === 'dark' ? 'dark' : 'light'
  } catch {
    return 'light'
  }
}

const STARTING_PHASES = ['starting', 'waiting_for_qdrant', 'loading_model']

function App() {
  const [health, setHealth] = useState(null)
  const [library, setLibrary] = useState(null)
  const [libraryVersion, setLibraryVersion] = useState(0)
  const [documentId, setDocumentId] = useState('')
  const [viewerTarget, setViewerTarget] = useState(null)
  const [theme, setTheme] = useState(readTheme)

  const ready = Boolean(health?.ready)
  const ingestionReady = Boolean(health?.ingestion_ready)
  const openerRef = useRef(null)
  const openViewer = useCallback((result) => {
    // Remember what opened the viewer before `inert` blurs it, so closing can return focus there.
    openerRef.current = document.activeElement
    setViewerTarget(result)
  }, [])
  const closeViewer = useCallback(() => setViewerTarget(null), [])

  useEffect(() => {
    if (viewerTarget || !openerRef.current) return
    openerRef.current.focus?.()
    openerRef.current = null
  }, [viewerTarget])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      localStorage.setItem('recall.theme', theme)
    } catch {
      // Storage can be blocked; the toggle still works for this visit.
    }
  }, [theme])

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
  // A scoped PDF that is no longer ready (e.g. after a library refresh) falls back to all documents.
  const activeDocumentId = documents.some((doc) => doc.document_id === documentId && doc.status === 'ready')
    ? documentId
    : ''
  const showNotice = Boolean(health && (!ready || !ingestionReady))
  const noticeTone = health && STARTING_PHASES.includes(health.phase) ? 'is-starting' : 'is-down'

  return (
    <main className="desk">
      <header className="masthead" inert={Boolean(viewerTarget)}>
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
        <div className="masthead-actions">
          <button
            type="button"
            className="theme-toggle"
            onClick={() => setTheme((current) => (current === 'dark' ? 'light' : 'dark'))}
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              {theme === 'dark' ? (
                <>
                  <circle cx="12" cy="12" r="4" />
                  <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
                </>
              ) : (
                <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
              )}
            </svg>
            {theme === 'dark' ? 'Light mode' : 'Dark mode'}
          </button>
          <StatusBadge health={health} />
        </div>
      </header>

      {showNotice && (
        <div className={`notice ${noticeTone}`} role="status" inert={Boolean(viewerTarget)}>
          <p className="notice-main">{health.detail}</p>
          {health.phase === 'unreachable' && (
            <p className="notice-sub">Start the Recall API and this page will connect automatically.</p>
          )}
        </div>
      )}

      <div className="workspace" inert={Boolean(viewerTarget)}>
        <SearchPanel
          ready={ready}
          documents={documents}
          documentId={activeDocumentId}
          onDocumentChange={setDocumentId}
          activePassageId={viewerTarget?.passage_id ?? null}
          onOpenResult={openViewer}
        />

        <aside className="shelf" aria-label="Course notes library">
          <UploadPanel
            ready={ingestionReady}
            onUploaded={() => setLibraryVersion((version) => version + 1)}
          />
          <DocumentsPanel
            library={library}
            ready={ready}
            selectedDocumentId={activeDocumentId}
            onSelectDocument={(id) => setDocumentId((current) => (current === id ? '' : id))}
          />
        </aside>
      </div>

      {viewerTarget && <PdfViewer target={viewerTarget} onClose={closeViewer} />}
    </main>
  )
}

export default App
